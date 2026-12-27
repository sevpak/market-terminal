import { useState, type ReactNode } from 'react';
import { Link, Navigate } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/lib/api';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { timeAgo } from '@/lib/format';
import { PageIntro } from '@/components/panels/page-intro';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';
import type { PlayerRenameCandidate, PlayerRenameCheckResult, RenameIdVerdict } from '@/types/api';
import {
  apiErrorCode,
  byReviewedDesc,
  canMakeCurrent,
  checkErrorMessage,
  cutoverErrorMessage,
  cutoverUpFront,
  groupErrorMessage,
  isCutoverTime,
  matchLabel,
  needsAttention,
  oldNameInUseAgain,
  sourceLabel,
  verdictBadge,
} from './admin-player-renames-utils';

type Mode = 'pending' | 'approved' | 'rejected';

const APPROVED_PREVIEW = 10;

/** Owner-only, same as /admin/logins -- guards client-side on isOwner in
 * addition to the API's 403 so a non-owner never sees a flash of the list.
 * Nothing merges until an explicit Approve here. Approved links stay
 * reversible (Unlink rejects the link, which un-merges on the next request);
 * a rejected link can be re-approved. Every link carries a verdict + sentence
 * from player-ID evidence only. */
export function AdminPlayerRenames() {
  useDocumentTitle('Admin · Renames');
  const { isOwner, isAdmin, isLoading } = useAuth();
  const pending = useQuery({
    queryKey: ['admin-player-renames', 'pending'],
    queryFn: () => api.adminPlayerRenames('pending'),
    enabled: isOwner,
  });
  const approved = useQuery({
    queryKey: ['admin-player-renames', 'approved'],
    queryFn: () => api.adminPlayerRenames('approved'),
    enabled: isOwner,
  });
  const rejected = useQuery({
    queryKey: ['admin-player-renames', 'rejected'],
    queryFn: () => api.adminPlayerRenames('rejected'),
    enabled: isOwner,
  });
  const [showAllApproved, setShowAllApproved] = useState(false);
  const [showRejected, setShowRejected] = useState(false);

  if (isLoading) return null;
  if (!isOwner) return <Navigate replace to={isAdmin ? '/admin/tracking' : '/'} />;

  const pendingRows = pending.data?.candidates ?? [];
  const approvedRows = byReviewedDesc(approved.data?.candidates ?? []);
  const rejectedRows = byReviewedDesc(rejected.data?.candidates ?? []);
  const attentionRows = approvedRows.filter(needsAttention);
  const approvedShown = showAllApproved ? approvedRows : approvedRows.slice(0, APPROVED_PREVIEW);

  return (
    <div>
      <PageIntro eyebrow="Admin" title="Renames" />
      <div className="space-y-12 sm:space-y-14">
        {attentionRows.length > 0 && (
          <Reveal>
            <Panel fullWidth seal={`${attentionRows.length} to review`} title="Needs attention">
              <p className="mb-4 max-w-2xl text-[12.5px] text-muted-foreground">
                Approved links where the player IDs now point to two different accounts. Usually the old name was
                later taken by someone else: set a cut-over so only the history from before it merges.
              </p>
              <LinkList rows={attentionRows} mode="approved" empty="" />
            </Panel>
          </Reveal>
        )}
        <Reveal>
          <Panel fullWidth seal={`${pendingRows.length} pending`} title="Awaiting review">
            <QueryState query={pending} what="rename suggestions">
              <LinkList rows={pendingRows} mode="pending" empty="Nothing to review." />
            </QueryState>
          </Panel>
        </Reveal>
        <Reveal>
          <Panel fullWidth seal={`${approvedRows.length} approved`} title="Approved links">
            <QueryState query={approved} what="approved links">
              <LinkList rows={approvedShown} mode="approved" empty="No approved links yet." />
              {approvedRows.length > APPROVED_PREVIEW && (
                <button type="button" className={`${textButton} mt-3`} onClick={() => setShowAllApproved((v) => !v)}>
                  {showAllApproved ? `Show the newest ${APPROVED_PREVIEW}` : `Show all ${approvedRows.length}`}
                </button>
              )}
            </QueryState>
          </Panel>
        </Reveal>
        <Reveal>
          <Panel fullWidth seal={`${rejectedRows.length} rejected`} title="Rejected">
            <QueryState query={rejected} what="rejected links">
              {showRejected ? (
                <LinkList rows={rejectedRows} mode="rejected" empty="No rejected links." />
              ) : null}
              {rejectedRows.length > 0 && (
                <button type="button" className={`${textButton} ${showRejected ? 'mt-3' : ''}`} onClick={() => setShowRejected((v) => !v)}>
                  {showRejected ? 'Hide rejected links' : `Show ${rejectedRows.length} rejected`}
                </button>
              )}
              {!rejectedRows.length && <Empty>No rejected links.</Empty>}
            </QueryState>
          </Panel>
        </Reveal>
        <Reveal>
          <div className="grid gap-12 lg:grid-cols-2">
            <Panel title="Check a pair">
              <CheckPairForm />
            </Panel>
            <Panel title="Add a name">
              <AddNameForm />
            </Panel>
          </div>
        </Reveal>
        <Reveal>
          <PlayerIdsPanel />
        </Reveal>
      </div>
    </div>
  );
}

