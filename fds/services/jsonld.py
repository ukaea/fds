from collections.abc import Container, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from fds.models.activity import AgentRole
from fds.models.collection import Collection, CollectionRead
from fds.models.dataset import Dataset, DatasetRead
from fds.models.distribution import Distribution
from fds.models.experiment import Experiment, ExperimentRead
from fds.models.facility import Facility, FacilityRead
from fds.models.source import Source, SourceKind
from fds.services.identifiers import Identifiers

if TYPE_CHECKING:
    from fds.models.activity import Activity

# Placeholder namespace for the Fusion Energy Lexicon (FuEL), still in
# development. FuEL supplies the SKOS role concepts used as ``dcat:hadRole`` on a
# ``dcat:qualifiedRelation``, and as ``prov:hadRole`` on qualified usages and
# associations. Swap this single constant for the canonical FuEL URI once it is
# published.
FUEL_NAMESPACE = "https://w3id.org/fuel/ns#"

# FuEL role concepts marking a qualified relation's reference kind.
FUEL_GEOMETRY_ROLE = "fuel:geometry"
FUEL_CALIBRATION_ROLE = "fuel:calibration"
FUEL_ANNOTATION_ROLE = "fuel:annotation"

# FuEL role concepts qualifying a prov:Usage: how the activity used the entity.
FUEL_INPUT_ROLE = "fuel:input"
FUEL_INSTRUMENT_ROLE = "fuel:instrument"

# FuEL role concepts qualifying a prov:Association: the agent's function in the Activity.
FUEL_EXECUTOR_ROLE = "fuel:executor"
FUEL_ORCHESTRATOR_ROLE = "fuel:orchestrator"

_FUEL_ROLE_BY_AGENT_ROLE = {
    AgentRole.EXECUTOR: FUEL_EXECUTOR_ROLE,
    AgentRole.ORCHESTRATOR: FUEL_ORCHESTRATOR_ROLE,
}

_AGENT_TYPE_BY_KIND = {
    SourceKind.SOFTWARE: "prov:SoftwareAgent",
    SourceKind.PERSON: "prov:Person",
    SourceKind.ORGANIZATION: "prov:Organization",
}

METADATA_CONTEXT = {
    "dcat": "http://www.w3.org/ns/dcat#",
    "dct": "http://purl.org/dc/terms/",
    "prov": "http://www.w3.org/ns/prov#",
    "fuel": FUEL_NAMESPACE,
    "schema": "https://schema.org/",
    "time": "http://www.w3.org/2006/time#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "dqv": "http://www.w3.org/ns/dqv#",
    "foaf": "http://xmlns.com/foaf/0.1/",
    "oa": "http://www.w3.org/ns/oa#",
    "adms": "http://www.w3.org/ns/adms#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
    "title": "dct:title",
    "description": "dct:description",
    "publisher": "dct:publisher",
    "identifier": "dct:identifier",
    "issued": {"@id": "dct:issued", "@type": "xsd:dateTime"},
    "modified": {"@id": "dct:modified", "@type": "xsd:dateTime"},
    "creator": "dct:creator",
    "startDate": {"@id": "dcat:startDate", "@type": "xsd:dateTime"},
    "endDate": {"@id": "dcat:endDate", "@type": "xsd:dateTime"},
    "keywords": "dcat:keyword",
    "license": "dct:license",
    "version": "dcat:version",
    "accessRights": "dct:accessRights",
    "dataset": {"@id": "dcat:dataset", "@type": "@id"},
    "service": {"@id": "dcat:service", "@type": "@id"},
    "catalog": {"@id": "dcat:catalog", "@type": "@id"},
    "mediaType": "dcat:mediaType",
    "format": "dct:format",
    "prov:value": {"@id": "prov:value", "@type": "@json"},
}


def generate_context() -> dict[str, Any]:
    """
    Returns the JSON-LD @context for FDS metadata.
    """
    return METADATA_CONTEXT


def _build_used(
    activity: "Activity",
    base_url: str,
    inputs: "Sequence[Dataset]",
    sources: Container[int],
) -> tuple[list[Any], list[Any]]:
    """Build the ``prov:used`` shortcut list and ``prov:qualifiedUsage`` detail.

    ``inputs`` are the Activity's input datasets the caller may read, as the caller
    resolved them, and ``sources`` the ids of the Sources the caller may read; the
    rest are left out.

    Two kinds of used entity:
    - input datasets → ``prov:hadRole = fuel:input``
    - instruments (Sources of kind=instrument) → ``prov:hadRole = fuel:instrument``

    Returns ``(used, qualified_usage)``. ``used`` is the plain shortcut list of
    entity references; ``qualified_usage`` carries the role on each.
    """
    names = Identifiers(base_url)
    # (entity @id, FuEL role concept, title). The title saves a reader fetching
    # each entity's own document just to name it.
    entries: list[tuple[str, str, str]] = []
    for ds in inputs:
        entries.append((names.dataset(ds.id), FUEL_INPUT_ROLE, ds.title or ds.name))
    for instrument in getattr(activity, "instruments", None) or []:
        if instrument.id not in sources:
            continue
        entries.append(
            (names.source(instrument.id), FUEL_INSTRUMENT_ROLE, instrument.name)
        )

    used = [
        {"@id": uri, "@type": "prov:Entity", "dct:title": title}
        for uri, _, title in entries
    ]
    qualified_usage = [
        {
            "@type": "prov:Usage",
            "prov:entity": {"@id": uri, "@type": "prov:Entity", "dct:title": title},
            "prov:hadRole": {"@id": role},
        }
        for uri, role, title in entries
    ]
    return used, qualified_usage


