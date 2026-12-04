/**
 * The Content-Security-Policy for a page, whose scripts carry `nonce`.
 *
 * A script runs only if it carries the nonce or was loaded by one that did, so
 * a script injected into a page runs nowhere. Next puts the nonce on its own
 * scripts; the root layout puts it on the theme script.
 *
 * A page that `plotsData` reads a dataset's bytes from its object store in the
 * browser, so it may also connect to the stores named in STORAGE_ORIGINS, and
 * evaluate code: the Zarr decoders are compiled with Emscripten, whose glue
 * builds functions from strings. It shows a heatmap as an image it draws, at a
 * data: URL.
 */
export function contentSecurityPolicy(nonce: string, { plotsData }: { plotsData: boolean }): string {
  // Next's development server evaluates the code it sends, on every page.
  const evaluates = plotsData || process.env.NODE_ENV === 'development';
  const stores = plotsData ? (process.env.STORAGE_ORIGINS ?? '').split(/\s+/).filter(Boolean) : [];
  return [
    `default-src 'self'`,
    // WebAssembly, which the decoders and the provenance graph are compiled to,
    // without the evaluation of JavaScript that 'unsafe-eval' allows.
    ['script-src', `'nonce-${nonce}'`, `'strict-dynamic'`, `'wasm-unsafe-eval'`, ...(evaluates ? [`'unsafe-eval'`] : [])].join(' '),
    `style-src 'self' 'nonce-${nonce}'`,
    // Style attributes, which cannot run script.
    `style-src-attr 'unsafe-inline'`,
    ['img-src', `'self'`, ...(plotsData ? ['data:'] : [])].join(' '),
    `font-src 'self'`,
    ['connect-src', `'self'`, ...stores].join(' '),
    `object-src 'none'`,
    `base-uri 'none'`,
    `form-action 'self'`,
    `frame-ancestors 'none'`,
    `report-uri /api/csp-report`,
  ].join('; ');
}
