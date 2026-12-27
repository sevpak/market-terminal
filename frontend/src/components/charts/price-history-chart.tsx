import { Suspense, lazy, useCallback, useRef, useState, type ComponentProps } from 'react';
import type { TimeframeKey } from '@/lib/timeframe';
import type { CandleSource } from './candle-chart';
import { PriceGlowChart, type PriceGlowWindow } from './price-glow-chart';

// Loaded only when Candles is opened: it brings its own chart library.
const CandleChart = lazy(() => import('./candle-chart').then((m) => ({ default: m.CandleChart })));

// One choice for every price chart (the name predates Obsidian).
const CHART_VIEW_KEY = 'stock-chart-view';
type ChartView = 'line' | 'candles';

function savedChartView(): ChartView {
  try {
    return localStorage.getItem(CHART_VIEW_KEY) === 'candles' ? 'candles' : 'line';
  } catch {
    return 'line'; // storage blocked
  }
}

type LineProps = ComponentProps<typeof PriceGlowChart>;

/** PriceGlowChart with a Line/Candles switch above it. Same rule: `data` must be
 * memoized, and `onWindowChange` stable. Without `candles` it is just the line. */
export function PriceHistoryChart({ candles, defaultTimeframe = 'ALL', onWindowChange, ...line }: Omit<LineProps, 'onWindowChange'> & {
  candles?: CandleSource;
  onWindowChange: (window: PriceGlowWindow) => void;
}) {
  const [saved, setSaved] = useState<ChartView>(savedChartView);
  const view = candles ? saved : 'line';
  // The window to open the other view on, so switching keeps your place.
  const [carried, setCarried] = useState<TimeframeKey | null>(null);
  const current = useRef<TimeframeKey | null>(null);
  const report = useCallback((window: PriceGlowWindow) => {
    if (window.kind === 'preset') current.current = window.timeframe;
    onWindowChange(window);
  }, [onWindowChange]);
  const select = (next: ChartView) => {
    setCarried(current.current);
    setSaved(next);
    try {
      localStorage.setItem(CHART_VIEW_KEY, next);
    } catch { /* storage blocked: still switches */ }
  };

  return (
    <>
      {candles && (
        <div className="mb-3 flex justify-end">
          <div aria-label="Chart type" className="tabs" role="group">
            {(['line', 'candles'] as const).map((key) => (
              <button aria-pressed={view === key} aria-selected={view === key} className="tab" key={key} onClick={() => select(key)} type="button">
                {key}
              </button>
            ))}
          </div>
        </div>
      )}
      {candles && view === 'candles' ? (
        <Suspense fallback={<div className="flex h-[200px] items-center justify-center text-[13px] text-muted-foreground">loading…</div>}>
          <CandleChart
            data={line.data}
            defaultTimeframe={carried ?? defaultTimeframe}
            events={line.events}
            key={candles.name}
            onWindowChange={report}
            source={candles}
          />
        </Suspense>
      ) : (
        <PriceGlowChart {...line} defaultTimeframe={carried ?? defaultTimeframe} onWindowChange={report} />
      )}
    </>
  );
}
