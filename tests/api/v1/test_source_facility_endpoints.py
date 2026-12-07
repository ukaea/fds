import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.facility import FacilityCreate
from fds.models.source import SourceCreate, SourceKind
from fds.services.facility_service import FacilityService
from fds.services.source_service import SourceService


@pytest.fixture(name="setup_facilities")
def setup_facilities_fixture(
    session: Session,
    admin_user: AuthenticatedUser,
):
    facility_service = FacilityService(session)
    dev1 = facility_service.create(
        FacilityCreate(name="FacilityA", type="Tokamak"), user=admin_user
    )
    dev2 = facility_service.create(
        FacilityCreate(name="FacilityB", type="Stellarator"), user=admin_user
    )
    return dev1, dev2


def test_create_source_nested_endpoint(
    test_client: TestClient,
    setup_facilities,
    admin_user_token: dict[str, str],
):
    dev1, _ = setup_facilities

    # 1. Create Source via nested endpoint
    source_data = {
        "name": "source_on_facility_a",
        "description": "Nested creation test",
        "kind": "software",
        # facility_name is NOT in body, should be inferred from URL
    }

    resp = test_client.post(
        f"/v1/facilities/{dev1.name}/sources",
        json=source_data,
        headers=admin_user_token,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "source_on_facility_a"
    assert data["facility_name"] == dev1.name


def test_list_sources_nested_endpoint(
    test_client: TestClient,
    session: Session,
    setup_facilities,
    admin_user_token: dict[str, str],
    admin_user: AuthenticatedUser,
):
    dev1, dev2 = setup_facilities
    source_service = SourceService(session)

    # Create sources on FacilityA
    source_service.create(
        SourceCreate(name="s1_devA", facility_name=dev1.name, kind=SourceKind.SOFTWARE),
        user=admin_user,
    )
    source_service.create(
        SourceCreate(name="s2_devA", facility_name=dev1.name, kind=SourceKind.SOFTWARE),
        user=admin_user,
    )

    # Create source on FacilityB
    source_service.create(
        SourceCreate(name="s3_devB", facility_name=dev2.name, kind=SourceKind.SOFTWARE),
        user=admin_user,
    )

    # Create global source
    source_service.create(
        SourceCreate(name="s4_global", kind=SourceKind.SOFTWARE), user=admin_user
    )

    # 1. List sources for FacilityA
    resp = test_client.get(
        f"/v1/facilities/{dev1.name}/sources",
        headers=admin_user_token,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    names = {s["name"] for s in data}
    assert "s1_devA" in names
    assert "s2_devA" in names
    assert "s3_devB" not in names
    assert "s4_global" not in names

    # 2. List sources for FacilityB
    resp = test_client.get(
        f"/v1/facilities/{dev2.name}/sources",
        headers=admin_user_token,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["name"] == "s3_devB"


def test_create_source_nested_invalid_facility(
    test_client: TestClient,
    admin_user_token: dict[str, str],
):
    source_data = {"name": "source_invalid", "kind": "software"}
    resp = test_client.post(
        "/v1/facilities/non_existent_facility/sources",
        json=source_data,
        headers=admin_user_token,
    )
    assert resp.status_code == 404
