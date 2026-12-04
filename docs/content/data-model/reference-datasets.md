# Reference Datasets

Some context a measurement needs isn't stored on the measurement itself: *where* in the machine it was taken (**geometry**), and *how* to turn raw counts into physical units (**calibration**). This is `Facility`-level reference data, shared across many experiments and only re-versioned when hardware moves or an instrument is recalibrated.

As wth all `Dataset`s, FDS does not store these arrays - it models the **relationship**. Both flavours work the same way: a `Facility`-level `Dataset` *provides* one or more **roles** and declares which experiments it covers (`applies_to`); a `Dataset` names the roles it *needs*; on read, FDS resolves each reference to the version valid for that dataset's experiment.

## Reference geometry

Bolometer chord endpoints, magnetic-probe positions, Thomson channel major radii: geometry that makes a measurement like `Te[channel, time]` useful by linking each `channel` to its `R, Z` position.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `geometry_roles` | list of string | No | Roles a `Facility`-level version *provides*, e.g. `["thomson_positions"]` |
| `geometry_references` | list of string | No | Roles a `Dataset` *needs*, set when the signal is registered (see [Dataset](dataset.md)) |
| `applies_to` | object | No | Which experiments a version covers (below) |

**Coverage.** `applies_to` is the union of three selectors:

| Selector | Meaning |
| --- | --- |
| `experiments` | Explicit experiment ids, e.g. `["30420"]` |
| `experiment_ranges` | `{from_experiment, to_experiment}`, inclusive; omit `to_experiment` for open-ended |
| `date_ranges` | `{from_date, to_date}`, half-open; omit `to_date` for open-ended |

Range endpoints resolve to their `started_at` at read time, so correcting an experiment's timestamp updates coverage automatically.

### Register a version

A version is an ordinary `Facility`-level `Dataset` (no experiment) that provides the role and declares its coverage, here positions valid from experiment 30421 onward:

=== "curl"

    ```bash
    curl -X POST "$API/facilities/mast/datasets" \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"name": "thomson_positions_v2",
           "geometry_roles": ["thomson_positions"],
           "applies_to": {"experiment_ranges": [{"from_experiment": "30421"}]},
           "url": "s3://fds-data/mast/geometry/thomson_positions_v2.nc",
           "media_type": "application/x-netcdf", "access_level": "public"}'
    ```

