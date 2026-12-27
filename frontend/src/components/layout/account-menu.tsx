import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { User } from 'lucide-react';
import { api, LIVE_REFETCH_MS } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { truncateId, timeAgo } from '@/lib/format';
import { NOTIFICATION_ICONS, DefaultNotificationIcon } from '@/lib/notifications';
import { LoginModal } from '@/components/panels/login-modal';
import { ProCheckoutModal } from '@/components/panels/pro-checkout-modal';
import { PRO_PLAN_LABELS, formatElix, useProPlans, type ProPlan } from '@/lib/pro';
import { useActiveMode } from '@/lib/use-active-mode';
import type { Notification } from '@/types/api';

// Mirrors auth.py's ADMIN_SESSION_PLAYFAB_ID -- the sentinel playFabId the
// admin-login bypass stores on its session row (there's no real game account
// behind it). Hardcoded here rather than imported since the frontend has no
// access to auth.py; keep in sync if that sentinel ever changes.
const ADMIN_SESSION_PLAYFAB_ID = '__admin__';

/** The header's account icon -- a bare icon with no circle/fill of its own
 * (matching the plain-icon convention the header's old standalone Settings
 * link used, since that link was removed as redundant with this
 * component's own dropdown Settings entry and this is now the sole
 * control in that corner -- two solid `.glass` chips side by side read as
 * more buttons than the corner needed). Signed-in state (owner or not --
 * identical either way) still gets a mode-accent tint on the icon itself;
 * owner status only ever appears inside the dropdown, never on the icon. */
