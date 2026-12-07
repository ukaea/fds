from collections.abc import Generator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlmodel import Session

from fds.auth.security import get_token_claims
from fds.main import app
from fds.models.activity import (
    ActivityAgentInput,
    ActivityCreate,
    ActivityDelegationInput,
    ActivityType,
    AgentRole,
)
from fds.models.collection import CollectionCreate
from fds.models.dataset import (
    DatasetCreate,
    DatasetDerivationCreate,
    GeneratedDatasetCreate,
)
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.file_access import S3Credentials
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import ScientificProperty
from fds.models.source import SourceCreate, SourceKind
from fds.services.activity_service import ActivityService
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.source_service import SourceService
from tests.conftest import changes, request_line

# Routes that serve none of this catalogue's records. The federation routes
# answer with what other catalogues return to an anonymous request.
SERVES_NO_RECORDS = {
    "/health",
    "/v1/federation/members",
    "/v1/federation/datasets",
    "/v1/federation/facilities/{facility_name}/datasets",
    "/v1/federation/facilities/{facility_name}/experiments/{experiment_id}/datasets",
}

# Routes that answer with ids alone, so no word in the response shows what they
# served. A caller who may not read the Activity is refused them outright.
IDS_ONLY_PATHS = [
    "/v1/activities/{activity_id}/agents",
    "/v1/activities/{activity_id}/delegations",
]

READ_PATHS = [
    path
    for path, operations in app.openapi()["paths"].items()
    if "get" in operations
    and path not in SERVES_NO_RECORDS
    and path not in IDS_ONLY_PATHS
]

# Requesting storage credentials is a POST that saves nothing, so it is tested
# as a read below.
WRITE_ROUTES = [
    (method.upper(), path)
    for path, operations in app.openapi()["paths"].items()
    for method in operations
    if method in ("post", "put", "patch", "delete")
    and path != "/v1/file-access/credentials"
]


def filled(path: str, values: dict[str, str]) -> str:
    """``path`` with each parameter replaced by the value ``values`` gives for it,
    keyed with the segment before it, since ``{id}`` and ``{name}`` name a
    different record on each route."""
    segments = path.split("/")
    filled_segments = []
    for index, segment in enumerate(segments):
        if segment.startswith("{"):
            segment = values[f"{segments[index - 1]}/{segment}"]
        filled_segments.append(segment)
    return "/".join(filled_segments)


