from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, col, or_, select, tuple_

from fds.auth.permissions import (
    check_is_admin,
    check_sets_write_roles,
    check_write_roles,
    holds_any,
    role_refusal,
)
from fds.core.audit import record_restricted_read
from fds.core.config import config
from fds.core.context import ReadTier
from fds.models.collection import Collection
from fds.models.dataset import Dataset
from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.source import Source
from fds.services.exceptions import FDSValidationError, ForbiddenError

DEFAULT_ACCESS_LEVEL = AccessLevel.RESTRICTED


@dataclass
class EffectivePolicy:
    """
    Resolved authorization policy for a record, after walking the
    Dataset/Collection → Experiment → Facility or Source → Facility inheritance chain.

    access_level:   The effective visibility / auth baseline.
    read_roles and write_roles:
        None  → no roles named; only fds-admin, or a writer for reads.
        []    → anyone signed in from an allowed IdP.
        [..] → any one of the listed roles.
    allowed_idps:
        None  → any issuer that is globally trusted is accepted.
        [..] → user's issuer must appear in this list (subset of TRUSTED_IDPS).
    """

    access_level: AccessLevel
    read_roles: list[str] | None
    write_roles: list[str] | None
    allowed_idps: list[str] | None


Policied = Collection | Dataset | Experiment | Facility | Source

# The fields that inherit. Each resolves independently: an Experiment may set
# access_level while read_roles still comes from its Facility.
_POLICY_FIELDS = ("access_level", "read_roles", "write_roles", "allowed_idps")


def _parents(
    records: Sequence[Policied], session: Session
) -> tuple[dict[tuple[str, str], Experiment], dict[str | int, Facility]]:
    """The experiments and facilities ``records`` inherit policy from, a query each.

    Facilities are keyed by name, and by id for the Sources that link to them.
    """
    # A record that sets every policy field inherits nothing, so there is no
    # chain worth loading.
    inheriting = [
        r for r in records if any(getattr(r, f, None) is None for f in _POLICY_FIELDS)
    ]
    experiment_keys = {
        (r.facility_name, r.experiment_id)
        for r in inheriting
        if isinstance(r, (Dataset, Collection)) and r.experiment_id and r.facility_name
    }
    names = {name for r in inheriting if (name := getattr(r, "facility_name", None))}
    ids = {r.facility_id for r in inheriting if isinstance(r, Source) and r.facility_id}

    experiments = (
        session.exec(
            select(Experiment).where(
                tuple_(col(Experiment.facility_name), col(Experiment.id)).in_(
                    experiment_keys
                )
            )
        ).all()
        if experiment_keys
        else []
    )
    facilities = (
        session.exec(
            select(Facility).where(
                or_(col(Facility.name).in_(names), col(Facility.id).in_(ids))
            )
        ).all()
        if names or ids
        else []
    )
    by_key: dict[str | int, Facility] = {d.name: d for d in facilities}
    by_key |= {d.id: d for d in facilities if d.id is not None}
    return {(s.facility_name, s.id): s for s in experiments}, by_key


def _chain(
    obj: Policied,
    experiments: dict[tuple[str, str], Experiment],
    facilities: dict[str | int, Facility],
) -> list[Policied]:
    """``obj`` and the objects it inherits policy from, nearest first.

    Collection/Dataset → Experiment → Facility, and Source → Facility. A Collection or
    Dataset not attached to an experiment inherits from its facility directly, a Source
    linked to no facility inherits from nothing, and a Facility inherits from
    nothing because it has no ``facility_name`` of its own.
    """
    chain: list[Policied] = [obj]

    if (
        isinstance(obj, (Dataset, Collection))
        and obj.experiment_id
        and obj.facility_name
    ):
        experiment = experiments.get((obj.facility_name, obj.experiment_id))
        if experiment:
            chain.append(experiment)

    facility_key = (
        obj.facility_id
        if isinstance(obj, Source)
        else getattr(obj, "facility_name", None)
    )
    if facility_key:
        facility = facilities.get(facility_key)
        if facility:
            chain.append(facility)

    return chain


def _inherit(sources: Sequence[Any], field: str) -> Any:
    """The first explicitly-set value of ``field`` along ``sources``.

    ``None`` means "not set, keep looking"; every other value stops the walk,
    including an empty ``read_roles``, which is a policy in its own right
    (any authenticated user from an allowed IdP) rather than an absence.
    """
    for source in sources:
        value = getattr(source, field, None)
        if value is not None:
            return value
    return None


