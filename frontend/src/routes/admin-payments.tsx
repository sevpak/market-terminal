import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { fmt, timeAgo, truncateId } from '@/lib/format';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import type { AdminPayoutRequest, PaymentTransaction } from '@/types/api';

const LIMIT = 50;

const PURPOSE_LABEL: Record<string, string> = {
  login_buyin: 'Login buy-in',
  login_refund: 'Login refund',
  pro_purchase: 'Pro purchase',
  owner_payout: 'Owner send',
  unknown: 'Unknown (recovered)',
};

/** Owner-only -- the app's real-money audit trail. Guards client-side on
 * isOwner in addition to the API's 403, redirecting a granted admin to
 * /admin/tracking (matches admin-logins.tsx). */
export function AdminPayments() {
  useDocumentTitle('Admin · Payments');
  const { isOwner, isAdmin, isLoading } = useAuth();
  const [page, setPage] = useState(1);
  const [direction, setDirection] = useState('');
  const [purpose, setPurpose] = useState('');

  const params = new URLSearchParams({ page: String(page), limit: String(LIMIT) });
  if (direction) params.set('direction', direction);
  if (purpose) params.set('purpose', purpose);

  const txns = useQuery({
    queryKey: ['admin-payments', page, direction, purpose],
    queryFn: () => api.adminPayments(params),
    enabled: isOwner,
  });

  if (isLoading) return null;
  if (!isOwner) return <Navigate replace to={isAdmin ? '/admin/tracking' : '/'} />;

  const total = txns.data?.total ?? 0;
  const lastPage = Math.max(1, Math.ceil(total / LIMIT));

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Payments" />
      <Reveal className="mb-16 sm:mb-20">
        <Panel title="Send">
          <SendForm />
        </Panel>
      </Reveal>
      <Reveal className="mb-16 sm:mb-20">
        <Panel seal={`${total} total`} title="Payment transactions">
          <div className="mb-4 flex flex-wrap gap-2 font-mono text-[11px]">
            <select className="rounded bg-white/5 px-2 py-1" value={direction}
                    onChange={(e) => { setDirection(e.target.value); setPage(1); }}>
              <option value="">All directions</option>
              <option value="in">In</option>
              <option value="out">Out</option>
            </select>
            <select className="rounded bg-white/5 px-2 py-1" value={purpose}
                    onChange={(e) => { setPurpose(e.target.value); setPage(1); }}>
              <option value="">All purposes</option>
              <option value="login_buyin">Login buy-in</option>
              <option value="login_refund">Login refund</option>
              <option value="pro_purchase">Pro purchase</option>
              <option value="owner_payout">Owner send</option>
            </select>
          </div>

          {txns.isError ? (
            <div className="py-5 text-center text-[13px] text-haze-400">Couldn't load payments. Try refreshing.</div>
          ) : txns.isLoading ? (
            <div className="py-5 text-center text-[13px] text-muted-foreground">loading…</div>
          ) : (
            <PaymentsTable rows={txns.data?.rows ?? []} />
          )}

          <div className="mt-4 flex items-center justify-center gap-4">
            <button className="rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground disabled:cursor-default disabled:opacity-40"
                    disabled={page <= 1} onClick={() => setPage((p) => p - 1)} type="button">← Prev</button>
            <span className="font-mono text-xs text-muted-foreground">page {page} of {lastPage}</span>
            <button className="rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground disabled:cursor-default disabled:opacity-40"
                    disabled={page >= lastPage} onClick={() => setPage((p) => p + 1)} type="button">Next →</button>
          </div>
        </Panel>
      </Reveal>
    </div>
  );
}

// ponytail: currencies are the owner's own last-polled holdings; the partner
// API exposes no app-wallet balance endpoint to list from instead.
const OWNER_USERNAME = 'owner';
const OTHER = '__other__';
const CONTROL = 'rounded-lg bg-white/5 px-2 py-1.5';
const BUTTON = 'rounded-lg border border-white/10 bg-secondary px-3 py-1.5 font-mono text-xs text-foreground disabled:cursor-default disabled:opacity-40';

/** Owner-only manual send through the partner app. Two-step: Review fixes
 * the payout (and its idempotency key), Confirm sends it. Retrying after an
 * indeterminate result reuses the same key, so it can't pay twice. Every
 * attempt lands in the Payment transactions ledger below as "Owner send". */
