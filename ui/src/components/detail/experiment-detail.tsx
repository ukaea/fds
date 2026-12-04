'use client';

import { useState } from 'react';
import useSWR from 'swr';
import Link from 'next/link';
import { fetcher, API_BASE, FetchError } from '@/lib/api';
import { Dataset, Collection, Experiment } from '@/lib/types';
import { capitalise, useExperimentLabel, useFacilityLabel } from '@/lib/use-facility-label';
import { Database, ChevronRight, Globe, Layers, MapPin, SlidersHorizontal, Highlighter } from 'lucide-react';
import {
  availableProperties,
  possibleFromRecords,
  propertyQuery,
  withQuery,
} from '@/lib/properties';
import { dedupeById } from '@/components/resolved-ref';
import { PropertyFilter } from '@/components/property-filter';
import { JsonLdPanel } from '@/components/jsonld-panel';
import { SidePanelLayout } from '@/components/side-panel-layout';
import { DatasetCard } from '@/components/dataset-card';
import { DatasetResults } from '@/components/dataset-results';
import { PropertyBadges, ScientificMetadata } from '@/components/properties';
import { RelatedGroup } from '@/components/related-data';
import { ActivityBadge } from '@/components/activity-label';
import { MemberAnswers, useFederationMembers } from '@/components/member-datasets';
import { CollectionTabs } from '@/components/collection-tabs';

// At most this many datasets are shown from each other catalogue.
const MEMBER_PAGE_SIZE = 50;

