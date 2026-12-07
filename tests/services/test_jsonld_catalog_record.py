from datetime import UTC, datetime

from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.services.jsonld import (
    facility_node,
    map_experiment_to_dcat,
    map_facility_to_dcat,
)
from tests.conftest import record, resource

BASE = "http://testserver"
FIRED = datetime(2012, 1, 27, 15, 52, tzinfo=UTC)
LISTED = datetime(2026, 9, 28, 13, 55, 58, tzinfo=UTC)
EDITED = datetime(2026, 10, 1, 15, 46, 7, tzinfo=UTC)


def _experiment() -> Experiment:
    return Experiment(
        id="28352",
        facility_name="mast",
        started_at=FIRED,
        created_at=LISTED,
        updated_at=EDITED,
    )


def test_experiment_carries_only_when_it_happened():
    experiment = resource(map_experiment_to_dcat(_experiment(), BASE))

    assert "created" not in experiment
    assert "modified" not in experiment
    assert experiment["dct:temporal"]["startDate"] == FIRED.isoformat()


def test_record_carries_when_fds_listed_and_edited_the_experiment():
    document = map_experiment_to_dcat(_experiment(), BASE)
    experiment, entry = resource(document), record(document)

    assert entry["@id"] == f"{experiment['@id']}#record"
    assert entry["foaf:primaryTopic"] == {"@id": experiment["@id"]}
    assert entry["issued"] == LISTED.isoformat()
    assert entry["modified"] == EDITED.isoformat()
    assert document["@context"]["issued"]["@id"] == "dct:issued"


def test_embedded_facility_node_has_no_record():
    facility = Facility(name="mast", created_at=LISTED, updated_at=EDITED)

    node = facility_node(facility, BASE)

    assert "@graph" not in node
    assert "modified" not in node
    assert resource(map_facility_to_dcat(facility, BASE))["@id"] == node["@id"]
