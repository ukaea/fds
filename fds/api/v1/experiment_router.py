from typing import Annotated

from fastapi import APIRouter, Query, status

from fds.api.deps import (
    DEFAULT_PAGE_SIZE,
    AnswerDep,
    CurrentUserDep,
    ExperimentServiceDep,
    Limit,
    Offset,
)
from fds.api.negotiation import (
    JSONLD_ALTERNATIVE,
    JSONLDResponse,
)
from fds.models.available_properties import AvailableProperties, PropertyValues
from fds.models.experiment import (
    ExperimentCreate,
    ExperimentRead,
    ExperimentUpdate,
)
from fds.services.available_properties import DEFAULT_MAX_VALUES

router = APIRouter()


@router.post(
    "/facilities/{facility_name}/experiments",
    response_model=ExperimentRead,
    response_model_exclude_none=True,
    status_code=status.HTTP_201_CREATED,
)
def create_experiment(
    *,
    facility_name: str,
    experiment_service: ExperimentServiceDep,
    experiment_in: ExperimentCreate,
    user: CurrentUserDep,
) -> ExperimentRead:
    """
    Create a new experiment for a specific facility. URL facility name takes precedence.
    """
    experiment = experiment_service.create(
        experiment_in, user, expected_facility_name=facility_name
    )
    return experiment_service.to_read_model(experiment)


@router.get(
    "/facilities/{facility_name}/experiments",
    response_model=list[ExperimentRead],
    response_model_exclude_none=True,
)
def read_experiments(
    *,
    facility_name: str,
    experiment_service: ExperimentServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
    include_facility: bool = False,
    include_annotations: bool = False,
    properties: Annotated[list[str] | None, Query(alias="property")] = None,
    property_min: Annotated[list[str] | None, Query()] = None,
    property_max: Annotated[list[str] | None, Query()] = None,
    id_prefix: str | None = None,
) -> list[ExperimentRead]:
    """
    Retrieve all experiments for a specific facility.

    `property` filters on the experiment's `scientific_metadata`. Use `disruption`
    to match any experiment carrying that name, or `confinement_mode:H-mode` to match
    a value. A property inside a group is named by its path, the names joined by
    `.`: `nbi.beam.source:SW`. Repeat the parameter to give more than one: two
    values of the same property match an experiment with either, while values of
    different properties must all match.

    `property_min` and `property_max` bound a numeric value, as
    `plasma_current_max:700000`. Values that are not numbers are skipped rather
    than matched.

    `id_prefix` keeps the experiments whose ID starts with it, so `304` finds
    30400 to 30499.
    """
    experiments = experiment_service.get_multi_by_facility_name(
        facility_name=facility_name,
        user=user,
        offset=offset,
        limit=limit,
        properties=properties,
        minimums=property_min,
        maximums=property_max,
        id_prefix=id_prefix,
    )

    return experiment_service.to_read_models(
        experiments,
        include_facility=include_facility,
        include_annotations=include_annotations,
        user=user,
    )


# Declared before /experiments/{experiment_id}: the paths have the same shape, so the other
# order would bind experiment_id to the literal "properties".
@router.get(
    "/facilities/{facility_name}/experiments/properties",
    response_model=AvailableProperties,
    response_model_exclude_none=True,
)
def read_experiment_properties(
    *,
    facility_name: str,
    experiment_service: ExperimentServiceDep,
    user: CurrentUserDep,
    properties: Annotated[list[str] | None, Query(alias="property")] = None,
    property_min: Annotated[list[str] | None, Query()] = None,
    property_max: Annotated[list[str] | None, Query()] = None,
    max_values: int = DEFAULT_MAX_VALUES,
    id_prefix: str | None = None,
    include_constant: bool = False,
) -> AvailableProperties:
    """
    The properties this facility's experiments carry, for building a filter.

    One entry per property, named by its path, with how many experiments carry it,
    how many distinct values it has, and the values themselves when there are
    at most `max_values` of them. A group is not an entry: each property inside
    it is, as `nbi.beam.source`. A missing `values` alongside a large `distinct`
    marks a measurement or free text: filter on the property's presence, not on
    a value.

    `property` takes the same forms as the listing and narrows the scope, so
    `total` is the number of matching experiments. So does `id_prefix`.

    When a filter names a property inside a group, the summary describes only
    the group entries that match it. Say an experiment records two neutral beams,
    SS at 1.6 MW and SW at 1.4 MW. Filtered by `property=nbi.beam.source:SW`,
    the summary gives `nbi.beam.power` as 1.4, the SW beam's power, rather
    than 1.4 to 1.6.

    A property is normally left out when every experiment in scope has the same
    single value for it, because picking that value would not narrow anything.
    `include_constant=true` lists it anyway. A filter panel uses this to see
    which options are still possible once something has been picked.
    """
    return experiment_service.available_properties(
        facility_name=facility_name,
        user=user,
        properties=properties,
        minimums=property_min,
        maximums=property_max,
        max_values=max_values,
        id_prefix=id_prefix,
        include_constant=include_constant,
    )