@pytest.fixture
def catalogue(session: Session, admin_user: AuthenticatedUser) -> dict[str, str]:
    """A restricted facility holding one of every kind of record, and the value of
    each route parameter that names one of them.

    Every record mentions the divertor and no URL does, so a response that
    contains "divertor" shows one of these records.
    """
    FacilityService(session).create(
        FacilityCreate(
            name="tokamak",
            title="Tokamak, divertor experiments",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["tokamak-read"],
        ),
        admin_user,
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="30420",
            facility_name="tokamak",
            scientific_metadata=[
                ScientificProperty(name="configuration", value="divertor")
            ],
        ),
        admin_user,
    )
    # A second experiment without the property, so the experiment summary lists it: a
    # property every experiment holds with one value narrows nothing and is left out.
    ExperimentService(session).create(
        ExperimentCreate(id="30421", facility_name="tokamak"), admin_user
    )
    sources = SourceService(session)
    thermal_model = sources.create(
        SourceCreate(
            name="divertor-thermal-model",
            kind=SourceKind.SOFTWARE,
            facility_name="tokamak",
        ),
        admin_user,
    )
    workflow = sources.create(
        SourceCreate(
            name="divertor-workflow", kind=SourceKind.SOFTWARE, facility_name="tokamak"
        ),
        admin_user,
    )
    camera = sources.create(
        SourceCreate(
            name="divertor-camera", kind=SourceKind.INSTRUMENT, facility_name="tokamak"
        ),
        admin_user,
    )
    temperature = DatasetService(session).create(
        DatasetCreate(
            name="divertor-temperature",
            facility_name="tokamak",
            experiment_id="30420",
            url="s3://divertor-study/temperature.nc",
            format="NetCDF-4",
        ),
        admin_user,
    )
    assert thermal_model.id is not None
    assert workflow.id is not None
    assert camera.id is not None
    assert temperature.id is not None
    activity = ActivityService(session).create(
        ActivityCreate(
            source_id=thermal_model.id,
            source_version="2.1",
            activity_type=ActivityType.ANALYSIS,
            parameters={"region": "divertor"},
            inputs=[temperature.id],
            instruments=[camera.id],
            agents=[
                ActivityAgentInput(source_id=workflow.id, role=AgentRole.ORCHESTRATOR)
            ],
            delegations=[
                ActivityDelegationInput(
                    subordinate_source=thermal_model.id, responsible_source=workflow.id
                )
            ],
            outputs=[
                GeneratedDatasetCreate(
                    name="divertor-heat-flux",
                    facility_name="tokamak",
                    experiment_id="30420",
                    url="s3://divertor-study/heat-flux.nc",
                    format="NetCDF-4",
                    derived_from=[
                        DatasetDerivationCreate(
                            source_dataset_id=temperature.id,
                            source_label="divertor-camera",
                        )
                    ],
                )
            ],
        ),
        admin_user,
    )
    (heat_flux,) = activity.datasets
    assert heat_flux.id is not None
    (derivation,) = heat_flux.derivations
    (distribution,) = heat_flux.distributions
    collections = CollectionService(session)
    analysis = collections.create(
        CollectionCreate(
            name="divertor-heat-flux-analysis",
            facility_name="tokamak",
            experiment_id="30420",
            activity_id=activity.id,
            scientific_metadata=[
                ScientificProperty(name="configuration", value="divertor")
            ],
            datasets=[temperature.id, heat_flux.id],
        ),
        admin_user,
    )
    calibration = collections.create(
        CollectionCreate(
            name="divertor-calibration", facility_name="tokamak", experiment_id="30420"
        ),
        admin_user,
    )
    assert analysis.id is not None
    assert calibration.id is not None
    collections.add_child_collection(analysis.id, calibration.id, admin_user)
    return {
        "facilities/{name}": "tokamak",
        "facilities/{facility_name}": "tokamak",
        "experiments/{experiment_id}": "30420",
        "properties/{name}": "configuration",
        "sources/{id}": str(thermal_model.id),
        "activities/{id}": str(activity.id),
        "activities/{activity_id}": str(activity.id),
        "datasets/{id}": str(heat_flux.id),
        "datasets/{dataset_id}": str(heat_flux.id),
        "collections/{id}": str(analysis.id),
        "collections/{collection_id}": str(analysis.id),
        "collections/{parent_id}": str(analysis.id),
        "collections/{child_id}": str(calibration.id),
        "inputs/{dataset_id}": str(temperature.id),
        "instruments/{source_id}": str(camera.id),
        "agents/{source_id}": str(workflow.id),
        "delegations/{subordinate_source_id}": str(thermal_model.id),
        "{subordinate_source_id}/{responsible_source_id}": str(workflow.id),
        "derivations/{derivation_id}": str(derivation.id),
        "distributions/{distribution_id}": str(distribution.id),
    }


@pytest.mark.parametrize("path", READ_PATHS)
def test_admin_reads_the_restricted_records_and_the_read_is_recorded(
    path, test_client, admin_user_token, catalogue, log_lines
):
    """Every route serves the catalogue to fds-admin, so the refusals below are
    refusals of something there to refuse."""
    response = test_client.get(filled(path, catalogue), headers=admin_user_token)

    assert response.status_code == 200
    assert "divertor" in response.text
    line = request_line(log_lines())
    assert (
        line.get("restricted_read")
        or line.get("restricted_listed")
        or line.get("restricted_summarised")
    )


