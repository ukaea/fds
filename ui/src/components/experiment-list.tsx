'use client';

import { useState } from 'react';
import useSWR, { preload } from 'swr';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { Calendar, ChevronRight, Cpu } from 'lucide-react';
import { fetcher, API_BASE, FetchError } from '@/lib/api';
import { AvailableProperties, Collection, Experiment } from '@/lib/types';
import { propertyQuery, Ranges, withQuery } from '@/lib/properties';
import { usePossible } from '@/lib/use-possible';
import { useSettled } from '@/lib/use-settled';
import { pageUrl, usePagedList } from '@/lib/use-paged-list';
import { PropertyFilter } from '@/components/property-filter';
import { SidePanelLayout } from '@/components/side-panel-layout';
import { LoadMore } from '@/components/load-more';
import { SearchBox } from '@/components/search-box';
import { PropertyBadges } from '@/components/properties';
import { ClientDate } from '@/components/client-date';
import { capitalise, plural, useExperimentLabel } from '@/lib/use-facility-label';

const PAGE_SIZE = 100;

// A drag or a typed number changes a range many times a second, and each change
// costs several summaries that take about a second each, so the requests wait
// until the ranges have been still this long.
const RANGE_SETTLE_MS = 400;

function experimentUrl(facilityName: string, experimentId: string): string {
  return `${API_BASE}/facilities/${facilityName}/experiments/${encodeURIComponent(experimentId)}`;
}

export function experimentsUrl(facilityName: string): string {
  return `${API_BASE}/facilities/${facilityName}/experiments/`;
}

// No trailing slash: the listing's costs a 307 through the proxy, and this url
// is shared as an SWR key by three components, so it is worth getting right.
export function experimentPropertiesUrl(facilityName: string): string {
  return `${API_BASE}/facilities/${facilityName}/experiments/properties`;
}

// Values of one name, searched server-side: a facility's `objective` simulations to
// hundreds of values several hundred characters long.
export function experimentPropertyValuesUrl(facilityName: string) {
  return (name: string, query: string) =>
    withQuery(
      `${API_BASE}/facilities/${facilityName}/experiments/properties/${encodeURIComponent(name)}/values`,
      query ? `q=${encodeURIComponent(query)}` : ''
    );
}

type Range = { min?: number; max?: number };

// `property_min=name:number`, one parameter per bound, skipping bounds the
// user has not set.
function rangeQuery(ranges: Record<string, Range>): string {
  const parts: string[] = [];
  for (const [name, range] of Object.entries(ranges)) {
    if (range.min !== undefined)
      parts.push(`property_min=${encodeURIComponent(`${name}:${range.min}`)}`);
    if (range.max !== undefined)
      parts.push(`property_max=${encodeURIComponent(`${name}:${range.max}`)}`);
  }
  return parts.join('&');
}

/**
 * A facility's experiments, narrowable by the properties its experiments carry.
 *
 * The chips and the counts come from the properties endpoint, which aggregates over
 * the whole facility rather than over a page. That matters at real scale: a
 * 5,300-experiment facility's properties cannot be inferred from the hundred experiments a
 * page happens to hold, and its experiment count is not the length of that page.
 */
