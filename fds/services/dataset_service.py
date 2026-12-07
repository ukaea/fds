from collections import defaultdict
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import structlog
from psycopg.errors import UniqueViolation
from sqlalchemy import ColumnElement
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import QueryableAttribute, selectinload
from sqlmodel import Session, col, select, tuple_

from fds.auth.access_control import (
    check_activity_change,
    check_activity_write,
    check_create,
    check_policy_update,
    check_read,
    check_write,
    get_effective_policies,
    validate_allowed_idps,
)
from fds.auth.permissions import check_sets_write_roles
from fds.core.audit import record_restricted_read
from fds.core.config import AzureStorageProvider, S3StorageProvider, config
from fds.core.context import ReadTier
from fds.core.naming import normalise_facility_name
from fds.models.activity import (
    Activity,
    ActivityAgent,
    ActivitySummary,
    ActivityType,
)
from fds.models.collection import Collection
from fds.models.dataset import (
    Dataset,
    DatasetCreate,
    DatasetDerivation,
    DatasetDerivationCreate,
    DatasetLineageNode,
    DatasetRead,
    DatasetReplacement,
    DatasetUpdate,
)
from fds.models.distribution import Distribution, DistributionRead
from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.models.file_access import CredentialRequest, anonymous_storage_options
from fds.models.identity import ANONYMOUS_USER, AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.scope import CatalogueScope, FacilityScope
from fds.models.storage_options import derive_storage_options_type
from fds.services import replacements
from fds.services.activity_summaries import activity_summaries
from fds.services.annotation_service import AnnotationService
from fds.services.base_service import BaseService
from fds.services.exceptions import (
    ConflictError,
    FacilityNotFoundError,
    FDSValidationError,
    ForbiddenError,
    ResourceNotFoundError,
)
from fds.services.file_access_service import FileAccessService
from fds.services.filters import (
    activity_clauses,
    experiment_id_prefix_clauses,
    property_clauses,
    scope_clauses,
)
from fds.services.jsonld import dataset_node, generate_context, map_dataset_to_dcat
from fds.services.reference_service import (
    CALIBRATION,
    GEOMETRY,
    REFERENCE_KINDS,
    ReferenceKind,
    ReferenceService,
)
from fds.services.source_service import (
    readable_activity_sources,
    readable_source_clause,
)
from fds.services.visibility import read_page, readable_clause, readable_only

logger = structlog.get_logger(__name__)


def _listed(
    session: Session, include_replaced: bool, user: AuthenticatedUser
) -> list[ColumnElement[bool]]:
    """The datasets a listing shows ``user``: those that no dataset ``user`` may
    read replaces, or every dataset with ``include_replaced``."""
    if include_replaced:
        return []
    return [replacements.not_replaced(session, Dataset, DatasetReplacement, user)]


def _attribute(relationship: object) -> QueryableAttribute[Any]:
    """A relationship on a model class, typed as SQLAlchemy's loader options take it.

    SQLModel types a relationship as the objects it holds, but read from the
    class it is SQLAlchemy's attribute.
    """
    if not isinstance(relationship, QueryableAttribute):
        raise TypeError(f"Not a SQLAlchemy relationship: {relationship!r}")
    return relationship


def activity_node_loads(relationship: object) -> list[Any]:
    """Loader options for what an Activity's JSON-LD node reads.

    ``relationship`` leads from a dataset or collection to its Activity, as
    ``Dataset.activity`` does, so a listing loads every Activity's agents and
    inputs at once.
    """
    activity = selectinload(_attribute(relationship))
    return [
        activity.selectinload(_attribute(Activity.source)),
        activity.selectinload(_attribute(Activity.instruments)),
        activity.selectinload(_attribute(Activity.input_datasets)),
        activity.selectinload(_attribute(Activity.delegation_links)),
        activity.selectinload(_attribute(Activity.agent_links)).selectinload(
            _attribute(ActivityAgent.source)
        ),
    ]


def readable_activity_inputs(
    session: Session,
    records: Sequence[Dataset] | Sequence[Collection],
    user: AuthenticatedUser,
) -> list[list[Dataset]]:
    """For each of ``records``, the inputs ``user`` may read of its Activity.

    The inputs of every Activity are checked together.
    """
    every_input = {
        input_dataset.id: input_dataset
        for record in records
        if record.activity
        for input_dataset in record.activity.input_datasets
    }
    readable = {
        input_dataset.id
        for input_dataset in readable_only(session, list(every_input.values()), user)
    }
    return [
        [d for d in record.activity.input_datasets if d.id in readable]
        if record.activity
        else []
        for record in records
    ]


@dataclass
class _Reference:
    """A resolved reference version, and the references it resolves in turn by
    kind name."""

    version: Dataset
    nested: dict[str, list["_Reference"]] = field(default_factory=dict)


@dataclass
class _Pending:
    """Versions that references of a kind resolve to at ``experiment``, awaiting an
    access check before joining ``into``. ``ancestors`` are the versions above
    them, whose references are not followed again."""

    into: dict[str, list[_Reference]]
    kind_name: str
    versions: list[Dataset]
    experiment: Experiment
    ancestors: frozenset[int | None]


def _assemble(
    references: list[_Reference], models: dict[int | None, DatasetRead]
) -> list[DatasetRead]:
    """``references`` as read models, each a copy since a version can sit at
    several places in the tree with different nested references."""
    assembled = []
    for reference in references:
        model = models[reference.version.id].model_copy()
        for kind_name, nested in reference.nested.items():
            setattr(model, kind_name, _assemble(nested, models))
        assembled.append(model)
    return assembled


