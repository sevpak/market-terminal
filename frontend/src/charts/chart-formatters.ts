export const shortDateFmt = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
});

export const weekdayDateFmt = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
});

// Minute precision only (no seconds) -- the underlying data resolution
// (30s polls / 300s sweeps / 5-minute chart_points) makes seconds read as
// false precision. hourCycle: "h23" matches this app's 24hr convention.
// (hour12: false resolves to hour cycle h24 in en-US, showing midnight as
// "24:xx" instead of "00:xx" -- hourCycle must be set explicitly instead,
// and never alongside hour12, which would win and reintroduce the bug.)
export const weekdayDateTimeFmt = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

export const hmsTimeFmt = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

// `Intl.NumberFormat.prototype.format` is a bound getter -- safe to extract.
export const intFmt = new Intl.NumberFormat("en-US").format;
