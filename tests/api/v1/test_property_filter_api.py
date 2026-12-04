import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.collection import CollectionCreate
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import ScientificProperty
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService

MAST = "MAST"
MAST_U = "MAST-U"
RIG = "RIG"

# Every test here reads from the seeded catalogue, so request it once for the
# module rather than as an unused argument on each test.
pytestmark = pytest.mark.usefixtures("annotated_api_catalogue")


@pytest.fixture(name="annotated_api_catalogue")
def annotated_api_catalogue_fixture(
    session: Session, admin_user: AuthenticatedUser
) -> None:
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
        (MAST, "30420", None),
        (
            MAST,
            "30421",
            [
                ScientificProperty(name="confinement_mode", value="H-mode"),
                ScientificProperty(name="disruption", value=True),
                ScientificProperty(name="elm", value="type-I"),
            ],
        ),
        (MAST_U, "50000", [ScientificProperty(name="elm", value="type-I")]),
        (MAST_U, "50001", None),
        (
            RIG,
            "1001",
            [
                ScientificProperty(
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
                    ],
                )
            ],
        ),
        (RIG, "1002", [ScientificProperty(name="type", value="water")]),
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
    session.commit()


def test_experiments_filtered_by_annotation(test_client: TestClient):
    """Use case: MAST experiments that disrupted."""
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments", params={"property": "disruption"}
    )

    assert resp.status_code == 200
    assert [s["id"] for s in resp.json()] == ["30421"]


def test_experiments_unfiltered_returns_everything(test_client: TestClient):
    resp = test_client.get(f"/v1/facilities/{MAST}/experiments")

    assert resp.status_code == 200
    assert sorted(s["id"] for s in resp.json()) == ["30420", "30421"]


def test_repeated_annotation_param_parses_as_a_list(test_client: TestClient):
    """`?annotation=a&annotation=b` must arrive as two annotations, ANDed."""
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments", params={"property": ["disruption", "elm"]}
    )
    assert resp.status_code == 200
    assert [s["id"] for s in resp.json()] == ["30421"]

    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments",
        params={"property": ["disruption", "sawtooth"]},
    )
    assert resp.status_code == 200
    assert resp.json() == []


def test_equality_annotation_filter(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments",
        params={"property": "confinement_mode:H-mode"},
    )
    assert resp.status_code == 200
    assert [s["id"] for s in resp.json()] == ["30421"]


@pytest.mark.parametrize(
    ("prop", "expected"),
    [
        ("leak_rate:1e-05", ["1003"]),
        ("leak_rate:1E-5", ["1003"]),
        ("leak_rate:0.00001", ["1003"]),
        ("leak_rate:1.0e-5", ["1003"]),
        ("coolant.thermocouple.max:850.0", ["1001"]),
    ],
)
def test_a_number_matches_however_it_is_written(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    prop: str,
    expected: list[str],
):
    ExperimentService(session).create(
        ExperimentCreate(
            id="1003",
            facility_name=RIG,
            access_level=AccessLevel.PUBLIC,
            scientific_metadata=[ScientificProperty(name="leak_rate", value=1e-05)],
        ),
        admin_user,
    )
    session.commit()

    resp = test_client.get(
        f"/v1/facilities/{RIG}/experiments", params={"property": prop}
    )

    assert resp.status_code == 200
    assert [s["id"] for s in resp.json()] == expected


def test_a_number_out_of_range_matches_nothing(test_client: TestClient):
    """Rather than fail the query when PostgreSQL cannot read it as a number."""
    resp = test_client.get(
        f"/v1/facilities/{RIG}/experiments", params={"property": "type:1e999999999"}
    )

    assert resp.status_code == 200
    assert resp.json() == []


def test_malformed_annotation_returns_422(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments", params={"property": "disruption:"}
    )
    assert resp.status_code == 422


def test_datasets_filtered_by_experiment_property(test_client: TestClient):
    """Use case: equilibrium datasets from ELMy MAST-U experiments, in one request."""
    resp = test_client.get(
        f"/v1/facilities/{MAST_U}/datasets",
        params={"name": "equilibrium", "experiment_property": "elm"},
    )

    assert resp.status_code == 200
    assert [(d["name"], d["experiment_id"]) for d in resp.json()] == [
        ("equilibrium", "50000")
    ]


def test_datasets_name_filter_without_annotations(test_client: TestClient):
    """Without experiment_property, both experiments' equilibrium datasets come back."""
    resp = test_client.get(
        f"/v1/facilities/{MAST_U}/datasets", params={"name": "equilibrium"}
    )

    assert resp.status_code == 200
    assert sorted(d["experiment_id"] for d in resp.json()) == ["50000", "50001"]


