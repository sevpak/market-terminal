import { Link } from 'react-router-dom';
import { useAuth } from '@/lib/use-auth';
import { useActiveMode } from '@/lib/use-active-mode';
import { getVisibleModes } from '@/lib/modes';

/** The mockup's `.logo`: mark + wordmark, nothing else. Mode switching used
 * to live here as a press-and-hold drawer (issues #224/#226); Task 15
 * replaced that gesture wholesale with the header's click-driven `.modes`
 * pill row, so all this has left to do is link home. Clicking it goes to the
 * current mode's dashboard, exactly like a quick tap always did. */
export function LogoSwitcher() {
  const { isAdmin, isOwner, hasStockAccess, hasGemAccess, hasSecretAccess } = useAuth();
  const modes = getVisibleModes(isAdmin, hasSecretAccess, hasStockAccess, hasGemAccess, isOwner);
  const activeMode = useActiveMode(modes);

  return (
    <Link
      aria-label={activeMode.label}
      className="group flex min-w-0 items-center gap-2 justify-self-start text-left text-[12px] font-semibold leading-[1.15] tracking-tight text-muted-foreground no-underline hover:text-foreground sm:text-[13px]"
      draggable={false}
      to={activeMode.dashboardPath}
    >
      {/* "Pulse Tick" mark, restored at the owner's request over the redesign
          FacetMark -- color is mode-aware via activeMode.accentVar. The
          rotate/scale hover here is the app's one sanctioned exception to
          the lift-only hover convention (docs/frontend-design-notes.md); nothing else rotates or
          scales on hover. */}
      <svg
        aria-hidden
        className="h-5 w-5 shrink-0 transition-transform duration-500 ease-instrument group-hover:rotate-90 group-hover:scale-[1.07]"
        viewBox="0 0 72 72"
      >
        <path
          d="M10 49.75 L26 49.75 L34 21.75 L42 60.25 L50 35.75 L58 35.75"
          fill="none"
          stroke={`hsl(var(${activeMode.accentVar}))`}
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth="4"
        />
        <circle cx="58" cy="35.75" fill={`hsl(var(${activeMode.accentVar}))`} r="4" />
      </svg>
      {/* Shown at every width. It used to be `hidden sm:block` so the
          wordmark wouldn't add to the header's content width while the mode
          nav shared its row on narrow screens; since the mobile header moved
          the nav to its own full-width row below this one, row 1 has the
          room and the wordmark fills its otherwise-empty left half. */}
      <span className="block min-w-0 font-display text-[1.15rem] font-semibold tracking-[-0.01em]">Terminal</span>
    </Link>
  );
}
