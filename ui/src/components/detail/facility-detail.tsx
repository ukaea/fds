'use client';

import { useState } from 'react';
import useSWR from 'swr';
import Link from 'next/link';
import { fetcher, API_BASE } from '@/lib/api';
import { AvailableProperties, Dataset } from '@/lib/types';
import { Database, ChevronRight, Server } from 'lucide-react';
import { capitalise, plural, useExperimentLabel, useFacilityLabel } from '@/lib/use-facility-label';
import {
  availableProperties,
  possibleFromRecords,
  propertyQuery,
  withQuery,
} from '@/lib/properties';
import { usePossible } from '@/lib/use-possible';
import { PropertyFilter } from '@/components/property-filter';
import { DatasetResults } from '@/components/dataset-results';
import { SidePanelLayout } from '@/components/side-panel-layout';
import { LoadMore } from '@/components/load-more';
import { usePagedList } from '@/lib/use-paged-list';
import { FacilityDatasets } from '@/components/facility-datasets';
import { ExperimentList, experimentPropertiesUrl } from '@/components/experiment-list';
import { JsonLdPanel } from '@/components/jsonld-panel';
import { SimulationBrowser } from '@/components/simulation-browser';

type Tab = 'experiments' | 'experiment-datasets' | 'simulations' | 'datasets';

const DATASET_PAGE_SIZE = 100;

function TabButton({
  active,
  count,
  onClick,
  children,
}: {
  active: boolean;
  count?: number;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      onClick={onClick}
      className={`px-5 py-2.5 text-sm font-medium rounded-t-lg transition-colors border-b-2 -mb-px ${
        active
          ? 'text-foreground border-primary bg-muted/50'
          : 'text-muted-foreground border-transparent hover:text-foreground hover:border-border'
      }`}
    >
      {children}
      {count != null && count > 0 && (
        <span
          className={`ml-2 text-xs px-1.5 py-0.5 rounded-full ${
            active ? 'bg-primary/20 text-primary' : 'bg-muted text-muted-foreground'
          }`}
        >
          {count}
        </span>
      )}
    </button>
  );
}

/**
 * The facility's experiment-level datasets, filterable on their own properties and on
 * those of the experiment they belong to. The second is the cross-level question:
 * "the equilibrium datasets from experiments that had ELMs" is one request, not an experiment
 * query followed by a request per experiment.
 *
 * Scoped to experiment-level datasets deliberately. A facility-level dataset has no
 * parent experiment, so it could never satisfy an experiment annotation filter.
 */
function ExperimentDatasets({
  facilityName,
  aside,
}: {
  facilityName: string;
  aside?: React.ReactNode;
}) {
  const experimentLabel = useExperimentLabel(facilityName);
  const [propertyTokens, setPropertyTokens] = useState<string[]>([]);
  const [experimentPropertyTokens, setExperimentPropertyTokens] = useState<string[]>([]);

  // The experiment chips describe every experiment on the facility, not the hundred a
  // listing would return. Same SWR key as ExperimentList and the tab count above,
  // so all three share one request.
  const { data: experimentProperties } = useSWR<AvailableProperties>(
    facilityName ? experimentPropertiesUrl(facilityName) : null,
    fetcher
  );

  const baseUrl = `${API_BASE}/facilities/${facilityName}/datasets?scope=experiment`;
  // The dataset chips are read from this first page alone, since no endpoint
  // aggregates dataset properties across a facility.
  const { data: firstPage } = useSWR<Dataset[]>(facilityName ? baseUrl : null, fetcher);
  const datasetProperties = availableProperties(firstPage);
  const experimentPropertyList = experimentProperties?.properties ?? [];

  // Each panel disables what its own other picks rule out. The dataset chips
  // are worked out from the first page they are read from; the experiment chips ask
  // the experiments' properties endpoint.
  const possibleDatasets = possibleFromRecords(firstPage, propertyTokens);
  const possibleExperiments = usePossible(
    (tokens) => withQuery(experimentPropertiesUrl(facilityName), propertyQuery('property', tokens)),
    experimentPropertyTokens
  );

  const {
    items: datasets,
    error,
    isLoading,
    done,
    loadingMore,
    loadMore,
  } = usePagedList<Dataset>(
    facilityName
      ? withQuery(
          baseUrl,
          propertyQuery('property', propertyTokens),
          propertyQuery('experiment_property', experimentPropertyTokens)
        )
      : null,
    DATASET_PAGE_SIZE
  );

  const filtered = propertyTokens.length > 0 || experimentPropertyTokens.length > 0;

  if (error) return <div className="py-8 text-destructive">Failed to load datasets.</div>;
  if (isLoading && !datasets) {
    return <div className="py-8 text-muted-foreground">Loading datasets...</div>;
  }

  return (
    <SidePanelLayout
      side={
        (datasetProperties.length > 0 || experimentPropertyList.length > 0 || aside) && (
          <>
            <PropertyFilter
              label="Filter by dataset property"
              properties={datasetProperties}
              selected={propertyTokens}
              onChange={setPropertyTokens}
              possible={possibleDatasets}
            />
            <PropertyFilter
              label={`Filter by ${experimentLabel} property`}
              properties={experimentPropertyList}
              selected={experimentPropertyTokens}
              onChange={setExperimentPropertyTokens}
              possible={possibleExperiments}
            />
            {aside}
          </>
        )
      }
    >
      <DatasetResults
        datasets={datasets}
        emptyMessage={
          filtered
            ? `No ${experimentLabel} datasets match every selected annotation.`
            : `No ${experimentLabel}-level datasets for this facility.`
        }
      />
      {datasets && datasets.length > 0 && (
        <LoadMore onLoad={loadMore} loading={loadingMore} done={done} />
      )}
    </SidePanelLayout>
  );
}

