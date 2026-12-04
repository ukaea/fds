from pyld import jsonld

from fds.auth.security import AuthenticatedUser
from fds.models.dataset import DatasetCreate
from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.models.policy import AccessLevel
from fds.models.scientific_metadata import Extent, ScientificProperty
from fds.services.dataset_service import DatasetService
from fds.services.jsonld import (
    _map_scientific_metadata_to_jsonld,
    map_dataset_to_dcat,
    map_experiment_to_dcat,
)
from tests.conftest import resource

admin = AuthenticatedUser(id="admin", roles=("fds-admin",))
BASE = "http://testserver"


def test_scientific_metadata_helper_with_dicts():
    raw = [
        {"name": "plasma_current", "value": 0.8, "unit": "MA"},
        {"name": "confinement_mode", "value": "H-mode"},
        {"name": "disrupted", "value": False, "description": "no disruption"},
    ]
    result = _map_scientific_metadata_to_jsonld(raw)
    assert len(result) == 3
    assert result[0]["@type"] == "schema:PropertyValue"
    assert result[0]["schema:name"] == "plasma_current"
    assert result[0]["schema:value"] == 0.8
    assert result[0]["schema:unitText"] == "MA"
    assert "schema:description" not in result[0]
    assert result[1]["schema:name"] == "confinement_mode"
    assert result[2]["schema:description"] == "no disruption"


def test_scientific_metadata_helper_with_objects():
    props = [
        ScientificProperty(name="ip", value=1.2, unit="MA"),
        ScientificProperty(name="mode", value="L-mode"),
    ]
    result = _map_scientific_metadata_to_jsonld(props)
    assert result[0]["schema:value"] == 1.2
    assert result[0]["schema:unitText"] == "MA"
    assert result[1]["schema:name"] == "mode"
    assert "schema:unitText" not in result[1]


def test_map_dataset_to_dcat_includes_scientific_metadata(session):
    dataset = DatasetService(session).create(
        DatasetCreate(
            name="sci-test",
            level=1,
            url="s3://bucket/sci",
            access_level=AccessLevel.PUBLIC,
            scientific_metadata=[
                ScientificProperty(name="plasma_current", value=0.8, unit="MA"),
                ScientificProperty(name="disrupted", value=False),
            ],
        ),
        user=admin,
    )
    session.commit()

    ld = resource(map_dataset_to_dcat(dataset, BASE))
    props = ld.get("schema:additionalProperty")
    assert props is not None
    assert len(props) == 2
    assert props[0]["schema:name"] == "plasma_current"
    assert props[0]["schema:value"] == 0.8
    assert props[0]["schema:unitText"] == "MA"
    assert props[1]["schema:name"] == "disrupted"
    assert props[1]["schema:value"] is False


