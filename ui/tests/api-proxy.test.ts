import { NextRequest } from 'next/server';
import { expect, test, vi } from 'vitest';

import { DELETE, GET, PATCH, POST, PUT } from '@/app/api/v1/[...path]/route';

test.each([
  ['POST', POST],
  ['PUT', PUT],
  ['PATCH', PATCH],
  ['DELETE', DELETE],
])('the proxy refuses a %s from another host of the same site', async (method, handler) => {
  vi.stubEnv('AUTH_URL', 'https://fds.example.org');

  const response = await handler(
    new NextRequest('https://fds.example.org/api/v1/facilities/mast', {
      method,
      headers: { origin: 'https://wiki.example.org' },
    }),
  );

  expect(response.status).toBe(403);
});

test('the proxy refuses a write that names no origin', async () => {
  const response = await POST(
    new NextRequest('http://localhost:3000/api/v1/facilities/', { method: 'POST' }),
  );

  expect(response.status).toBe(403);
});

test('the proxy refuses every write when it does not know its own address', async () => {
  vi.stubEnv('AUTH_URL', undefined);

  const response = await POST(
    new NextRequest('http://localhost:3000/api/v1/facilities/', {
      method: 'POST',
      headers: { origin: 'http://localhost:3000' },
    }),
  );

  expect(response.status).toBe(403);
});

test('the proxy passes on the Cache-Control FDS sends', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(
      new Response('[]', {
        headers: { 'content-type': 'application/json', 'cache-control': 'no-store' },
      }),
    ),
  );

  const response = await GET(new NextRequest('http://localhost:3000/api/v1/facilities'));

  expect(response.headers.get('cache-control')).toBe('no-store');
});
