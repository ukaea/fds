import pytest
from sqlmodel import Session

from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import ScientificProperty
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from tests.conftest import request_line


@pytest.fixture
def catalogue(session: Session, admin_user: AuthenticatedUser):
    """One dataset at each access level, on the same experiment."""
    FacilityService(session).create(
        FacilityCreate(name="mast", access_level=AccessLevel.PUBLIC), admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="30420", facility_name="mast", access_level=AccessLevel.PUBLIC
        ),
        admin_user,
    )
    service = DatasetService(session)
    public = service.create(
        DatasetCreate(
            name="ip",
            experiment_id="30420",
            facility_name="mast",
            access_level=AccessLevel.PUBLIC,
        ),
        admin_user,
    )
    restricted = service.create(
        DatasetCreate(
            name="thomson",
            experiment_id="30420",
            facility_name="mast",
            access_level=AccessLevel.RESTRICTED,
        ),
        admin_user,
    )
    embargoed = service.create(
        DatasetCreate(
            name="mag",
            experiment_id="30420",
            facility_name="mast",
            access_level=AccessLevel.EMBARGOED,
        ),
        admin_user,
    )
    return public, restricted, embargoed


class TestListedTier:
    def test_restricted_dataset_is_recorded_from_a_list(
        self, test_client, admin_user_token, catalogue, log_lines
    ):
        _, restricted, _ = catalogue

        response = test_client.get("/v1/datasets?limit=100", headers=admin_user_token)
        assert response.status_code == 200

        line = request_line(log_lines())
        assert line["restricted_listed"] == {"dataset": [restricted.id]}

    def test_public_and_embargoed_are_not_recorded(
        self, test_client, admin_user_token, catalogue, log_lines
    ):
        """Embargoed metadata is discoverable by everyone, so reading it needs
        no permission. Only RESTRICTED hides metadata."""
        public, _, embargoed = catalogue

        test_client.get("/v1/datasets?limit=100", headers=admin_user_token)

        recorded = request_line(log_lines())["restricted_listed"]["dataset"]
        assert public.id not in recorded
        assert embargoed.id not in recorded

    @pytest.mark.usefixtures("catalogue")
    def test_returned_counts_what_was_served(
        self, test_client, admin_user_token, log_lines
    ):
        """The only signal that would show an unbounded `limit` being abused."""
        test_client.get("/v1/datasets?limit=100", headers=admin_user_token)

        assert request_line(log_lines())["returned"] == 3


class TestReadTier:
    def test_single_read_lands_in_the_read_tier(
        self, test_client, admin_user_token, catalogue, log_lines
    ):
        _, restricted, _ = catalogue

        response = test_client.get(
            f"/v1/datasets/{restricted.id}", headers=admin_user_token
        )
        assert response.status_code == 200

        line = request_line(log_lines())
        assert line["restricted_read"] == {"dataset": [restricted.id]}
        assert "restricted_listed" not in line


class TestExperiments:
    """An experiment's identity is its facility and number, not a single integer."""

    @pytest.fixture(autouse=True)
    def experiments(self, session: Session, admin_user: AuthenticatedUser):
        FacilityService(session).create(
            FacilityCreate(name="mast", access_level=AccessLevel.PUBLIC), admin_user
        )
        service = ExperimentService(session)
        for experiment_id, level in (
            ("30420", AccessLevel.PUBLIC),
            ("30421", AccessLevel.RESTRICTED),
        ):
            service.create(
                ExperimentCreate(
                    id=experiment_id, facility_name="mast", access_level=level
                ),
                admin_user,
            )

    def test_single_read_is_recorded(self, test_client, admin_user_token, log_lines):
        response = test_client.get(
            "/v1/facilities/mast/experiments/30421", headers=admin_user_token
        )
        assert response.status_code == 200

        assert request_line(log_lines())["restricted_read"] == {
            "experiment": ["mast/30421"]
        }

    def test_listing_is_recorded(self, test_client, admin_user_token, log_lines):
        response = test_client.get(
            "/v1/facilities/mast/experiments", headers=admin_user_token
        )
        assert response.status_code == 200

        line = request_line(log_lines())
        assert line["restricted_listed"] == {"experiment": ["mast/30421"]}

    def test_property_summary_counts_the_restricted_experiments(
        self, test_client, admin_user_token, log_lines
    ):
        response = test_client.get(
            "/v1/facilities/mast/experiments/properties", headers=admin_user_token
        )
        assert response.status_code == 200

        line = request_line(log_lines())
        assert line["restricted_summarised"] == {"experiment": 1}
        assert "restricted_listed" not in line

    def test_property_summary_counts_nothing_the_caller_may_not_read(
        self, test_client, log_lines
    ):
        response = test_client.get("/v1/facilities/mast/experiments/properties")
        assert response.status_code == 200

        assert "restricted_summarised" not in request_line(log_lines())


class TestExperimentPropertyFilter:
    """A dataset listing filtered on its experiments' metadata shows which experiments matched."""

    @pytest.fixture(autouse=True)
    def dataset(self, session: Session, admin_user: AuthenticatedUser):
        FacilityService(session).create(
            FacilityCreate(name="mast", access_level=AccessLevel.PUBLIC), admin_user
        )
        ExperimentService(session).create(
            ExperimentCreate(
                id="30421",
                facility_name="mast",
                access_level=AccessLevel.RESTRICTED,
                scientific_metadata=[ScientificProperty(name="elm", value=True)],
            ),
            admin_user,
        )
        DatasetService(session).create(
            DatasetCreate(
                name="ip",
                experiment_id="30421",
                facility_name="mast",
                access_level=AccessLevel.PUBLIC,
            ),
            admin_user,
        )

    def test_restricted_experiment_that_matched_is_recorded(
        self, test_client, admin_user_token, log_lines
    ):
        response = test_client.get(
            "/v1/datasets?experiment_property=elm", headers=admin_user_token
        )
        assert response.status_code == 200
        assert len(response.json()) == 1

        line = request_line(log_lines())
        assert line["restricted_listed"] == {"experiment": ["mast/30421"]}


class TestNothingToRecord:
    def test_public_only_request_carries_no_arrays(
        self, test_client, catalogue, log_lines
    ):
        public, _, _ = catalogue

        response = test_client.get(f"/v1/datasets/{public.id}")
        assert response.status_code == 200

        line = request_line(log_lines())
        assert "restricted_read" not in line
        assert "restricted_listed" not in line
