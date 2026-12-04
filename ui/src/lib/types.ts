export interface Facility {
  name: string;
  title?: string;
  description?: string;
  // The singular noun this facility's users use for an experiment, such as `shot`.
  experiment_label: string;
  // Add other fields as per backend response
}

export interface Experiment {
  facility_name: string;
  id: string; // Changed from experiment_id: number to match backend ExperimentRead model
  started_at?: string;
  // Wall-clock instant of the experiment's relative t=0. Provider-declared; never used
  // to convert an annotation's coordinates into another frame.
  t0_at?: string;
  description?: string;
  scientific_metadata?: ScientificProperty[];
  // Resolved annotation datasets, populated by ?include_annotations.
  annotations?: Dataset[];
}

// A 1D range that localises a property on one named axis of the data. Its
// start/end are coordinates in that axis's own frame, not wall-clock times.
export interface Extent {
  dimension: string;
  start: number;
  end?: number | null; // absent = a point (an instant or a single slice)
  unit?: string | null;
}

// An entry in scientific_metadata. With an extent it is an *annotation*: the same
// property, localised on one axis. Without one it describes the whole record.
//
// A property holds either a value or `properties`. One that holds `properties`
// is a group, such as `nbi` holding a `beam` per beam line. A group has no
// value, unit or kind, and its extent covers everything inside it.
export interface ScientificProperty {
  name: string;
  value?: string | number | boolean | null;
  unit?: string | null;
  description?: string | null;
  extent?: Extent | null;
  // What the value is, as the producer declared it. Absent means FDS infers it.
  kind?: MetadataKind | null;
  properties?: ScientificProperty[] | null;
}

// What a scientific property's value is, as the producer declared it or as FDS
// inferred it. It says what the value *is*, not how to draw it; the control
// follows from the kind together with how many distinct values there are.
export type MetadataKind = 'term' | 'quantity' | 'text';

// One scientific-metadata property in scope. `name` is its path: its own name
// after those of the groups it sits in, joined by `.`, as `nbi.beam.power`.
// `values` is absent when there are too many to enumerate; `distinct` is always
// present, so absence is never ambiguous. `dimension` is set when the property
// carries an extent, or sits in a group that does, which makes it an
// annotation: a claim about a region of the data rather than the whole record.
// `text` names never appear, because prose describes a record rather than
// classifying it.
export interface AvailableProperty {
  name: string;
  records: number;
  distinct: number;
  kind: MetadataKind;
  unit?: string | null;
  description?: string | null;
  dimension?: string | null;
  min?: number | null;
  max?: number | null;
  values?: string[];
}

// `total` counts the records in scope after any filter, which is the count a
// listing page cannot give: the page is capped, the scope is not.
export interface AvailableProperties {
  total: number;
  properties: AvailableProperty[];
}

// A page of one name's values, for a vocabulary too large to enumerate inline.
export interface PropertyValue {
  value: string;
  records: number;
}

export interface PropertyValues {
  name: string;
  distinct: number;
  values: PropertyValue[];
}

export interface Dataset {
  id?: number;
  name: string;
  title?: string;
  facility_name?: string;
  experiment_id?: string;
  url?: string;
  created_at?: string;
  publisher?: string;
  level?: number;
  description?: string;
  license?: string;
  media_type?: string;
  creator?: string | null;
  version?: string | null;
  // Comma-separated, as stored.
  keywords?: string | null;
  temporal_start?: string | null;
  temporal_end?: string | null;
  quality_flag?: string | null;
  // Registered elsewhere (a DOI, say), as an absolute URI or compact form.
  persistent_identifier?: string | null;
  // When the data was formally published, as a date. Not created_at, which is
  // when FDS listed it.
  issued?: string | null;
  access_level?: string;
  effective_access_level?: string;
  activity_id?: number;
  activity?: ActivitySummary | null;
  // The datasets this one replaces, and those replacing it that the reader
  // may read: earlier and later versions of the same data.
  replaces?: number[] | null;
  replaced_by?: number[] | null;
  geometry_roles?: string[];
  geometry_references?: string[];
  calibration_roles?: string[];
  calibration_references?: string[];
  calibration_stage?: number | null;
  applies_to?: Coverage;
  scientific_metadata?: ScientificProperty[];
  // Set on an annotation dataset: the property it localises. Its subject
  // fixes the frame — subject_dataset, or else the experiment it belongs to.
  annotates?: string | null;
  subject_dataset?: number | null;
  // Resolved reference versions, populated by ?include_geometry / ?include_calibration.
  geometry?: Dataset[];
  calibration?: Dataset[];
  // Resolved annotations, populated by ?include_annotations. Frame-scoped: a
  // dataset resolves only the annotations whose subject it is.
  annotations?: Dataset[];
  // Every copy of the data, the default among them. url and media_type above
  // are the default's, inlined.
  distributions?: Distribution[] | null;
}

