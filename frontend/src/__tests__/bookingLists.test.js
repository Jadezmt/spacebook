import { describe, expect, it } from 'vitest';
import { missedCheckIn, noticeText, notificationCount, sortBookings, whenText } from '../bookingLists';

const now = new Date('2026-04-20T16:00:00Z');
const minutes = (count) => new Date(now.getTime() + count * 60000).toISOString().replace('.000Z', 'Z');

let serial = 0;
const booking = (changes) => {
  serial += 1;
  return {
    bookingId: `b${serial}`, spaceName: 'Room', status: 'confirmed', checkedIn: false,
    startAt: minutes(60), checkInDeadline: minutes(65), ...changes,
  };
};

describe('the number on the navigation bar', () => {
  it('is zero for bookings that need nothing yet', () => {
    expect(notificationCount([booking({}), booking({ status: 'cancelled' })], now)).toBe(0);
    expect(notificationCount([], now)).toBe(0);
  });

  it('counts a booking that can be checked into now', () => {
    expect(notificationCount([booking({ startAt: minutes(10), checkInDeadline: minutes(15) })], now)).toBe(1);
    expect(notificationCount([booking({ startAt: minutes(11), checkInDeadline: minutes(16) })], now)).toBe(0);
    expect(notificationCount([booking({ startAt: minutes(-3), checkInDeadline: minutes(2) })], now)).toBe(1);
  });

  it('does not count a booking that is checked in', () => {
    expect(notificationCount([booking({ status: 'checked_in', checkedIn: true, startAt: minutes(-3) })], now)).toBe(0);
  });

  it('counts an offer until it expires', () => {
    expect(notificationCount([booking({ status: 'offered', offerExpiresAt: minutes(4) })], now)).toBe(1);
    expect(notificationCount([booking({ status: 'offered', offerExpiresAt: minutes(-1) })], now)).toBe(0);
  });

  it('counts a released or finished booking until its notice is dismissed', () => {
    expect(notificationCount([booking({ status: 'released' }), booking({ status: 'completed' })], now)).toBe(2);
    expect(notificationCount([booking({ status: 'released', notificationRead: true })], now)).toBe(0);
  });

  it('counts a missed check-in once, as a notice, before the server has released it', () => {
    const missed = booking({ startAt: minutes(-20), checkInDeadline: minutes(-15) });
    expect(missedCheckIn(missed, now)).toBe(true);
    expect(notificationCount([missed], now)).toBe(1);
    expect(notificationCount([{ ...missed, notificationRead: true }], now)).toBe(0);
  });
});

describe('the lists on the bookings page', () => {
  it('put each booking where it belongs', () => {
    const upcoming = booking({});
    const checkedIn = booking({ status: 'checked_in', checkedIn: true, startAt: minutes(-10) });
    const offer = booking({ status: 'offered', offerExpiresAt: minutes(5) });
    const lapsed = booking({ status: 'offered', offerExpiresAt: minutes(-5) });
    const cancelled = booking({ status: 'cancelled' });
    const finished = booking({ status: 'completed', startAt: minutes(-120) });
    const lists = sortBookings([upcoming, checkedIn, offer, lapsed, cancelled, finished], now);

    expect(lists.offers).toEqual([offer]);
    expect(lists.upcoming).toEqual([checkedIn, upcoming]);            // soonest first
    expect(lists.notices).toEqual([finished]);
    expect(lists.past.map((b) => b.bookingId).sort()).toEqual([lapsed, cancelled, finished].map((b) => b.bookingId).sort());
  });

  it('show a missed check-in as released, with the reason, and not as upcoming', () => {
    const missed = booking({ startAt: minutes(-20), checkInDeadline: minutes(-15) });
    const lists = sortBookings([missed], now);
    expect(lists.upcoming).toEqual([]);
    expect(lists.past).toHaveLength(1);
    expect(lists.past[0].status).toBe('released');
    expect(lists.notices).toHaveLength(1);
    expect(noticeText(lists.notices[0])).toContain('nobody checked in');
    expect(missed.status).toBe('confirmed');                           // the booking it was given is left alone
  });

  it('keep a dismissed notice out of the notices and in the past', () => {
    const lists = sortBookings([booking({ status: 'released', notificationRead: true })], now);
    expect(lists.notices).toEqual([]);
    expect(lists.past).toHaveLength(1);
  });

  it('list the past with the most recent first', () => {
    const older = booking({ status: 'cancelled', startAt: minutes(-600) });
    const newer = booking({ status: 'cancelled', startAt: minutes(-60) });
    expect(sortBookings([older, newer], now).past).toEqual([newer, older]);
  });
});

describe('what a notice says', () => {
  it('tells a no-show from another release and from a finished booking', () => {
    const noShow = { spaceName: 'Yoga Studio', status: 'released', statusHistory: [{ status: 'confirmed' }, { status: 'released', reason: 'no_show' }] };
    expect(noticeText(noShow)).toBe('Yoga Studio was released: nobody checked in by the deadline.');
    expect(noticeText({ spaceName: 'Yoga Studio', status: 'released' })).toBe('Your booking for Yoga Studio was released.');
    expect(noticeText({ spaceName: 'Yoga Studio', status: 'completed' })).toBe('Your time in Yoga Studio has ended.');
  });
});

describe('when a booking is', () => {
  it('is read off its wall-clock times, whatever zone the browser is in', () => {
    const item = { startTime: '2026-04-20T16:30:00', endTime: '2026-04-20T17:30:00' };
    expect(whenText(item, '2026-04-20')).toEqual({ day: 'Today', span: '16:30–17:30' });
    expect(whenText(item, '2026-04-19')).toEqual({ day: 'Tomorrow', span: '16:30–17:30' });
    expect(whenText(item, '2026-04-10')).toEqual({ day: 'Mon 20 Apr', span: '16:30–17:30' });
  });

  it('copes with an entry that has no end or no times at all', () => {
    expect(whenText({ startTime: '2026-04-20T16:30:00' }, '2026-04-20')).toEqual({ day: 'Today', span: '16:30' });
    expect(whenText({}, '2026-04-20')).toEqual({ day: '', span: '' });
  });
});