@pytest.mark.parametrize("path", READ_PATHS)
def test_anonymous_caller_sees_no_restricted_record(path, test_client, catalogue):
    response = test_client.get(filled(path, catalogue))

    assert response.status_code in (200, 401, 403, 404)
    assert "divertor" not in response.text


@pytest.mark.parametrize("path", READ_PATHS)
def test_caller_without_a_role_sees_no_restricted_record(
    path, test_client, non_admin_user_token, catalogue
):
    response = test_client.get(filled(path, catalogue), headers=non_admin_user_token)

    assert response.status_code in (200, 401, 403, 404)
    assert "divertor" not in response.text


@pytest.mark.parametrize("path", IDS_ONLY_PATHS)
def test_admin_reads_the_ids_and_the_read_is_recorded(
    path, test_client, admin_user_token, catalogue, log_lines
):
    response = test_client.get(filled(path, catalogue), headers=admin_user_token)

    assert response.status_code == 200
    assert response.json()
    assert request_line(log_lines())["restricted_read"]


@pytest.mark.parametrize("path", IDS_ONLY_PATHS)
def test_anonymous_caller_is_refused_the_ids(path, test_client, catalogue):
    response = test_client.get(filled(path, catalogue))

    assert response.status_code in (401, 403, 404)


@pytest.mark.parametrize("path", IDS_ONLY_PATHS)
def test_caller_without_a_role_is_refused_the_ids(
    path, test_client, non_admin_user_token, catalogue
):
    response = test_client.get(filled(path, catalogue), headers=non_admin_user_token)

    assert response.status_code in (401, 403, 404)


@pytest.fixture
def storage(mock_credential_provider):
    """A store that issues credentials for both of the catalogue's data files,
    whoever FDS asks for them."""
    credentials = S3Credentials(
        access_key_id="key",
        secret_access_key="secret",
        session_token="token",
        expiration=datetime(2099, 1, 1, tzinfo=UTC),
    )
    mock_credential_provider.generate_credentials.return_value = {
        "s3://divertor-study/temperature.nc": credentials,
        "s3://divertor-study/heat-flux.nc": credentials,
    }


def test_admin_is_issued_credentials_for_the_restricted_data(
    test_client, admin_user_token, catalogue, storage
):
    response = test_client.post(
        "/v1/file-access/credentials",
        json={"facility_name": "tokamak", "experiment_id": "30420"},
        headers=admin_user_token,
    )

    assert response.status_code == 200
    assert "divertor" in response.text


def test_anonymous_caller_is_issued_no_credentials(test_client, catalogue, storage):
    response = test_client.post(
        "/v1/file-access/credentials",
        json={"facility_name": "tokamak", "experiment_id": "30420"},
    )

    assert response.status_code in (200, 401, 403, 404)
    assert "divertor" not in response.text


def test_caller_without_a_role_is_issued_no_credentials(
    test_client, non_admin_user_token, catalogue, storage
):
    response = test_client.post(
        "/v1/file-access/credentials",
        json={"facility_name": "tokamak", "experiment_id": "30420"},
        headers=non_admin_user_token,
    )

    assert response.status_code in (200, 401, 403, 404)
    assert "divertor" not in response.text


