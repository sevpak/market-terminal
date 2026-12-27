import { createContext, useContext, useEffect, useRef, useState } from 'react';
import { ThemeProvider } from '@mui/material/styles';
import Popper from '@mui/material/Popper';
import ClickAwayListener from '@mui/material/ClickAwayListener';
import { LocalizationProvider } from '@mui/x-date-pickers/LocalizationProvider';
import { AdapterDayjs } from '@mui/x-date-pickers/AdapterDayjs';
import { DateCalendar } from '@mui/x-date-pickers/DateCalendar';
import { PickerDay, type PickerDayProps } from '@mui/x-date-pickers/PickerDay';
import dayjs, { type Dayjs } from 'dayjs';
import { muiTheme } from '@/lib/mui-theme';

interface FeedRangeFilterProps {
  since: string;
  until: string;
  onChange: (since: string | null, until: string | null) => void;
}

// Formats the trigger pill's label from committed since/until. While this
// component always commits both together (see RangeCalendarPopoverBody's
// commit() below), feed.tsx sets since/until as two independent URL params,
// so a caller can land here with only one set -- that's still an active
// filter and must not render as the empty placeholder. since/until spanning
// exactly one calendar day (local time) renders as a single date; anything
// wider renders as a range.
function formatRangeLabel(since: string, until: string): string | null {
  if (!since && !until) return null;
  const start = since ? dayjs(since) : null;
  const end = until ? dayjs(until) : null;
  if (start && end) {
    return start.isSame(end, 'day') ? start.format('MMM D') : `${start.format('MMM D')} – ${end.format('MMM D')}`;
  }
  if (start) return `From ${start.format('MMM D')}`;
  return `Until ${end!.format('MMM D')}`;
}

interface RangeSelectionContextValue {
  rangeStart: Dayjs | null;
  rangeEnd: Dayjs | null;
  hoverDay: Dayjs | null;
  onRangeDayClick: (day: Dayjs) => void;
  onRangeDayHover: (day: Dayjs | null) => void;
}

const RangeSelectionContext = createContext<RangeSelectionContextValue | null>(null);

function useRangeSelection(): RangeSelectionContextValue {
  const ctx = useContext(RangeSelectionContext);
  if (!ctx) throw new Error('RangeDay must be rendered inside RangeSelectionContext.Provider');
  return ctx;
}

// Renders one calendar cell. Reads the current selection from context
// rather than through DateCalendar's slotProps.day -- that prop is typed
// against plain PickerDayProps with no room for custom fields, so
// threading the selection through it would need an `any` cast; context is
// the standard way to pass data through a part of the tree (MUI's
// internal day-cell instantiation) this file doesn't control directly,
// and keeps this component's own prop type exactly PickerDayProps, so
// `slots={{ day: RangeDay }}` below needs no cast either.
//
// Start/end (or a single committed day) get a filled lime circle; days
// strictly between the two relevant endpoints -- the committed end if
// there is one, else the currently-hovered day as a live preview -- get a
// translucent connecting band with square (not round) edges. margin:0 and
// borderRadius:0 on in-range cells remove their own margin and rounding so
// they sit closer together than normal cells. A small gap (a few px)
// between adjacent in-range cells is expected and accepted, not something
// to adjust away.
function RangeDay(props: PickerDayProps) {
  const { day, ...other } = props;
  const { rangeStart, rangeEnd, hoverDay, onRangeDayClick, onRangeDayHover } = useRangeSelection();

  const previewEnd = rangeEnd ?? hoverDay;
  const lower = rangeStart && previewEnd ? (rangeStart.isBefore(previewEnd) ? rangeStart : previewEnd) : null;
  const upper = rangeStart && previewEnd ? (rangeStart.isBefore(previewEnd) ? previewEnd : rangeStart) : null;

  const isEndpoint = Boolean((rangeStart && day.isSame(rangeStart, 'day')) || (rangeEnd && day.isSame(rangeEnd, 'day')));
  const isInRange = Boolean(lower && upper && day.isAfter(lower, 'day') && day.isBefore(upper, 'day'));

  return (
    <PickerDay
      {...other}
      day={day}
      onClick={() => onRangeDayClick(day)}
      onMouseEnter={() => onRangeDayHover(day)}
      selected={isEndpoint}
      sx={{
        margin: isInRange ? 0 : undefined,
        borderRadius: isInRange ? 0 : undefined,
        backgroundColor: isInRange ? 'hsl(137 65% 55% / 0.16)' : undefined,
        '&.Mui-selected': {
          backgroundColor: 'hsl(137 65% 55%)',
          color: 'hsl(228 33% 3%)',
        },
        '&.Mui-selected:hover, &.Mui-selected:focus': {
          backgroundColor: 'hsl(137 65% 55%)',
        },
        '&.Mui-focusVisible': {
          outline: '2px solid hsl(137 65% 55%)',
          outlineOffset: 2,
        },
      }}
    />
  );
}

