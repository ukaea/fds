import json
from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from fds.auth.security import AuthenticatedUser
from fds.models.activity import ActivityCreate, ActivityType
from fds.models.dataset import Dataset, DatasetCreate
from fds.models.device import DeviceCreate
from fds.models.file_access import S3Credentials
from fds.models.policy import AccessLevel
from fds.models.shot import ShotCreate
from fds.models.source import SourceCreate, SourceKind
from fds.services.activity_service import ActivityService
from fds.services.dataset_service import DatasetService
from fds.services.device_service import DeviceService
from fds.services.shot_service import ShotService
from fds.services.source_service import SourceService
from tests.conftest import resource

# Dummy users for setup
admin_user = AuthenticatedUser(id="admin", scopes=("fds-admin",))
mast_admin = AuthenticatedUser(id="mast", scopes=("mast_admin",))


def test_create_global_dataset(test_client: TestClient, admin_user_token: dict):
    response = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "global_const", "level": 1, "url": "s3://global"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "global_const"
    assert "device_name" not in data
    assert "shot_id" not in data


def test_create_device_dataset(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="NSTX", type="Tokamak"), user=admin_user
    )
    session.commit()

    response = test_client.post(
        "/v1/devices/NSTX/datasets/",
        headers=admin_user_token,
        json={"name": "machine_params", "level": 1, "url": "s3://nstx"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "machine_params"
    assert data["device_name"] == "nstx"


def test_create_shot_dataset(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Spherical"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="123", device_name="MAST"), user=admin_user
    )
    session.commit()

    response = test_client.post(
        "/v1/devices/MAST/shots/123/datasets/",
        headers=admin_user_token,
        json={"name": "efit", "level": 2, "url": "s3://mast/123/efit"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "efit"
    assert data["device_name"] == "mast"
    assert data["shot_id"] == "123"


def test_export_datasets_as_ndjson_with_shot_filter(
    test_client: TestClient,
    session: Session,
    admin_user_token: dict,
):
    DeviceService(session).create(DeviceCreate(name="MAST"), user=admin_user)
    ShotService(session).create(
        ShotCreate(id="s1", device_name="MAST"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="s2", device_name="MAST"), user=admin_user
    )
    DatasetService(session).create(
        DatasetCreate(
            name="shot-one",
            level=1,
            url="s3://bucket/shot-one",
            device_name="mast",
            shot_id="s1",
        ),
        user=admin_user,
    )
    DatasetService(session).create(
        DatasetCreate(
            name="shot-two",
            level=1,
            url="s3://bucket/shot-two",
            device_name="mast",
            shot_id="s2",
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        "/v1/datasets/export?device_name=mast&shot_id=s1",
        headers=admin_user_token,
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/jsonl")
    rows = [json.loads(line) for line in response.text.splitlines()]
    assert [row["name"] for row in rows] == ["shot-one"]

    empty_response = test_client.get(
        "/v1/datasets/export?device_name=mast&shot_id=missing",
        headers=admin_user_token,
    )
    assert empty_response.status_code == 200
    assert empty_response.content == b""


def test_find_shot_dataset_by_name(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Spherical"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="456", device_name="MAST"), user=admin_user
    )
    session.commit()

    for name in ("plasma_current", "density"):
        test_client.post(
            "/v1/devices/MAST/shots/456/datasets/",
            headers=admin_user_token,
            json={"name": name, "level": 1, "url": f"s3://url/{name}"},
        )

    response = test_client.get(
        "/v1/devices/MAST/shots/456/datasets?name=plasma_current"
    )
    assert response.status_code == 200
    assert [d["name"] for d in response.json()] == ["plasma_current"]


def test_dataset_same_name_returns_list(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    """Same name from different activities is allowed; the name filter returns
    every match, and an Activity filter picks one out."""
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Spherical"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="789", device_name="MAST"), user=admin_user
    )
    source = SourceService(session).create(
        SourceCreate(name="list-src", kind=SourceKind.SOFTWARE), user=admin_user
    )
    assert source.id is not None
    act1 = ActivityService(session).create(
        ActivityCreate(source_id=source.id), user=admin_user
    )
    act2 = ActivityService(session).create(
        ActivityCreate(source_id=source.id), user=admin_user
    )
    session.commit()

    r1 = test_client.post(
        "/v1/devices/MAST/shots/789/datasets/",
        headers=admin_user_token,
        json={
            "name": "duplicate",
            "level": 1,
            "url": "s3://url/1",
            "activity_id": act1.id,
        },
    )
    r2 = test_client.post(
        "/v1/devices/MAST/shots/789/datasets/",
        headers=admin_user_token,
        json={
            "name": "duplicate",
            "level": 1,
            "url": "s3://url/2",
            "activity_id": act2.id,
        },
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["id"] != r2.json()["id"]

    response = test_client.get(
        "/v1/devices/MAST/shots/789/datasets?name=duplicate",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert len(response.json()) == 2

    one = test_client.get(
        f"/v1/devices/MAST/shots/789/datasets?name=duplicate&activity_id={act1.id}",
        headers=admin_user_token,
    )
    assert [d["id"] for d in one.json()] == [r1.json()["id"]]


def test_unauthorized_device_dataset(
    test_client: TestClient, session: Session, jet_admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Spherical"), user=admin_user
    )
    session.commit()

    # JET admin trying to create on MAST
    response = test_client.post(
        "/v1/devices/MAST/datasets/",
        headers=jet_admin_user_token,
        json={"name": "illegal", "level": 1, "url": "url"},
    )
    assert response.status_code == 403


def test_list_device_datasets(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="DIII-D", type="Tokamak"), user=admin_user
    )
    session.commit()

    test_client.post(
        "/v1/devices/DIII-D/datasets/",
        headers=admin_user_token,
        json={"name": "data_a", "level": 1, "url": "url_a"},
    )
    test_client.post(
        "/v1/devices/DIII-D/datasets/",
        headers=admin_user_token,
        json={"name": "data_b", "level": 1, "url": "url_b"},
    )

    response = test_client.get("/v1/devices/DIII-D/datasets/")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2


def test_list_device_datasets_includes_shot_datasets(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="W7-X", type="Stellarator"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="200", device_name="W7-X"), user=admin_user
    )
    session.commit()

    test_client.post(
        "/v1/devices/W7-X/datasets/",
        headers=admin_user_token,
        json={"name": "coil_geometry", "level": 0, "url": "url_geom"},
    )
    test_client.post(
        "/v1/devices/W7-X/shots/200/datasets/",
        headers=admin_user_token,
        json={"name": "electron_density", "level": 1, "url": "url_ne"},
    )

    response = test_client.get("/v1/devices/W7-X/datasets/")
    assert response.status_code == 200
    assert {ds["name"] for ds in response.json()} == {
        "coil_geometry",
        "electron_density",
    }

    response = test_client.get("/v1/devices/W7-X/datasets/?scope=device")
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["coil_geometry"]

    response = test_client.get("/v1/devices/W7-X/datasets/?scope=shot")
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["electron_density"]

    response = test_client.get("/v1/devices/W7-X/datasets/?scope=nonsense")
    assert response.status_code == 422


def test_list_all_datasets_by_scope(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="LHD", type="Stellarator"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="300", device_name="LHD"), user=admin_user
    )
    session.commit()

    test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "constants", "level": 1, "url": "url_const"},
    )
    test_client.post(
        "/v1/devices/LHD/datasets/",
        headers=admin_user_token,
        json={"name": "coil_geometry", "level": 0, "url": "url_geom"},
    )
    test_client.post(
        "/v1/devices/LHD/shots/300/datasets/",
        headers=admin_user_token,
        json={"name": "electron_density", "level": 1, "url": "url_ne"},
    )

    response = test_client.get("/v1/datasets/", headers=admin_user_token)
    assert response.status_code == 200
    assert {ds["name"] for ds in response.json()} == {
        "constants",
        "coil_geometry",
        "electron_density",
    }

    response = test_client.get("/v1/datasets/?scope=global", headers=admin_user_token)
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["constants"]

    response = test_client.get("/v1/datasets/?scope=device", headers=admin_user_token)
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["coil_geometry"]

    response = test_client.get("/v1/datasets/?scope=shot", headers=admin_user_token)
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["electron_density"]

    # Nothing under a device is global.
    response = test_client.get(
        "/v1/devices/LHD/datasets/?scope=global", headers=admin_user_token
    )
    assert response.status_code == 422


def test_list_datasets_by_the_run_that_generated_them(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="TCV", type="Tokamak"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="400", device_name="TCV"), user=admin_user
    )
    jintrac = SourceService(session).create(
        SourceCreate(name="jintrac", kind=SourceKind.SOFTWARE), user=admin_user
    )
    efit = SourceService(session).create(
        SourceCreate(name="efit", kind=SourceKind.SOFTWARE), user=admin_user
    )
    simulation = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.SIMULATION, source_id=jintrac.id),
        user=admin_user,
    )
    analysis = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS, source_id=efit.id),
        user=admin_user,
    )
    datasets = DatasetService(session)
    datasets.create(
        DatasetCreate(name="ip", level=1, device_name="TCV", shot_id="400"),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(
            name="equilibrium",
            level=2,
            device_name="TCV",
            shot_id="400",
            activity_id=analysis.id,
        ),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(
            name="core_profiles",
            level=2,
            device_name="TCV",
            shot_id="400",
            activity_id=simulation.id,
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        f"/v1/datasets/?activity_id={simulation.id}", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["core_profiles"]

    response = test_client.get(
        "/v1/datasets/?activity_type=analysis", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["equilibrium"]

    response = test_client.get(
        "/v1/devices/TCV/datasets/?source=jintrac", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["core_profiles"]

    response = test_client.get(
        "/v1/devices/TCV/shots/400/datasets/?activity_type=simulation",
        headers=admin_user_token,
    )
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["core_profiles"]

    # A source that ran nothing matches nothing.
    response = test_client.get("/v1/datasets/?source=transp", headers=admin_user_token)
    assert response.status_code == 200
    assert response.json() == []

    response = test_client.get(
        "/v1/datasets/?activity_type=dream", headers=admin_user_token
    )
    assert response.status_code == 422


def test_filtering_by_run_leaves_out_datasets_the_caller_cannot_read(
    test_client: TestClient, session: Session, non_admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Tokamak", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    ShotService(session).create(ShotCreate(id="1", device_name="MAST"), user=admin_user)
    ShotService(session).create(
        ShotCreate(id="2", device_name="MAST", access_level=AccessLevel.RESTRICTED),
        user=admin_user,
    )
    activity = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.SIMULATION), user=admin_user
    )
    DatasetService(session).create(
        DatasetCreate(
            name="open_profiles",
            level=2,
            device_name="MAST",
            shot_id="1",
            activity_id=activity.id,
        ),
        user=admin_user,
    )
    DatasetService(session).create(
        DatasetCreate(
            name="restricted_profiles",
            level=2,
            device_name="MAST",
            shot_id="2",
            activity_id=activity.id,
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        f"/v1/datasets/?activity_id={activity.id}", headers=non_admin_user_token
    )
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["open_profiles"]


def test_list_datasets_by_shot_id_prefix(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="TCV", type="Tokamak"), user=admin_user
    )
    shots = ShotService(session)
    shots.create(ShotCreate(id="30420", device_name="TCV"), user=admin_user)
    shots.create(ShotCreate(id="30421", device_name="TCV"), user=admin_user)
    shots.create(ShotCreate(id="30520", device_name="TCV"), user=admin_user)
    datasets = DatasetService(session)
    datasets.create(
        DatasetCreate(name="eq_30420", level=2, device_name="TCV", shot_id="30420"),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(name="eq_30421", level=2, device_name="TCV", shot_id="30421"),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(name="eq_30520", level=2, device_name="TCV", shot_id="30520"),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(name="coil_geometry", level=1, device_name="TCV"),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        "/v1/datasets?shot_id_prefix=304", headers=admin_user_token
    )
    assert response.status_code == 200
    assert {ds["name"] for ds in response.json()} == {"eq_30420", "eq_30421"}

    response = test_client.get(
        "/v1/devices/TCV/datasets?shot_id_prefix=3052", headers=admin_user_token
    )
    assert response.status_code == 200
    assert [ds["name"] for ds in response.json()] == ["eq_30520"]


def test_dataset_listing_answers_in_jsonld(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Spherical"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="30421", device_name="MAST"), user=admin_user
    )
    code = SourceService(session).create(
        SourceCreate(name="jetto", kind=SourceKind.SOFTWARE), user=admin_user
    )
    activity = ActivityService(session).create(
        ActivityCreate(source_id=code.id, activity_type=ActivityType.SIMULATION),
        user=admin_user,
    )
    datasets = DatasetService(session)
    simulated = datasets.create(
        DatasetCreate(
            name="profiles",
            device_name="MAST",
            shot_id="30421",
            url="s3://mast/30421/profiles",
            activity_id=activity.id,
        ),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(
            name="camera",
            device_name="MAST",
            shot_id="30421",
            url="s3://mast/30421/camera",
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        "/v1/devices/MAST/shots/30421/datasets",
        params={"activity_type": "simulation"},
        headers={**admin_user_token, "Accept": "application/ld+json"},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/ld+json")
    document = response.json()
    assert document["@context"]["dcat"] == "http://www.w3.org/ns/dcat#"
    (node,) = document["@graph"]
    assert node["@type"] == "dcat:Dataset"
    assert node["@id"] == f"http://testserver/datasets/{simulated.id}"
    assert node["title"] == "profiles"
    agent = node["prov:wasGeneratedBy"]["prov:wasAssociatedWith"]
    assert agent["dct:title"] == "jetto"


def test_dataset_listing_in_jsonld_names_only_the_activity_inputs_the_caller_may_read(
    test_client: TestClient, session: Session
):
    code = SourceService(session).create(
        SourceCreate(name="jetto", kind=SourceKind.SOFTWARE), user=admin_user
    )
    datasets = DatasetService(session)
    public_input = datasets.create(
        DatasetCreate(
            name="equilibrium",
            url="s3://global/equilibrium",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    restricted_input = datasets.create(
        DatasetCreate(
            name="interferometer",
            url="s3://global/interferometer",
            access_level=AccessLevel.RESTRICTED,
        ),
        user=admin_user,
    )
    assert public_input.id is not None
    assert restricted_input.id is not None
    activity = ActivityService(session).create(
        ActivityCreate(
            source_id=code.id,
            activity_type=ActivityType.SIMULATION,
            inputs=[public_input.id, restricted_input.id],
        ),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(
            name="profiles",
            url="s3://global/profiles",
            access_level=AccessLevel.PUBLIC,
            activity_id=activity.id,
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(
        "/v1/datasets",
        params={"activity_type": "simulation"},
        headers={"Accept": "application/ld+json"},
    )

    (node,) = response.json()["@graph"]
    used = node["prov:wasGeneratedBy"]["prov:used"]
    assert [entity["dct:title"] for entity in used] == ["equilibrium"]


def test_dataset_read_includes_a_summary_of_its_run(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="TCV", type="Tokamak"), user=admin_user
    )
    jintrac = SourceService(session).create(
        SourceCreate(name="jintrac", kind=SourceKind.SOFTWARE), user=admin_user
    )
    activity = ActivityService(session).create(
        ActivityCreate(
            activity_type=ActivityType.SIMULATION,
            source_id=jintrac.id,
            source_version="v220922",
            started_at=datetime(2026, 10, 3, 9, 12, tzinfo=UTC),
        ),
        user=admin_user,
    )
    datasets = DatasetService(session)
    datasets.create(
        DatasetCreate(
            name="core_profiles", level=2, device_name="TCV", activity_id=activity.id
        ),
        user=admin_user,
    )
    datasets.create(
        DatasetCreate(name="coil_geometry", level=1, device_name="TCV"),
        user=admin_user,
    )
    session.commit()

    response = test_client.get("/v1/devices/TCV/datasets/", headers=admin_user_token)
    assert response.status_code == 200
    activities = {ds["name"]: ds.get("activity") for ds in response.json()}
    assert activities == {
        "core_profiles": {
            "activity_type": "simulation",
            "source": "jintrac",
            "source_version": "v220922",
            "started_at": "2026-10-03T09:12:00Z",
        },
        "coil_geometry": None,
    }


def test_find_global_dataset_by_name(test_client: TestClient, admin_user_token: dict):
    test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "global_ref", "level": 1, "url": "url"},
    )

    response = test_client.get("/v1/datasets?scope=global&name=global_ref")
    assert response.status_code == 200
    assert [d["name"] for d in response.json()] == ["global_ref"]


def test_update_dataset(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    # Create global via API
    test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "to_update", "level": 1, "url": "url"},
    )
    # Find ID from DB (since it's not in the Read model)
    dataset = session.exec(select(Dataset).where(Dataset.name == "to_update")).one()
    dataset_id = dataset.id

    response = test_client.patch(
        f"/v1/datasets/{dataset_id}",
        headers=admin_user_token,
        json={"level": 5},
    )
    assert response.status_code == 200
    assert response.json()["level"] == 5


def test_persistent_identifier_round_trips(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "cited", "url": "url"},
    )
    dataset = session.exec(select(Dataset).where(Dataset.name == "cited")).one()

    response = test_client.patch(
        f"/v1/datasets/{dataset.id}",
        headers=admin_user_token,
        json={"persistent_identifier": "doi:10.5072/fds.1"},
    )
    assert response.status_code == 200

    read = test_client.get(f"/v1/datasets/{dataset.id}").json()
    assert read["persistent_identifier"] == "doi:10.5072/fds.1"


def test_issued_round_trips(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "published", "url": "url"},
    )
    dataset = session.exec(select(Dataset).where(Dataset.name == "published")).one()

    response = test_client.patch(
        f"/v1/datasets/{dataset.id}",
        headers=admin_user_token,
        json={"issued": "2024-03-01"},
    )
    assert response.status_code == 200

    read = test_client.get(f"/v1/datasets/{dataset.id}").json()
    assert read["issued"] == "2024-03-01"


def test_delete_dataset(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "to_delete", "level": 1, "url": "url"},
    )
    dataset = session.exec(select(Dataset).where(Dataset.name == "to_delete")).one()

    response = test_client.delete(
        f"/v1/datasets/{dataset.id}",
        headers=admin_user_token,
    )
    assert response.status_code == 204

    response = test_client.get(f"/v1/datasets/{dataset.id}")
    assert response.status_code == 404


def test_delete_dataset_unauthorized(
    test_client: TestClient,
    session: Session,
    jet_admin_user_token: dict,
):
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Tokamak"), user=admin_user
    )
    DatasetService(session).create(
        DatasetCreate(
            name="restricted_delete",
            level=1,
            url="url",
            device_name="MAST",
        ),
        user=admin_user,
    )
    dataset = session.exec(
        select(Dataset).where(Dataset.name == "restricted_delete")
    ).one()

    response = test_client.delete(
        f"/v1/datasets/{dataset.id}",
        headers=jet_admin_user_token,
    )
    assert response.status_code == 403

    assert session.get(Dataset, dataset.id) is not None


def test_get_datasets_with_storage_options(
    test_client: TestClient, session: Session, admin_user_token: dict, mocker
):
    # Register device, shot, and dataset
    admin = AuthenticatedUser(id="admin", scopes=("fds-admin",))
    DeviceService(session).create(DeviceCreate(name="OPTS", type="Tokamak"), user=admin)
    ShotService(session).create(ShotCreate(id="1", device_name="OPTS"), user=admin)
    session.commit()

    test_client.post(
        "/v1/devices/OPTS/shots/1/datasets/",
        headers=admin_user_token,
        json={"name": "data1", "level": 1, "url": "s3://opts/1"},
    )

    # Define Mock directly in the router test, ensuring STS assumes work
    mock_provider = mocker.MagicMock()
    mock_provider.generate_credentials.return_value = {
        "s3://opts/1": S3Credentials(
            access_key_id="r_key",
            secret_access_key="r_sec",
            session_token="r_tok",
            expiration=datetime.fromisoformat("2026-01-01T00:00:00+00:00"),
        )
    }
    mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint",
        return_value=mock_provider,
    )

    # Without query param -> no storage_options (protects list latency)
    resp = test_client.get("/v1/devices/OPTS/shots/1/datasets?name=data1")
    assert resp.status_code == 200
    assert resp.json()[0].get("storage_options") is None

    # With query param -> enriched
    resp2 = test_client.get(
        "/v1/devices/OPTS/shots/1/datasets?name=data1&include_storage_options=true"
    )
    assert resp2.status_code == 200
    data = resp2.json()[0]
    assert data.get("storage_options") is not None
    assert data["storage_options"]["key"] == "r_key"
    assert data["storage_options"]["secret"] == "r_sec"