export default function FacilityDetail({ facilityName }: { facilityName: string }) {
  const facilityLabel = useFacilityLabel(facilityName);
  const experimentLabel = useExperimentLabel(facilityName);
  const [activeTab, setActiveTab] = useState<Tab>('experiments');

  // Shared with ExperimentList and ExperimentDatasets below (same url, so SWR makes one
  // request). The tab count is the facility's experiment count: the listing's would be
  // its page length, which reads 100 for a facility holding thousands.
  const { data: experimentProperties } = useSWR<AvailableProperties>(
    facilityName ? experimentPropertiesUrl(facilityName) : null,
    fetcher
  );

  const { data: datasets, error: datasetsError, isLoading: datasetsLoading } = useSWR<Dataset[]>(
    facilityName ? `${API_BASE}/facilities/${facilityName}/datasets?scope=facility` : null,
    fetcher
  );

  const jsonLd = <JsonLdPanel url={`${API_BASE}/facilities/${facilityName}`} />;

  return (
    <div className="container mx-auto px-4 py-8">
      {/* Header */}
      <div className="mb-8">
        <div className="flex items-center text-sm text-muted-foreground mb-2">
          <Link href="/facilities" className="hover:text-primary transition-colors">Facilities</Link>
          <ChevronRight className="w-4 h-4 mx-2" />
          <span className="text-foreground font-medium">{facilityLabel}</span>
        </div>
        <div className="flex items-center gap-3 mb-2">
          <div className="bg-muted p-2 rounded-lg text-foreground">
            <Server className="w-6 h-6" />
          </div>
          <h1 className="text-3xl font-bold text-foreground">{facilityLabel}</h1>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 mb-6 border-b border-border">
        <TabButton
          active={activeTab === 'experiments'}
          count={experimentProperties?.total}
          onClick={() => setActiveTab('experiments')}
        >
          {capitalise(plural(experimentLabel))}
        </TabButton>
        <TabButton
          active={activeTab === 'experiment-datasets'}
          onClick={() => setActiveTab('experiment-datasets')}
        >
          {capitalise(experimentLabel)} Datasets
        </TabButton>
        <TabButton
          active={activeTab === 'simulations'}
          onClick={() => setActiveTab('simulations')}
        >
          Simulations
        </TabButton>
        <TabButton
          active={activeTab === 'datasets'}
          count={datasets?.length}
          onClick={() => setActiveTab('datasets')}
        >
          Facility Datasets
        </TabButton>
      </div>

      {activeTab === 'experiments' && <ExperimentList facilityName={facilityName} aside={jsonLd} />}

      {activeTab === 'experiment-datasets' && (
        <ExperimentDatasets facilityName={facilityName} aside={jsonLd} />
      )}

      {/* Every simulation on the facility, including those that modelled no experiment, which an
          experiment's page cannot show. */}
      {activeTab === 'simulations' && <SimulationBrowser facilityName={facilityName} />}

      {/* Facility Datasets Tab: no filters, so no side column to hold the JSON-LD. */}
      {activeTab === 'datasets' && (
        <div>
          <div className="mb-8">{jsonLd}</div>
          {datasetsLoading && <div className="py-8 text-muted-foreground">Loading datasets...</div>}
          {datasetsError && <div className="py-8 text-destructive">Failed to load datasets.</div>}
          {!datasetsLoading && !datasetsError && datasets && datasets.length > 0 && (
            <FacilityDatasets datasets={datasets} />
          )}
          {!datasetsLoading && !datasetsError && (!datasets || datasets.length === 0) && (
            <div className="text-center py-12 text-muted-foreground bg-muted/20 rounded-lg border border-dashed border-border">
              <Database className="w-10 h-10 mx-auto mb-3 opacity-30" />
              <p className="font-medium">No facility-level datasets registered.</p>
              <p className="text-sm mt-1 text-muted-foreground">Facility datasets are not tied to a specific {experimentLabel} — useful for calibration data, geometry files, and wall configurations.</p>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
