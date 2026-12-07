#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "httpx2==2.16.2",
# ]
# ///

import os
import time

import httpx2 as httpx

FDS_API_URL_DEFAULT = "http://localhost:8000/v1"
KC_TOKEN_URL_DEFAULT = "http://localhost:8080/realms/fds/protocol/openid-connect/token"

EXPERIMENT_30420_IDS = [
    "equilibrium",
    "gas_injection",
    "interferometer",
    "magnetics",
    "pf_active",
    "pf_passive",
    "pulse_schedule",
    "soft_x_rays",
    "spectrometer_visible",
    "summary",
    "thomson_scattering",
    "wall",
]
EXPERIMENT_30421_IDS = EXPERIMENT_30420_IDS + ["charge_exchange"]

MAST_U_IDS_GROUPS = [
    "equilibrium",
    "gas_injection",
    "interferometer",
    "magnetics",
    "pf_active",
    "pf_passive",
    "soft_x_rays",
    "spectrometer_visible",
    "thomson_scattering",
]

# Metadata-only fixtures: the tests and the documentation assert on their
# metadata and nothing reads their bytes, so the URLs name a reserved example
# domain rather than a store somebody might expect to reach.
FIXTURE_ENDPOINT = "https://s3.example.org"
IMAS_DD = "https://github.com/iterorganization/IMAS-Data-Dictionary/tree/"

# Experiments 30420 and 30421 are real MAST data, already published openly by STFC.
# FDS registers them where they are rather than copying them in, which is what a
# catalogue is for: this catalogue holds no bytes for these experiments, and a client reading
# them is sent straight to the public store with anonymous credentials.
STFC_ENDPOINT = "https://s3.echo.stfc.ac.uk"
STFC_BUCKET = "mast"


def find(client: httpx.Client, listing: str, **params: str) -> list[dict]:
    """The records ``listing`` holds that match ``params``, such as a ``name``."""
    response = client.get(listing, params=params)
    response.raise_for_status()
    return response.json()


def get_or_create_source(
    client: httpx.Client,
    base_url: str,
    name: str,
    description: str,
    kind: str,
) -> int:
    # The example catalogue is public, so its Sources are too.
    body = {
        "name": name,
        "description": description,
        "kind": kind,
        "access_level": "public",
    }
    resp = client.post(f"{base_url}/sources/", json=body)
    if resp.status_code == 201:
        return resp.json()["id"]
    if resp.status_code == 409:
        return find(client, f"{base_url}/sources/", name=name)[0]["id"]
    resp.raise_for_status()
    raise RuntimeError(f"Unexpected {resp.status_code} creating source {name!r}")


