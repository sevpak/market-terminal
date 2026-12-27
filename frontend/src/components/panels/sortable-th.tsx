/** Shared click-to-sort <th> for the small in-memory tables that use
 * useSortableRows -- Dashboard's All Tracked Tokens and /admin/tracking's
 * Tracked Players/Tracked Coins each hand-rolled this identical
 * aria-sort/onClick/onKeyDown/arrow block (see issue #141). */
export function SortableTh<Col extends string>({
  label,
  col,
  sort,
  toggleSort,
  title,
  className,
}: {
  label: string;
  col: Col;
  sort: { col: Col | null; dir: 'asc' | 'desc' };
  toggleSort: (col: Col) => void;
  title?: string;
  /** Replaces the default sticky/opaque header styling -- for tables whose
   * own `th` styles should apply (e.g. `.panel-table`), keeping only the
   * click/hover affordance. */
  className?: string;
}) {
  const isSorted = sort.col === col;
  const arrow = isSorted ? (sort.dir === 'asc' ? ' ▲' : ' ▼') : '';
  return (
    <th
      aria-sort={isSorted ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'}
      className={
        className !== undefined
          ? `cursor-pointer select-none hover:text-foreground ${className}`
          : 'sticky top-0 z-10 cursor-pointer whitespace-nowrap border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground hover:text-foreground'
      }
      onClick={() => toggleSort(col)}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          toggleSort(col);
        }
      }}
      role="button"
      /* A sticky header has to be opaque -- it occludes rows scrolling under
         it. `bg-card` (9% lightness) was that opaque fill before the redesign, when
         the panel behind it was the same flat --card. The redesign's panels are the
         translucent .glass slab, several stops lighter at the top where this
         header sits, so --card now paints a visibly darker rectangle across
         the panel. --obsidian-700 is the same panel family and lands in the
         slab's own tonal range. */
      style={className !== undefined ? undefined : { background: 'hsl(var(--obsidian-700))' }}
      tabIndex={0}
      title={title}
    >
      {label}
      {arrow}
    </th>
  );
}
