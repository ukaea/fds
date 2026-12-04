from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement
from sqlalchemy.orm import aliased
from sqlmodel import (
    Session,
    and_,
    col,
    exists,
    false,
    func,
    or_,
    select,
    tuple_,
)
from sqlmodel.sql.expression import Select, SelectOfScalar

from fds.auth.access_control import (
    NO_PARENT,
    EffectivePolicy,
    check_read_with_policy,
    get_effective_policies,
    get_effective_policy,
    read_denial,
    resolve_policy,
)
from fds.core.audit import resource_id
from fds.core.context import (
    ReadTier,
    record_restricted_access,
    record_restricted_summarised,
    record_returned,
)
from fds.models.collection import Collection
from fds.models.dataset import Dataset
from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.source import Source
from fds.services.exceptions import ForbiddenError
from fds.services.filters import policy_tuple_clause

type Listed = Facility | Experiment | Dataset | Collection | Source
type PolicyTuple = tuple[
    AccessLevel | None, list[str] | None, list[str] | None, list[str] | None
]

_EXPERIMENT = aliased(Experiment)


@dataclass(frozen=True)
class _Columns:
    """Where a model keeps its policy, and the records it inherits policy from."""

    table: str
    key: tuple[Any, ...]
    policy: tuple[Any, Any, Any, Any]
    facility_name: Any | None = None
    experiment_id: Any | None = None


_COLUMNS: dict[type, _Columns] = {
    Facility: _Columns(
        "facility",
        (col(Facility.id),),
        (
            col(Facility.access_level),
            col(Facility.read_roles),
            col(Facility.write_roles),
            col(Facility.allowed_idps),
        ),
    ),
    Experiment: _Columns(
        "experiment",
        (col(Experiment.facility_name), col(Experiment.id)),
        (
            col(Experiment.access_level),
            col(Experiment.read_roles),
            col(Experiment.write_roles),
            col(Experiment.allowed_idps),
        ),
        facility_name=col(Experiment.facility_name),
    ),
    Dataset: _Columns(
        "dataset",
        (col(Dataset.id),),
        (
            col(Dataset.access_level),
            col(Dataset.read_roles),
            col(Dataset.write_roles),
            col(Dataset.allowed_idps),
        ),
        facility_name=col(Dataset.facility_name),
        experiment_id=col(Dataset.experiment_id),
    ),
    Collection: _Columns(
        "collection",
        (col(Collection.id),),
        (
            col(Collection.access_level),
            col(Collection.read_roles),
            col(Collection.write_roles),
            col(Collection.allowed_idps),
        ),
        facility_name=col(Collection.facility_name),
        experiment_id=col(Collection.experiment_id),
    ),
    Source: _Columns(
        "source",
        (col(Source.id),),
        (
            col(Source.access_level),
            col(Source.read_roles),
            col(Source.write_roles),
            col(Source.allowed_idps),
        ),
        # A Source links to its facility by id, so its facility's name is looked up.
        facility_name=(
            select(Facility.name)
            .where(col(Facility.id) == col(Source.facility_id))
            .scalar_subquery()
        ),
    ),
}


@dataclass(frozen=True)
class _Combination:
    """One distinct policy among a listing's rows, with the experiment policy it inherits."""

    own: PolicyTuple
    facility_name: str | None
    experiment: PolicyTuple | None


def readable_clause(
    session: Session,
    model: type[Listed],
    user: AuthenticatedUser,
    scope: SelectOfScalar[Any],
) -> ColumnElement[bool]:
    """The rows of ``scope`` that ``user`` may read, as a clause on ``model``.

    A row written after the policies were enumerated matches no clause, so it is
    left out rather than let through.
    """
    readable = _readable(session, model, user, scope)
    return or_(*(match for match, _ in readable)) if readable else false()


def summarised_clause(
    session: Session,
    model: type[Listed],
    user: AuthenticatedUser,
    scope: SelectOfScalar[Any],
) -> ColumnElement[bool]:
    """``readable_clause`` for a summary of ``scope``, such as a property summary.

    A summary names none of the rows it covers, so the audit trail records
    instead how many restricted rows of ``scope`` ``user`` may read.
    """
    readable = _readable(session, model, user, scope)
    restricted = [
        match
        for match, policy in readable
        if policy.access_level == AccessLevel.RESTRICTED
    ]
    if restricted:
        covered = scope.where(or_(*restricted)).order_by(None).subquery()
        count = session.exec(select(func.count()).select_from(covered)).one()
        record_restricted_summarised(_COLUMNS[model].table, count)
    return or_(*(match for match, _ in readable)) if readable else false()


