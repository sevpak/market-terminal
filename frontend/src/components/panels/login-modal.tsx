import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { useLocation } from 'react-router-dom';
import { AnimatePresence, motion, useReducedMotion } from 'motion/react';
import { ShimmeringText } from '@/components/shimmering-text';
import { api, type ApiError } from '@/lib/api';
import { useSetDisplayName } from '@/lib/use-set-display-name';
import { getActiveMode } from '@/lib/modes';

interface LoginModalProps {
  open: boolean;
  onClose: () => void;
  onLoggedIn: () => void;
}

type Phase = 'starting' | 'waiting' | 'confirmed' | 'denied' | 'expired' | 'error' | 'needs-name';

const POLL_INTERVAL_MS = 2000;

/** Turn a thrown ApiError's status/body into a message that distinguishes
 * a rate limit from a genuine server error, rather than the generic
 * "Something went wrong" both used to collapse into (see issue #138). */
function describeLoginError(e: unknown): string {
  const err = e as Partial<ApiError>;
  if (err?.status === 429) return 'Too many attempts. Try again shortly.';
  const body = err?.body as { error?: string } | undefined;
  if (body?.error === 'upstream_unavailable') return 'The game server is unavailable right now. Try again shortly.';
  return 'Something went wrong.';
}

/** Mirrors the game's own "Link your account" flow: show a QR code (and
 * a same-device deep-link fallback) for a 0.0001 ELIX buy-in the player
 * approves in the game app, then poll until it resolves. See
 * the internal design notes. */