export function ExperimentList({
  facilityName,
  aside,
}: {
  facilityName: string;
  // Shown under the filters, e.g. the facility's JSON-LD.
  aside?: React.ReactNode;
}) {
  const experimentLabel = useExperimentLabel(facilityName);
  const [propertyTokens, setPropertyTokens] = useState<string[]>([]);
  const [ranges, setRanges] = useState<Record<string, Range>>({});
  const settledRanges = useSettled(ranges, RANGE_SETTLE_MS);
  const [idPrefix, setIdPrefix] = useState('');
  const [notFound, setNotFound] = useState<string | null>(null);
  const router = useRouter();

  // Enter goes straight to the experiment typed. Only a missing experiment keeps you here,
  // so a typo reports itself beside the box; the experiment page explains the rest.
  async function goToExperiment(e: React.FormEvent) {
    e.preventDefault();
    const experimentId = idPrefix.trim();
    if (!experimentId) return;
    try {
      await fetcher(experimentUrl(facilityName, experimentId));
    } catch (err) {
      if (err instanceof FetchError && err.status === 404) {
        setNotFound(experimentId);
        return;
      }
    }
    router.push(`/facilities/${facilityName}/experiments/${encodeURIComponent(experimentId)}`);
  }

  // Unfiltered: the chips are the control you are using, so they must not
  // rearrange themselves as you narrow. Shared as an SWR key with FacilityDetail
  // and ExperimentDatasets, so the three of them make one request.
  const { data: properties } = useSWR<AvailableProperties>(
    facilityName ? experimentPropertiesUrl(facilityName) : null,
    fetcher
  );

  // The query for a selection of values, with the ranges as they last settled
  // and the ID prefix as it stands. Both the requests below and the prefetch on
  // hover build it here, so a prefetch is always for exactly the request a
  // click then makes.
  const queryFor = (tokens: string[], rangesFor: Ranges = settledRanges) =>
    [
      propertyQuery('property', tokens),
      rangeQuery(rangesFor),
      idPrefix.trim() ? `id_prefix=${encodeURIComponent(idPrefix.trim())}` : '',
    ].filter(Boolean);

  // Filtered: an exact count of the matches. The listing cannot give one, since
  // its page is capped well below the number of experiments that may match.
  const filterQuery = queryFor(propertyTokens);

  const { data: matching } = useSWR<AvailableProperties>(
    facilityName && filterQuery.length > 0
      ? withQuery(experimentPropertiesUrl(facilityName), ...filterQuery)
      : null,
    fetcher,
    { keepPreviousData: true }
  );

  const {
    items: experiments,
    error,
    isLoading,
    done,
    loadingMore,
    loadMore,
  } = usePagedList<Experiment>(
    facilityName ? withQuery(experimentsUrl(facilityName), ...filterQuery) : null,
    PAGE_SIZE
  );

  // What each row can still be alongside the picks in the others.
  const possible = usePossible(
    (tokens, rangesFor) => withQuery(experimentPropertiesUrl(facilityName), ...queryFor(tokens, rangesFor)),
    propertyTokens,
    settledRanges
  );

  const total = properties?.total ?? 0;
  // Unknown until the filtered count first arrives. Showing 0 meanwhile said
  // that nothing matched.
  const matched = filterQuery.length > 0 ? matching?.total : total;

  // Fetches what selecting a value would show while the pointer rests on it:
  // the count and the first page of experiments, under the urls the requests above
  // will ask for, so a click finds both already answered. Nothing to fetch when
  // the selection would be empty: the unfiltered count and page are loaded.
  const preview = (tokens: string[]) => {
    const query = queryFor(tokens);
    if (query.length === 0) return;
    preload(withQuery(experimentPropertiesUrl(facilityName), ...query), fetcher);
    preload(pageUrl(withQuery(experimentsUrl(facilityName), ...query), 0, PAGE_SIZE), fetcher);
  };

  // Which experiments a simulation modelled, to mark them in the list. One request for
  // the facility rather than one per experiment; past the first thousand simulations an experiment may
  // go unmarked, which is a missing hint rather than a wrong one.
  const { data: simulations } = useSWR<Collection[]>(
    facilityName
      ? `${API_BASE}/facilities/${facilityName}/collections?scope=experiment&activity_type=simulation&limit=1000`
      : null,
    fetcher
  );
  const simulationsByExperiment = new Map<string, number>();
  for (const simulation of simulations ?? []) {
    if (simulation.experiment_id) {
      simulationsByExperiment.set(simulation.experiment_id, (simulationsByExperiment.get(simulation.experiment_id) ?? 0) + 1);
    }
  }

  return (
    <SidePanelLayout
      side={
        (!!properties?.properties.length || aside) && (
          <>
            {/* Outside the loading branch below: the chips are the control you
                are using, so they must not vanish while a click's result arrives. */}
            {!!properties?.properties.length && (
              <PropertyFilter
                properties={properties.properties}
                selected={propertyTokens}
                onChange={setPropertyTokens}
                ranges={ranges}
                onRangesChange={setRanges}
                valuesUrl={experimentPropertyValuesUrl(facilityName)}
                noun={experimentLabel}
                onPreview={preview}
                possible={possible}
              />
            )}
            {aside}
          </>
        )
      }
    >
      <form onSubmit={goToExperiment} className="mb-4">
        <div className="md:w-72">
          <SearchBox
            value={idPrefix}
            onChange={(value) => {
              setIdPrefix(value);
              setNotFound(null);
            }}
            label={`${capitalise(experimentLabel)} ID`}
          />
        </div>
        {notFound && (
          <p role="alert" className="text-sm text-destructive mt-2">
            No {experimentLabel} {notFound} on this facility.
          </p>
        )}
      </form>

      {total > 0 && (
        <p className="text-sm text-muted-foreground mb-4">
          {matched === undefined
            ? `Counting ${plural(experimentLabel)}…`
            : filterQuery.length > 0
              ? `${matched} of ${total} ${total !== 1 ? plural(experimentLabel) : experimentLabel}`
              : `${total} ${total !== 1 ? plural(experimentLabel) : experimentLabel}`}
        </p>
      )}

      {error && <div className="py-8 text-destructive">Failed to load {plural(experimentLabel)}.</div>}
      {isLoading && !experiments && (
        <div className="py-8 text-muted-foreground">Loading {plural(experimentLabel)}...</div>
      )}

      <div className="space-y-4">
        {experiments?.map((experiment) => (
          <Link
            key={experiment.id}
            href={`/facilities/${facilityName}/experiments/${experiment.id}`}
            className="block card p-6 hover:bg-muted transition-colors group"
          >
            <div className="flex items-center justify-between gap-4">
              <div className="min-w-0">
                <div className="flex items-center gap-3 mb-1">
                  <span className="bg-muted text-foreground px-3 py-1 rounded-full text-xs font-mono font-bold">
                    #{experiment.id}
                  </span>
                  {/* The experiment's own description, when it has one. Every experiment
                      previously claimed to be a "Standard Plasma Experiment",
                      which was asserted of the record rather than read from it. */}
                  {experiment.description && (
                    <span className="text-foreground font-medium truncate">{experiment.description}</span>
                  )}
                </div>
                <div className="flex items-center gap-4 text-sm text-muted-foreground mt-2">
                  <div className="flex items-center gap-1">
                    <Calendar className="w-4 h-4" />
                    <ClientDate timestamp={experiment.started_at} />
                  </div>
                  {simulationsByExperiment.has(experiment.id) && (
                    <div className="flex items-center gap-1">
                      <Cpu className="w-4 h-4" />
                      {simulationsByExperiment.get(experiment.id)} simulation
                      {simulationsByExperiment.get(experiment.id) === 1 ? '' : 's'}
                    </div>
                  )}
                </div>
                <div className="mt-3">
                  <PropertyBadges properties={experiment.scientific_metadata} />
                </div>
              </div>
              <ChevronRight className="shrink-0 text-muted-foreground group-hover:text-primary group-hover:translate-x-1 transition-all" />
            </div>
          </Link>
        ))}

        {experiments && experiments.length === 0 && (
          <div className="text-center py-12 text-muted-foreground bg-muted/20 rounded-lg border border-dashed border-border">
            {filterQuery.length > 0
              ? `No ${plural(experimentLabel)} match this filter.`
              : `No ${plural(experimentLabel)} found for this facility.`}
          </div>
        )}
      </div>

      {experiments && experiments.length > 0 && (
        <LoadMore onLoad={loadMore} loading={loadingMore} done={done} />
      )}
    </SidePanelLayout>
  );
}