const textButton = 'text-[12px] text-muted-foreground underline-offset-4 hover:text-foreground hover:underline';
const rowButton =
  'inline-flex h-7 items-center rounded-[10px] bg-obsidian-700/60 px-2.5 text-[11.5px] font-semibold text-muted-foreground hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50';
const formButton =
  'inline-flex h-9 items-center rounded-[10px] bg-obsidian-700/60 px-3 text-[12px] font-semibold text-muted-foreground hover:text-foreground disabled:cursor-not-allowed disabled:opacity-50';
const control = 'h-9 w-full rounded-[10px] bg-obsidian-700/60 px-3 text-base text-foreground placeholder:text-muted-foreground sm:text-[13px]';
const fieldLabel = 'flex min-w-0 flex-1 flex-col gap-1.5 text-[11.5px] text-muted-foreground';

const denied = 'Permission denied. Your session may have expired.';
const status403 = (err: unknown) => (err as { status?: number } | null)?.status === 403;

function Empty({ children }: { children: ReactNode }) {
  return <div className="py-5 text-[13px] text-muted-foreground">{children}</div>;
}

function QueryState({ query, what, children }: { query: { isError: boolean; isLoading: boolean }; what: string; children: ReactNode }) {
  if (query.isError) {
    return (
      <div className="py-5 text-[13px] text-haze-400">
        Couldn't load {what}. Try refreshing, or sign in again if your session expired.
      </div>
    );
  }
  if (query.isLoading) return <Empty>Loading…</Empty>;
  return <>{children}</>;
}

/** A name, linked to its Obsidian player page when the tracker knows it as a player. */
function PlayerName({ name, onObsidian = true }: { name: string; onObsidian?: boolean }) {
  if (!onObsidian) return <span title="Not seen trading on Obsidian">{name}</span>;
  return (
    <Link
      to={`/obsidian/player/${encodeURIComponent(name)}`}
      target="_blank"
      rel="noreferrer"
      className="break-words text-foreground no-underline hover:underline"
    >
      {name}
    </Link>
  );
}

const VERDICT_TONE: Record<string, string> = {
  '✓': 'text-foreground',
  '✗': 'text-haze-400',
  '?': 'text-muted-foreground',
};

/** The verdict as a word, not a bare glyph (ids only, never activity). */
function VerdictChip({ verdict }: { verdict: RenameIdVerdict | null }) {
  const { symbol, label } = verdictBadge(verdict);
  return (
    <span
      className={`inline-flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded-[5px] border border-white/10 px-1.5 text-[11px] ${VERDICT_TONE[symbol]}`}
    >
      <span aria-hidden className="font-mono">{symbol}</span>
      {label}
    </span>
  );
}

function Evidence({ verdict, text, checkedAt }: { verdict: RenameIdVerdict | null; text: string | null; checkedAt?: string | null }) {
  return (
    <div className="flex flex-wrap items-start gap-x-2 gap-y-1" title={checkedAt ? `checked ${checkedAt}` : undefined}>
      <VerdictChip verdict={verdict} />
      <span className="min-w-0 flex-1 basis-64 text-[12px] leading-relaxed text-muted-foreground">{text ?? 'Not checked yet.'}</span>
    </div>
  );
}

