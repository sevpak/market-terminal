"use client";

import { localPoint } from "@visx/event";
import type { scaleLinear, scaleTime } from "@visx/scale";
import { useCallback, useEffect, useRef, useState } from "react";
import type { LineConfig, Margin, TooltipData } from "./chart-context";
import { useScheduledTooltip } from "./use-scheduled-tooltip";
import { normalizeYAxisId } from "./y-axis-scales";

type ScaleTime = ReturnType<typeof scaleTime<number>>;
type ScaleLinear = ReturnType<typeof scaleLinear<number>>;

export interface ChartSelection {
  startX: number;
  endX: number;
  startIndex: number;
  endIndex: number;
  active: boolean;
}

interface UseChartInteractionParams {
  xScale: ScaleTime;
  yScale: ScaleLinear;
  yScales: Record<string, ScaleLinear>;
  data: Record<string, unknown>[];
  lines: LineConfig[];
  margin: Margin;
  /** Plot width in px -- clamps a drag that exits the interactive area to
   * the chart's edge instead of losing the selection. */
  innerWidth: number;
  xAccessor: (d: Record<string, unknown>) => Date;
  bisectDate: (
    data: Record<string, unknown>[],
    date: Date,
    lo: number
  ) => number;
  canInteract: boolean;
  /** Gates single-finger touch: off = tooltip/crosshair (default), on =
   * drag-select. Desktop mouse-drag is always select-capable regardless
   * (no gesture conflict with hover, which is mousemove without mousedown). */
  isSelectMode: boolean;
  /** Minimum data points a drag must span to commit via `onSelectionCommit`. */
  minSelectionPoints: number;
  /** Fired once, on release, when the final drag selection spans at least
   * `minSelectionPoints` data points. Not fired on every drag-move. */
  onSelectionCommit?: (selection: ChartSelection) => void;
}

interface ChartInteractionResult {
  tooltipData: TooltipData | null;
  setTooltipData: React.Dispatch<React.SetStateAction<TooltipData | null>>;
  clearTooltip: () => void;
  selection: ChartSelection | null;
  clearSelection: () => void;
  interactionHandlers: {
    onPointerMove?: (event: React.PointerEvent<SVGGElement>) => void;
    onPointerLeave?: (event: React.PointerEvent<SVGGElement>) => void;
    onPointerDown?: (event: React.PointerEvent<SVGGElement>) => void;
    onPointerUp?: (event: React.PointerEvent<SVGGElement>) => void;
    onTouchStart?: (event: React.TouchEvent<SVGGElement>) => void;
    onTouchMove?: (event: React.TouchEvent<SVGGElement>) => void;
    onTouchEnd?: () => void;
  };
  interactionStyle: React.CSSProperties;
}