def register_facilities_and_experiments(client: httpx.Client, base_url: str) -> None:
    for facility in [
        {
            "name": "mast",
            "title": "MAST",
            "description": "Mega Ampere Spherical Tokamak (MAST)",
            "type": "tokamak",
            "experiment_label": "shot",
            "access_level": "public",
            # The development realm's mast-writer holds this role.
            "write_roles": ["mast-write"],
        },
        {
            "name": "mastu",
            "title": "MAST Upgrade",
            "description": "Mega Ampere Spherical Tokamak Upgrade (MAST-U)",
            "type": "tokamak",
            "experiment_label": "shot",
            "access_level": "public",
        },
    ]:
        resp = client.post(f"{base_url}/facilities/", json=facility)
        if resp.status_code not in (201, 409):
            resp.raise_for_status()

    # started_at is required for reference-geometry/calibration resolution: experiment-range
    # coverage (e.g. "from experiment 30421 onward") is evaluated against experiment timestamps.
    # Experiment 30421 also carries features on its own axes: two on the time base (an H-mode window and a disruption, in seconds
    # relative to t=0) and one on the frequency axis (an MHD mode). Time is not
    # privileged, so the mode does not fall on the IP-vs-time trace.
    # `elm` is the fourth: its presence and rough window are annotated inline, while the
    # train's individual event times are too many for the catalogue and live in the
    # annotation dataset registered by register_mast_annotations, tied to this annotation by
    # the shared name. Appended last — explore.py indexes the first three by position.
    features_30421 = [
        {
            "name": "confinement_mode",
            "value": "H-mode",
            "extent": {"dimension": "time", "start": 0.20, "end": 0.45, "unit": "s"},
        },
        {
            "name": "disruption",
            "value": True,
            "extent": {"dimension": "time", "start": 0.606, "unit": "s"},
        },
        {
            "name": "mode",
            "value": "n=1 tearing",
            "extent": {
                "dimension": "frequency",
                "start": 12000,
                "end": 18000,
                "unit": "Hz",
            },
        },
        {
            "name": "elm",
            "value": "type-I",
            "description": "ELM train through the H-mode window; event times are in "
            "the elm_times annotation dataset.",
            "extent": {"dimension": "time", "start": 0.205, "end": 0.45, "unit": "s"},
        },
        # A group: each beam's source and power stay together, which two flat
        # lists of sources and powers could not say. Filtered by path, as
        # ?property=nbi.beam.source:SW.
        {
            "name": "nbi",
            "description": "Neutral beam heating, one group per beam line.",
            "properties": [
                {
                    "name": "beam",
                    "properties": [
                        {"name": "source", "value": "SS"},
                        {"name": "power", "value": 1.6, "unit": "MW"},
                    ],
                },
                {
                    "name": "beam",
                    "properties": [
                        {"name": "source", "value": "SW"},
                        {"name": "power", "value": 1.4, "unit": "MW"},
                    ],
                },
            ],
        },
    ]
    # The two MAST-U experiments are a matched pair for catalogue filtering: 50000 ran up in
    # L-mode, transitioned to H-mode and ELMed; 50001 never left L-mode, so has no ELMs
    # to annotate. Both carry an equilibrium dataset, so a filter for "equilibrium
    # datasets from ELMy MAST-U experiments" has something to exclude as well as return.
    #
    # 50000 carries `confinement_mode` twice, which is the ordinary case: a mode holds
    # over a window, not over an experiment. It is also what makes the transition query
    # meaningful, since each annotation is matched against the whole list
    # independently: asking for L-mode and H-mode together finds the experiment that was in
    # both at some point, which is 50000 alone.
    features_50000 = [
        {
            "name": "confinement_mode",
            "value": "L-mode",
            "extent": {"dimension": "time", "start": 0.10, "end": 0.18, "unit": "s"},
        },
        {
            "name": "confinement_mode",
            "value": "H-mode",
            "extent": {"dimension": "time", "start": 0.18, "end": 0.33, "unit": "s"},
        },
        {
            "name": "elm",
            "value": "type-I",
            "extent": {"dimension": "time", "start": 0.19, "end": 0.33, "unit": "s"},
        },
    ]
    features_50001 = [
        {
            "name": "confinement_mode",
            "value": "L-mode",
            "extent": {"dimension": "time", "start": 0.10, "end": 0.29, "unit": "s"},
        },
    ]
    for facility_name, experiment_id, started_at, sci_meta in [
        ("mast", "30420", "2008-04-17T14:23:45", None),
        ("mast", "30421", "2008-04-17T15:41:22", features_30421),
        ("mastu", "50000", None, features_50000),
        ("mastu", "50001", None, features_50001),
    ]:
        experiment = {
            "id": experiment_id,
            "access_level": "public",
            "facility_name": facility_name,
        }
        if started_at is not None:
            experiment["started_at"] = started_at
        if sci_meta is not None:
            experiment["scientific_metadata"] = sci_meta
        resp = client.post(
            f"{base_url}/facilities/{facility_name}/experiments", json=experiment
        )
        if resp.status_code not in (201, 409):
            resp.raise_for_status()


# Annotations on the *data* rather than on the plasma, so a dataset listing has
# something of its own to filter on: the experiment's annotations say what happened in
# the discharge, these say what happened to the recording of it. Both live in
# scientific_metadata and both answer to ?annotation, at their own level.
DATASET_FEATURES_30421 = {
    "thomson_scattering": [
        {
            "name": "laser_dropout",
            "value": True,
            "description": "Laser failed to fire; no profiles in this window.",
            "extent": {"dimension": "time", "start": 0.31, "end": 0.34, "unit": "s"},
        }
    ],
    "soft_x_rays": [
        {
            "name": "saturated_channel",
            "value": "HCAM_12",
            "description": "Channel railed through the disruption.",
            "extent": {"dimension": "time", "start": 0.60, "end": 0.62, "unit": "s"},
        }
    ],
}


def register_mast_datasets(client: httpx.Client, base_url: str) -> None:
    for facility, experiment_id, ids_list in [
        ("mast", "30420", EXPERIMENT_30420_IDS),
        ("mast", "30421", EXPERIMENT_30421_IDS),
    ]:
        for ids_name in ids_list:
            # Skip a dataset the experiment already has. A 409 cannot be relied on: once
            # an Activity is attached to a dataset, posting its name again without
            # one is not a conflict, so the dataset would be registered twice.
            listing = (
                f"{base_url}/facilities/{facility}/experiments/{experiment_id}/datasets"
            )
            if find(client, listing, name=ids_name):
                continue
            meta: dict[str, object] = {
                "name": ids_name,
                "url": (
                    f"s3://{STFC_BUCKET}/level2/shots/{experiment_id}.zarr/{ids_name}"
                ),
                "endpoint_url": STFC_ENDPOINT,
                "access_level": "public",
                "title": f"{ids_name.replace('_', ' ').title()} (Shot {experiment_id})",
                "media_type": "application/x-zarr",
            }
            # thomson_scattering resolves its chord positions and calibration chain
            # from the versioned facility-level references registered below.
            if ids_name == "thomson_scattering":
                meta["geometry_references"] = ["thomson_positions"]
                meta["calibration_references"] = ["thomson_calibration"]
            if experiment_id == "30421" and ids_name in DATASET_FEATURES_30421:
                meta["scientific_metadata"] = DATASET_FEATURES_30421[ids_name]
            resp = client.post(
                f"{base_url}/facilities/{facility}/experiments/{experiment_id}/datasets",
                json=meta,
            )
            resp.raise_for_status()


