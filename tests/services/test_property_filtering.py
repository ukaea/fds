import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import Extent, ScientificProperty
from fds.services.dataset_service import DatasetService
from fds.services.exceptions import FDSValidationError
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService

MAST = "MAST"
MAST_U = "MAST-U"
RIG = "RIG"

# Every test here reads from the seeded catalogue, so request it once for the
# module rather than as an unused argument on each test.
pytestmark = pytest.mark.usefixtures("annotated_catalogue")

H_MODE = ScientificProperty(
    name="confinement_mode",
    value="H-mode",
    extent=Extent(dimension="time", start=0.20, end=0.45, unit="s"),
)
DISRUPTION = ScientificProperty(
    name="disruption",
    value=True,
    extent=Extent(dimension="time", start=0.606, unit="s"),
)
ELM = ScientificProperty(name="elm", value="type-I")
L_MODE = ScientificProperty(name="confinement_mode", value="L-mode")
# An experiment that transitioned: the same property twice, at different values, over
# different windows. Nothing stops scientific_metadata repeating a name, and a
# discharge that goes L-mode, H-mode, back to L-mode is the ordinary case.
L_MODE_EARLY = ScientificProperty(
    name="confinement_mode",
    value="L-mode",
    extent=Extent(dimension="time", start=0.05, end=0.18, unit="s"),
)
H_MODE_LATE = ScientificProperty(
    name="confinement_mode",
    value="H-mode",
    extent=Extent(dimension="time", start=0.18, end=0.40, unit="s"),
)
# A coolant loop read by two thermocouples: a group can repeat inside a group.
COOLANT_HOT = ScientificProperty(
    name="coolant",
    properties=[
        ScientificProperty(name="type", value="water"),
        ScientificProperty(
            name="thermocouple",
            properties=[
                ScientificProperty(name="id", value="T1"),
                ScientificProperty(name="max", value=850, unit="°C"),
            ],
        ),
        ScientificProperty(
            name="thermocouple",
            properties=[
                ScientificProperty(name="id", value="T2"),
                ScientificProperty(name="max", value=400, unit="°C"),
            ],
        ),
    ],
)
COOLANT_COOL = ScientificProperty(
    name="coolant",
    properties=[
        ScientificProperty(name="type", value="water"),
        ScientificProperty(
            name="thermocouple",
            properties=[
                ScientificProperty(name="id", value="T1"),
                ScientificProperty(name="max", value=350, unit="°C"),
            ],
        ),
    ],
)
# The same name as the property inside `coolant`, but at the top level.
TOP_LEVEL_TYPE = ScientificProperty(name="type", value="water")


@pytest.fixture(name="annotated_catalogue")
def annotated_catalogue_fixture(
    session: Session, admin_user: AuthenticatedUser
) -> None:
    """Two facilities, experiments with and without annotations, and datasets under each experiment."""
    facilities = FacilityService(session)
    experiments = ExperimentService(session)
    datasets = DatasetService(session)

    for facility in (MAST, MAST_U, RIG):
        facilities.create(
            FacilityCreate(
                name=facility, type="Tokamak", access_level=AccessLevel.PUBLIC
            ),
            admin_user,
        )

    for facility, experiment_id, metadata in [
        (MAST, "30420", None),  # unannotated: scientific_metadata is NULL
        (MAST, "30421", [H_MODE, DISRUPTION, ELM]),
        (MAST, "30422", [L_MODE]),
        (MAST, "30423", [L_MODE_EARLY, H_MODE_LATE]),
        (MAST_U, "50000", [ELM]),
        (MAST_U, "50001", None),
        (RIG, "1001", [COOLANT_HOT]),
        (RIG, "1002", [COOLANT_COOL]),
        (RIG, "1003", [TOP_LEVEL_TYPE]),
    ]:
        experiments.create(
            ExperimentCreate(
                id=experiment_id,
                facility_name=facility,
                access_level=AccessLevel.PUBLIC,
                scientific_metadata=metadata,
            ),
            admin_user,
        )

    for experiment_id in ("50000", "50001"):
        for name in ("equilibrium", "magnetics"):
            datasets.create(
                DatasetCreate(
                    name=name,
                    level=2,
                    facility_name=MAST_U,
                    experiment_id=experiment_id,
                    access_level=AccessLevel.PUBLIC,
                    url=f"s3://data/{experiment_id}/{name}.nc",
                ),
                admin_user,
            )

    for experiment_id in ("1001", "1003"):
        datasets.create(
            DatasetCreate(
                name="thermal",
                level=1,
                facility_name=RIG,
                experiment_id=experiment_id,
                access_level=AccessLevel.PUBLIC,
                url=f"s3://data/{experiment_id}/thermal.nc",
            ),
            admin_user,
        )

    # A facility-level dataset with no experiment: must never match an experiment_annotations filter.
    datasets.create(
        DatasetCreate(
            name="equilibrium",
            level=0,
            facility_name=MAST_U,
            access_level=AccessLevel.PUBLIC,
            url="s3://data/reference/equilibrium.nc",
        ),
        admin_user,
    )
    session.commit()


