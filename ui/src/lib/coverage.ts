import { Coverage } from './types';

// A compact one-line summary of a version's coverage — stays small even for
// hundreds of experiments (explicit-experiment sets collapse to a count + span).
export function coverageSummary(coverage?: Coverage): string | null {
  if (!coverage) return null;
  const parts: string[] = [];
  coverage.experiment_ranges?.forEach((r) => parts.push(`${r.from_experiment}→${r.to_experiment ?? 'open'}`));
  coverage.date_ranges?.forEach((r) =>
    parts.push(`${r.from_date.slice(0, 10)}→${r.to_date ? r.to_date.slice(0, 10) : 'open'}`)
  );
  if (coverage.experiments?.length) {
    const s = coverage.experiments;
    parts.push(s.length <= 3 ? s.join(', ') : `${s.length} experiments (${s[0]}…${s[s.length - 1]})`);
  }
  return parts.length ? parts.join('; ') : null;
}
