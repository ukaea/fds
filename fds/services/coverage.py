from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, select, tuple_

from fds.core.timeutils import as_utc
from fds.models.coverage import Coverage
from fds.models.dataset import Dataset
from fds.models.experiment import Experiment


def as_coverage(applies_to: object) -> Coverage:
    """Normalise a stored ``applies_to`` (JSON dict or model) to a ``Coverage``."""
    if applies_to is None:
        return Coverage()
    return Coverage.model_validate(applies_to)


def _endpoints(coverage: Coverage) -> list[str]:
    """The experiment ids bounding ``coverage``'s experiment ranges."""
    return [
        endpoint
        for experiment_range in coverage.experiment_ranges
        for endpoint in (
            experiment_range.from_experiment,
            experiment_range.to_experiment,
        )
        if endpoint is not None
    ]


@dataclass(frozen=True)
class _Segment:
    """A timeline window ``[start, end]`` or ``[start, end)``. ``start`` is
    inclusive; ``end_inclusive`` sets whether ``end`` is; ``None`` is unbounded."""

    start: datetime | None
    end: datetime | None
    end_inclusive: bool

    def contains(self, moment: datetime) -> bool:
        if self.start is not None and moment < self.start:
            return False
        if self.end is not None:
            return moment <= self.end if self.end_inclusive else moment < self.end
        return True

    def overlaps(self, other: "_Segment") -> bool:
        self_starts_before_other_ends = (
            self.start is None
            or other.end is None
            or (
                self.start <= other.end
                if other.end_inclusive
                else self.start < other.end
            )
        )
        other_starts_before_self_ends = (
            other.start is None
            or self.end is None
            or (
                other.start <= self.end
                if self.end_inclusive
                else other.start < self.end
            )
        )
        return self_starts_before_other_ends and other_starts_before_self_ends


class CoverageMatcher:
    """Whether an experiment coverage (``applies_to``) includes an experiment, and whether two
    coverages overlap. Shared by every experiment-ranged dataset relationship: reference
    versions (geometry, calibration) and facility-level annotations all resolve by
    the same coverage rules.

    Experiment-range endpoints resolve to their ``started_at`` at read time; date ranges are
    literal half-open windows; explicit experiments match by id, or by ``started_at`` when
    testing overlap.
    """

    def __init__(self, session: Session) -> None:
        self.session = session
        self._loaded: dict[tuple[str | None, str], Experiment | None] = {}

    def load(self, versions: Iterable[Dataset]) -> None:
        """Look up, in one query, the experiments bounding ``versions``' experiment ranges,
        so ``covers`` issues no queries for them. Listings use this.

        ``covers`` matches an explicit experiment by id, never by time, so explicit
        experiments are not loaded: a coverage can list many, and ``covers`` would
        never read them. The versions may belong to different facilities, as on a
        page of experiments.
        """
        self._load(
            {
                (version.facility_name, endpoint)
                for version in versions
                for endpoint in _endpoints(as_coverage(version.applies_to))
            }
        )

    def load_for_overlap(
        self, facility_name: str | None, coverages: Iterable[Coverage]
    ) -> None:
        """Look up, in one query, every experiment ``coverages`` name on
        ``facility_name``, so validating a write issues no queries for them.

        ``overlaps`` places explicit experiments on the timeline by their ``started_at``,
        so unlike ``load`` this includes explicit experiments as well as range
        endpoints. It takes coverages rather than versions because the coverage
        being validated comes from the request, not from a stored version, and
        validation is always within one facility.
        """
        self._load(
            {
                (facility_name, experiment_id)
                for coverage in coverages
                for experiment_id in [*coverage.experiments, *_endpoints(coverage)]
            }
        )

    def _load(self, keys: set[tuple[str | None, str]]) -> None:
        if not keys:
            return
        self._loaded |= dict.fromkeys(keys)
        statement = select(Experiment).where(
            tuple_(Experiment.facility_name, Experiment.id).in_(keys)
        )
        for experiment in self.session.exec(statement):
            self._loaded[experiment.facility_name, experiment.id] = experiment

    def experiment(
        self, facility_name: str | None, experiment_id: str
    ) -> Experiment | None:
        """The experiment ``experiment_id`` of ``facility_name``, if it exists."""
        if (facility_name, experiment_id) in self._loaded:
            return self._loaded[facility_name, experiment_id]
        return self.session.exec(
            select(Experiment).where(
                Experiment.facility_name == facility_name,
                Experiment.id == experiment_id,
            )
        ).first()

    def covers_version(self, version: Dataset, experiment: Experiment) -> bool:
        """Whether ``version``'s ``applies_to`` includes ``experiment``."""
        return self.covers(as_coverage(version.applies_to), experiment)

    def covers(self, coverage: Coverage, experiment: Experiment) -> bool:
        if experiment.id in coverage.experiments:
            return True
        started_at = as_utc(experiment.started_at)
        if started_at is None:
            # Without started_at only explicit membership can match.
            return False
        for segment in self._range_segments(experiment.facility_name, coverage):
            if segment.contains(started_at):
                return True
        return False

    def overlaps(
        self, facility_name: str | None, first: Coverage, second: Coverage
    ) -> bool:
        if set(first.experiments) & set(second.experiments):
            return True
        first_segments = self._range_segments(
            facility_name, first
        ) + self._point_segments(facility_name, first)
        second_segments = self._range_segments(
            facility_name, second
        ) + self._point_segments(facility_name, second)
        for segment in first_segments:
            for other_segment in second_segments:
                if segment.overlaps(other_segment):
                    return True
        return False

    def _started_at(
        self, facility_name: str | None, experiment_id: str
    ) -> datetime | None:
        experiment = self.experiment(facility_name, experiment_id)
        return as_utc(experiment.started_at) if experiment else None

    def _range_segments(
        self, facility_name: str | None, coverage: Coverage
    ) -> list[_Segment]:
        """Segments for a coverage's experiment ranges and date ranges, not its experiments."""
        segments: list[_Segment] = []
        for experiment_range in coverage.experiment_ranges:
            start = self._started_at(facility_name, experiment_range.from_experiment)
            end = (
                self._started_at(facility_name, experiment_range.to_experiment)
                if experiment_range.to_experiment is not None
                else None
            )
            if experiment_range.from_experiment is not None and start is None:
                continue
            segments.append(_Segment(start, end, end_inclusive=True))
        for date_range in coverage.date_ranges:
            segments.append(
                _Segment(
                    as_utc(date_range.from_date),
                    as_utc(date_range.to_date),
                    end_inclusive=False,
                )
            )
        return segments

    def _point_segments(
        self, facility_name: str | None, coverage: Coverage
    ) -> list[_Segment]:
        """Point segments for a coverage's explicit experiments that have a started_at."""
        points: list[_Segment] = []
        for experiment_id in coverage.experiments:
            moment = self._started_at(facility_name, experiment_id)
            if moment is not None:
                points.append(_Segment(moment, moment, end_inclusive=True))
        return points
