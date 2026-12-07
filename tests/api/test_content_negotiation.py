from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.api.negotiation import Answer
from fds.main import app
from fds.models.collection import CollectionCreate
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import Facility, FacilityCreate
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from tests.conftest import resource


def test_content_negotiation_facility(test_client: TestClient, session: Session):
    """
    Test that the facility endpoint respects the Accept header.
    """
    # Setup
    facility = Facility(
        name="test-facility-negotiation",
        title="Negotiation Test Facility",
        description="A facility for testing content negotiation",
        publisher="Test Publisher",
        access_level=AccessLevel.PUBLIC,
    )
    session.add(facility)
    session.commit()

    # 1. Default (JSON)
    response = test_client.get(f"/v1/facilities/{facility.name}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    data = response.json()
    assert "name" in data
    assert "@type" not in data

    # 2. JSON-LD
    response = test_client.get(
        f"/v1/facilities/{facility.name}", headers={"Accept": "application/ld+json"}
    )
    assert response.status_code == 200
    assert "application/ld+json" in response.headers["content-type"]
    data = resource(response.json())
    assert "@type" in data
    assert data["@type"] == "dcat:Catalog"
    assert data["title"] == "Negotiation Test Facility"


def test_creator_in_facility_jsonld(test_client: TestClient, session: Session):
    facility = Facility(
        name="test-facility-creator",
        title="Creator Test Facility",
        publisher="UKAEA",
        creator="Dr. A. Example",
        access_level=AccessLevel.PUBLIC,
    )
    session.add(facility)
    session.commit()

    response = test_client.get(
        f"/v1/facilities/{facility.name}", headers={"Accept": "application/ld+json"}
    )
    assert response.status_code == 200
    document = response.json()
    data = resource(document)
    assert data["creator"] == "Dr. A. Example"
    assert document["@context"]["creator"] == "dct:creator"


def test_content_negotiation_experiment(test_client: TestClient, session: Session):
    admin = AuthenticatedUser(id="admin", roles=("fds-admin",))
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin
    )
    experiment = ExperimentService(session).create(
        ExperimentCreate(
            id="30420",
            facility_name="MAST",
            started_at=datetime(2024, 3, 15, 14, 32, tzinfo=UTC),
            ended_at=datetime(2024, 3, 15, 14, 37, tzinfo=UTC),
            creator="J. Smith",
            publisher="UKAEA",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin,
    )
    session.commit()

    response = test_client.get(
        f"/v1/facilities/MAST/experiments/{experiment.id}",
        headers={"Accept": "application/ld+json"},
    )
    assert response.status_code == 200
    assert "application/ld+json" in response.headers["content-type"]
    data = resource(response.json())
    # An Experiment is a grouping with no store of its own, so it is a catalog.
    assert data["@type"] == "dcat:Catalog"
    assert data["identifier"] == "30420"
    assert data["creator"] == "J. Smith"
    assert data["publisher"] == "UKAEA"
    # Closed period: both ends known.
    cov = data["dct:temporal"]
    assert cov["@type"] == "dct:PeriodOfTime"
    assert cov["startDate"].startswith("2024-03-15T14:32:00")
    assert cov["endDate"].startswith("2024-03-15T14:37:00")


def test_content_negotiation_experiment_open_period(
    test_client: TestClient, session: Session
):
    """An experiment with only a start time maps to an open PeriodOfTime (no endDate)."""
    admin = AuthenticatedUser(id="admin", roles=("fds-admin",))
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak"), user=admin
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="30421",
            facility_name="MAST",
            started_at=datetime(2024, 3, 15, 14, 32, tzinfo=UTC),
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin,
    )
    session.commit()

    response = test_client.get(
        "/v1/facilities/MAST/experiments/30421",
        headers={"Accept": "application/ld+json"},
    )
    assert response.status_code == 200
    cov = resource(response.json())["dct:temporal"]
    assert cov["@type"] == "dct:PeriodOfTime"
    assert cov["startDate"].startswith("2024-03-15T14:32:00")
    assert "endDate" not in cov