def _agent_node(
    source: "Source",
    base_url: str,
    acted_on_behalf_of: list[str] | None = None,
) -> dict[str, Any]:
    """Build a PROV-O agent node for a Source, typed by its kind.

    ``acted_on_behalf_of`` is the list of agent URIs this agent acted on behalf of
    within the activity, emitted as ``prov:actedOnBehalfOf`` when present.
    """
    names = Identifiers(base_url)
    agent_type = _AGENT_TYPE_BY_KIND[source.kind]
    node: dict[str, Any] = {
        "@id": names.source(source.id),
        "@type": agent_type,
        "dct:title": source.name,
        "dct:description": source.description,
    }
    if source.persistent_identifier:
        node["adms:identifier"] = _persistent_identifier_node(
            source.persistent_identifier
        )
    if acted_on_behalf_of:
        node["prov:actedOnBehalfOf"] = [{"@id": uri} for uri in acted_on_behalf_of]
    return {k: v for k, v in node.items() if v is not None}


def _instrument_node(source: "Source", base_url: str) -> dict[str, Any]:
    """An instrument Source as the ``prov:Entity`` an activity uses.

    It measures but does not act, so it is not an agent.
    """
    names = Identifiers(base_url)
    node: dict[str, Any] = {
        "@id": names.source(source.id),
        "@type": "prov:Entity",
        "dct:title": source.name,
        "dct:description": source.description,
    }
    if source.persistent_identifier:
        node["adms:identifier"] = _persistent_identifier_node(
            source.persistent_identifier
        )
    return {k: v for k, v in node.items() if v is not None}


def _build_associations(
    activity: "Activity", base_url: str, sources: Container[int]
) -> tuple[dict[str, Any] | None, list[Any]]:
    """Build the executor ``prov:wasAssociatedWith`` node and the full
    ``prov:qualifiedAssociation`` list (executor + additional roled agents),
    threading ``prov:actedOnBehalfOf`` onto any agent that delegated.

    Only Sources whose ids are in ``sources``, those the caller may read, appear.
    """
    names = Identifiers(base_url)
    # subordinate source id -> URIs of the agents it acted on behalf of
    behalf: dict[int, list[str]] = {}
    for link in getattr(activity, "delegation_links", None) or []:
        if link.responsible_source not in sources:
            continue
        behalf.setdefault(link.subordinate_source, []).append(
            names.source(link.responsible_source)
        )

    primary: dict[str, Any] | None = None
    qualified: list[Any] = []

    executor: Source | None = getattr(activity, "source", None)
    if executor is not None and executor.id is not None and executor.id in sources:
        primary = _agent_node(
            executor,
            base_url,
            acted_on_behalf_of=behalf.get(executor.id) if executor.id else None,
        )
        association: dict[str, Any] = {
            "@type": "prov:Association",
            "prov:agent": {"@id": primary["@id"]},
            "prov:hadRole": {"@id": FUEL_EXECUTOR_ROLE},
        }
        # The version this Activity used is the plan the executor followed, so
        # it belongs to this association, not to the Source every Activity
        # shares. A
        # blank node: nothing is stored per version.
        if activity.source_version:
            association["prov:hadPlan"] = {
                "@type": "prov:Plan",
                "dcat:version": activity.source_version,
            }
        qualified.append(association)

    for link in getattr(activity, "agent_links", None) or []:
        agent = getattr(link, "source", None)
        if agent is None or agent.id not in sources:
            continue
        qualified.append(
            {
                "@type": "prov:Association",
                "prov:agent": _agent_node(
                    agent,
                    base_url,
                    acted_on_behalf_of=behalf.get(agent.id) if agent.id else None,
                ),
                "prov:hadRole": {"@id": _FUEL_ROLE_BY_AGENT_ROLE[link.role]},
            }
        )

    return primary, qualified


def _derivation_source_node(derivation: Any, base_url: str) -> dict[str, Any]:
    """Build the upstream ``prov:Entity`` of an asserted derivation.

    The upstream is identified as far as the producer could manage. A registered
    dataset resolves to its FDS URI; an identifier that is already a URI, or a
    bare DOI, becomes the ``@id``; any other identifier is carried as
    ``dct:identifier`` on a node with no ``@id``. An upstream that is only
    described is a blank node with just its title and description, which is
    honest about being unresolvable.
    """
    names = Identifiers(base_url)
    node: dict[str, Any] = {"@type": "prov:Entity"}

    if derivation.source_dataset_id is not None:
        node["@id"] = names.dataset(derivation.source_dataset_id)
    elif derivation.source_identifier:
        uri = _as_uri(derivation.source_identifier)
        if uri:
            node["@id"] = uri
        else:
            node["dct:identifier"] = derivation.source_identifier

    if derivation.source_label:
        node["dct:title"] = derivation.source_label
    if derivation.source_description:
        node["dct:description"] = derivation.source_description
    return node


