import { describe, expect, it } from 'vitest';
import { Coins } from 'lucide-react';
import { BarsMark, GemMark, KeyedFacetMark, NestedFacetMark } from '../components/marks';
import {
  getActiveMode, getVisibleModes, MODES,
  resolveSettingsThemeMode,
} from './modes';

describe('getVisibleModes', () => {
  it('excludes admin-only and stock/gem modes without their grants', () => {
    const visible = getVisibleModes(false, false);
    expect(visible.map((m) => m.key)).toEqual(['obsidian']);
  });

  it('includes stocks/gems once their access flags are set', () => {
    const visible = getVisibleModes(false, false, true, true);
    expect(visible.map((m) => m.key)).toEqual(['obsidian', 'stocks', 'gems']);
  });

  it('includes the Admin mode for admins, but not Owner or secret-access-only ones', () => {
    const visible = getVisibleModes(true, false, true, true);
    expect(visible.map((m) => m.key)).toEqual(['obsidian', 'stocks', 'gems', 'admin']);
  });

  it('includes Owner only once the session is the actual owner, not just an admin', () => {
    const visible = getVisibleModes(true, false, true, true, true);
    expect(visible.map((m) => m.key)).toEqual(['obsidian', 'stocks', 'gems', 'admin', 'owner']);
  });

  it('includes every mode for an owner with secret access', () => {
    const visible = getVisibleModes(true, true, true, true, true);
    expect(visible.map((m) => m.key)).toEqual(['obsidian', 'stocks', 'gems', 'admin', 'owner']);
  });

  it('still hides admin, owner, and secret without their flags', () => {
    const keys = getVisibleModes(false, false, false, false).map((m) => m.key);
    expect(keys).not.toContain('admin');
    expect(keys).not.toContain('owner');
    expect(keys).not.toContain('secret');
  });

  it('hides stocks/gems (not just locks them) without their grants -- off by default post-launch', () => {
    const keys = getVisibleModes(false, false, false, false).map((m) => m.key);
    expect(keys).not.toContain('stocks');
    expect(keys).not.toContain('gems');
  });
});

describe('getActiveMode', () => {
  it('matches the Obsidian root path', () => {
    expect(getActiveMode('/obsidian').key).toBe('obsidian');
  });

  it('matches an Obsidian sub-page', () => {
    expect(getActiveMode('/obsidian/token/FOO').key).toBe('obsidian');
  });

  it('falls back to the first mode for paths outside every prefix (/about)', () => {
    expect(getActiveMode('/about').key).toBe('obsidian');
  });

  it('matches Admin\'s own tabs as the admin mode', () => {
    expect(getActiveMode('/admin/tracking').key).toBe('admin');
    expect(getActiveMode('/admin/anonymous-trades').key).toBe('admin');
    expect(getActiveMode('/admin/export').key).toBe('admin');
  });

  it('matches Owner\'s own tabs as the owner mode, not admin, despite the shared /admin ancestor', () => {
    expect(getActiveMode('/admin/logins').key).toBe('owner');
    expect(getActiveMode('/admin/users').key).toBe('owner');
    expect(getActiveMode('/admin/player-renames').key).toBe('owner');
    expect(getActiveMode('/admin/payments').key).toBe('owner');
    expect(getActiveMode('/admin/action-log').key).toBe('owner');
  });

  it('matches the Stock Terminal root path', () => {
    expect(getActiveMode('/stocks').key).toBe('stocks');
  });

  it('matches a Stock Terminal sub-page (longest-prefix match, not the universal "/" match)', () => {
    expect(getActiveMode('/stocks/AAPL').key).toBe('stocks');
  });

  it('falls back to the first given mode when the active path\'s mode has been filtered out', () => {
    // A modes list that genuinely lacks Stocks (Stocks/Gems now stay visible
    // as an upgrade funnel, so getVisibleModes no longer produces this) --
    // confirms the helper degrades sanely rather than throwing.
    expect(getActiveMode('/stocks', MODES.filter((m) => m.key === 'obsidian')).key).toBe('obsidian');
  });

  it('MODES has exactly the six shipped modes, in switcher order', () => {
    expect(MODES.map((m) => m.key)).toEqual(['obsidian', 'stocks', 'gems', 'admin', 'owner']);
  });
});

describe('resolveSettingsThemeMode', () => {
  const visible = getVisibleModes(true, true, true, true, true); // everything, including admin/owner

  it('prefers the from param when it names a visible mode', () => {
    expect(resolveSettingsThemeMode('stocks', 'gems', visible).key).toBe('stocks');
  });

  it('falls back to the saved default mode when from is absent', () => {
    expect(resolveSettingsThemeMode(null, 'gems', visible).key).toBe('gems');
  });

  it('falls back to Obsidian when neither resolves', () => {
    expect(resolveSettingsThemeMode(null, null, visible).key).toBe('obsidian');
  });

  it('falls back to Obsidian when from names a mode not in the visible list', () => {
    const restricted = MODES.filter((m) => m.key === 'obsidian'); // obsidian only
    expect(resolveSettingsThemeMode('stocks', null, restricted).key).toBe('obsidian');
  });

  it('resolves from=admin when admin is in the visible list (settings opened from Admin mode)', () => {
    expect(resolveSettingsThemeMode('admin', null, visible).key).toBe('admin');
  });

  it('resolves from=owner when owner is in the visible list (settings opened from Owner mode)', () => {
    expect(resolveSettingsThemeMode('owner', null, visible).key).toBe('owner');
  });
});

describe('mode accent vars', () => {
  it('gives Obsidian its own accent token, distinct from momentum green', () => {
    expect(MODES.find((m) => m.key === 'obsidian')?.accentVar).toBe('--accent-obsidian');
  });

  it('keeps every other mode on its existing accent', () => {
    const byKey = Object.fromEntries(MODES.map((m) => [m.key, m.accentVar]));
    expect(byKey).toEqual({
      obsidian: '--accent-obsidian',
      stocks: '--ember-500',
      gems: '--azure-500',
      admin: '--violet-500',
      owner: '--gold-500',
    });
  });
});

describe('room accent resolution', () => {
  it('resolves the accent var for any pathname through getActiveMode', () => {
    expect(getActiveMode('/stocks/flow').accentVar).toBe('--ember-500');
    expect(getActiveMode('/gems').accentVar).toBe('--azure-500');
    expect(getActiveMode('/admin/tracking').accentVar).toBe('--violet-500');
    expect(getActiveMode('/admin/logins').accentVar).toBe('--gold-500');
    expect(getActiveMode('/about').accentVar).toBe('--accent-obsidian');
  });
});

describe('mode marks', () => {
  it('uses the bespoke facet family for every mode except Obsidian', () => {
    const byKey = Object.fromEntries(MODES.map((m) => [m.key, m.icon]));
    // Obsidian deliberately opted out of the facet family for a Lucide
    // `Coins` icon instead (owner's request) -- everything else stays on
    // the bespoke marks.
    expect(byKey.obsidian).toBe(Coins);
    expect(byKey.stocks).toBe(BarsMark);
    expect(byKey.gems).toBe(GemMark);
    expect(byKey.admin).toBe(KeyedFacetMark);
    expect(byKey.owner).toBe(NestedFacetMark);
  });

});
