from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser, get_token_claims
from fds.main import app
from fds.models.facility import FacilityCreate
from fds.services.facility_service import FacilityService


def test_create_experiment_as_facility_writer(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: Create Facility
    FacilityService(session).create(
        FacilityCreate(
            name="MAST",
            type="Tokamak",
            write_roles=["mast-write"],
        ),
        user=admin_user,
    )
    session.commit()

    # Override auth to hold the role MAST lists as a write role
    app.dependency_overrides[get_token_claims] = lambda: {
        "sub": "facility-writer",
        "scp": "mast-write",
        "iss": "https://test-idp.com",
    }

    # Act: Try to create experiment for MAST
    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        headers={"Authorization": "Bearer fake"},
        json={"id": "experiment-op-1", "access_level": "public"},
    )

    # Assert
    assert response.status_code == 201
    assert response.json()["id"] == "experiment-op-1"

    # cleanup
    app.dependency_overrides.pop(get_token_claims, None)


def test_create_experiment_as_another_facilities_writer(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: Create Facility
    FacilityService(session).create(
        FacilityCreate(
            name="MAST",
            type="Tokamak",
            write_roles=["mast-write"],
        ),
        user=admin_user,
    )
    session.commit()

    # Override auth to hold JET's write role, not MAST's
    app.dependency_overrides[get_token_claims] = lambda: {
        "sub": "facility-writer",
        "scp": "jet-write",
        "iss": "https://test-idp.com",
    }

    # Act: Try to create experiment for MAST
    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        headers={"Authorization": "Bearer fake"},
        json={"id": "experiment-op-fail", "access_level": "public"},
    )

    # Assert: Should be Forbidden
    assert response.status_code == 403

    # cleanup
    app.dependency_overrides.pop(get_token_claims, None)


def test_create_experiment_as_facility_reader_refused(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    FacilityService(session).create(
        FacilityCreate(
            name="MAST",
            type="Tokamak",
            write_roles=["mast-write"],
        ),
        user=admin_user,
    )
    session.commit()

    app.dependency_overrides[get_token_claims] = lambda: {
        "sub": "reader",
        "scp": "mast-read",
        "iss": "https://test-idp.com",
    }

    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        headers={"Authorization": "Bearer fake"},
        json={"id": "experiment-read-fail", "access_level": "public"},
    )

    assert response.status_code == 403
    assert "mast-write" in response.json()["detail"]

    app.dependency_overrides.pop(get_token_claims, None)


def test_create_experiment_no_roles(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: Create Facility
    FacilityService(session).create(
        FacilityCreate(
            name="MAST",
            type="Tokamak",
            write_roles=["mast-write"],
        ),
        user=admin_user,
    )
    session.commit()

    # Override auth to be a regular authenticated user with no roles
    app.dependency_overrides[get_token_claims] = lambda: {
        "sub": "regular-user",
        "scp": "openid profile email",
        "iss": "https://test-idp.com",
    }

    # Act: Try to create experiment for MAST
    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        headers={"Authorization": "Bearer fake"},
        json={"id": "experiment-fail", "access_level": "public"},
    )

    # Assert
    assert response.status_code == 403

    # cleanup
    app.dependency_overrides.pop(get_token_claims, None)


def test_create_experiment_untrusted_issuer_rejected(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: Create Facility
    FacilityService(session).create(
        FacilityCreate(
            name="MAST",
            type="Tokamak",
            write_roles=["mast-write"],
        ),
        user=admin_user,
    )
    session.commit()

    # Override auth: token has the right role but from an issuer NOT in TRUSTED_IDPS.
    # _filter_roles will strip all roles to [], so the write check refuses.
    app.dependency_overrides[get_token_claims] = lambda: {
        "sub": "facility-writer",
        "scp": "mast-write",
        "iss": "https://untrusted-idp.example.com",
    }

    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        headers={"Authorization": "Bearer fake"},
        json={"id": "experiment-untrusted", "access_level": "public"},
    )

    # Assert: roles stripped → write check fails → 403
    assert response.status_code == 403

    # cleanup
    app.dependency_overrides.pop(get_token_claims, None)


def test_create_experiment_anonymous(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
):
    # Setup: Create Facility
    FacilityService(session).create(
        FacilityCreate(
            name="MAST",
            type="Tokamak",
            write_roles=["mast-write"],
        ),
        user=admin_user,
    )
    session.commit()

    # Act: Try to create experiment WITHOUT token
    # Note: No headers passed
    response = test_client.post(
        "/v1/facilities/MAST/experiments/",
        json={"id": "experiment-anon-fail", "access_level": "public"},
    )

    # Assert: Unauthorized (401), since a token would help
    assert response.status_code == 401