@pytest.fixture(name="annotated_collections")
def annotated_collections_fixture(
    session: Session, admin_user: AuthenticatedUser, annotated_api_catalogue: None
) -> None:
    """Two simulation bundles on MAST-U 50000: one simulated H-mode, one did not."""
    collections = CollectionService(session)
    for name, metadata in [
        (
            "jintrac-run-1",
            [ScientificProperty(name="confinement_mode", value="H-mode")],
        ),
        (
            "jintrac-run-2",
            [ScientificProperty(name="confinement_mode", value="L-mode")],
        ),
        ("unannotated-run", None),
    ]:
        collections.create(
            CollectionCreate(
                name=name,
                facility_name=MAST_U,
                experiment_id="50000",
                access_level=AccessLevel.PUBLIC,
                scientific_metadata=metadata,
            ),
            admin_user,
        )
    session.commit()


@pytest.mark.usefixtures("annotated_collections")
def test_collections_filtered_by_annotation(test_client: TestClient):
    """An Activity is discoverable because its bundle carries the claim, not the Activity."""
    resp = test_client.get(
        f"/v1/facilities/{MAST_U}/experiments/50000/collections",
        params={"property": "confinement_mode:H-mode"},
    )

    assert resp.status_code == 200
    assert [c["name"] for c in resp.json()] == ["jintrac-run-1"]


@pytest.mark.usefixtures("annotated_collections")
def test_collections_filtered_by_annotation_presence(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST_U}/experiments/50000/collections",
        params={"property": "confinement_mode"},
    )

    assert resp.status_code == 200
    names = sorted(c["name"] for c in resp.json())
    assert names == ["jintrac-run-1", "jintrac-run-2"]


@pytest.mark.usefixtures("annotated_collections")
def test_unannotated_collection_is_returned_when_unfiltered(test_client: TestClient):
    """A simulation nobody annotated is still listed; it is only absent from filtered results."""
    resp = test_client.get(f"/v1/facilities/{MAST_U}/experiments/50000/collections")

    assert resp.status_code == 200
    assert "unannotated-run" in {c["name"] for c in resp.json()}


@pytest.mark.usefixtures("annotated_collections")
def test_collection_scientific_metadata_round_trips(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST_U}/experiments/50000/collections?name=jintrac-run-1"
    )

    assert resp.status_code == 200
    (collection,) = resp.json()
    assert collection["scientific_metadata"] == [
        {"name": "confinement_mode", "value": "H-mode"}
    ]


# --- Available properties --------------------------------------------------------


def _prop(body: dict, name: str) -> dict:
    """The one prop entry with this name. Absence is a test failure."""
    match = next((f for f in body["properties"] if f["name"] == name), None)
    assert match is not None, f"no prop named {name!r}"
    return match


def test_experiment_available_properties(test_client: TestClient):
    resp = test_client.get(f"/v1/facilities/{MAST}/experiments/properties")

    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 2
    assert _prop(body, "confinement_mode")["values"] == ["H-mode"]
    # A stored JSON true reads as the text the equality filter matches on, so
    # the chip a caller clicks is the value they can filter by.
    assert _prop(body, "disruption")["values"] == ["true"]


def test_properties_omit_fields_that_have_no_value(test_client: TestClient):
    """response_model_exclude_none, so absent means absent rather than null."""
    body = test_client.get(f"/v1/facilities/{MAST}/experiments/properties").json()
    entry = _prop(body, "elm")

    assert "unit" not in entry
    assert "values" in entry
    assert set(entry) == {"name", "records", "distinct", "kind", "values"}


def test_properties_accept_the_same_parameter_as_the_listing(
    test_client: TestClient,
):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments/properties",
        params={"property": "disruption"},
    )

    assert resp.status_code == 200
    assert resp.json()["total"] == 1


def test_property_values_can_be_capped(test_client: TestClient):
    body = test_client.get(
        f"/v1/facilities/{MAST}/experiments/properties", params={"max_values": 0}
    ).json()

    assert all("values" not in f for f in body["properties"])
    assert _prop(body, "elm")["distinct"] == 1


def test_properties_reject_an_out_of_range_cap(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments/properties", params={"max_values": 999}
    )

    assert resp.status_code == 422
    assert "max_values" in resp.json()["detail"]


def test_properties_for_an_unknown_facility_are_a_404(test_client: TestClient):
    resp = test_client.get("/v1/facilities/NOT-A-FACILITY/experiments/properties")

    assert resp.status_code == 404


