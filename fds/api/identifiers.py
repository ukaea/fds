from fastapi import APIRouter

from fds.api.deps import (
    ActivityServiceDep,
    BaseURLDep,
    CollectionServiceDep,
    CurrentUserDep,
    DatasetServiceDep,
    ExperimentServiceDep,
    FacilityServiceDep,
    SourceServiceDep,
)
from fds.api.negotiation import JSONLDResponse
from fds.services.identifiers import (
    ACTIVITY,
    CATALOG,
    COLLECTION,
    DATASET,
    EXPERIMENT,
    FACILITY,
    SOURCE,
)
from fds.services.jsonld import (
    map_catalog_to_dcat,
    map_experiment_to_dcat,
    map_facility_to_dcat,
    map_source_to_dcat,
)

# Every route here answers in JSON-LD, whatever the Accept header asks for.
router = APIRouter(tags=["identifiers"], default_response_class=JSONLDResponse)


@router.get(FACILITY, summary="The facility this URI names")
def resolve_facility(
    name: str,
    facility_service: FacilityServiceDep,
    user: CurrentUserDep,
    base: BaseURLDep,
) -> JSONLDResponse:
    facility = facility_service.get_by_name(name, user=user)
    return JSONLDResponse(map_facility_to_dcat(facility, base))


@router.get(EXPERIMENT, summary="The experiment this URI names")
def resolve_experiment(
    name: str,
    experiment_id: str,
    experiment_service: ExperimentServiceDep,
    user: CurrentUserDep,
    base: BaseURLDep,
) -> JSONLDResponse:
    experiment = experiment_service.get_by_facility_name(experiment_id, name, user)
    return JSONLDResponse(map_experiment_to_dcat(experiment, base))


@router.get(DATASET, summary="The dataset this URI names")
def resolve_dataset(
    id: int,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    base: BaseURLDep,
) -> JSONLDResponse:
    dataset = dataset_service.get_readable_or_raise(id, user)
    return JSONLDResponse(dataset_service.to_dcat(dataset, base))


@router.get(COLLECTION, summary="The collection this URI names")
def resolve_collection(
    id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    base: BaseURLDep,
) -> JSONLDResponse:
    collection = collection_service.get_readable_or_raise(id, user)
    return JSONLDResponse(collection_service.to_dcat(collection, base, user))


@router.get(SOURCE, summary="The source this URI names")
def resolve_source(
    id: int, source_service: SourceServiceDep, user: CurrentUserDep, base: BaseURLDep
) -> JSONLDResponse:
    source = source_service.get_readable_or_raise(id, user)
    return JSONLDResponse(map_source_to_dcat(source, base))


@router.get(ACTIVITY, summary="The activity this URI names")
def resolve_activity(
    id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
    base: BaseURLDep,
) -> JSONLDResponse:
    activity = activity_service.get_readable_or_raise(id, user)
    return JSONLDResponse(activity_service.to_dcat(activity, base, user))


@router.get(CATALOG, summary="The catalogue of everything this FDS holds")
def resolve_catalog(
    facility_service: FacilityServiceDep,
    user: CurrentUserDep,
    base: BaseURLDep,
) -> JSONLDResponse:
    return JSONLDResponse(
        map_catalog_to_dcat(facility_service.get_multi(user=user), base)
    )
