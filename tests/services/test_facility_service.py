import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.facility import Facility, FacilityCreate, FacilityUpdate
from fds.models.policy import AccessLevel
from fds.services.exceptions import (
    ConflictError,
    FacilityNotFoundError,
)
from fds.services.facility_service import FacilityService

IDP_A = "https://idp-a.example.com"


def test_create_facility(session: Session, admin_user: AuthenticatedUser):
    service = FacilityService(session)
    facility_create = FacilityCreate(
        name="MAST", type="Tokamak", began_operations="2000-01-01", status="Retired"
    )
    facility = service.create(facility_create, user=admin_user)
    assert facility.id is not None
    assert facility.name == "mast"
    assert facility.type == "Tokamak"
    assert facility.began_operations == "2000-01-01"
    assert facility.status == "Retired"

    db_facility = session.get(Facility, facility.id)
    assert db_facility is not None
    assert db_facility.name == "mast"


def test_get_facility_by_name(session: Session, admin_user: AuthenticatedUser):
    service = FacilityService(session)
    service.create(FacilityCreate(name="JET", type="Tokamak"), user=admin_user)

    retrieved = service.get_by_name("JET", admin_user)
    assert retrieved.name == "jet"


def test_create_facility_rejects_case_variant_of_existing_name(
    session: Session, admin_user: AuthenticatedUser
):
    """Names are stored lower-cased, so casing cannot be used to register twice."""
    service = FacilityService(session)
    service.create(FacilityCreate(name="MAST", type="Tokamak"), user=admin_user)

    with pytest.raises(ConflictError):
        service.create(FacilityCreate(name="mast", type="Tokamak"), user=admin_user)


def test_get_facility_by_name_not_found(
    session: Session, admin_user: AuthenticatedUser
):
    service = FacilityService(session)
    with pytest.raises(FacilityNotFoundError):
        service.get_by_name("NonExistent", admin_user)


def test_get_id_disabled(session: Session):
    service = FacilityService(session)
    with pytest.raises(NotImplementedError):
        service.get(1)


def test_get_facilities(session: Session, admin_user: AuthenticatedUser):
    service = FacilityService(session)
    facility1 = service.create(
        FacilityCreate(name="Facility A", type="Type X"), user=admin_user
    )
    facility2 = service.create(
        FacilityCreate(name="Facility B", type="Type Y"), user=admin_user
    )

    facilities = service.get_multi(user=admin_user)
    assert len(facilities) == 2
    assert facility1 in facilities
    assert facility2 in facilities


def test_get_facilities_with_limit_and_offset(
    session: Session, admin_user: AuthenticatedUser
):
    service = FacilityService(session)
    for i in range(10):
        service.create(
            FacilityCreate(name=f"Facility {i}", type="Type A"), user=admin_user
        )

    # Test limit
    facilities_limited = service.get_multi(user=admin_user, limit=5)
    assert len(facilities_limited) == 5

    # Test offset
    facilities_offset = service.get_multi(user=admin_user, offset=5, limit=5)
    assert len(facilities_offset) == 5
    assert facilities_offset[0].name == "facility 5"


def test_get_multi_anonymous_sees_only_public_and_embargoed(
    session: Session, admin_user: AuthenticatedUser
):
    service = FacilityService(session)
    service.create(
        FacilityCreate(name="Pub", access_level=AccessLevel.PUBLIC), admin_user
    )
    service.create(
        FacilityCreate(name="Emb", access_level=AccessLevel.EMBARGOED), admin_user
    )
    service.create(
        FacilityCreate(name="Res", access_level=AccessLevel.RESTRICTED), admin_user
    )

    # No caller identity → treated as anonymous: RESTRICTED is filtered out,
    # EMBARGOED metadata stays discoverable.
    names = {d.name for d in service.get_multi()}
    assert names == {"pub", "emb"}

    # An admin sees everything.
    assert len(service.get_multi(user=admin_user)) == 3


def test_update_facility(session: Session, admin_user: AuthenticatedUser):
    service = FacilityService(session)
    facility_create = FacilityCreate(
        name="Update Test", type="Initial", status="Initial Status"
    )
    created_facility = service.create(facility_create, user=admin_user)
    assert created_facility.id is not None

    facility_update = FacilityUpdate(title="Updated Test", status="Updated Status")
    updated_facility = service.update(
        facility_name="Update Test", obj_in=facility_update, user=admin_user
    )
    assert updated_facility is not None
    assert updated_facility.name == "update test"
    assert updated_facility.title == "Updated Test"
    assert updated_facility.type == "Initial"
    assert updated_facility.status == "Updated Status"

    db_facility = session.get(Facility, created_facility.id)
    assert db_facility is not None
    assert db_facility.name == "update test"
    assert db_facility.title == "Updated Test"


def test_delete_facility(session: Session, admin_user: AuthenticatedUser):
    service = FacilityService(session)
    facility_create = FacilityCreate(name="Delete Me", type="Temp")
    created_facility = service.create(facility_create, user=admin_user)
    assert created_facility.id is not None

    facility_deleted = service.delete(created_facility.name, user=admin_user)
    assert facility_deleted is True

    db_facility = session.get(Facility, created_facility.id)
    assert db_facility is None


def test_delete_facility_not_found(session: Session, admin_user: AuthenticatedUser):
    service = FacilityService(session)
    with pytest.raises(FacilityNotFoundError):
        service.delete("NonExistent", user=admin_user)


@pytest.mark.usefixtures("idp_config")
def test_create_facility_public_with_read_roles_accepted(
    session: Session, admin_user: AuthenticatedUser
):
    """Its restricted records inherit the read roles."""
    facility = FacilityService(session).create(
        FacilityCreate(
            name="open",
            access_level=AccessLevel.PUBLIC,
            read_roles=["open-read"],
        ),
        user=admin_user,
    )
    assert facility.read_roles == ["open-read"]


@pytest.mark.usefixtures("idp_config")
def test_create_public_facility_with_allowed_idps_accepted(
    session: Session, admin_user: AuthenticatedUser
):
    facility = FacilityService(session).create(
        FacilityCreate(
            name="open", access_level=AccessLevel.PUBLIC, allowed_idps=[IDP_A]
        ),
        user=admin_user,
    )
    assert facility.allowed_idps == [IDP_A]


@pytest.mark.usefixtures("idp_config")
def test_create_facility_restricted_with_policy_accepted(
    session: Session, admin_user: AuthenticatedUser
):
    service = FacilityService(session)
    facility = service.create(
        FacilityCreate(
            name="gated",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["lab:read"],
            allowed_idps=[IDP_A],
        ),
        user=admin_user,
    )
    assert facility.id is not None
    assert facility.read_roles == ["lab:read"]
    assert facility.allowed_idps == [IDP_A]
