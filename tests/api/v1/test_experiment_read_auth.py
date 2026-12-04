from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.experiment import AccessLevel, ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService


def test_read_public_experiment_anonymous(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: Public Experiment on MAST
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    experiment_service = ExperimentService(session)
    # Note: AccessLevel.PUBLIC is explicit
    experiment = experiment_service.create(
        ExperimentCreate(
            id="experiment-public",
            facility_name="MAST",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    session.commit()

    # Act: Read without token
    response = test_client.get(f"/v1/facilities/MAST/experiments/{experiment.id}")

    # Assert: Success
    assert response.status_code == 200
    assert response.json()["id"] == "experiment-public"


def test_read_restricted_experiment_anonymous(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: Restricted Experiment
    FacilityService(session).create(
        FacilityCreate(name="JET", type="Tokamak"), user=admin_user
    )
    experiment_service = ExperimentService(session)
    # Default is Restricted if not specified to be Public
    # (or explicitly set to RESTRICTED)
    experiment = experiment_service.create(
        ExperimentCreate(
            id="experiment-restricted",
            facility_name="JET",
            access_level=AccessLevel.RESTRICTED,
        ),
        user=admin_user,
    )
    session.commit()

    # Act: Read without token
    response = test_client.get(f"/v1/facilities/JET/experiments/{experiment.id}")

    # Assert: Unauthorized (401), since the request came with no token
    assert response.status_code == 401


def test_read_restricted_experiment_without_read_roles_refuses_a_user_without_roles(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    non_admin_user_token: dict,
):
    FacilityService(session).create(
        FacilityCreate(name="ITER", type="Tokamak"), user=admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="experiment-auth",
            facility_name="ITER",
            access_level=AccessLevel.RESTRICTED,
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        "/v1/facilities/ITER/experiments/experiment-auth", headers=non_admin_user_token
    )

    assert response.status_code == 403


def test_read_restricted_experiment_with_empty_read_roles_lets_in_anyone_signed_in(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    non_admin_user_token: dict,
):
    FacilityService(session).create(
        FacilityCreate(name="ITER", type="Tokamak"), user=admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="experiment-open",
            facility_name="ITER",
            access_level=AccessLevel.RESTRICTED,
            read_roles=[],
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        "/v1/facilities/ITER/experiments/experiment-open", headers=non_admin_user_token
    )

    assert response.status_code == 200
    assert response.json()["id"] == "experiment-open"


def test_list_experiments_filtering(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: 1 Public, 1 Restricted
    FacilityService(session).create(
        FacilityCreate(name="W7X", type="Stellarator"), user=admin_user
    )
    experiment_service = ExperimentService(session)
    experiment_service.create(
        ExperimentCreate(
            id="s-pub", facility_name="W7X", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )
    experiment_service.create(
        ExperimentCreate(
            id="s-priv", facility_name="W7X", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )
    session.commit()

    # Act: List anonymously
    response = test_client.get("/v1/facilities/W7X/experiments/")

    # Assert
    assert response.status_code == 200
    data = response.json()
    ids = [s["id"] for s in data]
    assert "s-pub" in ids
    assert "s-priv" not in ids  # Should be filtered out
