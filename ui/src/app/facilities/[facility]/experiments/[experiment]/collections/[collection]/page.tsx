import { notFound, redirect } from 'next/navigation';

import { fetchJson } from '@/lib/identifier-page';

type Params = { params: Promise<{ facility: string; experiment: string; collection: string }> };

// Keyed by name within an experiment, so it has to resolve the collection before it can
// send the caller to the identifier that names it.
export default async function CollectionInExperimentPage({ params }: Params) {
  const { facility, experiment, collection } = await params;

  const page = await fetchJson<{ id?: number }[]>(
    `/facilities/${facility}/experiments/${experiment}/collections?name=${encodeURIComponent(collection)}`
  );
  const id = page?.[0]?.id;
  if (id == null) notFound();

  redirect(`/collections/${id}`);
}