export function useChartInteraction({
  xScale,
  yScale,
  yScales,
  data,
  lines,
  margin,
  innerWidth,
  xAccessor,
  bisectDate,
  canInteract,
  isSelectMode,
  minSelectionPoints,
  onSelectionCommit,
}: UseChartInteractionParams): ChartInteractionResult {
  const [selection, setSelection] = useState<ChartSelection | null>(null);
  const {
    tooltipData,
    setTooltipData,
    scheduleTooltip,
    clearTooltip,
  } = useScheduledTooltip<TooltipData>();

  const isDraggingRef = useRef(false);
  const dragStartXRef = useRef<number>(0);
  const lastHoveredXRef = useRef<number | null>(null);
  const selectionRef = useRef<ChartSelection | null>(null);

  const resolveTooltipFromX = useCallback(
    (pixelX: number): TooltipData | null => {
      const x0 = xScale.invert(pixelX);
      const index = bisectDate(data, x0, 1);
      const d0 = data[index - 1];
      const d1 = data[index];

      if (!d0) {
        return null;
      }

      let d = d0;
      let finalIndex = index - 1;
      if (d1) {
        const d0Time = xAccessor(d0).getTime();
        const d1Time = xAccessor(d1).getTime();
        if (x0.getTime() - d0Time > d1Time - x0.getTime()) {
          d = d1;
          finalIndex = index;
        }
      }

      const yPositions: Record<string, number> = {};
      for (const line of lines) {
        const value = d[line.dataKey];
        if (typeof value === "number") {
          const axisScale = yScales[normalizeYAxisId(line.yAxisId)] ?? yScale;
          yPositions[line.dataKey] = axisScale(value) ?? 0;
        }
      }

      return {
        point: d,
        index: finalIndex,
        x: xScale(xAccessor(d)) ?? 0,
        yPositions,
      };
    },
    [xScale, yScale, yScales, data, lines, xAccessor, bisectDate]
  );

  const resolveIndexFromX = useCallback(
    (pixelX: number): number => {
      const x0 = xScale.invert(pixelX);
      const index = bisectDate(data, x0, 1);
      const d0 = data[index - 1];
      const d1 = data[index];
      if (!d0) {
        return 0;
      }
      if (d1) {
        const d0Time = xAccessor(d0).getTime();
        const d1Time = xAccessor(d1).getTime();
        if (x0.getTime() - d0Time > d1Time - x0.getTime()) {
          return index;
        }
      }
      return index - 1;
    },
    [xScale, data, xAccessor, bisectDate]
  );

  const commitSelection = useCallback(() => {
    const current = selectionRef.current;
    if (current && current.endIndex - current.startIndex + 1 >= minSelectionPoints) {
      onSelectionCommit?.(current);
    }
    selectionRef.current = null;
    setSelection(null);
  }, [minSelectionPoints, onSelectionCommit]);

  const getChartX = useCallback(
    (
      event: React.MouseEvent<SVGGElement> | React.TouchEvent<SVGGElement>,
      touchIndex = 0
    ): number | null => {
      let point: { x: number; y: number } | null = null;

      if ("touches" in event) {
        const touch = event.touches[touchIndex];
        if (!touch) {
          return null;
        }
        const svg = event.currentTarget.ownerSVGElement;
        if (!svg) {
          return null;
        }
        point = localPoint(svg, touch as unknown as MouseEvent);
      } else {
        point = localPoint(event);
      }

      if (!point) {
        return null;
      }
      return point.x - margin.left;
    },
    [margin.left]
  );

  const handlePointerMove = useCallback(
    (event: React.PointerEvent<SVGGElement>) => {
      if (event.pointerType !== "mouse") {
        return;
      }
      const chartX = getChartX(event);
      if (chartX === null) {
        return;
      }

      if (isDraggingRef.current) {
        // Pointer capture (set in handlePointerDown) keeps delivering move
        // events to this element even once the cursor leaves the plot, in
        // any direction -- clamp to the plot edge so the selection holds
        // there instead of growing without bound, but keep tracking (not
        // committing) so moving back in, or overshooting the other edge,
        // still adjusts the selection live.
        const clampedX = Math.max(0, Math.min(innerWidth, chartX));
        const startX = Math.min(dragStartXRef.current, clampedX);
        const endX = Math.max(dragStartXRef.current, clampedX);
        const next: ChartSelection = {
          startX,
          endX,
          startIndex: resolveIndexFromX(startX),
          endIndex: resolveIndexFromX(endX),
          active: true,
        };
        selectionRef.current = next;
        setSelection(next);
        return;
      }

      lastHoveredXRef.current = chartX;
      const tooltip = resolveTooltipFromX(chartX);
      if (tooltip) {
        scheduleTooltip(tooltip);
      }
    },
    [getChartX, innerWidth, resolveTooltipFromX, resolveIndexFromX, scheduleTooltip]
  );

  const handlePointerLeave = useCallback(
    (event: React.PointerEvent<SVGGElement>) => {
      if (event.pointerType !== "mouse") {
        return;
      }
      if (isDraggingRef.current) {
        // Captured -- handlePointerMove/handlePointerUp keep firing on this
        // element regardless, so leaving mid-drag must not cancel or
        // commit the selection here.
        return;
      }
      lastHoveredXRef.current = null;
      clearTooltip();
      selectionRef.current = null;
      setSelection(null);
    },
    [clearTooltip]
  );

  const handlePointerDown = useCallback(
    (event: React.PointerEvent<SVGGElement>) => {
      if (event.pointerType !== "mouse") {
        return;
      }
      const chartX = getChartX(event);
      if (chartX === null) {
        return;
      }
      // Routes subsequent pointermove/pointerup (and their compatibility
      // mousemove/mouseup) to this element even once the cursor leaves it,
      // so a drag toward either edge keeps tracking instead of stopping.
      event.currentTarget.setPointerCapture(event.pointerId);
      isDraggingRef.current = true;
      dragStartXRef.current = chartX;
      clearTooltip();
      selectionRef.current = null;
      setSelection(null);
    },
    [getChartX, clearTooltip]
  );

  const handlePointerUp = useCallback(
    (event: React.PointerEvent<SVGGElement>) => {
      if (event.pointerType !== "mouse") {
        return;
      }
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
      if (isDraggingRef.current) {
        isDraggingRef.current = false;
        commitSelection();
        return;
      }
      setSelection(null);
    },
    [commitSelection]
  );

  const handleTouchStart = useCallback(
    (event: React.TouchEvent<SVGGElement>) => {
      if (event.touches.length !== 1) {
        return;
      }
      event.preventDefault();
      const chartX = getChartX(event, 0);
      if (chartX === null) {
        return;
      }
      if (isSelectMode) {
        isDraggingRef.current = true;
        dragStartXRef.current = chartX;
        clearTooltip();
        selectionRef.current = null;
        setSelection(null);
        return;
      }
      lastHoveredXRef.current = chartX;
      const tooltip = resolveTooltipFromX(chartX);
      if (tooltip) {
        scheduleTooltip(tooltip);
      }
    },
    [getChartX, isSelectMode, clearTooltip, resolveTooltipFromX, scheduleTooltip]
  );

  const handleTouchMove = useCallback(
    (event: React.TouchEvent<SVGGElement>) => {
      if (event.touches.length !== 1) {
        return;
      }
      event.preventDefault();
      const chartX = getChartX(event, 0);
      if (chartX === null) {
        return;
      }
      if (isSelectMode && isDraggingRef.current) {
        const startX = Math.min(dragStartXRef.current, chartX);
        const endX = Math.max(dragStartXRef.current, chartX);
        const next: ChartSelection = {
          startX,
          endX,
          startIndex: resolveIndexFromX(startX),
          endIndex: resolveIndexFromX(endX),
          active: true,
        };
        selectionRef.current = next;
        setSelection(next);
        return;
      }
      lastHoveredXRef.current = chartX;
      const tooltip = resolveTooltipFromX(chartX);
      if (tooltip) {
        scheduleTooltip(tooltip);
      }
    },
    [getChartX, isSelectMode, resolveIndexFromX, resolveTooltipFromX, scheduleTooltip]
  );

  const handleTouchEnd = useCallback(() => {
    if (isSelectMode && isDraggingRef.current) {
      isDraggingRef.current = false;
      commitSelection();
      return;
    }
    clearTooltip();
    setSelection(null);
  }, [isSelectMode, commitSelection, clearTooltip]);

  const clearSelection = useCallback(() => {
    setSelection(null);
  }, []);

  // Re-anchor tooltip/crosshair when x-scale or visible data changes (e.g. brush zoom commit).
  useEffect(() => {
    if (!canInteract || lastHoveredXRef.current === null) {
      return;
    }
    const tooltip = resolveTooltipFromX(lastHoveredXRef.current);
    if (tooltip) {
      scheduleTooltip(tooltip, `${tooltip.index}:${Math.round(tooltip.x)}`);
      return;
    }
    clearTooltip();
  }, [canInteract, clearTooltip, resolveTooltipFromX, scheduleTooltip]);

  const interactionHandlers = canInteract
    ? {
        onPointerMove: handlePointerMove,
        onPointerLeave: handlePointerLeave,
        onPointerDown: handlePointerDown,
        onPointerUp: handlePointerUp,
        onTouchStart: handleTouchStart,
        onTouchMove: handleTouchMove,
        onTouchEnd: handleTouchEnd,
      }
    : {};

  const interactionStyle: React.CSSProperties = {
    cursor: canInteract ? "crosshair" : "default",
    touchAction: "none",
  };

  return {
    tooltipData,
    setTooltipData,
    clearTooltip,
    selection,
    clearSelection,
    interactionHandlers,
    interactionStyle,
  };
}
