import { NextRequest } from 'next/server';
import { encode } from 'next-auth/jwt';
import { expect, test, vi } from 'vitest';

import { handlers } from '@/auth';
import { accessToken } from '@/lib/access-token';

test('the session the browser is given carries no access token', async () => {
  const cookie = await encode({
    token: { accessToken: 'fds-access-token', idToken: 'ui-id-token' },
    secret: 'unit-test-secret',
    salt: 'authjs.session-token',
  });

  const response = await handlers.GET(
    new NextRequest('http://localhost:3000/api/auth/session', {
      headers: { cookie: `authjs.session-token=${cookie}` },
    }),
  );
  const session = await response.json();

  expect(session.idToken).toBe('ui-id-token');
  expect(JSON.stringify(session)).not.toContain('fds-access-token');
});

test('server code reads the access token from the session cookie', async () => {
  const cookie = await encode({
    token: { accessToken: 'fds-access-token' },
    secret: 'unit-test-secret',
    salt: 'authjs.session-token',
  });

  const token = await accessToken(new Headers({ cookie: `authjs.session-token=${cookie}` }));

  expect(token).toBe('fds-access-token');
});

test('behind https, server code reads the access token from the https session cookie', async () => {
  vi.stubEnv('AUTH_URL', 'https://fds.example.org');
  const cookie = await encode({
    token: { accessToken: 'fds-access-token' },
    secret: 'unit-test-secret',
    salt: '__Secure-authjs.session-token',
  });

  const token = await accessToken(
    new Headers({ cookie: `__Secure-authjs.session-token=${cookie}` }),
  );

  expect(token).toBe('fds-access-token');
});

test('server code finds no access token when no one is signed in', async () => {
  expect(await accessToken(new Headers())).toBeUndefined();
});
