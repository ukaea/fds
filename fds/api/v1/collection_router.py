from typing import Annotated

from fastapi import APIRouter, Query, status

from fds.api.deps import (
    DEFAULT_PAGE_SIZE,
    ActivityServiceDep,
    AnswerDep,
    CollectionServiceDep,
    CurrentUserDep,
    DatasetServiceDep,
    Limit,
    Offset,
)
from fds.api.listings import ExperimentSpanFilters, LocalFilters
from fds.api.negotiation import (
    JSONLD_ALTERNATIVE,
    JSONLDResponse,
)
from fds.models.activity import ActivityRead
from fds.models.available_properties import AvailableProperties
from fds.models.collection import (
    CollectionCreate,
    CollectionDataset,
    CollectionDatasetRead,
    CollectionMember,
    CollectionMemberRead,
    CollectionRead,
    CollectionUpdate,
)
from fds.models.dataset import DatasetRead
from fds.models.scope import CatalogueScope, FacilityScope
from fds.services.available_properties import DEFAULT_MAX_VALUES

router = APIRouter()


@router.post(
    "/collections",
    response_model=CollectionRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_collection_global(
    *,
    collection_service: CollectionServiceDep,
    collection_in: CollectionCreate,
    user: CurrentUserDep,
    include_storage_options: bool = False,
) -> CollectionRead:
    """Create a global Collection (not scoped to any facility or experiment)."""
    collection = collection_service.create(collection_in, user)
    return collection_service.to_read_model(collection, include_storage_options, user)


@router.get(
    "/collections",
    response_model=list[CollectionRead],
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_collections_global(
    *,
    answer: AnswerDep,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    scope: CatalogueScope = CatalogueScope.ALL,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    include_storage_options: bool = False,
    filters: Annotated[LocalFilters, Query()],
    span: Annotated[ExperimentSpanFilters, Query()],
) -> list[CollectionRead] | JSONLDResponse:
    """Retrieve every Collection accessible to the current user.

    A collection is attached to an experiment, to a facility as a whole, or to neither,
    in which case it is global. All of them are listed unless `scope` asks for
    one kind: `global`, `facility` or `experiment`. A collection's `activity_id` names
    the Activity it bundles, and the Activity filters match that one.

    With `Accept: application/ld+json` the page is one JSON-LD document whose
    `@graph` holds each collection's `dcat:Catalog` node, in listing order.
    """
    collections = collection_service.get_multi(
        user=user,
        scope=scope,
        offset=offset,
        limit=limit,
        **filters.model_dump(),
        **span.model_dump(),
    )
    return answer(
        json=lambda: collection_service.to_read_models(
            collections, include_storage_options, user
        ),
        jsonld=lambda base: collection_service.to_dcat_listing(collections, base, user),
    )


@router.get(
    "/collections/properties",
    response_model=AvailableProperties,
    response_model_exclude_none=True,
)
def read_collection_properties(
    *,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    scope: CatalogueScope = CatalogueScope.ALL,
    filters: Annotated[LocalFilters, Query()],
    span: Annotated[ExperimentSpanFilters, Query()],
    max_values: int = DEFAULT_MAX_VALUES,
    include_constant: bool = False,
) -> AvailableProperties:
    """
    The properties the listed collections carry, for building a filter.

    One entry per property, named by its path, with how many collections carry
    it, how many distinct values it has, and the values themselves when there
    are at most `max_values` of them. A group is not an entry: each property
    inside it is, as `nbi.beam.source`. Takes the same filters as `/collections`,
    so `total` is the number of matching collections: with
    `?activity_type=simulation` it summarises what simulation runs were about.

    When a filter names a property inside a group, the summary describes only
    the group entries that match it. Say a collection records two neutral beams,
    SS at 1.6 MW and SW at 1.4 MW. Filtered by `property=nbi.beam.source:SW`,
    the summary gives `nbi.beam.power` as 1.4, the SW beam's power, rather
    than 1.4 to 1.6.

    A property is normally left out when every collection in scope has the same
    single value for it, because picking that value would not narrow anything.
    `include_constant=true` lists it anyway. A filter panel uses this to see
    which options are still possible once something has been picked.
    """
    return collection_service.available_properties(
        user=user,
        scope=scope,
        max_values=max_values,
        include_constant=include_constant,
        **filters.model_dump(),
        **span.model_dump(),
    )


@router.get(
    "/collections/{id:int}",
    response_model=CollectionRead,
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_collection(
    *,
    answer: AnswerDep,
    id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    include_storage_options: bool = False,
) -> CollectionRead | JSONLDResponse:
    """Retrieve a single Collection by its ID.

    To find a collection by name, filter a listing:
    `GET /collections?scope=global&name=jintrac-42`.

    Supports content negotiation:
    - ``Accept: application/ld+json`` → returns a ``dcat:Catalog`` JSON-LD document.
    """
    collection = collection_service.get_readable_or_raise(id, user)

    return answer(
        json=lambda: collection_service.to_read_model(
            collection, include_storage_options, user
        ),
        jsonld=lambda base: collection_service.to_dcat(collection, base, user),
    )


@router.post(
    "/facilities/{facility_name}/collections",
    response_model=CollectionRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_collection_facility(
    *,
    facility_name: str,
    collection_service: CollectionServiceDep,
    collection_in: CollectionCreate,
    user: CurrentUserDep,
    include_storage_options: bool = False,
) -> CollectionRead:
    """Create a facility-level Collection (not tied to any experiment)."""
    collection_in.facility_name = facility_name
    collection = collection_service.create(collection_in, user)
    return collection_service.to_read_model(collection, include_storage_options, user)


@router.get(
    "/facilities/{facility_name}/collections",
    response_model=list[CollectionRead],
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_collections_facility(
    *,
    answer: AnswerDep,
    facility_name: str,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    scope: FacilityScope = FacilityScope.ALL,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    include_storage_options: bool = False,
    filters: Annotated[LocalFilters, Query()],
    span: Annotated[ExperimentSpanFilters, Query()],
) -> list[CollectionRead] | JSONLDResponse:
    """Retrieve a facility's Collections that the current user may read.

    These are the collections attached to the facility as a whole and those
    attached to its experiments. `scope=facility` lists only the first, `scope=experiment`
    only the second.

    With `Accept: application/ld+json` the page is one JSON-LD document whose
    `@graph` holds each collection's `dcat:Catalog` node, in listing order.
    """
    collections = collection_service.get_collections_for_facility(
        facility_name,
        user=user,
        scope=scope,
        offset=offset,
        limit=limit,
        **filters.model_dump(),
        **span.model_dump(),
    )
    return answer(
        json=lambda: collection_service.to_read_models(
            collections, include_storage_options, user
        ),
        jsonld=lambda base: collection_service.to_dcat_listing(collections, base, user),
    )


@router.get(
    "/facilities/{facility_name}/collections/properties",
    response_model=AvailableProperties,
    response_model_exclude_none=True,
)
def read_collection_properties_facility(
    *,
    facility_name: str,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    scope: FacilityScope = FacilityScope.ALL,
    filters: Annotated[LocalFilters, Query()],
    span: Annotated[ExperimentSpanFilters, Query()],
    max_values: int = DEFAULT_MAX_VALUES,
    include_constant: bool = False,
) -> AvailableProperties:
    """
    The properties a facility's listed collections carry, for building a filter.

    Takes the same filters as `/facilities/{facility_name}/collections`, so `total` is
    the number of matching collections, and answers as `/collections/properties`
    does.
    """
    return collection_service.available_properties(
        user=user,
        facility_name=facility_name,
        scope=scope,
        max_values=max_values,
        include_constant=include_constant,
        **filters.model_dump(),
        **span.model_dump(),
    )


@router.post(
    "/facilities/{facility_name}/experiments/{experiment_id}/collections",
    response_model=CollectionRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_collection_experiment(
    *,
    facility_name: str,
    experiment_id: str,
    collection_service: CollectionServiceDep,
    collection_in: CollectionCreate,
    user: CurrentUserDep,
    include_storage_options: bool = False,
) -> CollectionRead:
    """Create a Collection scoped to a specific experiment."""
    collection_in.facility_name = facility_name
    collection_in.experiment_id = experiment_id
    collection = collection_service.create(collection_in, user)
    return collection_service.to_read_model(collection, include_storage_options, user)


@router.get(
    "/facilities/{facility_name}/experiments/{experiment_id}/collections",
    response_model=list[CollectionRead],
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_collections_experiment(
    *,
    answer: AnswerDep,
    facility_name: str,
    experiment_id: str,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    include_storage_options: bool = False,
    filters: Annotated[LocalFilters, Query()],
) -> list[CollectionRead] | JSONLDResponse:
    """Retrieve all Collections scoped to a specific experiment.

    Collection names are unique on an experiment, so `name` gives a page holding one
    collection, or none.

    With `Accept: application/ld+json` the page is one JSON-LD document whose
    `@graph` holds each collection's `dcat:Catalog` node, in listing order.
    """
    collections = collection_service.get_collections_for_experiment(
        experiment_id,
        facility_name,
        user=user,
        offset=offset,
        limit=limit,
        **filters.model_dump(),
    )
    return answer(
        json=lambda: collection_service.to_read_models(
            collections, include_storage_options, user
        ),
        jsonld=lambda base: collection_service.to_dcat_listing(collections, base, user),
    )


@router.patch(
    "/collections/{id:int}",
    response_model=CollectionRead,
    response_model_exclude_none=True,
)
def update_collection(
    *,
    id: int,
    collection_in: CollectionUpdate,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
) -> CollectionRead:
    """Partially update a Collection. Requires appropriate tiered authorisation."""
    collection = collection_service.update(id=id, obj_in=collection_in, user=user)
    return collection_service.to_read_model(collection)


@router.delete(
    "/collections/{id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_collection(
    *,
    id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
) -> None:
    """Delete a Collection by internal ID. Requires appropriate tiered authorisation."""
    collection_service.delete(id, user)


@router.get(
    "/collections/{collection_id:int}/datasets",
    response_model=list[DatasetRead],
    response_model_exclude_none=True,
)
def read_collection_datasets(
    *,
    collection_id: int,
    collection_service: CollectionServiceDep,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    include_storage_options: bool = False,
) -> list[DatasetRead]:
    """Page through a Collection's member Datasets, ordered by id.

    A collection read inlines only the first page; this returns the rest. A page
    shorter than `limit` is the last.
    """
    collection_service.get_readable_or_raise(collection_id, user)
    datasets = collection_service.get_member_datasets(
        collection_id, user, offset=offset, limit=limit
    )
    return dataset_service.to_read_models(
        datasets, include_storage_options=include_storage_options, user=user
    )


@router.get(
    "/collections/{collection_id:int}/collections",
    response_model=list[CollectionRead],
    response_model_exclude_none=True,
)
def read_child_collections(
    *,
    collection_id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
) -> list[CollectionRead]:
    """Page through the Collections nested directly in a Collection, ordered by id.

    Each child is returned without its own members; read it to get those. A page
    shorter than `limit` is the last.
    """
    collection_service.get_readable_or_raise(collection_id, user)
    children = collection_service.get_child_collections(
        collection_id, user, offset=offset, limit=limit
    )
    return collection_service.to_summary_read_models(children, user)


@router.post(
    "/collections/{collection_id:int}/datasets/{dataset_id:int}",
    response_model=CollectionDatasetRead,
    status_code=status.HTTP_201_CREATED,
)
def add_dataset_to_collection(
    *,
    collection_id: int,
    dataset_id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
) -> CollectionDataset:
    """Add a Dataset as a member of a Collection.

    A Dataset can belong to multiple Collections simultaneously. The Dataset's
    own URI is unaffected by this operation.
    """
    return collection_service.add_dataset(collection_id, dataset_id, user)


@router.delete(
    "/collections/{collection_id:int}/datasets/{dataset_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_dataset_from_collection(
    *,
    collection_id: int,
    dataset_id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
) -> None:
    """Remove a Dataset from a Collection.

    Only the membership record is removed; the Dataset itself is not deleted.
    """
    collection_service.remove_dataset(collection_id, dataset_id, user)


@router.post(
    "/collections/{parent_id:int}/collections/{child_id:int}",
    response_model=CollectionMemberRead,
    status_code=status.HTTP_201_CREATED,
)
def add_child_collection(
    *,
    parent_id: int,
    child_id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
) -> CollectionMember:
    """Nest a child Collection inside a parent Collection (``dcat:catalog``).

    Both Collections must already exist. The child's own URI is unaffected.
    """
    return collection_service.add_child_collection(parent_id, child_id, user)


@router.delete(
    "/collections/{parent_id:int}/collections/{child_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_child_collection(
    *,
    parent_id: int,
    child_id: int,
    collection_service: CollectionServiceDep,
    user: CurrentUserDep,
) -> None:
    """Remove a child Collection from a parent Collection.

    Only the nesting relationship is removed; neither Collection is deleted.
    """
    collection_service.remove_child_collection(parent_id, child_id, user)


@router.get(
    "/collections/{collection_id:int}/activity",
    response_model=ActivityRead,
)
def read_collection_activity(
    *,
    collection_id: int,
    collection_service: CollectionServiceDep,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityRead:
    """Retrieve the Activity that generated this Collection.

    Returns 404 if the Collection has no associated activity.
    """
    return activity_service.to_read_model(
        collection_service.get_activity(collection_id, user), user
    )
