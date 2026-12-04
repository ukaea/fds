import path from 'node:path';

import { defineConfig } from 'vitest/config';

export default defineConfig({
  resolve: {
    alias: { '@': path.resolve(import.meta.dirname, 'src') },
  },
  test: {
    env: {
      AUTH_SECRET: 'unit-test-secret',
      AUTH_URL: 'http://localhost:3000',
      // Auth.js refuses to start without it. No test signs in, so nothing
      // is ever fetched from it.
      AUTH_KEYCLOAK_ISSUER: 'http://localhost:8080/realms/fds',
    },
    // A test that sets an environment variable, replaces a global or watches a
    // function leaves it behind for no other test.
    unstubEnvs: true,
    unstubGlobals: true,
    restoreMocks: true,
    // next-auth imports `next/server` without the `.js` that Node's own
    // loader needs. Next's bundler resolves it, and so does Vite's, once
    // next-auth goes through Vite rather than straight to Node.
    server: { deps: { inline: ['next-auth'] } },
  },
});
