import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.facility import FacilityCreate
from fds.services.facility_service import FacilityService


@pytest.fixture(name="setup_facility")
def setup_facility_fixture(
    session: Session,
    admin_user: AuthenticatedUser,
):
    facility_service = FacilityService(session)
    return facility_service.create(
        FacilityCreate(name="SourceFacility", type="Tokamak"), user=admin_user
    )


def test_create_source_with_facility(
    test_client: TestClient,
    setup_facility,
    admin_user_token: dict[str, str],
):
    facility = setup_facility

    # 1. Create Source with Facility
    source_data = {
        "name": "facility_specific_source",
        "description": "Source on a facility",
        "facility_name": facility.name,
        "kind": "software",
    }

    resp = test_client.post(
        "/v1/sources/",
        json=source_data,
        headers=admin_user_token,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "facility_specific_source"
    assert data["facility_name"] == facility.name


def test_create_source_invalid_facility(
    test_client: TestClient,
    admin_user_token: dict[str, str],
):
    source_data = {
        "name": "invalid_facility_source",
        "facility_name": "non_existent_facility",
        "kind": "software",
    }

    resp = test_client.post(
        "/v1/sources/",
        json=source_data,
        headers=admin_user_token,
    )
    assert resp.status_code == 404