class DatasetService(BaseService[Dataset, DatasetCreate, DatasetUpdate]):
    def __init__(self, session: Session):
        super().__init__(model=Dataset, session=session)

    def get_multi(
        self,
        user: AuthenticatedUser = ANONYMOUS_USER,
        *,
        scope: CatalogueScope = CatalogueScope.ALL,
        offset: int = 0,
        limit: int = 100,
        name: str | None = None,
        properties: list[str] | None = None,
        experiment_properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        activity_id: int | None = None,
        experiment_id_prefix: str | None = None,
        include_replaced: bool = False,
    ) -> Sequence[Dataset]:
        """
        Every dataset, whatever its scope. Filters by access level.

        ``scope`` narrows it: ``GLOBAL`` to the datasets attached to no facility,
        ``FACILITY`` to those belonging to a facility as a whole, ``EXPERIMENT`` to those
        on an experiment.

        ``properties`` filters on the dataset's own properties;
        ``experiment_properties`` on those of its parent experiment. A dataset with no experiment
        never matches ``experiment_properties``. To scope to one facility, use
        ``get_datasets_for_facility`` rather than filtering here.

        A dataset that ``user`` may read a replacement of is listed only with
        ``include_replaced``.
        """
        return self._list(
            user,
            scope=scope,
            offset=offset,
            limit=limit,
            name=name,
            properties=properties,
            experiment_properties=experiment_properties,
            activity_type=activity_type,
            source=source,
            activity_id=activity_id,
            experiment_id_prefix=experiment_id_prefix,
            include_replaced=include_replaced,
        )

    def _list(
        self,
        user: AuthenticatedUser,
        *,
        facility_name: str | None = None,
        experiment_id: str | None = None,
        scope: CatalogueScope | FacilityScope = CatalogueScope.ALL,
        offset: int,
        limit: int,
        name: str | None = None,
        properties: list[str] | None = None,
        experiment_properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        activity_id: int | None = None,
        experiment_id_prefix: str | None = None,
        include_replaced: bool = False,
    ) -> Sequence[Dataset]:
        """The page of datasets a listing asks for, filtered by access level.

        Every dataset listing goes through here, so each filter means the same
        thing wherever it is offered.
        """
        statement = select(Dataset).where(
            *scope_clauses(
                col(Dataset.facility_name), col(Dataset.experiment_id), scope
            ),
            *_listed(self.session, include_replaced, user),
            *property_clauses(Dataset, properties),
            *activity_clauses(
                col(Dataset.activity_id),
                activity_type,
                source,
                activity_id,
                readable_source_clause(self.session, source, user),
            ),
            *experiment_id_prefix_clauses(
                col(Dataset.experiment_id), experiment_id_prefix
            ),
        )
        if facility_name is not None:
            statement = statement.where(
                col(Dataset.facility_name) == normalise_facility_name(facility_name)
            )
        if experiment_id is not None:
            statement = statement.where(col(Dataset.experiment_id) == experiment_id)
        if name is not None:
            statement = statement.where(col(Dataset.name) == name)
        statement = self._apply_experiment_properties(
            statement, experiment_properties, user
        )
        page = read_page(
            self.session,
            Dataset,
            statement.order_by(col(Dataset.id)),
            user,
            offset=offset,
            limit=limit,
        )
        if experiment_properties:
            self._record_matched_experiments(page)
        return page

    def _apply_experiment_properties(
        self,
        statement,
        experiment_properties: list[str] | None,
        user: AuthenticatedUser,
    ):
        """Join Dataset to its parent Experiment and filter on the experiment's properties.

        Every listing that offers it goes through ``_list``, so the two-level
        query behaves identically wherever it is offered.

        Only experiments ``user`` may read can match. A public dataset can belong to a
        restricted experiment, and without this the filter would answer questions about
        that experiment's properties.
        """
        if not experiment_properties:
            return statement
        matching = property_clauses(Experiment, experiment_properties)
        return statement.join(
            Experiment,
            (col(Dataset.experiment_id) == col(Experiment.id))
            & (col(Dataset.facility_name) == col(Experiment.facility_name)),
        ).where(
            *matching,
            readable_clause(
                self.session, Experiment, user, select(Experiment).where(*matching)
            ),
        )

    def _record_matched_experiments(self, datasets: Sequence[Dataset]) -> None:
        """Record in the audit trail, as listed, the restricted experiments of
        ``datasets``. A ``experiment_property`` filter chose each one by its experiment's
        metadata, so the listing shows that each of those experiments matched."""
        keys = list(
            {(d.facility_name, d.experiment_id) for d in datasets if d.experiment_id}
        )
        if not keys:
            return
        experiments = self.session.exec(
            select(Experiment).where(
                tuple_(col(Experiment.facility_name), col(Experiment.id)).in_(keys)
            )
        ).all()
        policies = get_effective_policies(experiments, self.session)
        for experiment, policy in zip(experiments, policies, strict=True):
            record_restricted_read(experiment, policy.access_level, ReadTier.LISTED)

    def get_readable_or_raise(
        self, dataset_id: int, user: AuthenticatedUser
    ) -> Dataset:
        """The dataset with ``dataset_id``, if ``user`` may read it."""
        dataset = self.get_or_raise(dataset_id)
        check_read(dataset, self.session, user)
        return dataset

    def get_activity(self, dataset_id: int, user: AuthenticatedUser) -> Activity:
        """The Activity that produced the dataset, for a caller who may read it.

        The dataset's read check runs here rather than in the router, so a caller
        cannot reach a restricted dataset's Activity parameters through this
        sub-resource. It runs before the "no associated activity" 404, so the
        response does not reveal whether a dataset the caller cannot read has
        provenance recorded.
        """
        dataset = self.get_readable_or_raise(dataset_id, user)
        if not dataset.activity_id:
            raise ResourceNotFoundError(
                f"Dataset {dataset_id} has no associated activity"
            )
        activity = self.session.get(Activity, dataset.activity_id)
        if not activity:
            raise ResourceNotFoundError(f"Activity {dataset.activity_id} not found")
        return activity

    def create(self, obj_in: DatasetCreate, user: AuthenticatedUser) -> Dataset:
        """Create a new dataset. Handles global, facility, or experiment context.

        Naming an Activity needs write access to it. An Activity's outputs are
        created through ``add`` instead, with the Activity they belong to.
        """
        if obj_in.activity_id is not None:
            check_activity_write(self.session, user, obj_in.activity_id)
        dataset = self.add(obj_in, user)
        with self._unique_violation_as_conflict(obj_in.name):
            self.session.commit()
        self.session.refresh(dataset)
        return dataset

    def add(self, obj_in: DatasetCreate, user: AuthenticatedUser) -> Dataset:
        """Validate a new dataset and add it to the session without committing.

        Its default distribution, derivations and replacements are added with it.
        The caller commits, so an Activity and the Datasets it generated are saved
        together. A dataset that already exists in its context is refused with a
        409, and the transaction is rolled back.
        """
        validate_allowed_idps(obj_in.allowed_idps)
        obj_in.facility_name = normalise_facility_name(obj_in.facility_name)
        self._resolve_and_authorize_context(obj_in, user)

        origin = obj_in.origin
        self._reject_duplicate(
            name=obj_in.name,
            facility_name=obj_in.facility_name,
            experiment_id=obj_in.experiment_id,
            activity_id=obj_in.activity_id,
            origin=origin,
        )
        self._validate_references(obj_in)
        self._validate_replacements(
            obj_in.replaces,
            facility_name=obj_in.facility_name,
            experiment_id=obj_in.experiment_id,
            activity_id=obj_in.activity_id,
        )

        for derivation in obj_in.derived_from:
            self._validate_derivation(derivation)

        dataset = Dataset.model_validate(
            obj_in, update={"distributions": [], "origin": origin}
        )
        if obj_in.url:
            dataset.distributions.append(self._build_distribution(obj_in, obj_in.url))
        self.session.add(dataset)
        with self._unique_violation_as_conflict(obj_in.name):
            self.session.flush()

        assert dataset.id is not None
        for derivation in obj_in.derived_from:
            self.session.add(
                DatasetDerivation.model_validate(
                    derivation, update={"dataset": dataset.id}
                )
            )
        if obj_in.replaces:
            replacements.write_replaces(
                self.session, DatasetReplacement, dataset.id, set(obj_in.replaces)
            )
        return dataset

    def _resolve_and_authorize_context(
        self, obj_in: DatasetCreate, user: AuthenticatedUser
    ) -> None:
        """Validate the dataset's context (global / facility / experiment) and authorize the
        caller for it. Raises if the experiment or facility is missing, or the user holds
        none of its write roles."""
        if obj_in.experiment_id:
            if not obj_in.facility_name:
                raise FDSValidationError(
                    "Facility name is required when specifying an experiment_id"
                )
            experiment = self.session.exec(
                select(Experiment).where(
                    Experiment.facility_name == obj_in.facility_name,
                    Experiment.id == obj_in.experiment_id,
                )
            ).first()
            if not experiment:
                raise ResourceNotFoundError(
                    f"Experiment {obj_in.experiment_id} not found for facility {obj_in.facility_name}"
                )
        elif obj_in.facility_name:
            stmt = select(Facility).where(Facility.name == obj_in.facility_name)
            if not self.session.exec(stmt).first():
                raise FacilityNotFoundError(
                    f"Facility '{obj_in.facility_name}' not found"
                )
        check_create(self.session, user, obj_in.facility_name, obj_in.experiment_id)
        check_sets_write_roles(user, obj_in.write_roles)

    def _reject_duplicate(
        self,
        *,
        name: str,
        facility_name: str | None,
        experiment_id: str | None,
        activity_id: int | None,
        origin: str | None,
        exclude_id: int | None = None,
    ) -> None:
        """Reject an exact duplicate up front so a re-POST of an identical dataset
        reads as 409 (already exists) rather than the reference-overlap 422 that
        validation would raise first — a version trivially overlaps itself, which
        would otherwise mask the duplicate behind a misleading error."""
        duplicate = select(Dataset).where(
            Dataset.name == name,
            Dataset.facility_name == facility_name,
            Dataset.experiment_id == experiment_id,
        )
        if exclude_id is not None:
            duplicate = duplicate.where(Dataset.id != exclude_id)
        if activity_id is not None:
            duplicate = duplicate.where(Dataset.activity_id == activity_id)
        else:
            duplicate = duplicate.where(
                col(Dataset.activity_id).is_(None), Dataset.origin == origin
            )
        if self.session.exec(duplicate).first() is not None:
            raise ConflictError(f"Dataset '{name}' already exists in this context")

    def _validate_references(self, obj_in: DatasetCreate) -> None:
        """Enforce reference (geometry / calibration) write rules before any DB work."""
        for kind in REFERENCE_KINDS:
            ReferenceService(self.session, kind).validate_new_version(
                obj_in.facility_name,
                getattr(obj_in, kind.roles_attr),
                obj_in.applies_to,
                order=getattr(obj_in, kind.order_attr) if kind.order_attr else None,
                references=getattr(obj_in, kind.references_attr),
                experiment_id=obj_in.experiment_id,
            )

    def _validate_replacements(
        self,
        replaces: Sequence[int],
        *,
        facility_name: str | None,
        experiment_id: str | None,
        activity_id: int | None,
        dataset_id: int | None = None,
    ) -> None:
        """Check that a dataset may replace each dataset in ``replaces``: by the
        rules for any replacement, and by naming the Activity that generated it,
        which tells it apart from the datasets it replaces. ``dataset_id`` is the
        replacement's own id, None while registering it.
        """
        if not replaces:
            return
        if activity_id is None:
            raise FDSValidationError(
                "A dataset that replaces another must name the Activity that "
                "generated it in activity_id"
            )
        replacements.check_replaces(
            self.session,
            Dataset,
            DatasetReplacement,
            replaces,
            facility_name=facility_name,
            experiment_id=experiment_id,
            record_id=dataset_id,
        )

    def _build_distribution(self, obj_in: DatasetCreate, url: str) -> Distribution:
        """Build the default distribution for a dataset's ``url``."""
        return Distribution(
            url=url,
            group=obj_in.group,
            ref=obj_in.ref,
            conforms_to=obj_in.conforms_to,
            endpoint_url=obj_in.endpoint_url,
            region=obj_in.region,
            media_type=obj_in.media_type,
            format=obj_in.format,
            storage_options_type=obj_in.storage_options_type
            or derive_storage_options_type(obj_in.media_type, url),
            default_distribution=True,
        )

    def _validate_derivation(
        self, derivation: DatasetDerivationCreate, dataset_id: int | None = None
    ) -> None:
        """Validate an asserted upstream against the database."""
        if derivation.source_dataset_id is None:
            return
        if derivation.source_dataset_id == dataset_id:
            raise FDSValidationError("A dataset cannot be derived from itself")
        if not self.session.get(Dataset, derivation.source_dataset_id):
            raise ResourceNotFoundError(
                f"Dataset {derivation.source_dataset_id} not found"
            )
        # dataset_id is None while registering a dataset: it does not exist yet, so
        # nothing can derive from it and no cycle is reachable.
        if dataset_id is not None and self._derives_from(
            derivation.source_dataset_id, dataset_id
        ):
            raise FDSValidationError(
                f"Dataset {derivation.source_dataset_id} already derives from "
                f"dataset {dataset_id}, so neither can have been built from the "
                "other"
            )

    def _derives_from(self, dataset_id: int, ancestor_id: int) -> bool:
        """Whether ``ancestor_id`` is upstream of ``dataset_id``, at any depth.

        Walks the asserted derivations, ignoring upstreams that are not registered
        datasets since those are leaves. The visited set keeps the walk finite over
        data that already contains a cycle: the check stops new ones being
        asserted, it does not repair rows written before it existed.
        """
        seen: set[int] = set()
        frontier = [dataset_id]
        while frontier:
            current = frontier.pop()
            if current == ancestor_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            upstreams = self.session.exec(
                select(DatasetDerivation).where(
                    DatasetDerivation.dataset == current,
                    col(DatasetDerivation.source_dataset_id).is_not(None),
                )
            ).all()
            frontier.extend(
                link.source_dataset_id
                for link in upstreams
                if link.source_dataset_id is not None
            )
        return False

    def add_derivation(
        self,
        *,
        dataset_id: int,
        obj_in: DatasetDerivationCreate,
        user: AuthenticatedUser,
    ) -> DatasetDerivation:
        """Assert an upstream this dataset was derived from. Requires write access."""
        dataset = self.get_or_raise(dataset_id)
        check_write(dataset, self.session, user)
        self._validate_derivation(obj_in, dataset_id=dataset_id)

        link = DatasetDerivation.model_validate(obj_in, update={"dataset": dataset_id})
        self.session.add(link)
        self.session.commit()
        self.session.refresh(link)
        return link

    def remove_derivation(
        self, *, dataset_id: int, derivation_id: int, user: AuthenticatedUser
    ) -> bool:
        """Retract an asserted upstream. Requires write access."""
        dataset = self.get_or_raise(dataset_id)
        check_write(dataset, self.session, user)

        link = self.session.get(DatasetDerivation, derivation_id)
        if not link or link.dataset != dataset_id:
            raise ResourceNotFoundError(
                f"Derivation {derivation_id} not found for Dataset {dataset_id}"
            )
        self.session.delete(link)
        self.session.commit()
        return True

    def get_derivations(
        self,
        dataset_id: int,
        user: AuthenticatedUser,
        offset: int = 0,
        limit: int = 100,
    ) -> Sequence[DatasetDerivation]:
        """List the upstreams asserted for a dataset.

        Enforces read access to the *derived* dataset here rather than in the
        router, so a caller cannot reach a restricted dataset's provenance by
        going straight to the sub-resource.
        """
        self.get_readable_or_raise(dataset_id, user)
        statement = (
            select(DatasetDerivation)
            .where(DatasetDerivation.dataset == dataset_id)
            .order_by(col(DatasetDerivation.id))
            .offset(offset)
            .limit(limit)
        )
        return self.session.exec(statement).all()

    def get_lineage(
        self, dataset_id: int, user: AuthenticatedUser
    ) -> DatasetLineageNode:
        """Walk a dataset's asserted upstreams transitively.

        Only asserted derivations are followed. An Activity's inputs are not lineage on
        their own: PROV-DM makes a usage-and-generation chain necessary but not
        sufficient for derivation, so composing them would claim edges nobody
        asserted.

        Each dataset is expanded once. A repeat is emitted as a ``seen`` stub, so
        the walk terminates on a cycle and a shared ancestor is not duplicated
        down every path that reaches it. The response is therefore bounded by the
        number of distinct datasets reachable, with no depth limit needed.
        """
        dataset = self.get_readable_or_raise(dataset_id, user)
        return self._expand_lineage(dataset, user, expanded=set())

    def _expand_lineage(
        self, dataset: Dataset, user: AuthenticatedUser, expanded: set[int]
    ) -> DatasetLineageNode:
        """Build a node for ``dataset`` and recurse into each asserted upstream."""
        assert dataset.id is not None
        expanded.add(dataset.id)

        derivations = self.session.exec(
            select(DatasetDerivation)
            .where(DatasetDerivation.dataset == dataset.id)
            .order_by(col(DatasetDerivation.id))
        ).all()

        return DatasetLineageNode(
            dataset_id=dataset.id,
            name=dataset.name,
            derived_from=[
                self._lineage_upstream(derivation, user, expanded)
                for derivation in derivations
            ],
        )

    def _lineage_upstream(
        self,
        derivation: DatasetDerivation,
        user: AuthenticatedUser,
        expanded: set[int],
    ) -> DatasetLineageNode:
        """Turn one asserted derivation into a node, expanding it where possible."""
        if derivation.source_dataset_id is None:
            # An external or described-only upstream. FDS holds nothing further
            # about it, so it is always a leaf.
            return DatasetLineageNode(
                identifier=derivation.source_identifier,
                label=derivation.source_label,
                description=derivation.source_description,
            )

        source_id = derivation.source_dataset_id
        if source_id in expanded:
            return DatasetLineageNode(dataset_id=source_id, seen=True)

        upstream = self.session.get(Dataset, source_id)
        if upstream is None:
            return DatasetLineageNode(dataset_id=source_id, missing=True)

        try:
            check_read(upstream, self.session, user)
        except ForbiddenError:
            return DatasetLineageNode(dataset_id=source_id, restricted=True)

        return self._expand_lineage(upstream, user, expanded)

    def _persist(self, db_obj: Dataset, name: str) -> Dataset:
        """Add, commit (mapping a uniqueness violation to 409), refresh, and return."""
        self.session.add(db_obj)
        with self._unique_violation_as_conflict(name):
            self.session.commit()
        self.session.refresh(db_obj)
        return db_obj

    @contextmanager
    def _unique_violation_as_conflict(self, name: str) -> Iterator[None]:
        """Roll back on an integrity error raised inside, and raise a uniqueness
        violation as a 409 for the dataset ``name``."""
        try:
            yield
        except IntegrityError as e:
            self.session.rollback()
            if not isinstance(e.orig, UniqueViolation):
                raise
            raise ConflictError(
                f"Dataset '{name}' already exists in this context"
            ) from e

    def update(
        self, *, id: int, obj_in: DatasetUpdate, user: AuthenticatedUser
    ) -> Dataset:
        """
        Update a dataset. Resolves by ID internally.
        """
        db_obj = self.get_or_raise(id)
        check_write(db_obj, self.session, user)

        if obj_in.facility_name is not None:
            obj_in.facility_name = normalise_facility_name(obj_in.facility_name)

        # Prevent changing context during update
        sent = obj_in.model_fields_set
        if "facility_name" in sent and obj_in.facility_name != db_obj.facility_name:
            raise ForbiddenError("Cannot move a dataset between facility contexts")
        if "experiment_id" in sent and obj_in.experiment_id != db_obj.experiment_id:
            raise ForbiddenError("Cannot move a dataset between experiments")

        # Validate updated policy fields against the resulting effective state.
        # Use incoming value if provided, else fall back to the stored value.
        update_data = obj_in.model_dump(exclude_unset=True)
        if "name" in update_data and update_data["name"] is None:
            raise FDSValidationError("Dataset name cannot be null")
        check_policy_update(user, db_obj, update_data)
        check_activity_change(
            self.session,
            user,
            db_obj.activity_id,
            update_data.get("activity_id", db_obj.activity_id),
        )

        self._reject_duplicate(
            name=update_data.get("name", db_obj.name),
            facility_name=update_data.get("facility_name", db_obj.facility_name),
            experiment_id=update_data.get("experiment_id", db_obj.experiment_id),
            activity_id=update_data.get("activity_id", db_obj.activity_id),
            origin=db_obj.origin,
            exclude_id=id,
        )

        # Re-validate reference resources against the merged state.
        effective_applies_to = update_data.get("applies_to", db_obj.applies_to)
        for kind in REFERENCE_KINDS:
            effective_roles = update_data.get(
                kind.roles_attr, getattr(db_obj, kind.roles_attr)
            )
            effective_references = update_data.get(
                kind.references_attr, getattr(db_obj, kind.references_attr)
            )
            effective_order = (
                update_data.get(kind.order_attr, getattr(db_obj, kind.order_attr))
                if kind.order_attr
                else None
            )
            ReferenceService(self.session, kind).validate_new_version(
                db_obj.facility_name,
                effective_roles,
                effective_applies_to,
                order=effective_order,
                references=effective_references,
                experiment_id=db_obj.experiment_id,
                exclude_id=db_obj.id,
            )

        # Re-check the replacements against the merged state, so the Activity
        # cannot be cleared from a dataset that replaces another.
        if update_data.keys() & {"replaces", "activity_id"}:
            assert db_obj.id is not None
            wanted = (
                set(update_data["replaces"] or [])
                if "replaces" in update_data
                else replacements.replaced_ids(
                    self.session, DatasetReplacement, db_obj.id
                )
            )
            self._validate_replacements(
                sorted(wanted),
                facility_name=db_obj.facility_name,
                experiment_id=db_obj.experiment_id,
                activity_id=update_data.get("activity_id", db_obj.activity_id),
                dataset_id=db_obj.id,
            )
            # ``replaces`` is kept in the datasetreplacement table, not on the
            # dataset row, so the update below skips it and the links are
            # written here.
            if "replaces" in update_data:
                replacements.write_replaces(
                    self.session, DatasetReplacement, db_obj.id, wanted
                )

        db_obj.sqlmodel_update(update_data)
        return self._persist(db_obj, db_obj.name)

    def delete(self, id: int, user: AuthenticatedUser) -> bool:
        """
        Delete a dataset with authorization.
        """
        db_obj = self.get_or_raise(id)
        check_write(db_obj, self.session, user)
        self._reject_if_upstream(id)
        return self.delete_unchecked(id)

    def _reject_if_upstream(self, id: int) -> None:
        dependants = self.session.exec(
            select(DatasetDerivation.dataset).where(
                DatasetDerivation.source_dataset_id == id
            )
        ).all()
        if dependants:
            unique = sorted(set(dependants))
            listed = ", ".join(str(d) for d in unique)
            one = len(unique) == 1
            noun = "dataset" if one else "datasets"
            derivation = "That derivation" if one else "Those derivations"
            raise ConflictError(
                f"Dataset {id} is an asserted source for {noun} {listed}. "
                f"{derivation} would be deleted with it."
            )

    def get_datasets_for_facility(
        self,
        facility_name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        scope: FacilityScope = FacilityScope.ALL,
        offset: int = 0,
        limit: int = 100,
        name: str | None = None,
        properties: list[str] | None = None,
        experiment_properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        activity_id: int | None = None,
        experiment_id_prefix: str | None = None,
        include_replaced: bool = False,
    ) -> Sequence[Dataset]:
        """
        Get datasets hosted by a facility, filtering by access.

        ``scope`` narrows the listing: ``ALL`` returns facility-level and
        experiment-level datasets together, ``FACILITY`` only those belonging to the
        facility as a whole rather than to any one experiment, ``EXPERIMENT`` only those
        attached to one of the facility's experiments.

        ``properties`` filters on each dataset's own properties;
        ``experiment_properties`` on those of its parent experiment, which answers questions
        spanning both levels (e.g. equilibrium datasets from experiments that had ELMs).
        Since facility-level datasets have no experiment, combining ``experiment_properties``
        with ``scope=FACILITY`` matches nothing. A dataset that ``user`` may read a
        replacement of is listed only with ``include_replaced``.
        """
        return self._list(
            user,
            facility_name=facility_name,
            scope=scope,
            offset=offset,
            limit=limit,
            name=name,
            properties=properties,
            experiment_properties=experiment_properties,
            activity_type=activity_type,
            source=source,
            activity_id=activity_id,
            experiment_id_prefix=experiment_id_prefix,
            include_replaced=include_replaced,
        )

    def get_datasets_for_experiment(
        self,
        experiment_id: str,
        facility_name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        offset: int = 0,
        limit: int = 100,
        name: str | None = None,
        properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        activity_id: int | None = None,
        include_replaced: bool = False,
    ) -> Sequence[Dataset]:
        """
        Get all datasets for a specific experiment (scoped by facility name). A dataset
        that ``user`` may read a replacement of is listed only with
        ``include_replaced``.
        """
        return self._list(
            user,
            facility_name=facility_name,
            experiment_id=experiment_id,
            offset=offset,
            limit=limit,
            name=name,
            properties=properties,
            activity_type=activity_type,
            source=source,
            activity_id=activity_id,
            include_replaced=include_replaced,
        )

    def to_read_model(
        self,
        dataset: Dataset,
        include_storage_options: bool = False,
        user: AuthenticatedUser | None = None,
        include_geometry: bool = False,
        include_calibration: bool = False,
        include_annotations: bool = False,
    ) -> DatasetRead:
        """``to_read_models`` for a single dataset."""
        return self.to_read_models(
            [dataset],
            include_storage_options=include_storage_options,
            user=user,
            include_geometry=include_geometry,
            include_calibration=include_calibration,
            include_annotations=include_annotations,
        )[0]

    def _read_model(
        self,
        dataset: Dataset,
        distributions: list[Distribution],
        access_level: AccessLevel,
        activity: ActivitySummary | None,
        replacements: tuple[list[int], list[int]],
    ) -> DatasetRead:
        """``dataset`` as a DatasetRead, its default distribution's fields inlined.

        ``activity`` is passed in rather than read from ``dataset``, whose
        ``activity`` is the ORM relationship: reading it would load each row's
        Activity separately.
        """
        default_dist = next((d for d in distributions if d.default_distribution), None)
        return DatasetRead.model_validate(
            dataset,
            update={
                "url": default_dist.url if default_dist else None,
                "group": default_dist.group if default_dist else None,
                "ref": default_dist.ref if default_dist else None,
                "conforms_to": default_dist.conforms_to if default_dist else None,
                "media_type": default_dist.media_type if default_dist else None,
                "format": default_dist.format if default_dist else None,
                "distributions": [
                    DistributionRead.model_validate(d) for d in distributions
                ]
                or None,
                "effective_access_level": access_level,
                "activity": activity,
                "replaces": replacements[0] or None,
                "replaced_by": replacements[1] or None,
            },
        )

    def to_dcat(
        self,
        dataset: Dataset,
        base_url: str,
        *,
        include_geometry: bool = False,
        include_calibration: bool = False,
        include_annotations: bool = False,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> dict[str, Any]:
        """Build the dataset's DCAT/JSON-LD document, resolving the requested
        related datasets (geometry, calibration, properties) into qualified
        relations."""
        enriched = self.to_read_model(
            dataset,
            user=user,
            include_geometry=include_geometry,
            include_calibration=include_calibration,
            include_annotations=include_annotations,
        )
        return map_dataset_to_dcat(
            dataset,
            base_url,
            geometry=enriched.geometry if include_geometry else None,
            calibration=enriched.calibration if include_calibration else None,
            annotations=enriched.annotations if include_annotations else None,
            activity_inputs=(
                readable_only(self.session, dataset.activity.input_datasets, user)
                if dataset.activity
                else []
            ),
            replaces=enriched.replaces or [],
            replaced_by=enriched.replaced_by or [],
            activity_sources=readable_activity_sources(
                self.session, [dataset.activity], user
            ),
        )

    def to_dcat_listing(
        self,
        datasets: Sequence[Dataset],
        base_url: str,
        *,
        include_geometry: bool = False,
        include_calibration: bool = False,
        include_annotations: bool = False,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> dict[str, Any]:
        """A page of a dataset listing as one JSON-LD document.

        Its ``@graph`` holds each dataset's ``dcat:Dataset`` node, in order,
        without FDS's record of it. The Activities, distributions and derivations
        the nodes describe, and the related datasets asked for, are loaded for
        all the datasets at once, and each Activity lists only the inputs
        ``user`` may read.
        """
        self._load_jsonld_relations(datasets)
        enriched = self.to_read_models(
            datasets,
            user=user,
            include_geometry=include_geometry,
            include_calibration=include_calibration,
            include_annotations=include_annotations,
        )
        inputs = readable_activity_inputs(self.session, datasets, user)
        sources = readable_activity_sources(
            self.session, [d.activity for d in datasets], user
        )
        return {
            "@context": generate_context(),
            "@graph": [
                dataset_node(
                    dataset,
                    base_url,
                    geometry=model.geometry if include_geometry else None,
                    calibration=model.calibration if include_calibration else None,
                    annotations=model.annotations if include_annotations else None,
                    activity_inputs=activity_inputs,
                    replaces=model.replaces or [],
                    replaced_by=model.replaced_by or [],
                    activity_sources=sources,
                )
                for dataset, model, activity_inputs in zip(
                    datasets, enriched, inputs, strict=True
                )
            ],
        }

    def _load_jsonld_relations(self, datasets: Sequence[Dataset]) -> None:
        """Load what the JSON-LD of ``datasets`` reads, for all of them at once.

        Mapping a dataset follows its Activity, distributions and derivations, and
        the Activity's agents, instruments and inputs. Left to load as the mapping reaches
        them, each would cost a statement per dataset.
        """
        ids = [dataset.id for dataset in datasets]
        if not ids:
            return
        self.session.exec(
            select(Dataset)
            .where(col(Dataset.id).in_(ids))
            .options(
                selectinload(_attribute(Dataset.distributions)),
                selectinload(_attribute(Dataset.derivations)),
                *activity_node_loads(Dataset.activity),
            )
        ).all()

    def readable_read_models(
        self,
        groups: Sequence[Sequence[Dataset]],
        user: AuthenticatedUser | None,
        include_storage_options: bool = False,
    ) -> list[list[DatasetRead]]:
        """Each group's datasets that ``user`` may read, as read models, in order.
        A dataset in several groups is checked and built once."""
        distinct = {dataset.id: dataset for group in groups for dataset in group}
        readable = readable_only(
            self.session, list(distinct.values()), user or ANONYMOUS_USER
        )
        built = self.to_read_models(
            readable, include_storage_options=include_storage_options, user=user
        )
        models = {d.id: model for d, model in zip(readable, built, strict=True)}
        return [[models[d.id] for d in group if d.id in models] for group in groups]

    def _reference_read_models(
        self,
        datasets: Sequence[Dataset],
        kinds: Sequence[ReferenceKind],
        include_storage_options: bool,
        user: AuthenticatedUser | None,
    ) -> list[dict[str, list[DatasetRead] | None]]:
        """Each dataset's references of ``kinds`` as deduped read models by kind
        name; ``None`` where it declares none or has no resolvable experiment.

        Resolution is anchored to the dataset's own experiment. A resolved version's
        own references (calibrated geometry: a geometry version carrying
        ``calibration_references``) resolve at that same experiment, unless the version
        is one of its own ancestors, which breaks cycles. The whole page resolves
        together, and every version is built in one ``to_read_models`` call.
        """
        experiments = self._experiments_with_references(datasets, kinds)
        services = {
            kind.name: ReferenceService(self.session, kind) for kind in REFERENCE_KINDS
        }
        for service in services.values():
            service.load(
                {experiment.facility_name for experiment in experiments.values()}
            )

        roots: list[dict[str, list[_Reference]]] = [{} for _ in datasets]
        pending = [
            _Pending(root, kind.name, versions, experiment, frozenset())
            for dataset, root in zip(datasets, roots, strict=True)
            if (
                experiment := experiments.get(
                    (dataset.facility_name, dataset.experiment_id)
                )
            )
            is not None
            for kind in kinds
            if (versions := services[kind.name].resolve_references(dataset, experiment))
        ]
        served = self._follow_references(pending, services, user)
        built = self.to_read_models(
            list(served.values()),
            include_storage_options=include_storage_options,
            user=user,
        )
        models = dict(zip(served, built, strict=True))
        return [
            {
                kind.name: _assemble(root[kind.name], models)
                if kind.name in root
                else None
                for kind in kinds
            }
            for root in roots
        ]

    def _experiments_with_references(
        self, datasets: Sequence[Dataset], kinds: Sequence[ReferenceKind]
    ) -> dict[tuple[str | None, str | None], Experiment]:
        """The experiments of the ``datasets`` that declare references of ``kinds``, by
        facility and id, in one query."""
        keys = {
            (dataset.facility_name, dataset.experiment_id)
            for dataset in datasets
            if dataset.experiment_id
            and any(getattr(dataset, kind.references_attr) for kind in kinds)
        }
        if not keys:
            return {}
        statement = select(Experiment).where(
            tuple_(Experiment.facility_name, Experiment.id).in_(keys)
        )
        return {
            (experiment.facility_name, experiment.id): experiment
            for experiment in self.session.exec(statement)
        }

    def _follow_references(
        self,
        pending: list[_Pending],
        services: dict[str, ReferenceService],
        user: AuthenticatedUser | None,
    ) -> dict[int | None, Dataset]:
        """Place each pending version ``user`` may read, then follow its own
        references, until none are left; the versions placed, by id.

        Each level of nesting is checked for access in one batch, so only
        versions reached through readable ones are checked.
        """
        checked: set[int | None] = set()
        readable: set[int | None] = set()
        served: dict[int | None, Dataset] = {}
        while pending:
            unchecked = {
                version.id: version
                for each in pending
                for version in each.versions
                if version.id not in checked
            }
            checked |= unchecked.keys()
            readable |= {
                version.id
                for version in readable_only(
                    self.session, list(unchecked.values()), user or ANONYMOUS_USER
                )
            }
            following: list[_Pending] = []
            for each in pending:
                kept = {v.id: v for v in each.versions if v.id in readable}
                if not kept:
                    continue
                served |= kept
                references = [_Reference(version) for version in kept.values()]
                each.into[each.kind_name] = references
                for reference in references:
                    if reference.version.id in each.ancestors:
                        continue
                    ancestors = each.ancestors | {reference.version.id}
                    for kind in REFERENCE_KINDS:
                        service = services[kind.name]
                        versions = service.resolve_references(
                            reference.version, each.experiment
                        )
                        if versions:
                            following.append(
                                _Pending(
                                    reference.nested,
                                    kind.name,
                                    versions,
                                    each.experiment,
                                    ancestors,
                                )
                            )
            pending = following
        return served

    def to_read_models(
        self,
        datasets: Sequence[Dataset],
        include_storage_options: bool = False,
        user: AuthenticatedUser | None = None,
        include_geometry: bool = False,
        include_calibration: bool = False,
        include_annotations: bool = False,
    ) -> list[DatasetRead]:
        """
        Converts Dataset ORM objects to DatasetRead DTOs, including the effective
        access level. The default distribution's fields are inlined, every
        distribution is listed, and each read includes a summary of the Activity
        that generated its dataset. Distributions, policies, Activities and storage
        credentials, and references and annotations when included, are each
        resolved for all the datasets at once. ``include_geometry`` /
        ``include_calibration`` resolve each dataset's ``geometry_references`` /
        ``calibration_references`` to their applicable versions.
        """
        distributions = self._distributions_of(datasets)
        policies = get_effective_policies(datasets, self.session)
        activities = activity_summaries(
            self.session, (d.activity_id for d in datasets), user or ANONYMOUS_USER
        )
        links = replacements.replaces_and_replaced_by(
            self.session, Dataset, DatasetReplacement, datasets, user
        )
        models = [
            self._read_model(
                dataset,
                distributions[dataset.id],
                policy.access_level,
                activities.get(dataset.activity_id) if dataset.activity_id else None,
                links.get(dataset.id, ([], [])),
            )
            for dataset, policy in zip(datasets, policies, strict=True)
        ]
        if include_storage_options and user:
            models = self.enrich_with_storage_options(models, user)
        kinds = [
            kind
            for kind, included in (
                (GEOMETRY, include_geometry),
                (CALIBRATION, include_calibration),
            )
            if included
        ]
        if kinds:
            references = self._reference_read_models(
                datasets, kinds, include_storage_options, user
            )
            for model, resolved in zip(models, references, strict=True):
                for kind in kinds:
                    setattr(model, kind.name, resolved[kind.name])
        if include_annotations:
            annotations = self.readable_read_models(
                AnnotationService(self.session).for_datasets(
                    datasets, user=user or ANONYMOUS_USER
                ),
                user,
                include_storage_options=include_storage_options,
            )
            for model, resolved in zip(models, annotations, strict=True):
                model.annotations = resolved or None
        return models

    def _distributions_of(
        self, datasets: Sequence[Dataset]
    ) -> defaultdict[int | None, list[Distribution]]:
        """The distributions of ``datasets`` by dataset id, in one query."""
        by_dataset: defaultdict[int | None, list[Distribution]] = defaultdict(list)
        ids = [d.id for d in datasets]
        if ids:
            for distribution in self.session.exec(
                select(Distribution)
                .where(col(Distribution.dataset_id).in_(ids))
                .order_by(col(Distribution.id))
            ):
                by_dataset[distribution.dataset_id].append(distribution)
        return by_dataset

    def enrich_with_storage_options(
        self, read_models: list[DatasetRead], user: AuthenticatedUser
    ) -> list[DatasetRead]:
        """
        Batch-injects opener-ready ``storage_options`` into DatasetRead models.

        Public datasets receive anonymous options directly. Non-public datasets
        go through credential vending via FileAccessService, rendered exactly
        as the bulk credentials endpoint renders them.
        """
        if not read_models:
            return read_models

        public = [
            m for m in read_models if m.effective_access_level == AccessLevel.PUBLIC
        ]
        non_public = [
            m for m in read_models if m.effective_access_level != AccessLevel.PUBLIC
        ]

        for model in public:
            default_dist = self._default_distribution(model)
            if not model.url or default_dist is None:
                continue
            target_type = default_dist.storage_options_type
            endpoint_url = default_dist.endpoint_url
            model.storage_options = anonymous_storage_options(
                model.url,
                target_type,
                endpoint_url=endpoint_url,
                region=default_dist.region or self._region_for_endpoint(endpoint_url),
                account_name=self._account_for_endpoint(endpoint_url),
            )
            if model.storage_options is None and target_type is not None:
                logger.warning("storage_options.unavailable", url=model.url)

        credentialed_urls = [m.url for m in non_public if m.url]
        if credentialed_urls:
            manifest = FileAccessService(self.session).generate_session_credentials(
                user=user,
                request=CredentialRequest(data_urls=credentialed_urls),
                include_storage_options=True,
            )
            for model in non_public:
                if model.url and (cred := manifest.resource_map.get(model.url)):
                    model.storage_options = cred.storage_options

        return read_models

    @staticmethod
    def _default_distribution(model: DatasetRead) -> DistributionRead | None:
        return next(
            (d for d in (model.distributions or []) if d.default_distribution),
            None,
        )

    @staticmethod
    def _region_for_endpoint(endpoint_url: str | None) -> str | None:
        pc = config.storage_provider("s3", endpoint_url)
        return pc.region if isinstance(pc, S3StorageProvider) else None

    @staticmethod
    def _account_for_endpoint(endpoint_url: str | None) -> str | None:
        pc = config.storage_provider("azure", endpoint_url)
        return pc.storage_account if isinstance(pc, AzureStorageProvider) else None