interface PopoverBodyProps {
  since: string;
  until: string;
  onChange: (since: string | null, until: string | null) => void;
  onRequestClose: () => void;
}

// Owns the actual range-selection state. Rendered only while the popover
// is open -- MUI's Popper unmounts its children entirely when `open` is
// false (default keepMounted={false}), so this component gets a fresh
// mount every time the popover opens, and the lazy useState initializers
// below naturally pick up the CURRENT since/until at that moment. This is
// what replaces a "re-sync on open" useEffect: there's nothing to
// re-sync, because opening the popover already is this component's
// entire mount lifetime.
function RangeCalendarPopoverBody({ since, until, onChange, onRequestClose }: PopoverBodyProps) {
  // since/until spanning exactly one calendar day means "committed single
  // day, ready to extend" (rangeEnd null); spanning more than one day
  // means "committed range" (both set, so the next click restarts -- see
  // handleDayClick).
  const [rangeStart, setRangeStart] = useState<Dayjs | null>(() => (since ? dayjs(since) : null));
  const [rangeEnd, setRangeEnd] = useState<Dayjs | null>(() => {
    if (!since || !until) return null;
    const s = dayjs(since);
    const u = dayjs(until);
    return s.isSame(u, 'day') ? null : u;
  });
  const [hoverDay, setHoverDay] = useState<Dayjs | null>(null);

  function commit(start: Dayjs, end: Dayjs) {
    onChange(start.startOf('day').toISOString(), end.endOf('day').toISOString());
  }

  // Selection is purely local state until Apply -- no click here commits
  // (i.e. calls onChange) or closes the popover anymore. Previously the
  // very first click already committed a single-day filter (an immediate
  // feed refetch before the user had even finished picking a range),
  // reported live as an unwanted "auto refresh upon first selection";
  // now nothing round-trips until handleApply below runs. A useful side
  // effect: Escape/click-away closing without committing was already true
  // before (nothing to undo, since commit only ever happened on click),
  // and stays true now for exactly the same reason -- backing out of an
  // in-progress selection this way still just discards it.
  function handleDayClick(day: Dayjs) {
    if (rangeStart && rangeEnd) {
      // A range is already selected -- this click starts a new one.
      setRangeStart(day);
      setRangeEnd(null);
      return;
    }
    if (rangeStart && !rangeEnd) {
      if (day.isSame(rangeStart, 'day')) {
        // Same day clicked again -- nothing to extend/change.
        return;
      }
      const start = day.isBefore(rangeStart) ? day : rangeStart;
      const end = day.isBefore(rangeStart) ? rangeStart : day;
      setRangeStart(start);
      setRangeEnd(end);
      return;
    }
    // Nothing set yet -- first click of a fresh selection.
    setRangeStart(day);
    setRangeEnd(null);
  }

  function handleApply() {
    if (!rangeStart) return;
    commit(rangeStart, rangeEnd ?? rangeStart);
    onRequestClose();
  }

  const contextValue: RangeSelectionContextValue = {
    rangeStart, rangeEnd, hoverDay, onRangeDayClick: handleDayClick, onRangeDayHover: setHoverDay,
  };

  return (
    // w-fit, not a fixed w-[300px]: MUI's DateCalendar has its own
    // intrinsic width (320px, confirmed live via getBoundingClientRect --
    // not documented anywhere obvious) that a fixed 300px wrapper is
    // narrower than, so the calendar's own content -- the day grid's
    // rightmost column, "S" weekday header, etc. -- rendered past this
    // card's own right edge on *every* open, independent of where the
    // popover itself sits relative to the page (reported live as "pushed
    // right up against the right wall of the card... some elements go off
    // it", still true after the Popper positioning fix below, because
    // that fix only ever knew about this wrapper's declared box, not the
    // wider content silently overflowing past it uncontained -- `.glass`
    // sets no `overflow`). `w-fit` sizes this card to DateCalendar's own
    // natural width instead of guessing a pixel value that could drift out
    // of sync with a future MUI version's own default.
    <div className="glass glass-popover w-fit rounded-2xl p-3" onMouseLeave={() => setHoverDay(null)}>
      <LocalizationProvider dateAdapter={AdapterDayjs}>
        <RangeSelectionContext.Provider value={contextValue}>
          <DateCalendar autoFocus onChange={() => {}} slots={{ day: RangeDay }} value={rangeStart} />
        </RangeSelectionContext.Provider>
      </LocalizationProvider>
      <div className="flex items-center justify-end border-t border-white/10 pt-3">
        <button
          className="rounded-[10px] bg-primary px-4 py-1.5 font-mono text-xs font-semibold text-background transition-opacity disabled:cursor-not-allowed disabled:opacity-40"
          disabled={!rangeStart}
          onClick={handleApply}
          type="button"
        >
          Apply
        </button>
      </div>
    </div>
  );
}

