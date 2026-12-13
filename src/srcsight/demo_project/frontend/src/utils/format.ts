export function formatDate(d: Date): string {
  return d.toLocaleDateString();
}

export function formatPercent(n: number): string {
  return `${(n * 100).toFixed(1)}%`;
}