# Compact PID forms expanded to a resolvable URI, keyed by lowercase prefix. Each
# entry is a scheme with a single canonical resolver, so expanding it is a fact
# rather than a guess. ARK is deliberately absent: it has no canonical resolver
# host, only conventions, so FDS would be inventing one.
_PID_RESOLVERS = {
    "doi:": "https://doi.org/",
    "hdl:": "https://hdl.handle.net/",
    "swh:": "https://archive.softwareheritage.org/",
}

# Schemes that are already absolute IRIs and stand as an ``@id`` unchanged. An
# ``@id`` identifies; it need not dereference.
_BARE_URI_SCHEMES = ("urn:",)


def _as_uri(identifier: str) -> str | None:
    """Resolve an identifier to a URI usable as an ``@id``, or None if it is not one.

    Deliberately an allowlist rather than a general ``scheme:rest`` pattern: a
    permissive rule would promote a typo or an unregistered scheme to an ``@id``,
    asserting a resolvability FDS cannot back. Anything unrecognised is better
    recorded verbatim as ``dct:identifier``.
    """
    candidate = identifier.strip()
    if not candidate:
        return None
    if "://" in candidate:
        return candidate

    lowered = candidate.lower()
    if lowered.startswith(_BARE_URI_SCHEMES):
        return candidate
    for prefix, resolver in _PID_RESOLVERS.items():
        if lowered.startswith(prefix):
            # swh: keeps its scheme in the path; doi:/hdl: do not.
            suffix = candidate if prefix == "swh:" else candidate[len(prefix) :]
            return f"{resolver}{suffix}"
    # A bare DOI: the "10." prefix range belongs to DOI alone, so this is
    # unambiguous. Bare Handles are not, so they need the hdl: prefix.
    if candidate.startswith("10."):
        return f"https://doi.org/{candidate}"
    return None


def _persistent_identifier_node(identifier: str) -> dict[str, Any]:
    """A registered persistent identifier as an ``adms:Identifier``.

    ``dct:identifier`` stays the record's FDS identifier, as DCAT-AP has it. The
    value is a full URI where its scheme has a canonical resolver, and as given
    otherwise rather than a guessed link.
    """
    uri = _as_uri(identifier)
    notation: str | dict[str, str] = (
        {"@value": uri, "@type": "xsd:anyURI"} if uri else identifier
    )
    return {"@type": "adms:Identifier", "skos:notation": notation}


def _issued_node(issued: date) -> dict[str, str]:
    """When the resource itself was published, as ``dct:issued``.

    Typed as a date, unlike the catalogue record's ``issued``, which is when FDS
    listed it.
    """
    return {"@value": issued.isoformat(), "@type": "xsd:date"}


def _generated_at(activity: "Activity") -> dict[str, str] | None:
    """When the resource was generated: the end of the activity that produced it.

    Stated on the resource itself so a reader need not open the activity, and
    derived rather than stored so the two cannot disagree.
    """
    if not activity.ended_at:
        return None
    return {"@value": activity.ended_at.isoformat(), "@type": "xsd:dateTime"}


def _map_scientific_metadata_to_jsonld(metadata: list[Any]) -> list[dict[str, Any]]:
    """Each property as a ``schema:PropertyValue``, nesting a group's properties.

    A group publishes its name, description and extent as a property with a
    value does, and the properties inside it as ``schema:PropertyValue`` nodes
    under ``schema:value``, whose range includes ``schema:StructuredValue``. A
    repeated group stays one node per instance, so what each holds stays
    together. The path FDS filters by is not published in
    ``schema:propertyID``, which names the vocabulary term a property stands
    for.
    """
    result = []
    for prop in metadata:
        name = prop["name"] if isinstance(prop, dict) else prop.name
        value = prop.get("value") if isinstance(prop, dict) else prop.value
        unit = prop.get("unit") if isinstance(prop, dict) else prop.unit
        desc = prop.get("description") if isinstance(prop, dict) else prop.description
        extent = prop.get("extent") if isinstance(prop, dict) else prop.extent
        inside = prop.get("properties") if isinstance(prop, dict) else prop.properties
        node: dict[str, Any] = {
            "@type": "schema:PropertyValue",
            "schema:name": name,
            "schema:value": (
                value if inside is None else _map_scientific_metadata_to_jsonld(inside)
            ),
        }
        if unit is not None:
            node["schema:unitText"] = unit
        if desc is not None:
            node["schema:description"] = desc
        if extent is not None:
            _apply_extent_to_node(node, extent)
        result.append(node)
    return result


# Unit strings that map to a W3C Time TemporalUnit individual. W3C Time defines
# individuals down to the second only, so sub-second units (ms/us/ns) have none
# and fall back to schema:unitText on the time:TimePosition.
_W3C_TEMPORAL_UNIT = {
    "s": "time:unitSecond",
    "min": "time:unitMinute",
    "h": "time:unitHour",
    "d": "time:unitDay",
    "wk": "time:unitWeek",
    "mo": "time:unitMonth",
    "yr": "time:unitYear",
}


def _extent_fields(extent: Any) -> tuple[str, float, float | None, str | None]:
    """Read ``(dimension, start, end, unit)`` from an ``Extent`` dict or model."""
    if isinstance(extent, dict):
        return (
            extent["dimension"],
            extent["start"],
            extent.get("end"),
            extent.get("unit"),
        )
    return extent.dimension, extent.start, extent.end, extent.unit


