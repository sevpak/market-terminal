import { describe, expect, it } from 'vitest';
import type { PlayerRenameCandidate } from '@/types/api';
import {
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

const row = (over: Partial<PlayerRenameCandidate>): PlayerRenameCandidate => ({
  old_username: 'a',
  canonical_username: 'b',
  status: 'approved',
  confidence_pct: 90,
  balance_match_pct: null,
  name_similarity_pct: null,
  detected_at: '2026-11-01T00:00:00Z',
  reviewed_at: null,
  reviewed_by: null,
  id_verdict: 'different_accounts',
  id_evidence: null,
  id_checked_at: null,
  valid_until: null,
  proposed_valid_until: null,
  ...over,
});

describe('verdictBadge', () => {
  it('maps every verdict, null included', () => {
    expect(verdictBadge('same_account')).toEqual({ symbol: '✓', label: 'Same account' });
    expect(verdictBadge('different_accounts')).toEqual({ symbol: '✗', label: 'Different accounts' });
    expect(verdictBadge('unknown')).toEqual({ symbol: '?', label: 'Not proven' });
    expect(verdictBadge(null)).toEqual({ symbol: '?', label: 'Not proven' });
  });
});

describe('needsAttention', () => {
  it('is true only for an approved, different-accounts link with no cut-over', () => {
    expect(needsAttention(row({}))).toBe(true);
    expect(needsAttention(row({ status: 'pending' }))).toBe(false);
    expect(needsAttention(row({ id_verdict: 'same_account' }))).toBe(false);
    expect(needsAttention(row({ id_verdict: null }))).toBe(false);
    expect(needsAttention(row({ valid_until: '2026-11-01T00:00:00' }))).toBe(false);
  });
});

describe('isCutoverTime', () => {
  it('accepts only a real YYYY-MM-DDTHH:MM:SS', () => {
    expect(isCutoverTime('2026-11-01T00:00:00')).toBe(true);
    for (const bad of ['2026-11-01', '2026-11-01T00:00:00Z', '2026-13-01T00:00:00', '2026-02-30T00:00:00', '']) {
      expect(isCutoverTime(bad)).toBe(false);
    }
  });
});

describe('cutoverErrorMessage', () => {
  it('explains each code', () => {
    expect(cutoverErrorMessage('same_account')).toBe("These names share a player ID, so a cut-over doesn't apply.");
    expect(cutoverErrorMessage('not_approved')).toBe('Approve the link first.');
    expect(cutoverErrorMessage('bad_time')).toBe('Use a UTC time like 2026-11-01T00:00:00.');
    expect(cutoverErrorMessage('nope')).toBe('Something went wrong. Try again.');
    expect(cutoverErrorMessage(undefined)).toBe('Something went wrong. Try again.');
  });
});

describe('groupErrorMessage', () => {
  it('explains each code', () => {
    expect(groupErrorMessage('not_id_confirmed')).toBe(
      "No player ID links these two names yet, so this can't be added. Wait for a lookup, or use Check a pair.",
    );
    expect(groupErrorMessage('in_another_group')).toBe('That name already belongs to another player\'s group.');
    expect(groupErrorMessage('is_a_group')).toBe('That name is the current name of another group.');
    expect(groupErrorMessage('cut_over_name')).toBe(
      "That old name now belongs to someone else (cut-over), so it can't be the current name.",
    );
    expect(groupErrorMessage('already_current')).toBe("That's already this player's name.");
    expect(groupErrorMessage('same_name')).toBe("That's already this player's name.");
    expect(groupErrorMessage('missing_username')).toBe('Enter both names.');
    expect(groupErrorMessage('???')).toBe('Something went wrong. Try again.');
    expect(groupErrorMessage(undefined)).toBe('Something went wrong. Try again.');
  });
});

describe('canMakeCurrent', () => {
  it('hides Make current on cut-over and different-account rows', () => {
    expect(canMakeCurrent(row({ id_verdict: 'same_account' }))).toBe(true);
    expect(canMakeCurrent(row({ id_verdict: 'unknown' }))).toBe(true);
    expect(canMakeCurrent(row({ id_verdict: 'different_accounts' }))).toBe(false);
    expect(canMakeCurrent(row({ id_verdict: 'same_account', valid_until: '2026-11-01T00:00:00' }))).toBe(false);
  });
});

describe('sourceLabel and would_link_to_itself', () => {
  it('labels every id source', () => {
    expect(sourceLabel('lounge_search')).toBe('Lounge search');
    expect(sourceLabel('media_feed')).toBe('Media feed');
    expect(sourceLabel('gems_listings')).toBe('dBay');
    expect(sourceLabel('hall_of_tape')).toBe('Hall of tape');
  });
  it('explains a self-link refusal', () => {
    expect(groupErrorMessage('would_link_to_itself')).toMatch(/link a name to itself/);
  });
});

describe('matchLabel', () => {
  it('calls an unscored 100% link a player-ID match, not a confidence', () => {
    expect(matchLabel(row({ confidence_pct: 100 }))).toEqual({ text: 'Player ID match', detail: null });
    expect(matchLabel(row({ confidence_pct: 0 }))).toEqual({ text: 'Added by hand', detail: null });
    expect(matchLabel(row({ confidence_pct: 78.6, balance_match_pct: 100, name_similarity_pct: 28.6 }))).toEqual({
      text: 'Activity match 78.6%',
      detail: 'balance 100%, name 28.6%',
    });
    expect(matchLabel(row({ confidence_pct: 70, balance_match_pct: 100 })).detail).toBe('balance 100%, name n/a');
  });
});

describe('oldNameInUseAgain and cutoverUpFront', () => {
  it('offers Make current up front only on the switch-back sentence', () => {
    const again = 'Same account: ... It is named A again today (lounge search, 2026-12-01); use Make A current to switch back.';
    expect(oldNameInUseAgain(row({ id_verdict: 'same_account', id_evidence: again }))).toBe(true);
    expect(oldNameInUseAgain(row({ id_verdict: 'same_account', id_evidence: 'Same account: the same player ID.' }))).toBe(false);
    expect(oldNameInUseAgain(row({ id_verdict: 'same_account', id_evidence: again, valid_until: '2026-11-01T00:00:00' }))).toBe(false);
  });
  it('shows a cut-over up front only for two accounts or one already set', () => {
    expect(cutoverUpFront(row({}))).toBe(true);
    expect(cutoverUpFront(row({ id_verdict: 'unknown' }))).toBe(false);
    expect(cutoverUpFront(row({ id_verdict: 'unknown', valid_until: '2026-11-01T00:00:00' }))).toBe(true);
    expect(cutoverUpFront(row({ status: 'pending' }))).toBe(false);
  });
});

describe('checkErrorMessage and placeholders', () => {
  it('tells each 400 apart', () => {
    expect(checkErrorMessage('same_username')).toBe('Enter two different names.');
    expect(checkErrorMessage('missing_username')).toBe('Enter both names.');
    expect(checkErrorMessage('placeholder_name')).toMatch(/many accounts share/);
    expect(groupErrorMessage('placeholder_name')).toMatch(/many accounts share/);
  });
});

describe('byReviewedDesc', () => {
  it('puts the most recently reviewed first, falling back to detection time', () => {
    const rows = [
      row({ old_username: 'old', reviewed_at: '2026-11-01T00:00:00Z' }),
      row({ old_username: 'new', reviewed_at: '2026-12-01T00:00:00Z' }),
      row({ old_username: 'unreviewed', reviewed_at: null, detected_at: '2026-11-15T00:00:00Z' }),
    ];
    expect(byReviewedDesc(rows).map((r) => r.old_username)).toEqual(['new', 'unreviewed', 'old']);
  });
});
