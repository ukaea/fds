# Data Model

FDS organises fusion data into a three-level hierarchy, with **Collections** as a first-class grouping mechanism at any level.

## Hierarchy

```text
Global
├── Dataset
├── Collection: (Dataset, Dataset, …)
└── Facility  (e.g. MAST, JET, a test rig)
    ├── Dataset
    ├── Collection: (Dataset, Dataset, …)
    └── Experiment  (e.g. a MAST shot, a JET pulse, a rig test)
        ├── Dataset
        └── Collection: (Dataset, Dataset, …)
                      └── Collection: (Dataset, Dataset, …)
```

Datasets and Collections can exist at any scope level: Global, Facility, or Experiment. A Collection can contain other Collections as well as Datasets.

## Dates and times

Every datetime is an instant, and FDS returns it in UTC with a `Z` suffix:
`2012-01-27T15:52:00Z`. Send one with an offset, such as
`2012-07-03T10:15:00+01:00`, and FDS stores that instant. Send one without an
offset and it is taken to be UTC, so a local time sent that way is stored an
hour out during summer time. Include the offset, or convert to UTC first.

### When FDS listed a record

Every Facility, Experiment, Dataset and Collection also carries two fields that FDS
sets itself:

| Field | Description |
| --- | --- |
| `created_at` | When FDS listed the record |
| `updated_at` | When FDS last changed the record |

