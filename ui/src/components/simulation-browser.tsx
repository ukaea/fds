'use client';

import { useState } from 'react';
import useSWR from 'swr';
import { Cpu, Database, Globe, Layers } from 'lucide-react';
import { fetcher, API_BASE } from '@/lib/api';
import { AvailableProperties, Collection, Dataset, Facility, Source } from '@/lib/types';
import { propertyQuery, withQuery } from '@/lib/properties';
import { usePossible } from '@/lib/use-possible';
import { usePagedList } from '@/lib/use-paged-list';
import { capitalise, plural, useExperimentLabel } from '@/lib/use-facility-label';
import { PropertyFilter } from '@/components/property-filter';
import { SidePanelLayout } from '@/components/side-panel-layout';
import { LoadMore } from '@/components/load-more';
import { DatasetCard } from '@/components/dataset-card';
import { ActivityCard } from '@/components/activity-card';
import { SearchBox } from '@/components/search-box';
import { MemberAnswers, useFederationMembers } from '@/components/member-datasets';

const PAGE_SIZE = 50;
const DOCS = 'https://ukaea.github.io/fds/data-model/collection/#making-an-activity-discoverable';

const PILL = 'text-xs px-2.5 py-1 rounded-full border transition-colors';
const IDLE = 'bg-card text-muted-foreground border-border hover:text-foreground hover:border-foreground/40';
const ACTIVE = 'bg-foreground text-background border-foreground';
const HEADING = 'text-muted-foreground uppercase text-[11px] font-bold tracking-wider';

function Pill({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={`${PILL} ${active ? ACTIVE : IDLE}`}
    >
      {children}
    </button>
  );
}

/** One of a few named options, or none of them: "any facility". */
function Choice({
  title,
  anyLabel,
  options,
  selected,
  onChange,
}: {
  title: string;
  anyLabel: string;
  options: { value: string; label: string }[];
  selected: string | null;
  onChange: (value: string | null) => void;
}) {
  if (options.length === 0) return null;
  return (
    <div>
      <p className={HEADING}>{title}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Pill active={selected === null} onClick={() => onChange(null)}>
          {anyLabel}
        </Pill>
        {options.map((option) => (
          <Pill
            key={option.value}
            active={selected === option.value}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </Pill>
        ))}
      </div>
    </div>
  );
}

/**
 * A chip for one code, shown only if the code generated a simulated dataset
 * under `base`.
 *
 * Software sources include acquisition schedulers and analysis codes as well as
 * simulation codes, and a source does not say which it is. Asking for one
 * simulated dataset it generated tells them apart.
 */
function CodeOption({
  base,
  code,
  selected,
  onChange,
}: {
  base: string;
  code: string;
  selected: string | null;
  onChange: (value: string | null) => void;
}) {
  const { data } = useSWR<Dataset[]>(
    `${base}/datasets?activity_type=simulation&source=${encodeURIComponent(code)}&limit=1`,
    fetcher
  );
  if (!data?.length && selected !== code) return null;
  return (
    <Pill active={selected === code} onClick={() => onChange(code)}>
      {code}
    </Pill>
  );
}

function SectionHeading({
  icon: Icon,
  title,
  count,
  hint,
}: {
  icon: typeof Layers;
  title: string;
  count?: string;
  hint?: string;
}) {
  return (
    <div className="mb-4">
      <div className="flex items-center gap-3">
        <div className="bg-muted p-2 rounded-lg text-foreground">
          <Icon className="w-5 h-5" />
        </div>
        <h2 className="text-xl font-semibold text-foreground">{title}</h2>
        {count && <span className="text-sm text-muted-foreground">({count})</span>}
      </div>
      {hint && <p className="text-sm text-muted-foreground mt-2">{hint}</p>}
    </div>
  );
}

function shown(items: unknown[] | undefined, done: boolean): string | undefined {
  if (!items) return undefined;
  return done ? `${items.length}` : `${items.length}+`;
}

