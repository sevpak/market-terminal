import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '@/lib/api';
import { useAuth } from '@/lib/use-auth';
import { PRO_PLAN_LABELS, formatElix, type ProPlan } from '@/lib/pro';

type Phase = 'starting' | 'waiting' | 'confirmed' | 'expired' | 'error';

const POLL_INTERVAL_MS = 2000;

/** Mirrors LoginModal's in-game buy-in flow (components/panels/login-modal.tsx):
 * show a QR code plus a same-device deep link for an ELIX payment the player
 * approves in the game app, then poll until it resolves. Simpler than login --
 * no admin/display-name branches, just pick plan -> start -> QR -> poll ->
 * confirmed/expired/error. On `confirmed` it calls useAuth().refresh() so the
 * app re-fetches /api/auth/me and the now-unlocked mode becomes visible. */
export function ProCheckoutModal({ plan, onClose }: { plan: ProPlan | null; onClose: () => void }) {
  const { refresh, viewingAsDemo } = useAuth();
  const [phase, setPhase] = useState<Phase>('starting');
  const [qrSvgDataUri, setQrSvgDataUri] = useState<string | null>(null);
  const [deepLink, setDeepLink] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<string | null>(null);
  // The ELIX amount is quoted server-side at checkout start (cash-anchored,
  // live rate), so it is only known once api.proCheckout resolves.
  const [amountElix, setAmountElix] = useState<number | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const invocationRef = useRef(0);
  // useAuth().refresh is a fresh closure every render; keep it in a ref so the
  // start-checkout effect can depend on `plan` alone (mirrors login-modal's
  // [open]-only effect) instead of restarting the checkout on every render.
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;

  function stopPolling() {
    if (pollRef.current !== null) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }

  useEffect(() => {
    if (plan == null) return;

    // Owner "demo view": skip the QR / deep-link / poll flow entirely and
    // fake-pay in one call. Returns before touching invocationRef/polling.
    if (viewingAsDemo) {
      setPhase('starting');
      (async () => {
        try {
          const status = await api.proCheckoutDemo(plan);
          if (status.status === 'confirmed') {
            setExpiresAt(status.expires_at);
            setPhase('confirmed');
            refreshRef.current();
          } else {
            setPhase('error');
          }
        } catch {
          setPhase('error');
        }
      })();
      return;
    }

    const myInvocation = ++invocationRef.current;
    stopPolling(); // clear any still-running interval from a previous plan
    setPhase('starting');
    setQrSvgDataUri(null);
    setDeepLink(null);
    setExpiresAt(null);
    setAmountElix(null);

    (async () => {
      try {
        const result = await api.proCheckout(plan);
        if (invocationRef.current !== myInvocation) return; // superseded while awaiting

        setAmountElix(result.amount_elix);
        setQrSvgDataUri(result.qr_svg_data_uri);
        setDeepLink(result.deep_link);
        setPhase('waiting');

        pollRef.current = setInterval(async () => {
          if (invocationRef.current !== myInvocation) {
            stopPolling();
            return;
          }
          try {
            const status = await api.proCheckoutStatus(result.request_id);
            if (invocationRef.current !== myInvocation) return;
            if (status.status === 'confirmed') {
              stopPolling();
              setExpiresAt(status.expires_at);
              setPhase('confirmed');
              refreshRef.current();
            } else if (status.status === 'expired') {
              stopPolling();
              setPhase('expired');
            }
            // 'pending' -> keep polling
          } catch {
            if (invocationRef.current !== myInvocation) return;
            stopPolling();
            setPhase('error');
          }
        }, POLL_INTERVAL_MS);
      } catch {
        if (invocationRef.current === myInvocation) setPhase('error');
      }
    })();

    return () => {
      invocationRef.current++; // supersede any in-flight start/poll
      stopPolling();
    };
  }, [plan, viewingAsDemo]);

  if (plan == null) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div
        aria-label="Pro checkout"
        aria-modal="true"
        className="glass glass-popover w-full max-w-sm rounded-3xl p-6 text-center sm:p-7"
        role="dialog"
        style={{ backgroundColor: 'hsl(var(--obsidian-800) / 0.96)' }}
      >
        <h2 className="mb-2 font-display text-[16px] font-semibold text-foreground">
          Pro: {PRO_PLAN_LABELS[plan]}
        </h2>

        {phase === 'starting' && (
          <p className="text-[13px] text-muted-foreground">
            {viewingAsDemo
              ? 'Completing demo purchase…'
              : 'Preparing your ELIX payment…'}
          </p>
        )}

        {phase === 'waiting' && (
          <div className="space-y-3">
            <p className="text-[13px] text-muted-foreground">
              Send <span className="text-foreground">{formatElix(amountElix ?? 0)} ELIX</span> in the game
              app to activate Pro.
            </p>
            {qrSvgDataUri && (
              <img
                alt="Payment QR code"
                className="mx-auto h-48 w-48 rounded-xl bg-white p-2"
                src={qrSvgDataUri}
              />
            )}
            {deepLink && (
              <a
                className="mx-auto block w-fit rounded-[10px] border border-border px-5 py-2 text-[13px] font-semibold text-primary no-underline"
                href={deepLink}
              >
                Open in the game app
              </a>
            )}
            <p className="font-mono text-[12px] text-muted-foreground">Waiting for payment…</p>
          </div>
        )}

        {phase === 'confirmed' && (
          <p className="text-[13px] text-foreground">
            Pro is active{expiresAt ? ` until ${new Date(expiresAt).toLocaleDateString()}` : ''}. You
            can close this.
          </p>
        )}
        {phase === 'expired' && (
          <p className="text-[13px] text-muted-foreground">
            That payment request expired. Close and try again.
          </p>
        )}
        {phase === 'error' && (
          <p className="text-[13px] text-muted-foreground">
            Something went wrong. Close and try again.
          </p>
        )}

        <button
          className="mt-5 block w-full rounded-[10px] bg-secondary px-4 py-2 font-mono text-[12px] uppercase tracking-wider text-foreground"
          onClick={onClose}
          type="button"
        >
          {phase === 'confirmed' ? 'Done' : 'Close'}
        </button>
      </div>
    </div>,
    document.body,
  );
}