def test_scientific_metadata_roundtrip(
    test_client: TestClient,
    admin_user_token: dict,
):
    sci_meta = [
        {"name": "plasma_current", "value": 0.8, "unit": "MA"},
        {"name": "disrupted", "value": False},
    ]
    response = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={
            "name": "sci-dataset",
            "level": 1,
            "url": "s3://bucket/sci",
            "scientific_metadata": sci_meta,
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["scientific_metadata"] is not None
    assert len(data["scientific_metadata"]) == 2
    assert data["scientific_metadata"][0]["name"] == "plasma_current"
    assert data["scientific_metadata"][1]["value"] is False


def test_create_dataset_without_url(test_client: TestClient, admin_user_token: dict):
    """A Dataset can be registered without a URL; url is null and no distribution is created."""
    response = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "metadata_only", "level": 1},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "metadata_only"
    assert "url" not in data
    assert "distributions" not in data


def test_default_distribution_group_is_inlined(
    test_client: TestClient, admin_user_token: dict
):
    response = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={
            "name": "equilibrium",
            "url": "s3://bucket/30420.nc",
            "group": "equilibrium",
            "media_type": "application/x-netcdf",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["url"] == "s3://bucket/30420.nc"
    assert data["group"] == "equilibrium"
    assert data["distributions"][0]["group"] == "equilibrium"


def test_alternative_distribution_names_its_group(
    test_client: TestClient, admin_user_token: dict
):
    """A NetCDF file holding a whole shot is an alternative to a per-group Zarr
    store, and the default distribution's inlined fields stay the Zarr ones."""
    created = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "equilibrium", "url": "s3://bucket/30420.zarr/equilibrium"},
    ).json()

    response = test_client.post(
        f"/v1/datasets/{created['id']}/distributions",
        headers=admin_user_token,
        json={
            "url": "s3://bucket/30420.nc",
            "group": "equilibrium",
            "media_type": "application/x-netcdf",
        },
    )
    assert response.status_code == 201
    assert response.json()["group"] == "equilibrium"

    data = test_client.get(
        f"/v1/datasets/{created['id']}", headers=admin_user_token
    ).json()
    assert data["url"] == "s3://bucket/30420.zarr/equilibrium"
    assert "group" not in data
    by_url = {d["url"]: d for d in data["distributions"]}
    assert by_url["s3://bucket/30420.nc"]["group"] == "equilibrium"
    assert "group" not in by_url["s3://bucket/30420.zarr/equilibrium"]


