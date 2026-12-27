import { Link } from 'react-router-dom';
import type { ReactNode } from 'react';

// Literal, non-interpolated class strings -- Tailwind's content scanner
// needs each hover:text-*-500 to appear verbatim in source, a
// `hover:text-${accent}-500` template would silently generate no CSS
// (see docs/frontend-design-notes.md's "arbitrary-value class can silently generate no CSS"
// note). `palette` (the site-wide default, Obsidian/crypto mode's own
// accent) preserves every existing call site's behavior unchanged.
const HOVER_CLASS: Record<'palette' | 'ember' | 'azure' | 'violet', string> = {
  palette: 'hover:text-primary',
  ember: 'hover:text-ember-500',
  azure: 'hover:text-azure-500',
  violet: 'hover:text-violet-500',
};

export function EntityLink({
  to,
  children,
  accent = 'palette',
}: {
  to: string;
  children: ReactNode;
  accent?: 'palette' | 'ember' | 'azure' | 'violet';
}) {
  return (
    <Link to={to} className={`entity-link text-inherit no-underline ${HOVER_CLASS[accent]}`}>
      {children}
    </Link>
  );
}