/**
 * Simulations and the data they produced, across facilities and experiments.
 *
 * Simulations are listed through their bundles: collections whose activity_id
 * names a simulation Activity, carrying what it says it simulated. The property
 * filter narrows these. Simulated datasets are listed after them, whether
 * bundled or not, so a simulation without a bundle can still be found through
 * its outputs.
 *
 * The experiment box narrows both lists, as you type, to the simulations on experiments
 * whose ID starts with what is typed, on the chosen facility or on any facility.
 *
 * With `facilityName`, only that facility's simulations are listed and the facility
 * filter is hidden. Both lists then include simulations that modelled no experiment,
 * such as predictive scenarios.
 *
 * Where FDS is configured to search other catalogues, their simulated datasets
 * are listed last, member by member, asked with the same filters.
 */
export function SimulationBrowser({ facilityName }: { facilityName?: string }) {
  const [source, setSource] = useState<string | null>(null);
  const [facility, setFacility] = useState<string | null>(null);
  const [propertyTokens, setPropertyTokens] = useState<string[]>([]);
  const [experimentInput, setExperimentInput] = useState('');
  const experimentPrefix = experimentInput.trim();

  const { data: sources } = useSWR<Source[]>(`${API_BASE}/sources/`, fetcher);
  const { data: facilities } = useSWR<Facility[]>(facilityName ? null : `${API_BASE}/facilities/`, fetcher);
  const members = useFederationMembers();

  const scope = facilityName ?? facility;
  const experimentLabel = useExperimentLabel(scope ?? undefined);
  const base = scope ? `${API_BASE}/facilities/${scope}` : API_BASE;
  const simulationFilters = [
    'activity_type=simulation',
    source ? `source=${encodeURIComponent(source)}` : '',
    experimentPrefix ? `experiment_id_prefix=${encodeURIComponent(experimentPrefix)}` : '',
  ];

  // The property chips come from a summary of every simulation the code and
  // facility filters leave, not from the simulations loaded so far. The summary leaves out the
  // property filter itself, so picking one chip does not hide the others.
  const { data: simulationProperties } = useSWR<AvailableProperties>(
    withQuery(`${base}/collections/properties`, ...simulationFilters),
    fetcher
  );
  const possible = usePossible(
    (tokens) =>
      withQuery(
        `${base}/collections/properties`,
        ...simulationFilters,
        propertyQuery('property', tokens)
      ),
    propertyTokens
  );
  const simulations = usePagedList<Collection>(
    withQuery(`${base}/collections`, ...simulationFilters, propertyQuery('property', propertyTokens)),
    PAGE_SIZE
  );
  const datasets = usePagedList<Dataset>(
    withQuery(`${base}/datasets`, ...simulationFilters),
    PAGE_SIZE
  );
  const memberDatasetsUrl = withQuery(
    `${API_BASE}/federation${scope ? `/facilities/${scope}` : ''}/datasets`,
    ...simulationFilters,
    `limit=${PAGE_SIZE}`
  );

  const codes = (sources ?? []).filter((s) => s.kind === 'software').map((s) => s.name);
  const facilityOptions = (facilities ?? []).map((d) => ({ value: d.name, label: d.title || d.name }));
  const filtered = source !== null || facility !== null || propertyTokens.length > 0 || experimentPrefix !== '';

  const side = (
    <>
      <div className="card p-6 mb-6 space-y-8">
        {codes.length > 0 && (
          <div>
            <p className={HEADING}>Code</p>
            <div className="mt-3 flex flex-wrap gap-2">
              <Pill active={source === null} onClick={() => setSource(null)}>
                Any code
              </Pill>
              {codes.map((code) => (
                <CodeOption
                  key={code}
                  base={base}
                  code={code}
                  selected={source}
                  onChange={setSource}
                />
              ))}
            </div>
          </div>
        )}
        {!facilityName && (
          <Choice
            title="Facility"
            anyLabel="Any facility"
            options={facilityOptions}
            selected={facility}
            onChange={setFacility}
          />
        )}
        <div>
          <p className={HEADING}>{capitalise(experimentLabel)}</p>
          <div className="mt-3">
            <SearchBox value={experimentInput} onChange={setExperimentInput} label={`${capitalise(experimentLabel)} ID`} inputMode="numeric" />
          </div>
          {experimentPrefix && (
            <p className="text-xs text-muted-foreground mt-2">
              Simulations on {plural(experimentLabel)} whose ID starts with {experimentPrefix}
              {scope ? '' : ', on any facility'}.
            </p>
          )}
        </div>
      </div>
      <PropertyFilter
        label="What it simulated"
        properties={simulationProperties?.properties ?? []}
        selected={propertyTokens}
        onChange={setPropertyTokens}
        possible={possible}
      />
    </>
  );

  return (
    <SidePanelLayout side={side}>
      <section className="mb-12">
        <SectionHeading
          icon={Layers}
          title="Simulations"
          count={shown(simulations.items, simulations.done)}
          hint="Simulations bundled as a citable collection, with what each says it simulated."
        />
        {simulations.isLoading && !simulations.items && (
          <div className="card p-6 text-center text-muted-foreground">Loading simulations…</div>
        )}
        {simulations.error && (
          <div className="card p-6 text-center text-destructive">Failed to load simulations.</div>
        )}
        {simulations.items && simulations.items.length === 0 && (
          <div className="text-center py-12 px-6 text-muted-foreground bg-muted/20 rounded-lg border border-dashed border-border">
            <Cpu className="w-10 h-10 mx-auto mb-3 opacity-30" />
            {filtered ? (
              <p>No simulations match these filters.</p>
            ) : (
              <>
                <p className="font-medium">No simulations have been bundled yet.</p>
                <p className="text-sm mt-1 max-w-xl mx-auto">
                  A simulation is listed here once it has a bundle: a collection of its outputs
                  whose activity_id names its Activity.{' '}
                  <a href={DOCS} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">
                    How to make an Activity discoverable
                  </a>
                </p>
              </>
            )}
          </div>
        )}
        {!!simulations.items?.length && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {simulations.items.map((simulation) => (
              <ActivityCard key={simulation.id} collection={simulation} />
            ))}
          </div>
        )}
        <LoadMore onLoad={simulations.loadMore} loading={simulations.loadingMore} done={simulations.done} />
      </section>

      <section>
        <SectionHeading
          icon={Database}
          title="Simulated datasets"
          count={shown(datasets.items, datasets.done)}
          hint={
            propertyTokens.length > 0
              ? 'Every dataset a simulation generated, bundled or not. The filter on what a simulation simulated applies to bundled simulations only.'
              : 'Every dataset a simulation generated, bundled or not.'
          }
        />
        {datasets.error && (
          <div className="card p-6 text-center text-destructive">Failed to load datasets.</div>
        )}
        {datasets.items && datasets.items.length === 0 && (
          <div className="text-center py-12 text-muted-foreground bg-muted/20 rounded-lg border border-dashed border-border">
            {filtered ? 'No simulated datasets match these filters.' : 'No simulated datasets registered yet.'}
          </div>
        )}
        {!!datasets.items?.length && (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {datasets.items.map((dataset) => (
              <DatasetCard key={dataset.id ?? dataset.name} dataset={dataset} showContext />
            ))}
          </div>
        )}
        <LoadMore onLoad={datasets.loadMore} loading={datasets.loadingMore} done={datasets.done} />
      </section>

      {!!members?.length && (
        <section className="mt-12">
          <SectionHeading
            icon={Globe}
            title="Simulated datasets in other catalogues"
            hint="Asked with the same filters whenever they change, and kept where they are: each card opens the dataset in its own catalogue."
          />
          <MemberAnswers members={members} url={memberDatasetsUrl} limit={PAGE_SIZE} showContext />
        </section>
      )}
    </SidePanelLayout>
  );
}