DD3 = "https://github.com/iterorganization/IMAS-Data-Dictionary/tree/3.42.0"
DD4 = "https://github.com/iterorganization/IMAS-Data-Dictionary/tree/4.0.0"


def test_distributions_declare_their_schema(
    test_client: TestClient, admin_user_token: dict
):
    """One IDS in two Data Dictionary versions is one dataset with a
    distribution in each, and the dataset inlines the default's schema."""
    created = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={
            "name": "equilibrium",
            "url": "s3://bucket/dd3/equilibrium",
            "conforms_to": DD3,
        },
    )
    assert created.status_code == 201
    assert created.json()["conforms_to"] == DD3
    dataset_id = created.json()["id"]

    response = test_client.post(
        f"/v1/datasets/{dataset_id}/distributions",
        headers=admin_user_token,
        json={"url": "s3://bucket/dd4/equilibrium", "conforms_to": DD4},
    )
    assert response.status_code == 201
    assert response.json()["conforms_to"] == DD4

    data = test_client.get(
        f"/v1/datasets/{dataset_id}", headers=admin_user_token
    ).json()
    assert data["conforms_to"] == DD3
    assert {d["url"]: d["conforms_to"] for d in data["distributions"]} == {
        "s3://bucket/dd3/equilibrium": DD3,
        "s3://bucket/dd4/equilibrium": DD4,
    }

    ld = resource(
        test_client.get(
            f"/v1/datasets/{dataset_id}",
            headers={**admin_user_token, "Accept": "application/ld+json"},
        ).json()
    )
    assert {
        d["dcat:downloadURL"]: d["dct:conformsTo"] for d in ld["dcat:distribution"]
    } == {
        "s3://bucket/dd3/equilibrium": {"@id": DD3},
        "s3://bucket/dd4/equilibrium": {"@id": DD4},
    }


