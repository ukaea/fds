import pytest
from sqlmodel import Session

from fds.core.audit import ACTIONS
from fds.core.context import request_context, set_actor
from fds.models.collection import CollectionCreate
from fds.models.dataset import DatasetCreate, DatasetUpdate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import Facility, FacilityCreate, FacilityUpdate
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService


def audit_lines(lines: list[dict], action: str | None = None) -> list[dict]:
    found = [line for line in lines if line.get("logger") == "fds.audit"]
    if action is not None:
        found = [line for line in found if line["event"] == action]
    return found


@pytest.fixture
def seeded(session: Session, admin_user: AuthenticatedUser):
    """A facility and an experiment to hang datasets and collections off."""
    facility = FacilityService(session).create(FacilityCreate(name="mast"), admin_user)
    experiment = ExperimentService(session).create(
        ExperimentCreate(id="30420", facility_name="mast"), admin_user
    )
    return facility, experiment


class TestMutationsAreRecorded:
    def test_create_names_the_resource(self, session, admin_user, log_lines):
        facility = FacilityService(session).create(
            FacilityCreate(name="mast"), admin_user
        )

        (line,) = audit_lines(log_lines(), "facility.insert")
        assert line["resource_type"] == "facility"
        assert line["operation"] == "insert"
        assert line["name"] == "mast"
        # The row's own id, not a literal: the tests share one database and
        # sequences are not rewound between them.
        assert line["id"] == facility.id

    def test_delete_is_recorded(self, session, admin_user, log_lines):
        service = FacilityService(session)
        facility = service.create(FacilityCreate(name="mast"), admin_user)
        log_lines()

        service.delete(facility.name, admin_user)

        (line,) = audit_lines(log_lines(), "facility.delete")
        assert line["name"] == "mast"

    def test_experiment_and_dataset_creates_are_recorded(
        self, session, admin_user, seeded, log_lines
    ):
        DatasetService(session).create(
            DatasetCreate(name="ip", experiment_id="30420", facility_name="mast"),
            admin_user,
        )

        actions = {line["event"] for line in audit_lines(log_lines())}
        assert "dataset.insert" in actions

    def test_link_table_write_is_named_for_its_operation(
        self, session, admin_user, seeded, log_lines
    ):
        """add_dataset writes a join row, not a Collection row."""
        dataset = DatasetService(session).create(
            DatasetCreate(name="ip", experiment_id="30420", facility_name="mast"),
            admin_user,
        )
        collection = CollectionService(session).create(
            CollectionCreate(name="cal", experiment_id="30420", facility_name="mast"),
            admin_user,
        )
        log_lines()
        assert collection.id is not None and dataset.id is not None

        CollectionService(session).add_dataset(collection.id, dataset.id, admin_user)

        assert audit_lines(log_lines(), "collection.add_dataset")

    @pytest.mark.parametrize(
        ("table", "action"),
        [
            ("activityinput", "activity.remove_input"),
            ("activityinstrument", "activity.remove_instrument"),
            ("activityagent", "activity.remove_agent"),
            ("activitydelegation", "activity.remove_delegation"),
        ],
    )
    def test_activity_link_deletes_are_named_for_their_operation(
        self, table: str, action: str
    ):
        assert ACTIONS[(table, "delete")] == action


class TestPolicyChanges:
    def test_before_and_after_are_both_recorded(self, session, admin_user, log_lines):
        """The gotcha: History.deleted is empty if the row was never loaded.

        Assigning to an expired instance records the new value and no old one,
        which produces a plausible-looking audit line that has quietly lost the
        thing it exists to record. The service path loads via get() first, so
        this passes; it fails silently if that ever changes.
        """
        service = FacilityService(session)
        facility = service.create(
            FacilityCreate(name="mast", access_level=AccessLevel.EMBARGOED), admin_user
        )
        log_lines()

        service.update(
            facility_name=facility.name,
            obj_in=FacilityUpdate(access_level=AccessLevel.PUBLIC),
            user=admin_user,
        )

        (line,) = audit_lines(log_lines(), "facility.update")
        assert line["access_level_before"] == "embargoed"
        assert line["access_level_after"] == "public"
        assert "access_level" in line["changed_fields"]

    def test_non_policy_fields_contribute_names_only(
        self, session, admin_user, log_lines
    ):
        """Free text must not reach the log, only the fact that it changed."""
        service = FacilityService(session)
        facility = service.create(FacilityCreate(name="mast"), admin_user)
        log_lines()

        service.update(
            facility_name=facility.name,
            obj_in=FacilityUpdate(description="a very long description"),
            user=admin_user,
        )

        (line,) = audit_lines(log_lines(), "facility.update")
        assert "description" in line["changed_fields"]
        assert "a very long description" not in str(line)


class TestRenames:
    def test_old_and_new_name_are_both_recorded(self, session, admin_user, log_lines):
        service = DatasetService(session)
        dataset = service.create(DatasetCreate(name="ip"), admin_user)
        assert dataset.id is not None
        log_lines()

        service.update(
            id=dataset.id, obj_in=DatasetUpdate(name="plasma_current"), user=admin_user
        )

        (line,) = audit_lines(log_lines(), "dataset.update")
        assert line["name_before"] == "ip"
        assert line["name_after"] == "plasma_current"
        assert "name" in line["changed_fields"]


class TestTransactionBoundaries:
    def test_rollback_emits_nothing(self, session, log_lines):
        session.add(Facility(name="never-committed"))
        session.flush()
        session.rollback()

        assert audit_lines(log_lines()) == []

    def test_write_outside_a_request_still_audits(self, session, admin_user, log_lines):
        """The demo script and any future CLI go through the same listener."""
        FacilityService(session).create(FacilityCreate(name="mast"), admin_user)

        (line,) = audit_lines(log_lines(), "facility.insert")
        assert line["actor_id"] is None


class TestActor:
    def test_actor_is_named_when_there_is_a_request(
        self, session, admin_user, log_lines
    ):
        user = AuthenticatedUser(id="hashed-subject", roles=("fds-admin",))
        with request_context():
            set_actor(user)
            FacilityService(session).create(FacilityCreate(name="mast"), admin_user)

            (line,) = audit_lines(log_lines(), "facility.insert")
            assert line["actor_id"] == "hashed-subject"
