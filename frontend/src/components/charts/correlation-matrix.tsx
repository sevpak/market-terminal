import { useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronDown } from 'lucide-react';
import { divergingColor, divergingTextColor } from '@/lib/theme';
import type { StockCorrelation } from '@/types/api';

interface HoverCell {
  row: string;
  col: string;
  value: number | null;
  x: number;
  y: number;
}

const CELL_PX = 32;
const TOP_PAIRS_SHOWN = 6;

const TIMEFRAMES: { label: string; days: number | undefined }[] = [
  { label: '7D', days: 7 },
  { label: '30D', days: 30 },
  { label: '90D', days: 90 },
  { label: 'All', days: undefined },
];

interface RankedPair {
  a: string;
  b: string;
  value: number;
}

/** Distinct unordered pairs (i<j only, so AMBR/SAFR isn't also listed as
 * SAFR/AMBR), sorted by |correlation| descending, self-pairs and nulls
 * excluded -- the "do same-sector tickers actually co-move" question a
 * reader actually has is answered by the strongest few pairs, not by
 * scanning all 210. */
function rankedPairs(data: StockCorrelation): RankedPair[] {
  const { symbols, matrix } = data;
  const pairs: RankedPair[] = [];
  for (let i = 0; i < symbols.length; i++) {
    for (let j = i + 1; j < symbols.length; j++) {
      const value = matrix[i]?.[j];
      if (value !== null && value !== undefined) pairs.push({ a: symbols[i], b: symbols[j], value });
    }
  }
  return pairs.sort((x, y) => Math.abs(y.value) - Math.abs(x.value));
}

/** Sector correlation panel -- idea #4,
 * the internal design notes. Defaults to a
 * ranked list of the strongest pairs rather than the full 21x21 grid (which
 * dominated the Stock Terminal's Overview tab before this panel got its own
 * Structure tab -- issue #279 follow-up); "show full matrix" expands the
 * NxN grid in place for anyone who wants the whole picture. Not a treemap
 * like MarketHeatmap (single value per entity); the expanded view is a real
 * matrix, so each cell encodes one pair's correlation via the shared
 * diverging scale (divergingColor, theme.ts) plus its own numeric label --
 * the label is the de-facto "table view" the dataviz skill calls for, so no
 * separate hidden table is needed. Rows/columns arrive pre-grouped by
 * sector from the API; a --mode-accent divider (ember on the Stock Terminal)
 * marks each sector boundary. The diagonal (always 1.0, not real data) is
 * deliberately muted rather than a full-saturation green square. */
const REGIMES: { label: string; value: 'calm' | 'turbulent' | undefined }[] = [
  { label: 'All hours', value: undefined },
  { label: 'Calm', value: 'calm' },
  { label: 'Turbulent', value: 'turbulent' },
];

interface CorrelationMatrixProps {
  data: StockCorrelation;
  days?: number;
  onDaysChange?: (days: number | undefined) => void;
  regime?: 'calm' | 'turbulent' | null;
  onRegimeChange?: (regime: 'calm' | 'turbulent' | undefined) => void;
  /** Legend wording for the return series (default 'hourly returns'). */
  returnsLabel?: string;
  /** Label for the API's own row order (default 'Sector order'). */
  baseOrderLabel?: string;
}