def test_conforms_to_must_be_an_http_url(
    test_client: TestClient, admin_user_token: dict
):
    response = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "equilibrium", "url": "s3://bucket/eq", "conforms_to": "DD4"},
    )
    assert response.status_code == 422
    assert "http or https URL" in response.text

    dataset_id = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "equilibrium", "url": "s3://bucket/eq"},
    ).json()["id"]
    response = test_client.post(
        f"/v1/datasets/{dataset_id}/distributions",
        headers=admin_user_token,
        json={"url": "s3://bucket/eq.nc", "conforms_to": "imas-dd:4.0.0"},
    )
    assert response.status_code == 422

    distribution_id = test_client.get(
        f"/v1/datasets/{dataset_id}", headers=admin_user_token
    ).json()["distributions"][0]["id"]
    response = test_client.patch(
        f"/v1/distributions/{distribution_id}",
        headers=admin_user_token,
        json={"conforms_to": "IMAS DD 4"},
    )
    assert response.status_code == 422


def test_create_dataset_without_level(test_client: TestClient, admin_user_token: dict):
    """Processing level is optional; when unset it is omitted from the response."""
    response = test_client.post(
        "/v1/datasets/",
        headers=admin_user_token,
        json={"name": "no_level", "url": "s3://bucket/no_level"},
    )
    assert response.status_code == 201
    assert "level" not in response.json()