def readable_access_levels(
    session: Session,
    model: type[Listed],
    user: AuthenticatedUser,
    scope: SelectOfScalar[Any],
) -> set[AccessLevel]:
    """The access levels of the rows of ``scope`` that ``user`` may read.

    Empty when ``user`` may read none of them.
    """
    return {policy.access_level for _, policy in _readable(session, model, user, scope)}


def read_page[T: Listed](
    session: Session,
    model: type[T],
    statement: SelectOfScalar[T],
    user: AuthenticatedUser,
    *,
    offset: int = 0,
    limit: int | None = None,
) -> list[T]:
    """Run an ordered listing ``statement``, keeping only rows ``user`` may read.

    Paging applies after visibility, so a short page is the last.
    """
    readable = _readable(session, model, user, statement)
    if not readable:
        record_returned(0)
        return []
    page = statement.where(or_(*(match for match, _ in readable))).offset(offset)
    if limit is not None:
        page = page.limit(limit)
    rows = list(session.exec(page).all())
    _record_restricted_listed(session, model, readable, rows)
    record_returned(len(rows))
    return rows


def read_pages_by_group[T: Listed](
    session: Session,
    model: type[T],
    statement: SelectOfScalar[T],
    group: Any,
    user: AuthenticatedUser,
    *,
    limit: int,
) -> dict[Any, list[T]]:
    """``read_page`` for many groups at once, in a fixed number of queries.

    ``statement`` selects ``model`` rows for every group wanted, and ``group`` is
    the column that names each row's group. Each group gets the first ``limit``
    rows ``user`` may read, in key order, as ``read_page`` would return for that
    group alone.
    """
    readable = _readable(session, model, user, statement)
    if not readable:
        record_returned(0)
        return {}
    visible = statement.where(or_(*(match for match, _ in readable)))
    pages = _first_rows_by_group(session, model, visible, group, limit)
    rows = [row for page in pages.values() for row in page]
    _record_restricted_listed(session, model, readable, rows)
    record_returned(len(rows))
    return pages


def readable_only[T: Listed](
    session: Session, records: Sequence[T], user: AuthenticatedUser
) -> list[T]:
    """The ``records`` ``user`` may read, for a short list resolved in Python."""
    policies = get_effective_policies(records, session)
    result = []
    for record, policy in zip(records, policies, strict=True):
        try:
            check_read_with_policy(record, policy, user, ReadTier.LISTED)
        except ForbiddenError:
            continue
        result.append(record)
    record_returned(len(result))
    return result


def _first_rows_by_group[T: Listed](
    session: Session,
    model: type[T],
    statement: SelectOfScalar[T],
    group: Any,
    limit: int,
) -> dict[Any, list[T]]:
    """The first ``limit`` rows of ``statement`` in each group, in key order.

    Each row is numbered by key within its group, and rows numbered past
    ``limit`` are left out.
    """
    key = _COLUMNS[model].key
    numbered = (
        statement.add_columns(
            group.label("group_id"),
            func.row_number().over(partition_by=group, order_by=key).label("position"),
        )
        .order_by(None)
        .subquery()
    )
    rows = session.exec(
        select(aliased(model, numbered), numbered.c.group_id)
        .where(numbered.c.position <= limit)
        .order_by(numbered.c.group_id, numbered.c.position)
    ).all()

    pages: dict[Any, list[T]] = {}
    for row, group_id in rows:
        pages.setdefault(group_id, []).append(row)
    return pages


def _record_restricted_listed(
    session: Session,
    model: type[Listed],
    readable: list[tuple[ColumnElement[bool], EffectivePolicy]],
    rows: Sequence[Listed],
) -> None:
    """Record in the audit trail each restricted row among ``rows``, as listed."""
    restricted = [
        match
        for match, policy in readable
        if policy.access_level == AccessLevel.RESTRICTED
    ]
    if not restricted or not rows:
        return
    columns = _COLUMNS[model]
    keys = [tuple(getattr(row, column.key) for column in columns.key) for row in rows]
    listed = session.exec(
        Select(*columns.key).where(tuple_(*columns.key).in_(keys), or_(*restricted))
    ).all()
    for row_key in listed:
        record_restricted_access(columns.table, resource_id(row_key), ReadTier.LISTED)