def register_mast_geometry(client: httpx.Client, base_url: str) -> None:
    """Register versioned facility-level Thomson chord-position geometry on 'mast'.

    Two versions of the ``thomson_positions`` role: v1 covers experiment 30420, v2
    (re-surveyed positions) covers experiment 30421 onward. Each experiment's
    thomson_scattering dataset resolves to the version valid for it. Idempotent.
    """
    versions = [
        {
            "name": "thomson_positions_v1",
            "version": "1",
            "geometry_roles": ["thomson_positions"],
            "applies_to": {"experiments": ["30420"]},
            "url": "s3://fds-data/mast/geometry/thomson_positions_v1.nc",
            "endpoint_url": FIXTURE_ENDPOINT,
            "media_type": "application/x-netcdf",
            "access_level": "public",
            "title": "MAST Thomson chord positions (v1, shot 30420)",
        },
        {
            "name": "thomson_positions_v2",
            "version": "2",
            "geometry_roles": ["thomson_positions"],
            "applies_to": {"experiment_ranges": [{"from_experiment": "30421"}]},
            "url": "s3://fds-data/mast/geometry/thomson_positions_v2.nc",
            "endpoint_url": FIXTURE_ENDPOINT,
            "media_type": "application/x-netcdf",
            "access_level": "public",
            "title": "MAST Thomson chord positions (v2, from shot 30421)",
        },
    ]
    for version in versions:
        resp = client.post(f"{base_url}/facilities/mast/datasets", json=version)
        if resp.status_code not in (201, 409):
            resp.raise_for_status()


def register_mast_calibration(client: httpx.Client, base_url: str) -> None:
    """Register the staged facility-level Thomson calibration chain on 'mast'.

    Two versions of the ``thomson_calibration`` role at successive stages:
    thomson_gain (stage 1) then thomson_absolute (stage 2). Non-overlap holds
    per (role, stage), so both cover experiments 30420 and 30421; resolving a signal's
    reference returns them in stage order. Idempotent.
    """
    versions = [
        {
            "name": "thomson_gain",
            "version": "1",
            "calibration_roles": ["thomson_calibration"],
            "calibration_stage": 1,
            "applies_to": {"experiments": ["30420", "30421"]},
            "url": "s3://fds-data/mast/calibration/thomson_gain.nc",
            "endpoint_url": FIXTURE_ENDPOINT,
            "media_type": "application/x-netcdf",
            "access_level": "public",
            "title": "MAST Thomson gain calibration (stage 1)",
        },
        {
            "name": "thomson_absolute",
            "version": "1",
            "calibration_roles": ["thomson_calibration"],
            "calibration_stage": 2,
            "applies_to": {"experiments": ["30420", "30421"]},
            "url": "s3://fds-data/mast/calibration/thomson_absolute.nc",
            "endpoint_url": FIXTURE_ENDPOINT,
            "media_type": "application/x-netcdf",
            "access_level": "public",
            "title": "MAST Thomson absolute calibration (stage 2)",
        },
    ]
    for version in versions:
        resp = client.post(f"{base_url}/facilities/mast/datasets", json=version)
        if resp.status_code not in (201, 409):
            resp.raise_for_status()


def register_mast_annotations(client: httpx.Client, base_url: str) -> None:
    """Register the experiment-frame ELM annotation for MAST experiment 30421.

    A feature annotation is an ordinary Dataset marked with ``annotates``, naming
    the feature it localises. Its subject fixes its frame: this one belongs to the
    experiment (``experiment_id`` set, no ``subject_dataset``), so its event times are on
    the experiment's own time base and an Experiment read with ``?include_annotations=true``
    resolves it. The name matches the experiment's inline ``elm`` annotation, which carries the
    feature's presence and rough window. Idempotent.

    Seeded after the experiment-data collections so it is not swept into them:
    that collection lists the diagnostics acquired during the experiment, and an
    annotation is not one of them.
    """
    annotation = {
        "name": "elm_times",
        "annotates": "elm",
        "level": 2,
        "url": "s3://fds-data/shots/30421/annotations/elm_times.nc",
        "endpoint_url": FIXTURE_ENDPOINT,
        "media_type": "application/x-netcdf",
        "access_level": "public",
        "title": "ELM event times (MAST shot 30421)",
        "description": (
            "Times of each ELM in the shot's H-mode window, on the shot's time "
            "base. Too many events to annotate inline, so the shot annotates the "
            "train's presence and window and this dataset holds the individual times."
        ),
    }
    resp = client.post(
        f"{base_url}/facilities/mast/experiments/30421/datasets", json=annotation
    )
    if resp.status_code not in (201, 409):
        resp.raise_for_status()