def _policy_from(sources: Sequence[Any]) -> EffectivePolicy:
    """Resolve every policy field over one ordered list of policy sources."""
    access_level, read_roles, write_roles, allowed_idps = (
        _inherit(sources, field) for field in _POLICY_FIELDS
    )
    return EffectivePolicy(
        access_level=access_level or DEFAULT_ACCESS_LEVEL,
        read_roles=read_roles,
        write_roles=write_roles,
        allowed_idps=allowed_idps,
    )


def get_effective_policies(
    records: Sequence[Policied], session: Session
) -> list[EffectivePolicy]:
    """The policy that applies to each of ``records``, after inheritance.

    Specific overrides general: the nearest explicitly-set value for each field
    wins, and an unset ``access_level`` anywhere in the chain falls back to
    ``DEFAULT_ACCESS_LEVEL``. However many records there are, the experiments and
    facilities they inherit from load in a query each.
    """
    experiments, facilities = _parents(records, session)
    return [_policy_from(_chain(r, experiments, facilities)) for r in records]


def get_effective_policy(obj: Policied, session: Session) -> EffectivePolicy:
    """The policy that applies to ``obj``, after inheritance."""
    return get_effective_policies([obj], session)[0]


def get_effective_access_level(obj: Policied, session: Session) -> AccessLevel:
    """The effective access level for ``obj``, for callers wanting only that."""
    return get_effective_policy(obj, session).access_level


# A policy with nothing above it, so every unset field falls to the default.
NO_PARENT = EffectivePolicy(
    access_level=DEFAULT_ACCESS_LEVEL,
    read_roles=None,
    write_roles=None,
    allowed_idps=None,
)


ISSUER_REFUSAL = (
    "Access denied: your identity provider is not permitted for this resource"
)


def issuer_allowed(user: AuthenticatedUser, policy: EffectivePolicy) -> bool:
    """Whether ``user``'s token comes from an issuer ``policy`` allows."""
    return policy.allowed_idps is None or user.issuer in policy.allowed_idps


def holds_read_roles(user: AuthenticatedUser, policy: EffectivePolicy) -> bool:
    """Whether ``user`` holds a role that reads a record under ``policy``.

    A role that writes the record reads it too.
    """
    return holds_any(user, policy.read_roles) or holds_any(user, policy.write_roles)


def read_denial(policy: EffectivePolicy, user: AuthenticatedUser) -> str | None:
    """Why ``user`` may not read the metadata of a record under ``policy``, or ``None``.

    Credentials for the record's data are decided separately, at vending.
    """
    if user.is_admin():
        return None
    if policy.access_level in (AccessLevel.PUBLIC, AccessLevel.EMBARGOED):
        return None
    if user.is_anonymous:
        return "Authentication required for this resource"
    if not issuer_allowed(user, policy):
        return ISSUER_REFUSAL
    if holds_read_roles(user, policy):
        return None
    return str(role_refusal([*(policy.read_roles or []), *(policy.write_roles or [])]))


def _check_write_policy(user: AuthenticatedUser, policy: EffectivePolicy) -> None:
    """Enforce write access to a record under ``policy``.

    The caller needs one of its write roles, held through an issuer it allows, as
    a reader does. ``fds-admin`` always may.
    """
    if user.is_admin():
        return
    # An anonymous caller has no issuer; check_write_roles refuses them as unsigned.
    if not user.is_anonymous and not issuer_allowed(user, policy):
        raise ForbiddenError(ISSUER_REFUSAL)
    check_write_roles(user, policy.write_roles)


def check_write(obj: Policied, session: Session, user: AuthenticatedUser) -> None:
    """Enforce write access to ``obj``: changing it, deleting it, or adding to it."""
    _check_write_policy(user, get_effective_policy(obj, session))


def check_create(
    session: Session,
    user: AuthenticatedUser,
    facility_name: str | None,
    experiment_id: str | None = None,
) -> None:
    """Enforce that ``user`` may create a record on a facility, or in one of its experiments.

    A record on no facility has no parent to name write roles, so it needs
    ``fds-admin``. So does one on a facility or experiment that does not exist, which
    leaves only ``fds-admin`` to reach the caller's not-found error.
    """
    parent: Policied | None = None
    if facility_name is not None and experiment_id is not None:
        parent = session.exec(
            select(Experiment).where(
                Experiment.facility_name == facility_name,
                Experiment.id == experiment_id,
            )
        ).first()
    elif facility_name is not None:
        parent = session.exec(
            select(Facility).where(Facility.name == facility_name)
        ).first()
    if parent is None:
        check_is_admin(user)
    else:
        check_write(parent, session, user)


