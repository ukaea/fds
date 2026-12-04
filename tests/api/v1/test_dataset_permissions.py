from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService


def test_public_dataset_anonymous_access(
    test_client: TestClient, session: Session, admin_user: AuthenticatedUser
):
    # Setup: Facility (Public), Experiment (Public), Dataset (Public)
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            facility_name="MAST", id="100", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )
    DatasetService(session).create(
        DatasetCreate(
            name="mag_field",
            level=0,
            url="s3://bucket/mag_field.nc",
            facility_name="MAST",
            experiment_id="100",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    session.commit()

    # Act: Read anonymously
    response = test_client.get(
        "/v1/facilities/MAST/experiments/100/datasets?name=mag_field"
    )

    # Assert: Success
    assert response.status_code == 200
    data = response.json()
    assert data[0]["name"] == "mag_field"
    assert data[0]["effective_access_level"] == "public"


def test_restricted_dataset_anonymous_access_forbidden(
    test_client: TestClient, session: Session, admin_user: AuthenticatedUser
):
    # Setup: Dataset Restricted
    FacilityService(session).create(
        FacilityCreate(name="JET", type="Tokamak"), user=admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            facility_name="JET", id="200", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )
    DatasetService(session).create(
        DatasetCreate(
            name="core_temp",
            level=1,
            url="s3://bucket/core_temp.nc",
            facility_name="JET",
            experiment_id="200",
            access_level=AccessLevel.RESTRICTED,
        ),
        user=admin_user,
    )
    session.commit()

    # Act
    response = test_client.get(
        "/v1/facilities/JET/experiments/200/datasets?name=core_temp"
    )

    # Assert: 200 with empty list (restricted resources are hidden, not rejected)
    assert response.status_code == 200
    assert response.json() == []


def test_dataset_inheritance_override(
    test_client: TestClient, session: Session, admin_user: AuthenticatedUser
):
    """
    Test: Dataset (Public) inside Experiment (Restricted).
    Result: Should be Public (Specific Overrides General).
    """
    # Setup: Facility (Restricted), Experiment (Restricted)
    FacilityService(session).create(
        FacilityCreate(name="ITER", type="Tokamak"), user=admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            facility_name="ITER", id="300", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )
    # Dataset explicitly PUBLIC
    DatasetService(session).create(
        DatasetCreate(
            name="summary_data",
            level=2,
            url="s3://iter/summary.json",
            facility_name="ITER",
            experiment_id="300",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    session.commit()

    # Act: Read anonymously
    response = test_client.get(
        "/v1/facilities/ITER/experiments/300/datasets?name=summary_data"
    )

    # Assert: Success (200) because Dataset Level (Public) wins
    assert response.status_code == 200
    assert response.json()[0]["effective_access_level"] == "public"


def test_dataset_inheritance_fallback(
    test_client: TestClient, session: Session, admin_user: AuthenticatedUser
):
    """
    Test: Dataset (None) inside Experiment (Restricted).
    Result: Should be Restricted (Inherited).
    """
    # Setup
    FacilityService(session).create(
        FacilityCreate(name="D3D", type="Tokamak"), user=admin_user
    )
    # Experiment Restricted
    ExperimentService(session).create(
        ExperimentCreate(
            facility_name="D3D", id="400", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )
    # Dataset defaults (None)
    DatasetService(session).create(
        DatasetCreate(
            name="raw_data",
            level=0,
            url="s3://d3d/raw",
            facility_name="D3D",
            experiment_id="400",
        ),
        user=admin_user,
    )
    session.commit()

    # Act: Read anonymously
    response = test_client.get(
        "/v1/facilities/D3D/experiments/400/datasets?name=raw_data"
    )

    # Assert: 200 with empty list (restricted resources are hidden, not rejected)
    assert response.status_code == 200
    assert response.json() == []


def test_list_filtering(
    test_client: TestClient, session: Session, admin_user: AuthenticatedUser
):
    """
    Test: List endpoint filters out restricted datasets for anonymous user.
    """
    FacilityService(session).create(
        FacilityCreate(name="W7X", type="Stellarator"), user=admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            facility_name="W7X", id="500", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )

    # 1. Public Dataset
    DatasetService(session).create(
        DatasetCreate(
            name="visible",
            level=0,
            url="s3://w7x/vis",
            facility_name="W7X",
            experiment_id="500",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    # 2. Restricted Dataset
    DatasetService(session).create(
        DatasetCreate(
            name="hidden",
            level=0,
            url="s3://w7x/hidden",
            facility_name="W7X",
            experiment_id="500",
            access_level=AccessLevel.RESTRICTED,
        ),
        user=admin_user,
    )
    session.commit()

    # Act
    response = test_client.get("/v1/facilities/W7X/experiments/500/datasets/")

    # Assert
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["name"] == "visible"