def _apply_extent_to_node(node: dict[str, Any], extent: Any) -> None:
    """Localise a ``schema:PropertyValue`` node with a 1D ``Extent``.

    A ``time`` dimension projects to a W3C Time ``time:Interval`` via
    ``time:hasTime``; any other dimension projects to a generic numeric range
    under ``schema:valueReference``.
    """
    dimension, start, end, unit = _extent_fields(extent)
    if dimension == "time":
        node["time:hasTime"] = _time_interval_node(start, end, unit)
    else:
        node["schema:valueReference"] = _numeric_range_node(dimension, start, end, unit)


def _time_instant(position: float, unit: str | None) -> dict[str, Any]:
    """A ``time:Instant`` at ``position`` on the time axis.

    Carries a ``time:TimePosition`` with ``time:numericPosition`` and, when the
    unit is a known W3C temporal unit, ``time:unitType`` (else ``schema:unitText``
    for a non-standard unit; nothing when no unit is given).
    """
    time_position: dict[str, Any] = {
        "@type": "time:TimePosition",
        "time:numericPosition": position,
    }
    w3c_unit = _W3C_TEMPORAL_UNIT.get(unit) if unit is not None else None
    if w3c_unit is not None:
        time_position["time:unitType"] = {"@id": w3c_unit}
    elif unit is not None:
        time_position["schema:unitText"] = unit
    return {"@type": "time:Instant", "time:inTimePosition": time_position}


def _time_interval_node(
    start: float, end: float | None, unit: str | None
) -> dict[str, Any]:
    """A W3C Time ``time:Interval``; a beginning-only instant when ``end`` is None."""
    node: dict[str, Any] = {
        "@type": "time:Interval",
        "time:hasBeginning": _time_instant(start, unit),
    }
    if end is not None:
        node["time:hasEnd"] = _time_instant(end, unit)
    return node


def _numeric_range_node(
    dimension: str, start: float, end: float | None, unit: str | None
) -> dict[str, Any]:
    """A non-time ``Extent`` as a generic numeric range ``schema:PropertyValue``.

    A range (``end`` given) uses ``schema:minValue``/``schema:maxValue``; a point
    (``end`` None) uses ``schema:value``. The dimension name is ``schema:name``.
    """
    node: dict[str, Any] = {
        "@type": "schema:PropertyValue",
        "schema:name": dimension,
    }
    if end is not None:
        node["schema:minValue"] = start
        node["schema:maxValue"] = end
    else:
        node["schema:value"] = start
    if unit is not None:
        node["schema:unitText"] = unit
    return node


def _with_catalog_record(node: dict[str, Any], entry: Any) -> dict[str, Any]:
    """Return ``node`` and FDS's record of it as one document.

    ``created_at`` and ``updated_at`` say when FDS listed the resource and last
    changed its entry, not when the resource was made or changed. They belong to
    a ``dcat:CatalogRecord`` about the resource rather than to the resource.
    """
    resource = {k: v for k, v in node.items() if k != "@context"}
    if "@id" not in resource:
        return node
    created_at = getattr(entry, "created_at", None)
    updated_at = getattr(entry, "updated_at", None)
    record = {
        "@id": f"{resource['@id']}#record",
        "@type": "dcat:CatalogRecord",
        "foaf:primaryTopic": {"@id": resource["@id"]},
        "issued": created_at.isoformat() if created_at else None,
        "modified": updated_at.isoformat() if updated_at else None,
    }
    return {
        "@context": METADATA_CONTEXT,
        "@graph": [resource, {k: v for k, v in record.items() if v is not None}],
    }


def map_catalog_to_dcat(
    facilities: "Sequence[Facility]", base_url: str
) -> dict[str, Any]:
    """Maps the whole of FDS to its root ``dcat:Catalog``, holding ``facilities``."""
    return {
        "@context": generate_context(),
        "@type": "dcat:Catalog",
        "@id": Identifiers(base_url).catalog(),
        "title": "Fusion Data Service Catalog",
        "description": "A centralized catalog for fusion energy data.",
        "publisher": "Fusion Data Service",
        "dcat:catalog": [facility_node(facility, base_url) for facility in facilities],
    }


def map_facility_to_dcat(
    facility: Facility | FacilityRead, base_url: str
) -> dict[str, Any]:
    """Maps a Facility to a ``dcat:Catalog`` document with FDS's record of it."""
    return _with_catalog_record(
        {"@context": METADATA_CONTEXT, **facility_node(facility, base_url)}, facility
    )


def facility_node(facility: Facility | FacilityRead, base_url: str) -> dict[str, Any]:
    """The Facility's ``dcat:Catalog`` node alone, for embedding in another document."""
    names = Identifiers(base_url)
    facility_uri = names.facility(facility.name)

    data = {
        "@type": "dcat:Catalog",
        "@id": facility_uri,
        "title": facility.title or f"Facility: {facility.name}",
        "description": facility.description
        or f"Data catalog for facility {facility.name}",
        "identifier": facility.name,
        "publisher": facility.publisher,
        "creator": facility.creator,
    }
    if facility.persistent_identifier:
        data["adms:identifier"] = _persistent_identifier_node(
            facility.persistent_identifier
        )

    return {k: v for k, v in data.items() if v is not None}


