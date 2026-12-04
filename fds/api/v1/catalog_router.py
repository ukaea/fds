from typing import Any

from fastapi import APIRouter

from fds.api.deps import BaseURLDep, CurrentUserDep, FacilityServiceDep
from fds.api.negotiation import JSONLDResponse
from fds.services.jsonld import map_catalog_to_dcat

router = APIRouter()


@router.get("/catalog", response_model=dict[str, Any], response_class=JSONLDResponse)
def get_catalog(
    facility_service: FacilityServiceDep,
    user: CurrentUserDep,
    base: BaseURLDep,
) -> dict[str, Any]:
    """
    Returns the root Data Catalog (DCAT) for the Fusion Data Service.
    This catalog aggregates all Facilities (as sub-catalogs). Its `@id` is the
    catalogue's identifier, `/catalog`, which carries no API version.
    """
    return map_catalog_to_dcat(facility_service.get_multi(user=user), base)