def register_experiment_data_collections(
    client: httpx.Client, base_url: str, scheduler_source_id: int
) -> dict[str, int]:
    """Returns {experiment_id: collection_id} for experiments 30420 and 30421."""
    result: dict[str, int] = {}
    experiment_timestamps = {
        "30420": "2008-04-17T14:23:45",
        "30421": "2008-04-17T15:41:22",
    }

    for experiment_id, started_at in experiment_timestamps.items():
        existing = find(
            client,
            f"{base_url}/facilities/mast/experiments/{experiment_id}/collections",
            name="experiment-data",
        )
        if existing:
            result[experiment_id] = existing[0]["id"]
            continue

        act = client.post(
            f"{base_url}/activities/",
            json={
                "source_id": scheduler_source_id,
                "activity_type": "measurement",
                "source_version": "intershot-scheduler-v1",
                "parameters": {"experiment_id": experiment_id},
                "started_at": started_at,
                "ended_at": started_at,
            },
        )
        act.raise_for_status()
        act_id = act.json()["id"]

        col = client.post(
            f"{base_url}/facilities/mast/experiments/{experiment_id}/collections",
            json={
                "name": "experiment-data",
                "title": "Experiment Data",
                "description": f"Raw IDS datasets acquired during MAST shot {experiment_id}.",
                "access_level": "public",
                "activity_id": act_id,
            },
        )
        col.raise_for_status()
        col_id = col.json()["id"]

        datasets = client.get(
            f"{base_url}/facilities/mast/experiments/{experiment_id}/datasets"
        ).json()
        for ds in datasets:
            client.post(f"{base_url}/collections/{col_id}/datasets/{ds['id']}")

        result[experiment_id] = col_id

    return result


def _attach_activity_to_dataset(
    client: httpx.Client,
    base_url: str,
    activity_meta: dict,
    facility: str,
    experiment_id: str,
    dataset_name: str,
) -> None:
    ds_list = find(
        client,
        f"{base_url}/facilities/{facility}/experiments/{experiment_id}/datasets",
        name=dataset_name,
    )
    if not ds_list:
        return
    ds = ds_list[0]
    if ds.get("activity_id"):
        return
    act = client.post(f"{base_url}/activities/", json=activity_meta)
    act.raise_for_status()
    client.patch(
        f"{base_url}/datasets/{ds['id']}", json={"activity_id": act.json()["id"]}
    )


def register_efit_provenance(
    client: httpx.Client, base_url: str, scheduler_source_id: int
) -> int:
    """Registers EFIT source + analysis activities for equilibrium datasets.

    The inter-shot scheduler orchestrates these automated between-shot analyses,
    so each Activity associates the scheduler (orchestrator) and records EFIT acting
    on its behalf. Returns the EFIT source_id.
    """
    source_id = get_or_create_source(
        client, base_url, "efit", "EFIT equilibrium reconstruction code", "software"
    )
    # The inter-shot scheduler orchestrated these Activities; EFIT acted on its behalf.
    orchestration = {
        "agents": [{"source_id": scheduler_source_id, "role": "orchestrator"}],
        "delegations": [
            {
                "subordinate_source": source_id,
                "responsible_source": scheduler_source_id,
            }
        ],
    }

    _attach_activity_to_dataset(
        client,
        base_url,
        {
            "source_id": source_id,
            "activity_type": "analysis",
            "source_version": "efit-v2.8",
            "parameters": {"run_id": "30421-efit-standard"},
            "started_at": "2024-01-15T10:00:00",
            "ended_at": "2024-01-15T10:12:34",
            **orchestration,
        },
        "mast",
        "30421",
        "equilibrium",
    )

    _attach_activity_to_dataset(
        client,
        base_url,
        {
            "source_id": source_id,
            "activity_type": "analysis",
            "source_version": "efit-v2.8",
            "parameters": {"run_id": "30420-efit-standard"},
            "started_at": "2024-01-14T09:22:00",
            "ended_at": "2024-01-14T09:34:51",
            **orchestration,
        },
        "mast",
        "30420",
        "equilibrium",
    )

    return source_id


