import { act, createElement } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it } from 'vitest';
import { useSortableRows } from './use-sortable-rows';

type Row = { name: string; score: number | null };
const ROWS: Row[] = [
  { name: 'b', score: 2 },
  { name: 'a', score: null },
  { name: 'c', score: 3 },
];

function renderHook(initialCol: 'name' | 'score' | null) {
  const result: { current: ReturnType<typeof useSortableRows<Row>> | null } = { current: null };
  function Probe() {
    result.current = useSortableRows<Row>(ROWS, initialCol, { firstDir: 'desc' });
    return null;
  }
  const root = createRoot(document.createElement('div'));
  act(() => root.render(createElement(Probe)));
  return result as { current: ReturnType<typeof useSortableRows<Row>> };
}

describe('useSortableRows', () => {
  it('keeps server order until a header is clicked, then sorts with nulls last both ways', () => {
    const hook = renderHook(null);
    expect(hook.current.sorted.map((r) => r.name)).toEqual(['b', 'a', 'c']);

    act(() => hook.current.toggleSort('score'));
    expect(hook.current.sorted.map((r) => r.name)).toEqual(['c', 'b', 'a']);

    act(() => hook.current.toggleSort('score'));
    expect(hook.current.sorted.map((r) => r.name)).toEqual(['b', 'c', 'a']);
  });
});
