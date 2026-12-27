// Port of static/js/utils.js -- same behavior, typed.

export function fmt(n: number | null | undefined, d = 2): string {
  if (n === null || n === undefined || Number.isNaN(n)) return 'N/A';
  const abs = Math.abs(n);
  if (abs >= 1e9) return (n / 1e9).toFixed(2) + 'B';
  if (abs >= 1e6) return (n / 1e6).toFixed(2) + 'M';
  if (abs >= 1e3) return (n / 1e3).toFixed(2) + 'K';
  if (abs < 0.000001 && abs > 0) return n.toExponential(2);
  return n.toFixed(d);
}

/** Compact fixed-precision value for chart axes, without false precision. */
export function formatAxisNumber(n: number, decimals: number): string {
  if (Math.abs(n) < 0.000001 && n !== 0) return n.toExponential(2);
  const abs = Math.abs(n);
  const [divisor, suffix] = abs >= 1e9 ? [1e9, 'B'] : abs >= 1e6 ? [1e6, 'M'] : abs >= 1e3 ? [1e3, 'K'] : [1, ''];
  return (n / divisor).toFixed(divisor === 1 ? decimals : 2).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '') + suffix;
}

export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return 'N/A';
  const s = Math.floor((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return s + 's ago';
  if (s < 3600) return Math.floor(s / 60) + 'm ago';
  if (s < 86400) return Math.floor(s / 3600) + 'h ago';
  return Math.floor(s / 86400) + 'd ago';
}

// Absolute clock time in the viewer's own local timezone, with an explicit
// zone abbreviation (e.g. "3:45:12 PM EST") so it reads unambiguously next
// to a relative "time ago" label -- issue #245.
const localTimeFmt = new Intl.DateTimeFormat(undefined, {
  hour: 'numeric',
  minute: '2-digit',
  second: '2-digit',
  timeZoneName: 'short',
});

export function localTimeLabel(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return localTimeFmt.format(d);
}

export function pctLabel(pct: number | null | undefined): string {
  if (pct === null || pct === undefined) return 'N/A';
  return `${pct >= 0 ? '+' : ''}${pct.toFixed(1)}%`;
}

export function truncateId(id: string): string {
  return id.length > 16 ? `${id.slice(0, 10)}…${id.slice(-4)}` : id;
}
