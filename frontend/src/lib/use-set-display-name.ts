import { useState } from 'react';
import { api } from '@/lib/api';

function daysUntil(iso: string): string {
  const ms = new Date(iso).getTime() - Date.now();
  const days = Math.ceil(ms / (24 * 60 * 60 * 1000));
  if (days <= 0) return 'less than a day';
  return days === 1 ? '1 day' : `${days} days`;
}

/** Shared save-and-error-message logic for setting a display name, used by
 * both AccountMenu's dropdown field and LoginModal's post-login required
 * step -- both call the same `auth.set_display_name()` backend endpoint
 * and need to distinguish the same 409/429/400 cases (see docs/frontend-design-notes.md:
 * `auth.set_display_name()` is the single entry point for changing a
 * display name). Previously duplicated inline in account-menu.tsx. */
export function useSetDisplayName(onSaved: (name: string) => void) {
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function save(name: string) {
    const trimmed = name.trim();
    if (!trimmed) return;
    setSaving(true);
    setError(null);
    try {
      const result = await api.authSetDisplayName(trimmed);
      onSaved(result.display_name);
    } catch (e) {
      const err = e as Error & { status?: number; body?: { next_allowed_at?: string } };
      if (err.status === 409) {
        setError('That name is already taken.');
      } else if (err.status === 429) {
        const wait = err.body?.next_allowed_at ? daysUntil(err.body.next_allowed_at) : null;
        setError(wait ? `You can change your name again in ${wait}.` : 'You can only change your name once a week.');
      } else if (err.status === 400) {
        setError('Enter a name up to 32 characters.');
      } else {
        setError('Something went wrong. Try again.');
      }
    } finally {
      setSaving(false);
    }
  }

  return { save, saving, error, clearError: () => setError(null) };
}
