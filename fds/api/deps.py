from typing import Annotated

from fastapi import Depends, Query

from fds.api.base_url import get_base_url
from fds.api.negotiation import Answer
from fds.auth.security import get_current_user
from fds.core.config import config
from fds.core.db import SessionDep
from fds.models.identity import AuthenticatedUser
from fds.services.activity_service import ActivityService
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.distribution_service import DistributionService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.federation_service import FederationService
from fds.services.file_access_service import FileAccessService
from fds.services.source_service import SourceService

DEFAULT_PAGE_SIZE = 100
MAX_PAGE_SIZE = 1000


def get_file_access_service(session: SessionDep) -> FileAccessService:
    return FileAccessService(session)


def get_facility_service(session: SessionDep) -> FacilityService:
    return FacilityService(session)


def get_experiment_service(session: SessionDep) -> ExperimentService:
    return ExperimentService(session)


def get_source_service(session: SessionDep) -> SourceService:
    return SourceService(session)


def get_collection_service(session: SessionDep) -> CollectionService:
    """Provide a ``CollectionService`` bound to the current request's session."""
    return CollectionService(session)


def get_dataset_service(session: SessionDep) -> DatasetService:
    return DatasetService(session)


def get_activity_service(session: SessionDep) -> ActivityService:
    return ActivityService(session)


def get_distribution_service(session: SessionDep) -> DistributionService:
    return DistributionService(session)


def get_federation_service() -> FederationService:
    return FederationService(config.FEDERATION_MEMBERS, config.FEDERATION_TIMEOUT)


FileAccessServiceDep = Annotated[FileAccessService, Depends(get_file_access_service)]
FacilityServiceDep = Annotated[FacilityService, Depends(get_facility_service)]
ExperimentServiceDep = Annotated[ExperimentService, Depends(get_experiment_service)]
SourceServiceDep = Annotated[SourceService, Depends(get_source_service)]
CollectionServiceDep = Annotated[CollectionService, Depends(get_collection_service)]
DatasetServiceDep = Annotated[DatasetService, Depends(get_dataset_service)]
ActivityServiceDep = Annotated[ActivityService, Depends(get_activity_service)]
DistributionServiceDep = Annotated[
    DistributionService, Depends(get_distribution_service)
]
FederationServiceDep = Annotated[FederationService, Depends(get_federation_service)]

CurrentUserDep = Annotated[AuthenticatedUser, Depends(get_current_user)]
BaseURLDep = Annotated[str, Depends(get_base_url)]
AnswerDep = Annotated[Answer, Depends()]

Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)]
