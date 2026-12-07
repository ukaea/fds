import { NextRequest, NextResponse } from 'next/server';

import { contentSecurityPolicy } from '@/lib/content-security-policy';
import { prefers } from '@/lib/negotiation';

// Every page, for its Content-Security-Policy. Not the API routes, which answer
// JSON, nor Next's own static files.
export const config = {
  matcher: ['/((?!api/|_next/static/|_next/image|icon.svg).*)'],
};

// The identifier paths FDS publishes. A browser asking for HTML gets the landing
// page; anything that prefers JSON-LD to HTML is handed to the route below,
// which answers from FDS with the media type intact.
const IDENTIFIERS = [
  /^\/(datasets|collections|sources|activities)\/[^/]+$/,
  /^\/facilities\/[^/]+(\/experiments\/[^/]+)?$/,
  /^\/catalog$/,
];

// The dataset pages, which plot the data they describe.
const PLOTS_DATA = [
  /^\/datasets\/[^/]+$/,
  /^\/facilities\/[^/]+\/experiments\/[^/]+\/datasets\/[^/]+$/,
];

// The page and the JSON-LD share an address, but no Vary is set here: Next
// replaces a page's Vary with its own, and sends pages as no-store, so no cache
// keeps one to answer a request for JSON-LD. The JSON-LD route sends Vary: Accept,
// so no cache answers a browser with it either.
export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  if (
    IDENTIFIERS.some((identifier) => identifier.test(pathname)) &&
    prefers(request.headers.get('accept'), 'application/ld+json', 'text/html')
  ) {
    const url = request.nextUrl.clone();
    url.pathname = `/api/identifiers${pathname}`;
    return NextResponse.rewrite(url);
  }

  // A fresh nonce for every page. Report-only until the reports show the policy
  // blocks nothing the pages need.
  const nonce = Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString('base64');
  const policy = contentSecurityPolicy(nonce, {
    plotsData: PLOTS_DATA.some((page) => page.test(pathname)),
  });

  // Next reads the nonce from the policy on the request and puts it on its own
  // scripts. The root layout reads it from x-nonce.
  const headers = new Headers(request.headers);
  headers.set('content-security-policy-report-only', policy);
  headers.set('x-nonce', nonce);

  const response = NextResponse.next({ request: { headers } });
  response.headers.set('content-security-policy-report-only', policy);
  return response;
}
