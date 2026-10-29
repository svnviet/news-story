// Scores come from Mongo documents where older/partial rows can hold null,
// so never call .toFixed on them directly.
export function formatScore(value: number | null | undefined, digits = 2): string {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(digits) : '—'
}
