/** Format processing success rate (handles 0..1 ratio or 0..100 percentage safely). */
export function formatSuccessRate(rate?: number | null): string {
  if (typeof rate !== 'number' || !Number.isFinite(rate) || rate < 0) return '-';
  const pct = rate <= 1 ? rate * 100 : Math.min(100, rate);
  return `${pct.toFixed(1)}%`;
}

/** Format an integer count safely without rendering NaN or undefined. */
export function formatCount(value?: number | null): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '-';
  return String(Math.round(value));
}

/** Format the sum of two optional counts safely (returns '-' when both are missing). */
export function formatSum(a?: number | null, b?: number | null): string {
  const aOk = typeof a === 'number' && Number.isFinite(a);
  const bOk = typeof b === 'number' && Number.isFinite(b);
  if (!aOk && !bOk) return '-';
  return String(Math.round((aOk ? a! : 0) + (bOk ? b! : 0)));
}

/** Format a ratio percentage safely (returns '-' if denominator is 0 or missing). */
export function formatPercentRatio(numerator?: number | null, denominator?: number | null): string {
  if (
    typeof numerator !== 'number' ||
    typeof denominator !== 'number' ||
    !Number.isFinite(numerator) ||
    !Number.isFinite(denominator) ||
    denominator <= 0
  ) {
    return '-';
  }
  return `${Math.round((numerator / denominator) * 100)}%`;
}

/** Format a floating-point metric safely (returns '-' for missing or non-finite values). */
export function formatFixed(value?: number | null, digits = 0): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '-';
  return value.toFixed(digits);
}