export function LoginModal({ open, onClose, onLoggedIn }: LoginModalProps) {
  // The QR/deep-link glow below tracks whichever LogoSwitcher mode is
  // currently active (issue #297) rather than being hardcoded to Obsidian's
  // green -- same accentVar pattern logo-switcher.tsx uses.
  const accentVar = getActiveMode(useLocation().pathname).accentVar;
  const [phase, setPhase] = useState<Phase>('starting');
  const [errorDetail, setErrorDetail] = useState<string | null>(null);
  const [qrSvgDataUri, setQrSvgDataUri] = useState<string | null>(null);
  const [deepLink, setDeepLink] = useState<string | null>(null);
  const [showAdminInput, setShowAdminInput] = useState(false);
  const [adminCode, setAdminCode] = useState('');
  const [adminPassword, setAdminPassword] = useState('');
  const [adminError, setAdminError] = useState<string | null>(null);
  const [adminSubmitting, setAdminSubmitting] = useState(false);
  const [nameInput, setNameInput] = useState('');
  const { save: saveName, saving: savingName, error: nameError, clearError: clearNameError } = useSetDisplayName(() => {
    onLoggedIn();
  });
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const invocationRef = useRef(0);
  const expiresAtRef = useRef<string | null>(null);
  const reducedMotion = useReducedMotion();
  const cardRef = useRef<HTMLDivElement>(null);
  const previouslyFocusedRef = useRef<HTMLElement | null>(null);

  function stopPolling() {
    if (pollRef.current !== null) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }

  // Shared by both login paths (in-game buy-in confirm and admin TOTP) --
  // neither is done yet if the session has no display name saved: issue
  // #196 requires picking one before the login flow can be considered
  // complete, not just authenticated. `api.authMe()` is the only response
  // shape that carries `display_name` (neither LoginStatusResponse nor
  // AdminLoginResponse do), so it's fetched fresh here rather than reused
  // from either.
  async function finishLogin() {
    const me = await api.authMe();
    if (!me.display_name) {
      setPhase('needs-name');
    } else {
      onLoggedIn();
    }
  }

  async function beginLogin() {
    const myInvocation = ++invocationRef.current;
    stopPolling(); // clear any still-running interval from a previous attempt (e.g. double-clicked "Try again")
    expiresAtRef.current = null;
    setPhase('starting');
    setQrSvgDataUri(null);
    setDeepLink(null);
    setErrorDetail(null);
    try {
      const result = await api.authLoginStart();
      if (invocationRef.current !== myInvocation) return; // superseded (closed or retried) while awaiting

      setQrSvgDataUri(result.qr_svg_data_uri);
      setDeepLink(result.deep_link);
      expiresAtRef.current = result.expires_at;
      setPhase('waiting');

      pollRef.current = setInterval(async () => {
        if (invocationRef.current !== myInvocation) {
          stopPolling();
          return;
        }
        if (expiresAtRef.current && Date.now() > new Date(expiresAtRef.current).getTime()) {
          stopPolling();
          setPhase('expired');
          return;
        }
        try {
          const status = await api.authLoginStatus();
          if (invocationRef.current !== myInvocation) return;
          if (status.status === 'confirmed') {
            stopPolling();
            setPhase('confirmed');
            await finishLogin();
          } else if (status.status === 'pending') {
            // keep polling -- this is the only non-terminal case
          } else if (status.status === 'denied' || status.status === 'expired') {
            stopPolling();
            setPhase(status.status);
          } else {
            // unrecognized value (e.g. no_pending_login, or anything future) -- terminal, not a reason to poll forever
            stopPolling();
            setPhase('error');
          }
        } catch (e) {
          if (invocationRef.current !== myInvocation) return;
          stopPolling();
          setErrorDetail(describeLoginError(e));
          setPhase('error');
        }
      }, POLL_INTERVAL_MS);
    } catch (e) {
      if (invocationRef.current !== myInvocation) return;
      setErrorDetail(describeLoginError(e));
      setPhase('error');
    }
  }

  async function submitAdminCode() {
    setAdminSubmitting(true);
    setAdminError(null);
    try {
      await api.authAdminLogin(adminPassword, adminCode);
      await finishLogin();
    } catch (e) {
      const status = (e as Partial<ApiError>)?.status;
      setAdminError(status === 401 || status === 400 ? 'Invalid password or code' : describeLoginError(e));
      setAdminCode('');
      setAdminPassword('');
    } finally {
      setAdminSubmitting(false);
    }
  }

  useEffect(() => {
    if (open) {
      beginLogin();
    } else {
      invocationRef.current++; // supersede any in-flight beginLogin from a previous open
      stopPolling();
      setShowAdminInput(false);
      setAdminCode('');
      setAdminPassword('');
      setAdminError(null);
    }
    return () => {
      invocationRef.current++;
      stopPolling();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Escape closes the modal -- same plain-listener pattern account-menu.tsx
  // already uses for its own dropdown, active only while open. Not while
  // `needs-name`, though: the session is already authenticated at that
  // point, so closing wouldn't "cancel" anything -- it would just let
  // someone skip the required display-name step (issue #196).
  useEffect(() => {
    if (!open || phase === 'needs-name') return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose();
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [open, onClose, phase]);

  // aria-modal promises focus can't leave the card: cycle Tab/Shift+Tab
  // through the card's own focusables.
  useEffect(() => {
    if (!open) return;
    function onKeyDown(e: KeyboardEvent) {
      const card = cardRef.current;
      if (e.key !== 'Tab' || !card) return;
      const focusables = card.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
      );
      if (focusables.length === 0) {
        e.preventDefault();
        return;
      }
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      if (!card.contains(active) || (e.shiftKey ? active === first || active === card : active === last)) {
        e.preventDefault();
        (e.shiftKey ? last : first).focus();
      }
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [open]);

  // Focus management: move focus into the card when it opens, and back to
  // whatever triggered it (the account icon button) when it closes.
  useEffect(() => {
    if (open) {
      previouslyFocusedRef.current = document.activeElement as HTMLElement | null;
      cardRef.current?.focus();
    } else {
      previouslyFocusedRef.current?.focus();
    }
  }, [open]);

  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div
          animate={{ opacity: 1 }}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
          exit={{ opacity: 0 }}
          initial={reducedMotion ? { opacity: 1 } : { opacity: 0 }}
          onClick={(e) => {
            if (e.target === e.currentTarget && phase !== 'needs-name') onClose();
          }}
          transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
        >
          <motion.div
            animate={{ opacity: 1, scale: 1, y: 0 }}
            aria-label="Link your account"
            aria-modal="true"
            className="glass glass-popover w-full max-w-sm rounded-3xl p-6 text-center sm:p-7"
            exit={{ opacity: 0, scale: 0.96, y: 8 }}
            initial={reducedMotion ? { opacity: 1, scale: 1, y: 0 } : { opacity: 0, scale: 0.96, y: 8 }}
            ref={cardRef}
            role="dialog"
            // `.glass-popover`'s own fill (0.35 alpha) read too see-through for a
            // full modal card, unlike the smaller dropdowns that class is normally
            // used for (confirmed live) -- bump it up here, matching the same
            // 0.96 override entity-search.tsx's results dropdown uses.
            style={{ backgroundColor: 'hsl(var(--obsidian-800) / 0.96)' }}
            tabIndex={-1}
            transition={{ duration: 0.3, ease: [0.16, 1, 0.3, 1] }}
          >
            {phase === 'needs-name' ? (
              <>
                <h2 className="mb-2 font-display text-[16px] font-semibold text-foreground">Pick a display name</h2>
                <p className="mb-5 text-[13px] text-muted-foreground">
                  This is what other players see instead of your player ID. You can change it later, up to once a week.
                </p>
              </>
            ) : (
              <>
                <h2 className="mb-2 font-display text-[16px] font-semibold text-foreground">Link your account</h2>
                <p className="mb-5 text-[13px] text-muted-foreground">
                  Approve in the game to sign in. Nothing is charged. The 0.0001 ELIX ping is refunded the
                  moment you approve.
                </p>
              </>
            )}

            {phase === 'needs-name' && (
              <div>
                <div className="flex items-center gap-1.5">
                  <input
                    autoFocus
                    className="glass min-w-0 flex-1 rounded-[10px] px-4 py-2 text-center font-mono text-base sm:text-[13px] text-foreground outline-none placeholder:text-muted-foreground"
                    maxLength={32}
                    onChange={(e) => {
                      setNameInput(e.target.value);
                      clearNameError();
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && nameInput.trim().length > 0 && !savingName) saveName(nameInput);
                    }}
                    placeholder="Display name"
                    type="text"
                    value={nameInput}
                  />
                </div>
                {nameError && <p className="mt-2 font-mono text-[11px] text-haze-400">{nameError}</p>}
                <button
                  className="mt-3 rounded-[10px] bg-primary px-4 py-1.5 text-[12px] font-semibold text-background transition-opacity hover:opacity-90 disabled:opacity-50"
                  disabled={savingName || nameInput.trim().length === 0}
                  onClick={() => saveName(nameInput)}
                  type="button"
                >
                  {savingName ? 'Saving…' : 'Continue'}
                </button>
              </div>
            )}

            {phase === 'starting' && (
              <ShimmeringText className="font-mono text-[12px] text-muted-foreground" duration={1.1} text="Starting…" />
            )}

            {phase === 'waiting' && qrSvgDataUri && (
              <>
                <img
                  alt="Scan with the game to approve"
                  className="mx-auto mb-4 h-48 w-48 rounded-xl bg-white p-2"
                  src={qrSvgDataUri}
                  style={{ boxShadow: `0 0 0 1.5px hsl(var(${accentVar}) / 0.7), 0 0 22px hsl(var(${accentVar}) / 0.25)` }}
                />
                {deepLink && (
                  <a
                    href={deepLink}
                    // Real `.glass` fill (translucent + blurred), not a
                    // solid dark one, so the glow sits partly behind/under
                    // the pill rather than fully hidden by it -- the glow
                    // itself is a `filter: drop-shadow` (not `.glass`'s own
                    // `box-shadow`, which this would otherwise clobber)
                    // using the same glow recipe as the QR image above and
                    // the header logo's own drop-shadow, both mode-aware
                    // via accentVar (issue #297) rather than hardcoded to
                    // Obsidian's green.
                    className="glass mx-auto mb-4 block w-fit rounded-[10px] px-5 py-2 text-[13px] font-semibold text-primary no-underline transition-[filter]"
                    style={{
                      border: `1px solid hsl(var(${accentVar}) / 0.4)`,
                      filter: `drop-shadow(0 0 16px hsl(var(${accentVar}) / 0.45))`,
                    }}
                    onMouseEnter={(e) => { e.currentTarget.style.filter = `drop-shadow(0 0 22px hsl(var(${accentVar}) / 0.6))`; }}
                    onMouseLeave={(e) => { e.currentTarget.style.filter = `drop-shadow(0 0 16px hsl(var(${accentVar}) / 0.45))`; }}
                  >
                    Open in the game
                  </a>
                )}
                <ShimmeringText className="font-mono text-[12px] text-muted-foreground" duration={1.1} text="Waiting for approval in the game…" />
              </>
            )}

            {phase === 'confirmed' && <p className="font-mono text-[12px] text-primary">Signed in.</p>}
            {phase === 'denied' && <p className="font-mono text-[12px] text-muted-foreground">Request denied.</p>}
            {phase === 'expired' && <p className="font-mono text-[12px] text-muted-foreground">Request expired.</p>}
            {phase === 'error' && (
              <p className="font-mono text-[12px] text-muted-foreground">{errorDetail ?? 'Something went wrong.'}</p>
            )}

            {(phase === 'denied' || phase === 'expired' || phase === 'error') && (
              <button
                onClick={beginLogin}
                className="mt-3 rounded-[10px] border border-border px-4 py-1.5 text-[12px] font-semibold text-foreground"
              >
                Try again
              </button>
            )}

            {phase !== 'needs-name' && !showAdminInput && (
              <button
                onClick={() => setShowAdminInput(true)}
                className="mt-4 block w-full text-[11px] text-muted-foreground/70"
              >
                Admin sign-in
              </button>
            )}

            {phase !== 'needs-name' && showAdminInput && (
              <form
                className="mt-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (adminPassword && adminCode.length === 6 && !adminSubmitting) submitAdminCode();
                }}
              >
                <input
                  autoFocus
                  type="password"
                  autoComplete="current-password"
                  aria-label="Admin password"
                  value={adminPassword}
                  onChange={(e) => setAdminPassword(e.target.value)}
                  placeholder="Password"
                  className="glass w-full rounded-[10px] px-4 py-2 text-center font-mono text-base sm:text-[13px] text-foreground outline-none"
                />
                <input
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  aria-label="6-digit code"
                  maxLength={6}
                  value={adminCode}
                  onChange={(e) => setAdminCode(e.target.value.replace(/\D/g, ''))}
                  placeholder="6-digit code"
                  className="glass mt-2 w-full rounded-[10px] px-4 py-2 text-center font-mono text-base sm:text-[13px] text-foreground outline-none"
                />
                {adminError && <p className="mt-2 font-mono text-[11px] text-muted-foreground">{adminError}</p>}
                <button
                  type="submit"
                  disabled={!adminPassword || adminCode.length !== 6 || adminSubmitting}
                  className="mt-2 rounded-[10px] border border-border px-4 py-1.5 text-[12px] font-semibold text-foreground disabled:opacity-40"
                >
                  {adminSubmitting ? 'Checking…' : 'Sign in'}
                </button>
              </form>
            )}

            {phase !== 'needs-name' && (
              <button onClick={onClose} className="mt-4 block w-full text-[12px] text-muted-foreground">
                Cancel
              </button>
            )}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    document.body
  );
}
