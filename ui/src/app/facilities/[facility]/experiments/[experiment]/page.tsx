import type { Metadata } from 'next';

import ExperimentDetail from '@/components/detail/experiment-detail';
import { fetchJsonLd, JsonLdScript, landingMetadata } from '@/lib/identifier-page';

type Params = { params: Promise<{ facility: string; experiment: string }> };

export async function generateMetadata({ params }: Params): Promise<Metadata> {
  const { facility, experiment } = await params;
  const path = `/facilities/${facility}/experiments/${experiment}`;
  return landingMetadata(await fetchJsonLd(path), path, `Experiment ${experiment}`);
}

export default async function ExperimentIdentifierPage({ params }: Params) {
  const { facility, experiment } = await params;

  return (
    <>
      <JsonLdScript document={await fetchJsonLd(`/facilities/${facility}/experiments/${experiment}`)} />
      <ExperimentDetail facilityName={facility} experimentId={experiment} />
    </>
  );
}
