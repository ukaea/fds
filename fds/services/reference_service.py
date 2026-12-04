from collections.abc import Iterable
from dataclasses import dataclass

from sqlmodel import Session, col, select

from fds.models.coverage import Coverage
from fds.models.dataset import Dataset
from fds.models.experiment import Experiment
from fds.services.coverage import CoverageMatcher, as_coverage
from fds.services.exceptions import FDSValidationError


@dataclass(frozen=True)
class ReferenceKind:
    """The ``Dataset`` attributes naming the roles a version provides
    (``roles_attr``) and the roles a signal uses (``references_attr``).

    ``order_attr`` names an integer attribute that orders a role's versions into
    a chain (calibration stages); when set, a role resolves to an ordered *list*
    of versions and non-overlap holds per ``(role, order)``. ``None`` is the
    single-stage case (geometry): one version per role.
    """

    name: str
    roles_attr: str
    references_attr: str
    order_attr: str | None = None


GEOMETRY = ReferenceKind("geometry", "geometry_roles", "geometry_references")
CALIBRATION = ReferenceKind(
    "calibration",
    "calibration_roles",
    "calibration_references",
    order_attr="calibration_stage",
)
REFERENCE_KINDS: list[ReferenceKind] = [GEOMETRY, CALIBRATION]


class ReferenceService:
    """Resolution and write-validation for one :class:`ReferenceKind`.

    Handles the reference kinds (geometry, calibration): facility-level *versions*
    discovered by a signal's role reference and selected per experiment by coverage.
    """

    def __init__(self, session: Session, kind: ReferenceKind) -> None:
        self.session = session
        self.kind = kind
        self.coverage = CoverageMatcher(session)
        self._loaded: dict[str | None, list[Dataset]] = {}
        self._to_load: set[str] = set()

    def load(self, facility_names: Iterable[str]) -> None:
        """Have the first resolution on any of ``facility_names`` look up the
        versions of them all, and their range endpoints, in one query each."""
        self._to_load |= set(facility_names) - self._loaded.keys()

    def _load_versions(self) -> None:
        names, self._to_load = self._to_load, set()
        statement = select(Dataset).where(
            col(Dataset.facility_name).in_(names), col(Dataset.experiment_id).is_(None)
        )
        versions = [v for v in self.session.exec(statement).all() if self._roles(v)]
        self._loaded |= {name: [] for name in names}
        for version in versions:
            self._loaded[version.facility_name].append(version)
        self.coverage.load(versions)

    def _roles(self, dataset: Dataset) -> list[str]:
        return getattr(dataset, self.kind.roles_attr) or []

    def _order_key(self, version: Dataset) -> int | None:
        """The version's position in its chain, or ``None`` for a single-stage
        kind (all versions then share the one bucket)."""
        if self.kind.order_attr is None:
            return None
        return getattr(version, self.kind.order_attr)

    def _role_scope(self, role: str, order: int | None) -> str:
        """Human phrase for the non-overlap key, e.g. ``role 'gain' at stage 2``."""
        if self.kind.order_attr is None:
            return f"role '{role}'"
        return f"role '{role}' at stage {order}"

    def _one_version_rule(self) -> str:
        if self.kind.order_attr is None:
            return "every experiment must resolve to exactly one version."
        return "every experiment must resolve to exactly one version per stage."

    def _covering(
        self, versions: list[Dataset], role: str, experiment: Experiment
    ) -> list[Dataset]:
        """Versions that provide ``role`` and cover ``experiment``, ordered by the
        kind's stage (ascending) when it has one."""
        matches = [
            version
            for version in versions
            if role in self._roles(version)
            and self.coverage.covers_version(version, experiment)
        ]
        if self.kind.order_attr is not None:
            matches.sort(key=lambda version: self._order_key(version) or 0)
        return matches

    def resolve(
        self, experiment: Experiment, roles: list[str]
    ) -> dict[str, Dataset | None]:
        """Map each role to the single version covering ``experiment``, or ``None``.
        Only versions of the experiment's own facility are candidates. For an ordered
        kind this is the earliest stage; use :meth:`resolve_chain` for the chain."""
        versions = self._scope_versions(experiment.facility_name)
        return {
            role: next(iter(self._covering(versions, role, experiment)), None)
            for role in roles
        }

    def resolve_chain(
        self, experiment: Experiment, roles: list[str]
    ) -> dict[str, list[Dataset]]:
        """Map each role to the ordered chain of versions covering ``experiment`` (by
        ascending stage); an empty list when none apply."""
        versions = self._scope_versions(experiment.facility_name)
        return {role: self._covering(versions, role, experiment) for role in roles}

    def resolve_references(
        self, dataset: Dataset, experiment: Experiment
    ) -> list[Dataset]:
        """The versions ``dataset``'s references of this kind resolve to at
        ``experiment``, in reference order; for an ordered kind, each role's whole
        chain."""
        references = getattr(dataset, self.kind.references_attr)
        if not references:
            return []
        if self.kind.order_attr is not None:
            chains = self.resolve_chain(experiment, references)
            return [version for role in references for version in chains[role]]
        resolved = self.resolve(experiment, references)
        return [
            version for role in references if (version := resolved[role]) is not None
        ]

    def validate_new_version(
        self,
        facility_name: str | None,
        roles: list[str] | None,
        applies_to: Coverage | None,
        order: int | None = None,
        references: list[str] | None = None,
        experiment_id: str | None = None,
        exclude_id: int | None = None,
    ) -> None:
        """Enforce this kind's write rules on a dataset.

        Reference data (``roles`` or ``references``) requires a facility; a version
        (``roles``) must be facility-level (no ``experiment_id``). A version is also
        checked for range-endpoint integrity and per-``(role, order)`` non-overlap
        with the facility's other versions; for a single-stage kind ``order`` is
        ``None`` and the check is simply per-role. ``exclude_id`` omits the
        dataset itself when re-validating.
        """
        if (roles or references) and facility_name is None:
            raise FDSValidationError(
                f"{self.kind.name.capitalize()} data ({self.kind.roles_attr} / "
                f"{self.kind.references_attr}) requires a facility: a global dataset "
                f"cannot host or reference it, since resolution is per-experiment and "
                f"experiments are facility-scoped."
            )
        if roles and experiment_id is not None:
            raise FDSValidationError(
                f"A {self.kind.name} version ({self.kind.roles_attr}) must be a "
                f"facility-level dataset with no experiment_id: reference data is "
                f"facility-level bulk data shared across experiments."
            )
        if not roles:
            return
        coverage = as_coverage(applies_to)
        existing = [
            version
            for version in self._scope_versions(facility_name)
            if version.id != exclude_id
        ]
        self.coverage.load_for_overlap(
            facility_name, [coverage, *(as_coverage(v.applies_to) for v in existing)]
        )
        self._check_reference_integrity(facility_name, coverage)

        for role in roles:
            for other in existing:
                if role not in self._roles(other):
                    continue
                if self._order_key(other) != order:
                    continue
                if self.coverage.overlaps(
                    facility_name, coverage, as_coverage(other.applies_to)
                ):
                    raise FDSValidationError(
                        f"{self.kind.name.capitalize()} coverage for "
                        f"{self._role_scope(role, order)} overlaps existing "
                        f"version (dataset id={other.id}); {self._one_version_rule()}"
                    )

    def validate_facility_coverage(self, facility_name: str) -> None:
        """Re-check integrity and per-role non-overlap across a facility's versions."""
        versions = self._scope_versions(facility_name)
        self.coverage.load_for_overlap(
            facility_name, [as_coverage(version.applies_to) for version in versions]
        )
        for version in versions:
            self._check_reference_integrity(
                facility_name, as_coverage(version.applies_to)
            )
        for index, version in enumerate(versions):
            version_coverage = as_coverage(version.applies_to)
            for other in versions[index + 1 :]:
                if self._order_key(version) != self._order_key(other):
                    continue
                shared_roles = set(self._roles(version)) & set(self._roles(other))
                if not shared_roles:
                    continue
                if self.coverage.overlaps(
                    facility_name, version_coverage, as_coverage(other.applies_to)
                ):
                    role = min(shared_roles)
                    raise FDSValidationError(
                        f"{self.kind.name.capitalize()} coverage for "
                        f"{self._role_scope(role, self._order_key(version))} "
                        f"overlaps between dataset ids {version.id} and "
                        f"{other.id} after this change."
                    )

    def check_experiment_removable(
        self, facility_name: str, experiment_id: str
    ) -> None:
        """Reject deletion of an experiment referenced by any version of this kind."""
        for version in self._scope_versions(facility_name):
            coverage = as_coverage(version.applies_to)
            if experiment_id in coverage.experiments:
                raise FDSValidationError(
                    f"Experiment '{experiment_id}' is an explicit member of a "
                    f"{self.kind.name} version (dataset id={version.id}) and "
                    f"cannot be deleted."
                )
            for experiment_range in coverage.experiment_ranges:
                if experiment_id in (
                    experiment_range.from_experiment,
                    experiment_range.to_experiment,
                ):
                    raise FDSValidationError(
                        f"Experiment '{experiment_id}' is a range endpoint of a "
                        f"{self.kind.name} version (dataset id={version.id}) and "
                        f"cannot be deleted."
                    )

    def _scope_versions(self, facility_name: str | None) -> list[Dataset]:
        """Facility-level datasets (``experiment_id IS NULL``) of ``facility_name`` that
        carry this kind's roles; empty for a ``None`` facility."""
        if facility_name is None:
            return []
        if facility_name in self._to_load:
            self._load_versions()
        if facility_name in self._loaded:
            return self._loaded[facility_name]
        statement = select(Dataset).where(
            Dataset.facility_name == facility_name,
            col(Dataset.experiment_id).is_(None),
        )
        return [
            version
            for version in self.session.exec(statement).all()
            if self._roles(version)
        ]

    def _check_reference_integrity(
        self, facility_name: str | None, coverage: Coverage
    ) -> None:
        for experiment_range in coverage.experiment_ranges:
            for endpoint in (
                experiment_range.from_experiment,
                experiment_range.to_experiment,
            ):
                if endpoint is None:
                    continue
                experiment = self.coverage.experiment(facility_name, endpoint)
                if experiment is None:
                    raise FDSValidationError(
                        f"{self.kind.name.capitalize()} range endpoint experiment "
                        f"'{endpoint}' does not exist for facility '{facility_name}'."
                    )
                if experiment.started_at is None:
                    raise FDSValidationError(
                        f"{self.kind.name.capitalize()} range endpoint experiment "
                        f"'{endpoint}' has no started_at."
                    )