def _readable(
    session: Session,
    model: type[Listed],
    user: AuthenticatedUser,
    scope: SelectOfScalar[Any],
) -> list[tuple[ColumnElement[bool], EffectivePolicy]]:
    """A clause for each policy in ``scope`` that ``user`` may read, with the policy."""
    columns = _COLUMNS[model]
    combinations = _combinations(session, model, columns, scope)
    names = {c.facility_name for c in combinations} - {None}
    facilities = session.exec(
        select(Facility).where(col(Facility.name).in_(names))
    ).all()
    facility_policies = {d.name: get_effective_policy(d, session) for d in facilities}

    readable = []
    for combination in combinations:
        policy = _policy(combination, facility_policies)
        if read_denial(policy, user) is None:
            readable.append((_matching(columns, combination), policy))
    return readable


def _combinations(
    session: Session,
    model: type[Listed],
    columns: _Columns,
    scope: SelectOfScalar[Any],
) -> list[_Combination]:
    """The distinct policies among the rows ``scope`` selects."""
    level, read_roles, write_roles, idps = columns.policy
    fields: dict[str, Any] = {
        "level": level,
        "read_roles": read_roles,
        "write_roles": write_roles,
        "idps": idps,
    }
    if columns.facility_name is not None:
        fields["facility_name"] = columns.facility_name
    if columns.experiment_id is not None:
        fields |= {
            "in_experiment": columns.experiment_id.is_not(None),
            "experiment_level": _EXPERIMENT.access_level,
            "experiment_read_roles": _EXPERIMENT.read_roles,
            "experiment_write_roles": _EXPERIMENT.write_roles,
            "experiment_idps": _EXPERIMENT.allowed_idps,
        }

    statement = select(
        *(field.label(name) for name, field in fields.items())
    ).select_from(model)
    if columns.experiment_id is not None:
        statement = statement.outerjoin(_EXPERIMENT, _experiment_of(columns))
    in_scope = tuple_(*columns.key).in_(
        scope.with_only_columns(*columns.key).order_by(None)
    )
    rows = session.exec(statement.where(in_scope).distinct()).all()

    return [
        _Combination(
            own=(row.level, row.read_roles, row.write_roles, row.idps),
            facility_name=getattr(row, "facility_name", None),
            experiment=(
                (
                    row.experiment_level,
                    row.experiment_read_roles,
                    row.experiment_write_roles,
                    row.experiment_idps,
                )
                if getattr(row, "in_experiment", False)
                else None
            ),
        )
        for row in rows
    ]


def _policy(
    combination: _Combination, facility_policies: dict[str, EffectivePolicy]
) -> EffectivePolicy:
    parent = facility_policies.get(combination.facility_name or "", NO_PARENT)
    if combination.experiment is not None:
        parent = resolve_policy(*combination.experiment, parent)
    return resolve_policy(*combination.own, parent)


def _matching(columns: _Columns, combination: _Combination) -> ColumnElement[bool]:
    """The rows holding ``combination``'s policy."""
    clauses = [policy_tuple_clause(columns.policy, combination.own)]
    if columns.facility_name is not None:
        clauses.append(
            columns.facility_name.is_(None)
            if combination.facility_name is None
            else columns.facility_name == combination.facility_name
        )
    if columns.experiment_id is not None:
        if combination.experiment is None:
            clauses.append(columns.experiment_id.is_(None))
        else:
            experiment_policy = policy_tuple_clause(
                (
                    _EXPERIMENT.access_level,
                    _EXPERIMENT.read_roles,
                    _EXPERIMENT.write_roles,
                    _EXPERIMENT.allowed_idps,
                ),
                combination.experiment,
            )
            clauses.append(exists().where(_experiment_of(columns), experiment_policy))
    return and_(*clauses)


def _experiment_of(columns: _Columns) -> ColumnElement[bool]:
    return and_(
        _EXPERIMENT.facility_name == columns.facility_name,
        _EXPERIMENT.id == columns.experiment_id,
    )