def register_thomson_instrument_provenance(client: httpx.Client, base_url: str) -> int:
    """Registers the Thomson scattering system as a kind=instrument Source and an
    acquisition Activity that *used* it, naming no agent.

    A diagnostic is a tool, not something that bears responsibility, so it projects
    to a prov:Entity the acquisition used (role=instrument), never an agent the
    Activity was associated with. Returns the instrument's source_id.
    """
    instrument_id = get_or_create_source(
        client,
        base_url,
        "thomson-scattering-system",
        "MAST Thomson scattering diagnostic",
        kind="instrument",
    )
    _attach_activity_to_dataset(
        client,
        base_url,
        {
            "activity_type": "measurement",
            "instruments": [instrument_id],
        },
        "mast",
        "30421",
        "thomson_scattering",
    )
    return instrument_id


def register_mast_upgrade_datasets(
    client: httpx.Client, base_url: str
) -> dict[str, int]:
    """Registers MAST-U experiment 50000 raw + analysed collections. Returns {raw_collection_id, analysed_collection_id}."""

    # Raw diagnostics (restricted NetCDF)
    experiment_collections = (
        f"{base_url}/facilities/mastu/experiments/50000/collections"
    )
    existing = find(client, experiment_collections, name="raw-diagnostics")
    if existing:
        raw_collection_id = existing[0]["id"]
    else:
        raw_col = client.post(
            f"{base_url}/facilities/mastu/experiments/50000/collections",
            json={
                "name": "raw-diagnostics",
                "title": "MAST-U Shot 50000: Raw Diagnostic Data",
                "description": "Unprocessed raw outputs from MAST-U diagnostic systems.",
                "access_level": "restricted",
            },
        )
        raw_col.raise_for_status()
        raw_collection_id = raw_col.json()["id"]

        for name, stem in [
            ("thomson-raw", "thomson_scattering"),
            ("charge-exchange-raw", "charge_exchange"),
            ("magnetics-raw", "magnetics"),
        ]:
            ds = client.post(
                f"{base_url}/facilities/mastu/experiments/50000/datasets",
                json={
                    "name": name,
                    "title": f"MAST-U {stem.replace('_', ' ').title()} Raw (Shot 50000)",
                    "url": f"s3://fds-data/shots/50000/raw/{stem}.nc",
                    "endpoint_url": FIXTURE_ENDPOINT,
                    "media_type": "application/netcdf",
                    "format": "NetCDF4",
                    "access_level": "restricted",
                },
            )
            ds.raise_for_status()
            client.post(
                f"{base_url}/collections/{raw_collection_id}/datasets/{ds.json()['id']}"
            )

    # Analysed experimental data (public, IceChunk)
    existing = find(client, experiment_collections, name="analysed")
    if existing:
        analysed_collection_id = existing[0]["id"]
    else:
        analysed_col = client.post(
            f"{base_url}/facilities/mastu/experiments/50000/collections",
            json={
                "name": "analysed",
                "title": "MAST-U Shot 50000: Analysed Experimental Data",
                "description": (
                    "Post-processed MAST-U diagnostic data in IMAS IDS format, "
                    "stored as a single IceChunk repository. Each IDS is a group "
                    "within the shared store."
                ),
                "access_level": "public",
                "root_url": "s3://fds-data/shots/50000/analysed/",
            },
        )
        analysed_col.raise_for_status()
        analysed_collection_id = analysed_col.json()["id"]

        members: list[dict] = []
        for ids_name in MAST_U_IDS_GROUPS:
            ds = client.post(
                f"{base_url}/facilities/mastu/experiments/50000/datasets",
                json={
                    "name": ids_name,
                    "title": f"MAST-U {ids_name.replace('_', ' ').title()} (Shot 50000)",
                    "url": f"s3://fds-data/shots/50000/analysed/{ids_name}",
                    "endpoint_url": FIXTURE_ENDPOINT,
                    "media_type": "application/vnd.icechunk+zarr",
                    "format": "icechunk",
                    "access_level": "public",
                },
            )
            ds.raise_for_status()
            client.post(
                f"{base_url}/collections/{analysed_collection_id}/datasets/{ds.json()['id']}"
            )
            members.append(ds.json())
        register_thomson_reprocessing(client, base_url, members, analysed_collection_id)

    register_mast_upgrade_50001(client, base_url)

    return {
        "raw_collection_id": raw_collection_id,
        "analysed_collection_id": analysed_collection_id,
    }