function formatDate(iso?: string): string {
  if (!iso) return '';
  return new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

function CollectionSection({ collection }: { collection: Collection }) {
  const datasetCount = collection.datasets?.length ?? 0;

  return (
    <div>
      <div className="flex items-center gap-3 mb-4">
        <div className="bg-muted p-2 rounded-lg text-foreground">
          <Layers className="w-5 h-5" />
        </div>
        <div>
          <h2 className="text-xl font-semibold text-foreground">
            <Link href={`/collections/${collection.id}`} className="hover:text-primary transition-colors">
              {collection.title || collection.name}
            </Link>
          </h2>
          {collection.activity && (
            <div className="mt-1">
              <ActivityBadge activity={collection.activity} />
            </div>
          )}
        </div>
        <span className="text-sm text-muted-foreground ml-1">
          ({datasetCount} dataset{datasetCount !== 1 ? 's' : ''})
        </span>
      </div>

      {/* The collection's own annotations, kept apart from the experiment's above: a
          simulation may report H-mode on an experiment that never reached it. */}
      {collection.scientific_metadata && collection.scientific_metadata.length > 0 && (
        <div className="flex items-center gap-2 mb-4 flex-wrap">
          <span className="text-xs text-muted-foreground">Annotations:</span>
          <PropertyBadges properties={collection.scientific_metadata} />
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {collection.datasets?.map((dataset) => (
          <DatasetCard key={dataset.id ?? dataset.name} dataset={dataset} />
        ))}
      </div>
    </div>
  );
}

function experimentErrorMessage(error: unknown, facilityLabel: string, experimentLabel: string): string {
  const status = error instanceof FetchError ? error.status : undefined;
  if (status === 404) return `There is no ${experimentLabel} with this ID on ${facilityLabel}.`;
  if (status === 401 || status === 403) return `This ${experimentLabel} is restricted. Sign in with an account that has access to it.`;
  return `Something went wrong loading this ${experimentLabel}. Try again in a moment.`;
}

export default function ExperimentDetail({
  facilityName,
  experimentId,
}: {
  facilityName: string;
  experimentId: string;
}) {
  const facilityLabel = useFacilityLabel(facilityName);
  const experimentLabel = useExperimentLabel(facilityName);

  // The experiment itself carries its annotations (inline scientific_metadata) and, with
  // include_annotations, the annotation datasets expressed in its own frame.
  const { data: experiment, error: experimentError } = useSWR<Experiment>(
    facilityName && experimentId
      ? `${API_BASE}/facilities/${facilityName}/experiments/${experimentId}?include_annotations=true`
      : null,
    fetcher
  );

  const [propertyTokens, setPropertyTokens] = useState<string[]>([]);

  const datasetsUrl =
    facilityName && experimentId
      ? `${API_BASE}/facilities/${facilityName}/experiments/${experimentId}/datasets?include_geometry=true&include_calibration=true`
      : null;

  const { data: datasets, error, isLoading } = useSWR<Dataset[]>(datasetsUrl, fetcher);

  // The experiment's datasets narrowed to those carrying the selected properties.
  const { data: matchingDatasets, isLoading: matchingLoading } = useSWR<Dataset[]>(
    datasetsUrl && propertyTokens.length > 0
      ? withQuery(datasetsUrl, propertyQuery('property', propertyTokens))
      : null,
    fetcher,
    { keepPreviousData: true }
  );

  const { data: collections } = useSWR<Collection[]>(
    facilityName && experimentId ? `${API_BASE}/facilities/${facilityName}/experiments/${experimentId}/collections` : null,
    fetcher
  );

  // The same experiment in the other catalogues FDS searches, with the same annotation
  // filter as this experiment's own datasets.
  const members = useFederationMembers();
  const memberDatasetsUrl = withQuery(
    `${API_BASE}/federation/facilities/${facilityName}/experiments/${experimentId}/datasets`,
    propertyQuery('property', propertyTokens),
    `limit=${MEMBER_PAGE_SIZE}`
  );

  // Datasets already shown inside a collection
  const datasetIdsInCollections = new Set<number>(
    collections?.flatMap(col => col.datasets?.map(ds => ds.id).filter((id): id is number => id != null) ?? []) ?? []
  );
  // Annotation datasets are presented as the experiment's annotations, not as another
  // diagnostic, so keep them out of the plain dataset grid.
  const uncollectedDatasets = datasets?.filter(
    ds => ds.id != null && !datasetIdsInCollections.has(ds.id!) && !ds.annotates
  ) ?? [];

  // Reference data resolved for this experiment, aggregated across its datasets.
  const resolvedGeometry = dedupeById((datasets ?? []).flatMap(ds => ds.geometry ?? []));
  const resolvedCalibration = dedupeById((datasets ?? []).flatMap(ds => ds.calibration ?? [])).sort(
    (a, b) => (a.calibration_stage ?? 0) - (b.calibration_stage ?? 0)
  );

  // Without this an experiment that cannot be read renders as one with no data. A
  // restricted experiment can still hold datasets the caller may read, so those stay;
  // the experiment's own metadata, annotations included, does not.
  if (experimentError) {
    const restricted =
      experimentError instanceof FetchError && (experimentError.status === 401 || experimentError.status === 403);
    const readable = restricted ? (datasets?.filter((ds) => !ds.annotates) ?? []) : [];
    return (
      <div className="container mx-auto px-4 py-8">
        <h1 className="text-3xl font-bold text-foreground mb-2">{capitalise(experimentLabel)} #{experimentId}</h1>
        <p className="text-muted-foreground mb-4">{experimentErrorMessage(experimentError, facilityLabel, experimentLabel)}</p>
        <Link href={`/facilities/${facilityName}`} className="text-primary hover:underline">
          Back to {facilityLabel}
        </Link>
        {readable.length > 0 && (
          <div className="mt-10">
            <div className="flex items-center gap-3 mb-4">
              <div className="bg-muted p-2 rounded-lg text-foreground">
                <Database className="w-5 h-5" />
              </div>
              <h2 className="text-xl font-semibold text-foreground">Available Datasets</h2>
              <span className="text-sm text-muted-foreground">({readable.length})</span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {readable.map((dataset) => (
                <DatasetCard key={dataset.id ?? dataset.name} dataset={dataset} />
              ))}
            </div>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="container mx-auto px-4 py-8">
      <div className="mb-8">
        <div className="flex items-center text-sm text-muted-foreground mb-2">
          <Link href={`/facilities/${facilityName}`} className="hover:text-primary transition-colors">{facilityLabel}</Link>
          <ChevronRight className="w-4 h-4 mx-2" />
          <span className="text-foreground font-medium">{capitalise(experimentLabel)} #{experimentId}</span>
        </div>
        <h1 className="text-3xl font-bold text-foreground mb-2">{capitalise(experimentLabel)} #{experimentId}</h1>
        <p className="text-muted-foreground">{experiment?.description || `Scientific data and collections for this ${experimentLabel}.`}</p>
        {experiment?.t0_at && (
          <p className="text-sm text-muted-foreground mt-2">
            <span className="uppercase text-xs font-bold tracking-wider">t=0</span>{' '}
            <span className="font-mono">{formatDate(experiment.t0_at)}</span>
            <span className="ml-2">— the {experimentLabel}&apos;s relative time base zero</span>
          </p>
        )}
      </div>

      <SidePanelLayout
        side={
          <>
            {/* Annotations on the experiment record itself — metadata, not a dataset,
                so it sits with the experiment rather than with the data resolved for it. */}
            <ScientificMetadata properties={experiment?.scientific_metadata} className="mb-6" />

            {/* Annotations carried by this experiment's datasets, describing the data
                itself rather than the plasma. Absent on most experiments, in which case
                this and the filtered view never appear. */}
            <PropertyFilter
              label="Filter datasets by annotation"
              properties={availableProperties(datasets)}
              selected={propertyTokens}
              onChange={setPropertyTokens}
              possible={possibleFromRecords(datasets, propertyTokens)}
            />

            <JsonLdPanel url={`${API_BASE}/facilities/${facilityName}/experiments/${experimentId}`} />
          </>
        }
      >
        {isLoading && (
          <div className="card p-6 text-center text-muted-foreground">Loading datasets…</div>
        )}
        {error && (
          <div className="card p-6 text-center text-destructive">Failed to load datasets.</div>
        )}

        {/* Filtering answers with one flat list. The collections below group every
            dataset they hold, so a filtered count against them would not add up. */}
        {propertyTokens.length > 0 && (
          <div className="mb-10">
            <div className="flex items-center gap-3 mb-4">
              <div className="bg-muted p-2 rounded-lg text-foreground">
                <Database className="w-5 h-5" />
              </div>
              <h2 className="text-xl font-semibold text-foreground">Matching Datasets</h2>
              <span className="text-sm text-muted-foreground">
                ({matchingDatasets?.length ?? 0} of {datasets?.length ?? 0})
              </span>
            </div>
            {matchingLoading && !matchingDatasets ? (
              <div className="card p-6 text-center text-muted-foreground">Loading datasets…</div>
            ) : (
              <DatasetResults
                datasets={matchingDatasets}
                emptyMessage={`No datasets in this ${experimentLabel} carry every selected annotation.`}
              />
            )}
          </div>
        )}

        {/* One tab per collection */}
        {propertyTokens.length === 0 && collections && collections.length > 0 && (
          <CollectionTabs facilityName={facilityName} collections={collections}>
            {(collection) => <CollectionSection collection={collection} />}
          </CollectionTabs>
        )}

        {/* Datasets not in any collection */}
        {propertyTokens.length === 0 && uncollectedDatasets.length > 0 && (
          <div>
            <div className="flex items-center gap-3 mb-4">
              <div className="bg-muted p-2 rounded-lg text-foreground">
                <Database className="w-5 h-5" />
              </div>
              <h2 className="text-xl font-semibold text-foreground">Other Datasets</h2>
              <span className="text-sm text-muted-foreground">({uncollectedDatasets.length})</span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {uncollectedDatasets.map((dataset) => (
                <DatasetCard key={dataset.id ?? dataset.name} dataset={dataset} />
              ))}
            </div>
          </div>
        )}

        {/* Datasets resolved for this experiment: the reference versions its data reads
            against, and the annotation datasets localising them. */}
        {(resolvedGeometry.length > 0 || resolvedCalibration.length > 0 || (experiment?.annotations?.length ?? 0) > 0) && (
          <div className="mt-10">
            <div className="flex items-center gap-3 mb-4">
              <div className="bg-muted p-2 rounded-lg text-foreground">
                <Database className="w-5 h-5" />
              </div>
              <h2 className="text-xl font-semibold text-foreground">Related Data</h2>
              <span className="text-sm text-muted-foreground">resolved for this {experimentLabel}</span>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              <RelatedGroup icon={MapPin} label="Geometry" datasets={resolvedGeometry} />
              <RelatedGroup
                icon={SlidersHorizontal}
                label="Calibration"
                hint="— applied in order"
                datasets={resolvedCalibration}
              />
              <RelatedGroup
                icon={Highlighter}
                label="Annotations"
                hint={`— on this ${experimentLabel}'s axes`}
                datasets={experiment?.annotations}
              />
            </div>
          </div>
        )}

        {!isLoading && !error && datasets?.length === 0 && (
          <div className="py-12 text-center text-muted-foreground border border-dashed border-border rounded-lg">
            No datasets found for this {experimentLabel}.
          </div>
        )}

        {!!members?.length && (
          <div className="mt-10">
            <div className="flex items-center gap-3 mb-4">
              <div className="bg-muted p-2 rounded-lg text-foreground">
                <Globe className="w-5 h-5" />
              </div>
              <h2 className="text-xl font-semibold text-foreground">Datasets in Other Catalogues</h2>
              <span className="text-sm text-muted-foreground">on this {experimentLabel}, kept where they are</span>
            </div>
            <MemberAnswers members={members} url={memberDatasetsUrl} limit={MEMBER_PAGE_SIZE} />
          </div>
        )}
      </SidePanelLayout>
    </div>
  );
}
