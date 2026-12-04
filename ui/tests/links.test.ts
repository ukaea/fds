import { expect, test } from 'vitest';

import { resolveIdentifier } from '@/lib/identifiers';
import { isHttp } from '@/lib/links';

test.each([
  'javascript:alert(document.cookie)',
  'JavaScript:alert(document.cookie)',
  ' javascript:alert(document.cookie)',
  'javascript://%0aalert(document.cookie)',
  'data:text/html,<script>alert(document.cookie)</script>',
])('the record value %s is never made a link', (value) => {
  expect(isHttp(value)).toBe(false);
  expect(resolveIdentifier(value)).toBeNull();
});

test('an https address in a record is a link', () => {
  expect(isHttp('https://creativecommons.org/licenses/by/4.0/')).toBe(true);
});

test.each([
  ['doi:10.1234/abc', 'https://doi.org/10.1234/abc'],
  ['10.1234/abc', 'https://doi.org/10.1234/abc'],
  ['https://doi.org/10.1234/abc', 'https://doi.org/10.1234/abc'],
])('the DOI %s links to %s', (identifier, link) => {
  expect(resolveIdentifier(identifier)).toBe(link);
});
