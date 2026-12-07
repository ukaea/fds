from datetime import UTC, datetime
from itertools import pairwise

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.activity import ActivityCreate, ActivityType
from fds.models.collection import CollectionCreate, CollectionMember
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.file_access import S3Credentials
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import ScientificProperty
from fds.models.source import SourceCreate, SourceKind
from fds.services import collection_service as collection_service_module
from fds.services.activity_service import ActivityService
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.source_service import SourceService
from tests.conftest import resource

admin_user = AuthenticatedUser(id="admin", roles=("fds-admin",))


def _make_facility(session: Session, name="DEV"):
    FacilityService(session).create(
        FacilityCreate(name=name, type="Tokamak"), user=admin_user
    )


def _make_experiment(session: Session, experiment_id="s1", facility="DEV"):
    ExperimentService(session).create(
        ExperimentCreate(id=experiment_id, facility_name=facility), user=admin_user
    )


def _make_dataset(
    session: Session,
    name: str = "ds",
    facility: str = "DEV",
    experiment_id: str | None = None,
) -> int:
    ds = DatasetService(session).create(
        DatasetCreate(
            name=name,
            level=1,
            url=f"s3://bucket/{name}",
            facility_name=facility,
            experiment_id=experiment_id,
        ),
        user=admin_user,
    )
    assert ds.id is not None
    return ds.id


def _make_collection(
    session: Session,
    name: str,
    facility: str | None = None,
    experiment_id: str | None = None,
    activity_id: int | None = None,
) -> int:
    col = CollectionService(session).create(
        CollectionCreate(
            name=name,
            facility_name=facility,
            experiment_id=experiment_id,
            activity_id=activity_id,
        ),
        user=admin_user,
    )
    assert col.id is not None
    return col.id