def test_annotations_segment_does_not_bind_as_an_experiment_id(test_client: TestClient):
    """Route order: /experiments/properties must not resolve to /experiments/{experiment_id}.

    Both templates have one segment after /experiments/, so declaring them the other
    way round would answer this with a 404 for an experiment called "annotations"
    rather than with properties, and nothing else would notice.
    """
    properties = test_client.get(f"/v1/facilities/{MAST}/experiments/properties")
    assert properties.status_code == 200
    assert "properties" in properties.json()

    experiment = test_client.get(f"/v1/facilities/{MAST}/experiments/30421")
    assert experiment.status_code == 200
    assert experiment.json()["id"] == "30421"


def test_two_values_of_one_name_widen_the_listing(test_client: TestClient):
    """Selecting two values of one property means either, not neither."""
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments",
        params={"property": ["confinement_mode:H-mode", "elm:type-I"]},
    )

    assert resp.status_code == 200
    assert [s["id"] for s in resp.json()] == ["30421"]


def test_properties_report_a_kind_for_every_name(test_client: TestClient):
    body = test_client.get(f"/v1/facilities/{MAST}/experiments/properties").json()

    assert {f["name"]: f["kind"] for f in body["properties"]} == {
        "confinement_mode": "term",
        "disruption": "term",
        "elm": "term",
    }


def test_range_bounds_filter_the_listing(test_client: TestClient):
    """Non-numeric values under other names must not break the cast."""
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments", params={"property_min": "disruption:0"}
    )

    assert resp.status_code == 200


def test_a_malformed_range_bound_returns_422(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments/properties",
        params={"property_min": "plasma_current_max:not-a-number"},
    )

    assert resp.status_code == 422
    assert "not a number" in resp.json()["detail"]


def test_annotation_values_sub_resource(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments/properties/confinement_mode/values"
    )

    assert resp.status_code == 200
    body = resp.json()
    assert body["name"] == "confinement_mode"
    assert body["values"] == [{"value": "H-mode", "records": 1}]


def test_values_path_does_not_bind_as_an_experiment_id(test_client: TestClient):
    """Route order again: /experiments/properties/{name}/values must not be an experiment."""
    assert (
        test_client.get(
            f"/v1/facilities/{MAST}/experiments/properties/elm/values"
        ).status_code
        == 200
    )
    assert (
        test_client.get(f"/v1/facilities/{MAST}/experiments/30421").status_code == 200
    )


def test_experiments_filtered_by_id_prefix(test_client: TestClient):
    """Use case: typing the start of an experiment ID to find it."""
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments", params={"id_prefix": "30421"}
    )

    assert resp.status_code == 200
    assert [s["id"] for s in resp.json()] == ["30421"]


def test_id_prefix_is_not_a_like_pattern(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments", params={"id_prefix": "3042_"}
    )

    assert resp.status_code == 200
    assert resp.json() == []


def test_properties_count_the_experiments_an_id_prefix_matches(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{MAST}/experiments/properties", params={"id_prefix": "30421"}
    )

    assert resp.status_code == 200
    assert resp.json()["total"] == 1


def test_experiments_filtered_by_a_path(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{RIG}/experiments",
        params={"property": "coolant.type:water"},
    )

    assert resp.status_code == 200
    assert [s["id"] for s in resp.json()] == ["1001"]


def test_experiments_filtered_by_a_range_on_a_path(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{RIG}/experiments",
        params={"property_min": "coolant.thermocouple.max:800"},
    )

    assert [s["id"] for s in resp.json()] == ["1001"]


def test_properties_list_a_group_by_the_paths_inside_it(test_client: TestClient):
    body = test_client.get(f"/v1/facilities/{RIG}/experiments/properties").json()

    assert {f["name"] for f in body["properties"]} == {
        "coolant.type",
        "coolant.thermocouple.id",
        "coolant.thermocouple.max",
        "type",
    }


def test_values_of_a_path(test_client: TestClient):
    resp = test_client.get(
        f"/v1/facilities/{RIG}/experiments/properties/coolant.thermocouple.max/values"
    )

    assert resp.status_code == 200
    assert resp.json() == {
        "name": "coolant.thermocouple.max",
        "distinct": 1,
        "values": [{"value": "850", "records": 1}],
    }


def test_properties_keep_constant_ones_when_asked(test_client: TestClient):
    """Scoped to 1001, every property inside its coolant has one value."""
    url = f"/v1/facilities/{RIG}/experiments/properties"
    scoped = {"property": "coolant.type:water"}

    dropped = test_client.get(url, params=scoped).json()
    kept = test_client.get(url, params={**scoped, "include_constant": "true"}).json()

    assert "coolant.thermocouple.max" not in {f["name"] for f in dropped["properties"]}
    assert _prop(kept, "coolant.thermocouple.max")["min"] == 850