@pytest.fixture
def write_requests(catalogue: dict[str, str]) -> dict[tuple[str, str], dict[str, Any]]:
    """The body or query a write route needs, for each route that needs one: a
    POST that creates a record, whose body says what to create and where, and a
    route that requires a query. Every other write route names its record in
    its path and is sent an empty body."""
    return {
        ("POST", "/v1/facilities/"): {"json": {"name": "stellarator"}},
        ("POST", "/v1/facilities/{facility_name}/sources"): {
            "json": {"name": "neutron-transport", "kind": "software"}
        },
        ("POST", "/v1/facilities/{facility_name}/experiments"): {
            "json": {"id": "30422"}
        },
        ("POST", "/v1/sources/"): {
            "json": {
                "name": "neutron-transport",
                "kind": "software",
                "facility_name": "tokamak",
            }
        },
        ("POST", "/v1/activities/"): {
            "json": {
                "source_id": int(catalogue["sources/{id}"]),
                "activity_type": "analysis",
            }
        },
        ("POST", "/v1/activities/{activity_id}/agents/{source_id}"): {
            "params": {"role": "orchestrator"}
        },
        ("POST", "/v1/datasets"): {
            "json": {
                "name": "neutron-yield",
                "facility_name": "tokamak",
                "experiment_id": "30420",
            }
        },
        ("POST", "/v1/facilities/{facility_name}/datasets"): {
            "json": {"name": "neutron-yield"}
        },
        (
            "POST",
            "/v1/facilities/{facility_name}/experiments/{experiment_id}/datasets",
        ): {"json": {"name": "neutron-yield"}},
        ("POST", "/v1/datasets/{dataset_id}/derivations"): {
            "json": {"source_label": "neutron-camera"}
        },
        ("POST", "/v1/datasets/{dataset_id}/distributions"): {
            "json": {"url": "s3://mirror/heat-flux.nc", "format": "NetCDF-4"}
        },
        ("POST", "/v1/collections"): {
            "json": {
                "name": "neutron-analysis",
                "facility_name": "tokamak",
                "experiment_id": "30420",
            }
        },
        ("POST", "/v1/facilities/{facility_name}/collections"): {
            "json": {"name": "neutron-analysis"}
        },
        (
            "POST",
            "/v1/facilities/{facility_name}/experiments/{experiment_id}/collections",
        ): {"json": {"name": "neutron-analysis"}},
    }


def test_write_requests_cover_each_route_that_needs_a_body_or_query(write_requests):
    operations = app.openapi()["paths"]
    creates = {
        (method, path)
        for method, path in WRITE_ROUTES
        if method == "POST" and "requestBody" in operations[path]["post"]
    }
    queries = {
        (method, path)
        for method, path in WRITE_ROUTES
        for parameter in operations[path][method.lower()].get("parameters", [])
        if parameter["in"] == "query" and parameter.get("required")
    }

    assert set(write_requests) == creates | queries


@pytest.fixture
def reader_token() -> Generator[dict[str, str], None, None]:
    """A caller holding ``tokamak-read``, who may read the catalogue but not
    change it."""
    claims = {
        "sub": "test-reader",
        "scp": "tokamak-read",
        "iss": "https://test-idp.com",
    }
    app.dependency_overrides[get_token_claims] = lambda: claims
    yield {"Authorization": "Bearer fake-reader-token"}
    app.dependency_overrides.pop(get_token_claims, None)


@pytest.mark.parametrize(("method", "path"), WRITE_ROUTES)
def test_anonymous_caller_writes_nothing(
    method, path, test_client, catalogue, write_requests, log_lines
):
    # Clear the lines logged while the catalogue was built.
    log_lines()

    response = test_client.request(
        method,
        filled(path, catalogue),
        **write_requests.get((method, path), {"json": {}}),
    )

    assert response.status_code == 401
    assert changes(log_lines()) == []


@pytest.mark.parametrize(("method", "path"), WRITE_ROUTES)
def test_caller_without_a_role_writes_nothing(
    method,
    path,
    test_client,
    non_admin_user_token,
    catalogue,
    write_requests,
    log_lines,
):
    # Clear the lines logged while the catalogue was built.
    log_lines()

    response = test_client.request(
        method,
        filled(path, catalogue),
        headers=non_admin_user_token,
        **write_requests.get((method, path), {"json": {}}),
    )

    assert response.status_code == 403
    assert changes(log_lines()) == []


@pytest.mark.parametrize(("method", "path"), WRITE_ROUTES)
def test_caller_who_may_only_read_writes_nothing(
    method, path, test_client, reader_token, catalogue, write_requests, log_lines
):
    # Clear the lines logged while the catalogue was built.
    log_lines()

    response = test_client.request(
        method,
        filled(path, catalogue),
        headers=reader_token,
        **write_requests.get((method, path), {"json": {}}),
    )

    assert response.status_code == 403
    assert changes(log_lines()) == []
