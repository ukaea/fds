from collections.abc import Sequence

from fastapi import APIRouter, status

from fds.api.deps import (
    DEFAULT_PAGE_SIZE,
    ActivityServiceDep,
    CurrentUserDep,
    DatasetServiceDep,
    Limit,
    Offset,
    SourceServiceDep,
)
from fds.models.activity import (
    ActivityAgent,
    ActivityAgentRead,
    ActivityCreate,
    ActivityCreated,
    ActivityDelegation,
    ActivityDelegationRead,
    ActivityInput,
    ActivityInputRead,
    ActivityInstrument,
    ActivityInstrumentRead,
    ActivityRead,
    ActivityUpdate,
    AgentRole,
)
from fds.models.dataset import DatasetRead
from fds.models.source import SourceRead

router = APIRouter()


@router.post("/", response_model=ActivityCreated, status_code=status.HTTP_201_CREATED)
def create_activity(
    *,
    activity_in: ActivityCreate,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityCreated:
    """
    Create a new Activity and declare its provenance in one request —
    the inputs it used, the instruments it used, any additional agents, and the
    Datasets it generated, which are created with it. Everything the request
    declares is saved together, or nothing is. The response lists the new
    Datasets' ids under ``outputs``, in the order the request gave them.
    Inputs, instruments, agents and delegations can also be added or removed
    later via the sub-resources below. Creating one with outputs needs write access to
    the facility or experiment of each; creating one without needs fds-admin.
    """
    activity = activity_service.create(activity_in, user)
    return ActivityCreated.model_validate(
        activity, update={"outputs": activity_service.output_ids(activity, user)}
    )


@router.get("/{activity_id:int}", response_model=ActivityRead)
def read_activity(
    *,
    activity_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityRead:
    """Retrieve a single Activity by ID.

    A caller may read an Activity if they may read a dataset it generated or a
    collection that bundles it.
    """
    activity = activity_service.get_readable_or_raise(activity_id, user)
    return activity_service.to_read_model(activity, user)


@router.patch("/{activity_id:int}", response_model=ActivityRead)
def update_activity(
    *,
    activity_id: int,
    activity_in: ActivityUpdate,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityRead:
    """Update an Activity. Requires write access to every dataset it generated and
    every collection that bundles it; one with neither needs fds-admin."""
    activity = activity_service.update(id=activity_id, obj_in=activity_in, user=user)
    return activity_service.to_read_model(activity, user)


@router.delete("/{activity_id:int}", status_code=status.HTTP_204_NO_CONTENT)
def delete_activity(
    *,
    activity_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> None:
    """Delete an Activity. Requires write access to the Activity."""
    activity_service.delete(activity_id, user)


@router.post(
    "/{activity_id:int}/inputs/{dataset_id:int}",
    response_model=ActivityInputRead,
    status_code=status.HTTP_201_CREATED,
)
def add_activity_input(
    *,
    activity_id: int,
    dataset_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityInput:
    """Add an input dataset the Activity used (prov:used). Requires write access to
    the Activity and read access to the dataset."""
    return activity_service.add_input(
        activity_id=activity_id, dataset_id=dataset_id, user=user
    )


@router.get(
    "/{activity_id:int}/inputs",
    response_model=list[DatasetRead],
    response_model_exclude_none=True,
)
def list_activity_inputs(
    *,
    activity_id: int,
    activity_service: ActivityServiceDep,
    dataset_service: DatasetServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
) -> list[DatasetRead]:
    """List the datasets an Activity used as inputs."""
    datasets = activity_service.get_inputs(
        activity_id, user, offset=offset, limit=limit
    )
    return dataset_service.to_read_models(list(datasets))


@router.delete(
    "/{activity_id:int}/inputs/{dataset_id:int}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_activity_input(
    *,
    activity_id: int,
    dataset_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> None:
    """Unlink an input dataset from an Activity. Requires write access to the Activity."""
    activity_service.remove_input(
        activity_id=activity_id, dataset_id=dataset_id, user=user
    )


@router.post(
    "/{activity_id:int}/instruments/{source_id:int}",
    response_model=ActivityInstrumentRead,
    status_code=status.HTTP_201_CREATED,
)
def add_activity_instrument(
    *,
    activity_id: int,
    source_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityInstrument:
    """Add an instrument (a kind=instrument Source) the Activity used. Requires write
    access to the Activity and read access to the Source."""
    return activity_service.add_instrument(
        activity_id=activity_id, source_id=source_id, user=user
    )


@router.get("/{activity_id:int}/instruments", response_model=list[SourceRead])
def list_activity_instruments(
    *,
    activity_id: int,
    activity_service: ActivityServiceDep,
    source_service: SourceServiceDep,
    user: CurrentUserDep,
    offset: Offset = 0,
    limit: Limit = DEFAULT_PAGE_SIZE,
) -> list[SourceRead]:
    """List the instruments an Activity used."""
    instruments = activity_service.get_instruments(
        activity_id, user, offset=offset, limit=limit
    )
    return source_service.to_read_models(list(instruments))


@router.delete(
    "/{activity_id:int}/instruments/{source_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_activity_instrument(
    *,
    activity_id: int,
    source_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> None:
    """Unlink an instrument from an Activity. Requires write access to the Activity."""
    activity_service.remove_instrument(
        activity_id=activity_id, source_id=source_id, user=user
    )


@router.post(
    "/{activity_id:int}/agents/{source_id:int}",
    response_model=ActivityAgentRead,
    status_code=status.HTTP_201_CREATED,
)
def add_activity_agent(
    *,
    activity_id: int,
    source_id: int,
    role: AgentRole,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityAgent:
    """Associate an additional agent (with a role) with the Activity. Requires write
    access to the Activity and read access to the Source."""
    return activity_service.add_agent(
        activity_id=activity_id, source_id=source_id, role=role, user=user
    )


@router.get("/{activity_id:int}/agents", response_model=list[ActivityAgentRead])
def list_activity_agents(
    *,
    activity_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> Sequence[ActivityAgent]:
    """List the additional agent associations (with roles) for an Activity."""
    return activity_service.get_agents(activity_id, user)


@router.delete(
    "/{activity_id:int}/agents/{source_id:int}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_activity_agent(
    *,
    activity_id: int,
    source_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> None:
    """Unlink an additional agent from an Activity. Requires write access to the Activity."""
    activity_service.remove_agent(
        activity_id=activity_id, source_id=source_id, user=user
    )


@router.post(
    "/{activity_id:int}/delegations/{subordinate_source_id:int}/{responsible_source_id:int}",
    response_model=ActivityDelegationRead,
    status_code=status.HTTP_201_CREATED,
)
def add_activity_delegation(
    *,
    activity_id: int,
    subordinate_source_id: int,
    responsible_source_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> ActivityDelegation:
    """Record that one agent acted on behalf of another (prov:actedOnBehalfOf) for
    this Activity. Both must be agents and must differ. Requires write access to the Activity."""
    return activity_service.add_delegation(
        activity_id=activity_id,
        subordinate_source_id=subordinate_source_id,
        responsible_source_id=responsible_source_id,
        user=user,
    )


@router.get(
    "/{activity_id:int}/delegations", response_model=list[ActivityDelegationRead]
)
def list_activity_delegations(
    *,
    activity_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> Sequence[ActivityDelegation]:
    """List the delegation edges (actedOnBehalfOf) for an Activity."""
    return activity_service.get_delegations(activity_id, user)


@router.delete(
    "/{activity_id:int}/delegations/{subordinate_source_id:int}/{responsible_source_id:int}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def remove_activity_delegation(
    *,
    activity_id: int,
    subordinate_source_id: int,
    responsible_source_id: int,
    activity_service: ActivityServiceDep,
    user: CurrentUserDep,
) -> None:
    """Remove a delegation edge from an Activity. Requires write access to the Activity."""
    activity_service.remove_delegation(
        activity_id=activity_id,
        subordinate_source_id=subordinate_source_id,
        responsible_source_id=responsible_source_id,
        user=user,
    )
