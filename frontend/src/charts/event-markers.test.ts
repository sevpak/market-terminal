import { act, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { weekdayDateTimeFmt } from './chart-formatters';
import { EventMarkers, clusterPoints, interpolateValueAt, selectVisibleEvents, type ChartEvent } from './event-markers';

let mockContainer: HTMLDivElement | null = null;

vi.mock('./chart-context', () => ({
  useChartStable: () => ({
    containerRef: { get current() { return mockContainer; } },
    margin: { top: 0, right: 0, bottom: 0, left: 0 },
    innerWidth: 400,
    innerHeight: 200,
    xScale: (date: Date) => date.getTime(),
  }),
  useChartHover: () => ({ tooltipData: null, setTooltipData: () => {}, clearTooltip: () => {} }),
  useYScale: () => (value: number) => value,
}));

vi.mock('@/lib/use-is-mobile', () => ({
  useIsMobile: () => false,
}));

(globalThis as typeof globalThis & { IS_REACT_ACT_ENVIRONMENT: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const point = (minutes: number, value: number) => ({
  date: new Date(minutes * 60_000),
  value,
});

const event = (minutes: number): ChartEvent => ({
  timestamp: new Date(minutes * 60_000),
  kind: 'anomaly',
  label: 'Price anomaly · observed',
  detail: 'z-score 2.9',
});

describe('event marker interpolation', () => {
  it('linearly interpolates between the two visible price points', () => {
    expect(interpolateValueAt([point(0, 10), point(10, 20)], new Date(5 * 60_000))).toBe(15);
  });

  it('returns exact endpoint values', () => {
    const points = [point(0, 10), point(10, 20)];
    expect(interpolateValueAt(points, points[0].date)).toBe(10);
    expect(interpolateValueAt(points, points[1].date)).toBe(20);
  });

  it('drops timestamps outside the visible range', () => {
    const points = [point(10, 10), point(20, 20)];
    expect(interpolateValueAt(points, new Date(9 * 60_000))).toBeNull();
    expect(interpolateValueAt(points, new Date(21 * 60_000))).toBeNull();
  });
});

describe('clusterPoints', () => {
  const raw = (cx: number, lineY: number, index: number) => ({ event: event(index), cx, lineY });

  it('leaves far-apart points as their own single-event clusters', () => {
    const points = [raw(0, 0, 0), raw(100, 0, 1), raw(200, 0, 2)];
    const clusters = clusterPoints(points, 20);
    expect(clusters).toHaveLength(3);
    expect(clusters.every((c) => c.events.length === 1)).toBe(true);
  });

  it('bundles points within the radius into one cluster at their centroid', () => {
    const points = [raw(0, 10, 0), raw(5, 20, 1), raw(10, 30, 2)];
    const clusters = clusterPoints(points, 20);
    expect(clusters).toHaveLength(1);
    expect(clusters[0].events).toHaveLength(3);
    expect(clusters[0].cx).toBe(5); // centroid of 0, 5, 10
    expect(clusters[0].lineY).toBe(20); // centroid of 10, 20, 30
  });

  it('separates points further apart than the radius into distinct clusters', () => {
    const points = [raw(0, 0, 0), raw(5, 0, 1), raw(100, 0, 2), raw(105, 0, 3)];
    const clusters = clusterPoints(points, 20);
    expect(clusters).toHaveLength(2);
    expect(clusters.map((c) => c.events.length)).toEqual([2, 2]);
  });

  it('clusters purely on x -- a large y difference does not prevent bundling', () => {
    const points = [raw(0, 0, 0), raw(5, 500, 1)]; // 5px apart in x, 500 in y
    const clusters = clusterPoints(points, 20);
    expect(clusters).toHaveLength(1);
  });
});

describe('selectVisibleEvents', () => {
  it('keeps every event within the visible window, no cap', () => {
    const events = Array.from({ length: 22 }, (_, index) => event(index));
    expect(selectVisibleEvents(events, new Date(1 * 60_000), new Date(21 * 60_000))).toHaveLength(21);
    expect(selectVisibleEvents(events, new Date(1 * 60_000), new Date(21 * 60_000))[0].timestamp).toEqual(new Date(1 * 60_000));
  });

  it('drops events outside the visible window', () => {
    const events = [event(0), event(5), event(10)];
    expect(selectVisibleEvents(events, new Date(4 * 60_000), new Date(6 * 60_000))).toEqual([event(5)]);
  });

  it('sorts oldest first', () => {
    const events = [event(10), event(0), event(5)];
    expect(selectVisibleEvents(events, new Date(0), new Date(10 * 60_000)).map((e) => e.timestamp)).toEqual([
      event(0).timestamp,
      event(5).timestamp,
      event(10).timestamp,
    ]);
  });
});

describe('event marker accessibility', () => {
  it('exposes event details and links outside the decorative SVG', () => {
    const rootContainer = document.createElement('div');
    const portalContainer = document.createElement('div');
    mockContainer = portalContainer;
    document.body.append(rootContainer, portalContainer);
    const root = createRoot(rootContainer);
    const events: ChartEvent[] = [{
      timestamp: new Date(5 * 60_000),
      kind: 'earnings',
      label: 'Q3 release · observed',
      detail: 'EPS 1.42',
      dataQuality: 'Observed release',
      href: '#earnings-history',
    }];

    act(() => {
      root.render(createElement(MemoryRouter, null, createElement('svg', null, createElement(EventMarkers, {
        events,
        visible: [point(0, 10), point(10, 20)],
      }))));
    });

    const list = portalContainer.querySelector('ul[aria-label="Observed chart events"]');
    expect(list?.textContent).toContain('Q3 release · observed');
    expect(list?.textContent).toContain(weekdayDateTimeFmt.format(events[0].timestamp));
    expect(list?.textContent).toContain('EPS 1.42');
    // A router Link resolves the hash against the current path ("/" under MemoryRouter).
    expect(list?.querySelector('a')?.getAttribute('href')).toBe('/#earnings-history');
    expect(rootContainer.querySelector('[aria-hidden="true"]')).not.toBeNull();
    expect(rootContainer.querySelector('[tabindex]')).toBeNull();

    act(() => root.unmount());
    rootContainer.remove();
    portalContainer.remove();
    mockContainer = null;
  });
});
