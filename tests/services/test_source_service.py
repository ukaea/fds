import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.source import Source, SourceCreate, SourceKind, SourceUpdate
from fds.services.exceptions import ResourceNotFoundError
from fds.services.source_service import SourceService


def test_create_source(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    source_create = SourceCreate(
        name="Thomson Scattering",
        description="Measures Te and ne profiles.",
        kind=SourceKind.INSTRUMENT,
    )
    source = service.create(source_create, user=admin_user)

    assert source.id is not None
    assert source.name == "Thomson Scattering"
    assert source.description == "Measures Te and ne profiles."
    assert source.kind == SourceKind.INSTRUMENT

    db_source = session.get(Source, source.id)
    assert db_source is not None
    assert db_source.name == "Thomson Scattering"


def test_create_source_with_kind(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    source = service.create(
        SourceCreate(name="thomson-scattering", kind=SourceKind.INSTRUMENT),
        user=admin_user,
    )
    assert source.kind == SourceKind.INSTRUMENT

    db_source = session.get(Source, source.id)
    assert db_source is not None
    assert db_source.kind == SourceKind.INSTRUMENT


def test_update_source_kind(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    source = service.create(
        SourceCreate(name="ts", kind=SourceKind.SOFTWARE), user=admin_user
    )
    assert source.kind == SourceKind.SOFTWARE
    assert source.id is not None

    updated = service.update(
        id=source.id, obj_in=SourceUpdate(kind=SourceKind.INSTRUMENT), user=admin_user
    )
    assert updated.kind == SourceKind.INSTRUMENT


def test_create_duplicate_source_fails(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    service.create(
        SourceCreate(name="Unique Source", kind=SourceKind.SOFTWARE), user=admin_user
    )

    from fds.services.exceptions import ConflictError

    with pytest.raises(ConflictError):
        service.create(
            SourceCreate(name="Unique Source", kind=SourceKind.SOFTWARE),
            user=admin_user,
        )


def test_get_source(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    created_source = service.create(
        SourceCreate(name="ECE", kind=SourceKind.SOFTWARE), user=admin_user
    )

    retrieved_source = service.get(created_source.id)
    assert retrieved_source is not None
    assert retrieved_source.id == created_source.id
    assert retrieved_source.name == "ECE"


def test_get_source_not_found(session: Session):
    service = SourceService(session)
    retrieved_source = service.get(999)
    assert retrieved_source is None


def test_get_sources(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    service.create(
        SourceCreate(name="Source 1", kind=SourceKind.SOFTWARE), user=admin_user
    )
    service.create(
        SourceCreate(name="Source 2", kind=SourceKind.SOFTWARE), user=admin_user
    )

    sources = service.get_multi()
    assert len(sources) == 2


def test_get_sources_with_limit_and_offset(
    session: Session, admin_user: AuthenticatedUser
):
    service = SourceService(session)
    for i in range(10):
        service.create(
            SourceCreate(name=f"Source {i}", kind=SourceKind.SOFTWARE), user=admin_user
        )

    sources_limited = service.get_multi(limit=5)
    assert len(sources_limited) == 5

    sources_offset = service.get_multi(offset=5, limit=5)
    assert len(sources_offset) == 5
    assert sources_offset[0].name == "Source 5"


def test_update_source(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    source = service.create(
        SourceCreate(name="Initial Name", kind=SourceKind.SOFTWARE), user=admin_user
    )
    assert source.id is not None

    updated_source = service.update(
        id=source.id, obj_in=SourceUpdate(name="Updated Name"), user=admin_user
    )
    assert updated_source is not None
    assert updated_source.name == "Updated Name"


def test_delete_source(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    source = service.create(
        SourceCreate(name="ToDelete", kind=SourceKind.SOFTWARE), user=admin_user
    )

    assert source.id is not None
    service.delete(source.id, user=admin_user)

    db_source = session.get(Source, source.id)
    assert db_source is None


def test_delete_source_not_found(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    with pytest.raises(ResourceNotFoundError):
        service.delete(999, user=admin_user)


def test_get_sources_by_name(session: Session, admin_user: AuthenticatedUser):
    service = SourceService(session)
    for name in ("UniqueName", "OtherName"):
        service.create(
            SourceCreate(name=name, kind=SourceKind.SOFTWARE), user=admin_user
        )

    assert [s.name for s in service.get_readable(admin_user, name="UniqueName")] == [
        "UniqueName"
    ]
    assert service.get_readable(admin_user, name="NonExistent") == []


def test_create_source_as_facility_writer(
    session: Session, admin_user: AuthenticatedUser, mast_writer: AuthenticatedUser
):
    from fds.models.facility import FacilityCreate
    from fds.services.facility_service import FacilityService

    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Test", write_roles=["mast-write"]),
        user=admin_user,
    )

    service = SourceService(session)
    source = service.create(
        SourceCreate(name="MastSource", facility_name="MAST", kind=SourceKind.SOFTWARE),
        user=mast_writer,
    )
    assert source.id is not None
    assert source.name == "MastSource"


def test_create_source_unauthorized(
    session: Session, admin_user: AuthenticatedUser, mast_writer: AuthenticatedUser
):
    from fds.models.facility import FacilityCreate
    from fds.services.exceptions import ForbiddenError
    from fds.services.facility_service import FacilityService

    FacilityService(session).create(
        FacilityCreate(name="JET", type="Test"), user=admin_user
    )

    service = SourceService(session)
    with pytest.raises(ForbiddenError):
        service.create(
            SourceCreate(
                name="JetSource", facility_name="JET", kind=SourceKind.SOFTWARE
            ),
            user=mast_writer,
        )


def test_update_source_as_facility_writer(
    session: Session, admin_user: AuthenticatedUser, mast_writer: AuthenticatedUser
):
    from fds.models.facility import FacilityCreate
    from fds.services.facility_service import FacilityService

    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Test", write_roles=["mast-write"]),
        user=admin_user,
    )

    service = SourceService(session)
    source = service.create(
        SourceCreate(
            name="MastSourceForUpdate", facility_name="MAST", kind=SourceKind.SOFTWARE
        ),
        user=admin_user,
    )
    assert source.id is not None

    updated = service.update(
        id=source.id,
        obj_in=SourceUpdate(name="UpdatedMastSource"),
        user=mast_writer,
    )
    assert updated.name == "UpdatedMastSource"


def test_delete_source_as_facility_writer(
    session: Session, admin_user: AuthenticatedUser, mast_writer: AuthenticatedUser
):
    from fds.models.facility import FacilityCreate
    from fds.services.facility_service import FacilityService

    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Test", write_roles=["mast-write"]),
        user=admin_user,
    )

    service = SourceService(session)
    source = service.create(
        SourceCreate(
            name="MastSourceForDelete", facility_name="MAST", kind=SourceKind.SOFTWARE
        ),
        user=admin_user,
    )
    assert source.id is not None

    assert service.delete(id=source.id, user=mast_writer) is True
    assert service.get(source.id) is None
