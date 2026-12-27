import { createTheme } from '@mui/material/styles';

// Scoped MUI theme for the one place this app uses real MUI components
// (the Feed page's timeframe range calendar -- see
// components/panels/date-range-filter.tsx). This app otherwise
// deliberately avoids a real component-library dependency (Bklit is
// vendored by hand for exactly that reason, see docs/frontend-design-notes.md) -- MUI is a
// confirmed, scoped exception here because its free DateCalendar is what
// makes an arbitrary from/to range practical (MUI's real range-picker
// component is Pro-licensed, so the range-selection logic itself is
// hand-built on top of this free primitive -- see date-range-filter.tsx).
// This theme exists so it reads as part of the rest of the UI
// rather than a foreign widget dropped on top of it -- values are the
// same HSL tokens as src/index.css's :root, just resolved to literal
// hsl() strings since MUI's theme can't read CSS custom properties for
// its own internal color math (contrast text, hover states, etc).
export const muiTheme = createTheme({
  palette: {
    mode: 'dark',
    background: {
      default: 'hsl(228 33% 3%)', // --obsidian-950
      paper: 'hsl(226 29% 9%)', // --obsidian-800
    },
    primary: {
      main: 'hsl(137 65% 55%)', // --palette-500
      contrastText: 'hsl(228 33% 3%)', // --obsidian-950
    },
    text: {
      primary: 'hsl(228 38% 95%)', // --parchment-100
      secondary: 'hsl(225 15% 58%)', // --haze-400
    },
    divider: 'hsl(223 24% 22%)', // --obsidian-600
  },
  shape: {
    borderRadius: 12,
  },
  // Mono, not Manrope -- the trigger pill this calendar opens from
  // (date-range-filter.tsx's `font-mono` trigger button) and every other
  // numeric readout in the app (`.font-mono` in tailwind.config.js) use
  // IBM Plex Mono; a calendar is almost entirely numbers (day/year
  // grids), so leaving it on MUI's/the theme's base sans read as a
  // different typeface from the rest of the app despite technically
  // matching the (unused-here) Manrope body font.
  typography: {
    fontFamily: '"IBM Plex Mono", "SF Mono", monospace',
  },
  components: {
    MuiPaper: {
      styleOverrides: {
        root: {
          backgroundImage: 'none',
          border: '1px solid hsl(223 24% 22% / 0.6)',
        },
      },
    },
    MuiOutlinedInput: {
      styleOverrides: {
        root: {
          borderRadius: 8,
        },
        notchedOutline: {
          borderColor: 'hsl(223 24% 22%)',
        },
      },
    },
  },
});
