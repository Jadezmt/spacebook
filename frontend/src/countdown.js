// The countdowns on a booking: until check-in opens, until it closes, until an offer runs out.
// Everything here compares instants (see bookingTimes.js), so the answer is the same in any zone.
import { checkInDeadlineOf, startOf } from './bookingTimes';

export const CHECKIN_EARLY_MINUTES = 10;   // check-in opens this long before the start
export const OFFER_MINUTES = 10;           // how long a waitlist offer is held, unless the booking says

const pad = (n) => String(n).padStart(2, '0');

// A length of time as a clock: "03:21", "1:12:04", and "2 d 5 h" once it is days away.
export function clockText(milliseconds) {
  const total = Math.max(0, Math.floor(milliseconds / 1000));
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  if (days) return `${days} d ${hours} h`;
  if (hours) return `${hours}:${pad(minutes)}:${pad(seconds)}`;
  return `${pad(minutes)}:${pad(seconds)}`;
}

// Where a confirmed booking stands with check-in at `now`:
//   before   check-in has not opened;      `left` runs down to the opening
//   open     it can be checked into;       `left` runs down to the deadline, `fraction` from 1 to 0
//   closed   the deadline passed without a check-in
//   done     checked in
// `clock` is `left` as it is shown; `text` is the whole sentence.
export function checkInStatus(booking, now) {
  if (booking.checkedIn || booking.status === 'checked_in') {
    return { phase: 'done', left: 0, fraction: 0, clock: '', text: 'Checked in' };
  }
  const opens = startOf(booking).getTime() - CHECKIN_EARLY_MINUTES * 60000;
  const closes = checkInDeadlineOf(booking).getTime();
  const at = now.getTime();
  if (at < opens) {
    const left = opens - at;
    return { phase: 'before', left, fraction: 0, clock: clockText(left), text: `Check-in opens in ${clockText(left)}` };
  }
  if (at <= closes) {
    const left = closes - at;
    const fraction = closes > opens ? Math.min(1, left / (closes - opens)) : 0;
    return { phase: 'open', left, fraction, clock: clockText(left), text: `Check in within ${clockText(left)}` };
  }
  return { phase: 'closed', left: 0, fraction: 0, clock: '', text: 'Check-in closed' };
}

// How long a waitlist offer is still held, and how much of its time is left.
export function offerStatus(booking, now) {
  const expires = new Date(booking.offerExpiresAt).getTime();
  const made = (booking.statusHistory || []).findLast?.((entry) => entry.status === 'offered')?.at;
  const began = made ? new Date(made).getTime() : expires - OFFER_MINUTES * 60000;
  const left = Math.max(0, expires - now.getTime());
  const fraction = expires > began ? Math.min(1, left / (expires - began)) : 0;
  return { open: left > 0, left, fraction, clock: clockText(left), text: `Held for you for ${clockText(left)}` };
}
