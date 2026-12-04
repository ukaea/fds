# Facility

Whatever holds [Experiments](experiment.md): a tokamak, a test rig, a materials test facility. An experiment's ID is unique within its facility.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `name` | string | Yes | Short, unique name (e.g. `mast`, `mastu`). Stored lower-cased, so `/facilities/MAST` and `/facilities/mast` resolve the same facility. Cannot be changed after creation; set `title` instead. `PATCH` returns 403 for a changed or `null` name; case-only changes are allowed |
| `title` | string | No | Display name, e.g. `MAST Upgrade` for the facility named `mastu`. Clients show this in preference to `name` |
| `description` | string | No | Extended description |
| `persistent_identifier` | string | No | An instrument identifier (PIDINST) registered for the facility. See [Persistent identifiers](../dcat-jsonld.md#persistent-identifiers) |
| `type` | string | No | Kind of facility (`tokamak`, `stellarator`, `test rig`, …) |
| `experiment_label` | string | No | The singular noun this facility's users use for an experiment, in lower case, such as `shot` or `pulse`. Defaults to `experiment`. The UI uses it wherever it names one of this facility's experiments, adding "s" for the plural, and says "experiment" where no single facility is meant. It changes no path, field or JSON-LD term |
| `publisher` | string | No | Institution making the facility catalog available (`dct:publisher`) |
| `creator` | string | No | Person or team responsible for the facility (`dct:creator`) |
| `access_level` | enum | No | Default access level inherited by Experiments and Datasets |

Register one with a `POST` (see [Access Control → Authentication](../access-control.md#authentication)
for `TOKEN`):

=== "curl"

    ```bash
    curl -X POST "$API/facilities/" \
      -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"name": "mast", "title": "MAST", "type": "tokamak", "experiment_label": "shot",
           "description": "Spherical tokamak experiment at UKAEA Culham, studying plasma confinement at low aspect ratio.",
           "access_level": "public"}'
    ```

=== "Python (requests)"

    ```python
    requests.post(
        f"{API}/facilities/",
        headers=headers,
        json={
            "name": "mast",
            "title": "MAST",
            "type": "tokamak",
            "experiment_label": "shot",
            "description": "Spherical tokamak experiment at UKAEA Culham, studying plasma confinement at low aspect ratio.",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "Python (httpx2)"

    ```python
    httpx2.post(
        f"{API}/facilities/",
        headers=headers,
        json={
            "name": "mast",
            "title": "MAST",
            "type": "tokamak",
            "experiment_label": "shot",
            "description": "Spherical tokamak experiment at UKAEA Culham, studying plasma confinement at low aspect ratio.",
            "access_level": "public",
        },
    ).raise_for_status()
    ```

=== "JavaScript (fetch)"

    ```javascript
    await fetch(`${API}/facilities/`, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        name: "mast",
        title: "MAST",
        type: "tokamak",
        experiment_label: "shot",
        description: "Spherical tokamak experiment at UKAEA Culham, studying plasma confinement at low aspect ratio.",
        access_level: "public",
      }),
    });
    ```
