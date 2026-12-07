from fastapi import APIRouter, status

from fds.api.deps import (
    DEFAULT_PAGE_SIZE,
    AnswerDep,
    CurrentUserDep,
    FacilityServiceDep,
    Limit,
    Offset,
    SourceServiceDep,
)
from fds.api.negotiation import (
    JSONLD_ALTERNATIVE,
    JSONLDResponse,
)
from fds.models.facility import FacilityCreate, FacilityRead, FacilityUpdate
from fds.models.source import SourceCreate, SourceRead
from fds.services.jsonld import map_facility_to_dcat

router = APIRouter()


@router.post("/", response_model=FacilityRead, status_code=status.HTTP_201_CREATED)
def create_facility(
    *,
    facility_service: FacilityServiceDep,
    facility_in: FacilityCreate,
    user: CurrentUserDep,
) -> FacilityRead:
    """
    Create a new facility.
    """
    facility = facility_service.create(facility_in, user)
    return facility_service.to_read_model(facility)


@router.get("/", response_model=list[FacilityRead])
def read_facilities(
    *,
    facility_service: FacilityServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
) -> list[FacilityRead]:
    """
    Retrieve all facilities.
    """
    facilities = facility_service.get_multi(user=user, offset=offset, limit=limit)
    return [facility_service.to_read_model(d) for d in facilities]


@router.get(
    "/{facility_name}", response_model=FacilityRead, responses=JSONLD_ALTERNATIVE
)
def read_facility(
    *,
    answer: AnswerDep,
    facility_service: FacilityServiceDep,
    facility_name: str,
    user: CurrentUserDep,
) -> FacilityRead | JSONLDResponse:
    """
    Retrieve a single facility by name.
    Supports Content Negotiation:
    - Accept: application/ld+json -> Returns DCAT Metadata
    """
    facility = facility_service.get_by_name(facility_name, user=user)
    return answer(
        json=lambda: facility_service.to_read_model(facility),
        jsonld=lambda base: map_facility_to_dcat(facility, base),
    )


@router.patch("/{facility_name}", response_model=FacilityRead)
def update_facility(
    *,
    facility_service: FacilityServiceDep,
    facility_name: str,
    facility_in: FacilityUpdate,
    user: CurrentUserDep,
) -> FacilityRead:
    """
    Update a facility by name.
    """
    facility = facility_service.update(
        facility_name=facility_name, obj_in=facility_in, user=user
    )
    return facility_service.to_read_model(facility)


@router.delete("/{facility_name}", status_code=status.HTTP_204_NO_CONTENT)
def delete_facility(
    *,
    facility_name: str,
    facility_service: FacilityServiceDep,
    user: CurrentUserDep,
) -> None:
    """
    Delete a facility by name.
    """
    facility_service.delete(facility_name, user)


@router.post(
    "/{facility_name}/sources",
    response_model=SourceRead,
    status_code=status.HTTP_201_CREATED,
)
def create_source_for_facility(
    *,
    facility_name: str,
    source_in: SourceCreate,
    source_service: SourceServiceDep,
    user: CurrentUserDep,
) -> SourceRead:
    """
    Create a new source linked to a specific facility. Requires one of the
    facility's write roles.
    """
    # Force the facility_name to match the path
    source_in.facility_name = facility_name
    source = source_service.create(source_in, user)
    return source_service.to_read_model(source)


@router.get(
    "/{facility_name}/sources",
    response_model=list[SourceRead],
)
def read_sources_for_facility(
    *,
    facility_name: str,
    source_service: SourceServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
) -> list[SourceRead]:
    """
    Retrieve the sources linked to a specific facility that the caller may read.
    """
    sources = source_service.get_for_facility(
        facility_name=facility_name, user=user, offset=offset, limit=limit
    )
    return source_service.to_read_models(sources)
