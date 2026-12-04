from datetime import UTC, datetime

import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.experiment import Experiment, ExperimentCreate, ExperimentUpdate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.services.exceptions import (
    FacilityNotFoundError,
    FDSValidationError,
    ForbiddenError,
)
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService

IDP_A = "https://idp-a.example.com"


@pytest.fixture(name="facility_service")
def facility_service_fixture(session: Session) -> FacilityService:
    return FacilityService(session)


@pytest.fixture(name="experiment_service")
def experiment_service_fixture(session: Session) -> ExperimentService:
    return ExperimentService(session)


def test_create_experiment_for_facility(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility = facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )
    assert facility.id is not None

    # Using fds-admin
    experiment_create = ExperimentCreate(
        id="experiment-101", facility_name="Test Facility"
    )
    experiment = experiment_service.create(experiment_create, admin_user)
    assert experiment is not None
    assert experiment.id == "experiment-101"
    assert experiment.facility_name == "test facility"


def test_create_experiment_as_facility_writer(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    mast_writer: AuthenticatedUser,
    admin_user: AuthenticatedUser,
):
    facility_service.create(
        FacilityCreate(name="MAST", type="Test", write_roles=["mast-write"]),
        user=admin_user,
    )

    experiment_create = ExperimentCreate(id="mast-experiment", facility_name="MAST")
    experiment = experiment_service.create(experiment_create, mast_writer)
    assert experiment.id == "mast-experiment"


def test_create_experiment_unauthorized(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    mast_writer: AuthenticatedUser,
    admin_user: AuthenticatedUser,
):
    # The user writes MAST, and JET names no write roles
    facility_service.create(FacilityCreate(name="JET", type="Test"), user=admin_user)

    experiment_create = ExperimentCreate(id="jet-experiment", facility_name="JET")
    with pytest.raises(ForbiddenError):
        experiment_service.create(experiment_create, mast_writer)


def test_create_experiment_for_nonexistent_facility(
    experiment_service: ExperimentService, admin_user: AuthenticatedUser
):
    experiment_create = ExperimentCreate(
        id="experiment-102", facility_name="Nonexistent"
    )
    with pytest.raises(FacilityNotFoundError):
        experiment_service.create(experiment_create, admin_user)


def test_get_experiment(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility = facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )
    assert facility.id is not None

    created_experiment = experiment_service.create(
        ExperimentCreate(id="experiment-201", facility_name="Test Facility"), admin_user
    )
    assert created_experiment is not None

    retrieved_experiment = experiment_service.get(
        ("Test Facility", created_experiment.id)
    )
    assert retrieved_experiment is not None
    assert retrieved_experiment.id == "experiment-201"


def test_get_experiments_for_facility(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(
        FacilityCreate(name="Facility 1", type="A"), user=admin_user
    )
    facility_service.create(
        FacilityCreate(name="Facility 2", type="B"), user=admin_user
    )

    experiment_service.create(
        ExperimentCreate(id="experiment-1001", facility_name="Facility 1"), admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="experiment-1002", facility_name="Facility 1"), admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="experiment-2001", facility_name="Facility 2"), admin_user
    )

    # Get experiments for facility 1
    facility1_experiments = experiment_service.get_multi_by_facility_name(
        "Facility 1", user=admin_user
    )
    assert len(facility1_experiments) == 2
    assert all(
        experiment.facility_name == "facility 1" for experiment in facility1_experiments
    )
    assert {experiment.id for experiment in facility1_experiments} == {
        "experiment-1001",
        "experiment-1002",
    }


def test_delete_experiment(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    session: Session,
    admin_user: AuthenticatedUser,
):
    facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )

    experiment_to_delete = experiment_service.create(
        ExperimentCreate(id="experiment-301", facility_name="Test Facility"), admin_user
    )
    assert experiment_to_delete is not None

    experiment_service.delete(
        experiment_to_delete.id, admin_user, facility_name="Test Facility"
    )

    db_experiment = session.get(Experiment, ("Test Facility", experiment_to_delete.id))
    assert db_experiment is None


def test_delete_experiment_unauthorized(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    mast_writer: AuthenticatedUser,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="JET", type="Test"), user=admin_user)

    experiment_to_delete = experiment_service.create(
        ExperimentCreate(id="experiment-302", facility_name="JET"), admin_user
    )
    assert experiment_to_delete is not None

    with pytest.raises(ForbiddenError):
        experiment_service.delete(
            experiment_to_delete.id, mast_writer, facility_name="JET"
        )


