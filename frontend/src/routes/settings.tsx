import { useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useDocumentTitle } from '@/lib/use-document-title';
import { useAuth } from '@/lib/use-auth';
import { useSettings } from '@/lib/use-settings';
import { useSettingsThemeMode } from '@/lib/use-settings-theme-mode';
import { useSetDisplayName } from '@/lib/use-set-display-name';
import { api } from '@/lib/api';
import { getVisibleModes, type ModeDef } from '@/lib/modes';
import { TIMEFRAMES, type TimeframeKey } from '@/lib/timeframe';
import { Panel } from '@/components/panels/panel';
import { Reveal } from '@/components/reveal';

/** Per-user settings -- reachable only while logged in (see Header's gear
 * icon), themed by whichever mode it was opened from or the user's own
 * saved default (useSettingsThemeMode, shared with Layout's background
 * glow and Header's Dashboard link so all three agree). Not mode-prefixed
 * itself: one canonical destination regardless of origin mode. */
export function Settings() {
  useDocumentTitle('Settings');
  const { isLoggedIn, isAdmin, isOwner, hasStockAccess, hasGemAccess, hasSecretAccess, displayName, isLoading, refresh: refreshAuth } = useAuth();
  const { defaultMode, defaultChartTimeframe, enabledTimeframes, refresh: refreshSettings } = useSettings();
  const themeMode = useSettingsThemeMode();

  if (isLoading) return null;
  if (!isLoggedIn) return <Navigate replace to="/" />;

  const selectableModes = getVisibleModes(isAdmin, hasSecretAccess, hasStockAccess, hasGemAccess, isOwner)
    .filter((m) => !m.adminOnly);

  return (
    <SettingsContent
      defaultChartTimeframe={defaultChartTimeframe}
      defaultMode={defaultMode}
      displayName={displayName}
      enabledTimeframes={enabledTimeframes}
      refreshAuth={refreshAuth}
      refreshSettings={refreshSettings}
      selectableModes={selectableModes}
      themeMode={themeMode}
    />
  );
}

/** Only mounted once `useAuth()`/`useSettings()` have resolved (see
 * `Settings` above) -- its own `useState(displayName ?? '')` initializer
 * therefore always captures the real, already-resolved `displayName`
 * instead of the `null` in flight during the loading render. Mirrors the
 * old `DisplayNameField` component's "mount fresh, never stale-capture"
 * pattern (deleted from account-menu.tsx) rather than trying to re-sync a
 * long-lived input's state after the fact. */
