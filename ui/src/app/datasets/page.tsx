'use client';

import { useState } from 'react';
import useSWR from 'swr';
import Link from 'next/link';
import { Database, Server, Search } from 'lucide-react';
import { fetcher, API_BASE } from '@/lib/api';
import { Facility, Dataset } from '@/lib/types';
import {
  availableProperties,
  possibleFromRecords,
  propertyQuery,
  withQuery,
} from '@/lib/properties';
import { PropertyFilter } from '@/components/property-filter';
import { DatasetCard } from '@/components/dataset-card';
import { DatasetResults } from '@/components/dataset-results';
import { FacilityDatasets } from '@/components/facility-datasets';

export default function DatasetsPage() {
  const { data: facilities, error: facilitiesError, isLoading: facilitiesLoading } = useSWR<Facility[]>(
    `${API_BASE}/facilities/`,
    fetcher
  );
  const ALL_DATASETS = `${API_BASE}/datasets?limit=1000`;
  const { data: allDatasets } = useSWR<Dataset[]>(ALL_DATASETS, fetcher);
  const [searchQuery, setSearchQuery] = useState('');
  const [filterType, setFilterType] = useState<'all' | 'global' | 'facility'>('all');
  const [propertyTokens, setPropertyTokens] = useState<string[]>([]);

  // Only the dataset's own properties here. Filtering on a parent experiment's would
  // need the experiments of every facility, and experiments are only listed under one.
  const { data: annotated, isLoading: annotatedLoading } = useSWR<Dataset[]>(
    propertyTokens.length > 0
      ? withQuery(ALL_DATASETS, propertyQuery('property', propertyTokens))
      : null,
    fetcher,
    { keepPreviousData: true }
  );

  // Each section requests only its own datasets. Filtering one list of every
  // dataset would miss any past the first thousand, the most one request returns.
  const { data: globalAll } = useSWR<Dataset[]>(
    `${API_BASE}/datasets?scope=global&limit=1000`,
    fetcher
  );

  const query = searchQuery.toLowerCase();
  const matches = (text?: string) => (text ?? '').toLowerCase().includes(query);

  const globalDatasets = (globalAll ?? []).filter((d) => matches(d.name));
  const filteredFacilities = facilities?.filter(
    (facility) => matches(facility.name) || matches(facility.title) || matches(facility.description)
  );

  return (
    <div className="container mx-auto px-4 py-8">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-3xl font-bold text-foreground mb-2">Datasets</h1>
          <p className="text-muted-foreground">Browse global and facility-specific datasets.</p>
        </div>
      </div>

      {/* Search and Filter Bar */}
      <div className="flex flex-col md:flex-row gap-4 mb-8">
        <div className="flex-1 relative">
          <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 w-5 h-5 text-muted-foreground" />
          <input
            type="text"
            placeholder="Search facilities or datasets..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-10 pr-4 py-2 bg-card/50 border border-border rounded-lg text-foreground placeholder-muted-foreground focus:outline-hidden focus:border-border transition-colors"
          />
        </div>
        <div className="flex gap-2">
          <button
            onClick={() => setFilterType('all')}
            className={`px-4 py-2 rounded-lg transition-colors ${
              filterType === 'all' ? 'bg-muted text-foreground' : 'bg-muted text-muted-foreground hover:bg-muted'
            }`}
          >
            All
          </button>
          <button
            onClick={() => setFilterType('global')}
            className={`px-4 py-2 rounded-lg transition-colors ${
              filterType === 'global' ? 'bg-muted text-foreground' : 'bg-muted text-muted-foreground hover:bg-muted'
            }`}
          >
            Global
          </button>
          <button
            onClick={() => setFilterType('facility')}
            className={`px-4 py-2 rounded-lg transition-colors ${
              filterType === 'facility' ? 'bg-muted text-foreground' : 'bg-muted text-muted-foreground hover:bg-muted'
            }`}
          >
            Facility-Linked
          </button>
        </div>
      </div>

      <PropertyFilter
        label="Filter by scientific metadata"
        properties={availableProperties(allDatasets)}
        selected={propertyTokens}
        onChange={setPropertyTokens}
        possible={possibleFromRecords(allDatasets, propertyTokens)}
      />

      {/* An annotation filter is a query, not a browse, so it answers with one
          flat list. The sections below are organised by where a dataset sits,
          which would hide the experiment-level matches entirely. */}
      {propertyTokens.length > 0 && (
        <div>
          <div className="flex items-center gap-3 mb-4">
            <div className="bg-muted p-2 rounded-lg text-foreground">
              <Database className="w-5 h-5" />
            </div>
            <h2 className="text-xl font-semibold text-foreground">Matching Datasets</h2>
            <span className="text-sm text-muted-foreground">
              ({annotated?.length ?? 0} of {allDatasets?.length ?? 0})
            </span>
          </div>
          {annotatedLoading && !annotated ? (
            <div className="card p-6 text-center text-muted-foreground">Loading datasets...</div>
          ) : (
            <DatasetResults
              datasets={annotated}
              emptyMessage="No datasets carry every selected annotation."
            />
          )}
        </div>
      )}

      {/* Global Datasets Section */}
      {propertyTokens.length === 0 && (filterType === 'all' || filterType === 'global') && (
        <div className="mb-8">
          <div className="flex items-center gap-3 mb-4">
            <div className="bg-muted p-2 rounded-lg text-foreground">
              <Database className="w-5 h-5" />
            </div>
            <h2 className="text-xl font-semibold text-foreground">Global Datasets</h2>
            <span className="text-sm text-muted-foreground">(Standalone, not linked to facilities)</span>
          </div>
          {globalDatasets.length > 0 ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {globalDatasets.map((dataset) => (
                <DatasetCard key={dataset.id} dataset={dataset} />
              ))}
            </div>
          ) : (
            <div className="card p-6">
              <div className="text-center py-8 text-muted-foreground">
                <p className="text-sm">No global datasets available.</p>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Facility-Linked Datasets Section */}
      {propertyTokens.length === 0 && (filterType === 'all' || filterType === 'facility') && (
        <div>
          <div className="flex items-center gap-3 mb-4">
            <div className="bg-muted p-2 rounded-lg text-foreground">
              <Server className="w-5 h-5" />
            </div>
            <h2 className="text-xl font-semibold text-foreground">Facilities &amp; Their Datasets</h2>
            <span className="text-sm text-muted-foreground">(Facility-level datasets)</span>
          </div>

          {facilitiesLoading && (
            <div className="card p-6 text-center text-muted-foreground">Loading facilities...</div>
          )}
          {facilitiesError && (
            <div className="card p-6 text-center text-destructive">Failed to load facilities</div>
          )}

          {!facilitiesLoading && !facilitiesError && filteredFacilities && filteredFacilities.length === 0 && (
            <div className="card p-6 text-center text-muted-foreground">
              <p className="text-sm">
                {searchQuery ? 'No facilities match your search.' : 'No facilities registered yet.'}
              </p>
              {!searchQuery && (
                <Link href="/facilities" className="inline-block mt-4 text-foreground hover:text-foreground text-sm">
                  Register your first facility →
                </Link>
              )}
            </div>
          )}

          {!facilitiesLoading && !facilitiesError && filteredFacilities && filteredFacilities.length > 0 && (
            <div className="space-y-4">
              {filteredFacilities.map((facility) => (
                <div key={facility.name} className="card overflow-hidden">
                  <div className="p-6 bg-muted/30">
                    <div className="flex items-center justify-between">
                      <Link href={`/facilities/${facility.name}`} className="flex items-center gap-3 group">
                        <div className="bg-muted p-2 rounded-lg text-foreground">
                          <Server className="w-5 h-5" />
                        </div>
                        <div>
                          <h3 className="text-lg font-semibold text-foreground group-hover:text-primary transition-colors">
                            {facility.title || facility.name}
                          </h3>
                          <p className="text-sm text-muted-foreground">
                            {facility.description || 'No description available'}
                          </p>
                        </div>
                      </Link>
                    </div>
                  </div>
                  <div className="p-6">
                    <div className="text-sm text-muted-foreground mb-3">
                      <span className="font-medium text-foreground">Facility Datasets:</span>
                    </div>
                    <FacilityLevelDatasets facility={facility} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// The facility's datasets that are not attached to an experiment. An experiment's datasets are
// listed on the experiment's page.
function FacilityLevelDatasets({ facility }: { facility: Facility }) {
  const { data: datasets } = useSWR<Dataset[]>(
    `${API_BASE}/facilities/${facility.name}/datasets?scope=facility&limit=1000`,
    fetcher
  );
  if (!datasets) return null;
  if (datasets.length > 0) return <FacilityDatasets datasets={datasets} />;
  return (
    <div className="text-center py-6 bg-card/30 rounded-lg border border-dashed border-border">
      <p className="text-sm text-muted-foreground">
        No facility-level datasets for {facility.title || facility.name}.
      </p>
      <p className="text-xs text-muted-foreground mt-1">
        Navigate to experiments to view experiment-level datasets.
      </p>
    </div>
  );
}