def test_content_negotiation_dataset(test_client: TestClient, session: Session):
    """
    Test that the dataset endpoint (by ID) respects the Accept header.
    """
    # Setup
    admin = AuthenticatedUser(id="admin", roles=("fds-admin",))
    dataset = DatasetService(session).create(
        DatasetCreate(
            name="test-dataset-negotiation",
            title="Negotiation Test Dataset",
            description="A dataset for testing content negotiation",
            publisher="Test Publisher",
            access_level=AccessLevel.PUBLIC,
            level=0,
            url="s3://test-bucket/data",
        ),
        user=admin,
    )

    # 1. Default (JSON) — by ID
    response = test_client.get(f"/v1/datasets/{dataset.id}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    data = response.json()
    assert "name" in data
    assert "@type" not in data

    # 2. JSON-LD — by ID
    response = test_client.get(
        f"/v1/datasets/{dataset.id}", headers={"Accept": "application/ld+json"}
    )
    assert response.status_code == 200
    assert "application/ld+json" in response.headers["content-type"]
    data = resource(response.json())
    assert "@type" in data
    assert data["@type"] == "dcat:Dataset"
    assert data["title"] == "Negotiation Test Dataset"


@pytest.mark.parametrize(
    ("accept", "jsonld"),
    [
        (None, False),
        ("*/*", False),
        ("text/html,application/xhtml+xml,*/*;q=0.8", False),
        ("application/*", False),
        ("application/json", False),
        ("application/ld+json", True),
        ('application/ld+json;profile="http://www.w3.org/ns/json-ld#compacted"', True),
        ("application/ld+json, application/json", True),
        ("application/ld+json, */*;q=0.1", True),
        ("application/ld+json, application/json;q=0.9", True),
        ("application/json, application/ld+json;q=0.5", False),
        ("application/ld+json;q=0", False),
        ("application/ld+json;q=0, */*", False),
        ("application/ld+json;q=high", False),
    ],
)
def test_prefers_jsonld(accept: str | None, jsonld: bool):
    assert Answer.prefers_jsonld(accept) is jsonld


@pytest.fixture
def negotiated(session: Session, admin_user: AuthenticatedUser) -> dict[str, int]:
    """A public facility and experiment, a dataset on the experiment, and a collection at each
    level, for the routes that answer in JSON or JSON-LD. Returns the dataset's
    and the global collection's ids."""
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak", access_level=AccessLevel.PUBLIC),
        admin_user,
    )
    ExperimentService(session).create(
        ExperimentCreate(id="30421", facility_name="MAST"), admin_user
    )
    dataset = DatasetService(session).create(
        DatasetCreate(
            name="efit",
            facility_name="MAST",
            experiment_id="30421",
            url="s3://mast/30421/efit",
            access_level=AccessLevel.PUBLIC,
        ),
        admin_user,
    )
    collections = CollectionService(session)
    campaign = collections.create(
        CollectionCreate(name="campaign", access_level=AccessLevel.PUBLIC), admin_user
    )
    collections.create(CollectionCreate(name="coils", facility_name="MAST"), admin_user)
    collections.create(
        CollectionCreate(name="jintrac", facility_name="MAST", experiment_id="30421"),
        admin_user,
    )
    session.commit()
    assert dataset.id is not None
    assert campaign.id is not None
    return {"dataset": dataset.id, "collection": campaign.id}


@pytest.mark.parametrize(
    "path",
    [
        "/v1/facilities/MAST",
        "/v1/facilities/MAST/experiments/30421",
        "/v1/datasets/{dataset}",
        "/v1/collections/{collection}",
        "/v1/collections",
        "/v1/facilities/MAST/collections",
        "/v1/facilities/MAST/experiments/30421/collections",
        "/v1/datasets",
        "/v1/facilities/MAST/datasets",
        "/v1/facilities/MAST/experiments/30421/datasets",
    ],
)
def test_negotiated_routes_answer_as_the_caller_prefers(
    test_client: TestClient, negotiated: dict[str, int], path: str
):
    url = path.format(**negotiated)

    plain = test_client.get(url)
    linked = test_client.get(url, headers={"Accept": "application/ld+json"})
    rather_json = test_client.get(
        url, headers={"Accept": "application/json, application/ld+json;q=0.5"}
    )

    assert plain.headers["content-type"] == "application/json"
    assert linked.headers["content-type"] == "application/ld+json"
    assert rather_json.headers["content-type"] == "application/json"
    assert plain.headers["vary"] == "Accept"
    assert linked.headers["vary"] == "Accept"


@pytest.mark.parametrize(
    "path",
    [
        "/v1/facilities/{facility_name}",
        "/v1/facilities/{facility_name}/experiments/{experiment_id}",
        "/v1/datasets/{id}",
        "/v1/collections/{id}",
        "/v1/collections",
        "/v1/facilities/{facility_name}/collections",
        "/v1/facilities/{facility_name}/experiments/{experiment_id}/collections",
        "/v1/datasets",
        "/v1/facilities/{facility_name}/datasets",
        "/v1/facilities/{facility_name}/experiments/{experiment_id}/datasets",
    ],
)
def test_openapi_offers_json_ld_on_negotiated_routes(path: str):
    answer = app.openapi()["paths"][path]["get"]["responses"]["200"]

    assert set(answer["content"]) == {"application/json", "application/ld+json"}


@pytest.mark.parametrize("path", ["/datasets/{id}", "/catalog", "/v1/catalog"])
def test_openapi_gives_json_ld_only_routes_as_json_ld(path: str):
    answer = app.openapi()["paths"][path]["get"]["responses"]["200"]

    assert set(answer["content"]) == {"application/ld+json"}