def test_temporal_coverage_roundtrip(
    test_client: TestClient,
    session: Session,
):

    dataset = DatasetService(session).create(
        DatasetCreate(
            name="ts-data",
            level=0,
            url="s3://bucket/ts",
            access_level=AccessLevel.PUBLIC,
            temporal_start=datetime(2024, 3, 15, 14, 0, tzinfo=UTC),
            temporal_end=datetime(2024, 3, 15, 14, 30, tzinfo=UTC),
        ),
        user=admin_user,
    )
    session.commit()

    response = test_client.get(f"/v1/datasets/{dataset.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["temporal_start"].startswith("2024-03-15T14:00:00")
    assert data["temporal_end"].startswith("2024-03-15T14:30:00")

    response = test_client.get(
        f"/v1/datasets/{dataset.id}", headers={"Accept": "application/ld+json"}
    )
    assert response.status_code == 200
    ld = resource(response.json())
    cov = ld["dct:temporal"]
    assert cov["@type"] == "dct:PeriodOfTime"
    assert cov["startDate"].startswith("2024-03-15T14:00:00")
    assert cov["endDate"].startswith("2024-03-15T14:30:00")


def test_dataset_jsonld_names_its_device_and_shot(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Spherical"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="30421", device_name="MAST"), user=admin_user
    )
    datasets = DatasetService(session)
    on_shot = datasets.create(
        DatasetCreate(
            name="efit",
            device_name="MAST",
            shot_id="30421",
            url="s3://mast/30421/efit",
        ),
        user=admin_user,
    )
    on_device = datasets.create(
        DatasetCreate(name="geometry", device_name="MAST", url="s3://mast/geometry"),
        user=admin_user,
    )
    on_nothing = datasets.create(
        DatasetCreate(name="constants", url="s3://global/constants"),
        user=admin_user,
    )
    session.commit()
    ld = {**admin_user_token, "Accept": "application/ld+json"}

    shot_node = resource(
        test_client.get(f"/v1/datasets/{on_shot.id}", headers=ld).json()
    )
    device_node = resource(
        test_client.get(f"/v1/datasets/{on_device.id}", headers=ld).json()
    )
    global_node = resource(
        test_client.get(f"/v1/datasets/{on_nothing.id}", headers=ld).json()
    )

    assert shot_node["fuel:device"] == "mast"
    assert shot_node["fuel:shot"] == "30421"
    assert device_node["fuel:device"] == "mast"
    assert "fuel:shot" not in device_node
    assert "fuel:device" not in global_node
    assert "fuel:shot" not in global_node


def _mast_shots(session: Session) -> None:
    DeviceService(session).create(
        DeviceCreate(name="MAST", type="Spherical", access_level=AccessLevel.PUBLIC),
        user=admin_user,
    )
    ShotService(session).create(
        ShotCreate(id="30421", device_name="MAST"), user=admin_user
    )
    ShotService(session).create(
        ShotCreate(id="30420", device_name="MAST"), user=admin_user
    )
    session.commit()


def _activity(session: Session) -> int:
    activity = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS), user=admin_user
    )
    session.commit()
    assert activity.id is not None
    return activity.id


