// The venue's wall clock.
//
// Appointment times in this app ("2026-04-20T09:00:00") are the time on the wall at the venue,
// whatever zone the browser is in. To say which half hour is "now", or which day is "today",
// the page needs the venue's clock rather than the browser's. The zone must be the one the API
// was deployed with (VENUE_TIMEZONE there, same default here); VITE_VENUE_TIMEZONE overrides it
// for a build that serves another venue.
export const VENUE_TIMEZONE = import.meta.env.VITE_VENUE_TIMEZONE || 'America/Los_Angeles';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

const formatters = new Map();
function formatterFor(zone) {
  if (!formatters.has(zone)) {
    formatters.set(zone, new Intl.DateTimeFormat('en-CA', {
      timeZone: zone, hourCycle: 'h23',
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
    }));
  }
  return formatters.get(zone);
}

const pad = (n) => String(n).padStart(2, '0');

// What the venue's clock shows at `instant`: the date, the minutes since midnight, and the
// same as text.
export function venueNow(instant = new Date(), zone = VENUE_TIMEZONE) {
  const parts = {};
  for (const { type, value } of formatterFor(zone).formatToParts(instant)) parts[type] = value;
  const hour = Number(parts.hour) % 24;
  const minute = Number(parts.minute);
  const second = Number(parts.second);
  return {
    date: `${parts.year}-${parts.month}-${parts.day}`,
    minutes: hour * 60 + minute,
    time: `${pad(hour)}:${pad(minute)}`,
    seconds: `${pad(hour)}:${pad(minute)}:${pad(second)}`,
  };
}

// Calendar arithmetic on "YYYY-MM-DD" text. It goes through UTC so that no zone's clock change
// can skip or repeat a day.
export function addDays(date, count) {
  const day = new Date(`${date}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + count);
  return day.toISOString().slice(0, 10);
}

export function daysFrom(date, count) {
  return Array.from({ length: count }, (_, index) => addDays(date, index));
}

// The pieces of a date a calendar strip shows.
export function dayParts(date) {
  const day = new Date(`${date}T00:00:00Z`);
  return { weekday: WEEKDAYS[day.getUTCDay()], day: day.getUTCDate(), month: MONTHS[day.getUTCMonth()] };
}

// "Today", "Tomorrow", or "Wed 23 Dec".
export function dayLabel(date, today) {
  if (date === today) return 'Today';
  if (today && date === addDays(today, 1)) return 'Tomorrow';
  const { weekday, day, month } = dayParts(date);
  return `${weekday} ${day} ${month}`;
}

// The same without the relative words, for places that name the day in full.
export function dayName(date) {
  const { weekday, day, month } = dayParts(date);
  return `${weekday} ${day} ${month}`;
}

// A date with its year, for things that may be long ago: "23 Dec 2026".
export function fullDate(date) {
  const { day, month } = dayParts(date);
  return `${day} ${month} ${date.slice(0, 4)}`;
}
