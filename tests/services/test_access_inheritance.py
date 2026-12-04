import pytest
from sqlmodel import Session, select

from fds.auth.access_control import (
    get_effective_policies,
    get_effective_policy,
    resolve_policy,
)
from fds.auth.security import AuthenticatedUser
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import Facility, FacilityCreate
from fds.models.policy import AccessLevel
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService


@pytest.fixture
def facility_service(session: Session):
    return FacilityService(session)


@pytest.fixture
def experiment_service(session: Session):
    return ExperimentService(session)


@pytest.fixture
def dataset_service(session: Session):
    return DatasetService(session)


def test_access_inheritance_dataset_from_experiment(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    # Setup: Facility (RESTRICTED default) -> Experiment (PUBLIC override) -> Dataset (Inherit)
    facility_service.create(FacilityCreate(name="TOKAMAK"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(
            id="EXPERIMENT-1", facility_name="TOKAMAK", access_level=AccessLevel.PUBLIC
        ),
        user=admin_user,
    )
    dataset = dataset_service.create(
        DatasetCreate(
            name="data",
            level=1,
            url="url",
            experiment_id=experiment.id,
            facility_name="TOKAMAK",
        ),
        user=admin_user,
    )

    read_model = dataset_service.to_read_model(dataset)
    assert read_model.access_level is None
    assert read_model.effective_access_level == AccessLevel.PUBLIC


def test_access_inheritance_dataset_from_facility(
    facility_service: FacilityService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    # Setup: Facility (EMBARGOED override) -> Dataset (Inherit, facility context)
    facility_service.create(
        FacilityCreate(name="SECRET-LAB", access_level=AccessLevel.EMBARGOED),
        user=admin_user,
    )
    dataset = dataset_service.create(
        DatasetCreate(
            name="top-secret", level=1, url="url", facility_name="SECRET-LAB"
        ),
        user=admin_user,
    )

    read_model = dataset_service.to_read_model(dataset)
    assert read_model.effective_access_level == AccessLevel.EMBARGOED


def test_access_inheritance_global_default(
    dataset_service: DatasetService, admin_user: AuthenticatedUser
):
    # Setup: Global Dataset -> Inherit (RESTRICTED default)
    dataset = dataset_service.create(
        DatasetCreate(name="global-data", level=1, url="url"), user=admin_user
    )

    read_model = dataset_service.to_read_model(dataset)
    assert read_model.effective_access_level == AccessLevel.RESTRICTED


def test_access_override_at_dataset_level(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    # Setup: Facility (RESTRICTED) -> Experiment (RESTRICTED) -> Dataset (EMBARGOED override)
    facility_service.create(FacilityCreate(name="DEV"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(id="S1", facility_name="DEV"), user=admin_user
    )
    dataset = dataset_service.create(
        DatasetCreate(
            name="override",
            level=1,
            url="url",
            experiment_id=experiment.id,
            facility_name="DEV",
            access_level=AccessLevel.EMBARGOED,
        ),
        user=admin_user,
    )

    read_model = dataset_service.to_read_model(dataset)
    assert read_model.access_level == AccessLevel.EMBARGOED
    assert read_model.effective_access_level == AccessLevel.EMBARGOED


def test_experiment_inherits_from_facility(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    admin_user: AuthenticatedUser,
):
    # Setup: Facility (PUBLIC) -> Experiment (Inherit)
    facility_service.create(
        FacilityCreate(name="OPEN-DEV", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="S2", facility_name="OPEN-DEV"), user=admin_user
    )

    read_model = experiment_service.to_read_model(experiment)
    assert read_model.effective_access_level == AccessLevel.PUBLIC


@pytest.mark.parametrize(
    "experiment_policy",
    [
        {},
        {"access_level": AccessLevel.PUBLIC},
        {"access_level": AccessLevel.RESTRICTED},
        {
            "access_level": AccessLevel.RESTRICTED,
            "read_roles": ["mast-write"],
        },
        {"access_level": AccessLevel.RESTRICTED, "read_roles": []},
        {
            "access_level": AccessLevel.RESTRICTED,
            "allowed_idps": ["https://idp-a.example.com"],
        },
    ],
)
@pytest.mark.usefixtures("two_idp_config")
def test_resolve_policy_agrees_with_get_effective_policy(
    session: Session, admin_user: AuthenticatedUser, experiment_policy: dict
) -> None:
    """The tuple form must decide exactly what the instance form decides.

    ``resolve_policy`` restates the inheritance rule over a tuple so an
    aggregate can resolve a policy without loading the row. Restating a rule is
    how two rules appear, so this pins them together: each field must still fall
    back independently.
    """
    FacilityService(session).create(
        FacilityCreate(
            name="EQUIV",
            type="Tokamak",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["facility_scope"],
            allowed_idps=["https://idp-b.example.com"],
        ),
        admin_user,
    )
    facility = session.exec(select(Facility).where(Facility.name == "equiv")).one()
    experiment = ExperimentService(session).create(
        ExperimentCreate(id="1", facility_name="EQUIV", **experiment_policy), admin_user
    )

    assert resolve_policy(
        experiment.access_level,
        experiment.read_roles,
        experiment.write_roles,
        experiment.allowed_idps,
        get_effective_policy(facility, session),
    ) == get_effective_policy(experiment, session)


def test_get_effective_policies_resolves_each_record_from_its_own_parents(
    session: Session, admin_user: AuthenticatedUser
) -> None:
    """A batch must give each record the policy it would get on its own.

    Both facilities have an experiment "1", so an experiment found by id alone would hand one
    facility's datasets the other's policy. The first dataset takes its
    access_level from its experiment and its read_roles from its facility.
    """
    for name, embargoed_experiment in (("A", True), ("B", False)):
        FacilityService(session).create(
            FacilityCreate(
                name=name,
                type="Tokamak",
                access_level=AccessLevel.RESTRICTED,
                read_roles=[f"{name}:read"],
            ),
            admin_user,
        )
        ExperimentService(session).create(
            ExperimentCreate(
                id="1",
                facility_name=name,
                access_level=AccessLevel.EMBARGOED if embargoed_experiment else None,
            ),
            admin_user,
        )
    datasets = [
        DatasetService(session).create(
            DatasetCreate(
                name="d", level=1, facility_name=facility, experiment_id=experiment
            ),
            admin_user,
        )
        for facility, experiment in (("A", "1"), ("B", "1"), ("A", None))
    ]

    policies = get_effective_policies(datasets, session)

    assert [(p.access_level, p.read_roles) for p in policies] == [
        (AccessLevel.EMBARGOED, ["A:read"]),
        (AccessLevel.RESTRICTED, ["B:read"]),
        (AccessLevel.RESTRICTED, ["A:read"]),
    ]
