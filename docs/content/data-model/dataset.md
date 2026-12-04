# Datasets & Distributions

The core discovery object. A **Dataset** is the abstract metadata entity describing *what* the set of data is. A **Distribution** is a concrete physical access path describing *how* to retrieve it. A Dataset can exist without any distributions (metadata-only registration) and distributions can be added later via `POST /datasets/{id}/distributions`.

## Dataset

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `name` | string | Yes | Short name, unique within its scope (e.g. `equilibrium`). Renaming follows creation uniqueness rules: conflicts within the same facility/experiment context return 409. Different activities, or different catalogue origins for datasets without an activity, may share a name. `PATCH` rejects `null` with 422 |
| `url` | string | No | Physical location (`s3://`, `gs://`, `az://`), taken from the primary Distribution and absent if none exists yet |
| `group` | string | No | Group inside the file at `url` that holds the dataset, taken from the primary Distribution |
| `ref` | string | No | Point in the history of the store at `url` that holds the data, such as an Icechunk tag, taken from the primary Distribution |
| `conforms_to` | string | No | Schema the primary distribution follows, taken from the primary Distribution |
| `media_type` | string | No | MIME type of the primary distribution (e.g. `application/x-zarr`) |
| `format` | string | No | Format label (e.g. `NetCDF4`) |
| `persistent_identifier` | string | No | A DOI or other persistent identifier registered for the dataset. See [Persistent identifiers](../dcat-jsonld.md#persistent-identifiers) |
| `issued` | date | No | When the dataset was formally published, the date a citation gives (`dct:issued`). Not when FDS listed it |
| `level` | integer | No | Numeric processing level. No controlled vocabulary, so set it only where the producer has a meaning for it |
| `quality_flag` | string | No | Free-form quality annotation (e.g. `good`, `suspect`), no controlled vocabulary |
| `access_level` | enum | No | `public`, `embargoed`, or `restricted` |
| `publisher` | string | No | Institution making the data available (`dct:publisher`) |
| `creator` | string | No | Person or team who produced the dataset (`dct:creator`) |
| `temporal_start` | datetime | No | Start of the measurement window (mapped to `dct:temporal`, a `dct:PeriodOfTime`) |
| `temporal_end` | datetime | No | End of the measurement window |
| `scientific_metadata` | list | No | Diagnostic-specific parameters, see [Scientific metadata](index.md#scientific-metadata) below |
| `activity_id` | integer | No | FK to the Activity that produced this dataset (provenance) |
| `derived_from` | list | No | Upstream entities this dataset was built from, see below |
| `replaces` | list | No | Ids of the earlier versions this dataset replaces, filed in the same facility and experiment. See [Changes & Versions](versions.md#when-the-data-changes) |
| `replaced_by` | list | Read-only | Ids of the datasets that replace this one, giving only those you may read |
| `annotates` | string | No | For an annotation dataset: the property it localises (see [Annotation datasets](reference-datasets.md#annotation-datasets)) |
| `subject_dataset` | integer | No | For a dataset-frame annotation: the id of the source dataset it localises a property in |

### Recording a dataset's provenance

A dataset read includes `activity`, a short summary of the Activity its `activity_id` names: its type, the name and version of the source that carried it out, and when it started. A list can use it to show which datasets were measured and which were simulated, without a request per dataset. The start time tells apart two Activities with the same source and version:

```json
"activity_id": 8,
"activity": {"activity_type": "simulation", "source": "jintrac", "source_version": "v220922", "started_at": "2026-10-03T09:12:00Z"}
```

`activity` is read-only, and absent when the dataset has no `activity_id`. The full Activity is at `GET /v1/activities/{activity_id}`.

`activity_id` says which Activity generated a dataset. `derived_from` says which data it was built from, and the two are independent: an Activity may consume several inputs while any one output depends on only some of them. FDS never guesses that link, so a derivation is only ever recorded because someone asserted it.

The upstream does not have to be registered in FDS. Identify it however you can, falling back to a free-text label and/or description only
in the worst cases:

| Field | Use |
| --- | --- |
| `source_dataset_id` | the upstream is a registered FDS Dataset |
| `source_identifier` | it has a DOI, a URL, or another persistent identifier |
| `source_label`, `source_description` | free text, when it can only be named or described |

Give `source_dataset_id` or `source_identifier`, not both, since a registered dataset is already referenced by its own address. Every entry needs at least one of the three. A label and a description may accompany any of them.

A DOI is understood bare (`10.5281/zenodo.123`), prefixed (`doi:10.5281/...`), or as a full URL. Handle (`hdl:`), Software Heritage (`swh:`) and URNs are understood too. Anything else is recorded exactly as given, and simply not treated as resolvable.

```json
"derived_from": [
  {"source_dataset_id": 42},
  {"source_identifier": "10.5281/zenodo.123", "source_label": "Upstream on Zenodo"},
  {"source_label": "Legacy tape", "source_description": "Recovered from a 1998 archive"}
]
```

Derivations can also be maintained afterwards:

```http
POST   /v1/datasets/{id}/derivations
GET    /v1/datasets/{id}/derivations
DELETE /v1/datasets/{id}/derivations/{derivation_id}
```

### Following the chain

`derivations` answers one hop. To get the whole ancestry in one request, ask for the lineage:

```http
GET /v1/datasets/{id}/lineage
```

Each upstream is nested under the dataset that asserted it. Only registered datasets have upstreams to nest, so an external or described-only upstream is always a leaf.

```json
{
  "dataset_id": 51,
  "name": "t_e_profile",
  "derived_from": [
    {
      "dataset_id": 42,
      "name": "raw_thomson",
      "derived_from": [
        {"identifier": "10.5281/zenodo.123", "label": "Upstream on Zenodo"}
      ]
    }
  ]
}
```

A dataset is expanded once per response. Reach it a second time, either because two paths lead to the same ancestor or because the derivations form a loop, and it appears as a stub marked `seen` carrying only its id. Look it up under its first occurrence for the full record. Two other flags mark a branch that stops early: `restricted`, where you do not have read access to the upstream, and `missing`, where the upstream has since been deleted. A node with none of the three is complete.

Registering a Dataset with a `url` and `media_type` creates its primary Distribution in the
same call:

=== "curl"

    ```bash
    curl -X POST "$API/facilities/mast/experiments/30421/datasets" \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"name": "equilibrium",
           "url": "s3://fds-data/shots/30421/equilibrium",
           "media_type": "application/x-zarr", "access_level": "public"}'
    ```

=== "Python (requests)"

    ```python
    requests.post(
        f"{API}/facilities/mast/experiments/30421/datasets",
        headers=headers,
        json={
            "name": "equilibrium",
            "url": "s3://fds-data/shots/30421/equilibrium",
            "media_type": "application/x-zarr",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "Python (httpx2)"

    ```python
    httpx2.post(
        f"{API}/facilities/mast/experiments/30421/datasets",
        headers=headers,
        json={
            "name": "equilibrium",
            "url": "s3://fds-data/shots/30421/equilibrium",
            "media_type": "application/x-zarr",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "JavaScript (fetch)"

    ```javascript
    await fetch(`${API}/facilities/mast/experiments/30421/datasets`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        name: "equilibrium",
        url: "s3://fds-data/shots/30421/equilibrium",
        media_type: "application/x-zarr",
        access_level: "public",
      }),
    });
    ```

## Listing datasets

| Route | Returns |
| --- | --- |
| `GET /datasets` | Every dataset in the catalogue |
| `GET /facilities/{facility}/datasets` | Every dataset the facility hosts, experiment-level and facility-level |
| `GET /facilities/{facility}/experiments/{experiment}/datasets` | The datasets of one experiment |

A dataset is attached to an experiment, to a facility as a whole, or to neither, in which case it is global. The first two routes list all of these by default. Add `scope` to list only one kind:

| `scope` | Lists |
| --- | --- |
| `all` (default) | Every dataset the route covers |
| `global` | Global datasets. Only `GET /datasets` accepts this |
| `facility` | Datasets attached to a facility as a whole, not to an experiment |
| `experiment` | Datasets attached to an experiment |

```bash
curl "$API/datasets?scope=global"                # global datasets
curl "$API/facilities/mast/datasets"                # everything mast hosts
curl "$API/facilities/mast/datasets?scope=facility"   # general facility-level Datasets
```

A facility-level `Dataset` describes the machine rather than a single experiment. Geometry and calibration data are examples of this.

Listings are paged with `offset` and `limit` (default 100, at most 1000) and returned in a stable order, so paging through a facility covers it exactly once. Pages hold only datasets the caller can read, so a page shorter than `limit` is the last.

A `Dataset` can also link to **reference geometry**. A `Dataset` declares the geometry it needs via `geometry_references`, or a `Facility`-level `Dataset` *provides* geometry via `geometry_roles` and `applies_to`. The same machinery carries **reference calibration**: a `Dataset` names the calibration it needs via `calibration_references`, and a `Facility`-level `Dataset` provides it via `calibration_roles`, `calibration_stage`, and `applies_to`. Unlike geometry, calibration can resolve to an ordered chain of stages. See [Reference Datasets](reference-datasets.md).

### Listing and filtering

The dataset lists accept a `name` filter, a `property` filter on the dataset's own `scientific_metadata`, and an `experiment_property` filter on a property carried by its *parent experiment*:

```text
GET /v1/facilities/mastu/datasets?name=equilibrium
GET /v1/facilities/mastu/datasets?name=equilibrium&experiment_property=elm
```

The second form answers a question spanning both levels ("equilibrium datasets from experiments that had an ELM train") in one request. Datasets that don't belong to an experiment never match an `experiment_property` filter. Experiment- and facility-scoped dataset lists accept `property` on the same terms. See [Finding annotated records](index.md#finding-annotated-records).

Every dataset listing can also be filtered by the Activity that generated each dataset, the one its `activity_id` names:

| Parameter | Lists the datasets generated by |
| --- | --- |
| `activity_id` | This Activity |
| `activity_type` | Activities of this type: `measurement`, `simulation`, `analysis` or `calibration` |
| `source` | Activities carried out by the source with this name, such as `jintrac` |

```text
GET /v1/datasets?activity_id=12                                     # what Activity 12 generated
GET /v1/datasets?activity_type=simulation&source=jintrac            # every JINTRAC output
GET /v1/facilities/mast/experiments/30420/datasets?activity_type=simulation  # simulated data for one experiment
```

A dataset with no `activity_id` never matches these filters.

## Distribution

A Distribution is a physical access path for a Dataset, describing *how* to retrieve the data.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `url` | string | Yes | Download or access URL (e.g. `s3://fds-data/shots/30421/equilibrium`) |
| `group` | string | No | Group inside the file at `url` that holds the dataset, when the file holds several (see below) |
| `ref` | string | No | Point in the history of the store at `url` that holds the data, such as an Icechunk tag. Unset when `url` alone says what to open (see below) |
| `conforms_to` | string | No | http or https URL of the schema this copy follows, such as an IMAS Data Dictionary version (see below) |
| `media_type` | string | No | IANA media type (e.g. `application/x-zarr`, `application/x-hdf5`) |
| `format` | string | No | Human-readable format label (e.g. `NetCDF4`, `HDF5`) |
| `endpoint_url` | string | No | Storage endpoint, used for credential vending |
| `region` | string | No | Storage region, used for credential vending |
| `storage_options_type` | enum | No | Which consumer library `storage_options` is rendered for (see below) |

A Distribution has no access policy of its own: FDS applies the Dataset's to every distribution, for both metadata and credentials. Some copies may be harder to reach than that level suggests, such as a proprietary-format copy behind a site firewall or a data-access layer alongside an open-format copy in public storage. That restriction belongs to the infrastructure, not to FDS, so register at least one distribution that is as available as the Dataset's level says.

In most cases a Dataset will have exactly one Distribution, and you won't need to think about the distinction. The Dataset endpoints return the primary distribution's `url`, `group`, `ref`, `conforms_to`, `media_type`, and `format` inlined directly on the Dataset response, so there is nothing extra to fetch.

### How the data is opened

When FDS vends credentials it also renders them as `storage_options`, ready to pass to whichever
library opens the data. `storage_options_type` says which library that is:

| Value | For | Shape |
| --- | --- | --- |
| `fsspec_s3` | s3fs, xarray, zarr, dask, pyarrow | `key`, `secret`, `token`, `client_kwargs` |
| `icechunk_s3` | `icechunk.s3_storage()` | `access_key_id`, `secret_access_key`, `session_token`, `endpoint_url`, `region` |
| unset | Anything opened by its URL alone, such as an HTTPS download or an MDSplus reference | FDS renders no `storage_options` |

**Set it when you know, and FDS infers it when you do not.** An `s3://` URL whose `media_type`
mentions Icechunk is taken as `icechunk_s3`, any other `s3://` URL as `fsspec_s3`, and anything
else is left unset.

Azure and Google Cloud Storage leave it unset and still get `storage_options`, because each has
one library and the URL scheme names it. `gs://` and `gcs://` get gcsfs options (`token`).
`az://`, `abfs://` and `abfss://` get adlfs options: `account_name` with `sas_token`, or with `anon`
for public data. For public data FDS takes the storage account from the URL when it names one, as
in `abfs://container@account.dfs.core.windows.net/path`, and otherwise from the Azure provider
configured for the distribution's `endpoint_url`.

The inference is right for the common cases and wrong in one that matters: an Icechunk store
registered under a generic media type such as `application/x-zarr` is taken for plain Zarr, so the
credentials come back in the wrong shape for the opener you are about to use. Setting
`storage_options_type` explicitly removes the guess.

On any other URL, an unset value is also the reason `include_storage_options=true` can come back
with nothing: FDS will not invent a shape for a distribution it cannot place.

Multiple distributions are supported when the same data is available in more than one form: as both Zarr and HDF5, through several access endpoints, or written against different versions of a schema. All distributions of a Dataset carry the same information, and data that differs belongs in a separate Dataset. Additional distributions can be registered via `POST /datasets/{id}/distributions`.

### A file holding several datasets

HDF5 and NetCDF files often hold several datasets as groups, for example one file per experiment with a group for each IMAS IDS. Register each dataset's distribution with the file's `url` and the dataset's `group`:

```json
{
  "url": "s3://fds-data/shots/30421.nc",
  "group": "equilibrium",
  "media_type": "application/x-netcdf",
  "format": "NetCDF-4"
}
```

The distribution is then the dataset's data and nothing more, so it can sit alongside a Zarr store of the same group as an interchangeable alternative. Leave `group` unset when `url` addresses the dataset on its own, as a Zarr group's URL does.

Credentials are vended for the whole file, since object storage cannot grant access to part of one. A reader still fetches little more than the group if it reads in small blocks. With s3fs's default 50 MB read-ahead, reading one group can transfer more than the whole file.

```python
import s3fs
import xarray as xr

fs = s3fs.S3FileSystem(**storage_options)
f = fs.open(
    "s3://fds-data/shots/30421.nc", block_size=4 * 2**20, cache_type="blockcache"
)
ds = xr.open_dataset(f, engine="h5netcdf", group="equilibrium")
```

### A point in a store's history

Some stores keep their own history. Each commit to an Icechunk repository makes a new snapshot and keeps the earlier ones, and a tag names a snapshot. Set `ref` to the tag that holds the dataset's data, and readers open the store there:

```json
{
  "url": "s3://fds-data/shots/50000/analysed/thomson_scattering",
  "ref": "v1",
  "media_type": "application/vnd.icechunk+zarr"
}
```

```python
repo = icechunk.Repository.open(icechunk.s3_storage(**storage_options))
session = repo.readonly_session(tag="v1")
ds = xr.open_zarr(session.store, group="thomson_scattering", consolidated=False)
```

`ref` is for stores that name their versions outside the URL, as Icechunk does. Leave it unset when `url` alone says what to open. For an Icechunk repository that is the tip of branch `main`, its newest data, which suits data meant to keep changing, such as a store that grows as experiments are added. Some stores name a version in the URL itself, such as a commit id in the path: register that URL and leave `ref` unset. FDS stores `ref` as given and does not check that it exists. Name a tag rather than a snapshot id: expiring old snapshots keeps tagged ones, while an untagged snapshot can be expired and its data deleted. [Changes & Versions](versions.md#when-the-data-changes) shows how a ref keeps an earlier version readable after the store is corrected.

### The same data in another schema

Some data is written against a schema that changes over time. IMAS data follows a version of the Data Dictionary, and versions rename and remove fields. Version 4.0.0 also changed the sign convention from COCOS 11 to COCOS 17, so `psi`, `ip` and other quantities have opposite signs in a DD 3 copy and a DD 4 copy of the same IDS.

Give each distribution a `conforms_to` naming the schema it follows. Copies in different schemas can then be distributions of one Dataset, which is cited, found and linked to its provenance once.

When you have another form of a dataset, decide how to register it:

| The other form | Register it as |
| --- | --- |
| Holds the same information in a different schema | Another distribution, with its own `conforms_to` |
| Lost information in conversion | A new Dataset, with `derived_from` naming the original |

**Naming the schema.** Name an IMAS Data Dictionary version by its Git tag, with the full version number:

```text
https://github.com/iterorganization/IMAS-Data-Dictionary/tree/4.0.0
```

Use exactly this form, so that consumers can compare the values of different datasets. COCOS follows from the version and is not recorded separately. Name any other schema by an http or https URL, such as the address of its documentation. FDS rejects anything else, such as `DD4` or `imas-dd:4.0.0`, but does not check that the schema exists or that the data follows it.

**Registering both copies.** Register the dataset with its DD 3 copy:

```json
{
  "name": "equilibrium",
  "url": "s3://fds-data/shots/30421/dd3/equilibrium",
  "media_type": "application/x-zarr",
  "conforms_to": "https://github.com/iterorganization/IMAS-Data-Dictionary/tree/3.42.0"
}
```

Then add the DD 4 copy with `POST /datasets/{id}/distributions`:

```json
{
  "url": "s3://fds-data/shots/30421/dd4/equilibrium",
  "media_type": "application/x-zarr",
  "conforms_to": "https://github.com/iterorganization/IMAS-Data-Dictionary/tree/4.0.0"
}
```

**Producing a copy.** IMAS-Python converts an IDS between versions with `imas.convert_ids`, including the COCOS sign changes:

```python
import imas

with imas.DBEntry("imas:hdf5?path=30421-dd3", "r") as entry:
    eq = entry.get("equilibrium", autoconvert=False)
eq_dd4 = imas.convert_ids(eq, "4.0.0")
```

It logs any data it cannot carry across, such as a field the new version removed. If it reports any for your data, the copy has lost information: register it as a new Dataset, not a distribution.

**Reading a copy.** Check `conforms_to` before comparing values from two distributions, or before passing a copy to code written for one version. IMAS-Python does not convert between major versions when reading: a plain `get` of DD 3 data raises an error under DD 4. Choose the distribution in the version you need, or convert it with `imas.convert_ids`.
