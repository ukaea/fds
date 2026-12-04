/**
 * Whether a value from a record can be a link: an http or https address. Any
 * other value, a javascript: URL among them, is shown as text instead.
 */
export function isHttp(value: string): boolean {
  return /^https?:\/\//.test(value);
}