/** Owner-applied cut-over on an approved link: from this UTC time on, the old name belongs to its new holder. */
function CutoverControl({
  row,
  busy,
  onApply,
}: {
  row: PlayerRenameCandidate;
  busy: boolean;
  onApply: (oldUsername: string, validUntil: string | null) => void;
}) {
  const [value, setValue] = useState(row.valid_until ?? '');
  const v = value.trim();
  const suggested = !row.valid_until ? row.proposed_valid_until : null;
  return (
    <div className="mt-3 space-y-2">
      <div className="text-[11.5px] text-muted-foreground">
        {row.valid_until
          ? `Cut-over set: ${row.old_username}'s rows from ${row.valid_until} UTC on belong to whoever holds the name now.`
          : `Cut-over: only ${row.old_username}'s rows before this UTC time merge into ${row.canonical_username}.`}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <input
          className={`${control} font-mono sm:w-[14rem]`}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          placeholder="YYYY-MM-DDTHH:MM:SS"
          aria-label={`Cut-over time (UTC) for ${row.old_username}`}
        />
        <button type="button" className={rowButton} disabled={busy || !isCutoverTime(v) || v === row.valid_until} onClick={() => onApply(row.old_username, v)}>
          {row.valid_until ? 'Change cut-over' : 'Set cut-over'}
        </button>
        {row.valid_until && (
          <button type="button" className={rowButton} disabled={busy} onClick={() => onApply(row.old_username, null)}>
            Clear
          </button>
        )}
        {suggested && v !== suggested && (
          <button type="button" className={textButton} onClick={() => setValue(suggested)}>
            Suggested: {suggested}
          </button>
        )}
      </div>
    </div>
  );
}

type Notice = { text: string; reverse?: { label: string; run: () => void } };

