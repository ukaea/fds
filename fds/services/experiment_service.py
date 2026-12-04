from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, distinct, func, select, tuple_

from fds.auth.access_control import (
    check_create,
    check_policy_update,
    check_read,
    check_write,
    get_effective_policies,
    validate_allowed_idps,
)
from fds.auth.permissions import check_sets_write_roles
from fds.core.naming import normalise_facility_name
from fds.core.timeutils import as_utc
from fds.models.available_properties import (
    AvailableProperties,
    PropertyValue,
    PropertyValues,
)
from fds.models.experiment import (
    Experiment,
    ExperimentCreate,
    ExperimentRead,
    ExperimentUpdate,
)
from fds.models.facility import Facility
from fds.models.identity import ANONYMOUS_USER, AuthenticatedUser
from fds.services.annotation_service import AnnotationService
from fds.services.available_properties import DEFAULT_MAX_VALUES, available_properties
from fds.services.base_service import BaseService
from fds.services.dataset_service import DatasetService
from fds.services.exceptions import (
    ConflictError,
    FacilityNotFoundError,
    FDSValidationError,
    ResourceNotFoundError,
)
from fds.services.filters import (
    property_clauses,
    property_conditions,
    property_rows,
    value_text,
)
from fds.services.jsonld import map_experiment_to_dcat
from fds.services.reference_service import REFERENCE_KINDS, ReferenceService
from fds.services.visibility import read_page, summarised_clause

# Tolerance (seconds) when checking an explicit duration against the
# started_at/ended_at interval, so a whole-second duration is not rejected against a
# sub-second-precise interval.
_DURATION_TOLERANCE_S = 1.0


def validate_temporal_fields(
    started_at: datetime | None,
    ended_at: datetime | None,
    duration: float | None,
) -> None:
    """
    Enforce internal consistency of an experiment's temporal fields.

    All three are optional, but when combinations are over-determined they must
    agree: an experiment cannot end without starting, cannot end before it starts, cannot
    have a negative duration, and an explicit duration must match the start/end
    interval.
    """
    if ended_at is not None and started_at is None:
        raise FDSValidationError("ended_at requires started_at to be set.")

    started_at = as_utc(started_at)
    ended_at = as_utc(ended_at)

    if started_at is not None and ended_at is not None and ended_at < started_at:
        raise FDSValidationError("ended_at must not be before started_at.")

    if duration is not None and duration < 0:
        raise FDSValidationError("duration must not be negative.")

    if started_at is not None and ended_at is not None and duration is not None:
        interval = (ended_at - started_at).total_seconds()
        if abs(interval - duration) > _DURATION_TOLERANCE_S:
            raise FDSValidationError(
                f"duration ({duration}s) is inconsistent with the "
                f"started_at/ended_at interval ({interval}s)."
            )


