# Experiment

One operation of a [Facility](facility.md) that produces data, with an ID unique within the facility: a shot on MAST, a pulse on JET, a test on a rig. A facility's pages call its experiments by the word in its `experiment_label`.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `id` | string | Yes | Experiment ID/number (e.g. `30421`) |
| `facility_name` | string | No | Parent facility (taken from the URL path) |
| `started_at` | datetime | No | When the experiment began. Not `created_at`, which is when FDS listed the experiment: see [When FDS listed a record](index.md#when-fds-listed-a-record) |
| `ended_at` | datetime | No | When the experiment ended |
| `duration` | float | No | Duration in seconds; must equal `ended_at − started_at` when both are set |
| `t0_at` | datetime | No | Wall-clock instant of the experiment's relative time base zero (`t=0`), e.g. plasma breakdown; may differ from `started_at`. Provider-declared and optional; FDS stores it but never applies it to convert event times or assume datasets share a time base |
| `persistent_identifier` | string | No | A DOI or other persistent identifier registered for the experiment. See [Persistent identifiers](../dcat-jsonld.md#persistent-identifiers) |
| `issued` | date | No | When the experiment was formally published, the date a citation gives (`dct:issued`). Not when FDS listed it |
| `description` | string | No | Extended description |
| `publisher` | string | No | Institution making the data available (`dct:publisher`) |
| `creator` | string | No | Person or team who conducted the experiment (`dct:creator`) |
| `access_level` | enum | No | `public`, `embargoed`, or `restricted`; overrides facility default if set |
| `read_roles` | list[string] | No | Roles that may read the experiment's restricted records, any one being enough; see [Read and write roles](../access-control.md#read-and-write-roles). Inherits from facility if null |
| `write_roles` | list[string] | No | Roles that may change the experiment and write the records in it; only `fds-admin` sets it. Inherits from facility if null |
| `allowed_idps` | list[string] | No | Trusted identity-provider issuers; inherits from facility if null |
| `scientific_metadata` | list | No | Experimental conditions, see [Scientific metadata](index.md#scientific-metadata) below |

Experiments are created under their parent facility:

=== "curl"

    ```bash
    curl -X POST "$API/facilities/mast/experiments" \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"id": "30421", "facility_name": "mast", "access_level": "public"}'
    ```

=== "Python (requests)"

    ```python
    requests.post(
        f"{API}/facilities/mast/experiments",
        headers=headers,
        json={"id": "30421", "facility_name": "mast", "access_level": "public"},
    ).raise_for_status()
    ```

=== "Python (httpx2)"

    ```python
    httpx2.post(
        f"{API}/facilities/mast/experiments",
        headers=headers,
        json={"id": "30421", "facility_name": "mast", "access_level": "public"},
    ).raise_for_status()
    ```

=== "JavaScript (fetch)"

    ```javascript
    await fetch(`${API}/facilities/mast/experiments`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({ id: "30421", facility_name: "mast", access_level: "public" }),
    });
    ```

## Listing and filtering

Experiments are listed under their facility, and can be filtered by property:

```text
GET /v1/facilities/mast/experiments
GET /v1/facilities/mast/experiments?property=disruption
GET /v1/facilities/mast/experiments?property=confinement_mode:H-mode
```

See [Finding annotated records](index.md#finding-annotated-records) for the full syntax.