export function CorrelationMatrix({
  data,
  days,
  onDaysChange,
  regime,
  onRegimeChange,
  returnsLabel = 'hourly returns',
  baseOrderLabel = 'Sector order',
}: CorrelationMatrixProps) {
  const [expanded, setExpanded] = useState(false);
  const [hover, setHover] = useState<HoverCell | null>(null);
  // Sector order groups by upstream's labeled sector (flavor text, mostly
  // -- issue #304 confirmed only ~15% of same-sector pairs actually land
  // in the same data-driven cluster); cluster order re-sorts by the
  // server's hand-rolled average-linkage clustering on the correlation
  // matrix itself, so adjacent tickers are ones that actually co-move.
  const [orderMode, setOrderMode] = useState<'sector' | 'cluster'>('sector');
  const { symbols, sectors, matrix, cluster_order, clusters } = data;
  const hasClusters = cluster_order.length === symbols.length;
  const orderModes: ('sector' | 'cluster')[] = hasClusters ? ['sector', 'cluster'] : ['sector'];
  const topPairs = useMemo(() => rankedPairs(data).slice(0, TOP_PAIRS_SHOWN), [data]);

  if (!symbols.length) {
    return (
      <div className="py-5 text-center text-[13px] text-muted-foreground">
        not enough data yet
      </div>
    );
  }

  const displaySymbols = orderMode === 'sector' ? symbols : cluster_order;
  const symbolIndex = new Map(symbols.map((s, i) => [s, i]));
  const groupKey = (sym: string) => (orderMode === 'sector' ? sectors[sym] : clusters[sym]);
  const isGroupStart = (i: number) => i > 0 && groupKey(displaySymbols[i]) !== groupKey(displaySymbols[i - 1]);

  return (
    <div className="relative">
      {onDaysChange && (
        <div className="mb-4 flex items-center justify-center gap-1 font-mono text-[10.5px] uppercase tracking-wider">
          {TIMEFRAMES.map((tf) => (
            <button
              key={tf.label}
              className={`rounded-[7px] px-3 py-1 transition-colors ${
                days === tf.days ? 'bg-[hsl(var(--mode-accent)/0.15)] text-[hsl(var(--mode-accent))]' : 'text-muted-foreground hover:text-foreground'
              }`}
              onClick={() => onDaysChange(tf.days)}
              type="button"
            >
              {tf.label}
            </button>
          ))}
        </div>
      )}

      {onRegimeChange && (
        <div className="mb-1 flex items-center justify-center gap-1 font-mono text-[10.5px] uppercase tracking-wider">
          {REGIMES.map((rg) => (
            <button
              key={rg.label}
              className={`rounded-[7px] px-3 py-1 transition-colors ${
                (regime ?? undefined) === rg.value
                  ? 'bg-[hsl(var(--mode-accent)/0.15)] text-[hsl(var(--mode-accent))]'
                  : 'text-muted-foreground hover:text-foreground'
              }`}
              onClick={() => onRegimeChange(rg.value)}
              type="button"
            >
              {rg.label}
            </button>
          ))}
        </div>
      )}

      {regime && data.metadata.sample_count < 100 && (
        <div className="mb-3 text-center text-[11px] text-muted-foreground">
          Thin sample: {data.metadata.sample_count} shared hours per pair at this regime.
        </div>
      )}

      {!topPairs.length ? (
        <div className="py-5 text-center text-[13px] text-muted-foreground">not enough data yet</div>
      ) : (
        <div className="flex flex-col gap-1.5">
          {topPairs.map(({ a, b, value }) => {
            const bg = divergingColor(value);
            return (
              <div className="grid grid-cols-[1fr_auto_56px] items-center gap-3 py-1" key={`${a}-${b}`}>
                <div className="font-mono text-[12px] text-foreground">
                  {a}
                  <span className="mx-1.5 font-normal text-muted-foreground">×</span>
                  {b}
                </div>
                <div className="h-1.5 w-32 overflow-hidden rounded-full bg-white/5">
                  <div className="h-full rounded-full" style={{ width: `${Math.abs(value) * 100}%`, backgroundColor: bg }} />
                </div>
                <div className="text-right font-mono text-[12px] font-semibold tabular-nums" style={{ color: bg }}>
                  {value >= 0 ? '+' : ''}
                  {value.toFixed(2)}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <button
        aria-expanded={expanded}
        className="mx-auto mt-4 flex w-fit items-center gap-1.5 rounded-[10px] border border-[hsl(var(--mode-accent)/0.3)] bg-[hsl(var(--mode-accent)/0.1)] px-4 py-2 font-mono text-[10.5px] uppercase tracking-wider text-[hsl(var(--mode-accent))] transition-colors hover:bg-[hsl(var(--mode-accent)/0.15)]"
        onClick={() => setExpanded((v) => !v)}
        type="button"
      >
        {expanded ? 'Hide full matrix' : `Show full ${symbols.length}×${symbols.length} matrix`}
        <ChevronDown aria-hidden className={`h-3 w-3 transition-transform ${expanded ? 'rotate-180' : ''}`} />
      </button>

      {expanded && (
        <div className="mt-5">
          <div className="mb-4 flex items-center justify-center gap-1 font-mono text-[10.5px] uppercase tracking-wider">
            {orderModes.map((mode) => (
              <button
                key={mode}
                className={`rounded-[7px] px-3 py-1 transition-colors ${
                  orderMode === mode ? 'bg-[hsl(var(--mode-accent)/0.15)] text-[hsl(var(--mode-accent))]' : 'text-muted-foreground hover:text-foreground'
                }`}
                onClick={() => setOrderMode(mode)}
                type="button"
              >
                {mode === 'sector' ? baseOrderLabel : 'Data cluster order'}
              </button>
            ))}
          </div>

          <div className="flex max-w-full justify-center overflow-auto">
            <div className="inline-grid" style={{ gridTemplateColumns: `${CELL_PX * 2}px repeat(${displaySymbols.length}, ${CELL_PX}px)` }}>
              <div className="border-b border-white/10" />
              {displaySymbols.map((s, i) => (
                <div
                  key={`col-${s}`}
                  className={`flex items-end justify-center border-b border-white/10 pb-1.5 font-mono text-[10px] tracking-wide text-muted-foreground ${
                    isGroupStart(i) ? 'border-l-2 border-l-[hsl(var(--mode-accent)/0.5)]' : ''
                  }`}
                  style={{ writingMode: 'vertical-rl', height: CELL_PX * 2 }}
                  title={sectors[s] ?? undefined}
                >
                  {s}
                </div>
              ))}

              {displaySymbols.map((rowSymbol, r) => (
                <div className="contents" key={`row-${rowSymbol}`}>
                  <div
                    className={`flex items-center justify-end border-r border-white/10 pr-3 font-mono text-[10.5px] tracking-wide text-muted-foreground ${
                      isGroupStart(r) ? 'border-t-2 border-t-[hsl(var(--mode-accent)/0.5)]' : ''
                    }`}
                    title={sectors[rowSymbol] ?? undefined}
                  >
                    {rowSymbol}
                  </div>
                  {displaySymbols.map((colSymbol, c) => {
                    const isSelf = rowSymbol === colSymbol;
                    const ri = symbolIndex.get(rowSymbol)!;
                    const ci = symbolIndex.get(colSymbol)!;
                    const value = matrix[ri]?.[ci] ?? null;
                    const bg = isSelf ? 'hsl(var(--card))' : divergingColor(value);
                    const fg = isSelf ? 'hsl(var(--haze-400))' : divergingTextColor();
                    return (
                      <button
                        key={`${rowSymbol}-${colSymbol}`}
                        aria-label={`${rowSymbol} vs ${colSymbol}: ${value === null ? 'not enough data' : value.toFixed(2)}`}
                        className={`flex items-center justify-center border-b border-r border-white/5 font-mono text-[10px] font-medium leading-none focus:outline-none focus-visible:ring-1 focus-visible:ring-white/40 ${
                          isGroupStart(r) ? 'border-t-2 border-t-[hsl(var(--mode-accent)/0.5)]' : ''
                        } ${isGroupStart(c) ? 'border-l-2 border-l-[hsl(var(--mode-accent)/0.5)]' : ''}`}
                        style={{ width: CELL_PX, height: CELL_PX, backgroundColor: bg, color: fg }}
                        onBlur={() => setHover(null)}
                        onFocus={(e) => {
                          const rect = e.currentTarget.getBoundingClientRect();
                          setHover({ row: rowSymbol, col: colSymbol, value, x: rect.left + rect.width / 2, y: rect.top });
                        }}
                        onMouseEnter={(e) => {
                          const rect = e.currentTarget.getBoundingClientRect();
                          setHover({ row: rowSymbol, col: colSymbol, value, x: rect.left + rect.width / 2, y: rect.top });
                        }}
                        onMouseLeave={() => setHover(null)}
                        type="button"
                      >
                        {isSelf ? '·' : value !== null ? value.toFixed(1).replace(/^0\./, '.').replace(/^-0\./, '-.') : ''}
                      </button>
                    );
                  })}
                </div>
              ))}
            </div>
          </div>

          <div className="mt-4 flex items-center justify-center gap-2 font-mono text-[10px] text-muted-foreground">
            <span>-1</span>
            <div
              className="h-2 w-32 rounded-full"
              style={{ background: `linear-gradient(to right, ${divergingColor(-1)}, ${divergingColor(0)}, ${divergingColor(1)})` }}
            />
            <span>+1</span>
            <span className="ml-1">correlation of {returnsLabel}</span>
          </div>
        </div>
      )}


      {hover &&
        createPortal(
          <div
            className="glass glass-popover pointer-events-none fixed z-50 rounded-lg px-2.5 py-1.5 font-mono text-[11px]"
            style={{ left: hover.x, top: hover.y - 8, transform: 'translate(-50%, -100%)' }}
          >
            <div className="font-semibold text-foreground">
              {hover.row} × {hover.col}
            </div>
            <div className="text-muted-foreground">{hover.value === null ? 'not enough data' : hover.value.toFixed(4)}</div>
          </div>,
          document.body
        )}
    </div>
  );
}
