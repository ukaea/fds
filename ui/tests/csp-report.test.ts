import { NextRequest } from 'next/server';
import { expect, test, vi } from 'vitest';

import { POST } from '@/app/api/csp-report/route';

test('the report endpoint logs a report', async () => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});

  const response = await POST(
    new NextRequest('http://localhost:3000/api/csp-report', {
      method: 'POST',
      headers: { 'content-type': 'application/csp-report' },
      body: JSON.stringify({
        'csp-report': {
          'document-uri': 'http://localhost:3000/datasets',
          'blocked-uri': 'https://elsewhere.example.org/script.js',
          'violated-directive': 'script-src-elem',
        },
      }),
    }),
  );

  expect(response.status).toBe(204);
  expect(warn).toHaveBeenCalledWith(
    expect.stringContaining('https://elsewhere.example.org/script.js'),
  );
});

test('the report endpoint refuses a report over 16 KiB', async () => {
  const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});

  const response = await POST(
    new NextRequest('http://localhost:3000/api/csp-report', {
      method: 'POST',
      headers: { 'content-type': 'application/csp-report' },
      body: JSON.stringify({ 'csp-report': { 'script-sample': 'x'.repeat(16 * 1024) } }),
    }),
  );

  expect(response.status).toBe(413);
  expect(warn).not.toHaveBeenCalled();
});