def register_thomson_reprocessing(
    client: httpx.Client, base_url: str, members: list[dict], collection_id: int
) -> None:
    """Register a second pass over MAST-U experiment 50000's analysed data, in which
    only the Thomson scattering fit changed.

    The correction was committed to the same Icechunk store as the original. The
    original is pinned to the tag of the snapshot it describes, the correction to
    its own tag. The first pass's collection is left as it is, the record of
    that pass; a new collection holds the second pass, the correction with the
    datasets it left unchanged, and replaces the first.
    """
    original = next(m for m in members if m["name"] == "thomson_scattering")
    client.patch(
        f"{base_url}/distributions/{original['distributions'][0]['id']}",
        json={"ref": "v1"},
    ).raise_for_status()

    source_id = get_or_create_source(
        client,
        base_url,
        "thomson-fit",
        "Thomson scattering profile fitting",
        "software",
    )
    activity = client.post(
        f"{base_url}/activities/",
        json={
            "source_id": source_id,
            "activity_type": "analysis",
            "source_version": "1.1",
            "parameters": {"note": "refit with the corrected spectral calibration"},
            "started_at": "2026-10-28T09:00:00",
            "ended_at": "2026-10-28T09:41:12",
        },
    )
    activity.raise_for_status()

    corrected = client.post(
        f"{base_url}/facilities/mastu/experiments/50000/datasets",
        json={
            "name": "thomson_scattering",
            "title": "MAST-U Thomson Scattering (Shot 50000)",
            "url": original["url"],
            "ref": "v2",
            "endpoint_url": FIXTURE_ENDPOINT,
            "media_type": "application/vnd.icechunk+zarr",
            "format": "icechunk",
            "access_level": "public",
            "activity_id": activity.json()["id"],
            "replaces": [original["id"]],
        },
    )
    corrected.raise_for_status()

    second_pass = client.post(
        f"{base_url}/facilities/mastu/experiments/50000/collections",
        json={
            "name": "analysed-2",
            "title": "MAST-U Shot 50000: Analysed Experimental Data, Second Pass",
            "description": (
                "The analysed data after the Thomson scattering profiles were refit "
                "with the corrected spectral calibration. The other datasets are "
                "unchanged from the first pass."
            ),
            "access_level": "public",
            "root_url": "s3://fds-data/shots/50000/analysed/",
            "replaces": [collection_id],
        },
    )
    second_pass.raise_for_status()
    for member in [*(m for m in members if m is not original), corrected.json()]:
        client.post(
            f"{base_url}/collections/{second_pass.json()['id']}/datasets/{member['id']}"
        ).raise_for_status()


def register_mast_upgrade_50001(client: httpx.Client, base_url: str) -> None:
    """Register MAST-U experiment 50001's analysed data.

    The L-mode counterpart to 50000: same equilibrium dataset name, no ELM annotation, so a
    annotation filter over MAST-U equilibrium datasets returns 50000 and not this one.
    Its datasets follow IMAS DD 4.0.0, and the equilibrium also has a DD 3.42.0 copy.
    """
    if find(
        client,
        f"{base_url}/facilities/mastu/experiments/50001/collections",
        name="analysed",
    ):
        return

    collection = client.post(
        f"{base_url}/facilities/mastu/experiments/50001/collections",
        json={
            "name": "analysed",
            "title": "MAST-U Shot 50001: Analysed Experimental Data",
            "description": (
                "Post-processed MAST-U diagnostic data in IMAS IDS format, stored as "
                "a single IceChunk repository. This L-mode discharge was reconstructed "
                "for equilibrium and magnetics only."
            ),
            "access_level": "public",
            "root_url": "s3://fds-data/shots/50001/analysed/",
        },
    )
    collection.raise_for_status()
    collection_id = collection.json()["id"]

    for ids_name in ["equilibrium", "magnetics"]:
        ds = client.post(
            f"{base_url}/facilities/mastu/experiments/50001/datasets",
            json={
                "name": ids_name,
                "title": f"MAST-U {ids_name.replace('_', ' ').title()} (Shot 50001)",
                "level": 2,
                "url": f"s3://fds-data/shots/50001/analysed/{ids_name}",
                "endpoint_url": FIXTURE_ENDPOINT,
                "media_type": "application/vnd.icechunk+zarr",
                "format": "icechunk",
                "conforms_to": f"{IMAS_DD}4.0.0",
                "access_level": "public",
            },
        )
        ds.raise_for_status()
        client.post(
            f"{base_url}/collections/{collection_id}/datasets/{ds.json()['id']}"
        )
        if ids_name == "equilibrium":
            client.post(
                f"{base_url}/datasets/{ds.json()['id']}/distributions",
                json={
                    "url": "s3://fds-data/shots/50001/dd3.nc",
                    "group": "equilibrium",
                    "endpoint_url": FIXTURE_ENDPOINT,
                    "media_type": "application/x-netcdf",
                    "format": "NetCDF-4",
                    "conforms_to": f"{IMAS_DD}3.42.0",
                },
            ).raise_for_status()