def map_experiment_to_dcat(
    experiment: Experiment | ExperimentRead,
    base_url: str,
    annotations: "list[DatasetRead] | None" = None,
) -> dict[str, Any]:
    """Maps an Experiment to a ``dcat:Catalog`` JSON-LD document.

    An experiment holds no data itself. The data sits in the Datasets and Collections
    that carry its ``experiment_id``. ``dcat:Dataset`` would promise something to download.
    ``dcat:Catalog`` is a kind of ``dcat:Dataset`` in DCAT 3, so every field set
    below is still allowed on it.

    This document does not list the experiment's datasets. You find those by asking
    for datasets with that ``experiment_id``, there can be any number of them, and the
    Facility catalog does not list its contents either.
    """
    names = Identifiers(base_url)
    # ExperimentRead types facility_name as optional though an experiment cannot exist without
    # one, it being half the primary key. Guarded so a malformed read model
    # cannot mint an identifier naming a facility called "None".
    experiment_uri = (
        names.experiment(experiment.facility_name, experiment.id)
        if experiment.facility_name
        else None
    )
    # The title is for people, so it uses the facility's word for an experiment.
    experiment_label = (
        experiment.facility.experiment_label if experiment.facility else "experiment"
    )
    data: dict[str, Any] = {
        "@context": METADATA_CONTEXT,
        "@type": "dcat:Catalog",
        "@id": experiment_uri,
        "title": f"{experiment_label.capitalize()} {experiment.id}",
        "description": experiment.description,
        "identifier": experiment.id,
        "publisher": experiment.publisher,
        "creator": experiment.creator,
    }
    if experiment.persistent_identifier:
        data["adms:identifier"] = _persistent_identifier_node(
            experiment.persistent_identifier
        )
    if experiment.issued:
        data["dct:issued"] = _issued_node(experiment.issued)
    # dct:temporal → dct:PeriodOfTime. Emit a closed period when an end is known or
    # derivable from the duration; otherwise an open period (start only).
    if experiment.started_at:
        end = experiment.ended_at
        if end is None and experiment.duration is not None:
            end = experiment.started_at + timedelta(seconds=experiment.duration)
        period: dict[str, Any] = {
            "@type": "dct:PeriodOfTime",
            "startDate": experiment.started_at.isoformat(),
        }
        if end is not None:
            period["endDate"] = end.isoformat()
        data["dct:temporal"] = period
    if experiment.access_level:
        data["accessRights"] = experiment.access_level.value
    sci_meta = getattr(experiment, "scientific_metadata", None)
    if sci_meta:
        data["schema:additionalProperty"] = _map_scientific_metadata_to_jsonld(sci_meta)
    resolved_annotations: list[Any] = (
        annotations
        if annotations is not None
        else getattr(experiment, "annotations", None)
    ) or []
    if resolved_annotations:
        data["dcat:qualifiedRelation"] = [
            _qualified_relation(version, FUEL_ANNOTATION_ROLE, base_url)
            for version in resolved_annotations
        ]
    return _with_catalog_record(
        {k: v for k, v in data.items() if v is not None}, experiment
    )


def map_dataset_to_dcat(
    dataset: Dataset | DatasetRead,
    base_url: str,
    geometry: "list[DatasetRead] | None" = None,
    calibration: "list[DatasetRead] | None" = None,
    annotations: "list[DatasetRead] | None" = None,
    activity_inputs: "Sequence[Dataset]" = (),
    replaces: Sequence[int] | None = None,
    replaced_by: Sequence[int] | None = None,
    activity_sources: Container[int] = frozenset(),
) -> dict[str, Any]:
    """Maps a Dataset to a ``dcat:Dataset`` document with FDS's record of it."""
    node = dataset_node(
        dataset,
        base_url,
        geometry,
        calibration,
        annotations,
        activity_inputs,
        replaces,
        replaced_by,
        activity_sources,
    )
    return _with_catalog_record({"@context": METADATA_CONTEXT, **node}, dataset)