# Declared before /experiments/{experiment_id} for the same reason as the properties route: one
# path segment after /experiments/, so the other order binds experiment_id to "properties".
@router.get(
    "/facilities/{facility_name}/experiments/properties/{name}/values",
    response_model=PropertyValues,
    response_model_exclude_none=True,
)
def read_experiment_property_values(
    *,
    facility_name: str,
    name: str,
    experiment_service: ExperimentServiceDep,
    user: CurrentUserDep,
    q: str | None = None,
    limit: int = 50,
) -> PropertyValues:
    """
    The values one scientific-metadata property takes, with a count per value.

    `name` is the property's path, so a property inside a group is
    `nbi.beam.source`. For a vocabulary too large for the properties listing to
    enumerate. `q` matches values containing it, case-insensitively, and the
    most common come first.
    """
    return experiment_service.property_values(
        facility_name=facility_name,
        name=name,
        user=user,
        query=q,
        limit=limit,
    )


@router.get(
    "/facilities/{facility_name}/experiments/{experiment_id}",
    response_model=ExperimentRead,
    response_model_exclude_none=True,
    responses=JSONLD_ALTERNATIVE,
)
def read_experiment(
    *,
    answer: AnswerDep,
    facility_name: str,
    experiment_service: ExperimentServiceDep,
    experiment_id: str,
    user: CurrentUserDep,
    include_annotations: bool = False,
) -> ExperimentRead | JSONLDResponse:
    """
    Retrieve an experiment specifically for a facility context.
    Supports content negotiation: Accept: application/ld+json returns DCAT JSON-LD.
    """
    experiment = experiment_service.get_by_facility_name(
        experiment_id, facility_name, user
    )
    return answer(
        json=lambda: experiment_service.to_read_model(
            experiment,
            include_facility=True,
            include_annotations=include_annotations,
            user=user,
        ),
        jsonld=lambda base: experiment_service.to_dcat(
            experiment,
            base,
            include_annotations=include_annotations,
            user=user,
        ),
    )


@router.patch(
    "/facilities/{facility_name}/experiments/{experiment_id}",
    response_model=ExperimentRead,
    response_model_exclude_none=True,
)
def update_experiment(
    *,
    facility_name: str,
    experiment_id: str,
    experiment_in: ExperimentUpdate,
    experiment_service: ExperimentServiceDep,
    user: CurrentUserDep,
) -> ExperimentRead:
    """
    Update an experiment nested under a facility.
    """
    experiment = experiment_service.update(
        experiment_id=experiment_id,
        facility_name=facility_name,
        obj_in=experiment_in,
        user=user,
    )
    return experiment_service.to_read_model(experiment)


@router.delete(
    "/facilities/{facility_name}/experiments/{experiment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_experiment(
    *,
    facility_name: str,
    experiment_service: ExperimentServiceDep,
    experiment_id: str,
    user: CurrentUserDep,
) -> None:
    """
    Delete an experiment with authentication and optional context check.
    """
    experiment_service.delete(experiment_id, user, facility_name=facility_name)