def register_jintrac_collection(
    client: httpx.Client, base_url: str
) -> dict[str, int | None]:
    """Registers JINTRAC source, simulation activity, output datasets, and collection. Returns {collection_id, activity_id, source_id}."""
    existing = find(
        client,
        f"{base_url}/facilities/mast/experiments/30420/collections",
        name="jintrac-v220922",
    )
    if existing:
        col = existing[0]
        return {
            "collection_id": col["id"],
            "activity_id": col["activity_id"],
            "source_id": None,
        }

    source_id = get_or_create_source(
        client, base_url, "jintrac", "Integrated modelling code", "software"
    )

    act = client.post(
        f"{base_url}/activities/",
        json={
            "source_id": source_id,
            "source_version": "v220922",
            "activity_type": "simulation",
            "parameters": {
                "run_id": "30420-jintrac-v220922",
                "transport_model": "NCLASS",
            },
            "started_at": "2024-03-10T14:00:00",
            "ended_at": "2024-03-10T16:47:22",
        },
    )
    act.raise_for_status()
    activity_id = act.json()["id"]

    for ids_name in ["equilibrium", "magnetics", "thomson_scattering"]:
        ds_id = find(
            client,
            f"{base_url}/facilities/mast/experiments/30420/datasets",
            name=ids_name,
        )[0]["id"]
        client.post(f"{base_url}/activities/{activity_id}/inputs/{ds_id}")

    dataset_ids = []
    for stem in ["equilibrium", "core_profiles", "core_sources"]:
        ds = client.post(
            f"{base_url}/facilities/mast/experiments/30420/datasets",
            json={
                "name": stem,
                "title": f"JINTRAC {stem.replace('_', ' ').title()} (Shot 30420)",
                "url": f"s3://fds-data/shots/30420/jintrac/{stem}.nc",
                "endpoint_url": FIXTURE_ENDPOINT,
                "media_type": "application/netcdf",
                "format": "NetCDF4",
                "access_level": "public",
                "activity_id": activity_id,
            },
        )
        ds.raise_for_status()
        dataset_ids.append(ds.json()["id"])

    col = client.post(
        f"{base_url}/facilities/mast/experiments/30420/collections",
        json={
            "name": "jintrac-v220922",
            "title": "JINTRAC Integrated Modelling (Shot 30420)",
            "description": "JINTRAC transport simulation outputs: equilibrium, core profiles, and heat sources.",
            "access_level": "public",
            "activity_id": activity_id,
            # What the simulation simulated, as opposed to what the experiment measured.
            # This is what makes the Activity findable: the bundle answers
            # ?annotation=confinement_mode:H-mode, the Activity never does.
            "scientific_metadata": [
                {
                    "name": "confinement_mode",
                    "value": "H-mode",
                    "description": "Simulated confinement regime.",
                },
                {"name": "transport_model", "value": "NCLASS"},
            ],
        },
    )
    col.raise_for_status()
    collection_id = col.json()["id"]

    for ds_id in dataset_ids:
        client.post(f"{base_url}/collections/{collection_id}/datasets/{ds_id}")

    return {
        "collection_id": collection_id,
        "activity_id": activity_id,
        "source_id": source_id,
    }


def register_predictive_scenario(client: httpx.Client, base_url: str) -> int:
    """Registers a predictive JINTRAC run for MAST-U that models no experiment. Returns the collection id.

    A prediction models no real experiment, so it gets no invented one: its outputs and
    its bundle are registered on the facility, and the bundle carries what the
    simulation simulated.
    """
    existing = find(
        client,
        f"{base_url}/facilities/mastu/collections",
        scope="facility",
        name="jintrac-predictive-h-mode",
    )
    if existing:
        return existing[0]["id"]

    source_id = get_or_create_source(
        client, base_url, "jintrac", "Integrated modelling code", "software"
    )
    act = client.post(
        f"{base_url}/activities/",
        json={
            "source_id": source_id,
            "source_version": "v220922",
            "activity_type": "simulation",
            "parameters": {
                "run_id": "mastu-predictive-h-mode-01",
                "transport_model": "Bohm-gyroBohm",
            },
            "started_at": "2024-06-03T09:00:00",
            "ended_at": "2024-06-03T13:12:40",
        },
    )
    act.raise_for_status()
    activity_id = act.json()["id"]

    dataset_ids = []
    for stem in ["equilibrium", "core_profiles", "summary"]:
        ds = client.post(
            f"{base_url}/facilities/mastu/datasets",
            json={
                "name": stem,
                "title": f"JINTRAC Predictive {stem.replace('_', ' ').title()} (MAST-U)",
                "url": f"s3://fds-data/mastu/predictive/h-mode-01/{stem}.nc",
                "endpoint_url": FIXTURE_ENDPOINT,
                "media_type": "application/netcdf",
                "format": "NetCDF4",
                "access_level": "public",
                "activity_id": activity_id,
            },
        )
        ds.raise_for_status()
        dataset_ids.append(ds.json()["id"])

    col = client.post(
        f"{base_url}/facilities/mastu/collections",
        json={
            "name": "jintrac-predictive-h-mode",
            "title": "JINTRAC Predictive H-mode Scenario (MAST-U)",
            "description": (
                "A predictive JINTRAC run for a MAST-U H-mode scenario. It models no "
                "discharge, so it belongs to the facility rather than to an experiment."
            ),
            "access_level": "public",
            "activity_id": activity_id,
            "scientific_metadata": [
                {
                    "name": "confinement_mode",
                    "value": "H-mode",
                    "description": "Simulated confinement regime.",
                },
                {"name": "transport_model", "value": "Bohm-gyroBohm"},
            ],
        },
    )
    col.raise_for_status()
    collection_id = col.json()["id"]
    for ds_id in dataset_ids:
        client.post(f"{base_url}/collections/{collection_id}/datasets/{ds_id}")
    return collection_id