def dataset_node(
    dataset: Dataset | DatasetRead,
    base_url: str,
    geometry: "list[DatasetRead] | None" = None,
    calibration: "list[DatasetRead] | None" = None,
    annotations: "list[DatasetRead] | None" = None,
    activity_inputs: "Sequence[Dataset]" = (),
    replaces: Sequence[int] | None = None,
    replaced_by: Sequence[int] | None = None,
    activity_sources: Container[int] = frozenset(),
) -> dict[str, Any]:
    """
    The Dataset's ``dcat:Dataset`` node alone, for a listing of datasets.

    ``activity_inputs`` are the input datasets of the Activity that generated it
    which the caller may read, and ``activity_sources`` the ids of its Sources
    the caller may read. The Activity's other inputs and Sources are left out
    of its embedded node.

    ``replaces`` are the ids of the datasets it replaces, published as
    ``dct:replaces``, and ``replaced_by`` those replacing it that the caller may
    read, published as ``dct:isReplacedBy``. Either falls back to the field of
    the same name on a ``DatasetRead``.

    ``geometry`` / ``calibration`` supply resolved reference versions when the
    source object does not itself carry them (e.g. an ORM ``Dataset``). Both link
    via a ``dcat:qualifiedRelation`` carrying a FuEL role — ``fuel:geometry`` or
    ``fuel:calibration`` (calibration one per chain stage, in order).
    """
    names = Identifiers(base_url)
    dataset_uri = (
        names.dataset(dataset.id) if hasattr(dataset, "id") and dataset.id else None
    )

    data: dict[str, Any] = {
        "@type": "dcat:Dataset",
        "@id": dataset_uri,
        "title": dataset.title or dataset.name,
        "description": dataset.description,
        "identifier": str(dataset.id) if hasattr(dataset, "id") else dataset.name,
        "publisher": dataset.publisher,
        "creator": dataset.creator,
        "keywords": dataset.keywords.split(",") if dataset.keywords else [],
        "license": dataset.license,
        "version": dataset.version,
        # The facility and experiment the dataset is filed under, as plain names rather
        # than links, so that other catalogues can filter on them whatever
        # addresses they give facilities and experiments.
        "fuel:facility": dataset.facility_name,
        "fuel:experiment": dataset.experiment_id,
    }

    if dataset.persistent_identifier:
        data["adms:identifier"] = _persistent_identifier_node(
            dataset.persistent_identifier
        )
    if dataset.issued:
        data["dct:issued"] = _issued_node(dataset.issued)

    if replaces is None:
        replaces = getattr(dataset, "replaces", None)
    if replaces:
        data["dct:replaces"] = [{"@id": names.dataset(i)} for i in replaces]
    if replaced_by is None:
        replaced_by = getattr(dataset, "replaced_by", None)
    if replaced_by:
        data["dct:isReplacedBy"] = [{"@id": names.dataset(i)} for i in replaced_by]

    if dataset.access_level:
        data["accessRights"] = dataset.access_level.value

    if dataset.quality_flag:
        data["dqv:hasQualityAnnotation"] = {
            "@type": "dqv:QualityAnnotation",
            "oa:motivatedBy": {"@id": "dqv:qualityAssessment"},
            "oa:hasBody": dataset.quality_flag,
        }

    # dct:temporal → dct:PeriodOfTime
    if dataset.temporal_start or dataset.temporal_end:
        period: dict[str, Any] = {"@type": "dct:PeriodOfTime"}
        if dataset.temporal_start:
            period["startDate"] = dataset.temporal_start.isoformat()
        if dataset.temporal_end:
            period["endDate"] = dataset.temporal_end.isoformat()
        data["dct:temporal"] = period

    # DCAT Distribution mapping
    distributions: list[Distribution] = getattr(dataset, "distributions", []) or []
    if distributions:
        dist_nodes = []
        for dist in distributions:
            node: dict[str, Any] = {"@type": "dcat:Distribution"}
            if dist.ref:
                # The bare URL leads to whatever the store holds now, not to this
                # distribution's data, so it is not published as a download.
                # Readers go through FDS, which gives the ref, and the ref is
                # carried as the version of the data the distribution holds.
                node["dcat:accessURL"] = dataset_uri
                node["schema:version"] = dist.ref
            elif dist.url.startswith(("http://", "https://")):
                # Public HTTPS: accessURL = downloadURL = the URL
                node["dcat:accessURL"] = dist.url
                node["dcat:downloadURL"] = dist.url
            else:
                # Cloud storage: accessURL = FDS credential-vending endpoint, downloadURL = raw URI
                node["dcat:accessURL"] = dataset_uri
                node["dcat:downloadURL"] = dist.url
            if dist.media_type:
                node["dcat:mediaType"] = dist.media_type
            if dist.format:
                node["dct:format"] = dist.format
            if dist.conforms_to:
                node["dct:conformsTo"] = {"@id": dist.conforms_to}
            dist_nodes.append(node)
        data["dcat:distribution"] = dist_nodes
        # Convenience shorthand: downloadURL of the default distribution (HTTP/S only)
        default = next((d for d in distributions if d.default_distribution), None)
        if (
            default
            and not default.ref
            and default.url.startswith(("http://", "https://"))
        ):
            data["dcat:downloadURL"] = default.url

    # PROV-O Mapping (Provenance)
    # Embed the Activity as prov:wasGeneratedBy if the relationship is loaded
    activity: Activity | None = getattr(dataset, "activity", None)
    if activity:
        data["prov:wasGeneratedBy"] = _build_activity_node(
            activity, base_url, activity_inputs, activity_sources
        )
        data["prov:generatedAtTime"] = _generated_at(activity)

    derivations = getattr(dataset, "derivations", None) or []
    if derivations:
        data["prov:wasDerivedFrom"] = [
            _derivation_source_node(d, base_url) for d in derivations
        ]
        if activity:
            activity_uri = names.activity(activity.id)
            data["prov:qualifiedDerivation"] = [
                {
                    "@type": "prov:Derivation",
                    "prov:entity": _derivation_source_node(d, base_url),
                    "prov:hadActivity": {"@id": activity_uri},
                }
                for d in derivations
            ]

    sci_meta = getattr(dataset, "scientific_metadata", None)
    if sci_meta:
        data["schema:additionalProperty"] = _map_scientific_metadata_to_jsonld(sci_meta)

    # Link resolved reference versions as qualified relations, each tagged with its
    # FuEL role: geometry via fuel:geometry, calibration (in stage order) via
    # fuel:calibration. Both kinds share the one dcat:qualifiedRelation array.
    resolved_geometry: list[Any] = (
        geometry if geometry is not None else getattr(dataset, "geometry", None)
    ) or []
    resolved_calibration: list[Any] = (
        calibration
        if calibration is not None
        else getattr(dataset, "calibration", None)
    ) or []
    resolved_annotations: list[Any] = (
        annotations
        if annotations is not None
        else getattr(dataset, "annotations", None)
    ) or []
    qualified_relations = (
        [
            _qualified_relation(version, FUEL_GEOMETRY_ROLE, base_url)
            for version in resolved_geometry
        ]
        + [
            _qualified_relation(version, FUEL_CALIBRATION_ROLE, base_url)
            for version in resolved_calibration
        ]
        + [
            _qualified_relation(version, FUEL_ANNOTATION_ROLE, base_url)
            for version in resolved_annotations
        ]
    )
    if qualified_relations:
        data["dcat:qualifiedRelation"] = qualified_relations

    return {k: v for k, v in data.items() if v is not None}