=== "Python (requests)"

    ```python
    requests.post(
        f"{API}/facilities/mast/datasets",
        headers=headers,
        json={
            "name": "thomson_positions_v2",
            "geometry_roles": ["thomson_positions"],
            "applies_to": {"experiment_ranges": [{"from_experiment": "30421"}]},
            "url": "s3://fds-data/mast/geometry/thomson_positions_v2.nc",
            "media_type": "application/x-netcdf",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "Python (httpx2)"

    ```python
    httpx2.post(
        f"{API}/facilities/mast/datasets",
        headers=headers,
        json={
            "name": "thomson_positions_v2",
            "geometry_roles": ["thomson_positions"],
            "applies_to": {"experiment_ranges": [{"from_experiment": "30421"}]},
            "url": "s3://fds-data/mast/geometry/thomson_positions_v2.nc",
            "media_type": "application/x-netcdf",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "JavaScript (fetch)"

    ```javascript
    await fetch(`${API}/facilities/mast/datasets`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        name: "thomson_positions_v2",
        geometry_roles: ["thomson_positions"],
        applies_to: { experiment_ranges: [{ from_experiment: "30421" }] },
        url: "s3://fds-data/mast/geometry/thomson_positions_v2.nc",
        media_type: "application/x-netcdf",
        access_level: "public",
      }),
    });
    ```

Re-versioning is just registering another `Facility`-level dataset. No `Experiment` or signal `Dataset` changes.

### Resolve on read

A signal that lists the role in `geometry_references` resolves it with `?include_geometry=true`. FDS returns the version whose coverage includes the signal's experiment in a `geometry` list, each an ordinary dataset reference (`storage_options` vended only when `include_storage_options=true`):

=== "curl"

    ```bash
    curl "$API/facilities/mast/experiments/30421/datasets?name=thomson_scattering&include_geometry=true&include_storage_options=true"
    ```

=== "Python (requests)"

    ```python
    signal = requests.get(
        f"{API}/facilities/mast/experiments/30421/datasets",
        params={
            "name": "thomson_scattering",
            "include_geometry": True,
            "include_storage_options": True,
        },
    ).json()[0]
    geometry = signal["geometry"]  # experiment 30421 → thomson_positions_v2
    ```

=== "Python (httpx2)"

    ```python
    signal = httpx2.get(
        f"{API}/facilities/mast/experiments/30421/datasets",
        params={
            "name": "thomson_scattering",
            "include_geometry": True,
            "include_storage_options": True,
        },
    ).json()[0]
    geometry = signal["geometry"]  # experiment 30421 → thomson_positions_v2
    ```

=== "JavaScript (fetch)"

    ```javascript
    const signal = await (
      await fetch(
        `${API}/facilities/mast/experiments/30421/datasets?name=thomson_scattering` +
          `&include_geometry=true&include_storage_options=true`,
      )
    ).json();
    const geometry = signal[0].geometry; // experiment 30421 → thomson_positions_v2
    ```

Resolution is `Facility`-scoped, so only versions on the experiment's own `Facility` are candidates. In JSON-LD, each resolved version is a `dcat:qualifiedRelation` carrying the `fuel:geometry` role.

## Reference calibration

Turning raw counts into physical units, via coefficient and gain tables. Same machinery as geometry, with one addition: calibration can resolve to an **ordered chain** rather than a single version.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `calibration_roles` | list of string | No | Roles a `Facility`-level version provides, e.g. `["thomson_calibration"]` |
| `calibration_references` | list of string | No | Roles a `Dataset` needs |
| `calibration_stage` | integer | No | Position in the chain; lower applies first (gain → absolute). `None` for single-stage |
| `applies_to` | object | No | Coverage, same selectors as geometry |

Non-overlap holds **per `(role, stage)`**: within one stage an experiment resolves to exactly one version, but different stages of the same role are *meant* to cover the same experiment, and that ordered set is the chain.

### Register a staged version

Each stage is its own `Facility`-level dataset. Here, stage 1 of a two-step Thomson chain (register `thomson_absolute` at `calibration_stage: 2` the same way):

=== "curl"

    ```bash
    curl -X POST "$API/facilities/mast/datasets" \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"name": "thomson_gain",
           "calibration_roles": ["thomson_calibration"], "calibration_stage": 1,
           "applies_to": {"experiments": ["30420", "30421"]},
           "url": "s3://fds-data/mast/calibration/thomson_gain.nc",
           "media_type": "application/x-netcdf", "access_level": "public"}'
    ```

=== "Python (requests)"

    ```python
    requests.post(
        f"{API}/facilities/mast/datasets",
        headers=headers,
        json={
            "name": "thomson_gain",
            "calibration_roles": ["thomson_calibration"],
            "calibration_stage": 1,
            "applies_to": {"experiments": ["30420", "30421"]},
            "url": "s3://fds-data/mast/calibration/thomson_gain.nc",
            "media_type": "application/x-netcdf",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "Python (httpx2)"

    ```python
    httpx2.post(
        f"{API}/facilities/mast/datasets",
        headers=headers,
        json={
            "name": "thomson_gain",
            "calibration_roles": ["thomson_calibration"],
            "calibration_stage": 1,
            "applies_to": {"experiments": ["30420", "30421"]},
            "url": "s3://fds-data/mast/calibration/thomson_gain.nc",
            "media_type": "application/x-netcdf",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "JavaScript (fetch)"

    ```javascript
    await fetch(`${API}/facilities/mast/datasets`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        name: "thomson_gain",
        calibration_roles: ["thomson_calibration"],
        calibration_stage: 1,
        applies_to: { experiments: ["30420", "30421"] },
        url: "s3://fds-data/mast/calibration/thomson_gain.nc",
        media_type: "application/x-netcdf",
        access_level: "public",
      }),
    });
    ```

### Resolve the chain

Reading a signal with `?include_calibration=true` resolves its `calibration_references` to every version covering the experiment, sorted by ascending `calibration_stage`, in a `calibration` list:

```json
{
  "name": "thomson_scattering",
  "calibration": [
    { "name": "thomson_gain", "calibration_stage": 1, "url": "s3://…/thomson_gain.nc" },
    { "name": "thomson_absolute", "calibration_stage": 2, "url": "s3://…/thomson_absolute.nc" }
  ]
}
```

Apply the chain in order. As with geometry, resolution is `Facility`-scoped and each resolved version carries the `fuel:calibration` role in JSON-LD. A geometry version may itself carry `calibration_references`, and resolution recurses, anchored to the original experiment.

## Find the registered versions

`GET /facilities/{facility}/datasets` lists everything a facility hosts, its experiments' datasets included. A reference version is registered at `Facility` level, so `scope=facility` narrows the listing to the datasets it sits among:

```bash
curl "$API/facilities/mast/datasets?scope=facility"
```

That is the listing to reach for when you want to see which versions of a role exist and what each one covers. `scope=facility` is a filter on the hierarchy, so it returns any other `Facility`-level `Dataset` too; the versions are the ones carrying `geometry_roles` or `calibration_roles`. See [Datasets](dataset.md#listing-datasets) for the other scopes.

## Rules FDS enforces

- **`Facility`-level only.** A version must have no `experiment_id` and is hosted within a `Facility`; resolution never crosses facilities.
- **No overlap.** At most one geometry version per role covers an experiment; for calibration, at most one per `(role, stage)`.
- **Experiment integrity.** An experiment named in coverage must exist and carry a `started_at`; it can't be deleted while referenced, and a `started_at` change that would create an overlap or orphan a range endpoint is rejected.

## Annotation datasets

Some annotations are too big or too numerous for an inline [`extent`](index.md#annotations): a multi-dimensional region (a UFO's outline in (x, y), a per-frame mask), or a dense 1D series (every ELM in an experiment). These are bulk data, so FDS models them as a relationship, like geometry and calibration, but with a difference: an annotation is not a `Facility`-level version pulled by role. It is a `Dataset` that localises a property and names its **subject** directly, resolved on read.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `annotates` | string | No | The property this dataset localises (e.g. `elm`). Marks the dataset as an annotation and matches the inline annotation of the same `name` on its subject |
| `subject_dataset` | integer | No | For a dataset-frame annotation: the id of the source `Dataset` it localises a property in |
| `applies_to` | object | No | For a facility-frame annotation: which experiments it covers (same selectors as geometry) |

An annotation's coordinates live in its subject's frame, and FDS never re-frames them. The subject fixes the frame:

| Frame | How it is declared | Example |
| --- | --- | --- |
| **Dataset** | `subject_dataset` names the source dataset | A UFO mask in a specific camera signal |
| **Experiment** | the annotation `Dataset` belongs to the experiment (`experiment_id`) | An ELM-time array on the experiment's time base |
| **Facility** | facility-level (`experiment_id` null) with `applies_to` | A camera dead-region across a campaign |

### Resolve on read

`?include_annotations=true` resolves a subject's annotations into an `annotations` field, off by default. Resolution stays within the subject's frame:

- a **Dataset** read returns the annotations whose `subject_dataset` is that dataset;
- an **Experiment** read returns the annotation datasets belonging to it, plus the facility-level annotations whose `applies_to` covers it.

A Dataset read does not fold in its parent Experiment's annotations: that would present experiment-frame events as if they belonged on the diagnostic's axis, a time-base consistency FDS does not assert. A consumer overlaying an experiment's events across many diagnostics fetches the experiment's annotation and aligns to each dataset itself.

In JSON-LD, each resolved annotation is a `dcat:qualifiedRelation` carrying the `fuel:annotation` role, alongside geometry and calibration.