def test_map_dataset_to_dcat_no_scientific_metadata(session):
    dataset = DatasetService(session).create(
        DatasetCreate(
            name="plain-test",
            level=1,
            url="s3://bucket/plain",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin,
    )
    session.commit()
    ld = map_dataset_to_dcat(dataset, BASE)
    assert "schema:additionalProperty" not in ld


def test_map_experiment_to_dcat_includes_scientific_metadata():
    experiment = Experiment(
        id="30420",
        facility_name="MAST",
        scientific_metadata=[
            ScientificProperty(name="plasma_current", value=0.8, unit="MA"),
            ScientificProperty(name="confinement_mode", value="H-mode"),
        ],
    )
    ld = resource(map_experiment_to_dcat(experiment, BASE))
    assert ld["@type"] == "dcat:Catalog"
    assert ld["@id"] == f"{BASE}/facilities/MAST/experiments/30420"
    props = ld.get("schema:additionalProperty")
    assert props is not None
    assert len(props) == 2
    assert props[0]["schema:name"] == "plasma_current"
    assert props[1]["schema:name"] == "confinement_mode"


def test_schema_namespace_in_context():
    experiment = Experiment(id="1", facility_name="D")
    ld = map_experiment_to_dcat(experiment, BASE)
    assert ld["@context"]["schema"] == "https://schema.org/"


def test_scientific_metadata_helper_emits_time_extent_from_object():
    """A time-axis extent emits a W3C Time interval node under time:hasTime."""
    props = [
        ScientificProperty(
            name="confinement_mode",
            value="H-mode",
            extent=Extent(dimension="time", start=1.0, end=2.0, unit="s"),
        )
    ]
    result = _map_scientific_metadata_to_jsonld(props)
    interval = result[0]["time:hasTime"]
    assert interval["@type"] == "time:Interval"

    beginning = interval["time:hasBeginning"]
    assert beginning["@type"] == "time:Instant"
    begin_pos = beginning["time:inTimePosition"]
    assert begin_pos["@type"] == "time:TimePosition"
    assert begin_pos["time:numericPosition"] == 1.0
    assert begin_pos["time:unitType"] == {"@id": "time:unitSecond"}

    end_pos = interval["time:hasEnd"]["time:inTimePosition"]
    assert end_pos["time:numericPosition"] == 2.0
    assert end_pos["time:unitType"] == {"@id": "time:unitSecond"}


def test_scientific_metadata_helper_emits_time_extent_from_dict():
    raw = [
        {
            "name": "disruption",
            "value": True,
            "extent": {"dimension": "time", "start": 0.5, "unit": "s"},
        }
    ]
    result = _map_scientific_metadata_to_jsonld(raw)
    interval = result[0]["time:hasTime"]
    assert interval["@type"] == "time:Interval"
    begin_pos = interval["time:hasBeginning"]["time:inTimePosition"]
    assert begin_pos["time:numericPosition"] == 0.5
    assert begin_pos["time:unitType"] == {"@id": "time:unitSecond"}
    # end is None (a point) -> no time:hasEnd
    assert "time:hasEnd" not in interval


def test_scientific_metadata_helper_time_no_unit_omits_unit_type():
    """A time extent with no unit emits a numeric position but no unit type."""
    raw = [
        {
            "name": "disruption",
            "value": True,
            "extent": {"dimension": "time", "start": 3.4},
        }
    ]
    result = _map_scientific_metadata_to_jsonld(raw)
    begin_pos = result[0]["time:hasTime"]["time:hasBeginning"]["time:inTimePosition"]
    assert begin_pos["time:numericPosition"] == 3.4
    assert "time:unitType" not in begin_pos
    assert "schema:unitText" not in begin_pos


def test_scientific_metadata_helper_non_second_unit_falls_back():
    """A sub-second unit (no W3C Time individual) falls back to schema:unitText."""
    raw = [
        {
            "name": "elm",
            "value": True,
            "extent": {"dimension": "time", "start": 12.0, "unit": "ms"},
        }
    ]
    result = _map_scientific_metadata_to_jsonld(raw)
    begin_pos = result[0]["time:hasTime"]["time:hasBeginning"]["time:inTimePosition"]
    assert begin_pos["time:numericPosition"] == 12.0
    assert "time:unitType" not in begin_pos
    assert begin_pos["schema:unitText"] == "ms"


def test_scientific_metadata_helper_non_second_w3c_unit_is_typed():
    """A non-second unit that W3C Time *does* define maps to its individual."""
    raw = [
        {
            "name": "flat_top",
            "value": True,
            "extent": {"dimension": "time", "start": 3.0, "unit": "h"},
        }
    ]
    result = _map_scientific_metadata_to_jsonld(raw)
    begin_pos = result[0]["time:hasTime"]["time:hasBeginning"]["time:inTimePosition"]
    assert begin_pos["time:unitType"] == {"@id": "time:unitHour"}
    assert "schema:unitText" not in begin_pos


def test_scientific_metadata_helper_non_time_extent_is_numeric_range():
    """A non-time extent projects to a numeric range under schema:valueReference."""
    props = [
        ScientificProperty(
            name="mode",
            value="n=1 tearing",
            extent=Extent(dimension="frequency", start=8000, end=12000, unit="Hz"),
        )
    ]
    result = _map_scientific_metadata_to_jsonld(props)
    assert "time:hasTime" not in result[0]
    ref = result[0]["schema:valueReference"]
    assert ref["@type"] == "schema:PropertyValue"
    assert ref["schema:name"] == "frequency"
    assert ref["schema:minValue"] == 8000
    assert ref["schema:maxValue"] == 12000
    assert ref["schema:unitText"] == "Hz"


def test_scientific_metadata_helper_non_time_point_uses_value():
    """A non-time point extent (end None) uses schema:value, not min/max."""
    raw = [
        {
            "name": "spot",
            "value": True,
            "extent": {"dimension": "x", "start": 128, "unit": "px"},
        }
    ]
    result = _map_scientific_metadata_to_jsonld(raw)
    ref = result[0]["schema:valueReference"]
    assert ref["schema:value"] == 128
    assert "schema:minValue" not in ref
    assert ref["schema:unitText"] == "px"


def test_scientific_metadata_helper_omits_extent_when_absent():
    """Scalar properties (no extent) are unchanged; no localisation keys."""
    props = [ScientificProperty(name="plasma_current", value=0.8, unit="MA")]
    result = _map_scientific_metadata_to_jsonld(props)
    assert "time:hasTime" not in result[0]
    assert "schema:valueReference" not in result[0]


def test_time_namespace_in_context():
    experiment = Experiment(id="1", facility_name="D")
    ld = map_experiment_to_dcat(experiment, BASE)
    assert ld["@context"]["time"] == "http://www.w3.org/2006/time#"


def test_experiment_is_a_catalog_carrying_no_distribution():
    """An experiment groups data, it does not hold any.

    ``dcat:Catalog`` is a kind of ``dcat:Dataset`` in DCAT 3, so an experiment keeps
    every field it had before. What it must not have is a distribution, because
    an experiment has nothing to download.
    """
    experiment = Experiment(id="30420", facility_name="MAST", creator="MAST Team")

    ld = resource(map_experiment_to_dcat(experiment, BASE))

    assert ld["@type"] == "dcat:Catalog"
    assert "dcat:distribution" not in ld
    # There can be any number of datasets in an experiment, so they are not listed here.
    assert "dcat:dataset" not in ld
    # Properties valid on a Dataset remain valid on a Catalog.
    assert ld["creator"] == "MAST Team"


def test_an_experiment_is_titled_in_its_facilitys_word():
    facility = Facility(name="mast", experiment_label="shot")
    experiment = Experiment(id="30420", facility_name="mast", facility=facility)

    ld = resource(map_experiment_to_dcat(experiment, BASE))

    assert ld["title"] == "Shot 30420"


def test_a_group_publishes_the_properties_inside_it_under_its_value():
    """A stored group carries "value": null, which is not published."""
    stored = [
        {
            "name": "nbi",
            "value": None,
            "description": "Neutral beam heating.",
            "properties": [
                {
                    "name": "beam",
                    "value": None,
                    "properties": [
                        {"name": "source", "value": "SS", "properties": None},
                        {
                            "name": "power",
                            "value": 1.6,
                            "unit": "MW",
                            "properties": None,
                        },
                    ],
                }
            ],
        }
    ]
    nbi = _map_scientific_metadata_to_jsonld(stored)[0]

    assert nbi["schema:name"] == "nbi"
    assert nbi["schema:description"] == "Neutral beam heating."
    assert "schema:unitText" not in nbi
    beam = nbi["schema:value"][0]
    assert beam["@type"] == "schema:PropertyValue"
    assert beam["schema:name"] == "beam"
    assert beam["schema:value"] == [
        {
            "@type": "schema:PropertyValue",
            "schema:name": "source",
            "schema:value": "SS",
        },
        {
            "@type": "schema:PropertyValue",
            "schema:name": "power",
            "schema:value": 1.6,
            "schema:unitText": "MW",
        },
    ]


def test_a_repeated_group_publishes_a_node_for_each_instance():
    props = [
        ScientificProperty(
            name="beam",
            properties=[
                ScientificProperty(name="source", value="SS"),
                ScientificProperty(name="power", value=1.6, unit="MW"),
            ],
        ),
        ScientificProperty(
            name="beam",
            properties=[
                ScientificProperty(name="source", value="SW"),
                ScientificProperty(name="power", value=1.4, unit="MW"),
            ],
        ),
    ]
    result = _map_scientific_metadata_to_jsonld(props)

    assert len(result) == 2
    assert result[0]["schema:value"][0]["schema:value"] == "SS"
    assert result[0]["schema:value"][1]["schema:value"] == 1.6
    assert result[1]["schema:value"][0]["schema:value"] == "SW"
    assert result[1]["schema:value"][1]["schema:value"] == 1.4


def test_a_group_extent_localises_the_group():
    """Its extent covers the properties inside it, which carry none."""
    props = [
        ScientificProperty(
            name="elm",
            extent=Extent(dimension="time", start=0.20, end=0.45, unit="s"),
            properties=[
                ScientificProperty(name="count", value=14),
                ScientificProperty(name="frequency", value=56, unit="Hz"),
            ],
        )
    ]
    elm = _map_scientific_metadata_to_jsonld(props)[0]

    interval = elm["time:hasTime"]
    assert (
        interval["time:hasBeginning"]["time:inTimePosition"]["time:numericPosition"]
        == 0.20
    )
    assert (
        interval["time:hasEnd"]["time:inTimePosition"]["time:numericPosition"] == 0.45
    )
    assert "time:hasTime" not in elm["schema:value"][0]
    assert "time:hasTime" not in elm["schema:value"][1]


def test_a_group_expands_to_property_value_nodes_not_literals():
    """A JSON-LD processor reads the nested properties as nodes it can query."""
    experiment = Experiment(
        id="30421",
        facility_name="MAST",
        scientific_metadata=[
            ScientificProperty(
                name="nbi",
                properties=[ScientificProperty(name="source", value="SS")],
            )
        ],
    )
    expanded = jsonld.expand(map_experiment_to_dcat(experiment, BASE))
    experiment_node = next(
        node for node in expanded if "https://schema.org/additionalProperty" in node
    )
    nbi = experiment_node["https://schema.org/additionalProperty"][0]
    source = nbi["https://schema.org/value"][0]

    assert source["@type"] == ["https://schema.org/PropertyValue"]
    assert source["https://schema.org/name"] == [{"@value": "source"}]
    assert source["https://schema.org/value"] == [{"@value": "SS"}]
