import type { Metadata } from 'next';

import FacilityDetail from '@/components/detail/facility-detail';
import { fetchJsonLd, JsonLdScript, landingMetadata } from '@/lib/identifier-page';

type Params = { params: Promise<{ facility: string }> };

export async function generateMetadata({ params }: Params): Promise<Metadata> {
  const { facility } = await params;
  return landingMetadata(await fetchJsonLd(`/facilities/${facility}`), `/facilities/${facility}`, facility);
}

export default async function FacilityIdentifierPage({ params }: Params) {
  const { facility } = await params;

  return (
    <>
      <JsonLdScript document={await fetchJsonLd(`/facilities/${facility}`)} />
      <FacilityDetail facilityName={facility} />
    </>
  );
}
