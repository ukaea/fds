from datetime import datetime

import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.coverage import Coverage
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService

FACILITY = "MAST"
EXPERIMENT = "150"


@pytest.fixture(name="datasets")
def datasets_fixture(session: Session) -> DatasetService:
    return DatasetService(session)


@pytest.fixture(name="mast_experiment")
def mast_experiment_fixture(session: Session, admin_user: AuthenticatedUser) -> None:
    """Create the MAST facility and experiment 150."""
    FacilityService(session).create(
        FacilityCreate(name=FACILITY, type="Tokamak"), admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id=EXPERIMENT, facility_name=FACILITY, started_at=datetime(2008, 6, 1)
        ),
        admin_user,
    )


@pytest.fixture(name="make_version")
def make_version_fixture(
    session: Session,
    datasets: DatasetService,
    admin_user: AuthenticatedUser,
    mast_experiment: None,
):
    """Create a public facility-level geometry version and commit."""

    def make(name: str, roles: list[str], coverage: Coverage):
        version = datasets.create(
            DatasetCreate(
                name=name,
                level=0,
                facility_name=FACILITY,
                geometry_roles=roles,
                applies_to=coverage,
                access_level=AccessLevel.PUBLIC,
                url=f"s3://geometry/{name}.nc",
            ),
            admin_user,
        )
        session.commit()
        return version

    return make


@pytest.fixture(name="make_signal")
def make_signal_fixture(
    session: Session,
    datasets: DatasetService,
    admin_user: AuthenticatedUser,
    mast_experiment: None,
):
    """Create a public experiment-level signal referencing ``references`` and commit."""

    def make(references: list[str], *, name: str = "Te"):
        signal = datasets.create(
            DatasetCreate(
                name=name,
                level=2,
                facility_name=FACILITY,
                experiment_id=EXPERIMENT,
                geometry_references=references,
                access_level=AccessLevel.PUBLIC,
                url="s3://signals/te.zarr",
            ),
            admin_user,
        )
        session.commit()
        return signal

    return make


@pytest.fixture(name="make_cal_version")
def make_cal_version_fixture(
    session: Session,
    datasets: DatasetService,
    admin_user: AuthenticatedUser,
    mast_experiment: None,
):
    """Create a public facility-level calibration version at ``stage`` and commit."""

    def make(name: str, roles: list[str], coverage: Coverage, *, stage: int):
        version = datasets.create(
            DatasetCreate(
                name=name,
                level=0,
                facility_name=FACILITY,
                calibration_roles=roles,
                calibration_stage=stage,
                applies_to=coverage,
                access_level=AccessLevel.PUBLIC,
                url=f"s3://calibration/{name}.nc",
            ),
            admin_user,
        )
        session.commit()
        return version

    return make


@pytest.fixture(name="make_cal_signal")
def make_cal_signal_fixture(
    session: Session,
    datasets: DatasetService,
    admin_user: AuthenticatedUser,
    mast_experiment: None,
):
    """Create a public experiment-level signal using calibration ``references`` and commit."""

    def make(references: list[str], *, name: str = "Te_raw"):
        signal = datasets.create(
            DatasetCreate(
                name=name,
                level=0,
                facility_name=FACILITY,
                experiment_id=EXPERIMENT,
                calibration_references=references,
                access_level=AccessLevel.PUBLIC,
                url="s3://signals/te_raw.zarr",
            ),
            admin_user,
        )
        session.commit()
        return signal

    return make