def _register(client: TestClient, token: dict, shot_id: str = "30421", **body):
    return client.post(
        f"/v1/devices/mast/shots/{shot_id}/datasets",
        headers=token,
        json={"name": "thomson_scattering", **body},
    )


def _listed(client: TestClient, token: dict, query: str = "") -> list[int]:
    response = client.get(
        f"/v1/devices/mast/shots/30421/datasets{query}", headers=token
    )
    return [d["id"] for d in response.json()]


def test_a_distribution_names_a_point_in_its_store_history(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    created = _register(
        test_client,
        admin_user_token,
        url="s3://bucket/30421/thomson_scattering",
        ref="v1",
    )
    assert created.status_code == 201, created.text
    assert created.json()["ref"] == "v1"
    distribution = created.json()["distributions"][0]
    assert distribution["ref"] == "v1"

    response = test_client.patch(
        f"/v1/distributions/{distribution['id']}",
        headers=admin_user_token,
        json={"ref": "v2"},
    )
    assert response.status_code == 200
    assert response.json()["ref"] == "v2"


def test_a_distribution_without_a_ref_has_none(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    created = _register(
        test_client, admin_user_token, url="s3://bucket/30421/thomson_scattering"
    )

    assert created.status_code == 201
    assert "ref" not in created.json()
    assert "ref" not in created.json()["distributions"][0]


def test_a_dataset_replaces_an_earlier_version(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    store = "s3://bucket/30421/thomson_scattering"
    old = _register(test_client, admin_user_token, url=store, ref="v1").json()

    new = _register(
        test_client,
        admin_user_token,
        url=store,
        ref="v2",
        activity_id=reprocessing,
        replaces=[old["id"]],
    )

    assert new.status_code == 201, new.text
    assert new.json()["replaces"] == [old["id"]]
    assert "replaced_by" not in new.json()
    read = test_client.get(f"/v1/datasets/{old['id']}", headers=admin_user_token)
    assert read.json()["replaced_by"] == [new.json()["id"]]
    assert "replaces" not in read.json()


def test_listings_leave_out_replaced_datasets(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token).json()
    new = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[old["id"]],
    ).json()

    by_name = test_client.get(
        "/v1/devices/mast/shots/30421/datasets?name=thomson_scattering",
        headers=admin_user_token,
    ).json()
    everywhere = test_client.get("/v1/datasets/", headers=admin_user_token).json()

    assert _listed(test_client, admin_user_token) == [new["id"]]
    assert [d["id"] for d in by_name] == [new["id"]]
    assert [d["id"] for d in everywhere] == [new["id"]]
    assert _listed(test_client, admin_user_token, "?include_replaced=true") == [
        old["id"],
        new["id"],
    ]


def test_two_datasets_can_replace_one(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token).json()
    recalibrated = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[old["id"]],
    ).json()
    refitted = _register(
        test_client,
        admin_user_token,
        activity_id=_activity(session),
        replaces=[old["id"]],
    ).json()

    read = test_client.get(f"/v1/datasets/{old['id']}", headers=admin_user_token)

    assert read.json()["replaced_by"] == [recalibrated["id"], refitted["id"]]
    assert _listed(test_client, admin_user_token) == [
        recalibrated["id"],
        refitted["id"],
    ]


def test_one_dataset_can_replace_several(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    first = _register(test_client, admin_user_token).json()
    second = _register(test_client, admin_user_token, activity_id=reprocessing).json()

    merged = _register(
        test_client,
        admin_user_token,
        activity_id=_activity(session),
        replaces=[second["id"], first["id"]],
    )

    assert merged.status_code == 201, merged.text
    assert merged.json()["replaces"] == [first["id"], second["id"]]
    assert _listed(test_client, admin_user_token) == [merged.json()["id"]]


def test_a_dataset_registered_without_an_activity_can_be_replaced(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token).json()

    new = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[old["id"]],
    )

    assert new.status_code == 201, new.text


def test_a_replacement_names_the_activity_that_generated_it(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    old = _register(test_client, admin_user_token, name="thomson_v1").json()

    response = _register(test_client, admin_user_token, replaces=[old["id"]])

    assert response.status_code == 422
    assert "activity_id" in response.json()["detail"]


def test_a_replacement_is_filed_in_the_same_place(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token, shot_id="30420").json()

    response = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[old["id"]],
    )

    assert response.status_code == 422
    assert "same place" in response.json()["detail"]


def test_replacing_a_missing_dataset_is_not_found(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    response = _register(
        test_client, admin_user_token, activity_id=reprocessing, replaces=[999999]
    )

    assert response.status_code == 404


def test_a_dataset_cannot_replace_itself(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    dataset = _register(test_client, admin_user_token, activity_id=reprocessing).json()

    response = test_client.patch(
        f"/v1/datasets/{dataset['id']}",
        headers=admin_user_token,
        json={"replaces": [dataset["id"]]},
    )

    assert response.status_code == 422


def test_a_dataset_cannot_replace_one_that_already_replaces_it(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    first = _register(test_client, admin_user_token).json()
    second = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[first["id"]],
    ).json()
    third = _register(
        test_client,
        admin_user_token,
        activity_id=_activity(session),
        replaces=[second["id"]],
    ).json()

    response = test_client.patch(
        f"/v1/datasets/{first['id']}",
        headers=admin_user_token,
        json={"replaces": [third["id"]], "activity_id": _activity(session)},
    )

    assert response.status_code == 422
    assert "already replaces" in response.json()["detail"]


def test_a_replacement_can_be_linked_after_it_is_registered(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token).json()
    new = _register(test_client, admin_user_token, activity_id=reprocessing).json()

    response = test_client.patch(
        f"/v1/datasets/{new['id']}",
        headers=admin_user_token,
        json={"replaces": [old["id"]]},
    )

    assert response.status_code == 200, response.text
    assert response.json()["replaces"] == [old["id"]]
    assert _listed(test_client, admin_user_token) == [new["id"]]


def test_an_empty_list_clears_the_replacements(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token).json()
    new = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[old["id"]],
    ).json()

    response = test_client.patch(
        f"/v1/datasets/{new['id']}", headers=admin_user_token, json={"replaces": []}
    )

    assert response.status_code == 200, response.text
    assert "replaces" not in response.json()
    assert _listed(test_client, admin_user_token) == [old["id"], new["id"]]


def test_the_activity_cannot_be_cleared_from_a_replacement(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token, name="thomson_v1").json()
    new = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[old["id"]],
    ).json()

    response = test_client.patch(
        f"/v1/datasets/{new['id']}",
        headers=admin_user_token,
        json={"activity_id": None},
    )

    assert response.status_code == 422


def test_deleting_the_replaced_dataset_clears_the_link(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token).json()
    new = _register(
        test_client,
        admin_user_token,
        activity_id=reprocessing,
        replaces=[old["id"]],
    ).json()

    deleted = test_client.delete(f"/v1/datasets/{old['id']}", headers=admin_user_token)

    assert deleted.status_code == 204
    read = test_client.get(f"/v1/datasets/{new['id']}", headers=admin_user_token)
    assert read.status_code == 200
    assert "replaces" not in read.json()


def _public_with_restricted_replacement(
    session: Session, activity_id: int
) -> tuple[int, int]:
    """The ids of a public dataset and of a restricted dataset replacing it."""
    datasets = DatasetService(session)
    old = datasets.create(
        DatasetCreate(
            name="thomson_scattering",
            device_name="MAST",
            shot_id="30421",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    assert old.id is not None
    new = datasets.create(
        DatasetCreate(
            name="thomson_scattering",
            device_name="MAST",
            shot_id="30421",
            access_level=AccessLevel.RESTRICTED,
            activity_id=activity_id,
            replaces=[old.id],
        ),
        user=admin_user,
    )
    session.commit()
    assert new.id is not None
    return old.id, new.id


def test_a_replacement_the_reader_cannot_read_is_not_named(
    test_client: TestClient, session: Session, non_admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old, new = _public_with_restricted_replacement(session, reprocessing)
    datasets = DatasetService(session)
    original = datasets.get(old)
    assert original is not None

    as_reader = test_client.get(f"/v1/datasets/{old}", headers=non_admin_user_token)
    as_admin = datasets.to_read_model(original, user=admin_user)

    assert as_reader.status_code == 200
    assert "replaced_by" not in as_reader.json()
    assert as_admin.replaced_by == [new]


def test_a_reader_who_cannot_read_the_replacement_lists_the_original(
    test_client: TestClient, session: Session, non_admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old, new = _public_with_restricted_replacement(session, reprocessing)

    as_admin = DatasetService(session).get_datasets_for_shot(
        "30421", device_name="MAST", user=admin_user
    )

    assert _listed(test_client, non_admin_user_token) == [old]
    assert [d.id for d in as_admin] == [new]


def test_replacements_link_each_other_in_jsonld(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    store = "s3://bucket/30421/thomson_scattering"
    old = _register(test_client, admin_user_token, url=store, ref="v1").json()
    new = _register(
        test_client,
        admin_user_token,
        url=store,
        activity_id=reprocessing,
        replaces=[old["id"]],
    ).json()
    ld = {**admin_user_token, "Accept": "application/ld+json"}

    old_node = resource(test_client.get(f"/v1/datasets/{old['id']}", headers=ld).json())
    new_node = resource(test_client.get(f"/v1/datasets/{new['id']}", headers=ld).json())

    assert old_node["dcat:distribution"] == [
        {
            "@type": "dcat:Distribution",
            "dcat:accessURL": old_node["@id"],
            "schema:version": "v1",
        }
    ]
    assert new_node["dcat:distribution"][0]["dcat:downloadURL"] == store
    assert "schema:version" not in new_node["dcat:distribution"][0]
    assert new_node["dct:replaces"] == [{"@id": old_node["@id"]}]
    assert old_node["dct:isReplacedBy"] == [{"@id": new_node["@id"]}]
    assert "dct:replaces" not in old_node
    assert "dct:isReplacedBy" not in new_node


def test_dataset_listing_in_jsonld_leaves_out_and_links_replaced_datasets(
    test_client: TestClient, session: Session, admin_user_token: dict
):
    _mast_shots(session)
    reprocessing = _activity(session)
    old = _register(test_client, admin_user_token).json()
    new = _register(
        test_client, admin_user_token, activity_id=reprocessing, replaces=[old["id"]]
    ).json()
    ld = {**admin_user_token, "Accept": "application/ld+json"}

    listed = test_client.get(
        "/v1/devices/mast/shots/30421/datasets", headers=ld
    ).json()["@graph"]
    everything = test_client.get(
        "/v1/devices/mast/shots/30421/datasets?include_replaced=true", headers=ld
    ).json()["@graph"]

    # The JSON-LD page leaves out a replaced dataset, as the JSON page does.
    assert [node["identifier"] for node in listed] == [str(new["id"])]
    by_identifier = {node["identifier"]: node for node in everything}
    new_node = by_identifier[str(new["id"])]
    old_node = by_identifier[str(old["id"])]
    assert new_node["dct:replaces"] == [{"@id": old_node["@id"]}]
    assert old_node["dct:isReplacedBy"] == [{"@id": new_node["@id"]}]