def experiment_ids(
    experiments: ExperimentService, facility: str, annotations: list[str] | None
) -> list[str]:
    return sorted(
        s.id
        for s in experiments.get_multi_by_facility_name(
            facility, properties=annotations
        )
    )


def test_use_case_mast_experiments_that_disrupted(session: Session):
    assert experiment_ids(ExperimentService(session), MAST, ["disruption"]) == ["30421"]


def test_use_case_equilibrium_datasets_from_elmy_experiments(session: Session):
    results = DatasetService(session).get_datasets_for_facility(
        MAST_U, name="equilibrium", experiment_properties=["elm"]
    )
    assert [(d.name, d.experiment_id) for d in results] == [("equilibrium", "50000")]


def test_presence_filter_ignores_value(session: Session):
    """`confinement_mode` is present on both H-mode and L-mode experiments."""
    assert experiment_ids(ExperimentService(session), MAST, ["confinement_mode"]) == [
        "30421",
        "30422",
        "30423",
    ]


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        ("confinement_mode:H-mode", ["30421", "30423"]),
        ("confinement_mode:L-mode", ["30422", "30423"]),
        ("elm:type-I", ["30421"]),
        ("elm:type-III", []),
    ],
)
def test_equality_filter(session: Session, annotation: str, expected: list[str]):
    assert experiment_ids(ExperimentService(session), MAST, [annotation]) == expected


def test_boolean_value_matches_json_true(session: Session):
    """A query string "true" must match a stored JSON boolean."""
    assert experiment_ids(ExperimentService(session), MAST, ["disruption:true"]) == [
        "30421"
    ]


def test_repeated_annotations_are_anded(session: Session):
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, MAST, ["disruption", "elm"]) == ["30421"]
    # 30421 has the disruption, 30422 has L-mode; no experiment has both.
    assert (
        experiment_ids(experiments, MAST, ["disruption", "confinement_mode:L-mode"])
        == []
    )


def test_two_values_of_one_name_find_experiments_matching_either(session: Session):
    """Values of one name widen the query rather than narrowing it.

    Selecting two values of one property in a filter means "either", which is
    what every faceted search does and what the catalogue conventions this
    follows do too. So all three annotated experiments match: 30421 and 30422 held one
    mode each, and 30423 held both.

    Asking for an experiment that carried *both* simultaneously, a transition, is a
    different and richer question. It belongs with the extent predicates in a
    structured search rather than in a query string, and is not expressible
    here.
    """
    either = ["confinement_mode:L-mode", "confinement_mode:H-mode"]
    assert experiment_ids(ExperimentService(session), MAST, either) == [
        "30421",
        "30422",
        "30423",
    ]


def test_different_names_still_narrow(session: Session):
    """Across names the query narrows, so the two readings cannot be confused."""
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, MAST, ["disruption", "elm"]) == ["30421"]


def test_presence_and_a_value_of_one_name_widen(session: Session):
    """A bare name under the same name as a value ORs with it: presence is
    satisfied by any entry, so it subsumes the value term."""
    mixed = ["confinement_mode", "confinement_mode:H-mode"]
    assert experiment_ids(ExperimentService(session), MAST, mixed) == [
        "30421",
        "30422",
        "30423",
    ]


def test_unknown_annotation_matches_nothing(session: Session):
    assert experiment_ids(ExperimentService(session), MAST, ["sawtooth"]) == []


def test_null_scientific_metadata_does_not_error(session: Session):
    """Experiment 30420 has NULL metadata; it must be skipped, not raise."""
    assert "30420" not in experiment_ids(
        ExperimentService(session), MAST, ["disruption"]
    )
    assert experiment_ids(ExperimentService(session), MAST, None) == [
        "30420",
        "30421",
        "30422",
        "30423",
    ]


def test_filter_is_scoped_to_the_facility(session: Session):
    """MAST 30421 and MAST-U 50000 both carry `elm`."""
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, MAST, ["elm"]) == ["30421"]
    assert experiment_ids(experiments, MAST_U, ["elm"]) == ["50000"]


def test_malformed_annotation_raises_validation_error(session: Session):
    with pytest.raises(FDSValidationError):
        ExperimentService(session).get_multi_by_facility_name(
            MAST, properties=["disruption:"]
        )


def test_experiment_annotation_filter_excludes_datasets_with_no_experiment(
    session: Session,
):
    """The facility-level equilibrium dataset has no experiment, so no experiment annotations."""
    datasets = DatasetService(session)

    unfiltered = datasets.get_datasets_for_facility(MAST_U, name="equilibrium")
    assert None in [d.experiment_id for d in unfiltered]

    filtered = datasets.get_datasets_for_facility(
        MAST_U, name="equilibrium", experiment_properties=["elm"]
    )
    assert [d.experiment_id for d in filtered] == ["50000"]


