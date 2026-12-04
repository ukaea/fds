import pytest
from sqlmodel import Session, select

from fds.auth.access_control import (
    check_read,
    check_read_with_policy,
    get_effective_policy,
)
from fds.core.context import ReadTier, drain_restricted_access, request_context
from fds.models.activity import ActivityCreate, ActivityType
from fds.models.collection import Collection, CollectionCreate
from fds.models.dataset import Dataset, DatasetCreate
from fds.models.experiment import Experiment, ExperimentCreate
from fds.models.facility import Facility, FacilityCreate
from fds.models.identity import ANONYMOUS_USER, AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.services.activity_service import ActivityService
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.exceptions import ForbiddenError
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.visibility import Listed, readable_only

TEAM = AuthenticatedUser(id="member", roles=("dev_team",))
PUBLIC = AccessLevel.PUBLIC
RESTRICTED = AccessLevel.RESTRICTED

# Public, public, team-only, team-only, public, public: the team-only pair sits
# where a page boundary falls when paging by two.
LEVELS = [PUBLIC, PUBLIC, RESTRICTED, RESTRICTED, PUBLIC, PUBLIC]


def _setup(session: Session, admin: AuthenticatedUser) -> None:
    FacilityService(session).create(
        FacilityCreate(name="DEV", type="Tokamak", access_level=PUBLIC), user=admin
    )
    ExperimentService(session).create(
        ExperimentCreate(id="1", facility_name="DEV", access_level=PUBLIC), user=admin
    )


def _policy(level: AccessLevel) -> dict:
    if level is RESTRICTED:
        return {"access_level": RESTRICTED, "read_roles": ["dev_team"]}
    return {"access_level": level}


def _make_datasets(
    session: Session, admin: AuthenticatedUser, experiment_id: str | None = None
) -> list[int]:
    ids = []
    for i, level in enumerate(LEVELS):
        dataset = DatasetService(session).create(
            DatasetCreate(
                name=f"ds{i}",
                facility_name="DEV",
                experiment_id=experiment_id,
                **_policy(level),
            ),
            user=admin,
        )
        assert dataset.id is not None
        ids.append(dataset.id)
    return ids


def _make_collections(session: Session, admin: AuthenticatedUser) -> list[int]:
    ids = []
    for i, level in enumerate(LEVELS):
        collection = CollectionService(session).create(
            CollectionCreate(name=f"col{i}", facility_name="DEV", **_policy(level)),
            user=admin,
        )
        assert collection.id is not None
        ids.append(collection.id)
    return ids


def _ids(rows) -> list[int]:
    return [row.id for row in rows]


def _public(ids: list[int]) -> list[int]:
    return [i for i, level in zip(ids, LEVELS, strict=True) if level is PUBLIC]


