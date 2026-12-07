import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.identity import ANONYMOUS_USER
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import ScientificProperty
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService

FACILITY = "MAST-U"
L_MODE = "confinement_mode:L-mode"


@pytest.fixture(name="restricted_experiment_with_public_dataset")
def restricted_experiment_with_public_dataset_fixture(
    session: Session, admin_user: AuthenticatedUser
) -> None:
    FacilityService(session).create(
        FacilityCreate(name=FACILITY, type="Tokamak", access_level=AccessLevel.PUBLIC),
        admin_user,
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="50001",
            facility_name=FACILITY,
            access_level=AccessLevel.RESTRICTED,
            scientific_metadata=[
                ScientificProperty(name="confinement_mode", value="L-mode")
            ],
        ),
        admin_user,
    )
    DatasetService(session).create(
        DatasetCreate(
            name="equilibrium",
            level=2,
            facility_name=FACILITY,
            experiment_id="50001",
            access_level=AccessLevel.PUBLIC,
            url="s3://data/50001/equilibrium.nc",
        ),
        admin_user,
    )
    session.commit()


@pytest.mark.usefixtures("restricted_experiment_with_public_dataset")
def test_experiment_property_filter_does_not_match_on_an_unreadable_experiment(
    session: Session,
):
    """A caller who cannot read an experiment cannot learn its properties by filtering."""
    datasets = DatasetService(session)

    assert (
        datasets.get_datasets_for_facility(
            FACILITY, ANONYMOUS_USER, experiment_properties=[L_MODE]
        )
        == []
    )
    assert datasets.get_multi(ANONYMOUS_USER, experiment_properties=[L_MODE]) == []


@pytest.mark.usefixtures("restricted_experiment_with_public_dataset")
def test_experiment_property_filter_matches_on_a_readable_experiment(
    session: Session, admin_user: AuthenticatedUser
):
    datasets = DatasetService(session)

    assert [
        d.experiment_id
        for d in datasets.get_datasets_for_facility(
            FACILITY, admin_user, experiment_properties=[L_MODE]
        )
    ] == ["50001"]
    assert [
        d.experiment_id
        for d in datasets.get_multi(admin_user, experiment_properties=[L_MODE])
    ] == ["50001"]


@pytest.mark.usefixtures("restricted_experiment_with_public_dataset")
def test_the_dataset_itself_stays_listed_without_an_experiment_filter(session: Session):
    """The dataset's own public level still applies; only the experiment filter changes."""
    datasets = DatasetService(session)

    assert [
        d.experiment_id
        for d in datasets.get_datasets_for_facility(FACILITY, ANONYMOUS_USER)
    ] == ["50001"]
