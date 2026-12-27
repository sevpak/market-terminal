import type { PlayerRenameCandidate, RenameIdVerdict } from '@/types/api';

const GENERIC_ERROR = 'Something went wrong. Try again.';

export function verdictBadge(v: RenameIdVerdict | null): { symbol: '✓' | '✗' | '?'; label: string } {
  if (v === 'same_account') return { symbol: '✓', label: 'Same account' };
  if (v === 'different_accounts') return { symbol: '✗', label: 'Different accounts' };
  return { symbol: '?', label: 'Not proven' };
}

/** An approved link whose ids say two accounts, with no cut-over applied yet. */
export function needsAttention(row: PlayerRenameCandidate): boolean {
  return row.status === 'approved' && row.id_verdict === 'different_accounts' && row.valid_until == null;
}

/** The exact form the server stores: YYYY-MM-DDTHH:MM:SS (UTC), a real date. */
export function isCutoverTime(s: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$/.test(s)) return false;
  try {
    return new Date(s + 'Z').toISOString().slice(0, 19) === s;
  } catch {
    return false; // an invalid date throws RangeError
  }
}

export function cutoverErrorMessage(code: string | undefined): string {
  switch (code) {
    case 'same_account':
      return "These names share a player ID, so a cut-over doesn't apply.";
    case 'not_approved':
      return 'Approve the link first.';
    case 'bad_time':
      return 'Use a UTC time like 2026-11-01T00:00:00.';
    default:
      return GENERIC_ERROR;
  }
}

/** Player-id source -> label for the Player IDs panel (mirrors db._SOURCE_LABELS). */
export function sourceLabel(source: string): string {
  switch (source) {
    case 'gems_listings':
      return 'dBay';
    case 'hall_of_tape':
      return 'Hall of tape';
    case 'lounge_search':
      return 'Lounge search';
    case 'media_feed':
      return 'Media feed';
    default:
      return source;
  }
}

/** "Make {old} current" only applies to a link that may be the same account and has no cut-over. */
export function canMakeCurrent(row: PlayerRenameCandidate): boolean {
  return !row.valid_until && row.id_verdict !== 'different_accounts';
}

/** The ids show the old name is in use again (db.link_id_evidence's switch-back sentence):
 * "Make {old} current" is then the obvious next step, so it is offered up front. */
export function oldNameInUseAgain(row: PlayerRenameCandidate): boolean {
  return canMakeCurrent(row) && row.id_verdict === 'same_account' && (row.id_evidence ?? '').includes(' again today ');
}

/** A cut-over is worth showing up front only where the ids say two accounts, or one is set. */
export function cutoverUpFront(row: PlayerRenameCandidate): boolean {
  return row.status === 'approved' && (row.id_verdict === 'different_accounts' || row.valid_until != null);
}

/** What the match column says. The ID job, group actions and owner edits store no balance/name
 * scores, so their confidence_pct isn't a score at all. */
export function matchLabel(row: Pick<PlayerRenameCandidate, 'confidence_pct' | 'balance_match_pct' | 'name_similarity_pct'>): {
  text: string;
  detail: string | null;
} {
  if (row.balance_match_pct == null && row.name_similarity_pct == null) {
    return row.confidence_pct >= 100
      ? { text: 'Player ID match', detail: null }
      : { text: 'Added by hand', detail: null };
  }
  const pct = (v: number | null) => (v == null ? 'n/a' : `${v}%`);
  return {
    text: `Activity match ${row.confidence_pct}%`,
    detail: `balance ${pct(row.balance_match_pct)}, name ${pct(row.name_similarity_pct)}`,
  };
}

export function groupErrorMessage(code: string | undefined): string {
  switch (code) {
    case 'not_id_confirmed':
      return "No player ID links these two names yet, so this can't be added. Wait for a lookup, or use Check a pair.";
    case 'in_another_group':
      return "That name already belongs to another player's group.";
    case 'is_a_group':
      return 'That name is the current name of another group.';
    case 'cut_over_name':
      return "That old name now belongs to someone else (cut-over), so it can't be the current name.";
    case 'would_link_to_itself':
      return 'Approving this would link a name to itself: the other name is already linked back to it. Unlink that first.';
    case 'already_current':
    case 'same_name':
      return "That's already this player's name.";
    case 'missing_username':
      return 'Enter both names.';
    case 'placeholder_name':
      return PLACEHOLDER_MESSAGE;
    default:
      return GENERIC_ERROR;
  }
}

const PLACEHOLDER_MESSAGE = '"Player" is a name many accounts share, so it can\'t be linked.';

export function checkErrorMessage(code: string | undefined): string {
  switch (code) {
    case 'missing_username':
      return 'Enter both names.';
    case 'same_username':
      return 'Enter two different names.';
    case 'placeholder_name':
      return PLACEHOLDER_MESSAGE;
    default:
      return GENERIC_ERROR;
  }
}

/** `error` from a thrown API error body (see throwApiError in lib/api.ts). */
export function apiErrorCode(err: unknown): string | undefined {
  const body = (err as { body?: { error?: unknown } } | null)?.body;
  return typeof body?.error === 'string' ? body.error : undefined;
}

/** Approved links, most recently reviewed first. */
export function byReviewedDesc(rows: PlayerRenameCandidate[]): PlayerRenameCandidate[] {
  return [...rows].sort((a, b) => (b.reviewed_at ?? b.detected_at).localeCompare(a.reviewed_at ?? a.detected_at));
}
