import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.activity import ActivityCreate, ActivityType
from fds.models.dataset import Dataset
from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.models.source import SourceCreate, SourceKind
from fds.services.activity_service import ActivityService
from fds.services.source_service import SourceService


def test_duplicate_facility_creation(
    test_client: TestClient, admin_user_token: dict[str, str]
):
    """
    Test that creating a duplicate facility returns 409 Conflict.
    """
    facility_data = {
        "name": "duplicate-facility-1",
        "description": "Test facility for duplication",
        "type": "tokamak",
    }

    # First creation - should succeed
    response = test_client.post(
        "/v1/facilities/",
        headers=admin_user_token,
        json=facility_data,
    )
    assert response.status_code == 201

    # Second creation - should fail with 409
    response = test_client.post(
        "/v1/facilities/",
        headers=admin_user_token,
        json=facility_data,
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


def test_duplicate_experiment_creation(
    test_client: TestClient, admin_user_token: dict[str, str], session: Session
):
    """
    Test that creating a duplicate experiment returns 409 Conflict.
    """
    facility = Facility(
        name="duplicate-experiment-facility", description="Test", type="tokamak"
    )
    session.add(facility)
    session.commit()

    experiment_data = {"id": "1000", "facility_name": "duplicate-experiment-facility"}

    # First creation
    response = test_client.post(
        "/v1/facilities/duplicate-experiment-facility/experiments/",
        headers=admin_user_token,
        json=experiment_data,
    )
    assert response.status_code == 201

    # Second creation
    response = test_client.post(
        "/v1/facilities/duplicate-experiment-facility/experiments/",
        headers=admin_user_token,
        json=experiment_data,
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


def test_duplicate_dataset_name_allowed_with_different_activities(
    test_client: TestClient, admin_user_token: dict[str, str], session: Session
):
    """
    Two datasets with the same name in the same context are permitted when
    attributed to different Activities — e.g. two JINTRAC simulations both producing an
    'equilibrium' IDS on the same experiment. Dataset identity is the internal id, not
    the name, so the name alone does not have to be unique.
    """
    admin = AuthenticatedUser(id="admin", roles=("fds-admin",))

    facility = Facility(name="dup-ds-facility", description="Test", type="tokamak")
    session.add(facility)
    session.commit()

    experiment = Experiment(id="2000", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    source = SourceService(session).create(
        SourceCreate(name="dup-source", kind=SourceKind.SOFTWARE), user=admin
    )
    assert source.id is not None
    activity1 = ActivityService(session).create(
        ActivityCreate(source_id=source.id, activity_type=ActivityType.SIMULATION),
        user=admin,
    )
    activity2 = ActivityService(session).create(
        ActivityCreate(source_id=source.id, activity_type=ActivityType.MEASUREMENT),
        user=admin,
    )

    response1 = test_client.post(
        "/v1/facilities/dup-ds-facility/experiments/2000/datasets",
        headers=admin_user_token,
        json={
            "name": "equilibrium",
            "url": "s3://run1/eq",
            "level": 1,
            "activity_id": activity1.id,
        },
    )
    assert response1.status_code == 201

    response2 = test_client.post(
        "/v1/facilities/dup-ds-facility/experiments/2000/datasets",
        headers=admin_user_token,
        json={
            "name": "equilibrium",
            "url": "s3://run2/eq",
            "level": 1,
            "activity_id": activity2.id,
        },
    )
    assert response2.status_code == 201
    assert response1.json()["id"] != response2.json()["id"]


def test_duplicate_dataset_name_rejected_without_activity(
    test_client: TestClient, admin_user_token: dict[str, str], session: Session
):
    """
    Two unattributed datasets with the same name in the same context conflict.
    """
    facility = Facility(name="dup-ds-facility-2", description="Test", type="tokamak")
    session.add(facility)
    session.commit()

    experiment = Experiment(id="2001", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    dataset_data = {"name": "raw", "url": "s3://test/raw", "level": 0}

    response1 = test_client.post(
        "/v1/facilities/dup-ds-facility-2/experiments/2001/datasets",
        headers=admin_user_token,
        json=dataset_data,
    )
    assert response1.status_code == 201
    # Minted here: no origin is recorded, so nothing about this instance's own
    # address is in the row and a change of hostname cannot split it in two.
    assert response1.json().get("origin") is None

    response2 = test_client.post(
        "/v1/facilities/dup-ds-facility-2/experiments/2001/datasets",
        headers=admin_user_token,
        json=dataset_data,
    )
    assert response2.status_code == 409


def test_federated_dataset_may_share_a_local_name(
    test_client: TestClient, admin_user_token: dict[str, str], session: Session
):
    """
    A dataset carrying another catalogue's origin does not conflict with the
    local dataset of the same name, but does conflict with a second copy from
    that same catalogue.
    """
    facility = Facility(name="dup-ds-facility-3", description="Test", type="tokamak")
    session.add(facility)
    session.commit()

    experiment = Experiment(id="2002", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    url = "/v1/facilities/dup-ds-facility-3/experiments/2002/datasets"
    local = {"name": "raw", "url": "s3://local/raw", "level": 0}
    federated = {
        "name": "raw",
        "url": "s3://elsewhere/raw",
        "level": 0,
        "origin": "https://catalogue.example.org",
    }

    assert (
        test_client.post(url, headers=admin_user_token, json=local).status_code == 201
    )
    response = test_client.post(url, headers=admin_user_token, json=federated)
    assert response.status_code == 201
    assert response.json()["origin"] == "https://catalogue.example.org"
    assert (
        test_client.post(url, headers=admin_user_token, json=federated).status_code
        == 409
    )


def test_local_dataset_uniqueness_is_enforced_by_the_database(session: Session):
    """
    The unique index, not only the service check, rejects a second local dataset
    with the same name and context. SQL treats NULLs as distinct, so this needs
    its own index over rows with no origin.
    """
    facility = Facility(name="dup-ds-facility-4", description="Test", type="tokamak")
    session.add(facility)
    session.commit()
    experiment = Experiment(id="2003", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    session.add(
        Dataset(
            name="raw",
            facility_name=facility.name,
            experiment_id=experiment.id,
            level=0,
        )
    )
    session.commit()
    session.add(
        Dataset(
            name="raw",
            facility_name=facility.name,
            experiment_id=experiment.id,
            level=0,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