@pytest.mark.usefixtures("idp_config")
def test_create_experiment_public_with_read_roles_accepted(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    """Its restricted records inherit the read roles."""
    facility_service.create(FacilityCreate(name="DEV"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(
            id="s1",
            facility_name="DEV",
            access_level=AccessLevel.PUBLIC,
            read_roles=["campaign-read"],
        ),
        user=admin_user,
    )
    assert experiment.read_roles == ["campaign-read"]


@pytest.mark.usefixtures("idp_config")
def test_create_experiment_inheriting_level_with_allowed_idps_accepted(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="DEV2"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(id="s2", facility_name="DEV2", allowed_idps=[IDP_A]),
        user=admin_user,
    )
    assert experiment.allowed_idps == [IDP_A]


@pytest.mark.usefixtures("idp_config")
def test_create_experiment_restricted_with_policy_accepted(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="DEV3"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(
            id="s3",
            facility_name="DEV3",
            access_level=AccessLevel.RESTRICTED,
            allowed_idps=[IDP_A],
        ),
        user=admin_user,
    )
    assert experiment.id == "s3"
    assert experiment.allowed_idps == [IDP_A]


_T0 = datetime(2024, 3, 15, 14, 32, tzinfo=UTC)
_T5 = datetime(2024, 3, 15, 14, 37, tzinfo=UTC)  # +300s


def test_create_experiment_consistent_temporal(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="DEVT"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(
            id="t-ok",
            facility_name="DEVT",
            started_at=_T0,
            ended_at=_T5,
            duration=300.0,
        ),
        user=admin_user,
    )
    assert experiment.duration == 300.0
    # Persisted datetimes round-trip as naive (SQLite drops tzinfo).
    assert experiment.ended_at is not None
    assert experiment.ended_at.replace(tzinfo=UTC) == _T5


def test_create_experiment_records_t0_at_distinct_from_started_at(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    """t0_at (the relative time base zero) is stored and may differ from started_at."""
    facility_service.create(FacilityCreate(name="DEVT0"), user=admin_user)
    t0 = datetime(2024, 3, 15, 14, 32, 6, tzinfo=UTC)  # breakdown, +6s of started_at
    experiment = experiment_service.create(
        ExperimentCreate(id="t-t0", facility_name="DEVT0", started_at=_T0, t0_at=t0),
        user=admin_user,
    )
    assert experiment.t0_at is not None
    # Persisted datetimes round-trip as naive (SQLite drops tzinfo).
    assert experiment.t0_at.replace(tzinfo=UTC) == t0
    assert experiment.t0_at != experiment.started_at


def test_create_duration_only(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    """Under-determined combinations are allowed (no contradiction)."""
    facility_service.create(FacilityCreate(name="DEVT2"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(
            id="t-dur", facility_name="DEVT2", started_at=_T0, duration=300.0
        ),
        user=admin_user,
    )
    assert experiment.ended_at is None
    assert experiment.duration == 300.0


def test_create_experiment_inconsistent_duration_rejected(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="DEVT3"), user=admin_user)
    with pytest.raises(FDSValidationError, match="inconsistent"):
        experiment_service.create(
            ExperimentCreate(
                id="t-bad",
                facility_name="DEVT3",
                started_at=_T0,
                ended_at=_T5,
                duration=999.0,
            ),
            user=admin_user,
        )


def test_create_ended_at_before_start_rejected(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="DEVT4"), user=admin_user)
    with pytest.raises(FDSValidationError, match="before"):
        experiment_service.create(
            ExperimentCreate(
                id="t-rev", facility_name="DEVT4", started_at=_T5, ended_at=_T0
            ),
            user=admin_user,
        )


def test_create_ended_at_without_start_rejected(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="DEVT5"), user=admin_user)
    with pytest.raises(FDSValidationError, match="requires started_at"):
        experiment_service.create(
            ExperimentCreate(id="t-noend", facility_name="DEVT5", ended_at=_T5),
            user=admin_user,
        )


def test_create_experiment_negative_duration_rejected(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="DEVT6"), user=admin_user)
    with pytest.raises(FDSValidationError, match="negative"):
        experiment_service.create(
            ExperimentCreate(id="t-neg", facility_name="DEVT6", duration=-1.0),
            user=admin_user,
        )


def test_update_experiment_temporal_consistency_against_existing(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    """Update is validated against the merged (existing + patch) state."""
    facility_service.create(FacilityCreate(name="DEVT7"), user=admin_user)
    experiment_service.create(
        ExperimentCreate(id="t-upd", facility_name="DEVT7", started_at=_T0),
        user=admin_user,
    )

    with pytest.raises(FDSValidationError, match="before"):
        experiment_service.update(
            experiment_id="t-upd",
            facility_name="DEVT7",
            obj_in=ExperimentUpdate(ended_at=datetime(2024, 3, 15, 14, 0, tzinfo=UTC)),
            user=admin_user,
        )