They describe FDS's entry, not the thing it describes. Experiment 28352 ran in
2012 and listed in 2026, so its `started_at` is in 2012 and its `created_at` in
2026. In JSON-LD they appear on the [catalogue record](../dcat-jsonld.md#the-resource-and-fdss-record-of-it),
not on the resource.

## Scientific metadata

The `scientific_metadata` field on Experiment, Dataset and Collection holds a structured list of experimental conditions. Each entry is a `{name, value, unit, description}` property:

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `name` | string | Yes | Property identifier (e.g. `plasma_current`) |
| `value` | string, number, boolean or null | Unless a group | A single value. An object is written as a [group](#groups), and several values as several properties with the same name |
| `unit` | string | No | Unit for physical quantities (e.g. `MA`, `T`) |
| `description` | string | No | Free-text explanation |
| `extent` | object | No | Optional 1D range that localises the property on one named axis, making it an *annotation* (see below) |
| `properties` | list | No | The properties inside a [group](#groups), in place of a `value` |

```json
"scientific_metadata": [
  {"name": "plasma_current", "value": 0.8, "unit": "MA"},
  {"name": "toroidal_field", "value": -0.5, "unit": "T"},
  {"name": "confinement_mode", "value": "H-mode"},
  {"name": "heating", "value": "NBI"},
  {"name": "heating", "value": "ECRH"},
  {"name": "disrupted", "value": false}
]
```

In JSON-LD, these are mapped to `schema:additionalProperty` / `schema:PropertyValue` nodes, making them indexable by Google Dataset Search. See [Semantic Metadata](../dcat-jsonld.md).

### Annotations

A property may carry an optional `extent`: a 1D range on one named axis of the data, making it an *annotation*. Time is the common case (an H-mode window, a disruption), but the axis can be any dimension the store has, such as frequency for an MHD mode. A property with no `extent` is a plain scalar property.

| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `dimension` | string | Yes | The axis the range is on (e.g. `time`, `frequency`, `x`); free text, not validated against the store |
| `start` | number | Yes | Coordinate on that axis, in the axis's own frame (may be negative) |
| `end` | number | No | Range end; omit for a point (a single instant or slice) |
| `unit` | string | No | Unit of `start`/`end` on that axis (e.g. `s`, `Hz`) |

```json
"scientific_metadata": [
  {"name": "confinement_mode", "value": "H-mode", "extent": {"dimension": "time", "start": 1.0, "end": 2.0}},
  {"name": "disruption", "value": true, "extent": {"dimension": "time", "start": 3.4}},
  {"name": "mode", "value": "n=1 tearing", "extent": {"dimension": "frequency", "start": 8000, "end": 12000, "unit": "Hz"}}
]
```

`start`/`end` are coordinates on the named axis, in that axis's own frame, so a consumer overlays them directly on the axis it plots the signal against. Time is not privileged: aligning an experiment-level `time` extent to a particular diagnostic's axis is the consumer's job and is not guaranteed, since processing may put that diagnostic on a different base. An Experiment can declare `t0_at`, the wall-clock instant of its relative `t=0`, so a provider can communicate the offset from `started_at`; FDS stores it but never uses it to convert event times or to assume two datasets share a time base.

Only 1D localisation can be stored in the metadata. Multi-dimensional regions (a mask, a 2D shape) and dense series (every ELM in an experiment) are referenced as [annotation datasets](reference-datasets.md#annotation-datasets).

A `time` extent projects to a [W3C Time](https://www.w3.org/TR/owl-time/) `time:Interval` in JSON-LD; an extent on any other axis projects to a numeric range.

### Groups

A property can hold a list of `properties` instead of a `value`. It is then a group, which keeps together what belongs together: here each beam's source stays with its power.

```json
"scientific_metadata": [
  {"name": "nbi", "description": "Neutral beam heating, one group per beam line.",
   "properties": [
     {"name": "beam", "properties": [
       {"name": "source", "value": "SS"},
       {"name": "power", "value": 1.6, "unit": "MW"}]},
     {"name": "beam", "properties": [
       {"name": "source", "value": "SW"},
       {"name": "power", "value": 1.4, "unit": "MW"}]}]}
]
```

A group has a `name`, at least one property, and optionally a `description` and an `extent`. It has no `value`, `unit` or `kind`, since those describe a value. A group can hold groups, to any depth, and can repeat, as `beam` does.

A group's `extent` covers everything inside it, and the properties inside a group have no extent of their own. An annotation with several attributes is one group that states once where it applies:

```json
{"name": "elm",
 "extent": {"dimension": "time", "start": 0.20, "end": 0.45, "unit": "s"},
 "properties": [
   {"name": "count", "value": 14},
   {"name": "frequency", "value": 56, "unit": "Hz"}]}
```

A property inside a group is named by its **path**: the names from the outermost group down, joined by `.`, as `nbi.beam.power` or `elm.frequency`. Names cannot contain `.`, or `:`, which separates a path from a value in a filter.

In JSON-LD a group is a `schema:PropertyValue` whose `schema:value` holds the properties inside it. See [Experiment as `dcat:Catalog`](../dcat-jsonld.md#experiment-as-dcatcatalog).

### Finding annotated records

Experiment, Dataset and Collection list endpoints accept a `property` parameter that filters on `scientific_metadata`, in one of two forms:

| Form | Meaning | Example |
| --- | --- | --- |
| `name` | The property is present, whatever its value | `?property=disruption` |
| `name:value` | The property is present with this value | `?property=confinement_mode:H-mode` |

```text
GET /v1/facilities/mast/experiments?property=disruption
GET /v1/facilities/mast/experiments?property=confinement_mode:H-mode
```

Repeat the parameter to give more than one. Whether that broadens or narrows the result depends on whether you repeat the same property:

- **The same property with different values matches an experiment with any of them.**
- **Different properties must all match.**

```text
GET /v1/facilities/mast/experiments?property=heating:SS Beam&property=heating:SW Beam
```

Experiments heated by either beam, because both values are `heating`.

```text
GET /v1/facilities/mast/experiments?property=disruption&property=elm
```

Only experiments that had both, because `disruption` and `elm` are different properties.

The two combine, so this asks for experiments on either beam that also had a disruption:

```text
GET /v1/facilities/mast/experiments?property=heating:SS Beam&property=heating:SW Beam&property=disruption
```

This is what ticking two values in one filter and one in another means.

Requiring *several values of one property at once*, such as an experiment that was in L-mode and later in H-mode, is a different question. It needs nesting that a query string cannot express.

Only the first `:` separates name from value, so a value may itself contain one (`?property=mode:n=1:tearing` looks for the value `n=1:tearing`). A trailing separator with no value is rejected: omit it to filter on presence alone.

Values are compared against the text you supply or its natural type, so `?property=disruption:true` matches a stored boolean `true` as well as the string `"true"`.

Every form takes a path in place of a name, to reach a property inside a [group](#groups):

```text
GET /v1/facilities/mast/experiments?property=nbi.beam.source:SW
GET /v1/facilities/mast/experiments?property_min=nbi.beam.power:1.5
```

A path names one place: `?property=source:SW` does not match `nbi.beam.source`. A group's own path, such as `?property=nbi`, matches the records that carry the group. With a value it matches nothing, because a group has none.

When several filters name properties in the same group, one entry of that group has to match all of them. `?property=nbi.beam.source:SW&property_min=nbi.beam.power:1.5` asks for a beam that is SW and ran at 1.5 MW or more, so an experiment whose SW beam ran at 1.4 MW does not match, even though its SS beam ran at 1.6 MW. Two values of one path are alternatives: `?property=nbi.beam.source:SS&property=nbi.beam.source:SW` asks for a beam that is either. Asking for two beams at once, such as an experiment on which both ran above 1.5 MW, is like asking for an experiment in L-mode and later in H-mode: more than a query string can express.

`property_min` and `property_max` bound a numeric value:

```text
GET /v1/facilities/mast/experiments?property_min=plasma_current_max:700000
GET /v1/facilities/mast/experiments?property_min=plasma_current_max:700000&property_max=plasma_current_max:900000
```

Bounds combine with AND and with any `property` filter. A record whose value for that name is not a number is skipped rather than matched.

Experiment lists also accept `id_prefix`, which keeps the experiments whose ID starts with it. This finds experiments 30400 to 30499:

```text
GET /v1/facilities/mast/experiments?id_prefix=304
```

Dataset and collection lists accept `experiment_id_prefix` in the same way: it keeps the records on an experiment whose ID starts with it, and a record on no experiment never matches. With an Activity filter it finds the Activities that modelled an experiment, on any facility:

```text
GET /v1/collections?activity_type=simulation&source=jintrac&experiment_id_prefix=30420
```

Dataset lists additionally accept `experiment_property`, which filters on an annotation carried by the dataset's *parent experiment* rather than the dataset itself. With `name` it answers questions spanning both levels in one request:

```text
GET /v1/facilities/mastu/datasets?name=equilibrium&experiment_property=elm
```

Datasets that belong to no experiment never match an `experiment_property` filter. Annotation names are not validated, so a name that nothing uses returns an empty list rather than an error.

### Discovering what to filter on

Annotation names are an open vocabulary, so a facility's experiments tell you what they can be filtered by:

```text
GET /v1/facilities/mast/experiments/properties
```

```json
{
  "total": 5300,
  "properties": [
    {"name": "flat_top", "records": 5300, "distinct": 1, "values": ["true"]},
    {"name": "campaign", "records": 5300, "distinct": 6, "values": ["M5", "M6", "M7", "M8", "M9", "M9a"]},
    {"name": "plasma_current_max", "records": 5300, "distinct": 5267, "unit": "A"}
  ]
}
```

Each entry gives the number of experiments carrying that name, the number of distinct values it takes, and its **kind**:

| kind | what it is | how to filter it |
| --- | --- | --- |
| `term` | a value drawn from a vocabulary | equality, with `property` |
| `quantity` | a magnitude on a scale | range, with `property_min` / `property_max` |
| `text` | prose written for a human | not filterable; never listed |

A group is not an entry. Each property inside it is, named by its path, such as `nbi.beam.power`. When a filter names a property inside a group, the summary describes only the group entries that match it: with `?property=nbi.beam.source:SW`, `nbi.beam.power` reports the SW beam's power, not both beams'.

A producer sets `kind` on the property to say what a value is. When they have not, FDS infers it from the values in scope: a handful of repeated values is a term whether or not those values are numbers, a number that differs on nearly every record is a quantity, and text that is near-unique per record is prose. [Scientific Metadata](scientific-metadata.md) covers what to declare and how each kind is presented.

A `term`'s values appear only when there are at most `max_values` of them, 20 by default and at most 200. Above that, fetch them a page at a time:

```text
GET /v1/facilities/mast/experiments/properties/objective/values?q=conditioning
```

That returns each matching value with the number of experiments carrying it, most common first. The name in the URL is a path for a property inside a group: `/v1/facilities/mast/experiments/properties/nbi.beam.source/values`. `unit` appears only when every record agrees on one, and `min`/`max` are set for quantities. A property carrying an extent, or inside a group that carries one, also reports the `dimension` it is localised on, which makes it an annotation: a claim about a region of the data rather than about the experiment as a whole.

`total` counts the experiments you may read, and the endpoint accepts the same `property` parameter as the listing, so a filtered scope can be counted exactly:

```text
GET /v1/facilities/mast/experiments/properties?property=campaign:M9
```

A property is left out when every experiment in scope has the same single value for it, because picking that value would not narrow anything. Add `include_constant=true` to list it anyway. A filter panel uses this to see which options are still possible once something has been picked.

Values a caller is not permitted to read never appear, so two callers can see different properties over the same facility.

Collection listings have the same summary. `GET /v1/collections/properties?activity_type=simulation` lists the properties the bundles of simulation runs carry, so a client can offer filters over Activities.

## URL structure

```text
GET /v1/facilities/{facility}/experiments/{experiment_id}/datasets          # list, one experiment
GET /v1/facilities/{facility}/experiments/{experiment_id}/collections       # list, one experiment
GET /v1/facilities/{facility}/datasets                          # list, whole facility
GET /v1/datasets                                           # list, every dataset
GET /v1/datasets/{id}                                      # one dataset, by ID
```

A path names one record by its ID: `GET`, `PATCH` and `DELETE` on `/v1/datasets/{id}`, `/v1/collections/{id}` and `/v1/sources/{id}` address the same record. Every dataset, collection and source listing takes `name` to find records by name, so `GET /v1/facilities/mast/experiments/30421/datasets?name=equilibrium` gives the experiment's equilibrium datasets. A name that matches nothing gives an empty page.

Datasets and Collections are siblings at each scope level. A Collection does not appear in a Dataset's path.

## Example: MAST experiment 30421

```text
Facility: mast
└── Experiment: 30421
    │   started_at: 2008-11-18T14:32:00Z
    │   creator: "MAST Team"
    │   scientific_metadata:
    │     - {name: "plasma_current", value: 0.4, unit: "MA"}
    │     - {name: "confinement_mode", value: "L-mode"}
    ├── Dataset: equilibrium    (EFIT reconstruction)
    ├── Dataset: magnetics      (calibrated IDS)
    ├── Dataset: thomson_scattering
    ├── … (10 more IDS datasets)
    └── Collection: experiment-data
        └── (all 13 IDS datasets above)
```
