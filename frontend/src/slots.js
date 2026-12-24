// The day as the venue cuts it: half-hour slots from 09:00 to 19:00. Pure arithmetic on
// wall-clock text ("09:30") and minutes since midnight; nothing here looks at the browser's zone.
import { addDays } from './venueClock';

export const SLOT_MINUTES = 30;
export const OPENS = 9 * 60;
export const CLOSES = 19 * 60;
export const MAX_SLOTS_PER_BOOKING = 8;   // four hours, the API's own limit
export const HORIZON_DAYS = 14;           // a booking may start at most this many days ahead

const pad = (n) => String(n).padStart(2, '0');

export const toMinutes = (time) => {
  const [hours, minutes] = time.split(':').map(Number);
  return hours * 60 + minutes;
};

export const toTime = (minutes) => `${pad(Math.floor(minutes / 60))}:${pad(minutes % 60)}`;

export const SLOT_TIMES = Array.from(
  { length: (CLOSES - OPENS) / SLOT_MINUTES },
  (_, index) => toTime(OPENS + index * SLOT_MINUTES),
);

// When a run of `count` slots starting at `time` ends.
export const endOf = (time, count = 1) => toTime(toMinutes(time) + count * SLOT_MINUTES);

// The start and end the API expects for `count` slots from `time` on `date`.
export function appointment(date, time, count = 1) {
  return { startTime: `${date}T${time}:00`, endTime: `${date}T${endOf(time, count)}:00` };
}

// "1 h 30 min" for three slots.
export function lengthText(count) {
  const minutes = count * SLOT_MINUTES;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  if (!hours) return `${rest} min`;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

// The slot times of `date` covered by the bookings in `bookings` that hold `spaceId`.
// A booking holds its room while it is confirmed or checked in.
export function heldTimes(bookings, spaceId, date) {
  const times = [];
  for (const booking of bookings || []) {
    if (booking.spaceId !== spaceId) continue;
    if (booking.status !== 'confirmed' && booking.status !== 'checked_in') continue;
    if (!booking.startTime || booking.startTime.slice(0, 10) !== date) continue;
    const from = toMinutes(booking.startTime.slice(11, 16));
    const to = toMinutes((booking.endTime || booking.startTime).slice(11, 16));
    for (let minute = from; minute < Math.max(to, from + SLOT_MINUTES); minute += SLOT_MINUTES) {
      times.push(toTime(minute));
    }
  }
  return times;
}

// One cell per slot of `date`, each with what it is right now:
//   past   it has ended (a slot in progress can still be booked, so it is not past)
//   mine   the viewer holds it
//   held   just freed and being offered to the waitlist
//   taken  somebody holds it
//   free   anyone can book it
// `now` is the venue's clock ({ date, minutes }). `current` marks the slot the clock is in.
export function cellStates({ date, booked = [], held = [], mine = [], now }) {
  const taken = new Set(booked);
  const offered = new Set(held);
  const own = new Set(mine);
  return SLOT_TIMES.map((time) => {
    const start = toMinutes(time);
    const end = start + SLOT_MINUTES;
    const over = date < now.date || (date === now.date && end <= now.minutes);
    const current = date === now.date && start <= now.minutes && now.minutes < end;
    let state = 'free';
    if (over) state = 'past';
    else if (own.has(time)) state = 'mine';
    else if (offered.has(time)) state = 'held';
    else if (taken.has(time)) state = 'taken';
    return { time, state, current };
  });
}

// How many slots a booking starting at cells[index] may cover: the free cells in a row from
// there, and no more than `cap`.
export function freeRun(cells, index, cap = MAX_SLOTS_PER_BOOKING) {
  let count = 0;
  while (index + count < cells.length && cells[index + count].state === 'free' && count < cap) count += 1;
  return count;
}

// Where the keyboard goes from cells[index] when it moves by `step` cells: the nearest cell in
// that direction that has not passed, or where it was when there is none.
export function stepFrom(cells, index, step) {
  const direction = Math.sign(step);
  let target = index + step;
  while (target >= 0 && target < cells.length && cells[target].state === 'past') target += direction;
  return target >= 0 && target < cells.length ? target : index;
}

// The first day worth showing: today, or tomorrow once today's last slot has ended.
export function firstOpenDay(now) {
  return now.minutes < CLOSES ? now.date : addDays(now.date, 1);
}

// The next slot to begin: later today, or the first one tomorrow.
export function upcomingSlot(now) {
  const next = SLOT_TIMES.find((time) => toMinutes(time) >= now.minutes);
  return next ? { date: now.date, time: next } : { date: addDays(now.date, 1), time: SLOT_TIMES[0] };
}

const DATE = /^\d{4}-\d{2}-\d{2}$/;

// The day and slot a link asks for (?date=2026-04-20&time=14:30), kept only if the day can
// still be booked and the time is a slot of the grid. A link's time without a usable day is
// dropped with it.
export function requestedSlot(params, now) {
  const date = params.get('date') || '';
  const time = params.get('time') || '';
  const last = addDays(now.date, HORIZON_DAYS);
  if (!DATE.test(date) || date < now.date || date > last) return { date: '', time: '' };
  return { date, time: SLOT_TIMES.includes(time) ? time : '' };
}