function SettingsContent({
  defaultChartTimeframe,
  defaultMode,
  displayName,
  enabledTimeframes,
  refreshAuth,
  refreshSettings,
  selectableModes,
  themeMode,
}: {
  defaultChartTimeframe: string | null;
  defaultMode: string | null;
  displayName: string | null;
  enabledTimeframes: TimeframeKey[];
  refreshAuth: () => void;
  refreshSettings: () => void;
  selectableModes: ModeDef[];
  themeMode: ModeDef;
}) {
  const [savingMode, setSavingMode] = useState<string | null>(null);
  const [savingTimeframe, setSavingTimeframe] = useState<TimeframeKey | null>(null);
  const [modeError, setModeError] = useState<string | null>(null);
  const [timeframeError, setTimeframeError] = useState<string | null>(null);
  const [savingTimeframes, setSavingTimeframes] = useState(false);
  const [timeframesError, setTimeframesError] = useState<string | null>(null);
  const { save: saveName, saving: savingName, error: nameError, clearError } = useSetDisplayName(() => {
    refreshAuth();
  });
  const [nameInput, setNameInput] = useState(displayName ?? '');

  async function handlePickMode(key: string) {
    setSavingMode(key);
    setModeError(null);
    try {
      await api.updateSettings({ default_mode: key });
      refreshSettings();
    } catch {
      setModeError('Could not save default mode. Try again.');
    } finally {
      setSavingMode(null);
    }
  }

  async function handlePickTimeframe(key: TimeframeKey) {
    setSavingTimeframe(key);
    setTimeframeError(null);
    try {
      await api.updateSettings({ default_chart_timeframe: key });
      refreshSettings();
    } catch {
      setTimeframeError('Could not save default timeframe. Try again.');
    } finally {
      setSavingTimeframe(null);
    }
  }

  /** Sends the whole new array, same save-then-refresh shape as
   * handlePickTimeframe above (no optimistic update). The last remaining
   * checked button is rendered disabled and this no-ops for it, so a
   * request that would persist [] is never sent -- the server rejects an
   * empty array independently anyway; the client rule is UX, not the trust
   * boundary. */
  async function handleToggleTimeframe(key: TimeframeKey) {
    const next = enabledTimeframes.includes(key)
      ? enabledTimeframes.filter((k) => k !== key)
      : [...enabledTimeframes, key];
    if (next.length === 0) return;
    setSavingTimeframes(true);
    setTimeframesError(null);
    try {
      await api.updateSettings({ enabled_chart_timeframes: next });
      refreshSettings();
    } catch {
      setTimeframesError('Could not save chart timeframes. Try again.');
    } finally {
      setSavingTimeframes(false);
    }
  }

  return (
    <div>
      <Reveal>
        <h1 className="mb-8 font-display text-2xl font-medium text-foreground">Settings</h1>

        <Panel title="Default mode">
          <p className="mb-3 text-[12.5px] text-muted-foreground">Which mode the app opens to.</p>
          <div className="flex flex-wrap gap-2">
            {selectableModes.map((mode) => (
              <button
                className={`rounded-[7px] px-3 py-1.5 text-[12.5px] font-semibold transition-colors ${
                  defaultMode === mode.key ? 'bg-foreground/[0.07] text-foreground' : 'bg-obsidian-700/60 text-muted-foreground hover:text-foreground'
                }`}
                disabled={savingMode !== null}
                key={mode.key}
                onClick={() => handlePickMode(mode.key)}
                style={defaultMode === mode.key ? { boxShadow: `inset 0 0 0 1px hsl(var(${mode.accentVar}) / .45)` } : undefined}
                type="button"
              >
                {mode.shortLabel}
              </button>
            ))}
          </div>
          {modeError && <div className="mt-2 text-[11.5px] text-haze-400">{modeError}</div>}
        </Panel>

        <Panel title="Default chart timeframe">
          <p className="mb-3 text-[12.5px] text-muted-foreground">Which window every dashboard and detail chart opens to.</p>
          <div className="flex flex-wrap gap-2">
            {/* Only the account's own enabled windows are offerable here, so
                it can never pick a default that isn't in its own pill row.
                Purely which options render -- NOT a backend cross-field
                rule; an already-stored default that later falls out of the
                enabled set is handled by resolveTimeframe, not a rejection. */}
            {TIMEFRAMES.filter((t) => enabledTimeframes.includes(t.key)).map(({ key }) => (
              <button
                className={`rounded-[7px] px-3 py-1.5 text-[12.5px] font-semibold transition-colors ${
                  defaultChartTimeframe === key ? 'bg-foreground/[0.07] text-foreground' : 'bg-obsidian-700/60 text-muted-foreground hover:text-foreground'
                }`}
                disabled={savingTimeframe !== null}
                key={key}
                onClick={() => handlePickTimeframe(key)}
                style={defaultChartTimeframe === key ? { boxShadow: `inset 0 0 0 1px hsl(var(${themeMode.accentVar}) / .45)` } : undefined}
                type="button"
              >
                {key}
              </button>
            ))}
          </div>
          {timeframeError && <div className="mt-2 text-[11.5px] text-haze-400">{timeframeError}</div>}
        </Panel>

        <Panel title="Chart timeframes">
          <p className="mb-3 text-[12.5px] text-muted-foreground">
            Which windows the timeframe row offers on every chart and heatmap. The seven originals sit inline; anything extra
            you turn on appears behind the row's overflow menu. At least one must stay on.
          </p>
          <div className="flex flex-wrap gap-2">
            {TIMEFRAMES.map(({ key }) => {
              const checked = enabledTimeframes.includes(key);
              const isLastChecked = checked && enabledTimeframes.length === 1;
              return (
                <button
                  aria-pressed={checked}
                  className={`rounded-[7px] px-3 py-1.5 text-[12.5px] font-semibold transition-colors disabled:opacity-50 ${
                    checked ? 'bg-foreground/[0.07] text-foreground' : 'bg-obsidian-700/60 text-muted-foreground hover:text-foreground'
                  }`}
                  disabled={savingTimeframes || isLastChecked}
                  key={key}
                  onClick={() => handleToggleTimeframe(key)}
                  style={checked ? { boxShadow: `inset 0 0 0 1px hsl(var(${themeMode.accentVar}) / .45)` } : undefined}
                  type="button"
                >
                  {key}
                </button>
              );
            })}
          </div>
          {timeframesError && <div className="mt-2 text-[11.5px] text-haze-400">{timeframesError}</div>}
        </Panel>

        <Panel title="Display name">
          <div className="flex items-center gap-1.5">
            <input
              className="min-w-0 flex-1 rounded-lg bg-obsidian-700/60 px-2.5 py-1.5 text-[12.5px] text-foreground placeholder:text-muted-foreground focus:outline-none"
              maxLength={32}
              onChange={(e) => {
                setNameInput(e.target.value);
                clearError();
              }}
              placeholder="Set a display name"
              type="text"
              value={nameInput}
            />
            <button
              className="shrink-0 rounded-lg px-2.5 py-1.5 text-[12px] font-semibold text-background transition-opacity hover:opacity-90 disabled:opacity-50"
              disabled={savingName || nameInput.trim().length === 0}
              onClick={() => saveName(nameInput)}
              style={{ backgroundColor: `hsl(var(${themeMode.accentVar}))` }}
              type="button"
            >
              {savingName ? '…' : 'Save'}
            </button>
          </div>
          {nameError && <div className="mt-1 text-[11.5px] text-haze-400">{nameError}</div>}
        </Panel>

      </Reveal>
    </div>
  );
}