function SendForm() {
  const queryClient = useQueryClient();
  const owner = useQuery({ queryKey: ['player-full', OWNER_USERNAME], queryFn: () => api.playerFull(OWNER_USERNAME) });
  const users = useQuery({ queryKey: ['admin-users'], queryFn: api.adminUsers });
  const [currency, setCurrency] = useState('ELIX');
  const [recipient, setRecipient] = useState('');
  const [otherId, setOtherId] = useState('');
  const [amountText, setAmountText] = useState('');
  const [memo, setMemo] = useState('');
  const [review, setReview] = useState<{ body: AdminPayoutRequest; who: string } | null>(null);
  const [outcome, setOutcome] = useState<{ ok: boolean; text: string } | null>(null);

  const send = useMutation({
    mutationFn: api.adminPayout,
    onSuccess: () => {
      setOutcome({ ok: true, text: `Sent ${describe(review!.body)} to ${review!.who}.` });
      setReview(null);
      setAmountText('');
      setMemo('');
    },
    onError: (err: unknown) => {
      const status = (err as { status?: number } | null)?.status;
      setOutcome({
        ok: false,
        text: status === 502
          ? "No confirmation from the game -- this send may still have gone through. Check the ledger below before retrying; Retry reuses the same key and can't pay twice."
          : status === 503 ? 'Partner API credentials are not configured on the server.'
          : status === 403 ? 'Permission denied. Your session may have expired.'
          : 'Rejected -- check the currency, recipient and amount.',
      });
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['admin-payments'] }),
  });

  const holdings = (owner.data?.holdings ?? []).filter((h) => (h.balance ?? 0) > 0);
  const playfabId = recipient === OTHER ? otherId.trim() : recipient;
  const amount = Number(amountText.replace(/[,_\s]/g, ''));
  const valid = /^[A-Za-z0-9]{1,64}$/.test(playfabId) && Number.isFinite(amount) && amount > 0;

  function startReview() {
    const user = users.data?.find((u) => u.playfab_id === playfabId);
    setOutcome(null);
    setReview({
      who: user?.display_name ? `${user.display_name} (${truncateId(playfabId)})` : playfabId,
      body: {
        kind: currency === 'ELIX' ? 'elix' : 'token',
        ...(currency === 'ELIX' ? {} : { ticker: currency }),
        playfab_id: playfabId,
        amount,
        idempotency_key: crypto.randomUUID(),
        ...(memo.trim() ? { memo: memo.trim() } : {}),
      },
    });
  }

  if (review) {
    return (
      <div className="flex flex-col gap-4 text-[13px]">
        <p>Send <span className="font-mono">{describe(review.body)}</span> to <span className="font-mono">{review.who}</span>
          {review.body.memo ? <> -- memo "{review.body.memo}"</> : null}? This pays immediately from the partner app account and cannot be undone.</p>
        {outcome && !outcome.ok ? <p className="text-haze-400">{outcome.text}</p> : null}
        <div className="flex gap-3">
          <button className={BUTTON} disabled={send.isPending} onClick={() => send.mutate(review.body)} type="button">
            {send.isPending ? 'Sending…' : outcome ? 'Retry' : 'Confirm send'}
          </button>
          <button className={BUTTON} disabled={send.isPending} onClick={() => { setReview(null); setOutcome(null); }} type="button">Cancel</button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4 text-[13px]">
      <div className="flex flex-wrap gap-3 font-mono text-[12px]">
        <select aria-label="Currency" className={CONTROL} value={currency} onChange={(e) => setCurrency(e.target.value)}>
          <option value="ELIX">ELIX</option>
          {holdings.map((h) => (
            <option key={h.ticker} value={h.ticker}>{h.ticker} ({fmt(h.balance ?? 0, 2)} held)</option>
          ))}
        </select>
        <select aria-label="Recipient" className={CONTROL} value={recipient} onChange={(e) => setRecipient(e.target.value)}>
          <option value="">Choose recipient…</option>
          {(users.data ?? []).map((u) => (
            <option key={u.playfab_id} value={u.playfab_id}>{u.display_name ?? u.playfab_id} ({truncateId(u.playfab_id)})</option>
          ))}
          <option value={OTHER}>Other PlayFab ID…</option>
        </select>
        {recipient === OTHER ? (
          <input aria-label="Recipient PlayFab ID" className={CONTROL} onChange={(e) => setOtherId(e.target.value)}
                 placeholder="PlayFab ID" value={otherId} />
        ) : null}
        <input aria-label="Amount" className={`${CONTROL} w-40`} inputMode="decimal" onChange={(e) => setAmountText(e.target.value)}
               placeholder="Amount" value={amountText} />
        <input aria-label="Memo" className={`${CONTROL} min-w-0 flex-1`} maxLength={200} onChange={(e) => setMemo(e.target.value)}
               placeholder="Memo (optional, kept in the ledger)" value={memo} />
      </div>
      {outcome ? <p className={outcome.ok ? 'text-palette-500' : 'text-haze-400'}>{outcome.text}</p> : null}
      <div>
        <button className={BUTTON} disabled={!valid} onClick={startReview} type="button">Review send</button>
      </div>
    </div>
  );
}

function describe(b: AdminPayoutRequest) {
  return `${b.amount.toLocaleString('en-US', { maximumFractionDigits: 8 })} ${b.ticker ?? 'ELIX'}`;
}

function PaymentsTable({ rows }: { rows: PaymentTransaction[] }) {
  if (!rows.length) {
    return <div className="py-5 text-center text-[13px] text-muted-foreground">no payments recorded yet</div>;
  }
  return (
    <div className="max-h-[560px] overflow-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr>
            {['When', 'Dir', 'Purpose', 'Amount', 'Party', 'Status', 'Ref'].map((h) => (
              <th key={h} className="border-b border-white/10 pb-2 pr-2 text-left text-[10.5px] font-medium uppercase tracking-wider text-muted-foreground">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]" title={r.created_at}>{timeAgo(r.created_at)}</td>
              <td className={`border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px] ${r.direction === 'in' ? 'text-palette-500' : 'text-haze-400'}`}>
                {r.direction === 'in' ? '↓ in' : '↑ out'}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 text-[12.5px]">{PURPOSE_LABEL[r.purpose] ?? r.purpose}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12.5px]">{fmt(r.amount, 4)} {r.kind.toUpperCase()}</td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px]">
                {r.display_name ?? (r.playfab_id ? truncateId(r.playfab_id) : '-')}
              </td>
              <td className={`border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] ${
                ['error', 'denied', 'expired', 'review'].includes(r.status) ? 'text-haze-400' : 'text-muted-foreground'}`}>
                {r.status}
              </td>
              <td className="border-b border-white/10 py-2.5 pr-2 font-mono text-[12px] text-muted-foreground">
                {truncateId(r.transfer_request_id ?? r.external_ref ?? '')}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
