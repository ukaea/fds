from sqlmodel import SQLModel

from fds.core.timeutils import UTCDatetime


class ExperimentRange(SQLModel):
    """A window bounded by endpoint experiment ids, both inclusive. Endpoints resolve
    to their ``started_at``; ``to_experiment=None`` is open-ended."""

    from_experiment: str
    to_experiment: str | None = None


class DateRange(SQLModel):
    """A half-open ``[from_date, to_date)`` window; ``to_date=None`` is open-ended."""

    from_date: UTCDatetime
    to_date: UTCDatetime | None = None


class Coverage(SQLModel):
    """The experiments a version covers: the union of ``experiments``, ``experiment_ranges``, and
    ``date_ranges``."""

    experiments: list[str] = []
    experiment_ranges: list[ExperimentRange] = []
    date_ranges: list[DateRange] = []
