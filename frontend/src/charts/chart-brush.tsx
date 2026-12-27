"use client";

import { chartCssVars, useChartHover, useChartStable } from "./chart-context";

/** Live drag-selection overlay (issue #368) -- renders the in-progress
 * selection rectangle from `useChartInteraction`'s `selection` state.
 * Renders nothing when no drag is active. A post-overlay child (see
 * `chart-child-passthrough.ts`'s `isPostOverlayComponent`), so it renders
 * above the series but still inside the interactive `<g>`. */
export function ChartBrush() {
  const { selection } = useChartHover();
  const { innerHeight } = useChartStable();

  if (!selection?.active) {
    return null;
  }

  const width = selection.endX - selection.startX;
  if (width <= 0) {
    return null;
  }

  return (
    <rect
      fill={chartCssVars.brushBorder}
      fillOpacity={0.12}
      height={innerHeight}
      pointerEvents="none"
      stroke={chartCssVars.brushBorder}
      strokeWidth={1}
      width={width}
      x={selection.startX}
      y={0}
    />
  );
}
ChartBrush.displayName = "ChartBrush";