def map_source_to_dcat(source: "Source", base_url: str) -> dict[str, Any]:
    """A Source as a standalone PROV-O document.

    The same node that is embedded in the provenance of anything this Source
    produced or measured, given a context so that the identifier FDS publishes
    for it resolves to a description rather than to nothing.
    """
    node = (
        _instrument_node(source, base_url)
        if source.kind is SourceKind.INSTRUMENT
        else _agent_node(source, base_url)
    )
    return {"@context": METADATA_CONTEXT, **node}


def map_activity_to_dcat(
    activity: "Activity",
    base_url: str,
    *,
    inputs: "Sequence[Dataset]",
    sources: Container[int],
) -> dict[str, Any]:
    """An Activity as a standalone PROV-O activity document.

    As with a Source, this is the node embedded elsewhere, given a context and
    its own identifier so the published identifier resolves. ``inputs`` are the
    input datasets the caller may read, and ``sources`` the ids of the Sources
    the caller may read.
    """
    names = Identifiers(base_url)
    return {
        "@context": METADATA_CONTEXT,
        "@id": names.activity(activity.id),
        **_build_activity_node(activity, base_url, inputs, sources),
    }


def _build_activity_node(
    activity: "Activity",
    base_url: str,
    inputs: "Sequence[Dataset]",
    sources: Container[int],
) -> dict[str, Any]:
    """Build the embedded ``prov:Activity`` node, listing ``inputs`` as used and
    only the Sources whose ids are in ``sources``."""
    prov_node: dict[str, Any] = {
        "@type": "prov:Activity",
        "prov:type": activity.activity_type,
    }
    if activity.id:
        prov_node["@id"] = Identifiers(base_url).activity(activity.id)
    primary, qualified = _build_associations(activity, base_url, sources)
    if primary:
        prov_node["prov:wasAssociatedWith"] = primary
    if qualified:
        prov_node["prov:qualifiedAssociation"] = qualified
    if activity.started_at:
        prov_node["prov:startedAtTime"] = activity.started_at.isoformat()
    if activity.ended_at:
        prov_node["prov:endedAtTime"] = activity.ended_at.isoformat()
    if activity.parameters:
        prov_node["prov:value"] = activity.parameters
    used, qualified_usage = _build_used(activity, base_url, inputs, sources)
    if used:
        prov_node["prov:used"] = used
        prov_node["prov:qualifiedUsage"] = qualified_usage
    return prov_node


def _qualified_relation(
    version: "DatasetRead", role: str, base_url: str
) -> dict[str, Any]:
    """A resolved reference version as a dcat:Relationship carrying its FuEL role."""
    return {
        "@type": "dcat:Relationship",
        "dcat:hadRole": {"@id": role},
        "dct:relation": _map_reference_version(version, base_url),
    }


def _map_reference_version(version: "DatasetRead", base_url: str) -> dict[str, Any]:
    """A resolved reference version (geometry or calibration) as a linked node."""
    names = Identifiers(base_url)
    node: dict[str, Any] = {
        "@id": names.dataset(version.id),
        "@type": "dcat:Dataset",
        "dct:title": version.title or version.name,
    }
    coverage = getattr(version, "applies_to", None)
    period = _coverage_to_period(coverage)
    if period is not None:
        node["dct:temporal"] = period
    return node


def _coverage_to_period(coverage: Any) -> dict[str, Any] | None:
    """Map a coverage's date ranges to a dct:PeriodOfTime, if it has any."""
    if coverage is None:
        return None
    date_ranges = (
        coverage.get("date_ranges")
        if isinstance(coverage, dict)
        else getattr(coverage, "date_ranges", None)
    )
    if not date_ranges:
        return None
    first = date_ranges[0]
    from_date = first["from_date"] if isinstance(first, dict) else first.from_date
    to_date = first.get("to_date") if isinstance(first, dict) else first.to_date
    if isinstance(from_date, str):
        start = from_date
    else:
        start = from_date.isoformat()
    period: dict[str, Any] = {"@type": "dct:PeriodOfTime", "startDate": start}
    if to_date is not None:
        period["endDate"] = to_date if isinstance(to_date, str) else to_date.isoformat()
    return period