def get_admin_headers(
    kc_token_url: str, *, retries: int = 24, delay: float = 5.0
) -> dict[str, str]:
    """Fetch admin auth headers from Keycloak, retrying until it is ready.

    Only used when a token is not supplied directly; see ``admin_headers``.
    """
    token_data = {
        "client_id": "fds-ui",
        "client_secret": "fds-ui-secret",
        "username": "admin",
        "password": "password",
        "grant_type": "password",
        "scope": "openid profile",
    }
    for attempt in range(1, retries + 1):
        try:
            resp = httpx.post(kc_token_url, data=token_data)
            resp.raise_for_status()
            break
        except Exception as e:  # noqa: BLE001 - any failure means keep waiting
            print(f"Waiting for Keycloak (attempt {attempt}/{retries}): {e}")
            time.sleep(delay)
    else:
        raise RuntimeError("Keycloak did not become ready in time.")

    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


def seed_all(base_url: str, headers: dict[str, str]) -> dict:
    """Seed the whole catalogue. Idempotent, safe to call repeatedly. Returns a summary of IDs."""
    with httpx.Client(headers=headers, timeout=60.0) as client:
        register_facilities_and_experiments(client, base_url)
        register_mast_datasets(client, base_url)
        register_mast_geometry(client, base_url)
        register_mast_calibration(client, base_url)

        scheduler_id = get_or_create_source(
            client,
            base_url,
            "intershot-scheduler",
            "Automated inter-shot data acquisition scheduler",
            "software",
        )
        experiment_collections = register_experiment_data_collections(
            client, base_url, scheduler_id
        )
        register_mast_annotations(client, base_url)
        efit_source_id = register_efit_provenance(client, base_url, scheduler_id)
        thomson_instrument_id = register_thomson_instrument_provenance(client, base_url)
        mast_upgrade = register_mast_upgrade_datasets(client, base_url)
        jintrac = register_jintrac_collection(client, base_url)
        predictive_id = register_predictive_scenario(client, base_url)

        eq_id = find(
            client,
            f"{base_url}/facilities/mast/experiments/30421/datasets",
            name="equilibrium",
        )[0]["id"]

    return {
        "mast_30420_experiment_collection_id": experiment_collections["30420"],
        "mast_30421_experiment_collection_id": experiment_collections["30421"],
        "efit_source_id": efit_source_id,
        "thomson_instrument_source_id": thomson_instrument_id,
        "mast_upgrade_raw_collection_id": mast_upgrade["raw_collection_id"],
        "mast_upgrade_analysed_collection_id": mast_upgrade["analysed_collection_id"],
        "jintrac_collection_id": jintrac["collection_id"],
        "jintrac_activity_id": jintrac["activity_id"],
        "predictive_collection_id": predictive_id,
        "mast_30421_equilibrium_id": eq_id,
    }


def admin_headers() -> dict[str, str]:
    """A token from the environment, or from Keycloak when one is running.

    FDS_TOKEN is the ordinary route: sign one with scripts/mint-token.py, or
    paste one issued by whatever provider the target trusts. The Keycloak path
    remains for a stack started with the idp profile.
    """
    token = os.environ.get("FDS_TOKEN")
    if token:
        return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    kc_url = os.environ.get("KEYCLOAK_URL")
    if kc_url:
        return get_admin_headers(kc_url)

    raise SystemExit(
        "No token. Either:\n"
        "  FDS_TOKEN=$(uv run scripts/mint-token.py mint) uv run "
        "scripts/seed-example-catalogue.py\n"
        "or, with the idp profile running, set KEYCLOAK_URL to its token endpoint."
    )


if __name__ == "__main__":
    fds_url = os.environ.get("FDS_API_URL", FDS_API_URL_DEFAULT)

    print(f"Seeding FDS at {fds_url}...")
    headers = admin_headers()
    try:
        result = seed_all(fds_url, headers)
    except httpx.HTTPStatusError as e:
        # FDS says why in the body, which raise_for_status leaves out: for a
        # 401, the issuer, key or claim it rejected.
        raise SystemExit(
            f"{e.request.method} {e.request.url} returned "
            f"{e.response.status_code}: {e.response.text}"
        )
    print("Done. Summary:")
    for k, v in result.items():
        print(f"  {k}: {v}")
