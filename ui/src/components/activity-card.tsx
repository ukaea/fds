'use client';

import Link from 'next/link';
import { Database, Layers } from 'lucide-react';
import { Collection } from '@/lib/types';
import { useExperimentLabel, useFacilityLabel } from '@/lib/use-facility-label';
import { PropertyBadges } from '@/components/properties';
import { ActivityBadge } from '@/components/activity-label';

const BADGE = 'text-xs px-2 py-0.5 bg-muted text-foreground rounded-full border border-border';

// A collection read inlines at most this many of each kind of member.
const INLINE_MEMBERS = 100;

export function memberCount(count: number, noun: string): string {
  const shown = count >= INLINE_MEMBERS ? `${INLINE_MEMBERS}+` : `${count}`;
  return `${shown} ${noun}${count === 1 ? '' : 's'}`;
}

/**
 * Where a collection sits, in words: on an experiment, on a facility as a whole, or on
 * neither. An Activity that modelled no experiment, such as a predictive scenario, is a
 * facility-level collection, and saying so is how a reader tells it from a
 * reconstruction of a real discharge.
 */
export function CollectionPlace({ collection }: { collection: Collection }) {
  const facilityLabel = useFacilityLabel(collection.facility_name ?? undefined);
  const experimentLabel = useExperimentLabel(collection.facility_name ?? undefined);
  if (!collection.facility_name) return <span className={BADGE}>not tied to a facility</span>;
  return (
    <span className={BADGE}>
      {facilityLabel}
      {collection.experiment_id ? ` · ${experimentLabel} ${collection.experiment_id}` : ` · no ${experimentLabel}`}
    </span>
  );
}

/**
 * An Activity's bundle as a list row: what ran, where, what the Activity says
 * it was about, and how much it generated. Links to the collection, the
 * Activity's citable record.
 */
export function ActivityCard({ collection }: { collection: Collection }) {
  const members = collection.datasets?.length ?? 0;

  return (
    <Link
      href={`/collections/${collection.id}`}
      className="card p-5 block hover:border-primary/50 transition-colors"
    >
      <div className="flex items-start gap-3">
        <div className="bg-muted p-2 rounded-lg text-foreground">
          <Layers className="w-5 h-5" />
        </div>
        <div className="min-w-0">
          <h3 className="font-semibold text-foreground">{collection.title || collection.name}</h3>
          {collection.title && (
            <p className="text-xs text-muted-foreground font-mono mt-0.5">{collection.name}</p>
          )}
        </div>
      </div>

      <div className="mt-4 flex items-center gap-2 flex-wrap text-xs text-muted-foreground">
        <ActivityBadge activity={collection.activity} />
        <CollectionPlace collection={collection} />
        {!!collection.replaced_by?.length && <span className={BADGE}>replaced</span>}
        {members > 0 && (
          <span className="flex items-center gap-1">
            <Database className="w-3.5 h-3.5" />
            {memberCount(members, 'dataset')}
          </span>
        )}
      </div>

      {!!collection.scientific_metadata?.length && (
        <div className="mt-3">
          <PropertyBadges properties={collection.scientific_metadata} />
        </div>
      )}
    </Link>
  );
}
