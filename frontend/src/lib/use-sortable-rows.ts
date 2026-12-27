import { useState } from 'react';

/** Nulls always sort last, regardless of direction -- same rule for every
 * column, so toggling direction never reshuffles which rows are missing
 * data. */
function compareValues(a: string | number | null, b: string | number | null): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  if (typeof a === 'string' && typeof b === 'string') return a.localeCompare(b);
  return (a as number) - (b as number);
}

type SortValue = string | number | null;

/** Shared click-to-sort state + comparator for small in-memory tables
 * (Dashboard's All Tracked Tokens, /admin/tracking, the Obsidian
 * Structure/Health/Traders boards) -- extracted so the
 * sort/aria-sort/arrow-indicator logic isn't copy-pasted across callers.
 *
 * `initialCol: null` keeps rows in the order they arrived until a header is
 * clicked -- for lists the server already ranks (a pre-ranked list fed
 * through an initial ascending sort would otherwise flip on first render).
 * `getValue` maps a column to a sortable value for rows whose cells aren't
 * flat fields (nested objects, booleans). `firstDir` is the direction a
 * column gets on its first click. */
export function useSortableRows<T, C extends string = Extract<keyof T, string>>(
  rows: T[],
  initialCol: NoInfer<C> | null,
  {
    getValue = (row, col) => (row as Record<string, SortValue>)[col],
    firstDir = 'asc',
  }: { getValue?: (row: T, col: C) => SortValue; firstDir?: 'asc' | 'desc' } = {},
) {
  const [sort, setSort] = useState<{ col: C | null; dir: 'asc' | 'desc' }>({ col: initialCol, dir: 'asc' });

  function toggleSort(col: C) {
    setSort((s) => (s.col === col ? { col, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { col, dir: firstDir }));
  }

  const sortCol = sort.col;
  const sorted = sortCol === null
    ? rows
    : [...rows].sort((a, b) => {
      const va = getValue(a, sortCol);
      const vb = getValue(b, sortCol);
      // Nulls stay last in both directions, so only flip non-null comparisons.
      if (va === null || vb === null) return compareValues(va, vb);
      const cmp = compareValues(va, vb);
      return sort.dir === 'asc' ? cmp : -cmp;
    });

  return { sorted, sort, toggleSort };
}