def test_facility_datasets_page_over_readable_rows(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_datasets(session, admin_user)
    service = DatasetService(session)

    pages = [
        _ids(
            service.get_datasets_for_facility(
                "DEV", ANONYMOUS_USER, offset=offset, limit=2
            )
        )
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_experiment_datasets_page_over_readable_rows(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_datasets(session, admin_user, experiment_id="1")
    service = DatasetService(session)

    pages = [
        _ids(
            service.get_datasets_for_experiment(
                "1", "DEV", ANONYMOUS_USER, offset=offset, limit=2
            )
        )
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_global_datasets_page_over_readable_rows(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_datasets(session, admin_user)
    service = DatasetService(session)

    pages = [
        _ids(service.get_multi(ANONYMOUS_USER, offset=offset, limit=2))
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_facility_collections_page_over_readable_rows(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_collections(session, admin_user)
    service = CollectionService(session)

    pages = [
        _ids(
            service.get_collections_for_facility(
                "DEV", ANONYMOUS_USER, offset=offset, limit=2
            )
        )
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_collection_members_page_over_readable_rows(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_datasets(session, admin_user)
    service = CollectionService(session)
    parent = service.create(
        CollectionCreate(name="parent", access_level=PUBLIC), user=admin_user
    )
    assert parent.id is not None
    for dataset_id in ids:
        service.add_dataset(parent.id, dataset_id, admin_user)

    pages = [
        _ids(
            service.get_member_datasets(
                parent.id, ANONYMOUS_USER, offset=offset, limit=2
            )
        )
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_child_collections_page_over_readable_rows(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_collections(session, admin_user)
    service = CollectionService(session)
    parent = service.create(
        CollectionCreate(name="parent", access_level=PUBLIC), user=admin_user
    )
    assert parent.id is not None
    for child_id in ids:
        service.add_child_collection(parent.id, child_id, admin_user)

    pages = [
        _ids(
            service.get_child_collections(
                parent.id, ANONYMOUS_USER, offset=offset, limit=2
            )
        )
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_facilities_page_over_readable_rows(session: Session, admin_user):
    service = FacilityService(session)
    ids = []
    for i, level in enumerate(LEVELS):
        facility = service.create(
            FacilityCreate(name=f"dev{i}", type="Tokamak", **_policy(level)),
            user=admin_user,
        )
        ids.append(facility.id)

    pages = [
        _ids(service.get_multi(user=ANONYMOUS_USER, offset=offset, limit=2))
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_activity_inputs_page_over_readable_rows(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_datasets(session, admin_user)
    service = ActivityService(session)
    activity = service.create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS), user=admin_user
    )
    activity_id = activity.id
    assert activity_id is not None
    for dataset_id in ids:
        service.add_input(
            activity_id=activity_id, dataset_id=dataset_id, user=admin_user
        )
    # A public output, so that an anonymous caller may read the Activity at all.
    DatasetService(session).create(
        DatasetCreate(name="output", facility_name="DEV", activity_id=activity_id),
        user=admin_user,
    )

    pages = [
        _ids(service.get_inputs(activity_id, ANONYMOUS_USER, offset=offset, limit=2))
        for offset in (0, 2, 4)
    ]

    public = _public(ids)
    assert pages == [public[:2], public[2:], []]


def test_inherited_policy_decides_visibility(session: Session, admin_user):
    _setup(session, admin_user)
    ExperimentService(session).create(
        ExperimentCreate(
            id="2",
            facility_name="DEV",
            access_level=RESTRICTED,
            read_roles=["dev_team"],
        ),
        user=admin_user,
    )
    service = DatasetService(session)
    open_ds = service.create(
        DatasetCreate(name="open", facility_name="DEV", experiment_id="1"),
        user=admin_user,
    )
    closed_ds = service.create(
        DatasetCreate(name="closed", facility_name="DEV", experiment_id="2"),
        user=admin_user,
    )

    anonymous = [d.id for d in service.get_datasets_for_facility("DEV", ANONYMOUS_USER)]
    team = [d.id for d in service.get_datasets_for_facility("DEV", TEAM)]

    assert anonymous == [open_ds.id]
    assert team == [open_ds.id, closed_ds.id]


def test_global_admin_reads_every_record(session: Session, admin_user):
    _setup(session, admin_user)
    ids = _make_datasets(session, admin_user)
    service = DatasetService(session)

    listed = [d.id for d in service.get_datasets_for_facility("DEV", admin_user)]
    team_only = service.get(ids[2])
    assert team_only is not None
    check_read(team_only, session, admin_user)

    assert listed == ids


IDP_A = "https://idp-a.example.com"
IDP_B = "https://idp-b.example.com"


@pytest.mark.usefixtures("two_idp_config")
@pytest.mark.parametrize(
    "user",
    [
        ANONYMOUS_USER,
        AuthenticatedUser(id="a", roles=("a:read",), issuer=IDP_A),
        AuthenticatedUser(id="b", issuer=IDP_B),
        AuthenticatedUser(id="d-reader", roles=("d-read",), issuer=IDP_A),
        AuthenticatedUser(id="d-admin", roles=("d-write",), issuer=IDP_A),
        AuthenticatedUser(id="admin", roles=("fds-admin",)),
    ],
    ids=["anonymous", "a-reader", "idp-b", "d-reader", "d-admin", "admin"],
)
def test_readable_only_filters_as_check_read_does(
    session: Session, admin_user: AuthenticatedUser, user: AuthenticatedUser
):
    """Resolving a list's policies together must keep and audit exactly the
    records a ``check_read`` on each would."""
    facilities = FacilityService(session)
    facilities.create(
        FacilityCreate(name="A", access_level=RESTRICTED, read_roles=["a:read"]),
        admin_user,
    )
    facilities.create(
        FacilityCreate(name="B", access_level=RESTRICTED, allowed_idps=[IDP_B]),
        admin_user,
    )
    facilities.create(FacilityCreate(name="C", access_level=PUBLIC), admin_user)
    facilities.create(FacilityCreate(name="D"), admin_user)
    experiments = ExperimentService(session)
    for experiment in (
        ExperimentCreate(id="1", facility_name="A"),
        ExperimentCreate(id="2", facility_name="A", access_level=PUBLIC),
        ExperimentCreate(
            id="1", facility_name="B", access_level=RESTRICTED, read_roles=[]
        ),
        ExperimentCreate(
            id="1", facility_name="C", access_level=RESTRICTED, read_roles=["c"]
        ),
        ExperimentCreate(id="1", facility_name="D", access_level=AccessLevel.EMBARGOED),
        ExperimentCreate(id="2", facility_name="D"),
    ):
        experiments.create(experiment, admin_user)
    datasets = DatasetService(session)
    for dataset in (
        DatasetCreate(name="a1", facility_name="A", experiment_id="1"),
        DatasetCreate(name="a2", facility_name="A", experiment_id="2"),
        # Level from itself, roles from its facility past an experiment that sets none.
        DatasetCreate(
            name="a2-restricted",
            facility_name="A",
            experiment_id="2",
            access_level=RESTRICTED,
        ),
        DatasetCreate(name="b1", facility_name="B", experiment_id="1"),
        DatasetCreate(name="c1", facility_name="C", experiment_id="1"),
        DatasetCreate(name="d1", facility_name="D", experiment_id="1"),
        DatasetCreate(name="d2", facility_name="D", experiment_id="2"),
        DatasetCreate(name="d", facility_name="D"),
        DatasetCreate(name="global"),
    ):
        datasets.create(dataset, admin_user)
    collections = CollectionService(session)
    collections.create(
        CollectionCreate(name="on-experiment", facility_name="A", experiment_id="1"),
        admin_user,
    )
    collections.create(
        CollectionCreate(name="on-facility", facility_name="D"), admin_user
    )
    records: list[Listed] = [
        *session.exec(select(Facility)).all(),
        *session.exec(select(Experiment)).all(),
        *session.exec(select(Dataset)).all(),
        *session.exec(select(Collection)).all(),
    ]

    with request_context():
        expected = []
        for record in records:
            try:
                check_read_with_policy(
                    record, get_effective_policy(record, session), user, ReadTier.LISTED
                )
            except ForbiddenError:
                continue
            expected.append(record)
        expected_audit = drain_restricted_access()

        assert readable_only(session, records, user) == expected
        assert drain_restricted_access() == expected_audit