function LinkList({ rows, mode, empty }: { rows: PlayerRenameCandidate[]; mode: Mode; empty: string }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<Notice | null>(null);
  const done = (n: Notice | null) => {
    setError(null);
    setNotice(n);
    queryClient.invalidateQueries({ queryKey: ['admin-player-renames'] });
  };
  const fail = (msg: (code: string | undefined) => string) => (err: unknown) => {
    setNotice(null);
    setError(status403(err) ? denied : msg(apiErrorCode(err)));
  };
  const approve = useMutation({
    mutationFn: (row: PlayerRenameCandidate) => api.adminPlayerRenameApprove(row.old_username),
    onSuccess: (_d, row) =>
      done({ text: `Approved ${row.old_username} → ${row.canonical_username}.`, reverse: { label: 'Unlink', run: () => reject.mutate(row) } }),
    onError: fail(groupErrorMessage),
  });
  const reject = useMutation({
    mutationFn: (row: PlayerRenameCandidate) => api.adminPlayerRenameReject(row.old_username),
    onSuccess: (_d, row) =>
      done({
        text: row.status === 'approved' ? `Unlinked ${row.old_username} from ${row.canonical_username}.` : `Rejected ${row.old_username} → ${row.canonical_username}.`,
        reverse: { label: 'Re-approve', run: () => approve.mutate({ ...row, status: 'rejected' }) },
      }),
    onError: fail(groupErrorMessage),
  });
  const cutover = useMutation({
    mutationFn: (v: { old: string; until: string | null }) => api.adminPlayerRenameCutover(v.old, v.until),
    onSuccess: (_d, v) => done({ text: v.until ? `Cut-over for ${v.old} set to ${v.until} UTC.` : `Cut-over for ${v.old} cleared.` }),
    onError: fail(cutoverErrorMessage),
  });
  const makeCurrent = useMutation({
    mutationFn: (row: PlayerRenameCandidate) => api.adminPlayerRenameGroupCurrent(row.canonical_username, row.old_username),
    onSuccess: (data) => done({ text: `${data.canonical_username} is now the player's current name.` }),
    onError: fail(groupErrorMessage),
  });
  const busy = approve.isPending || reject.isPending || cutover.isPending || makeCurrent.isPending;

  return (
    <div>
      {error && <div className="mb-3 rounded-[10px] bg-haze-500/10 px-3 py-2 text-[13px] text-haze-400">{error}</div>}
      {notice && (
        <div role="status" className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-[10px] bg-white/[.04] px-3 py-2 text-[13px] text-muted-foreground">
          <span>{notice.text}</span>
          {notice.reverse && (
            <button type="button" className={textButton} disabled={busy} onClick={notice.reverse.run}>
              {notice.reverse.label}
            </button>
          )}
          <button type="button" className={`${textButton} ml-auto`} onClick={() => setNotice(null)} aria-label="Dismiss">
            Dismiss
          </button>
        </div>
      )}
      {!rows.length ? (
        empty ? <Empty>{empty}</Empty> : null
      ) : (
        <div>
          <div className="link-grid link-head" aria-hidden>
            <span>Old name</span>
            <span />
            <span>Linked to</span>
            <span>Match</span>
            <span>{mode === 'pending' ? 'Found' : 'Reviewed'}</span>
            <span>Actions</span>
          </div>
          <ul>
            {rows.map((row) => (
              <LinkRow
                key={row.old_username}
                row={row}
                mode={mode}
                busy={busy}
                onApprove={() => approve.mutate(row)}
                onReject={() => reject.mutate(row)}
                onMakeCurrent={() => makeCurrent.mutate(row)}
                onCutover={(old, until) => cutover.mutate({ old, until })}
              />
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** One link: names, match, time and actions on one line (stacked on a phone), its evidence under it. */
function LinkRow({
  row,
  mode,
  busy,
  onApprove,
  onReject,
  onMakeCurrent,
  onCutover,
}: {
  row: PlayerRenameCandidate;
  mode: Mode;
  busy: boolean;
  onApprove: () => void;
  onReject: () => void;
  onMakeCurrent: () => void;
  onCutover: (oldUsername: string, validUntil: string | null) => void;
}) {
  const [more, setMore] = useState(false);
  const match = matchLabel(row);
  const when = mode === 'pending' ? row.detected_at : row.reviewed_at ?? row.detected_at;
  const switchBack = mode === 'approved' && oldNameInUseAgain(row);
  const cutoverShown = mode === 'approved' && cutoverUpFront(row);
  const moreMakeCurrent = mode === 'approved' && canMakeCurrent(row) && !switchBack;
  const moreCutover = mode === 'approved' && !cutoverShown && row.id_verdict !== 'same_account';
  const makeCurrentLabel = `Make ${row.old_username} current`;

  return (
    <li className="link-row link-grid">
      <div className="flex flex-wrap items-baseline gap-x-2 text-[13.5px] sm:contents">
        <span className="min-w-0">
          <PlayerName name={row.old_username} />
        </span>
        <span aria-label="linked to" className="text-muted-foreground">→</span>
        <span className="min-w-0">
          <PlayerName name={row.canonical_username} />
          {row.valid_until && <div className="font-mono text-[11px] text-muted-foreground">cut-over {row.valid_until}</div>}
        </span>
      </div>
      <div className="flex flex-wrap gap-x-3 text-[12px] text-muted-foreground sm:contents">
        <span title={match.detail ?? undefined}>
          <span className="text-foreground/90">{match.text}</span>
          {match.detail && <span className="block text-[11px]">{match.detail}</span>}
        </span>
        <span className="font-mono text-[12px]" title={when}>
          {timeAgo(when)}
        </span>
      </div>
      <div className="flex flex-wrap gap-1.5 pt-1 sm:pt-0">
        {mode === 'pending' && (
          <>
            <button type="button" className={rowButton} disabled={busy} onClick={onApprove}>
              Approve
            </button>
            <button type="button" className={rowButton} disabled={busy} onClick={onReject}>
              Reject
            </button>
          </>
        )}
        {mode === 'approved' && (
          <>
            {switchBack && (
              <button type="button" className={rowButton} disabled={busy} onClick={onMakeCurrent}>
                {makeCurrentLabel}
              </button>
            )}
            <button
              type="button"
              className={rowButton}
              disabled={busy}
              onClick={onReject}
              title={`Stops merging ${row.old_username}'s history into ${row.canonical_username}`}
            >
              Unlink
            </button>
            {(moreMakeCurrent || moreCutover) && (
              <button type="button" className={rowButton} aria-expanded={more} onClick={() => setMore((m) => !m)}>
                {more ? 'Less' : 'More'}
              </button>
            )}
          </>
        )}
        {mode === 'rejected' && (
          <button type="button" className={rowButton} disabled={busy} onClick={onApprove}>
            Re-approve
          </button>
        )}
      </div>
      <div className="col-span-full pt-1">
        <Evidence verdict={row.id_verdict} text={row.id_evidence} checkedAt={row.id_checked_at} />
        {cutoverShown && <CutoverControl row={row} busy={busy} onApply={onCutover} />}
        {more && (
          <div className="mt-3 space-y-2 border-l border-white/10 pl-3">
            {moreMakeCurrent && (
              <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-muted-foreground">
                <button type="button" className={rowButton} disabled={busy} onClick={onMakeCurrent}>
                  {makeCurrentLabel}
                </button>
                <span>Use when the player has switched back to {row.old_username}.</span>
              </div>
            )}
            {moreCutover && <CutoverControl row={row} busy={busy} onApply={onCutover} />}
          </div>
        )}
      </div>
    </li>
  );
}

/** Scores an owner-picked pair on demand, without the detector's timing windows -- the owner
 * is already naming the pair. A new pair is queued under Awaiting review; a name that
 * already has a link shows that link instead. */
function CheckPairForm() {
  const queryClient = useQueryClient();
  const [oldUsername, setOldUsername] = useState('');
  const [canonicalUsername, setCanonicalUsername] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<PlayerRenameCheckResult | null>(null);
  const [checked, setChecked] = useState({ old: '', canon: '' });

  const check = useMutation({
    mutationFn: () => api.adminPlayerRenameCheck(oldUsername.trim(), canonicalUsername.trim()),
    onSuccess: (data) => {
      setError(null);
      setResult(data);
      setChecked({ old: oldUsername.trim(), canon: canonicalUsername.trim() });
      if (data.inserted) queryClient.invalidateQueries({ queryKey: ['admin-player-renames'] });
    },
    onError: (err: unknown) => {
      setResult(null);
      setError(status403(err) ? denied : checkErrorMessage(apiErrorCode(err)));
    },
  });

  const match = result && !result.existing_link ? matchLabel(result) : null;
  return (
    <div>
      <p className="mb-4 text-[12.5px] text-muted-foreground">
        Think two names are the same player? Score the pair and queue it for review.
      </p>
      <form
        className="flex flex-col gap-3 sm:flex-row sm:items-end"
        onSubmit={(e) => {
          e.preventDefault();
          if (oldUsername.trim() && canonicalUsername.trim()) check.mutate();
        }}
      >
        <label className={fieldLabel}>
          Old name
          <input className={control} value={oldUsername} onChange={(e) => setOldUsername(e.target.value)} placeholder="e.g. Thunder" />
        </label>
        <label className={fieldLabel}>
          New name
          <input className={control} value={canonicalUsername} onChange={(e) => setCanonicalUsername(e.target.value)} placeholder="e.g. Percent" />
        </label>
        <button type="submit" className={`${formButton} self-start sm:self-auto`} disabled={check.isPending || !oldUsername.trim() || !canonicalUsername.trim()}>
          Check
        </button>
      </form>
      {error && <div className="mt-3 text-[13px] text-haze-400">{error}</div>}
      {result && (
        <div className="mt-4 space-y-2 text-[13px]">
          {result.existing_link ? (
            <div className="text-muted-foreground">
              {checked.old} already has a {result.existing_link.status} link to {result.existing_link.canonical_username}, so nothing
              was added.
            </div>
          ) : (
            <div className="text-muted-foreground">
              <span className="text-foreground">{match?.text}</span>
              {match?.detail && ` (${match.detail})`}
              {result.inserted ? ' — added to Awaiting review.' : ' — not added.'}
            </div>
          )}
          <Evidence verdict={result.id_verdict} text={result.id_evidence} />
        </div>
      )}
    </div>
  );
}

/** Owner-only group repair: add an old name to a player, or make a name their current one.
 * The server requires a player ID seen under both names. */
function AddNameForm() {
  const queryClient = useQueryClient();
  const [group, setGroup] = useState('');
  const [name, setName] = useState('');
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const save = useMutation({
    mutationFn: (asCurrent: boolean) =>
      asCurrent ? api.adminPlayerRenameGroupCurrent(group.trim(), name.trim()) : api.adminPlayerRenameGroupAdd(group.trim(), name.trim()),
    onSuccess: (data, asCurrent) => {
      setMessage({
        ok: true,
        text: asCurrent
          ? `Done. ${data.canonical_username} is now the player's current name.`
          : `Done. ${name.trim()} is now an old name of ${data.canonical_username}.`,
      });
      setName('');
      queryClient.invalidateQueries({ queryKey: ['admin-player-renames'] });
    },
    onError: (err: unknown) => setMessage({ ok: false, text: status403(err) ? denied : groupErrorMessage(apiErrorCode(err)) }),
  });
  const ready = !save.isPending && group.trim() && name.trim();

  return (
    <div>
      <p className="mb-4 text-[12.5px] text-muted-foreground">
        Fix a player's names by hand. Both names must have been seen with the same player ID.
      </p>
      <form className="flex flex-col gap-3" onSubmit={(e) => e.preventDefault()}>
        <div className="flex flex-col gap-3 sm:flex-row">
          <label className={fieldLabel}>
            Player (any name they're known by)
            <input className={control} value={group} onChange={(e) => setGroup(e.target.value)} placeholder="e.g. sophie" />
          </label>
          <label className={fieldLabel}>
            Other name
            <input className={control} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. ᎴᏫᏈᏲᎥᎧ" />
          </label>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={formButton} disabled={!ready} onClick={() => save.mutate(false)}>
            Add as an old name
          </button>
          <button type="button" className={formButton} disabled={!ready} onClick={() => save.mutate(true)}>
            Make this their current name
          </button>
        </div>
      </form>
      {message && <div className={`mt-3 text-[13px] ${message.ok ? 'text-muted-foreground' : 'text-haze-400'}`}>{message.text}</div>}
    </div>
  );
}

const th = 'border-b border-obsidian-700 px-2.5 pb-3 text-left font-mono text-[10px] font-medium uppercase tracking-[.06em] text-dust-500';
const td = 'border-b border-white/[.07] px-2.5 py-3 align-top [tr:last-child>&]:border-b-0';

/** Owner-only: every PlayFab id seen upstream (dBay sellers, hall of tape, lounge search, media
 * posts) with its current and past names. Renamed ids first. Obsidian players link to their page. */
function PlayerIdsPanel() {
  const ids = useQuery({ queryKey: ['admin-player-ids'], queryFn: api.adminPlayerIds });
  const [q, setQ] = useState('');
  const all = ids.data?.players ?? [];
  const needle = q.trim().toLowerCase();
  const rows = needle
    ? all.filter((p) => p.playfab_id.toLowerCase().includes(needle) || p.current_name.toLowerCase().includes(needle)
      || p.past_names.some((n) => n.name.toLowerCase().includes(needle)))
    : all;
  const renamed = all.filter((p) => p.past_names.length > 0).length;

  return (
    <Panel fullWidth seal={`${all.length} ids · ${renamed} renamed`} title="Player IDs">
      <QueryState query={ids} what="player IDs">
        {!all.length ? (
          <Empty>No player IDs recorded yet.</Empty>
        ) : (
          <div>
            <p className="mb-4 max-w-2xl text-[12.5px] text-muted-foreground">
              Every account ID the tracker has seen, with the names it has carried. This is the evidence behind the
              verdicts above.
            </p>
            <input
              type="search"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Filter by name or ID"
              aria-label="Filter player IDs"
              className={`${control} mb-4 max-w-xs bg-transparent ring-1 ring-white/10`}
            />
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] border-collapse text-[13px]">
                <thead>
                  <tr>{['Player ID', 'Current name', 'Past names', 'Seen via', 'Last seen'].map((h) => <th key={h} className={th}>{h}</th>)}</tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.playfab_id}>
                      <td className={`${td} font-mono text-[12px] text-muted-foreground`}>{p.playfab_id}</td>
                      <td className={td}><PlayerName name={p.current_name} onObsidian={p.current_on_obsidian} /></td>
                      <td className={td}>
                        {p.past_names.length ? p.past_names.map((n, i) => (
                          <span key={n.name} title={`seen ${n.first_seen.slice(0, 10)} – ${n.last_seen.slice(0, 10)}`}>
                            {i > 0 && ', '}<PlayerName name={n.name} onObsidian={n.on_obsidian} />
                          </span>
                        )) : <span className="text-muted-foreground">—</span>}
                      </td>
                      <td className={`${td} text-muted-foreground`}>{p.sources.map(sourceLabel).join(', ')}</td>
                      <td className={`${td} whitespace-nowrap text-muted-foreground`}>{timeAgo(p.last_seen)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!rows.length && <Empty>No match.</Empty>}
            </div>
          </div>
        )}
      </QueryState>
    </Panel>
  );
}
