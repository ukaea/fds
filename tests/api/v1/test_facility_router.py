import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.models.source import SourceCreate, SourceKind
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.source_service import SourceService

# Dummy admin user for test setup
admin_user = AuthenticatedUser(id="test-admin", roles=("fds-admin",))


def test_create_facility(test_client: TestClient, admin_user_token: dict[str, str]):
    """Test that creating a facility succeeds for a user with admin scope."""
    response = test_client.post(
        "/v1/facilities/",
        headers=admin_user_token,
        json={"name": "MAST-U", "type": "Tokamak", "status": "Operational"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "mast-u"
    assert data["experiment_label"] == "experiment"


def test_a_facility_writer_sets_the_experiment_label(
    test_client: TestClient, session: Session, mast_writer_token: dict[str, str]
):
    FacilityService(session).create(
        FacilityCreate(name="mast", write_roles=["mast-write"]), user=admin_user
    )

    response = test_client.patch(
        "/v1/facilities/mast",
        headers=mast_writer_token,
        json={"experiment_label": "shot"},
    )

    assert response.status_code == 200
    assert response.json()["experiment_label"] == "shot"


@pytest.mark.parametrize("label", ["Shot", "", "shot!", None])
def test_an_experiment_label_must_be_a_lower_case_word(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict[str, str],
    label: str | None,
):
    FacilityService(session).create(FacilityCreate(name="mast"), user=admin_user)

    response = test_client.patch(
        "/v1/facilities/mast",
        headers=admin_user_token,
        json={"experiment_label": label},
    )

    assert response.status_code == 422


def test_update_facility(
    test_client: TestClient, session: Session, admin_user_token: dict[str, str]
):
    facility = FacilityService(session).create(
        FacilityCreate(name="Initial", type="Test", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    response = test_client.patch(
        f"/v1/facilities/{facility.name}",
        headers=admin_user_token,
        json={"title": "Updated Name"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "initial"
    assert data["title"] == "Updated Name"


def test_delete_facility(
    test_client: TestClient, session: Session, admin_user_token: dict[str, str]
):
    facility = FacilityService(session).create(
        FacilityCreate(name="ToDelete", type="Test", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    response = test_client.delete(
        f"/v1/facilities/{facility.name}", headers=admin_user_token
    )
    assert response.status_code == 204
    assert response.content == b""

    # Verify the facility is actually deleted
    response = test_client.get(
        f"/v1/facilities/{facility.name}", headers=admin_user_token
    )
    assert response.status_code == 404


def test_delete_facility_holding_experiments_is_refused(
    test_client: TestClient, session: Session, admin_user_token: dict[str, str]
):
    """Deleting a facility must not quietly take its experiments and datasets with it."""
    facility = FacilityService(session).create(
        FacilityCreate(name="Occupied", type="Test", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    ExperimentService(session).create(
        ExperimentCreate(id="1", facility_name=facility.name), user=admin_user
    )

    response = test_client.delete(
        f"/v1/facilities/{facility.name}", headers=admin_user_token
    )

    assert response.status_code == 409
    assert "1 experiment" in response.json()["detail"]
    assert (
        test_client.get(
            f"/v1/facilities/{facility.name}", headers=admin_user_token
        ).status_code
        == 200
    )


def test_delete_facility_holding_sources_is_refused(
    test_client: TestClient, session: Session, admin_user_token: dict[str, str]
):
    facility = FacilityService(session).create(
        FacilityCreate(name="HasSources", type="Test", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    SourceService(session).create(
        SourceCreate(
            name="efit", kind=SourceKind.SOFTWARE, facility_name=facility.name
        ),
        user=admin_user,
    )

    response = test_client.delete(
        f"/v1/facilities/{facility.name}", headers=admin_user_token
    )

    assert response.status_code == 409
    assert "1 source" in response.json()["detail"]


def test_delete_facility_not_found(
    test_client: TestClient, admin_user_token: dict[str, str]
):
    response = test_client.delete(
        "/v1/facilities/NonExistent", headers=admin_user_token
    )
    assert response.status_code == 404


def test_read_facilities(test_client: TestClient, session: Session):
    # For read tests, we need to create data first, which requires admin privileges
    FacilityService(session).create(
        FacilityCreate(
            name="Facility 1", type="Type A", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )
    FacilityService(session).create(
        FacilityCreate(
            name="Facility 2", type="Type B", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )

    response = test_client.get("/v1/facilities/")
    assert response.status_code == 200

    data = response.json()
    assert len(data) == 2
    assert data[0]["name"] == "facility 1"
    assert data[1]["name"] == "facility 2"


def test_read_facility(test_client: TestClient, session: Session):
    facility = FacilityService(session).create(
        FacilityCreate(name="JET", type="Tokamak", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )

    response = test_client.get(f"/v1/facilities/{facility.name}")
    assert response.status_code == 200
    assert facility.id is not None

    data = response.json()
    assert data["name"] == "jet"
    assert data["type"] == "Tokamak"


def test_facility_lookup_is_case_insensitive(test_client: TestClient, session: Session):
    """A facility registered as "MAST" resolves through any casing of its name."""
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="30420", facility_name="MAST", access_level=AccessLevel.PUBLIC
        ),
        admin_user,
    )

    upper = test_client.get("/v1/facilities/MAST")
    lower = test_client.get("/v1/facilities/mast")
    assert upper.status_code == 200
    assert upper.json() == lower.json()
    assert upper.json()["name"] == "mast"

    # Nested resources resolve through either casing of the facility segment.
    for name in ("MAST", "mast"):
        response = test_client.get(f"/v1/facilities/{name}/experiments/30420")
        assert response.status_code == 200
        assert response.json()["facility_name"] == "mast"


def test_read_facility_not_found(test_client: TestClient):
    response = test_client.get("/v1/facilities/NonExistent")
    assert response.status_code == 404


def test_read_restricted_facility_requires_auth(
    test_client: TestClient, session: Session
):
    FacilityService(session).create(
        FacilityCreate(
            name="Restricted Facility",
            type="Tokamak",
            access_level=AccessLevel.RESTRICTED,
        ),
        user=admin_user,
    )

    response = test_client.get("/v1/facilities/Restricted Facility")
    assert response.status_code == 401


def test_read_restricted_facility_without_read_roles_refuses_a_user_without_roles(
    test_client: TestClient, session: Session, non_admin_user_token: dict[str, str]
):
    FacilityService(session).create(
        FacilityCreate(
            name="Closed", type="Tokamak", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )

    response = test_client.get("/v1/facilities/Closed", headers=non_admin_user_token)
    assert response.status_code == 403


def test_read_facilities_lists_restricted_ones_to_a_user_without_roles_only_with_empty_read_roles(
    test_client: TestClient, session: Session, non_admin_user_token: dict[str, str]
):
    FacilityService(session).create(
        FacilityCreate(
            name="Closed", type="Tokamak", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )
    FacilityService(session).create(
        FacilityCreate(
            name="Open",
            type="Tokamak",
            access_level=AccessLevel.RESTRICTED,
            read_roles=[],
        ),
        user=admin_user,
    )

    response = test_client.get("/v1/facilities/", headers=non_admin_user_token)
    assert response.status_code == 200

    names = [facility["name"] for facility in response.json()]
    assert "open" in names
    assert "closed" not in names


def test_read_facilities_filters_restricted_for_anonymous(
    test_client: TestClient, session: Session
):
    FacilityService(session).create(
        FacilityCreate(
            name="Public Facility", type="Type A", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )
    FacilityService(session).create(
        FacilityCreate(
            name="Private Facility", type="Type B", access_level=AccessLevel.RESTRICTED
        ),
        user=admin_user,
    )

    response = test_client.get("/v1/facilities/")
    assert response.status_code == 200

    names = [facility["name"] for facility in response.json()]
    assert "public facility" in names
    assert "private facility" not in names


@pytest.mark.parametrize("query", ["offset=-1", "limit=0", "limit=-1", "limit=1001"])
def test_list_rejects_paging_out_of_range(test_client: TestClient, query: str):
    assert test_client.get(f"/v1/facilities/?{query}").status_code == 422


def test_list_accepts_the_largest_page(test_client: TestClient):
    assert test_client.get("/v1/facilities/?limit=1000").status_code == 200
