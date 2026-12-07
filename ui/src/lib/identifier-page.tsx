import type { Metadata } from 'next';
import { headers as requestHeaders } from 'next/headers';

import { accessToken } from '@/lib/access-token';
import { API_VERSION } from '@/lib/api-version';

export type JsonLd = Record<string, unknown>;

async function get(path: string, accept: string): Promise<Response | null> {
  const backend = process.env.BACKEND_URL || 'http://127.0.0.1:8000';
  const token = await accessToken(await requestHeaders());

  const headers: Record<string, string> = { Accept: accept };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  try {
    const response = await fetch(`${backend}${path}`, { headers, cache: 'no-store' });
    return response.ok ? response : null;
  } catch {
    return null;
  }
}

/**
 * JSON from the versioned API, for a page that has to resolve a name to an
 * id. `path` is the route below the API's version, such as `/facilities/mast`.
 */
export async function fetchJson<T>(path: string): Promise<T | null> {
  const response = await get(`${API_VERSION}${path}`, 'application/json');
  return response ? ((await response.json()) as T) : null;
}

/**
 * The JSON-LD FDS publishes for one of its identifiers, fetched server side so
 * it can go into the page itself. Null when the identifier does not resolve for
 * this caller, which includes a record they may not read.
 */
export async function fetchJsonLd(path: string): Promise<JsonLd | null> {
  const response = await get(path, 'application/ld+json');
  return response ? ((await response.json()) as JsonLd) : null;
}

/**
 * The node a document is about. Facilities, experiments, datasets and collections come
 * as an `@graph` holding the resource and FDS's catalogue record of it; sources
 * and activities are a single node.
 */
function resourceNode(document: JsonLd | null): JsonLd | null {
  const graph = document?.['@graph'];
  if (!Array.isArray(graph)) return document;
  const node = graph.find((n: JsonLd) => n['@type'] !== 'dcat:CatalogRecord');
  return (node as JsonLd | undefined) ?? null;
}

function firstString(document: JsonLd | null, keys: string[]): string | undefined {
  const node = resourceNode(document);
  for (const key of keys) {
    const value = node?.[key];
    if (typeof value === 'string' && value.length > 0) return value;
  }
  return undefined;
}

/**
 * What a DOI registry, a crawler or a pasted link shows for this identifier.
 * `canonical` is the identifier itself, so the browsing route rendering the
 * same thing does not compete with it. It is the document's `@id`, which FDS
 * makes absolute; the path stands in only when there is no document.
 */
export function landingMetadata(
  document: JsonLd | null,
  path: string,
  fallbackTitle: string
): Metadata {
  const title = firstString(document, ['title', 'dct:title', 'name']) ?? fallbackTitle;
  const description = firstString(document, ['description', 'dct:description']);
  const canonical = firstString(document, ['@id']) ?? path;

  return {
    title,
    description,
    alternates: { canonical },
    openGraph: { title, description, type: 'article' },
  };
}

/**
 * The published JSON-LD, embedded in the page. This is what makes the landing
 * page machine-readable without a second request, which is what DOI registries
 * and dataset search engines look for.
 */
export function JsonLdScript({ document }: { document: JsonLd | null }) {
  if (!document) return null;

  // JSON.stringify will happily emit "</script>" and end the element early.
  const serialised = JSON.stringify(document).replace(/</g, '\\u003c');

  return <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: serialised }} />;
}