export function AccountMenu() {
  const { isLoggedIn, isOwner, isPro, proExpiresAt, playFabId, refresh, viewingAsDemo, canDemoView } = useAuth();
  const queryClient = useQueryClient();
  const { data: notifData } = useQuery({
    queryKey: ['notifications', playFabId],
    queryFn: api.listNotifications,
    enabled: isLoggedIn,
    refetchInterval: LIVE_REFETCH_MS,
  });
  const notifications: Notification[] = notifData?.items ?? [];
  const unreadCount = notifData?.unread_count ?? 0;

  async function handleNotificationClick(n: Notification) {
    if (!n.read_at) {
      await api.markNotificationRead(n.id);
      queryClient.invalidateQueries({ queryKey: ['notifications'] });
    }
  }

  async function handleMarkAllRead() {
    await api.markAllNotificationsRead();
    queryClient.invalidateQueries({ queryKey: ['notifications'] });
  }
  const [proPlan, setProPlan] = useState<ProPlan | null>(null);
  // Was only checking onStocksPath (ember) vs. a green fallback --
  // Gems/Admin/Secret all fell through to green too (issue #297).
  // Mode-aware via accentVar now, same fix as login-modal.tsx. `useActiveMode`
  // (not plain `getActiveMode(pathname)`) so this also resolves correctly on
  // `/settings` itself instead of always reading as Obsidian/green there.
  const activeMode = useActiveMode();
  const accentVar = activeMode.accentVar;
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const { data: proPlans } = useProPlans(isLoggedIn && dropdownOpen);
  const [loginOpen, setLoginOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  function closeDropdown() {
    // #125: if focus is inside the panel, hand it back to the trigger
    // before the panel unmounts (Escape, Sign out, Settings, View all) --
    // otherwise it drops to <body>. Focus elsewhere (an outside click
    // landing on another control) is left alone.
    if (panelRef.current?.contains(document.activeElement)) triggerRef.current?.focus();
    setDropdownOpen(false);
    setCopied(false);
  }

  async function handleLogout() {
    await api.authLogout();
    refresh();
    closeDropdown();
  }

  async function handleEnterDemo() {
    await api.enterDemoView();
    window.location.assign('/');
  }
  async function handleExitDemo() {
    await api.exitDemoView();
    window.location.assign('/');
  }

  async function handleCopy() {
    if (!playFabId) return;
    try {
      // navigator.clipboard is undefined off HTTPS and rejects on a denied
      // permission; the ID stays visible to copy by hand either way.
      await navigator.clipboard.writeText(playFabId);
    } catch {
      return;
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  // Click-outside + Escape close the dropdown -- the same plain-listener
  // pattern entity-search.tsx already uses for its own results dropdown,
  // copied rather than extracted into a shared hook (that file doesn't
  // currently export one, and this design doesn't require refactoring it
  // to add one).
  useEffect(() => {
    if (!dropdownOpen) return;
    // Disclosure pattern (mixed content, not an ARIA menu): move focus into
    // the panel on open; closeDropdown() hands it back to the trigger.
    panelRef.current?.focus();
    function onPointerDown(e: PointerEvent) {
      if (!containerRef.current?.contains(e.target as Node)) closeDropdown();
    }
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') closeDropdown();
    }
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [dropdownOpen]);

  function handleIconClick() {
    if (isLoggedIn) {
      setDropdownOpen((v) => !v);
    } else {
      setLoginOpen(true);
    }
  }

  return (
    <div className="relative" ref={containerRef}>
      <button
        aria-controls={isLoggedIn ? 'account-menu-panel' : undefined}
        aria-expanded={isLoggedIn ? dropdownOpen : undefined}
        aria-label={
          isLoggedIn
            ? `Account menu${unreadCount > 0 ? ` · ${unreadCount} unread` : ''}`
            : 'Sign in'
        }
        className={`flex h-9 w-9 shrink-0 flex-col items-center justify-center leading-none ${
          isLoggedIn ? '' : 'text-muted-foreground hover:text-foreground'
        }`}
        style={isLoggedIn ? { color: `hsl(var(${accentVar}) / 0.8)` } : undefined}
        onClick={handleIconClick}
        onMouseEnter={(e) => { if (isLoggedIn) e.currentTarget.style.color = `hsl(var(${accentVar}))`; }}
        onMouseLeave={(e) => { if (isLoggedIn) e.currentTarget.style.color = `hsl(var(${accentVar}) / 0.8)`; }}
        ref={triggerRef}
        type="button"
      >
        <span className="relative">
          <User aria-hidden className="h-4 w-4" />
          {isLoggedIn && unreadCount > 0 && (
            <span
              aria-hidden
              className="absolute -right-1.5 -top-1.5 text-[9px] font-bold leading-none text-primary"
              style={{
                // A dark outline hugging the digit's own shape (not a circle)
                // keeps the icon's lines from crossing it, then the green
                // glow bleeds outward past that outline onto the icon.
                textShadow: [
                  '-1px -1px 0 hsl(var(--background))',
                  '1px -1px 0 hsl(var(--background))',
                  '-1px 1px 0 hsl(var(--background))',
                  '1px 1px 0 hsl(var(--background))',
                  '0 -1px 0 hsl(var(--background))',
                  '0 1px 0 hsl(var(--background))',
                  '-1px 0 0 hsl(var(--background))',
                  '1px 0 0 hsl(var(--background))',
                  '0 0 3px hsl(var(--primary) / 0.9)',
                  '0 0 6px hsl(var(--primary) / 0.6)',
                ].join(', '),
              }}
            >
              {unreadCount > 9 ? '9+' : unreadCount}
            </span>
          )}
        </span>
        {isLoggedIn && isPro && (
          <span className="mt-0.5 text-[8px] font-bold tracking-wider">PRO</span>
        )}
      </button>

      {dropdownOpen && (
        <div
          // `right-0` (grows leftward), not `left-0` -- this button sits in
          // the header's far-right corner, so anchoring the dropdown's own
          // left edge there let its 256px width run straight off the right
          // side of the viewport (confirmed live: "opens off page").
          aria-label="Account"
          className="glass glass-popover absolute right-0 top-[calc(100%+8px)] z-20 w-64 rounded-2xl p-3 outline-none sm:w-80"
          id="account-menu-panel"
          ref={panelRef}
          role="region"
          tabIndex={-1}
          // Matches entity-search.tsx's results dropdown -- `.glass-popover`
          // alone has no backdrop-filter (that only comes paired with
          // `.glass`) and its own 0.35 alpha read as unblurred page content
          // showing straight through, not a real glass panel.
          style={{ backgroundColor: 'hsl(var(--obsidian-800) / 0.96)' }}
        >
          <div className="mb-2 text-[13px] font-semibold text-foreground">
            {viewingAsDemo ? (
              <>
                Signed in · <span className="text-primary">Demo</span>
              </>
            ) : isOwner ? (
              <>
                Signed in · <span className="text-primary">Owner</span>
              </>
            ) : (
              'Signed in'
            )}
          </div>
          {notifications.length > 0 && (
            <div className="mb-2 rounded-xl bg-obsidian-700/60 px-2.5 py-2">
              <div className="mb-1 flex items-center justify-between">
                <span className="text-[11px] font-semibold text-muted-foreground">Notifications</span>
                {unreadCount > 0 && (
                  <button
                    className="text-[10.5px] text-muted-foreground hover:text-foreground"
                    onClick={handleMarkAllRead}
                    type="button"
                  >
                    Mark all read
                  </button>
                )}
              </div>
              <div className="flex flex-col gap-1.5">
                {notifications.slice(0, 5).map((n) => {
                  const Icon = NOTIFICATION_ICONS[n.type] ?? DefaultNotificationIcon;
                  return (
                    <button
                      key={n.id}
                      className="flex items-start gap-2 rounded-lg px-1.5 py-1 text-left hover:bg-obsidian-600/60"
                      onClick={() => handleNotificationClick(n)}
                      type="button"
                    >
                      <Icon
                        aria-hidden
                        className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${n.read_at ? 'text-muted-foreground' : 'text-primary'}`}
                      />
                      <span className="flex-1 text-[12px] text-foreground">
                        {n.message}
                        <span className="ml-1.5 text-[10.5px] text-muted-foreground">{timeAgo(n.created_at)}</span>
                      </span>
                    </button>
                  );
                })}
              </div>
              <Link
                className="mt-1.5 block text-[10.5px] text-muted-foreground hover:text-foreground"
                onClick={closeDropdown}
                to="/notifications"
              >
                View all
              </Link>
            </div>
          )}
          {playFabId && playFabId === ADMIN_SESSION_PLAYFAB_ID && (
            <div className="mb-2 rounded-xl bg-obsidian-700/60 px-2.5 py-2 font-mono text-[12px] text-muted-foreground">
              Admin session
            </div>
          )}
          {playFabId && playFabId !== ADMIN_SESSION_PLAYFAB_ID && (
            <div className="mb-2 flex items-center justify-between gap-2 rounded-xl bg-obsidian-700/60 px-2.5 py-2 font-mono text-[12px] text-muted-foreground">
              <span className="truncate" title={playFabId}>
                {truncateId(playFabId)}
              </span>
              <button
                aria-label="Copy player ID"
                className="shrink-0 text-muted-foreground hover:text-foreground"
                onClick={handleCopy}
                type="button"
              >
                {copied ? 'Copied' : 'Copy'}
              </button>
            </div>
          )}
          <div className="mb-2 rounded-xl bg-obsidian-700/60 px-2.5 py-2">
            <div className="mb-1 text-[11px] font-semibold text-muted-foreground">Pro</div>
            {isPro && !proExpiresAt && (
              <p className="text-[12px] text-foreground">
                Included with your {isOwner ? 'owner' : 'admin'} access.
              </p>
            )}
            {isPro && proExpiresAt && (
              <p className="text-[12px] text-foreground">
                Pro until <span className="font-mono">{new Date(proExpiresAt).toLocaleString()}</span>.
              </p>
            )}
            {!isPro && (
              <p className="text-[12px] text-muted-foreground">
                Free tier. Pro adds the full trade feed, full player pages, and CSV export.
              </p>
            )}
            {!isPro || proExpiresAt ? (
              <div className="mt-2 grid gap-1.5">
                {(proPlans?.plans ?? []).map((p) => (
                  <button
                    key={p.plan}
                    className="glass glass-hover rounded-lg px-2 py-1.5 text-left"
                    onClick={() => setProPlan(p.plan)}
                    type="button"
                  >
                    <div className="font-display text-[12px] font-semibold text-foreground">
                      {isPro ? 'Extend ' : ''}
                      {PRO_PLAN_LABELS[p.plan]}
                    </div>
                    <div className="font-mono text-[10.5px] text-muted-foreground">{formatElix(p.elix)} ELIX</div>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
          <Link
            className="mb-2 block rounded-xl bg-obsidian-700/60 px-2.5 py-2 text-[12.5px] font-semibold text-muted-foreground hover:text-foreground"
            onClick={closeDropdown}
            to={`/settings?from=${activeMode.key}`}
          >
            Settings
          </Link>
          {canDemoView && !viewingAsDemo && (
            <button
              className="mb-2 block w-full rounded-xl bg-obsidian-700/60 px-2.5 py-2 text-left text-[12.5px] font-semibold text-muted-foreground hover:text-foreground"
              onClick={handleEnterDemo}
              type="button"
            >
              View site as demo user
            </button>
          )}
          {viewingAsDemo && (
            <button
              className="mb-2 block w-full rounded-xl bg-obsidian-700/60 px-2.5 py-2 text-left text-[12.5px] font-semibold text-muted-foreground hover:text-foreground"
              onClick={handleExitDemo}
              type="button"
            >
              Exit demo view
            </button>
          )}
          {!viewingAsDemo && (
            <>
              <hr className="my-2 border-border" />
              <button
                className="w-full text-left text-[12.5px] font-semibold text-muted-foreground hover:text-foreground"
                onClick={handleLogout}
                type="button"
              >
                Sign out
              </button>
            </>
          )}
        </div>
      )}

      <LoginModal
        open={loginOpen}
        onClose={() => setLoginOpen(false)}
        onLoggedIn={() => {
          refresh();
          setLoginOpen(false);
        }}
      />
      <ProCheckoutModal onClose={() => setProPlan(null)} plan={proPlan} />
    </div>
  );
}