class ExperimentService(BaseService[Experiment, ExperimentCreate, ExperimentUpdate]):
    def __init__(self, session: Session):
        super().__init__(Experiment, session)

    def create(
        self,
        obj_in: ExperimentCreate,
        user: AuthenticatedUser,
        expected_facility_name: str | None = None,
    ) -> Experiment:
        """
        Create a new experiment. Enforces the facility's write roles and context consistency.
        """
        target_facility_name = normalise_facility_name(obj_in.facility_name)
        expected_facility_name = normalise_facility_name(expected_facility_name)

        if expected_facility_name:
            if target_facility_name and target_facility_name != expected_facility_name:
                raise ConflictError(
                    f"Facility in context ({expected_facility_name}) does not match facility in body ({target_facility_name})"
                )
            target_facility_name = expected_facility_name

        if not target_facility_name:
            raise FDSValidationError(
                "Facility name is required for experiment creation."
            )

        # Validate the issuer list before any DB work
        validate_allowed_idps(obj_in.allowed_idps)
        validate_temporal_fields(
            obj_in.started_at,
            obj_in.ended_at,
            obj_in.duration,
        )

        check_create(self.session, user, target_facility_name)
        check_sets_write_roles(user, obj_in.write_roles)

        # Verify the facility exists before creating the experiment
        statement = select(Facility).where(Facility.name == target_facility_name)
        if not self.session.exec(statement).first():
            raise FacilityNotFoundError(f"Facility '{target_facility_name}' not found")

        db_obj = Experiment.model_validate(
            obj_in, update={"facility_name": target_facility_name}
        )

        self.session.add(db_obj)
        try:
            self.session.commit()
        except IntegrityError as e:
            self.session.rollback()
            raise ConflictError(
                f"Experiment '{obj_in.id}' already exists for facility '{target_facility_name}'"
            ) from e
        self.session.refresh(db_obj)
        return db_obj

    def get(self, id: Any) -> Experiment | None:
        """
        Get an experiment by its composite primary key as (facility_name, experiment_id).
        """
        if not isinstance(id, tuple) or len(id) != 2:
            raise FDSValidationError(
                "ExperimentService.get requires a composite key tuple (facility_name, experiment_id)."
            )
        facility_name, experiment_id = id

        statement = select(Experiment).where(
            Experiment.id == experiment_id,
            Experiment.facility_name == normalise_facility_name(facility_name),
        )
        return self.session.exec(statement).first()

    def _resolve_experiment(self, experiment_id: str, facility_name: str) -> Experiment:
        """
        Internal helper: resolves a facility name and experiment ID to an Experiment object.
        Raises FacilityNotFoundError or ResourceNotFoundError.
        """
        facility = self.session.exec(
            select(Facility).where(
                Facility.name == normalise_facility_name(facility_name)
            )
        ).first()
        if not facility:
            raise FacilityNotFoundError(f"Facility '{facility_name}' not found")

        experiment = self.get((facility_name, experiment_id))
        if not experiment:
            raise ResourceNotFoundError(
                f"Experiment '{experiment_id}' not found for facility '{facility_name}'"
            )
        return experiment

    def get_by_facility_name(
        self, experiment_id: str, facility_name: str, user: AuthenticatedUser
    ) -> Experiment:
        """
        Retrieve a single experiment by facility name and experiment ID.
        Resolves the facility, fetches the experiment, and enforces read access.
        """
        experiment = self._resolve_experiment(experiment_id, facility_name)
        check_read(experiment, self.session, user)
        return experiment

    def get_multi_by_facility_name(
        self,
        facility_name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        offset: int = 0,
        limit: int = 100,
        properties: list[str] | None = None,
        minimums: list[str] | None = None,
        maximums: list[str] | None = None,
        id_prefix: str | None = None,
    ) -> Sequence[Experiment]:
        """
        Retrieve all experiments for a given facility by its name.

        ``properties`` filters on entries in ``scientific_metadata``;
        several must all be present (see ``fds.services.filters``).
        ``id_prefix`` keeps the experiments whose ID starts with it.
        """
        facility = normalise_facility_name(facility_name) or ""
        statement = (
            select(Experiment)
            .where(
                *self._metadata_clauses(
                    facility, properties, minimums, maximums, id_prefix
                )
            )
            .order_by(
                col(Experiment.started_at).desc().nullslast(), col(Experiment.id).desc()
            )
        )
        return read_page(
            self.session, Experiment, statement, user, offset=offset, limit=limit
        )

    def _metadata_clauses(
        self,
        facility: str,
        properties: list[str] | None,
        minimums: list[str] | None,
        maximums: list[str] | None,
        id_prefix: str | None = None,
    ) -> list[Any]:
        """The scope a filter describes, before access is applied.

        Shared by the listing and the properties so the two cannot drift: a count
        that does not match the rows it counts is worse than no count.
        """
        clauses = [
            Experiment.facility_name == facility,
            *property_clauses(Experiment, properties, minimums, maximums),
        ]
        if id_prefix:
            clauses.append(col(Experiment.id).startswith(id_prefix, autoescape=True))
        return clauses

    def _readable_scope(
        self,
        facility_name: str,
        user: AuthenticatedUser,
        properties: list[str] | None = None,
        minimums: list[str] | None = None,
        maximums: list[str] | None = None,
        id_prefix: str | None = None,
    ) -> list[Any]:
        """The filtered scope of a summary, restricted to experiments this caller may
        read."""
        facility = normalise_facility_name(facility_name) or ""
        if not self.session.exec(
            select(Facility).where(Facility.name == facility)
        ).first():
            raise FacilityNotFoundError(f"Facility '{facility_name}' not found")

        where = self._metadata_clauses(
            facility, properties, minimums, maximums, id_prefix
        )
        scope = select(Experiment).where(*where)
        where.append(summarised_clause(self.session, Experiment, user, scope))
        return where

    def property_values(
        self,
        facility_name: str,
        name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        query: str | None = None,
        limit: int = 50,
    ) -> PropertyValues:
        """The values at one path, with counts, for a vocabulary too big to list.

        Searched here rather than in the client: a facility's `objective` runs to
        hundreds of values several hundred characters long, and shipping all of
        them to filter in a browser wastes the bandwidth the cap exists to save.
        """
        if not 1 <= limit <= 500:
            raise FDSValidationError(f"limit must be between 1 and 500, got {limit}.")

        where = self._readable_scope(facility_name, user)
        rows, of_experiment = property_rows(Experiment)
        value = value_text(col(rows.value))
        conditions = [*where, col(rows.path) == name, value.is_not(None)]
        if query:
            conditions.append(value.ilike(f"%{query}%"))

        records = func.count(
            distinct(tuple_(col(Experiment.facility_name), col(Experiment.id)))
        )
        # Counted over the groups before the limit applies, so it is every
        # distinct value, not just those returned.
        distinct_values = func.count().over()
        found = self.session.exec(
            select(value, records, distinct_values)
            .select_from(Experiment)
            .join(rows, of_experiment)
            .where(*conditions)
            .group_by(value)
            .order_by(records.desc(), value)
            .limit(limit)
        ).all()

        return PropertyValues(
            name=name,
            distinct=found[0][2] if found else 0,
            values=[
                PropertyValue(value=value, records=records)
                for value, records, _ in found
            ],
        )

    def available_properties(
        self,
        facility_name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        properties: list[str] | None = None,
        minimums: list[str] | None = None,
        maximums: list[str] | None = None,
        max_values: int = DEFAULT_MAX_VALUES,
        id_prefix: str | None = None,
        include_constant: bool = False,
    ) -> AvailableProperties:
        """The properties a facility's experiments carry, for building a filter.

        Scoped by the same ``properties`` filter as the listing, so ``total``
        counts the matching experiments this caller may read.
        """
        where = self._readable_scope(
            facility_name, user, properties, minimums, maximums, id_prefix
        )
        return available_properties(
            self.session,
            Experiment,
            where=where,
            conditions=property_conditions(properties, minimums, maximums),
            max_values=max_values,
            include_constant=include_constant,
        )

    def update(
        self,
        *,
        experiment_id: str,
        facility_name: str,
        obj_in: ExperimentUpdate,
        user: AuthenticatedUser,
    ) -> Experiment:
        """
        Update an experiment. Resolves internally and enforces permission checks.
        """
        db_obj = self._resolve_experiment(experiment_id, facility_name)

        check_write(db_obj, self.session, user)

        update_data = obj_in.model_dump(exclude_unset=True)
        check_policy_update(user, db_obj, update_data)
        validate_temporal_fields(
            update_data.get("started_at", db_obj.started_at),
            update_data.get("ended_at", db_obj.ended_at),
            update_data.get("duration", db_obj.duration),
        )

        # Handle facility change - this is complex with composite PKs, effectively a move/copy
        # For now, we disallow changing facility_name/facility_id via update as it changes the PK
        if "facility_name" in update_data:
            raise ConflictError(
                "Cannot change facility context of an existing experiment via update."
            )

        db_obj.sqlmodel_update(update_data)
        self.session.add(db_obj)

        # A started_at change can shift coverage into another version's window;
        # re-validate every kind against the new value before committing.
        if "started_at" in update_data:
            try:
                for kind in REFERENCE_KINDS:
                    ReferenceService(self.session, kind).validate_facility_coverage(
                        db_obj.facility_name
                    )
            except FDSValidationError:
                self.session.rollback()
                raise

        self.session.commit()
        self.session.refresh(db_obj)
        return db_obj

    def delete(
        self,
        experiment_id: str,
        user: AuthenticatedUser,
        facility_name: str,
    ) -> bool:
        """
        Delete an experiment with authentication.
        """
        experiment = self._resolve_experiment(experiment_id, facility_name)

        check_write(experiment, self.session, user)

        # Block deletion of an experiment that a reference-resource version depends on.
        for kind in REFERENCE_KINDS:
            ReferenceService(self.session, kind).check_experiment_removable(
                experiment.facility_name, experiment_id
            )

        self.session.delete(experiment)
        self.session.commit()
        return True

    def to_read_model(
        self,
        experiment: Experiment,
        include_facility: bool = False,
        include_annotations: bool = False,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> "ExperimentRead":
        """``to_read_models`` for a single experiment."""
        return self.to_read_models(
            [experiment],
            include_facility=include_facility,
            include_annotations=include_annotations,
            user=user,
        )[0]

    def to_read_models(
        self,
        experiments: Sequence[Experiment],
        include_facility: bool = False,
        include_annotations: bool = False,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> list[ExperimentRead]:
        """
        Converts Experiment ORM objects to ExperimentRead DTOs, optionally including the full facility object.
        Centralises the presentation logic for experiments. The experiments' policies, and
        their facilities and annotations when included, are each resolved in one go. When
        ``include_annotations`` is set, resolves each experiment's experiment-frame and
        facility-frame properties, frame-scoped, so no dataset-frame properties
        leak in.
        """
        policies = get_effective_policies(experiments, self.session)
        facilities: dict[str, Facility] = {}
        if include_facility:
            names = {experiment.facility_name for experiment in experiments}
            statement = select(Facility).where(col(Facility.name).in_(names))
            facilities = {d.name: d for d in self.session.exec(statement)}
        annotations = (
            DatasetService(self.session).readable_read_models(
                AnnotationService(self.session).for_experiments(experiments, user=user),
                user,
            )
            if include_annotations
            else [[] for _ in experiments]
        )
        read_models = []
        for experiment, policy, experiment_annotations in zip(
            experiments, policies, annotations, strict=True
        ):
            read_model = ExperimentRead.model_validate(
                experiment,
                update={
                    # Set here, as validation would otherwise load experiment.facility,
                    # a query per experiment.
                    "facility": facilities.get(experiment.facility_name),
                    "effective_access_level": policy.access_level,
                },
            )
            read_model.annotations = experiment_annotations or None
            read_models.append(read_model)
        return read_models

    def to_dcat(
        self,
        experiment: Experiment,
        base_url: str,
        *,
        include_annotations: bool = False,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> dict[str, Any]:
        """Build the experiment's DCAT/JSON-LD document, resolving its annotations into
        qualified relations."""
        enriched = self.to_read_model(
            experiment, include_annotations=include_annotations, user=user
        )
        return map_experiment_to_dcat(
            experiment,
            base_url,
            annotations=enriched.annotations if include_annotations else None,
        )
