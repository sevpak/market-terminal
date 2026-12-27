import { api } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';

/** Shown only while the owner is viewing the site as the demo user. In-flow
 * (NOT position:fixed -- the header is `relative z-10` and a fixed bar would
 * cover it) as the first child of layout.tsx's `--mode-accent` wrapper, so it
 * inherits the mode accent tint and pushes the header down naturally. */
export function DemoViewBanner() {
  const { viewingAsDemo } = useAuth();
  if (!viewingAsDemo) return null;

  async function exit() {
    await api.exitDemoView();
    window.location.assign('/');
  }

  return (
    <div
      className="flex items-center justify-center gap-3 border-b border-border px-4 py-2 text-[12.5px] font-semibold"
      style={{
        backgroundColor: 'hsl(var(--mode-accent) / 0.14)',
        color: 'hsl(var(--mode-accent))',
      }}
    >
      <span>Viewing site as demo user</span>
      <button
        className="rounded-md border border-border px-2 py-0.5 text-foreground hover:bg-obsidian-700/60"
        onClick={exit}
        type="button"
      >
        Exit
      </button>
    </div>
  );
}
