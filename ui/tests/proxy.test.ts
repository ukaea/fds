import { NextRequest } from 'next/server';
import { expect, test, vi } from 'vitest';

import { proxy } from '@/proxy';

test('each page is given an enforced policy with a fresh nonce', () => {
  const first = proxy(new NextRequest('http://localhost:3000/facilities'));
  const second = proxy(new NextRequest('http://localhost:3000/facilities'));

  const policy = first.headers.get('content-security-policy');
  expect(policy).toMatch(/script-src 'nonce-[^']+' 'strict-dynamic'/);
  expect(second.headers.get('content-security-policy')).not.toBe(policy);
  expect(first.headers.get('content-security-policy-report-only')).toBeNull();
});

test('a request for JSON-LD at an identifier is answered from FDS', () => {
  const response = proxy(
    new NextRequest('http://localhost:3000/facilities/mast/experiments/30420', {
      headers: { accept: 'application/ld+json' },
    }),
  );

  expect(response.headers.get('x-middleware-rewrite')).toBe(
    'http://localhost:3000/api/identifiers/facilities/mast/experiments/30420',
  );
});

test('a request for JSON-LD at a list of records gets the page', () => {
  const response = proxy(
    new NextRequest('http://localhost:3000/datasets', {
      headers: { accept: 'application/ld+json' },
    }),
  );

  expect(response.headers.get('x-middleware-rewrite')).toBeNull();
});

test.each(['/datasets/51', '/facilities/mast/experiments/30420/datasets/51'])(
  'the dataset page %s may read the object stores, evaluate code and show images it draws',
  (path) => {
    vi.stubEnv('STORAGE_ORIGINS', 'https://s3.example.org https://store.example.org');

    const policy = proxy(new NextRequest(`http://localhost:3000${path}`)).headers.get(
      'content-security-policy',
    );

    expect(policy).toContain("connect-src 'self' https://s3.example.org https://store.example.org;");
    expect(policy).toContain("'unsafe-eval'");
    expect(policy).toContain("img-src 'self' data:;");
  },
);

test('any other page may do neither', () => {
  vi.stubEnv('STORAGE_ORIGINS', 'https://s3.example.org');

  const policy = proxy(new NextRequest('http://localhost:3000/collections/8')).headers.get(
    'content-security-policy',
  );

  expect(policy).toContain("connect-src 'self';");
  expect(policy).not.toContain("'unsafe-eval'");
  expect(policy).toContain("img-src 'self';");
});