export function FeedRangeFilter({ since, until, onChange }: FeedRangeFilterProps) {
  const [open, setOpen] = useState(false);
  const anchorRef = useRef<HTMLDivElement>(null);
  const openButtonRef = useRef<HTMLButtonElement>(null);

  // Escape closes the popover without discarding whatever was already
  // committed to since/until -- there's nothing left to commit on close,
  // every click already commits immediately. Also returns focus to the
  // trigger's open button, since Escape is a keyboard-driven close and the
  // user's focus should stay in the keyboard flow (contrast with
  // ClickAwayListener's onClickAway below, which deliberately does NOT
  // return focus -- a click-away means attention is already elsewhere).
  useEffect(() => {
    if (!open) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') {
        setOpen(false);
        openButtonRef.current?.focus();
      }
    }
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [open]);

  const label = formatRangeLabel(since, until);

  return (
    <ThemeProvider theme={muiTheme}>
      <div
        className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-secondary px-2 py-1.5 font-mono text-xs text-foreground"
        ref={anchorRef}
      >
        <button
          aria-expanded={open}
          aria-haspopup="dialog"
          aria-label="Filter by timeframe"
          className="inline-flex items-center gap-1.5"
          onClick={() => setOpen((v) => !v)}
          ref={openButtonRef}
          type="button"
        >
          <span className={label ? undefined : 'text-muted-foreground'}>{label ?? 'timeframe'}</span>
        </button>
        {label && (
          <button
            aria-label="Clear timeframe filter"
            className="text-muted-foreground hover:text-foreground"
            onClick={() => {
              onChange(null, null);
              setOpen(false);
            }}
            type="button"
          >
            &times;
          </button>
        )}
      </div>

      {/* Popper has no collision/boundary handling by default, so the
          fixed-width calendar below could render straight off the edge of
          its containing card with nothing pulling it back in.
          `boundary: 'viewport'` alone doesn't fix this -- Panel is a plain
          glass card with no `overflow` set, so popper.js's default
          `clippingParents` boundary search finds no actual CSS clipping
          ancestor between the trigger and the page and falls back to the
          viewport too, meaning the popover only gets pulled back once it
          nears the *browser window* edge, not the visually much narrower
          card. So the boundary is instead the trigger's own nearest
          `.glass` ancestor -- the `Panel` this filter row lives in (see
          feed.tsx) -- found via `closest()` rather than threaded down as a
          prop, since every current and likely future caller renders this
          same trigger-inside-a-glass-card shape.
          Getting the boundary right still wasn't enough on its own
          (reported live, still overflowing after the above): popper.js's
          `preventOverflow` only constrains the axis matching the
          placement's primary side by default (`mainAxis: true`) --
          for `placement="bottom-start"` that's *vertical* (bottom), so the
          *horizontal* overflow this bug is actually about needs
          `altAxis: true` explicitly, or the modifier silently only ever
          adjusts the axis this bug was never about. `flip` falls back to
          opening upward/rightward if there's truly no room below-left even
          within that card. */}
      <Popper
        anchorEl={anchorRef.current}
        modifiers={[
          {
            name: 'preventOverflow',
            options: { altAxis: true, boundary: anchorRef.current?.closest('.glass') ?? 'clippingParents', padding: 8 },
          },
          { name: 'flip', options: { fallbackPlacements: ['bottom-end', 'top-start', 'top-end'] } },
        ]}
        open={open}
        placement="bottom-start"
        style={{ zIndex: 50 }}
      >
        <ClickAwayListener onClickAway={() => setOpen(false)}>
          <div className="mt-2">
            <RangeCalendarPopoverBody
              onChange={onChange}
              onRequestClose={() => setOpen(false)}
              since={since}
              until={until}
            />
          </div>
        </ClickAwayListener>
      </Popper>
    </ThemeProvider>
  );
}
