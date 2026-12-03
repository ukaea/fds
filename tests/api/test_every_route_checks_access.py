import pytest
from sqlmodel import Session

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
from fds.models.device import DeviceCreate
from fds.models.identity import AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import ScientificProperty
from fds.models.shot import ShotCreate
from fds.models.source import SourceCreate, SourceKind
from fds.services.activity_service import ActivityService
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.device_service import DeviceService
from fds.services.shot_service import ShotService
from fds.services.source_service import SourceService
from tests.conftest import request_line

# Routes that serve none of this catalogue's records. The federation routes
# answer with what other catalogues return to an anonymous request.
SERVES_NO_RECORDS = {
    "/health",
    "/v1/federation/members",
    "/v1/federation/datasets",
    "/v1/federation/devices/{device_name}/datasets",
    "/v1/federation/devices/{device_name}/shots/{shot_id}/datasets",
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
    """A restricted device holding one of every kind of record, and the value of
    each route parameter that names one of them.

    Every record mentions the divertor and no URL does, so a response that
    contains "divertor" shows one of these records.
    """
    DeviceService(session).create(
        DeviceCreate(
            name="tokamak",
            title="Tokamak, divertor experiments",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["tokamak-read"],
        ),
        admin_user,
    )
    ShotService(session).create(
        ShotCreate(
            id="30420",
            device_name="tokamak",
            scientific_metadata=[
                ScientificProperty(name="configuration", value="divertor")
            ],
        ),
        admin_user,
    )
    # A second shot without the property, so the shot summary lists it: a
    # property every shot holds with one value narrows nothing and is left out.
    ShotService(session).create(
        ShotCreate(id="30421", device_name="tokamak"), admin_user
    )
    sources = SourceService(session)
    thermal_model = sources.create(
        SourceCreate(
            name="divertor-thermal-model",
            kind=SourceKind.SOFTWARE,
            device_name="tokamak",
        ),
        admin_user,
    )
    workflow = sources.create(
        SourceCreate(
            name="divertor-workflow", kind=SourceKind.SOFTWARE, device_name="tokamak"
        ),
        admin_user,
    )
    camera = sources.create(
        SourceCreate(
            name="divertor-camera", kind=SourceKind.INSTRUMENT, device_name="tokamak"
        ),
        admin_user,
    )
    temperature = DatasetService(session).create(
        DatasetCreate(
            name="divertor-temperature",
            device_name="tokamak",
            shot_id="30420",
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
                    device_name="tokamak",
                    shot_id="30420",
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
            device_name="tokamak",
            shot_id="30420",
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
            name="divertor-calibration", device_name="tokamak", shot_id="30420"
        ),
        admin_user,
    )
    assert analysis.id is not None
    assert calibration.id is not None
    collections.add_child_collection(analysis.id, calibration.id, admin_user)
    return {
        "devices/{name}": "tokamak",
        "devices/{device_name}": "tokamak",
        "shots/{shot_id}": "30420",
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