def test_dataset_name_and_facility_filters(session: Session):
    datasets = DatasetService(session)

    by_name = datasets.get_multi(name="magnetics")
    assert {d.name for d in by_name} == {"magnetics"}
    assert len(by_name) == 2

    by_facility = datasets.get_datasets_for_facility(MAST)
    assert by_facility == []


def test_dataset_own_annotations_are_independent_of_experiment_annotations(
    session: Session, admin_user: AuthenticatedUser
):
    """`annotation` filters the dataset's own metadata, `experiment_annotation` its parent experiment's."""
    datasets = DatasetService(session)
    datasets.create(
        DatasetCreate(
            name="camera",
            level=2,
            facility_name=MAST_U,
            experiment_id="50001",
            access_level=AccessLevel.PUBLIC,
            scientific_metadata=[ScientificProperty(name="ufo", value=True)],
            url="s3://data/50001/camera.nc",
        ),
        admin_user,
    )
    session.commit()

    # The dataset carries `ufo`; its experiment (50001) carries no annotations at all.
    assert [d.name for d in datasets.get_multi(properties=["ufo"])] == ["camera"]
    assert datasets.get_multi(properties=["ufo"], experiment_properties=["elm"]) == []


def test_a_path_matches_a_property_inside_a_group(session: Session):
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, RIG, ["coolant.type:water"]) == [
        "1001",
        "1002",
    ]


def test_a_path_names_one_place_in_the_tree(session: Session):
    """`type` at the top level and `type` inside `coolant` are different properties."""
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, RIG, ["type:water"]) == ["1003"]
    assert experiment_ids(experiments, RIG, ["thermocouple"]) == []


def test_a_path_reaches_a_group_inside_a_group(session: Session):
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, RIG, ["coolant.thermocouple.id:T2"]) == ["1001"]


def test_a_group_path_matches_records_carrying_the_group(session: Session):
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, RIG, ["coolant"]) == ["1001", "1002"]
    assert experiment_ids(experiments, RIG, ["coolant.thermocouple"]) == [
        "1001",
        "1002",
    ]


def test_a_value_on_a_group_path_matches_nothing(session: Session):
    """A group has no value of its own to match."""
    experiments = ExperimentService(session)
    assert experiment_ids(experiments, RIG, ["coolant:water"]) == []


def test_a_range_bound_on_a_path(session: Session):
    experiments = ExperimentService(session)
    hot = experiments.get_multi_by_facility_name(
        RIG, minimums=["coolant.thermocouple.max:800"]
    )
    cool = experiments.get_multi_by_facility_name(
        RIG, maximums=["coolant.thermocouple.max:380"]
    )
    assert [s.id for s in hot] == ["1001"]
    assert [s.id for s in cool] == ["1002"]


def test_conditions_on_one_group_are_met_by_one_instance(session: Session):
    """On 1001, T1 reached 850 and T2 only 400, so no thermocouple is T2 at 800."""
    experiments = ExperimentService(session)
    t2_hot = experiments.get_multi_by_facility_name(
        RIG,
        properties=["coolant.thermocouple.id:T2"],
        minimums=["coolant.thermocouple.max:800"],
    )
    t1_hot = experiments.get_multi_by_facility_name(
        RIG,
        properties=["coolant.thermocouple.id:T1"],
        minimums=["coolant.thermocouple.max:800"],
    )
    assert [s.id for s in t2_hot] == []
    assert [s.id for s in t1_hot] == ["1001"]


def test_two_values_of_one_path_in_a_group_are_alternatives(session: Session):
    """A thermocouple that is T1 or T2, and that same thermocouple at 800."""
    experiments = ExperimentService(session)
    either = ["coolant.thermocouple.id:T1", "coolant.thermocouple.id:T2"]
    either_hot = experiments.get_multi_by_facility_name(
        RIG, properties=either, minimums=["coolant.thermocouple.max:800"]
    )
    assert experiment_ids(experiments, RIG, either) == ["1001", "1002"]
    assert [s.id for s in either_hot] == ["1001"]


def test_a_condition_on_a_group_and_one_inside_it_meet_in_one_instance(
    session: Session,
):
    experiments = ExperimentService(session).get_multi_by_facility_name(
        RIG,
        properties=["coolant.type:water"],
        maximums=["coolant.thermocouple.max:380"],
    )
    assert [s.id for s in experiments] == ["1002"]


def test_experiment_property_follows_a_path(session: Session):
    results = DatasetService(session).get_datasets_for_facility(
        RIG, experiment_properties=["coolant.type:water"]
    )
    assert [(d.name, d.experiment_id) for d in results] == [("thermal", "1001")]
