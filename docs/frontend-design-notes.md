# Frontend design notes — full history and rationale

This is the detailed "why" behind the frontend: confirmed-live bugs, mockup decisions, rejected alternatives.
Read this when a task actually touches the area in question.

## Bklit vendoring

Bklit UI components are vendored, not an npm dependency. Bklit ships via a
shadcn-style CLI (`npx shadcn add @bklit/<name>`, copies component source
into the project) rather than a package install. The shadcn CLI's recent
versions require Node ≥20; this project has been developed against Node 18,
where the CLI hard-crashes. The workaround (and the reason
`frontend/src/charts/` looks hand-populated rather than
`node_modules`-sourced): fetch each component's registry JSON directly from
`https://ui.bklit.com/r/<name>.json`, resolve its `registryDependencies`
recursively, and write out the `files[].content` entries — that's what's
under `frontend/src/charts/`. If Node is upgraded to ≥20 later, the real
CLI (`npx shadcn add @bklit/<name>`, with `"registries": {"@bklit":
"https://ui.bklit.com/r/{name}.json"}` already in `components.json`) works
normally for adding more components.

Bklit's charts are built on `@visx` (d3-based SVG primitives) + `motion`
(Framer Motion), not Recharts — don't assume the Recharts API when reading
`frontend/src/charts/*`.

Only 5 Bklit components are vendored: `area-chart`, `line-chart`,
`live-line-chart`, `ring-chart`, `gauge-chart` (plus their shared internals
— grid, axes, tooltip, etc.). Chart types were picked to fit data that
actually exists (see `frontend/src/components/charts/`) — don't reach for
the other 12 Bklit types without also vendoring them the same way.

## MUI exception

MUI is a second, real npm dependency — a confirmed, scoped exception to
"Bklit is vendored, not installed," not a contradiction of it.
`frontend/src/components/panels/date-range-filter.tsx` (the Feed page's
timeframe filter) uses `@mui/material`'s `Popper`/`ClickAwayListener`
(layout primitives only) and `@mui/x-date-pickers`'s free `DateCalendar`,
themed via `frontend/src/lib/mui-theme.ts` to match the base palette rather than
left at MUI's defaults. This exists because `DateCalendar` is the only
practical way to get an arbitrary from/to date range in MUI's free tier —
the real range-picker component (`DateRangeCalendar`/`DateRangePicker`) is
`@mui/x-date-pickers-pro`, a paid/commercially-licensed package,
deliberately avoided given this project's free-tier ethos. Range selection
(click one day, then a second for a range) is hand-built on top of the free
`DateCalendar`'s day-cell slot — on purpose, not `any`-cast or
lint-suppressed: custom day-cell data flows through a React Context
(`RangeSelectionContext`) rather than through MUI's `slotProps.day` (which
would need an `any` cast to carry fields `PickerDayProps` doesn't declare),
and the popover's local selection state resets by mounting only while open
(MUI's `Popper` already unmounts children on close by default) rather than
a `useEffect` with a suppressed `exhaustive-deps` warning. Don't "simplify"
this component by reaching for either shortcut — both were deliberately
avoided in favor of the more idiomatic pattern. Don't add
`@mui/x-date-pickers-pro` or any other paid MUI package without raising the
licensing question again explicitly. Clicking days only ever updates local
`rangeStart`/`rangeEnd` state now — nothing calls `onChange` (i.e. refetches
the Feed) until the user clicks the Apply button, added after the original
auto-commit-per-click behavior turned out to refetch on the very first
click, before a range was even finished. This did add real bundle-size
weight — the frontend's single JS bundle (no route-level code splitting
anywhere in this app) is ~845KB minified / ~275KB gzipped with MUI included;
not addressed on purpose (lazy-loading would be a new pattern, out of scope
unless asked for).

## Visual direction