// One copy of a dataset's data. Copies carry the same information: the same
// data in another format, another store or another schema.
export interface Distribution {
  id: number;
  url: string;
  // The group inside the file at url that holds this dataset, when the file
  // holds several datasets.
  group?: string | null;
  // The point in the store's history holding this data, such as an Icechunk
  // tag, for stores that name versions outside the URL. Unset when the URL
  // alone says what to open; for Icechunk that is the tip of main.
  ref?: string | null;
  // URI of the schema this copy follows, such as an IMAS Data Dictionary
  // version. Values can differ between copies in different schemas.
  conforms_to?: string | null;
  endpoint_url?: string | null;
  region?: string | null;
  media_type?: string | null;
  format?: string | null;
  default_distribution: boolean;
  storage_options_type?: 'fsspec_s3' | 'icechunk_s3' | null;
}

export interface Coverage {
  experiments?: string[];
  experiment_ranges?: { from_experiment: string; to_experiment?: string | null }[];
  date_ranges?: { from_date: string; to_date?: string | null }[];
}

export interface Collection {
  id: number;
  name: string;
  title?: string;
  description?: string;
  facility_name?: string | null;
  experiment_id?: string | null;
  access_level?: string;
  effective_access_level?: string;
  activity_id?: number | null;
  activity?: ActivitySummary | null;
  // The collections this one replaces, and those replacing it that the reader
  // may read: earlier and later versions, such as passes of a processing chain.
  replaces?: number[] | null;
  replaced_by?: number[] | null;
  root_url?: string | null;
  created_at?: string;
  scientific_metadata?: ScientificProperty[];
  datasets?: Dataset[];
  child_collections?: Collection[];
}

export type ActivityType = 'measurement' | 'simulation' | 'analysis' | 'calibration';

// The Activity that generated a dataset or collection, as FDS inlines it on
// every read so a list can say what produced each row. The record's activity_id
// links to the rest.
export interface ActivitySummary {
  activity_type?: ActivityType | null;
  source?: string | null;
  source_version?: string | null;
  started_at?: string | null;
}

export interface Activity {
  id: number;
  // Optional executor agent: a raw acquisition names no agent, just its instrument.
  source_id?: number | null;
  activity_type?: ActivityType;
  source_version?: string;
  parameters?: Record<string, unknown>;
  started_at?: string;
  ended_at?: string;
}

export type SourceKind = 'software' | 'instrument' | 'person' | 'organization';

export interface Source {
  id: number;
  name: string;
  description?: string;
  // The facility the source belongs to; absent for a global source.
  facility_name?: string | null;
  // How the source projects into the PROV-O graph. null = unclassified.
  kind?: SourceKind | null;
}

// An agent associated with an Activity, with its role (prov:wasAssociatedWith).
export interface ActivityAgent {
  activity: number;
  source_id: number;
  role: string;
}

// A delegation edge on an Activity (prov:actedOnBehalfOf).
export interface ActivityDelegation {
  activity: number;
  subordinate_source: number;
  responsible_source: number;
}

// Another catalogue FDS asks when someone searches across catalogues.
export interface FederationMember {
  id: string;
  title: string;
}

// A dataset another catalogue holds, as the JSON-LD node FDS passes on, written
// with FDS's context. Only the terms the UI reads are named; a member may send
// any others.
export interface MemberDataset {
  '@id': string;
  '@type'?: string | string[];
  title?: unknown;
  'fuel:facility'?: unknown;
  'fuel:experiment'?: unknown;
  'dcat:distribution'?: unknown;
  'prov:wasGeneratedBy'?: unknown;
  [term: string]: unknown;
}

// One member's answer to a federated search: its datasets, or why it gave none.
export interface MemberAnswer {
  member: FederationMember;
  status: 'answered' | 'failed';
  detail?: string;
  datasets: MemberDataset[];
}

export interface FederatedSearch {
  '@context': Record<string, unknown>;
  answers: MemberAnswer[];
}
