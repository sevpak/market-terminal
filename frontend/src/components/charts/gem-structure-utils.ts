export function hasReportedSellSideSpread(values: readonly (number | null)[]): boolean {
  return values.some((value) => value !== null && Number.isFinite(value) && value !== 0);
}
