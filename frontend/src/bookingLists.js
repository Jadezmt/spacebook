// Sorting a user's bookings into what the app shows: offers to answer, notices to read, tickets
// for what is coming, and the past. Also the number on the navigation bar.
import { checkInDeadlineOf, startOf } from './bookingTimes';
import { CHECKIN_EARLY_MINUTES } from './countdown';
import { dayLabel } from './venueClock';

// A confirmed booking nobody checked into is released by the server a moment after its
// deadline. Until the server says so, the page already treats it as released.
export function missedCheckIn(booking, now) {
  return booking.status === 'confirmed' && !booking.checkedIn && now > checkInDeadlineOf(booking);
}

const openOffer = (booking, now) => booking.status === 'offered' && new Date(booking.offerExpiresAt) > now;

const checkInOpen = (booking, now) =>
  booking.status === 'confirmed' && !booking.checkedIn && !missedCheckIn(booking, now)
  && startOf(booking).getTime() - CHECKIN_EARLY_MINUTES * 60000 <= now.getTime();

// What asks for the user's attention: unread notices (a booking released or finished), offers
// waiting for an answer, and bookings that can be checked into right now.
export function notificationCount(bookings, now) {
  let count = 0;
  for (const booking of bookings) {
    if (booking.status === 'released' || booking.status === 'completed' || missedCheckIn(booking, now)) {
      if (!booking.notificationRead) count += 1;
    } else if (openOffer(booking, now) || checkInOpen(booking, now)) {
      count += 1;
    }
  }
  return count;
}

const byStart = (a, b) => startOf(a) - startOf(b);

// The lists the bookings page shows. A missed check-in appears as released, with the reason,
// before the server has got round to it.
export function sortBookings(bookings, now) {
  const lists = { offers: [], notices: [], upcoming: [], past: [] };
  for (const original of bookings) {
    let booking = original;
    if (missedCheckIn(original, now)) {
      booking = {
        ...original,
        status: 'released',
        statusHistory: [{ status: 'released', reason: 'no_show', at: now.toISOString() }],
      };
    }
    if (openOffer(booking, now)) {
      lists.offers.push(booking);
      continue;
    }
    if ((booking.status === 'released' || booking.status === 'completed') && !booking.notificationRead) {
      lists.notices.push(booking);
    }
    if (booking.status === 'confirmed' || booking.status === 'checked_in') lists.upcoming.push(booking);
    else lists.past.push(booking);
  }
  lists.offers.sort(byStart);
  lists.upcoming.sort(byStart);
  lists.past.sort((a, b) => byStart(b, a));
  return lists;
}

// What a notice says about its booking.
export function noticeText(booking) {
  if (booking.status === 'completed') return `Your time in ${booking.spaceName} has ended.`;
  const released = (booking.statusHistory || []).find((entry) => entry.status === 'released');
  return released?.reason === 'no_show'
    ? `${booking.spaceName} was released: nobody checked in by the deadline.`
    : `Your booking for ${booking.spaceName} was released.`;
}

export const PAST_LABELS = {
  cancelled: 'Cancelled',
  released: 'Released',
  completed: 'Completed',
  offer_expired: 'Offer expired',
  offered: 'Offer expired',
};

// When a booking or a waitlist entry is, from its wall-clock start and end: the day ("Today",
// "Fri 25 Dec") and the span ("16:30–17:30").
export function whenText(item, today) {
  const date = (item.startTime || '').slice(0, 10);
  const from = (item.startTime || '').slice(11, 16);
  const to = (item.endTime || '').slice(11, 16);
  return { day: date ? dayLabel(date, today) : '', span: to ? `${from}–${to}` : from };
}
