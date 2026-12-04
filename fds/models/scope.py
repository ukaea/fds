from enum import Enum


class FacilityScope(str, Enum):
    """Which of a facility's records a facility listing returns.

    - ALL: all of them, whether attached to the facility as a whole or to an experiment.
    - FACILITY: only those attached to the facility as a whole, not to an experiment.
    - EXPERIMENT: only those attached to one of the facility's experiments.
    """

    ALL = "all"
    FACILITY = "facility"
    EXPERIMENT = "experiment"


class CatalogueScope(str, Enum):
    """Which records a listing of the whole catalogue returns.

    - ALL: every record.
    - GLOBAL: only records attached to no facility.
    - FACILITY: only records attached to a facility as a whole, not to an experiment.
    - EXPERIMENT: only records attached to an experiment.
    """

    ALL = "all"
    GLOBAL = "global"
    FACILITY = "facility"
    EXPERIMENT = "experiment"