def test_create_global_collection(test_client: TestClient, admin_user_token: dict):
    """POST /collections creates a global Collection and returns 201."""
    response = test_client.post(
        "/v1/collections",
        headers=admin_user_token,
        json={"name": "jintrac-42", "title": "JINTRAC Run 42"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "jintrac-42"
    assert data["title"] == "JINTRAC Run 42"
    assert "facility_name" not in data
    assert "experiment_id" not in data


def test_create_global_collection_unauthorized(
    test_client: TestClient, non_admin_user_token: dict
):
    """Non-admin users cannot create global Collections."""
    response = test_client.post(
        "/v1/collections",
        headers=non_admin_user_token,
        json={"name": "forbidden"},
    )
    assert response.status_code == 403


def test_read_global_collections(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """GET /collections returns all accessible global Collections."""
    _make_collection(session, "run-a")
    _make_collection(session, "run-b")

    response = test_client.get("/v1/collections", headers=admin_user_token)
    assert response.status_code == 200
    names = [c["name"] for c in response.json()]
    assert "run-a" in names
    assert "run-b" in names


def test_read_all_collections_by_scope(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """GET /collections lists every kind of Collection unless `scope` picks one."""
    _make_facility(session)
    _make_experiment(session)
    _make_collection(session, "global-col")
    _make_collection(session, "facility-col", facility="DEV")
    _make_collection(session, "experiment-col", facility="DEV", experiment_id="s1")

    response = test_client.get("/v1/collections", headers=admin_user_token)
    assert response.status_code == 200
    assert {c["name"] for c in response.json()} == {
        "global-col",
        "facility-col",
        "experiment-col",
    }

    response = test_client.get("/v1/collections?scope=global", headers=admin_user_token)
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["global-col"]

    response = test_client.get(
        "/v1/collections?scope=facility", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["facility-col"]

    response = test_client.get(
        "/v1/collections?scope=experiment", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["experiment-col"]


def test_find_global_collection_by_name(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """The listing's name filter finds a global Collection by name."""
    _make_facility(session)
    _make_collection(session, "named-run")
    _make_collection(session, "named-run", facility="DEV")
    _make_collection(session, "other-run")

    response = test_client.get(
        "/v1/collections?scope=global&name=named-run", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [(c["name"], c.get("facility_name")) for c in response.json()] == [
        ("named-run", None)
    ]


def test_find_collection_by_absent_name(
    test_client: TestClient, admin_user_token: dict
):
    """A name that matches nothing gives an empty page, not a 404."""
    response = test_client.get("/v1/collections?name=ghost", headers=admin_user_token)
    assert response.status_code == 200
    assert response.json() == []


def test_find_facility_collection_named_like_a_fixed_route(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """A facility-level Collection named ``properties`` is found through the listing,
    since its by-name path is the property summary."""
    _make_facility(session)
    _make_collection(session, "properties", facility="DEV")

    response = test_client.get(
        "/v1/facilities/DEV/collections?scope=facility&name=properties",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["properties"]


def test_create_facility_collection(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """POST /facilities/{facility}/collections creates a facility-level Collection."""
    _make_facility(session)

    response = test_client.post(
        "/v1/facilities/DEV/collections",
        headers=admin_user_token,
        json={"name": "machine-diags"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "machine-diags"
    assert data["facility_name"] == "dev"
    assert "experiment_id" not in data


def test_read_facility_collections(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """GET /facilities/{facility}/collections leaves out global Collections."""
    _make_facility(session)
    _make_collection(session, "d-col-1", facility="DEV")
    _make_collection(session, "global-col")

    response = test_client.get(
        "/v1/facilities/DEV/collections", headers=admin_user_token
    )
    assert response.status_code == 200
    names = [c["name"] for c in response.json()]
    assert "d-col-1" in names
    assert "global-col" not in names


def test_read_facility_collections_by_scope(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """GET /facilities/{facility}/collections includes its experiments' Collections."""
    _make_facility(session)
    _make_experiment(session)
    _make_collection(session, "facility-col", facility="DEV")
    _make_collection(session, "experiment-col", facility="DEV", experiment_id="s1")

    response = test_client.get(
        "/v1/facilities/DEV/collections", headers=admin_user_token
    )
    assert response.status_code == 200
    assert {c["name"] for c in response.json()} == {"facility-col", "experiment-col"}

    response = test_client.get(
        "/v1/facilities/DEV/collections?scope=facility", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["facility-col"]

    response = test_client.get(
        "/v1/facilities/DEV/collections?scope=experiment", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["experiment-col"]

    # Nothing under a facility is global.
    response = test_client.get(
        "/v1/facilities/DEV/collections?scope=global", headers=admin_user_token
    )
    assert response.status_code == 422


def test_read_collections_by_the_run_they_bundle(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _make_facility(session)
    _make_experiment(session)
    jintrac = SourceService(session).create(
        SourceCreate(name="jintrac", kind=SourceKind.SOFTWARE), user=admin_user
    )
    efit = SourceService(session).create(
        SourceCreate(name="efit", kind=SourceKind.SOFTWARE), user=admin_user
    )
    simulation = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.SIMULATION, source_id=jintrac.id),
        user=admin_user,
    )
    prediction = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.SIMULATION, source_id=jintrac.id),
        user=admin_user,
    )
    analysis = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS, source_id=efit.id),
        user=admin_user,
    )
    _make_collection(session, "curated")
    _make_collection(session, "scenario", facility="DEV", activity_id=prediction.id)
    _make_collection(
        session,
        "jintrac-run",
        facility="DEV",
        experiment_id="s1",
        activity_id=simulation.id,
    )
    _make_collection(
        session, "efit-run", facility="DEV", experiment_id="s1", activity_id=analysis.id
    )

    response = test_client.get(
        "/v1/collections?activity_type=simulation", headers=admin_user_token
    )
    assert response.status_code == 200
    assert {c["name"] for c in response.json()} == {"scenario", "jintrac-run"}

    response = test_client.get("/v1/collections?source=efit", headers=admin_user_token)
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["efit-run"]

    response = test_client.get(
        f"/v1/collections?activity_id={simulation.id}", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["jintrac-run"]

    response = test_client.get(
        "/v1/facilities/DEV/collections?scope=experiment&activity_type=simulation",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["jintrac-run"]

    response = test_client.get(
        "/v1/facilities/DEV/experiments/s1/collections?source=jintrac",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["jintrac-run"]

    # A source that ran nothing matches nothing.
    response = test_client.get(
        "/v1/collections?source=transp", headers=admin_user_token
    )
    assert response.status_code == 200
    assert response.json() == []

    response = test_client.get(
        "/v1/collections?activity_type=dream", headers=admin_user_token
    )
    assert response.status_code == 422


def test_filtering_by_run_leaves_out_collections_the_caller_cannot_read(
    test_client: TestClient, session: Session, non_admin_user_token: dict
):
    FacilityService(session).create(
        FacilityCreate(name="DEV", type="Tokamak", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    _make_experiment(session, "s1")
    ExperimentService(session).create(
        ExperimentCreate(
            id="s2", facility_name="DEV", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )
    activity = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.SIMULATION), user=admin_user
    )
    _make_collection(
        session, "open-run", facility="DEV", experiment_id="s1", activity_id=activity.id
    )
    _make_collection(
        session,
        "restricted-run",
        facility="DEV",
        experiment_id="s2",
        activity_id=activity.id,
    )

    response = test_client.get(
        "/v1/collections?activity_type=simulation", headers=non_admin_user_token
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["open-run"]


def test_collection_property_summary_takes_the_listing_filters(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _make_facility(session)
    _make_experiment(session)
    simulation = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.SIMULATION), user=admin_user
    )
    prediction = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.SIMULATION), user=admin_user
    )
    analysis = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS), user=admin_user
    )
    collections = CollectionService(session)
    collections.create(CollectionCreate(name="curated"), user=admin_user)
    collections.create(
        CollectionCreate(
            name="jintrac-run",
            facility_name="DEV",
            experiment_id="s1",
            activity_id=simulation.id,
            scientific_metadata=[
                ScientificProperty(name="confinement_mode", value="H-mode")
            ],
        ),
        user=admin_user,
    )
    collections.create(
        CollectionCreate(
            name="scenario",
            facility_name="DEV",
            activity_id=prediction.id,
            scientific_metadata=[
                ScientificProperty(name="confinement_mode", value="L-mode")
            ],
        ),
        user=admin_user,
    )
    collections.create(
        CollectionCreate(
            name="efit-run",
            facility_name="DEV",
            experiment_id="s1",
            activity_id=analysis.id,
            scientific_metadata=[ScientificProperty(name="stage", value="1")],
        ),
        user=admin_user,
    )

    response = test_client.get("/v1/collections/properties", headers=admin_user_token)
    assert response.status_code == 200
    summary = response.json()
    assert summary["total"] == 4
    assert {p["name"] for p in summary["properties"]} == {"confinement_mode", "stage"}

    response = test_client.get(
        "/v1/collections/properties?activity_type=simulation", headers=admin_user_token
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["total"] == 2
    (mode,) = summary["properties"]
    assert mode["name"] == "confinement_mode"
    assert set(mode["values"]) == {"H-mode", "L-mode"}

    response = test_client.get(
        "/v1/facilities/DEV/collections/properties?scope=experiment",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["total"] == 2
    assert {p["name"] for p in summary["properties"]} == {"confinement_mode", "stage"}

    for path in ("/v1/collections", "/v1/facilities/DEV/collections"):
        response = test_client.get(
            f"{path}/properties?name=efit-run", headers=admin_user_token
        )
        assert response.status_code == 200
        assert response.json()["total"] == 1


def test_collection_property_summary_leaves_out_what_the_caller_cannot_read(
    test_client: TestClient, session: Session, non_admin_user_token: dict
):
    FacilityService(session).create(
        FacilityCreate(name="DEV", type="Tokamak", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    _make_experiment(session, "s1")
    ExperimentService(session).create(
        ExperimentCreate(
            id="s2", facility_name="DEV", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )
    collections = CollectionService(session)
    # Without a second readable collection, confinement_mode would be on every
    # collection the caller sees, and a property that cannot divide the scope
    # is left out of the summary.
    collections.create(
        CollectionCreate(name="open-notes", facility_name="DEV", experiment_id="s1"),
        user=admin_user,
    )
    collections.create(
        CollectionCreate(
            name="open-run",
            facility_name="DEV",
            experiment_id="s1",
            scientific_metadata=[
                ScientificProperty(name="confinement_mode", value="H-mode")
            ],
        ),
        user=admin_user,
    )
    collections.create(
        CollectionCreate(
            name="restricted-run",
            facility_name="DEV",
            experiment_id="s2",
            scientific_metadata=[
                ScientificProperty(name="confinement_mode", value="L-mode")
            ],
        ),
        user=admin_user,
    )

    response = test_client.get(
        "/v1/collections/properties", headers=non_admin_user_token
    )
    assert response.status_code == 200
    summary = response.json()
    assert summary["total"] == 2
    (mode,) = summary["properties"]
    assert mode["values"] == ["H-mode"]


def test_collection_property_summary_of_an_unknown_facility_is_a_404(
    test_client: TestClient, admin_user_token: dict
):
    response = test_client.get(
        "/v1/facilities/nope/collections/properties", headers=admin_user_token
    )
    assert response.status_code == 404


def test_list_collections_by_experiment_id_prefix(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _make_facility(session)
    _make_experiment(session, "30420")
    _make_experiment(session, "30520")
    _make_collection(session, "on_30420", facility="DEV", experiment_id="30420")
    _make_collection(session, "on_30520", facility="DEV", experiment_id="30520")
    _make_collection(session, "facility_level", facility="DEV")

    response = test_client.get(
        "/v1/collections?experiment_id_prefix=304", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["on_30420"]

    response = test_client.get(
        "/v1/facilities/DEV/collections?experiment_id_prefix=305",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["on_30520"]

    response = test_client.get(
        "/v1/facilities/DEV/collections/properties?experiment_id_prefix=305",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert response.json()["total"] == 1


def test_collection_read_includes_a_summary_of_its_run(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _make_facility(session)
    jintrac = SourceService(session).create(
        SourceCreate(name="jintrac", kind=SourceKind.SOFTWARE), user=admin_user
    )
    activity = ActivityService(session).create(
        ActivityCreate(
            activity_type=ActivityType.SIMULATION,
            source_id=jintrac.id,
            source_version="v220922",
            started_at=datetime(2026, 10, 3, 9, 12, tzinfo=UTC),
        ),
        user=admin_user,
    )
    bundle = _make_collection(
        session, "jintrac-run", facility="DEV", activity_id=activity.id
    )
    output = DatasetService(session).create(
        DatasetCreate(
            name="core_profiles", level=2, facility_name="DEV", activity_id=activity.id
        ),
        user=admin_user,
    )
    assert output.id is not None
    curated = _make_collection(session, "curated", facility="DEV")
    collections = CollectionService(session)
    collections.add_dataset(bundle, output.id, admin_user)
    collections.add_child_collection(curated, bundle, admin_user)
    summary = {
        "activity_type": "simulation",
        "source": "jintrac",
        "source_version": "v220922",
        "started_at": "2026-10-03T09:12:00Z",
    }

    response = test_client.get(
        "/v1/facilities/DEV/collections", headers=admin_user_token
    )
    assert response.status_code == 200
    by_name = {c["name"]: c for c in response.json()}
    assert by_name["jintrac-run"]["activity"] == summary
    assert by_name["jintrac-run"]["datasets"][0]["activity"] == summary
    assert "activity" not in by_name["curated"]
    assert by_name["curated"]["child_collections"][0]["activity"] == summary


def test_find_facility_collection_by_name(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """A facility's listing finds collections by name at both levels, and
    ``scope=facility`` keeps the one attached to the facility as a whole."""
    _make_facility(session)
    _make_experiment(session)
    facility_level = _make_collection(session, "cfg", facility="DEV")
    experiment_level = _make_collection(
        session, "cfg", facility="DEV", experiment_id="s1"
    )
    _make_collection(session, "other", facility="DEV")

    both = test_client.get(
        "/v1/facilities/DEV/collections?name=cfg", headers=admin_user_token
    )
    facility_only = test_client.get(
        "/v1/facilities/DEV/collections?scope=facility&name=cfg",
        headers=admin_user_token,
    )

    assert [c["id"] for c in both.json()] == [facility_level, experiment_level]
    assert [c["id"] for c in facility_only.json()] == [facility_level]


def test_create_experiment_collection(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """POST /facilities/{facility}/experiments/{experiment}/collections creates an experiment-scoped Collection."""
    _make_facility(session)
    _make_experiment(session)

    response = test_client.post(
        "/v1/facilities/DEV/experiments/s1/collections",
        headers=admin_user_token,
        json={"name": "jintrac-outputs", "title": "JINTRAC outputs"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "jintrac-outputs"
    assert data["facility_name"] == "dev"
    assert data["experiment_id"] == "s1"


def test_read_experiment_collections(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """GET /facilities/{facility}/experiments/{experiment}/collections filters by experiment."""
    _make_facility(session)
    _make_experiment(session, "s1")
    _make_experiment(session, "s2")
    _make_collection(session, "col-s1", facility="DEV", experiment_id="s1")
    _make_collection(session, "col-s2", facility="DEV", experiment_id="s2")

    response = test_client.get(
        "/v1/facilities/DEV/experiments/s1/collections", headers=admin_user_token
    )
    assert response.status_code == 200
    names = [c["name"] for c in response.json()]
    assert "col-s1" in names
    assert "col-s2" not in names


def test_find_experiment_collection_by_name(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """An experiment's listing finds its collection by name."""
    _make_facility(session)
    _make_experiment(session)
    _make_collection(session, "run-out", facility="DEV", experiment_id="s1")
    _make_collection(session, "run-in", facility="DEV", experiment_id="s1")

    response = test_client.get(
        "/v1/facilities/DEV/experiments/s1/collections?name=run-out",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert [c["name"] for c in response.json()] == ["run-out"]


def test_update_collection(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """PATCH /collections/{id} applies a partial update."""
    col_id = _make_collection(session, "before")

    response = test_client.patch(
        f"/v1/collections/{col_id}",
        headers=admin_user_token,
        json={"title": "After"},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "After"


def test_delete_collection(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """DELETE /collections/{id} removes the Collection and returns 204."""
    col_id = _make_collection(session, "to-delete")

    response = test_client.delete(f"/v1/collections/{col_id}", headers=admin_user_token)
    assert response.status_code == 204

    # Confirm it is gone
    get_response = test_client.get(
        f"/v1/collections/{col_id}", headers=admin_user_token
    )
    assert get_response.status_code == 404


def test_add_and_remove_dataset_membership(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """POST /collections/{id}/datasets/{ds_id} adds a member; DELETE removes it."""
    _make_facility(session)
    _make_experiment(session)
    ds_id = _make_dataset(session, name="profiles", facility="DEV", experiment_id="s1")
    col_id = _make_collection(session, "run")

    # Add
    add_resp = test_client.post(
        f"/v1/collections/{col_id}/datasets/{ds_id}",
        headers=admin_user_token,
    )
    assert add_resp.status_code == 201
    assert add_resp.json() == {"collection": col_id, "dataset": ds_id}

    # Verify inlined in GET response
    get_resp = test_client.get(f"/v1/collections/{col_id}", headers=admin_user_token)
    dataset_ids = [d["id"] for d in get_resp.json().get("datasets", [])]
    assert ds_id in dataset_ids

    # Remove
    del_resp = test_client.delete(
        f"/v1/collections/{col_id}/datasets/{ds_id}",
        headers=admin_user_token,
    )
    assert del_resp.status_code == 204

    # Confirm removed
    get_after = test_client.get(f"/v1/collections/{col_id}", headers=admin_user_token)
    assert get_after.json().get("datasets") is None


def test_add_dataset_duplicate_returns_409(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """Adding the same Dataset twice returns 409 Conflict."""
    _make_facility(session)
    ds_id = _make_dataset(session, facility="DEV")
    col_id = _make_collection(session, "run")

    test_client.post(
        f"/v1/collections/{col_id}/datasets/{ds_id}", headers=admin_user_token
    )
    response = test_client.post(
        f"/v1/collections/{col_id}/datasets/{ds_id}", headers=admin_user_token
    )
    assert response.status_code == 409


def test_add_and_remove_child_collection(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """POST /collections/{parent}/collections/{child} nests a child; DELETE unlinks it."""
    parent_id = _make_collection(session, "parent")
    child_id = _make_collection(session, "child")

    add_resp = test_client.post(
        f"/v1/collections/{parent_id}/collections/{child_id}",
        headers=admin_user_token,
    )
    assert add_resp.status_code == 201
    assert add_resp.json() == {"parent": parent_id, "child": child_id}

    # Verify child appears in parent's read model
    get_resp = test_client.get(f"/v1/collections/{parent_id}", headers=admin_user_token)
    child_ids = [c["id"] for c in get_resp.json().get("child_collections", [])]
    assert child_id in child_ids

    # Remove
    del_resp = test_client.delete(
        f"/v1/collections/{parent_id}/collections/{child_id}",
        headers=admin_user_token,
    )
    assert del_resp.status_code == 204

    get_after = test_client.get(
        f"/v1/collections/{parent_id}", headers=admin_user_token
    )
    assert get_after.json().get("child_collections") is None


def test_add_child_collection_self_reference_returns_422(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """Nesting a Collection inside itself returns 422."""
    col_id = _make_collection(session, "self")

    response = test_client.post(
        f"/v1/collections/{col_id}/collections/{col_id}",
        headers=admin_user_token,
    )
    assert response.status_code == 422


@pytest.mark.parametrize("length", [2, 4])
def test_add_child_collection_cycle_returns_422(
    test_client: TestClient, session: Session, admin_user_token: dict, length: int
):
    ids = [_make_collection(session, f"chain-{i}") for i in range(length)]
    for parent, child in pairwise(ids):
        response = test_client.post(
            f"/v1/collections/{parent}/collections/{child}",
            headers=admin_user_token,
        )
        assert response.status_code == 201

    response = test_client.post(
        f"/v1/collections/{ids[-1]}/collections/{ids[0]}",
        headers=admin_user_token,
    )
    assert response.status_code == 422
    assert "cycle" in response.json()["detail"]
    assert session.get(CollectionMember, (ids[-1], ids[0])) is None
    for parent, child in pairwise(ids):
        assert session.get(CollectionMember, (parent, child)) is not None


def test_add_child_collection_allows_shared_descendants(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    root, left, right, leaf = [
        _make_collection(session, name) for name in ("root", "left", "right", "leaf")
    ]
    for parent, child in (
        (left, leaf),
        (right, leaf),
        (root, left),
        (root, right),
        (root, leaf),
    ):
        response = test_client.post(
            f"/v1/collections/{parent}/collections/{child}",
            headers=admin_user_token,
        )
        assert response.status_code == 201


@pytest.mark.parametrize("closes_cycle", [False, True])
def test_add_child_collection_handles_an_existing_cycle(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
    closes_cycle: bool,
):
    first, second, descendant, unrelated = [
        _make_collection(session, name)
        for name in ("first", "second", "descendant", "unrelated")
    ]
    # Legacy databases may contain cycles created before validation existed.
    session.add_all(
        [
            CollectionMember(parent=first, child=second),
            CollectionMember(parent=second, child=first),
            CollectionMember(parent=second, child=descendant),
        ]
    )
    session.commit()

    parent = descendant if closes_cycle else unrelated
    response = test_client.post(
        f"/v1/collections/{parent}/collections/{first}",
        headers=admin_user_token,
    )
    assert response.status_code == (422 if closes_cycle else 201)


@pytest.mark.parametrize("accept", ["application/json", "application/ld+json"])
def test_collection_read_handles_an_existing_cycle(
    test_client: TestClient, session: Session, admin_user_token: dict, accept: str
):
    first = _make_collection(session, "first")
    second = _make_collection(session, "second")
    session.add_all(
        [
            CollectionMember(parent=first, child=second),
            CollectionMember(parent=second, child=first),
        ]
    )
    session.commit()

    response = test_client.get(
        f"/v1/collections/{first}",
        headers={**admin_user_token, "Accept": accept},
    )
    assert response.status_code == 200
    if accept == "application/json":
        children = response.json()["child_collections"]
        assert [child["id"] for child in children] == [second]
        assert children[0].get("child_collections") is None
    else:
        assert resource(response.json())["dcat:catalog"] == [
            {
                "@id": f"http://testserver/collections/{second}",
                "@type": "dcat:Catalog",
                "dct:title": "second",
            }
        ]


def test_collection_listing_jsonld_holds_each_collections_node_in_order(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """A listing in JSON-LD is one document whose ``@graph`` holds the node each
    collection's own read gives, in listing order."""
    _make_facility(session)
    _make_experiment(session)
    ds_id = _make_dataset(session, "member-ds", "DEV", "s1")
    efit = SourceService(session).create(
        SourceCreate(name="efit", kind=SourceKind.SOFTWARE), user=admin_user
    )
    analysis = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS, source_id=efit.id),
        user=admin_user,
    )
    first = _make_collection(session, "first", activity_id=analysis.id)
    second = _make_collection(session, "second")
    CollectionService(session).add_dataset(first, ds_id, user=admin_user)
    ld = {**admin_user_token, "accept": "application/ld+json"}

    response = test_client.get("/v1/collections?scope=global", headers=ld)

    assert response.headers["content-type"].startswith("application/ld+json")
    assert response.json()["@graph"] == [
        resource(test_client.get(f"/v1/collections/{first}", headers=ld).json()),
        resource(test_client.get(f"/v1/collections/{second}", headers=ld).json()),
    ]


def test_collection_jsonld_response(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """GET /collections/{id} with Accept: application/ld+json returns a
    document typed as both dcat:Catalog and prov:Collection."""
    col_id = _make_collection(session, "ld-col")

    response = test_client.get(
        f"/v1/collections/{col_id}",
        headers={**admin_user_token, "accept": "application/ld+json"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/ld+json")
    data = resource(response.json())
    assert data["@type"] == ["dcat:Catalog", "prov:Collection"]
    # No root_url set → no dcat:distribution node
    assert "dcat:distribution" not in data


def test_collection_jsonld_members_as_prov_had_member(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """Member datasets are linked as prov:hadMember on the prov:Collection."""
    _make_facility(session, "DEV")
    _make_experiment(session, "s1", "DEV")
    ds_id = _make_dataset(session, "member-ds", "DEV", "s1")
    col_id = _make_collection(session, "prov-col")
    CollectionService(session).add_dataset(col_id, ds_id, user=admin_user)

    response = test_client.get(
        f"/v1/collections/{col_id}",
        headers={**admin_user_token, "accept": "application/ld+json"},
    )
    assert response.status_code == 200
    data = resource(response.json())
    assert "prov:Collection" in data["@type"]
    assert data["prov:hadMember"] == [{"@id": f"http://testserver/datasets/{ds_id}"}]


def test_collection_jsonld_includes_root_url_distribution(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """When a Collection has ``root_url``, JSON-LD includes a dcat:distribution
    node with dcat:accessURL pointing at the store root. A collection backed by a
    single store is addressable as a whole, so the store root is the collection's
    distribution rather than a property of each member."""
    collection = CollectionService(session).create(
        CollectionCreate(
            name="ld-col-root",
            root_url="s3://fds-data/shots/50000/analysed",
        ),
        user=admin_user,
    )

    response = test_client.get(
        f"/v1/collections/{collection.id}",
        headers={**admin_user_token, "accept": "application/ld+json"},
    )
    assert response.status_code == 200
    data = resource(response.json())
    assert data["dcat:distribution"] == {
        "@type": "dcat:Distribution",
        "dcat:accessURL": "s3://fds-data/shots/50000/analysed",
    }


def test_collection_activity_not_found_when_no_activity(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """GET /collections/{id}/activity returns 404 when no activity is linked."""
    col_id = _make_collection(session, "no-prov")

    response = test_client.get(
        f"/v1/collections/{col_id}/activity", headers=admin_user_token
    )
    assert response.status_code == 404


def _make_restricted_collection_with_activity(session: Session) -> int:
    source = SourceService(session).create(
        SourceCreate(name="col-run-code", kind=SourceKind.SOFTWARE), user=admin_user
    )
    assert source.id is not None
    activity = ActivityService(session).create(
        ActivityCreate(source_id=source.id, parameters={"confidential": "run"}),
        user=admin_user,
    )
    col = CollectionService(session).create(
        CollectionCreate(
            name="secret-col",
            access_level=AccessLevel.RESTRICTED,
            activity_id=activity.id,
        ),
        user=admin_user,
    )
    assert col.id is not None
    session.commit()
    return col.id


def test_restricted_collection_activity_is_not_public(
    test_client: TestClient, session: Session
):
    """The activity sub-resource is refused, like the collection itself."""
    col_id = _make_restricted_collection_with_activity(session)

    response = test_client.get(f"/v1/collections/{col_id}/activity")
    assert response.status_code == 401, response.text
    assert "confidential" not in response.text


def test_restricted_collection_activity_read_is_audited(
    test_client: TestClient, session: Session, admin_user_token: dict, log_lines
):
    col_id = _make_restricted_collection_with_activity(session)
    log_lines()

    response = test_client.get(
        f"/v1/collections/{col_id}/activity", headers=admin_user_token
    )
    assert response.status_code == 200, response.text
    (line,) = [
        entry
        for entry in log_lines()
        if entry.get("logger") == "fds.audit" and entry["event"] == "request"
    ]
    assert line["restricted_read"] == {"collection": [col_id]}


def test_collection_include_storage_options(
    test_client: TestClient, session: Session, admin_user_token: dict, mocker
):
    """include_storage_options=true enriches inline datasets on any Collection endpoint."""
    _make_facility(session, "CRED")
    _make_experiment(session, "s99", "CRED")
    ds_id = _make_dataset(session, "cred-ds", "CRED", "s99")
    col_id = _make_collection(session, "cred-col", "CRED", "s99")
    CollectionService(session).add_dataset(col_id, ds_id, user=admin_user)

    mock_provider = mocker.MagicMock()
    mock_provider.generate_credentials.return_value = {
        "s3://bucket/cred-ds": S3Credentials(
            access_key_id="c_key",
            secret_access_key="c_sec",
            session_token="c_tok",
            expiration=datetime.fromisoformat("2026-01-01T00:00:00+00:00"),
        )
    }
    mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint",
        return_value=mock_provider,
    )

    # Without flag: datasets inlined but no credentials
    resp = test_client.get(f"/v1/collections/{col_id}", headers=admin_user_token)
    assert resp.status_code == 200
    assert resp.json()["datasets"][0].get("storage_options") is None

    # With flag: credentials present on every inlined dataset
    resp2 = test_client.get(
        f"/v1/collections/{col_id}?include_storage_options=true",
        headers=admin_user_token,
    )
    assert resp2.status_code == 200
    ds = resp2.json()["datasets"][0]
    assert ds["storage_options"]["key"] == "c_key"
    assert ds["storage_options"]["secret"] == "c_sec"


def test_collection_jsonld_carries_scientific_metadata(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """An Activity's bundle's claims project the same way an Experiment's or a Dataset's do."""
    collection = CollectionService(session).create(
        CollectionCreate(
            name="ld-sci-col",
            scientific_metadata=[
                ScientificProperty(name="confinement_mode", value="H-mode"),
                ScientificProperty(name="plasma_current", value=0.4, unit="MA"),
            ],
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        f"/v1/collections/{collection.id}",
        headers={**admin_user_token, "accept": "application/ld+json"},
    )

    assert response.status_code == 200
    props = resource(response.json())["schema:additionalProperty"]
    assert [p["schema:name"] for p in props] == ["confinement_mode", "plasma_current"]
    assert props[0]["@type"] == "schema:PropertyValue"
    assert props[1]["schema:unitText"] == "MA"


def _public_collection_with_members(
    session: Session,
) -> tuple[int, list[int], list[int]]:
    """A public collection holding three public datasets and three child collections."""
    FacilityService(session).create(
        FacilityCreate(name="DEV", type="Tokamak", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    service = CollectionService(session)
    parent = service.create(
        CollectionCreate(name="parent", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    assert parent.id is not None
    datasets = [_make_dataset(session, f"ds{i}") for i in range(3)]
    children = []
    for i in range(3):
        child = service.create(
            CollectionCreate(name=f"child{i}", access_level=AccessLevel.PUBLIC),
            user=admin_user,
        )
        assert child.id is not None
        children.append(child.id)
    for ds in datasets:
        service.add_dataset(parent.id, ds, admin_user)
    for child in children:
        service.add_child_collection(parent.id, child, admin_user)
    return parent.id, datasets, children


def test_collection_datasets_paged_by_id(test_client: TestClient, session: Session):
    parent, datasets, _ = _public_collection_with_members(session)

    first = test_client.get(f"/v1/collections/{parent}/datasets?limit=2")
    rest = test_client.get(f"/v1/collections/{parent}/datasets?offset=2&limit=2")

    assert first.status_code == 200
    assert [d["id"] for d in first.json()] == datasets[:2]
    assert [d["id"] for d in rest.json()] == datasets[2:]


def test_child_collections_paged_by_id_without_their_members(
    test_client: TestClient, session: Session
):
    parent, _, children = _public_collection_with_members(session)
    CollectionService(session).add_dataset(
        children[0], _make_dataset(session, "nested"), admin_user
    )

    first = test_client.get(f"/v1/collections/{parent}/collections?limit=2")
    rest = test_client.get(f"/v1/collections/{parent}/collections?offset=2&limit=2")

    assert first.status_code == 200
    assert [c["id"] for c in first.json()] == children[:2]
    assert [c["id"] for c in rest.json()] == children[2:]
    assert "datasets" not in first.json()[0]


def test_collection_members_of_missing_collection_return_404(test_client: TestClient):
    assert test_client.get("/v1/collections/999999/datasets").status_code == 404
    assert test_client.get("/v1/collections/999999/collections").status_code == 404


def test_collection_read_inlines_only_the_first_page_of_members(
    test_client: TestClient, session: Session, monkeypatch
):
    monkeypatch.setattr(collection_service_module, "INLINE_MEMBERS", 2)
    parent, datasets, children = _public_collection_with_members(session)

    read = test_client.get(f"/v1/collections/{parent}").json()
    ld = resource(
        test_client.get(
            f"/v1/collections/{parent}", headers={"accept": "application/ld+json"}
        ).json()
    )

    assert [d["id"] for d in read["datasets"]] == datasets[:2]
    assert [c["id"] for c in read["child_collections"]] == children[:2]
    assert len(ld["dcat:dataset"]) == 2
    assert len(ld["dcat:catalog"]) == 2


def test_listing_caps_inlined_members_per_collection(
    test_client: TestClient, session: Session, monkeypatch
):
    """Each listed collection inlines its own first page, not a share of one."""
    monkeypatch.setattr(collection_service_module, "INLINE_MEMBERS", 2)
    parent, datasets, children = _public_collection_with_members(session)
    service = CollectionService(session)
    sibling = service.create(
        CollectionCreate(name="sibling", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    assert sibling.id is not None
    # Added in reverse id order: the inlined page must still be in id order.
    for ds in reversed(datasets):
        service.add_dataset(sibling.id, ds, admin_user)

    listed = test_client.get("/v1/collections?scope=global").json()
    by_id = {c["id"]: c for c in listed}

    assert [d["id"] for d in by_id[parent]["datasets"]] == datasets[:2]
    assert [c["id"] for c in by_id[parent]["child_collections"]] == children[:2]
    # A dataset in both collections is inlined in both.
    assert [d["id"] for d in by_id[sibling.id]["datasets"]] == datasets[:2]
    assert "child_collections" not in by_id[sibling.id]


def test_listing_records_restricted_members_it_inlines(
    test_client: TestClient, session: Session, admin_user_token: dict, log_lines
):
    parent, _, _ = _public_collection_with_members(session)
    service = CollectionService(session)
    restricted = DatasetService(session).create(
        DatasetCreate(
            name="thomson",
            url="s3://bucket/thomson",
            facility_name="DEV",
            access_level=AccessLevel.RESTRICTED,
        ),
        user=admin_user,
    )
    assert restricted.id is not None
    service.add_dataset(parent, restricted.id, admin_user)
    log_lines()

    response = test_client.get("/v1/collections?scope=global", headers=admin_user_token)
    assert response.status_code == 200, response.text
    (line,) = [
        entry
        for entry in log_lines()
        if entry.get("logger") == "fds.audit" and entry["event"] == "request"
    ]
    assert line["restricted_listed"] == {"dataset": [restricted.id]}


def test_collection_members_listed_only_where_readable(
    test_client: TestClient, session: Session
):
    parent, datasets, children = _public_collection_with_members(session)
    service = CollectionService(session)
    team_ds = DatasetService(session).create(
        DatasetCreate(
            name="team-notes",
            url="s3://bucket/team-notes",
            facility_name="DEV",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["dev_team"],
        ),
        user=admin_user,
    )
    team_col = service.create(
        CollectionCreate(
            name="team-col",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["dev_team"],
        ),
        user=admin_user,
    )
    assert team_ds.id is not None and team_col.id is not None
    service.add_dataset(parent, team_ds.id, admin_user)
    service.add_child_collection(parent, team_col.id, admin_user)

    read = test_client.get(f"/v1/collections/{parent}").json()
    ld = resource(
        test_client.get(
            f"/v1/collections/{parent}", headers={"accept": "application/ld+json"}
        ).json()
    )
    paged_ds = test_client.get(f"/v1/collections/{parent}/datasets").json()
    paged_cols = test_client.get(f"/v1/collections/{parent}/collections").json()

    assert [d["id"] for d in read["datasets"]] == datasets
    assert [c["id"] for c in read["child_collections"]] == children
    assert [d["id"] for d in paged_ds] == datasets
    assert [c["id"] for c in paged_cols] == children
    members = {m["@id"] for m in ld["prov:hadMember"]}
    assert not any(m.endswith(f"/datasets/{team_ds.id}") for m in members)
    assert not any(m.endswith(f"/collections/{team_col.id}") for m in members)


def _mast_experiments(session: Session) -> None:
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Spherical", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    ExperimentService(session).create(
        ExperimentCreate(id="30421", facility_name="MAST"), user=admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(id="30420", facility_name="MAST"), user=admin_user
    )
    session.commit()


def _register(
    client: TestClient, token: dict, name: str, experiment_id="30421", **body
):
    return client.post(
        f"/v1/facilities/mast/experiments/{experiment_id}/collections",
        headers=token,
        json={"name": name, "access_level": "public", **body},
    )


def _listed(client: TestClient, token: dict, query: str = "") -> list[int]:
    response = client.get(
        f"/v1/facilities/mast/experiments/30421/collections{query}", headers=token
    )
    return [c["id"] for c in response.json()]


def test_a_collection_replaces_an_earlier_pass(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    old = _register(test_client, admin_user_token, "chain-pass-1").json()

    new = _register(test_client, admin_user_token, "chain-pass-2", replaces=[old["id"]])

    assert new.status_code == 201, new.text
    read = test_client.get(
        f"/v1/collections/{new.json()['id']}", headers=admin_user_token
    )
    assert read.json()["replaces"] == [old["id"]]
    old_read = test_client.get(f"/v1/collections/{old['id']}", headers=admin_user_token)
    assert old_read.json()["replaced_by"] == [new.json()["id"]]


def test_listings_leave_out_replaced_collections(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    old = _register(test_client, admin_user_token, "chain-pass-1").json()
    new = _register(
        test_client, admin_user_token, "chain-pass-2", replaces=[old["id"]]
    ).json()

    everywhere = test_client.get("/v1/collections", headers=admin_user_token).json()
    on_facility = test_client.get(
        "/v1/facilities/mast/collections", headers=admin_user_token
    ).json()
    summary = test_client.get(
        "/v1/collections/properties", headers=admin_user_token
    ).json()

    assert _listed(test_client, admin_user_token) == [new["id"]]
    assert [c["id"] for c in everywhere] == [new["id"]]
    assert [c["id"] for c in on_facility] == [new["id"]]
    assert summary["total"] == 1
    assert _listed(test_client, admin_user_token, "?include_replaced=true") == [
        old["id"],
        new["id"],
    ]


def test_a_replacement_is_filed_in_the_same_place(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    old = _register(test_client, admin_user_token, "chain-pass-1", "30420").json()

    response = _register(
        test_client, admin_user_token, "chain-pass-2", replaces=[old["id"]]
    )

    assert response.status_code == 422
    assert "same place" in response.json()["detail"]


def test_replacing_a_missing_collection_is_not_found(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    response = _register(
        test_client, admin_user_token, "chain-pass-2", replaces=[999999]
    )

    assert response.status_code == 404


def test_a_new_pass_is_created_with_its_datasets(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    efm = _make_dataset(session, "efm", facility="MAST", experiment_id="30421")
    amc = _make_dataset(session, "amc", facility="MAST", experiment_id="30421")
    old = _register(test_client, admin_user_token, "analysed-pass0").json()

    response = _register(
        test_client,
        admin_user_token,
        "analysed-pass1",
        replaces=[old["id"]],
        datasets=[amc, efm],
    )

    assert response.status_code == 201, response.text
    created = response.json()
    assert [d["id"] for d in created["datasets"]] == [efm, amc]
    assert created["replaces"] == [old["id"]]


def test_a_missing_dataset_saves_no_collection(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    efm = _make_dataset(session, "efm", facility="MAST", experiment_id="30421")

    response = _register(
        test_client, admin_user_token, "analysed-pass0", datasets=[efm, 999999]
    )

    assert response.status_code == 404
    assert "999999" in response.json()["detail"]
    assert _listed(test_client, admin_user_token, "?include_replaced=true") == []


def test_a_dataset_listed_twice_is_added_once(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    efm = _make_dataset(session, "efm", facility="MAST", experiment_id="30421")

    response = _register(
        test_client, admin_user_token, "analysed-pass0", datasets=[efm, efm]
    )

    assert response.status_code == 201, response.text
    assert [d["id"] for d in response.json()["datasets"]] == [efm]


def test_a_collection_cannot_replace_itself(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    collection = _register(test_client, admin_user_token, "chain-pass-1").json()

    response = test_client.patch(
        f"/v1/collections/{collection['id']}",
        headers=admin_user_token,
        json={"replaces": [collection["id"]]},
    )

    assert response.status_code == 422


def test_a_collection_cannot_replace_one_that_already_replaces_it(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    first = _register(test_client, admin_user_token, "chain-pass-1").json()
    second = _register(
        test_client, admin_user_token, "chain-pass-2", replaces=[first["id"]]
    ).json()

    response = test_client.patch(
        f"/v1/collections/{first['id']}",
        headers=admin_user_token,
        json={"replaces": [second["id"]]},
    )

    assert response.status_code == 422
    assert "already replaces" in response.json()["detail"]


def test_an_update_sets_and_clears_the_replacements(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    old = _register(test_client, admin_user_token, "chain-pass-1").json()
    new = _register(test_client, admin_user_token, "chain-pass-2").json()

    linked = test_client.patch(
        f"/v1/collections/{new['id']}",
        headers=admin_user_token,
        json={"replaces": [old["id"]]},
    )
    listed_while_linked = _listed(test_client, admin_user_token)
    cleared = test_client.patch(
        f"/v1/collections/{new['id']}",
        headers=admin_user_token,
        json={"replaces": []},
    )

    assert linked.status_code == 200, linked.text
    assert listed_while_linked == [new["id"]]
    assert cleared.status_code == 200, cleared.text
    assert _listed(test_client, admin_user_token) == [old["id"], new["id"]]


def test_deleting_the_replaced_collection_clears_the_link(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    old = _register(test_client, admin_user_token, "chain-pass-1").json()
    new = _register(
        test_client, admin_user_token, "chain-pass-2", replaces=[old["id"]]
    ).json()

    deleted = test_client.delete(
        f"/v1/collections/{old['id']}", headers=admin_user_token
    )

    assert deleted.status_code == 204
    read = test_client.get(f"/v1/collections/{new['id']}", headers=admin_user_token)
    assert "replaces" not in read.json()


def _public_with_restricted_replacement(session: Session) -> tuple[int, int]:
    """The ids of a public collection and of a restricted collection replacing it."""
    collections = CollectionService(session)
    old = collections.create(
        CollectionCreate(
            name="chain-pass-1",
            facility_name="MAST",
            experiment_id="30421",
            access_level=AccessLevel.PUBLIC,
        ),
        admin_user,
    )
    assert old.id is not None
    new = collections.create(
        CollectionCreate(
            name="chain-pass-2",
            facility_name="MAST",
            experiment_id="30421",
            access_level=AccessLevel.RESTRICTED,
            replaces=[old.id],
        ),
        admin_user,
    )
    session.commit()
    assert new.id is not None
    return old.id, new.id


def test_a_replacement_the_reader_cannot_read_is_not_named(
    test_client: TestClient, session: Session, non_admin_user_token: dict
):
    _mast_experiments(session)
    old, _ = _public_with_restricted_replacement(session)

    as_reader = test_client.get(f"/v1/collections/{old}", headers=non_admin_user_token)

    assert as_reader.status_code == 200
    assert "replaced_by" not in as_reader.json()


def test_a_reader_who_cannot_read_the_replacement_lists_the_original(
    test_client: TestClient, session: Session, non_admin_user_token: dict
):
    _mast_experiments(session)
    old, new = _public_with_restricted_replacement(session)

    as_admin = CollectionService(session).get_collections_for_experiment(
        "30421", facility_name="MAST", user=admin_user
    )

    assert _listed(test_client, non_admin_user_token) == [old]
    assert [c.id for c in as_admin] == [new]


def test_replacements_link_each_other_in_jsonld(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_experiments(session)
    old = _register(test_client, admin_user_token, "chain-pass-1").json()
    new = _register(
        test_client, admin_user_token, "chain-pass-2", replaces=[old["id"]]
    ).json()
    ld = {**admin_user_token, "Accept": "application/ld+json"}

    old_node = resource(
        test_client.get(f"/v1/collections/{old['id']}", headers=ld).json()
    )
    new_node = resource(
        test_client.get(f"/v1/collections/{new['id']}", headers=ld).json()
    )

    assert new_node["dct:replaces"] == [{"@id": old_node["@id"]}]
    assert old_node["dct:isReplacedBy"] == [{"@id": new_node["@id"]}]