def check_activity_write(
    session: Session, user: AuthenticatedUser, activity_id: int
) -> None:
    """Enforce write access to an Activity, which carries no write roles of its own.

    The caller needs write access to every Dataset the Activity generated and
    every Collection that bundles it. An Activity with neither needs ``fds-admin``.
    """
    if user.is_admin():
        return
    records: list[Policied] = [
        *session.exec(select(Dataset).where(Dataset.activity_id == activity_id)),
        *session.exec(select(Collection).where(Collection.activity_id == activity_id)),
    ]
    if not records:
        check_is_admin(user)
    for policy in get_effective_policies(records, session):
        _check_write_policy(user, policy)


def check_activity_change(
    session: Session, user: AuthenticatedUser, current: int | None, wanted: int | None
) -> None:
    """Enforce write access to each Activity a record's ``activity_id`` moves between.

    Moving a record to or from an Activity changes that Activity.
    """
    if wanted == current:
        return
    for activity_id in (current, wanted):
        if activity_id is not None:
            check_activity_write(session, user, activity_id)


def check_policy_update(
    user: AuthenticatedUser, record: Policied, changes: dict[str, Any]
) -> None:
    """Check the policy fields an update to ``record`` sends in ``changes``.

    Only ``fds-admin`` changes its write roles, and its issuer list must be valid.
    """
    check_sets_write_roles(
        user, changes.get("write_roles", record.write_roles), record.write_roles
    )
    validate_allowed_idps(changes.get("allowed_idps", record.allowed_idps))


def check_read(obj: Policied, session: Session, user: AuthenticatedUser) -> None:
    """Enforce read access to ``obj``, and record a read of it when it is restricted.

    Resolving ``obj``'s policy loads the experiment and facility it inherits from, so
    each call can cost two queries. To check many records, use ``readable_only``
    in ``fds.services.visibility``, or ``read_page`` for a listing. Both resolve
    every record's policy together.
    """
    check_read_with_policy(obj, get_effective_policy(obj, session), user, ReadTier.READ)


def check_read_with_policy(
    obj: Policied,
    policy: EffectivePolicy,
    user: AuthenticatedUser,
    tier: ReadTier,
) -> None:
    """``check_read`` for a caller that has already resolved ``obj``'s policy.

    Resolving a list's policies together and checking each record with this is
    how a list avoids a policy lookup per record.
    """
    denial = read_denial(policy, user)
    if denial:
        raise ForbiddenError(denial)
    record_restricted_read(obj, policy.access_level, tier)


@dataclass
class _Unresolved:
    """A policy tuple read out of a row, before inheritance is applied."""

    access_level: AccessLevel | None
    read_roles: list[str] | None
    write_roles: list[str] | None
    allowed_idps: list[str] | None


def resolve_policy(
    access_level: AccessLevel | None,
    read_roles: list[str] | None,
    write_roles: list[str] | None,
    allowed_idps: list[str] | None,
    parent_policy: EffectivePolicy,
) -> EffectivePolicy:
    """The policy for a row holding this tuple, inheriting from ``parent_policy``.

    The same rule as ``get_effective_policy``, over a tuple rather than an
    instance, so an aggregate can resolve a policy without loading the row it
    belongs to. ``parent_policy`` is resolved once by the caller and reused
    across every tuple, so this issues no queries.
    """
    row = _Unresolved(access_level, read_roles, write_roles, allowed_idps)
    return _policy_from([row, parent_policy])


def validate_allowed_idps(allowed_idps: list[str] | None) -> None:
    """
    Validates a record's allowed_idps before a Facility, Experiment, Collection,
    Dataset or Source is written.

    The list may be set at any access level, as read_roles and write_roles
    may: it applies wherever the effective level restricts, on the record or
    on the records that inherit from it. When set, it must be non-empty and
    every entry must match an issuer in the globally-configured TRUSTED_IDPS,
    so TRUSTED_IDPS must not be empty.
    """
    if allowed_idps is not None:
        if len(allowed_idps) == 0:
            raise FDSValidationError(
                "allowed_idps must not be an empty list; "
                "use None to permit any trusted IdP"
            )

        trusted_idps = getattr(config, "TRUSTED_IDPS", None)
        if not trusted_idps:
            raise FDSValidationError(
                "allowed_idps cannot be validated because TRUSTED_IDPS is "
                "missing or empty"
            )

        trusted_issuers = {idp.issuer for idp in trusted_idps}

        for ref in allowed_idps:
            if ref not in trusted_issuers:
                raise FDSValidationError(
                    f"allowed_idps contains unknown IdP issuer: '{ref}'. "
                    "Each entry must match a configured TRUSTED_IDPS issuer."
                )
