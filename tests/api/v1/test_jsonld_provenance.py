from datetime import UTC

from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.activity import (
    ActivityAgentInput,
    ActivityCreate,
    ActivityType,
    AgentRole,
)
from fds.models.dataset import DatasetCreate
from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.models.policy import AccessLevel
from fds.models.source import SourceCreate, SourceKind
from fds.services.activity_service import ActivityService
from fds.services.dataset_service import DatasetService
from fds.services.jsonld import (
    FUEL_EXECUTOR_ROLE,
    FUEL_INPUT_ROLE,
    FUEL_INSTRUMENT_ROLE,
    FUEL_ORCHESTRATOR_ROLE,
)
from fds.services.source_service import SourceService
from tests.conftest import resource


def test_jsonld_provenance(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    admin_user_token: dict[str, str],
):
    # 1. Setup Resources
    facility = Facility(
        name="prov-facility", description="Test Facility", type="tokamak"
    )
    session.add(facility)
    session.commit()

    experiment = Experiment(id="100", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    # Create Source and Activity
    source_service = SourceService(session)
    source = source_service.create(
        SourceCreate(
            name="prov-source",
            description="Provenance Source",
            kind=SourceKind.SOFTWARE,
        ),
        user=admin_user,
    )

    assert source.id is not None
    activity_service = ActivityService(session)
    activity = activity_service.create(
        ActivityCreate(
            source_id=source.id,
            activity_type=ActivityType.SIMULATION,
            source_version="v1.0",
            parameters={"run_id": 99},
        ),
        user=admin_user,
    )

    # Create Dataset linked to the Activity
    dataset_service = DatasetService(session)
    dataset = dataset_service.create(
        DatasetCreate(
            name="prov-dataset",
            level=1,
            facility_name=facility.name,
            experiment_id=experiment.id,
            url="s3://test/prov",
            access_level=AccessLevel("public"),
            activity_id=activity.id,
        ),
        user=admin_user,
    )

    # 2. Request JSON-LD
    headers = admin_user_token.copy()
    headers["Accept"] = "application/ld+json"

    url = f"/v1/datasets/{dataset.id}"
    resp = test_client.get(url, headers=headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/ld+json"

    document = resp.json()
    data = resource(document)

    # 3. Verify PROV-O structure
    assert "@context" in document
    assert "prov" in document["@context"]
    assert "prov:wasGeneratedBy" in data

    prov = data["prov:wasGeneratedBy"]
    assert prov["@type"] == "prov:Activity"
    assert prov["prov:type"] == "simulation"

    # Verify Agent (Source) association
    agent = prov["prov:wasAssociatedWith"]
    assert agent["@type"] == "prov:SoftwareAgent"
    assert agent["dct:title"] == "prov-source"
    # The version is this Activity's, not the Source's: it rides on the association
    # as the plan the executor followed, and the shared agent node has none.
    assert "dcat:version" not in agent
    (association,) = prov["prov:qualifiedAssociation"]
    assert association["prov:hadPlan"] == {"@type": "prov:Plan", "dcat:version": "v1.0"}

    # The embedded activity is named, so its own document can be followed.
    assert prov["@id"] == f"http://testserver/activities/{activity.id}"

    # Verify parameters
    assert prov["prov:value"] == {"run_id": 99}
    # The parameters are a JSON literal, so an RDF reader keeps them whole.
    assert document["@context"]["prov:value"] == {
        "@id": "prov:value",
        "@type": "@json",
    }


def test_jsonld_no_provenance(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    admin_user_token: dict[str, str],
):
    """Dataset without an activity should not include prov:wasGeneratedBy."""
    facility = Facility(name="no-prov-facility", type="tokamak")
    session.add(facility)
    experiment = Experiment(id="200", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    dataset_service = DatasetService(session)
    dataset = dataset_service.create(
        DatasetCreate(
            name="no-prov-dataset",
            level=1,
            facility_name=facility.name,
            experiment_id=experiment.id,
            url="s3://test/noprov",
            access_level=AccessLevel("public"),
        ),
        user=admin_user,
    )

    headers = admin_user_token.copy()
    headers["Accept"] = "application/ld+json"
    url = f"/v1/datasets/{dataset.id}"
    resp = test_client.get(url, headers=headers)
    assert resp.status_code == 200
    assert "prov:wasGeneratedBy" not in resp.json()


def test_jsonld_provenance_with_timestamps(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    admin_user_token: dict[str, str],
):
    """prov:startedAtTime and prov:endedAtTime appear when set on the Activity."""
    from datetime import datetime

    facility = Facility(name="ts-facility", type="tokamak")
    session.add(facility)
    experiment = Experiment(id="300", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    source = SourceService(session).create(
        SourceCreate(name="ts-source", kind=SourceKind.SOFTWARE), user=admin_user
    )
    assert source.id is not None
    activity = ActivityService(session).create(
        ActivityCreate(
            source_id=source.id,
            started_at=datetime(2024, 1, 1, 10, 0, 0, tzinfo=UTC),
            ended_at=datetime(2024, 1, 1, 11, 0, 0, tzinfo=UTC),
        ),
        user=admin_user,
    )
    dataset = DatasetService(session).create(
        DatasetCreate(
            name="ts-dataset",
            level=0,
            facility_name=facility.name,
            experiment_id=experiment.id,
            url="s3://test/ts",
            access_level=AccessLevel("public"),
            activity_id=activity.id,
        ),
        user=admin_user,
    )

    headers = admin_user_token.copy()
    headers["Accept"] = "application/ld+json"
    url = f"/v1/datasets/{dataset.id}"
    resp = test_client.get(url, headers=headers)
    assert resp.status_code == 200
    prov = resource(resp.json())["prov:wasGeneratedBy"]
    assert "prov:startedAtTime" in prov
    assert "prov:endedAtTime" in prov


def test_jsonld_provenance_with_inputs(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    admin_user_token: dict[str, str],
):
    """prov:used lists the input datasets declared on the producing Activity."""
    facility = Facility(name="inp-prov-facility", type="tokamak")
    session.add(facility)
    experiment = Experiment(id="400", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    source = SourceService(session).create(
        SourceCreate(name="inp-source", kind=SourceKind.SOFTWARE), user=admin_user
    )
    assert source.id is not None

    raw = DatasetService(session).create(
        DatasetCreate(
            name="raw-input",
            level=0,
            facility_name=facility.name,
            experiment_id=experiment.id,
            url="s3://test/raw",
            access_level=AccessLevel("public"),
        ),
        user=admin_user,
    )
    assert raw.id is not None

    activity = ActivityService(session).create(
        ActivityCreate(
            source_id=source.id, activity_type=ActivityType.SIMULATION, inputs=[raw.id]
        ),
        user=admin_user,
    )
    assert activity.id is not None

    derived = DatasetService(session).create(
        DatasetCreate(
            name="derived",
            level=1,
            facility_name=facility.name,
            experiment_id=experiment.id,
            url="s3://test/derived",
            access_level=AccessLevel("public"),
            activity_id=activity.id,
        ),
        user=admin_user,
    )

    headers = admin_user_token.copy()
    headers["Accept"] = "application/ld+json"
    url = f"/v1/datasets/{derived.id}"
    resp = test_client.get(url, headers=headers)
    assert resp.status_code == 200

    prov = resource(resp.json())["prov:wasGeneratedBy"]
    assert "prov:used" in prov
    used = prov["prov:used"]
    assert len(used) == 1
    assert used[0]["@type"] == "prov:Entity"
    assert str(raw.id) in used[0]["@id"]
    assert used[0]["dct:title"] == "raw-input"
    usage = prov["prov:qualifiedUsage"]
    assert len(usage) == 1
    assert usage[0]["prov:hadRole"] == {"@id": FUEL_INPUT_ROLE}
    assert str(raw.id) in usage[0]["prov:entity"]["@id"]


def test_jsonld_provenance_with_instrument(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    admin_user_token: dict[str, str],
):
    """An instrument (Source kind=instrument) serialises as a roled prov:used Entity."""
    facility = Facility(name="instr-facility", type="tokamak")
    session.add(facility)
    experiment = Experiment(id="500", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    diagnostic = SourceService(session).create(
        SourceCreate(name="thomson-scattering", kind=SourceKind.INSTRUMENT),
        user=admin_user,
    )
    assert diagnostic.id is not None

    # The acquisition has no agent — the instrument is a used entity, not an agent.
    acquisition = ActivityService(session).create(
        ActivityCreate(
            activity_type=ActivityType.MEASUREMENT, instruments=[diagnostic.id]
        ),
        user=admin_user,
    )
    assert acquisition.id is not None

    raw = DatasetService(session).create(
        DatasetCreate(
            name="raw-thomson",
            level=0,
            facility_name=facility.name,
            experiment_id=experiment.id,
            url="s3://test/raw-thomson",
            access_level=AccessLevel("public"),
            activity_id=acquisition.id,
        ),
        user=admin_user,
    )

    headers = admin_user_token.copy()
    headers["Accept"] = "application/ld+json"
    resp = test_client.get(f"/v1/datasets/{raw.id}", headers=headers)
    assert resp.status_code == 200

    prov = resource(resp.json())["prov:wasGeneratedBy"]
    usage = prov["prov:qualifiedUsage"]
    instrument_usages = [
        u for u in usage if u["prov:hadRole"] == {"@id": FUEL_INSTRUMENT_ROLE}
    ]
    assert len(instrument_usages) == 1
    assert str(diagnostic.id) in instrument_usages[0]["prov:entity"]["@id"]
    assert instrument_usages[0]["prov:entity"]["dct:title"] == diagnostic.name
    # No agent: the acquisition is agent-less, so no executor association.
    assert "prov:wasAssociatedWith" not in prov


def test_jsonld_multi_agent_associations(
    test_client: TestClient,
    session: Session,
    admin_user: AuthenticatedUser,
    admin_user_token: dict[str, str],
):
    """Executor + orchestrator appear as roled prov:qualifiedAssociation."""
    facility = Facility(name="multi-agent-facility", type="tokamak")
    session.add(facility)
    experiment = Experiment(id="600", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    code = SourceService(session).create(
        SourceCreate(name="thomson-analysis", kind=SourceKind.SOFTWARE),
        user=admin_user,
    )
    scheduler = SourceService(session).create(
        SourceCreate(name="intershot-scheduler", kind=SourceKind.SOFTWARE),
        user=admin_user,
    )
    assert code.id is not None
    assert scheduler.id is not None

    analysis = ActivityService(session).create(
        ActivityCreate(
            source_id=code.id,
            activity_type=ActivityType.ANALYSIS,
            agents=[
                ActivityAgentInput(source_id=scheduler.id, role=AgentRole.ORCHESTRATOR)
            ],
        ),
        user=admin_user,
    )
    assert analysis.id is not None

    profile = DatasetService(session).create(
        DatasetCreate(
            name="t_e_profile",
            level=2,
            facility_name=facility.name,
            experiment_id=experiment.id,
            url="s3://test/te",
            access_level=AccessLevel("public"),
            activity_id=analysis.id,
        ),
        user=admin_user,
    )

    headers = admin_user_token.copy()
    headers["Accept"] = "application/ld+json"
    resp = test_client.get(f"/v1/datasets/{profile.id}", headers=headers)
    assert resp.status_code == 200

    prov = resource(resp.json())["prov:wasGeneratedBy"]
    # Executor still serialises as the primary wasAssociatedWith (a SoftwareAgent).
    assert prov["prov:wasAssociatedWith"]["@type"] == "prov:SoftwareAgent"
    assert str(code.id) in prov["prov:wasAssociatedWith"]["@id"]
    # Both agents appear with roles in the qualified association list.
    assoc = prov["prov:qualifiedAssociation"]
    roles = {a["prov:hadRole"]["@id"] for a in assoc}
    assert roles == {FUEL_EXECUTOR_ROLE, FUEL_ORCHESTRATOR_ROLE}