The visual direction is an Apple/Apple TV lineage, chosen
after reviewing three throwaway HTML mockups (Apple-glass, VS-Code-terminal,
Netflix-editorial) as Artifacts and picking this one. The signature is the momentum color system (`frontend/src/lib/theme.ts`'s `momentumGlow()`): true glass panels
(`.glass` utility in `frontend/src/index.css` — translucent fill +
backdrop-blur + an inset highlight edge, applied via `Panel`, `StatLedger`,
and the header's pill nav) floating over an ambient glow behind everything
(`.instrument-field`, rendered once in `Layout`). The redesign rebuilt both: `.glass`
is now a three-layer slab (specular sheen, accent bleed, fill) and
`.instrument-field` is a static five-radial field plus a masked 72px grid —
the old single-accent breathe animation is gone, since a field carrying all
five mode accents at once has nothing to breathe toward. Color
and intensity come from real % change, not fixed — resting lime when
flat, cool haze-slate on a selloff, gold on a rally. Don't hardcode a chart
or glow color where `momentumGlow(pctChange).color` should drive it instead.
The earlier "Seam" crack-divider element (a different signature from an
earlier pass) was retired in favor of this — if you see it referenced
anywhere, it's stale.

## Palette

The base palette is navy/haze/forest/lime, read off a
reference photo of flowers at night, picked over the original warm
ember/magma palette after a second round of mockups. No red anywhere, on
purpose: "down"/sell is cool `haze` (a slate blue-grey), "up"/buy shares the
signature `palette` lime — that double-duty (one color carrying both the
brand accent and the buy semantic) was a deliberate call confirmed against
the mockup, not an oversight. Tokens are named `palette`/`forest`/`haze`
rather than the more obvious `lime`/`green`/`slate` specifically to avoid
colliding with Tailwind's own default `lime` and `slate` color scales —
don't rename them back.

`palette` is currently hue 137, s65%/l55% (`hsl(137 65% 55%)`) — it has moved
twice now. First from the original 69 (yellow-green/chartreuse) to 104 (a
true green), after the Dashboard price chart's split-line green (added
separately, same s/l, hue 104) read as clearly nicer than the original
brand lime once seen side by side; the user promoted the chart's green to
be the one site-wide lime rather than pull the chart color back toward the
old one. Then from 104 to the current 137, color-picked from a
user-supplied swatch screenshot — and this is the one to remember if it
moves a third time: a naive PIL `getpixel()` read of a macOS screenshot
gets the wrong color. macOS screenshots carry an embedded Display P3 ICC
profile; CSS `hsl()`/`rgb()` is always interpreted as sRGB by the browser,
so raw P3 channel values read as if they were sRGB come out visibly
washed-out and hue-shifted (confirmed live: a first pass this way produced
`hsl(123 43% 57%)`, rejected by the user as "not quite the right green,"
before the profile-aware re-read gave the `hsl(137 65% 55%)` actually in
use — see git history on `frontend/src/lib/theme.ts` for the full
before/after). The fix is `PIL.ImageCms.profileToProfile()` through the
image's own embedded profile into sRGB *before* sampling, not a plain
`getpixel()` call. `GOLD` (the rally color in `momentumGlow`) moves with
`PALETTE` each time, kept at the same ~14° hue offset below it (currently
h123, since `PALETTE` is h137) so it stays in the same close-to-`PALETTE`
family rather than drifting into an off-palette amber. Every hardcoded
literal copy of `--palette-500` (Framer Motion/MUI color props can't animate
a CSS `var()`, so `trade-feed.tsx`, `feed.tsx`, `date-range-filter.tsx`, and
`mui-theme.ts` each keep one) was updated alongside `index.css` and
`theme.ts` — grep for `137 65% 55%` to find them all if this moves again.

Two deliberate exceptions to the no-red *palette* (`palette`/`forest`/`haze`
still never gets renamed back to `lime`/`green`/`slate`): the market
heatmap (`frontend/src/components/charts/market-heatmap.tsx`) uses its own
literal red/green (`RED.h=4`/`GREEN.h=140`, tuned dark/muted for tile
backgrounds), matching the classic stock-heatmap convention, confirmed as
an explicit product decision. And every momentum-color surface —
Dashboard's ELIX hero delta text + `PriceGlowChart`, and (as of issue #198)
Token Detail's and Player Detail's own hero/`PriceGlowChart`/timeframe-pill
colors too — uses a *different* red/green pair via
`HEAT_GREEN`/`HEAT_RED`/`heatmapGlow()` in `theme.ts`: green is literally
`PALETTE` (the app's one signature lime, not a separate "chart green"), red
is pinned to the same hue the heatmap uses (`h=4`) but matched to
`PALETTE`'s own saturation/lightness rather than the heatmap's darker
tile-fill s/l — same vividness, only hue differs, at the user's explicit
request for a "color-theory matching" pair (note this is deliberately
*not* true complementary color theory: `PALETTE`'s actual complement is
~284°, a violet/magenta, not a red). `PriceGlowChart`'s `colorMode="heatmap"`
also renders the line as two colors in one path, not a single flat color:
`SplitLineGradients`
(`frontend/src/components/charts/split-line-gradients.tsx`) builds a
vertical SVG gradient, hard-split at the pixel y-position of the visible
window's *open* price (its first point) on the chart's own y-scale, so the
portion of the line above open renders `HEATMAP_LINE_ABOVE` and the portion
below renders `HEATMAP_LINE_BELOW` regardless of x — a chart that dips
below open and recovers shows both colors in the same line, not whichever
color the net change happens to be. `PriceGlowChart` still defaults to
`colorMode="momentum"` (`momentumGlow`'s flat haze/lime/gold, no split) as a
fallback for any future caller that wants the no-red read, but as of #198
every current caller (Dashboard, Token Detail, Player Detail) passes
`colorMode="heatmap"` explicitly — don't "fix" any of them back to
haze/lime/gold, that would undo the user's explicit request.

## Typography

Three-typeface system, each scoped by content type, no serif anywhere
(Fraunces was dropped along with the earlier design pass). All three faces
are **self-hosted woff2 in `frontend/src/assets/fonts/`** — never a CDN, so
the app has no third-party font dependency and no FOUT from a cold external
host.

- `font-display` — **Archivo** (variable, `archivo-latin-var.woff2`), for
  headings/titles: `.h-section`, `.h-panel`, market-heatmap ticker names,
  the 404 numeral, and the logo wordmark. The hero price digits used this
  face for one stretch of the redesign (see below) but no longer do.
- `font-mono` — **IBM Plex Mono** (static 400/500/600/700), for numeric and
  data content: stats, timestamps, eyebrows, badges, table cells, and the
  Feed page's MUI date calendar (deliberately kept mono via `mui-theme.ts`
  even though the rest of MUI's typography would default to sans, since a
  calendar is almost entirely digits).
- `font-sans` — **Manrope** (variable, `manrope-latin-var.woff2`), for body
  text and nav.

The Tailwind families are declared in `tailwind.config.js`; `--font-display`
/ `--font-sans` / `--font-mono` in `index.css` mirror the same stacks for
CSS that can't use a Tailwind class. Inter is fully retired — if a grep
turns one up, it's a leftover, not a live face.

**The hero typeface has now reversed twice — see "The 2026-08-24 redesign pass, continued" below for the full, current story.** For the whole pre-redesign
era, `InstrumentHero`'s price digits were `font-sans font-extrabold`
(Inter), because `font-display` was then a *system* stack that read poorly
at ~100px. The redesign's first pass moved them to `font-display` (Archivo) at
weight 900 with a gradient fill, on the theory that self-hosted Archivo
removed the original problem. It did — but a second, unrelated problem
(the gradient fill's `background-clip: text`, not the display face itself)
kept recurring, and further owner iteration after the redesign shipped moved the
digits again, this time to `font-mono` (IBM Plex Mono) with a flat color.
**Current state: hero price digits are `font-mono`, flat-colored, no
gradient-clip.** Don't trust any older paragraph in this file (including,
historically, this one) that says otherwise without checking its date.

What has *not* changed across any of this: `tabular-nums` (not the font
being monospace) is what keeps every digit the same fixed width, which
`GradientDigitRoll`'s per-character roll animation depends on — see that
component's own comment before assuming a font swap here is purely
cosmetic. And no version of this reversal was ever license to move other
numeric content off `font-mono` generally — the hero is a special case
either way, not a signal that numbers belong on display type.

## Design tokens

Design tokens (obsidian/palette/forest/haze/parchment palette, plus the
Bklit-required `--chart-*` CSS variables) live in `frontend/src/index.css`
and `frontend/tailwind.config.js`. The Bklit primitives read `--chart-*`
vars directly as complete CSS colors (not run through Tailwind's
`<alpha-value>` pipeline) — if a var is missing, a chart silently renders
with a broken/transparent color rather than erroring, so a new Bklit
component pulled in later may need new vars added there (grep the vendored
file for `var(--chart-` and bare `text-chart-`/`bg-chart-` Tailwind classes
to find what it expects).

## Composition and pacing

Composition follows the mockup's pacing, not a dense uniform grid. The
header nav is centered and dominant (brand/status are small muted corner
readouts, not competing elements — see `Header`). Every `InstrumentHero` is
centered, not left-aligned. On the dashboard (`routes/dashboard.tsx`),
panels are grouped into logical pairs (Market, Economy Health, Watchlist)
each separated by generous `mb-16`/`sm:mb-20` spacing, rather than one
continuous 2-column grid — that gap is load-bearing for the "one moment at
a time" feel the mockup had. A new dashboard section should join an
existing group or start a new one with the same spacing, not get appended
into whichever grid is nearest.

## HeroStatsRow

`HeroStatsRow` (`frontend/src/components/panels/hero-stats-row.tsx`) is the
"7D HIGH 21.49 | 7D LOW 11.97 | 24H VOL 117.68M"-style row under
`InstrumentHero`'s delta pill on Dashboard and Token Detail (Player Detail
skips it — no reliable per-player HIGH/LOW/VOL data). HIGH/LOW dynamically
track and relabel to whichever timeframe tab is selected in that page's own
`PriceGlowChart` below, via the same `filterByTimeframe()`/`TimeframeKey`
machinery (`frontend/src/lib/timeframe.ts`) the chart uses internally for
itself — the route wires `PriceGlowChart`'s `onWindowChange` into local
state and re-derives HIGH/LOW from that same window, rather than
recomputing its own fixed slice. VOL stays hardcoded to "24H VOL"
regardless of the selected timeframe, since neither page's data has a
volume figure for anything other than a fixed 24h window. `PriceGlowChart`
takes a `showRangeFooter` prop (default `true`) to suppress its own
internal low/high/last footer when a caller's `HeroStatsRow` would just
repeat it — Dashboard and Token Detail pass `false`, Player Detail (no
`HeroStatsRow`) leaves it at the default so that data isn't lost. The
hero's own delta pill follows the same timeframe on all three pages too
(`InstrumentHero`'s `meta` prop, via `timeframeLabel()` in
`frontend/src/lib/timeframe.ts` — "over 7D", "over all time", etc.), not
just the HIGH/LOW stats beside it. Player Detail's `data.live` case (an
unwatched player, no portfolio history, no chart at all) is the one
exception: it keeps a fixed "live snapshot" `meta` message instead, since
there's no timeframe to report on there. That message used to end "— not
on the watchlist" — dropped at the user's request, since "watchlist" is an
internal/admin term (`WATCHED_PLAYERS`) a visitor to the site has no reason
to know. Below `sm`, the row uses a smaller font, tighter tracking, and
smaller gaps (all `sm:`-overridden back to the desktop values) specifically
so all three stats fit on one line instead of wrapping to two — confirmed
live that the desktop sizing genuinely doesn't fit at real phone widths,
not just a preemptive tweak.

