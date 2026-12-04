from datetime import datetime

import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.coverage import Coverage
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate, ExperimentUpdate
from fds.models.facility import FacilityCreate
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.reference_service import CALIBRATION, GEOMETRY, ReferenceService

FACILITY = "MAST"

# Experiment ids mapped to started_at; the timeline drives range and date matching.
EXPERIMENT_TIMES = {
    "100": datetime(2008, 1, 1),
    "150": datetime(2008, 6, 1),
    "200": datetime(2009, 1, 1),
    "201": datetime(2009, 1, 2),
    "300": datetime(2010, 1, 1),
}


@pytest.fixture(name="datasets")
def datasets_fixture(session: Session) -> DatasetService:
    return DatasetService(session)


@pytest.fixture(name="experiments")
def experiments_fixture(session: Session) -> ExperimentService:
    return ExperimentService(session)


@pytest.fixture(name="geometry")
def geometry_fixture(session: Session) -> ReferenceService:
    return ReferenceService(session, GEOMETRY)


@pytest.fixture(name="calibration")
def calibration_fixture(session: Session) -> ReferenceService:
    return ReferenceService(session, CALIBRATION)


@pytest.fixture(name="make_cal_version")
def make_cal_version_fixture(datasets: DatasetService, admin_user: AuthenticatedUser):
    """Create a MAST calibration version at a given chain ``stage``."""

    def make(
        name: str,
        roles: list[str],
        coverage: Coverage,
        *,
        stage: int | None = None,
        experiment_id: str | None = None,
    ):
        return datasets.create(
            DatasetCreate(
                name=name,
                level=0,
                facility_name=FACILITY,
                experiment_id=experiment_id,
                calibration_roles=roles,
                calibration_stage=stage,
                applies_to=coverage,
                url=f"s3://calibration/{name}.nc",
            ),
            user=admin_user,
        )

    return make


@pytest.fixture(name="facility")
def facility_fixture(session: Session, admin_user: AuthenticatedUser) -> None:
    """Create the MAST facility, the EXPERIMENT_TIMES timeline, and one undated experiment."""
    FacilityService(session).create(
        FacilityCreate(name=FACILITY, type="Tokamak"), admin_user
    )
    experiments = ExperimentService(session)
    for experiment_id, started_at in EXPERIMENT_TIMES.items():
        experiments.create(
            ExperimentCreate(
                id=experiment_id, facility_name=FACILITY, started_at=started_at
            ),
            admin_user,
        )
    experiments.create(
        ExperimentCreate(id="undated", facility_name=FACILITY), admin_user
    )


@pytest.fixture(name="make_version")
def make_version_fixture(datasets: DatasetService, admin_user: AuthenticatedUser):
    """Create a MAST geometry version; pass ``experiment_id`` to make it experiment-level."""

    def make(
        name: str,
        roles: list[str],
        coverage: Coverage,
        *,
        experiment_id: str | None = None,
    ):
        return datasets.create(
            DatasetCreate(
                name=name,
                level=0,
                facility_name=FACILITY,
                experiment_id=experiment_id,
                geometry_roles=roles,
                applies_to=coverage,
                url=f"s3://geometry/{name}.nc",
            ),
            user=admin_user,
        )

    return make


@pytest.fixture(name="make_global_version")
def make_global_version_fixture(
    datasets: DatasetService, admin_user: AuthenticatedUser
):
    """Create a global (no-facility) geometry version."""

    def make(name: str, roles: list[str], coverage: Coverage):
        return datasets.create(
            DatasetCreate(
                name=name,
                level=0,
                geometry_roles=roles,
                applies_to=coverage,
                url=f"s3://geometry/{name}.nc",
            ),
            user=admin_user,
        )

    return make


@pytest.fixture(name="make_signal")
def make_signal_fixture(datasets: DatasetService, admin_user: AuthenticatedUser):
    """Create an experiment-level MAST signal referencing ``references``."""

    def make(references: list[str], *, experiment_id: str = "150", name: str = "Te"):
        return datasets.create(
            DatasetCreate(
                name=name,
                level=2,
                facility_name=FACILITY,
                experiment_id=experiment_id,
                geometry_references=references,
                url="s3://signals/te.zarr",
            ),
            user=admin_user,
        )

    return make


@pytest.fixture(name="get_experiment")
def get_experiment_fixture(experiments: ExperimentService):
    """Look up a MAST experiment by id."""

    def get(experiment_id: str):
        return experiments.get((FACILITY, experiment_id))

    return get


@pytest.fixture(name="update_experiment")
def update_experiment_fixture(
    experiments: ExperimentService, admin_user: AuthenticatedUser
):
    """Update a MAST experiment's fields."""

    def update(experiment_id: str, **fields):
        return experiments.update(
            experiment_id=experiment_id,
            facility_name=FACILITY,
            obj_in=ExperimentUpdate(**fields),
            user=admin_user,
        )

    return update


@pytest.fixture(name="delete_experiment")
def delete_experiment_fixture(
    experiments: ExperimentService, admin_user: AuthenticatedUser
):
    """Delete a MAST experiment."""

    def delete(experiment_id: str):
        return experiments.delete(
            experiment_id, user=admin_user, facility_name=FACILITY
        )

    return delete
