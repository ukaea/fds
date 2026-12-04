from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.experiment import AccessLevel, ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService

admin_user = AuthenticatedUser(id="test-admin", roles=("fds-admin",))


def test_create_experiment_nested_endpoint(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    facility_service = FacilityService(session)
    mast = facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    session.commit()

    experiment_data = {"id": "experiment-54321", "access_level": "public"}

    response = test_client.post(
        f"/v1/facilities/{mast.name}/experiments/",
        headers=admin_user_token,
        json=experiment_data,
    )
    assert response.status_code == 201
    data = response.json()
    assert data["id"] == "experiment-54321"


def test_started_at_without_an_offset_is_taken_as_utc(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    FacilityService(session).create(FacilityCreate(name="MAST"), user=admin_user)
    session.commit()

    response = test_client.post(
        "/v1/facilities/mast/experiments/",
        headers=admin_user_token,
        json={"id": "28352", "started_at": "2012-01-27T15:52:00"},
    )
    assert response.status_code == 201
    assert response.json()["started_at"] == "2012-01-27T15:52:00Z"


def test_started_at_with_an_offset_is_returned_in_utc(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    FacilityService(session).create(FacilityCreate(name="MAST"), user=admin_user)
    session.commit()

    response = test_client.post(
        "/v1/facilities/mast/experiments/",
        headers=admin_user_token,
        json={"id": "29000", "started_at": "2012-07-03T10:15:00+01:00"},
    )
    assert response.status_code == 201
    assert response.json()["started_at"] == "2012-07-03T09:15:00Z"


def test_create_experiment_with_grouped_metadata(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    FacilityService(session).create(FacilityCreate(name="RIG"), user=admin_user)
    session.commit()

    coolant = {
        "name": "coolant",
        "properties": [
            {"name": "type", "value": "water"},
            {
                "name": "thermocouple",
                "properties": [
                    {"name": "id", "value": "T1"},
                    {"name": "max", "value": 850, "unit": "°C"},
                ],
            },
        ],
    }
    response = test_client.post(
        "/v1/facilities/RIG/experiments/",
        headers=admin_user_token,
        json={"id": "1001", "scientific_metadata": [coolant]},
    )
    assert response.status_code == 201

    experiment = test_client.get("/v1/facilities/RIG/experiments/1001").json()
    assert experiment["scientific_metadata"] == [coolant]


def test_create_experiment_rejects_a_property_name_containing_a_dot(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    FacilityService(session).create(FacilityCreate(name="RIG"), user=admin_user)
    session.commit()

    response = test_client.post(
        "/v1/facilities/RIG/experiments/",
        headers=admin_user_token,
        json={
            "id": "1001",
            "scientific_metadata": [{"name": "coolant.type", "value": "water"}],
        },
    )
    assert response.status_code == 422


def test_create_experiment_rejects_an_object_value(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    FacilityService(session).create(FacilityCreate(name="RIG"), user=admin_user)
    session.commit()

    response = test_client.post(
        "/v1/facilities/RIG/experiments/",
        headers=admin_user_token,
        json={
            "id": "1001",
            "scientific_metadata": [{"name": "coolant", "value": {"type": "water"}}],
        },
    )
    assert response.status_code == 422


def test_create_experiment_conflict(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    facility_service = FacilityService(session)
    mast = facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    facility_service.create(FacilityCreate(name="JET", type="Tokamak"), user=admin_user)
    session.commit()

    experiment_data = {"id": "experiment-conflict", "facility_name": "JET"}

    response = test_client.post(
        f"/v1/facilities/{mast.name}/experiments/",
        headers=admin_user_token,
        json=experiment_data,
    )
    assert response.status_code == 409
    detail = response.json()["detail"].lower()
    assert "does not match" in detail


def test_update_experiment_nested_facility_change(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    facility_service = FacilityService(session)
    experiment_service = ExperimentService(session)
    admin_user = AuthenticatedUser(id="admin", roles=("fds-admin",))

    mast = facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    _jet = facility_service.create(
        FacilityCreate(name="JET", type="Tokamak"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(
            id="experiment-to-move",
            facility_name="MAST",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    session.commit()

    # Try to move from MAST to JET via nested endpoint - should fail
    update_data = {"facility_name": "JET"}
    response = test_client.patch(
        f"/v1/facilities/{mast.name}/experiments/{experiment.id}",
        headers=admin_user_token,
        json=update_data,
    )
    assert response.status_code == 409

    # Verify it did NOT move
    updated_experiment = experiment_service.get(("MAST", experiment.id))
    assert updated_experiment is not None
    assert updated_experiment.facility_name == "mast"


def test_update_experiment_nested_mismatch_404(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    facility_service = FacilityService(session)
    experiment_service = ExperimentService(session)
    admin_user = AuthenticatedUser(id="admin", roles=("fds-admin",))

    facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    jet = facility_service.create(
        FacilityCreate(name="JET", type="Tokamak"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-on-mast", facility_name="MAST"), user=admin_user
    )
    session.commit()

    # Try to update via JET endpoint although it belongs to MAST
    response = test_client.patch(
        f"/v1/facilities/{jet.name}/experiments/{experiment.id}",
        headers=admin_user_token,
        json={"access_level": "restricted"},
    )
    assert response.status_code == 404


def test_delete_experiment(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    facility_service = FacilityService(session)
    experiment_service = ExperimentService(session)
    admin_user = AuthenticatedUser(id="admin", roles=("fds-admin",))

    mast = facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-to-delete", facility_name="MAST"),
        user=admin_user,
    )
    session.commit()

    response = test_client.delete(
        f"/v1/facilities/{mast.name}/experiments/{experiment.id}",
        headers=admin_user_token,
    )
    assert response.status_code == 204

    # Verify it's deleted
    assert experiment_service.get((mast.name, experiment.id)) is None


def test_delete_experiment_unauthorized(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
    jet_writer_token: dict,
):
    facility_service = FacilityService(session)
    experiment_service = ExperimentService(session)
    admin_user = AuthenticatedUser(id="admin", roles=("fds-admin",))

    mast = facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-protected", facility_name="MAST"),
        user=admin_user,
    )
    session.commit()

    response = test_client.delete(
        f"/v1/facilities/{mast.name}/experiments/{experiment.id}",
        headers=jet_writer_token,
    )
    assert response.status_code == 403

    assert experiment_service.get((mast.name, experiment.id)) is not None


def test_scientific_metadata_roundtrip(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    session.commit()

    sci_meta = [
        {"name": "plasma_current", "value": 0.8, "unit": "MA"},
        {"name": "confinement_mode", "value": "H-mode"},
        {"name": "disrupted", "value": False},
    ]
    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        headers=admin_user_token,
        json={
            "id": "sci-30420",
            "access_level": "public",
            "scientific_metadata": sci_meta,
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["scientific_metadata"] is not None
    assert len(data["scientific_metadata"]) == 3
    assert data["scientific_metadata"][0]["name"] == "plasma_current"
    assert data["scientific_metadata"][0]["unit"] == "MA"
    assert data["scientific_metadata"][2]["value"] is False


def test_experiment_metadata_fields_roundtrip(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    facility_service = FacilityService(session)
    facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    session.commit()

    started_at = "2024-03-15T14:32:00+00:00"
    experiment_data = {
        "id": "30420",
        "started_at": started_at,
        "publisher": "UKAEA",
        "creator": "J. Smith",
        "access_level": "public",
    }

    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        headers=admin_user_token,
        json=experiment_data,
    )
    assert response.status_code == 201
    data = response.json()
    assert data["started_at"].startswith("2024-03-15T14:32:00")
    assert data["publisher"] == "UKAEA"
    assert data["creator"] == "J. Smith"

    response = test_client.get(
        "/v1/facilities/MAST/experiments/30420", headers=admin_user_token
    )
    assert response.status_code == 200
    data = response.json()
    assert data["started_at"].startswith("2024-03-15T14:32:00")
    assert data["creator"] == "J. Smith"


def test_read_experiments_include_facility(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    facility_service = FacilityService(session)
    experiment_service = ExperimentService(session)

    mast = facility_service.create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="experiment-1", facility_name="MAST"), user=admin_user
    )
    session.commit()

    # Default: facility should be excluded
    response = test_client.get(
        f"/v1/facilities/{mast.name}/experiments/", headers=admin_user_token
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert "facility" not in data[0]
    assert "facility_id" not in data[0]

    # With include_facility=True: facility should be present
    response = test_client.get(
        f"/v1/facilities/{mast.name}/experiments/?include_facility=true",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert "facility" in data[0]
    assert data[0]["facility"]["name"] == "mast"
    assert "facility_id" not in data[0]
