import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Lock } from 'lucide-react';

/** Wraps content that a non-Pro viewer only gets a teaser of: the children
 * render blurred and inert behind a centered "Pro required" CTA linking to
 * /upgrade. The real data is expected to be withheld server-side -- this is
 * visual polish over an already-empty payload, not the security boundary. */
export function ProLock({ children, label = 'Pro required' }: { children: ReactNode; label?: string }) {
  return (
    <div className="relative">
      <div aria-hidden className="pointer-events-none select-none blur-[6px] saturate-[0.6] opacity-70">
        {children}
      </div>
      <div className="absolute inset-0 flex items-start justify-center pt-16">
        <Link
          className="glass glass-hover flex items-center gap-2 rounded-[10px] px-5 py-2.5 font-mono text-[11px] uppercase tracking-[0.1em] text-foreground transition-transform duration-300 ease-instrument hover:-translate-y-0.5"
          to="/upgrade"
        >
          <Lock aria-hidden className="h-3.5 w-3.5" />
          {label}
        </Link>
      </div>
    </div>
  );
}