def map_collection_to_dcat(
    collection: Collection | CollectionRead,
    base_url: str,
    *,
    datasets: Sequence[Dataset],
    child_collections: Sequence[Collection],
    activity_inputs: Sequence[Dataset] = (),
    activity_sources: Container[int] = frozenset(),
    replaces: Sequence[int] = (),
    replaced_by: Sequence[int] = (),
) -> dict[str, Any]:
    """Maps a Collection to a document with FDS's record of it."""
    node = collection_node(
        collection,
        base_url,
        datasets=datasets,
        child_collections=child_collections,
        activity_inputs=activity_inputs,
        activity_sources=activity_sources,
        replaces=replaces,
        replaced_by=replaced_by,
    )
    return _with_catalog_record({"@context": METADATA_CONTEXT, **node}, collection)


def collection_node(
    collection: Collection | CollectionRead,
    base_url: str,
    *,
    datasets: Sequence[Dataset],
    child_collections: Sequence[Collection],
    activity_inputs: Sequence[Dataset] = (),
    activity_sources: Container[int] = frozenset(),
    replaces: Sequence[int] = (),
    replaced_by: Sequence[int] = (),
) -> dict[str, Any]:
    """A Collection's JSON-LD node, typed as both ``dcat:Catalog`` and
    ``prov:Collection``.

    ``replaces`` are the ids of the collections it replaces, published as
    ``dct:replaces``, and ``replaced_by`` those replacing it that the caller may
    read, published as ``dct:isReplacedBy``.

    Member Datasets are serialised as ``dcat:dataset`` references and nested
    child Collections as ``dcat:catalog`` references (``@id`` plus title; the
    full documents live at their own URIs). Every member is additionally linked
    with ``prov:hadMember``, making the collection a well-formed
    ``prov:Collection``. The Activity the collection bundles, if any, is embedded as
    a ``prov:wasGeneratedBy`` node whose inputs are ``activity_inputs`` and whose
    Sources are those in ``activity_sources``: those the caller may read.
    """
    names = Identifiers(base_url)
    collection_id = getattr(collection, "id", None)
    collection_uri = names.collection(collection_id) if collection_id else None

    data: dict[str, Any] = {
        "@type": ["dcat:Catalog", "prov:Collection"],
        "@id": collection_uri,
        "title": collection.title or collection.name,
        "description": collection.description,
        "identifier": str(collection_id) if collection_id else collection.name,
        "publisher": collection.publisher,
        "creator": collection.creator,
    }
    if collection.persistent_identifier:
        data["adms:identifier"] = _persistent_identifier_node(
            collection.persistent_identifier
        )
    if collection.issued:
        data["dct:issued"] = _issued_node(collection.issued)
    if replaces:
        data["dct:replaces"] = [{"@id": names.collection(i)} for i in replaces]
    if replaced_by:
        data["dct:isReplacedBy"] = [{"@id": names.collection(i)} for i in replaced_by]

    if collection.access_level:
        data["accessRights"] = collection.access_level.value

    # Claims about what this collection is: an Activity's outputs where activity_id is
    # set, a selection's criteria otherwise. Same projection as Experiment and Dataset.
    sci_meta = getattr(collection, "scientific_metadata", None)
    if sci_meta:
        data["schema:additionalProperty"] = _map_scientific_metadata_to_jsonld(sci_meta)

    # Collection root → dcat:distribution (DCAT 3: dcat:Catalog is a dcat:Dataset subclass)
    # root_url is the format-agnostic access root for all physical data in this collection.
    root_url: str | None = getattr(collection, "root_url", None)
    if root_url:
        data["dcat:distribution"] = {
            "@type": "dcat:Distribution",
            "dcat:accessURL": root_url,
        }

    # Members (Datasets and nested Collections) are serialised as DCAT
    # references and, in PROV terms, collected via prov:hadMember below.
    member_ids: list[str] = []

    dataset_refs = [
        {
            "@id": names.dataset(ds.id),
            "@type": "dcat:Dataset",
            "dct:title": ds.title or ds.name,
        }
        for ds in datasets
        if ds.id
    ]
    if dataset_refs:
        data["dcat:dataset"] = dataset_refs
        member_ids.extend(ref["@id"] for ref in dataset_refs)

    catalog_refs = [
        {
            "@id": names.collection(c.id),
            "@type": "dcat:Catalog",
            "dct:title": c.title or c.name,
        }
        for c in child_collections
        if c.id
    ]
    if catalog_refs:
        data["dcat:catalog"] = catalog_refs
        member_ids.extend(ref["@id"] for ref in catalog_refs)

    # PROV-O: link every member entity with prov:hadMember (prov:Collection).
    if member_ids:
        data["prov:hadMember"] = [{"@id": uri} for uri in member_ids]

    # PROV-O provenance: embed the producing Activity if present
    activity: Activity | None = getattr(collection, "activity", None)
    if activity:
        data["prov:wasGeneratedBy"] = _build_activity_node(
            activity, base_url, activity_inputs, activity_sources
        )
        data["prov:generatedAtTime"] = _generated_at(activity)

    return {k: v for k, v in data.items() if v is not None}
