from typing import Annotated

from fastapi import APIRouter, Query, status

from fds.api.deps import (
    DEFAULT_PAGE_SIZE,
    ActivityServiceDep,
    AnswerDep,
    CurrentUserDep,
    DatasetServiceDep,
    DistributionServiceDep,
    Limit,
    Offset,
    SourceServiceDep,
)
from fds.api.listings import (
    DatasetExperimentSpanFilters,
    DatasetIncludes,
    LocalFilters,
)
from fds.api.negotiation import (
    JSONLD_ALTERNATIVE,
    JSONLDResponse,
)
from fds.models.activity import ActivityRead
from fds.models.dataset import (
    DatasetCreate,
    DatasetDerivationCreate,
    DatasetDerivationRead,
    DatasetLineageNode,
    DatasetRead,
    DatasetUpdate,
)
from fds.models.distribution import (
    DistributionCreate,
    DistributionRead,
    DistributionUpdate,
)
from fds.models.scope import CatalogueScope, FacilityScope
from fds.models.source import SourceRead

router = APIRouter()


@router.post(
    "/datasets",
    response_model=DatasetRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_dataset_global(
    *,
    dataset_service: DatasetServiceDep,
    dataset_in: DatasetCreate,
    user: CurrentUserDep,
) -> DatasetRead:
    """
    Create a global dataset.
    """
    dataset = dataset_service.create(dataset_in, user)
    return dataset_service.to_read_model(dataset)


@router.get(
    "/datasets",
    response_model=list[DatasetRead],
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_datasets_global(
    *,
    answer: AnswerDep,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    scope: CatalogueScope = CatalogueScope.ALL,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    filters: Annotated[LocalFilters, Query()],
    span: Annotated[DatasetExperimentSpanFilters, Query()],
    includes: Annotated[DatasetIncludes, Query()],
) -> list[DatasetRead] | JSONLDResponse:
    """
    Retrieve every dataset accessible to the current user.

    A dataset is attached to an experiment, to a facility as a whole, or to neither, in
    which case it is global. All of them are listed unless `scope` asks for one
    kind: `global`, `facility` or `experiment`. To scope to a single facility, use
    `/facilities/{facility_name}/datasets`.

    With `Accept: application/ld+json` the page is one JSON-LD document whose
    `@graph` holds each dataset's `dcat:Dataset` node, in listing order.
    """
    datasets = dataset_service.get_multi(
        user=user,
        scope=scope,
        offset=offset,
        limit=limit,
        **filters.model_dump(),
        **span.model_dump(),
    )
    return answer(
        json=lambda: dataset_service.to_read_models(
            datasets, user=user, **includes.model_dump()
        ),
        jsonld=lambda base: dataset_service.to_dcat_listing(
            datasets,
            base,
            user=user,
            include_geometry=includes.include_geometry,
            include_calibration=includes.include_calibration,
            include_annotations=includes.include_annotations,
        ),
    )


@router.post(
    "/facilities/{facility_name}/datasets",
    response_model=DatasetRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_dataset_facility(
    *,
    facility_name: str,
    dataset_service: DatasetServiceDep,
    dataset_in: DatasetCreate,
    user: CurrentUserDep,
) -> DatasetRead:
    """
    Create a dataset for a specific facility context.
    """
    dataset_in.facility_name = facility_name
    dataset = dataset_service.create(dataset_in, user)
    return dataset_service.to_read_model(dataset)


@router.post(
    "/facilities/{facility_name}/experiments/{experiment_id}/datasets",
    response_model=DatasetRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_dataset_experiment(
    *,
    facility_name: str,
    experiment_id: str,
    dataset_service: DatasetServiceDep,
    dataset_in: DatasetCreate,
    user: CurrentUserDep,
) -> DatasetRead:
    """
    Create a dataset for a specific experiment context.
    """
    dataset_in.facility_name = facility_name
    dataset_in.experiment_id = experiment_id
    dataset = dataset_service.create(dataset_in, user)
    return dataset_service.to_read_model(dataset)


@router.get(
    "/facilities/{facility_name}/experiments/{experiment_id}/datasets",
    response_model=list[DatasetRead],
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_datasets_experiment(
    *,
    answer: AnswerDep,
    facility_name: str,
    experiment_id: str,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    filters: Annotated[LocalFilters, Query()],
    includes: Annotated[DatasetIncludes, Query()],
) -> list[DatasetRead] | JSONLDResponse:
    """
    Retrieve all datasets for a specific experiment.

    Several datasets can share a name when different Activities produced them,
    so `?name=equilibrium&source=efit` picks out EFIT's.

    With `Accept: application/ld+json` the page is one JSON-LD document whose
    `@graph` holds each dataset's `dcat:Dataset` node, in listing order.
    """
    datasets = dataset_service.get_datasets_for_experiment(
        experiment_id,
        facility_name,
        user=user,
        offset=offset,
        limit=limit,
        **filters.model_dump(),
    )
    return answer(
        json=lambda: dataset_service.to_read_models(
            datasets, user=user, **includes.model_dump()
        ),
        jsonld=lambda base: dataset_service.to_dcat_listing(
            datasets,
            base,
            user=user,
            include_geometry=includes.include_geometry,
            include_calibration=includes.include_calibration,
            include_annotations=includes.include_annotations,
        ),
    )


@router.get(
    "/datasets/{id:int}",
    response_model=DatasetRead,
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_dataset(
    *,
    answer: AnswerDep,
    id: int,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    includes: Annotated[DatasetIncludes, Query()],
) -> DatasetRead | JSONLDResponse:
    """
    Retrieve a single dataset by its ID.

    To find a dataset by name, filter a listing:
    `GET /facilities/mast/experiments/30421/datasets?name=equilibrium`.

    Supports Content Negotiation:
    - Accept: application/ld+json -> Returns DCAT Metadata
    """
    dataset = dataset_service.get_readable_or_raise(id, user)

    return answer(
        json=lambda: dataset_service.to_read_model(
            dataset, user=user, **includes.model_dump()
        ),
        jsonld=lambda base: dataset_service.to_dcat(
            dataset,
            base,
            user=user,
            include_geometry=includes.include_geometry,
            include_calibration=includes.include_calibration,
            include_annotations=includes.include_annotations,
        ),
    )


@router.get(
    "/facilities/{facility_name}/datasets",
    response_model=list[DatasetRead],
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_datasets_facility(
    *,
    answer: AnswerDep,
    facility_name: str,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    scope: FacilityScope = FacilityScope.ALL,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    filters: Annotated[LocalFilters, Query()],
    span: Annotated[DatasetExperimentSpanFilters, Query()],
    includes: Annotated[DatasetIncludes, Query()],
) -> list[DatasetRead] | JSONLDResponse:
    """
    Retrieve datasets hosted by a facility.

    By default this returns every dataset for the facility, facility-level and
    experiment-level alike. Narrow it with `scope`: `facility` for the datasets
    attached to no experiment (e.g., reference geometry and calibration versions), `experiment`
    for those belonging to the facility's experiments. Facility-level datasets have no
    experiment, so `experiment_property` matches nothing under `scope=facility`.

    With `Accept: application/ld+json` the page is one JSON-LD document whose
    `@graph` holds each dataset's `dcat:Dataset` node, in listing order.
    """
    datasets = dataset_service.get_datasets_for_facility(
        facility_name,
        user=user,
        scope=scope,
        offset=offset,
        limit=limit,
        **filters.model_dump(),
        **span.model_dump(),
    )
    return answer(
        json=lambda: dataset_service.to_read_models(
            datasets, user=user, **includes.model_dump()
        ),
        jsonld=lambda base: dataset_service.to_dcat_listing(
            datasets,
            base,
            user=user,
            include_geometry=includes.include_geometry,
            include_calibration=includes.include_calibration,
            include_annotations=includes.include_annotations,
        ),
    )


@router.patch(
    "/datasets/{id:int}",
    response_model=DatasetRead,
    response_model_exclude_none=True,
)
def update_dataset(
    *,
    id: int,
    dataset_in: DatasetUpdate,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
) -> DatasetRead:
    """
    Update a dataset. Requires appropriate tiered authorization.
    """
    dataset = dataset_service.update(id=id, obj_in=dataset_in, user=user)
    return dataset_service.to_read_model(dataset)


@router.delete(
    "/datasets/{id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_dataset(
    *,
    id: int,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
) -> None:
    """
    Delete a dataset by internal ID. Requires appropriate tiered authorization.
    """
    dataset_service.delete(id, user)


@router.post(
    "/datasets/{dataset_id:int}/derivations",
    response_model=DatasetDerivationRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_derivation(
    *,
    dataset_id: int,
    derivation_in: DatasetDerivationCreate,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
) -> DatasetDerivationRead:
    """
    Assert an upstream entity this dataset was derived from.

    The upstream need not be registered in FDS: name it by ``source_dataset_id``
    if it is, else by ``source_identifier`` (a DOI, URL or other PID), else by
    ``source_label`` and ``source_description`` alone.
    """
    return DatasetDerivationRead.model_validate(
        dataset_service.add_derivation(
            dataset_id=dataset_id, obj_in=derivation_in, user=user
        )
    )


@router.get(
    "/datasets/{dataset_id:int}/derivations",
    response_model=list[DatasetDerivationRead],
    response_model_exclude_none=True,
)
def read_derivations(
    *,
    dataset_id: int,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
) -> list[DatasetDerivationRead]:
    """
    List the upstream entities asserted for a dataset.
    """
    return [
        DatasetDerivationRead.model_validate(d)
        for d in dataset_service.get_derivations(
            dataset_id, user=user, offset=offset, limit=limit
        )
    ]


@router.get(
    "/datasets/{dataset_id:int}/lineage",
    response_model=DatasetLineageNode,
    response_model_exclude_none=True,
)
def read_lineage(
    *,
    dataset_id: int,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
) -> DatasetLineageNode:
    """
    Walk this dataset's asserted upstreams, and their upstreams in turn.

    `derivations` gives one hop. This follows the chain, nesting each upstream
    under the dataset that names it. Only registered datasets have upstreams to
    nest; an external or described-only upstream is always a leaf.

    A dataset is expanded once per response. If the same one is reached again,
    by two paths or by a cycle, it appears as a stub marked `seen`. Branches cut
    short for other reasons are marked too: `restricted` where you may not read
    the upstream, `missing` where the derivation points at a dataset that has
    since been deleted.
    """
    return dataset_service.get_lineage(dataset_id, user=user)


@router.delete(
    "/datasets/{dataset_id:int}/derivations/{derivation_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_derivation(
    *,
    dataset_id: int,
    derivation_id: int,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
) -> None:
    """
    Retract an asserted upstream.
    """
    dataset_service.remove_derivation(
        dataset_id=dataset_id, derivation_id=derivation_id, user=user
    )


@router.post(
    "/datasets/{dataset_id:int}/distributions",
    response_model=DistributionRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_distribution(
    *,
    dataset_id: int,
    distribution_in: DistributionCreate,
    distribution_service: DistributionServiceDep,
    user: CurrentUserDep,
) -> DistributionRead:
    """
    Add a distribution to a dataset.
    """
    return DistributionRead.model_validate(
        distribution_service.create(dataset_id, distribution_in, user)
    )


@router.get(
    "/datasets/{dataset_id:int}/distributions",
    response_model=list[DistributionRead],
    response_model_exclude_none=True,
)
def read_distributions(
    *,
    dataset_id: int,
    distribution_service: DistributionServiceDep,
    user: CurrentUserDep,
) -> list[DistributionRead]:
    """
    List all distributions for a dataset.
    """
    return [
        DistributionRead.model_validate(d)
        for d in distribution_service.get_for_dataset(dataset_id, user)
    ]


@router.patch(
    "/distributions/{distribution_id:int}",
    response_model=DistributionRead,
    response_model_exclude_none=True,
)
def update_distribution(
    *,
    distribution_id: int,
    distribution_in: DistributionUpdate,
    distribution_service: DistributionServiceDep,
    user: CurrentUserDep,
) -> DistributionRead:
    """
    Update a distribution. Setting default_distribution=true promotes this
    distribution to default and demotes the previous default.
    """
    return DistributionRead.model_validate(
        distribution_service.update(distribution_id, distribution_in, user)
    )


@router.delete(
    "/distributions/{distribution_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_distribution(
    *,
    distribution_id: int,
    distribution_service: DistributionServiceDep,
    user: CurrentUserDep,
) -> None:
    """
    Delete a distribution. The default distribution cannot be deleted.
    """
    distribution_service.delete(distribution_id, user)


@router.get(
    "/datasets/{dataset_id:int}/activity",
    response_model=ActivityRead,
)
def read_dataset_activity(
    *,
    dataset_id: int,
    dataset_service: DatasetServiceDep,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityRead:
    """
    Retrieve the Activity that generated this dataset,
    including timestamps, parameters, and source version.
    Returns 404 if the dataset has no associated activity.
    """
    return activity_service.to_read_model(
        dataset_service.get_activity(dataset_id, user), user
    )


@router.get(
    "/datasets/{dataset_id:int}/source",
    response_model=SourceRead,
)
def read_dataset_source(
    *,
    dataset_id: int,
    dataset_service: DatasetServiceDep,
    source_service: SourceServiceDep,
    user: CurrentUserDep,
) -> SourceRead:
    """
    Retrieve the Source (diagnostic system or code) that produced this dataset.
    Shortcut for dataset → activity → source. Returns 404 if the dataset has no activity.
    """
    activity = dataset_service.get_activity(dataset_id, user)
    return source_service.to_read_model(activity.source)