## PriceGlowChart memoization hazard

Any `PriceGlowChart` wired to `onWindowChange` needs its `data` prop
memoized (`useMemo`), or the page can freeze entirely. Confirmed live,
twice: an unmemoized `chartData` array gets a fresh reference every render;
`PriceGlowChart`'s own `visible` memo depends on that reference, so its
`onWindowChange` effect fires every render, calling the caller's
`setChartWindow`, which re-renders the caller, which creates a new
`chartData` reference — an infinite loop tight enough to peg the JS thread
and make the whole page (including header nav clicks) stop responding, not
just misbehave visually. Dashboard's `chartData` was memoized from the
start for this exact reason (see its own code comment); Token Detail's
wasn't when `onWindowChange` was added to it, and shipped broken for one
round before being caught and fixed. All three current callers
(`dashboard.tsx`, `token-detail.tsx`, `player-detail.tsx`) memoize theirs
now — keep that going if a fourth page ever wires up `onWindowChange`.

## Entity search

The header's search pill (`frontend/src/components/layout/
entity-search.tsx`) can only find a coin/player that's actually been
observed trading at least once. It's backed by `/api/search`, which filters
`db.known_players()` (new, mirrors `known_tickers()`) and `known_tickers()`
itself — both built from trade-feed/snapshot tables, not a real directory,
for the same reason `known_tickers()` already wasn't: there's no upstream
endpoint to enumerate every coin or player that exists in the game
(confirmed). `known_players()` excludes anonymous dex trades' trader names
on purpose, matching the rest of the app already hiding that identity
behind "anonymous" elsewhere (see `trader_totals` in `app.py`'s
`/api/token/<ticker>/full`) — don't surface it here either if this ever
gets refactored.

(The positioning details below predate Task 21 — see the AccountMenu
section for the current trailing-column layout. The squish/crossfade
*mechanism* itself, and the reasoning behind it, are unchanged and still
apply.)

Opening search "squishes" the switcher (`nav`) into the background at
opacity 0, and the search pill grows to fill the space — at every screen
size now, not just mobile. `nav` itself always renders, never unmounts;
only its opacity toggles. (Originally this also squished `AccountMenu` into
a small arrow button that crossfaded with it; Task 21 retired that —
`AccountMenu` now sits in flow in the trailing column and doesn't need to
move or crossfade when search opens, since the pill grows from its own
`absolute right-0` anchor instead of hanging off nav's edge.)
Originally a narrow-viewport-only necessity (nav and the expanded search
pill would otherwise collide/overflow), later extended to every width for
one consistent search interaction across the whole site — the mechanism
itself never depended on viewport width to begin with, so extending it was
a one-line change (dropping an `isMobile &&` check in header.tsx). This is
the settled design after several broken attempts that all shared one root
mistake: making this whole cluster switch between normal grid placement and
`position: fixed` depending on whether search was open. That caused three
distinct, confirmed-live bugs at once: (1) the grid row's own height
depended on whether the center column had in-flow content, so the rest of
the page visibly raised and lowered on open/close; (2) the account/arrow
button's position was computed two different ways in the two states
(`nav`'s grid-centered box vs. a separately viewport-centered `fixed` box
sized to the search pill), and those two calculations didn't actually land
on the same pixel despite the math looking like they should, so the button
visibly jumped instead of staying in place; (3) chasing fix #2 by making
the search pill's expanded width measure and match `nav`'s own width live
(via a `ResizeObserver`) was real, working complexity in service of a
workaround for #1 that didn't need to exist. The fix for all three at once:
keep `nav` permanently mounted and in the grid's normal flow (so the row's
height never changes), and position *both* the account/arrow button and
the search pill with plain `absolute` offsets against that one stable,
never-moving, never-resizing container, never `fixed`. An `absolute`
element is free to be wider than its own containing block without being
clipped or resized by it — which is what made the `fixed` escape hatch
unnecessary in the first place; nothing needed to measure or match anything
else's width. Squished, the search pill centers via `left-1/2
-translate-x-1/2` on `nav`'s own midpoint (`nav` is still there, just
invisible) instead of `nav`'s own grid centering, so the account/arrow
button hanging off `nav`'s left edge lands in the exact same spot whichever
one is currently visible.

The search pill's open/close motion is a crossfade, not a width-grow
animation, at every screen size — and getting there needed two separate,
non-obvious workarounds. Once the expanded pill and `nav` read as the same
size in the same place (previous paragraph), animating a width grow out of
the collapsed 36px circle stopped making sense — instead, `EntitySearch`'s
pill now jumps straight to its new width and position and fades in there,
everywhere (an earlier version kept desktop on the old
animated-`width`-transition behavior; once the squish itself went universal
there was no reason left for the two to differ). Two things this took: (1)
Framer's `animate` prop writes its own inline `transform` — on the results
dropdown, that completely replaced a `-translate-x-1/2` *class* trying to
center it (inline style always wins over a class for the same CSS property;
they don't merge), so the dropdown's centering silently did nothing and it
rendered hanging entirely off one side, confirmed live as "off the page."
Fixed with a fixed negative `margin-left` instead, which doesn't touch
`transform` at all. The same fix already applied to this pill's own
vertical centering earlier (`-mt-[18px]` margin instead of
`-translate-y-1/2`) for the identical reason. Rule of thumb: don't reach
for a `-translate-x/y-1/2` *class* on any element that also has a Framer
`animate`/`initial`/`exit` prop — use a fixed margin instead. (2) Both the
pill's "closed" and "open" resting states read `opacity: 1`, so a plain CSS
transition has no value change to animate between — a fade-in on demand
needs a `@keyframes` animation triggered by a *class name change*, and
re-applying the same class name doesn't replay it. The fix (`index.css`'s
`.search-pill-fade-in`/`.search-pill-fade-in-alt`, `entity-search.tsx`) is
two functionally identical keyframes under different names, alternated on
every `open` toggle specifically so the class name always changes and the
browser always treats it as a fresh animation to run. Skips the very first
mount (a `mountedRef`) so the collapsed icon doesn't flash on initial page
load. This same trick is the right one to reach for anywhere else a "fade
to the same resting value" is needed on a toggle.

The mobile search input's font-size is pinned to 16px (`text-base`), full
stop, regardless of how small it needs to *look*. iOS Safari auto-zooms the
entire page on focus for any input under 16px; 16px is the documented
threshold that suppresses it. The only way to make the text visually
smaller without lowering the real font-size is `transform: scale(0.75)`
(`transformOrigin: 'left center'`, so it shrinks toward the icon it sits
next to rather than drifting from its own center) — a deliberate, flagged
experiment, not a fully-endorsed pattern: the native caret/selection UI is
laid out at the real 16px and only visually scaled down with everything
else, so tapping to place the cursor mid-string can land slightly off from
the scaled glyph underneath it. If that ends up mattering more than the
size mismatch it fixes, the fallback is letting it read at 16px unscaled —
don't drop the font-size itself to "fix" this.

## Tailwind arbitrary-value silent failure

A Tailwind arbitrary-value class can silently generate no CSS at all, with
only a console warning (not a build failure) to notice by. `duration-
[400ms]` on the search pill's width transition was flagged by Tailwind's
own build as "ambiguous" and produced *no* `transition-duration` rule
whatsoever — confirmed by grepping the built CSS for the literal value and
finding nothing, not caught by `npm run build` succeeding (it does succeed;
the warning is easy to scroll past). Moved to an inline `style`
(`transitionDuration: '400ms'`) instead, which has no such parsing step to
trip over. If an arbitrary Tailwind value ever seems to have no effect,
check the built CSS for it directly before assuming the class name itself
is wrong.

## Header stacking context

`<header>` (`frontend/src/components/layout/header.tsx`) needs its own
`relative z-10`, or anything that pops out of it (like the search dropdown
above) can render *behind* page content despite its own z-index. This is
the same underlying CSS mechanism as the `.instrument-field` stacking note
— z-index only resolves within a shared stacking context, and an
unpositioned `<header>` doesn't establish one of its own. Every
`Reveal`/`motion.div` panel in `<main>` applies a `transform` for its enter
animation, which *does* establish a stacking context per panel — one that,
in normal DOM order, paints after (visually on top of) an unpositioned
header regardless of any z-index set on something nested inside it.
Confirmed live: the search dropdown rendered behind the hero price and
chart panel until `<header>` itself got `relative z-10`. Any future element
that needs to float above page content from inside the header should
already be covered by this, but don't remove it without knowing why it's
there.

## AccountMenu

(Superseded below by Task 21 — kept as history since the reasoning behind
the icon's own treatment still holds.) `AccountMenu`
(`frontend/src/components/layout/account-menu.tsx`) originally sat
`absolute right-full mr-2 -translate-y-1/2`, a deliberate structural mirror
of `EntitySearch`'s own `left-full ml-2`, each flanking the mode-switcher
nav on opposite sides.

**Current state (Task 21):** that mirrored-flank layout is gone. Search,
`AccountMenu`, and the settings gear now sit together, in flow, in the
header's trailing `1fr` grid column (`header.tsx`'s own comment above that
column has the full account: a 38px circle on one flank against a pill up
to 260px on the other read as lopsided, and nothing needs to be positioned
*against* nav any more — grid does that job). `AccountMenu`'s button itself
lost its `.glass` circle background too (bare `flex h-9 w-9 shrink-0
items-center justify-center`, no `background`/`boxShadow`) — one fewer
visual "chip" competing with Settings' own plain icon button, both now read
as the same weight in that corner. Its dropdown anchors `absolute right-0`
(not `left-0`), since the button now sits at the header's own right edge
rather than mid-row.

What's unchanged from the original design: the icon still gets a subtle
`palette` tint when signed in (owner or not — identical treatment either way,
no dot, no glow — both were tried and explicitly rejected) and stays fully
neutral when logged out; which kind of signed-in you are is revealed only
inside the dropdown (`Signed in — Owner` vs. plain `Signed in`, never "not
owner" language), never on the icon itself. The standalone Settings
`<Link>` that used to sit beside `AccountMenu` in the header is gone too —
Settings now lives only inside `AccountMenu`'s own dropdown, so there's one
account-shaped control in that corner instead of two differently-styled
ones.

## glass-popover

`.glass-popover` is meant to be composed with `.glass`
(`className="glass glass-popover ..."`), not used alone — it only defines
`background-color`/`box-shadow`; the actual blur/dither comes from
`.glass`. `date-range-filter.tsx`'s calendar popover already does this
correctly; `LoginModal`'s card briefly used `glass-popover` alone during
its restyle and silently lost all backdrop blur as a result (page content
was visibly readable straight through the card) — caught by live testing,
not code review, since nothing about a missing `backdrop-filter` fails to
compile. `AccountMenu`'s own "Signed in" dropdown made the identical
mistake independently later — both are now fixed and paired correctly, but
it's evidently an easy trap to fall into more than once, not a one-off.
Both also override `.glass-popover`'s own 0.35-alpha fill up to
`hsl(var(--obsidian-800) / 0.96)` inline (matching `EntitySearch`'s results
dropdown), since 0.35 reads as too see-through for a card-sized surface
sitting over the Dashboard hero's own glowing price digits, not just the
smaller calendar popover that alpha was originally tuned for. If a future
component reaches for `.glass-popover` for a floating-overlay look, pair it
with `.glass` too, and reconsider the fill alpha if it's larger than a
small dropdown or sits over bright page content.

`LoginModal`'s "Open in the game" deep link is a real filled pill button now,
not a plain text link — `.glass` fill (so the accent glow behind it, via a
`filter: drop-shadow`, shows through rather than being fully hidden),
accent-colored text/border, brightens on hover. Deliberately *not* the
site's other filled-pill convention (`bg-primary` solid fill, used by the
Feed page's "Apply" button) — this one reads as an extension of the QR
code's own glow immediately above it rather than a generic site button.

## LoginModal portal and containing-block gotcha

`LoginModal` renders via a React `createPortal` to `document.body`, not
inline where it's mounted. It's rendered from inside `AccountMenu`, which
sits inside a header wrapper with a CSS `transform` (`-translate-y-1/2`,
for vertical centering) — and *any* ancestor with a `transform` (or
`filter`/`perspective`/`will-change: transform`/`contain`) creates a new
containing block for `position: fixed` descendants. Before the portal, the
modal's `fixed inset-0` backdrop sized itself against that 36px-wide
transformed wrapper instead of the viewport, rendering as a tiny misplaced
box instead of a full-screen overlay — confirmed live
(`getBoundingClientRect()` returned `{width: 36, height: 36}`, matching the
icon bubble exactly), not something static review could see. The portal
lives inside `LoginModal` itself (not in `AccountMenu`, its one current
caller) specifically so any *future* caller is safe by construction too,
regardless of what ancestor wrapper it's mounted inside.

Correction, confirmed the hard way in the mobile-search work: a transformed
ancestor creates a new containing block for `position: absolute`
descendants too, not just `fixed`/`sticky` ones (the original note above
under-scoped this). `AccountMenu`'s own "Signed in" dropdown (`position:
absolute`, not portaled) went off screen at *every* viewport width for
exactly this reason once the account/arrow crossfade wrapper briefly
included a Framer `scale` animation — `scale` writes an inline `transform`,
which retargeted the dropdown's containing block to that small, animating
wrapper instead of letting it resolve further out. Fixed by dropping
`scale` from that crossfade (opacity-only now), not by portaling — but the
general lesson is: before adding *any* `transform` (including one that
arrives via a Framer `animate`/`initial`/`exit` prop, not just a literal
`transform` CSS property) to an element that has `position: absolute` or
`position: fixed` descendants anywhere inside it, check whether those
descendants' positioning math still resolves where it's supposed to.

## LogoSwitcher: five modes, each its own theme

`LogoSwitcher` (`frontend/src/components/layout/logo-switcher.tsx`) replaced
the old plain logo link and header mode-toggle in one redesign
(the internal design notes),
originally as a press-and-hold gesture: a quick tap navigated to the active
mode's dashboard, holding past 180ms opened a small glass drawer below the
logo listing the other visible mode(s), release-over-a-row switched. Task 15
retired that gesture wholesale — mode switching now lives in the header's
click-driven `.modes` pill row (`header.tsx`), one link per visible mode.
`LogoSwitcher` itself is back to being just the wordmark link: a click
navigates to the active mode's dashboard, same as a quick tap always did.

Mode data lives in `frontend/src/lib/modes.ts` (`MODES`, `getVisibleModes`,
`getActiveMode`, `getDashboardPath`). As of issue #226 there were three
modes; two more (Gems, Secret Access) were added afterward. In switcher
order: **Obsidian** (`/obsidian`, green), **Stocks** (`/stocks`,
ember orange, admin-only), **Gems** (`/gems`, azure blue, admin-only, no
feed page), **Admin** (`/admin/*`, violet purple, admin-only), **Secret
Access** (`/secret`, gated independently via `requiresSecretAccess`, not
`adminOnly`). Admin's `dashboardPath` is a plain `/admin` prefix for
`getActiveMode`'s matching purposes, but its actual link target depends on
owner vs. delegated-admin (`/admin/logins` vs `/admin/tracking`) — that's
what `ModeDef.resolveDashboardPath` / `getDashboardPath()` exist for; every
other mode just uses its plain `dashboardPath`.

The bare `/` route redirects to `/obsidian` (`App.tsx`'s index route) rather
than being an unprefixed alias for it — issue #225, matching how Stocks
already lived under its own prefix. Every internal link that used to point
at `/token/:ticker`, `/player/:username`, or `/feed` now needs the
`/obsidian` prefix; `header.tsx`'s own Dashboard/Feed nav-pill links
deliberately exclude the Admin mode from their `getActiveMode` computation
(`browsingModes` filters it out) since Admin isn't a Dashboard/Feed browsing
mode — it has its own `AdminTabs` nav inside the page — so that nav pill
falls back to Obsidian while on any `/admin/*` route, same as it always has
for `/about`.

### How per-mode tinting works (rewritten for the redesign)

**This section previously documented a per-mode class system that no longer
exists.** Until the redesign, every mode carried its own hardcoded pair of CSS
classes: a `.panel-ember` / `.panel-violet` / `.panel-azure` / `.panel-pearl`
border-and-glow tint applied by hand to each page's `Panel`s, plus an
`.instrument-field--stock` / `--admin` / `--gems` / `--secret` modifier
toggled in `layout.tsx`. Adding a mode meant writing two more near-identical
rules and then remembering to sprinkle the panel class across every route
that belonged to that mode — a grep at redesign time found **21** files doing
so, and several out-of-scope pages had drifted into missing it entirely.

All eight of those classes are **deleted**. Tinting is now one variable:

- `.room` (`position: relative`) wraps the routed page. `layout.tsx` sets
  `--mode-accent` from the active mode's `accentVar` on the wrapper *around*
  Header/main/Footer, not on `.room` itself. That is the only per-mode thing
  anyone writes. It lives one level up deliberately: `Header` is a sibling
  of `<main className="room">`, so a room-scoped declaration left every CSS
  `--mode-accent` consumer in the header (search-pill hover glow, wordmark
  dot, header `.glass` accent bleed) resolving to the `:root` Obsidian
  fallback in every mode — while `header.tsx`/`account-menu.tsx`, which read
  `accentVar` in JS, were correctly tinted. That split is the bug; keep the
  declaration above the header.
- `.room-field` is the ambient tint: two radials in
  `hsl(var(--mode-accent) / …)`, `position: absolute` with
  `inset: -120px -40% 40%` so it bleeds past the room's edges at the top but
  stays bounded rather than painting a page-tall layer.
- `.room-inner` holds the content at `z-index: 1` above the field.
- `.glass` — the single panel material — reads `--mode-accent` directly for
  its top-right accent bleed. A panel is therefore already the right color
  for whatever room it is in, with no per-page class at all.
- `:root` declares a `--mode-accent` fallback of `--accent-obsidian`, which
  is what anything rendered outside the shell wrapper resolves to — in
  practice just the loading intro, which sets its own anyway.

The accent tokens themselves still exist per mode (`--accent-obsidian`,
ember, violet, azure, pearl) and still follow the original "matched
vividness" idea — same s/l, hue varies — except Secret Access's pearl, which
is deliberately a quiet near-white rather than a saturated hue, matching
that mode's tucked-away register. `AdminTabs`' active pill still uses the
mode accent rather than the neutral `bg-foreground` other nav items use.

Consequence worth remembering: **a new mode needs an accent token and a
`ModeDef`, and nothing else.** If you find yourself writing a `.panel-<hue>`
rule, you are re-adding the system the redesign removed.

About (issue #232) moved out of the nav pill entirely — it's now a small
underlined link in `Footer`, next to the "data collected since" line, at
the same quiet register. While actually on `/about`, `header.tsx` swaps the
whole Dashboard/Feed `nav` pill for a single circular glass back button
(`navigate(-1)`) instead, so the page reads as a separate, tucked-away
destination rather than a peer of Dashboard/Feed.

**Mobile drag gotcha (historical — the gesture it describes is gone as of
Task 15's click-pill nav, kept for the general lesson):** the drawer that
used to open during LogoSwitcher's hold-drag gesture was a sibling of the
logo `<Link>`, not a descendant — the no-select/no-touch-callout styling
originally lived only on the `Link` itself, so dragging down onto a drawer
row (e.g. "Stocks") let mobile browsers start a native text selection on
that row's label, since nothing there had ever told them not to. Fixed at
the time by moving `userSelect`/`WebkitUserSelect`/`touchAction`/
`WebkitTouchCallout` up to the wrapper div that contained both the link and
the drawer. The durable lesson: add the `-webkit-` prefixed
`WebkitUserSelect` alongside the standard `userSelect` on anything doing
this kind of gesture-suppression — some mobile Safari versions only honor
the prefixed form.

## PriceGlowChart's tight Y-domain

The vendored `AreaChart`/`time-series-chart-shell.tsx`'s Y-axis always
floored at 0 whenever the data was non-negative — fine for a stacked
composition chart, but it flattened a price that only moves within a small
band relative to its absolute value (e.g. 14-17 against a 0-20 floor) into
a nearly-flat line, hiding real movement (issue #223). Added an opt-in
`tightYDomain` boolean, threaded through `AreaChart` →
`time-series-chart-shell.tsx`'s `resolveTimeSeriesYDomain` — when set (and
the data's min is non-negative), it pads 5% around the data's own min/max
instead of flooring at 0, clamped to never go below 0 itself (prices can't
be negative). `PriceGlowChart` passes it on unconditionally; the other two
`AreaChart` callers (`wealth-tiers-chart.tsx`, `liquidity-area-chart.tsx`)
don't, since they're stacked totals where the 0 floor is correct.

## The 2026-08-24 redesign pass

The redesign is a whole-system visual rebuild, not a page-by-page restyle. Spec:
the internal design notes; plan:
the internal design notes.

### The mockup is the source of visual truth

A single approved HTML mockup defines the system (kept outside the repo).

Where the mockup and a written value disagree, the mockup wins — its numbers
(the `blur(26px) saturate(165%)` on `.glass`, the 24px panel radius, the
72px grid, the type sizes) are exact, not approximations, and should not be
"tuned" without a fresh round of mockup comparison. Note the mockup is a
static illustration of the Obsidian dashboard: it shows an idealized topbar
(a row of mode pills) rather than this app's real `LogoSwitcher` +
Dashboard/Feed nav, and its hero meta row shows figures the live app doesn't
have. Match its *material and typography*, not its information architecture.

### Hero typeface reversal

See the Typography section above. Short version: the "hero price digits are
the one sans exception" rule existed only because `font-display` used to be
a system stack that read badly at 100px. `font-display` is now self-hosted
Archivo, the hero is `font-display` weight 900, and the exception is gone
for good.

### Hover convention: lift only

Panels, tiles, nav items and tabs animate `translateY` on hover — no
rotation, no scale, anywhere. There is exactly **one** exception, and it is
deliberate: the logo mark in `logo-switcher.tsx` does
`group-hover:rotate-90 group-hover:scale-[1.07]`. It is a mark, not a
surface, and the rotation is what signals the logo is interactive. Don't
generalize it.

### `background-clip: text` on the hero gradient (SUPERSEDED — technique retired)

**This entire section is historical.** The hero price no longer uses
`background-clip: text` at all — it's a flat `color` now (see "The 2026-08-24 redesign pass, continued" below). Despite everything below having been
genuinely verified at the time, the exact class of bug this section
documents fighting off (a repaint failure that renders a digit invisible)
recurred anyway during the later follow-on round — reproducible in the
owner's own browser, not reproducible in a fresh headless-Chromium check,
root cause never pinned down. Two confirmed recurrences of the same failure
mode across two different implementations is the actual lesson: **treat
`background-clip: text` as unsafe for this app's animated/per-character
text, full stop, regardless of how much verification a given attempt
survives.** Nothing in the app uses it live anymore (a grep for
`backgroundClip`/`background-clip` today only turns up comments telling
this story). The material below is kept purely as a record of exactly what
was tried and verified, in case anyone is ever tempted to try it a third
time.

The hero price used a real `background-clip: text` gradient (not a solid
fill) for one stretch of the redesign, and it survived live verification — including a genuine settled-value
digit roll, which is the case the known repaint bug actually manifests in.
No fallback was needed. Three things were fixed along the way and all matter
(the first two are genuinely separate bugs, despite both showing up as
"the digits look wrong"):

- **Glyph shearing (clipped right edge).** A clipped background only paints
  inside its own padding box, and the hero's `letter-spacing: -0.085em`
  makes each character's box *narrower* than the glyph drawn in it — so the
  right edge of every digit got sheared off (confirmed live in Chrome at
  70px type: 43.8px of ink against a 40.7px box, ~3px missing per digit).
  The fix is `CLIP_BLEED` in `gradient-digit-roll.tsx`: `paddingInline`
  widens the paint box and a matching negative `marginInline` hands the
  width straight back, so tracking, advance width and centering are
  unchanged. Horizontal only — the gradient is vertical, so inline padding
  can't shift it, whereas block padding would. This is a letter-spacing
  problem, not a gradient-angle one; the component's own comment is the
  authority.
- **Per-character gradient angle.** Separately: the gradient is applied
  per-character (each digit span carries its own
  `background`/`background-clip`), which is what makes the roll animation
  safe. That only composes correctly at a `180deg` gradient angle — a
  tilted angle (an earlier `178deg`/`176deg` pass) makes each character's
  paint box sample a slightly different slice, so adjacent digits no longer
  share one continuous ramp. Keep it at 180deg.
- **Stray ancestor transforms.** `background-clip: text` will not reliably
  repaint through an *active* ancestor transform. `dashboard.tsx` therefore
  scopes `layoutId` to only the one mount that is genuinely taking a hand-off
  from the loading intro — passing it on every mount left Framer Motion with
  a prior hero position to animate from on ordinary navigation, and that
  transform alone was enough to blank a digit. Before adding any transform
  (Framer `layout`/`layoutId` included) around the hero, assume it can break
  the gradient until proven otherwise.

**Open residual risk:** all of this was verified on Chromium only. The
original incident this defends against was recorded specifically against
WebKit/mobile Safari, and WebKit verification was blocked in the sandbox the
redesign ran in (no screen-recording permission). A manual spot-check of the
hero — cold load *and* a live price tick — in real Safari and on iOS is
still outstanding.

### Overflow audit and portalled tooltips

`.glass` sets `overflow: hidden` (the slab's gradients need it), which clips
any overlay rendered as a *descendant*. The audit found far fewer casualties
than expected: `EntitySearch`, `AccountMenu` and `StretchBadge` all render
their overlays as **siblings** of the `.glass` element rather than children,
and `DateRangeFilter` portals via MUI's `Popper`, so none of them were
affected. The genuine casualty was `InfoTooltip` / `DetailsTooltip` inside
`Panel`; both now portal to `document.body`. The cost of that fix, recorded
here so it isn't mistaken for a bug: `InfoTooltip` lost its opacity fade and
now hard-mounts/unmounts. Before adding any new overlay inside a `.glass`
panel, check whether it is a descendant, and portal it if so.

### `--obsidian-600` is the one extrapolated color

The mockup ships a four-step ground ramp; production needs five rungs
(`--border` and `--chart-grid` both want a step the mockup doesn't define).
`--obsidian-600` (`223 24% 22%`) is that fifth rung, placed on prod's own
+6L/−3S ramp spacing rather than picked from the mockup. It is the **only**
color in the system with no mockup provenance, so it is the one value free to
be nudged on taste without breaking fidelity to the design. Everything else
in the ramp is mockup-exact.

### Sticky table headers on a translucent slab

A sticky `<th>` has to be opaque — it occludes rows scrolling under it.
`SortableTh` used `bg-card` for that, which was invisible pre-redesign because
the panel behind it was the same flat `--card`. The redesign's panels are the
translucent `.glass` slab, several stops lighter at the top where the header
sits, so `--card` began painting a visibly darker rectangle across the
panel. It now uses `--obsidian-700`, which is in the slab's own tonal range.
A flat color can never match the slab exactly (the slab is a gradient plus a
per-room accent bleed over a blurred backdrop), so the goal here is "reads as
part of the panel," not a pixel match.

### The landing and upgrade pages leave the redesign's hero behind

These two routes (`routes/landing.tsx`, `routes/upgrade.tsx`) no longer use
the redesign hero recipe or `Panel`'s boxed title-bar card. Both now open on a
generative canvas backdrop (`components/price-tape.tsx`) veiled by a
gradient, with the content laid out as bare bordered surfaces instead of
cards: a two-column hero whose right column is a full-height glass panel, a
horizontal auto-scrolling spec marquee on landing, and a single "ledger"
pricing table on upgrade. This was approved directly by the owner through
several rounds of static-HTML mockup iteration and is deliberately **scoped
to these two pages**. It is not a revision of the redesign direction for the
dashboard, detail, or admin routes, which keep the mockup as their source of
visual truth.

Three details worth not re-litigating:

- **The right-hand panels stretch, they don't hug.** On both pages the grid
  is `align-items: stretch`, the panel is `height: 100%`, and its rows are
  distributed with `justify-content: space-evenly`, so the panel spans from
  the top of the headline to the bottom of the last left-column element. An
  earlier pass let the panel size to its own content and it read as a
  floating chip next to a tall headline. Keep the stretch.
- **The "Best value" badge is inline, not a corner tag.** The first mockup
  positioned it absolutely in the row's top-right corner, where it visibly
  collided with the price text. It now sits inline next to the duration
  label.
- **The landing ticker panel shows real data, from one purpose-built public
  route.** The mockup's fake ticker symbols and deltas were never shippable:
  invented symbols would read as real tokens, and this economy has no
  directory endpoint to check them against. An interim design used blurred
  placeholder bars instead; the owner asked for real numbers, so
  `/api/public/landing-stats` was added as a second, deliberately narrow
  exception to `app.py`'s `_require_login_for_api` gate (alongside
  `/api/auth/*`). It returns only a snapshot count, the collection start
  date, and five top tokens' ticker/price/1d change, reusing the same
  `_heatmap_cache` the authed dashboard heatmap already computes.
  `/api/status` was deliberately NOT reopened for this: it carries
  `refund_health()` payments-ops fields and a whole raw snapshot row. The
  rows still pad to a fixed count so loading, empty, and full responses lay
  out identically, and the 1d change uses `heatmapGlow()`, the app's normal
  red/green momentum convention.

`PriceTape` strokes its lines in the room's own `--mode-accent` rather than
introducing a second decorative hue, skips its `requestAnimationFrame` loop
entirely under `prefers-reduced-motion` (drawing one static frame instead),
and tears down both its loop and its `ResizeObserver` on unmount, since it
mounts and unmounts on ordinary navigation. The landing marquee's
reduced-motion fallback lives in `landing.tsx` (render one copy of the list,
drop the animation class) rather than in CSS: this file's global
`prefers-reduced-motion` block only clamps `animation-duration`, which would
snap the strip to its `translateX(-50%)` end state and park it there with the
duplicate copy visibly offset.

## The refined pass (2026-10 luxury refresh)

Brief: make the site feel expensive and serious -- a private-wealth desk, not
a trading-floor arcade. An earlier proposal scoped a direction
(the internal design notes, proposing
a new jade/ivory palette); the owner instead approved a canvas mockup
whose thesis is *subtraction, not a new palette*: base-palette tokens, momentum
red/green and every mode accent are unchanged.

- **Glass is scarce.** `.glass` lost its per-room accent bleed and heavy
  specular stack; it is a quiet two-step slab now. `Panel` defaults to
  `surface="rule"` (title, a neutral `.rule` hairline, content on the page
  ground). Only the focal history chart on each page passes
  `surface="glass"` (Token/Stock/Gem detail Price History, Player Portfolio
  History, Gem Overview Price Index; Dashboard/Stock Overview wrap their chart
  in a raw `.glass` div). `StatLedger` is hairline-topped cells, not tiles.
- **Weight moved from titles to figures.** `.h-section`/`.h-panel` are
  Archivo 500 sentence case (was 900/850 uppercase); bold Archivo card titles
  were lowered to 600; hero digits and stat values are regular weight; the hero
  delta is plain momentum-colored text (no tinted pill/glow) and the eyebrow is
  a mono caption with a plain accent dot.
- **Selection is an ivory wash + accent hairline.** `.tab[aria-selected]`, the
  header shelf's sliding pill, the mode row's active pill, heatmap/timeframe
  sliding pills and settings/holder toggles no longer fill with
  `--mode-accent` or glow. `ModeDef.navPillBgClass` was removed with it.
- **Ambient field** is one neutral overhead radial; `.instrument-grid` is
  gone and `.room-field`'s per-mode tint is ~40% of its old strength.
- **Watermarks** (hero `watermark` prop, Upgrade's PRO) are hairline outlines
  (`-webkit-text-stroke`, transparent fill) -- not `background-clip: text`,
  which stays retired.
- **Logo**: the Pulse Tick path is stretched 1.75× vertically about its own
  centre (owner pick from a 1.0/1.25/1.5/1.75 comparison), drop-shadow glow
  removed; wordmark is a single Archivo 600 line. The favicon copies
  in `index.html` and `templates/error.html` carry the same path.
- **Landing/Upgrade** keep their PriceTape composition but take the lighter
  type; the landing CTA is ivory-on-ink instead of a glowing green pill and
  Upgrade's plan bars are 2px ivory rules.
- **Squared corners (follow-up).** Fully rounded pills read consumer/playful;
  the owner approved squaring them to one scale: 5px chips/badges, 7px grouped
  controls (tabs, toggles, shelf/heatmap/timeframe sliding pills), 10px
  standalone buttons, inputs and the search field, 14px header vessel, 20px
  panels. Circles stay only for icon-only buttons (account, star, back),
  status dots and bar tracks. Squaring the vessel exposed a latent
  `buildVesselPath()` bug: each mode-row end was a single top-to-bottom arc,
  which only fits when the radius is half the row height -- with the 14px
  cap (already used below `sm`) SVG stretched it into a semicircle that
  bulged ~7px outside the vessel. Ends are now two quarter-arcs joined by a
  straight side (identical output at full-pill radius).
- **`rounded-lg/md/sm` were secretly pills.** `tailwind.config.js` mapped them
  to shadcn's `var(--radius)` (1.25rem) → 20/18/16px, so every small input,
  select, button and tooltip using them (63 sites, e.g. Feed filters and the
  Testing tab's controls) rendered as a pill. They now map straight onto the
  corner scale (lg 10px, md 7px, sm 5px) and the unused `--radius` token is
  gone. The market heatmap is pinned explicitly (`rounded-[18px]` tiles, so
  small tiles stay circles; `rounded-full` legend dots) to keep its look.
- **Market heatmap refresh.** Tiles are 4px-cornered with 2px gaps (was
  18px, which turned the tail into circles), ticker labels are mono 500 like
  every other ticker, and the magnitude-scaled neon outer glow is gone
  (`tileStyle` is a flat momentum fill; the popped card keeps only a neutral
  lift shadow). The long unlabelable tail folds into one "+N more" tile
  (`foldTail`, top 40 desktop / 20 phone, ranked by the active lens) pinned
  last in squarify order, stating its share of liquidity; clicking it
  expands the full map in place, with a "Show top N only" control to fold
  back.

## Phone mode picker and shelf signposts (#565)

Below `sm`, when the session has more than one mode, the mode row is a single
full-width button naming the current mode in full ("Stock Terminal · 5 more").
It opens a two-column grid of every mode, with labels, inside the same vessel.
The grid is a disclosure: `aria-expanded`, plus `aria-controls` while the grid
exists. Escape closes it and returns focus to the button. An outside pointer
closes it. Its open state is keyed to the path it was opened on, so any
navigation closes it. While the grid is open, the shelf is `hidden`, not
unmounted, so the vessel drops to a plain bar. With the picker, the phone
vessel spans the row, because the button is full-width and nothing in it is
sized to the mode. A single-mode session keeps the old content-hugging pill.
Desktop keeps the labeled row. The owner rejected wrapping the shelf onto a
second line. It stays one line at every width: a chevron covers whichever
edge has more tabs (pointer-only, `tabIndex=-1`, since the tabs are already
focusable links), and the active tab is centred after navigation and while
fonts and measurements settle. Position dots were mocked and left out.

## Stock candles (2026-12-24)

- Line is the default; the last choice is kept in localStorage per device.
- TradingView's library was the owner's pick over a vendored Bklit candlestick,
  for its built-in panning, zooming and stacked panels. The owner wanted the
  credit as subtle as possible: logo off, notice and link on the Stocks About page.
- The canvas cannot read CSS variables, so `candle-chart.tsx` resolves tokens to
  plain colors first. Overlays keep the zoom; a new window or size resets it.
- No RSI or MACD, by the owner's choice. On Obsidian, the ELIX chart's candles
  are free for all users; token candles stay Pro with the rest of that panel
  (owner, 2026-12-24).

## Daily box on stock candles (2026-12-24)

- Normal stocks jump at 00:00 UTC, then hold a range until the next midnight. The
  box is the 01:00-08:00 range, held for the rest of the day; the owner picked it
  over a whole-day box because it shows only what was known then, breaks included.
- Off by default, stocks only, 1h and 4h candles. No box over 8%, which leaves out
  most penny-stock days. Dashed lines mark 5% either side of the midnight open,
  where 14 of the 21 stocks usually stall (observed, not a confirmed game rule);
  `dailyLimits` hides them for a stock whose own history does not fit. It is not a trade signal: the edge is still a paper test.
