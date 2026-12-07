'use client';

import useSWR from 'swr';
import { fetcher, API_BASE } from '@/lib/api';
import { Facility } from '@/lib/types';

function useFacility(facilityName: string | undefined): Facility | undefined {
  const { data } = useSWR<Facility>(
    facilityName ? `${API_BASE}/facilities/${facilityName}` : null,
    fetcher
  );
  return data;
}

/**
 * Display label for a facility: its `title` when set, otherwise the `name` from
 * the URL. Facility names are lower-cased identifiers (`mastu`), so pages show
 * the title (`MAST Upgrade`) instead. SWR caches by URL, so calling this from
 * several components on a page issues one request.
 */
export function useFacilityLabel(facilityName: string | undefined): string {
  return useFacility(facilityName)?.title || facilityName || '';
}

/**
 * A facility's word for one of its experiments, such as `shot`. The UI uses it
 * wherever it names one of that facility's experiments, and says `experiment` where
 * no single facility is meant. Until the facility has loaded, it is `experiment`.
 */
export function useExperimentLabel(facilityName: string | undefined): string {
  return useFacility(facilityName)?.experiment_label || 'experiment';
}

export function plural(word: string): string {
  return `${word}s`;
}

export function capitalise(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1);
}
