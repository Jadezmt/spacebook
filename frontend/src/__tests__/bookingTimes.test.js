import { describe, expect, it } from 'vitest';
import { checkInDeadlineOf, startOf } from '../bookingTimes';

describe('booking times', () => {
  const booking = {
    startTime: '2026-04-20T09:00:00',
    startAt: '2026-04-20T16:00:00Z',
    checkInDeadline: '2026-04-20T16:05:00Z',
  };

  it('uses the instants the server sends, whatever zone the browser is in', () => {
    expect(startOf(booking).toISOString()).toBe('2026-04-20T16:00:00.000Z');
    expect(checkInDeadlineOf(booking).toISOString()).toBe('2026-04-20T16:05:00.000Z');
  });

  it('honours a deadline that is not five minutes after the start', () => {
    // Booked at 09:12 for a slot that began at 09:00: the window runs from the booking.
    const late = { ...booking, checkInDeadline: '2026-04-20T16:17:00Z' };
    expect(checkInDeadlineOf(late).getTime() - startOf(late).getTime()).toBe(17 * 60000);
  });

  it('falls back to the wall-clock start for a booking without instants', () => {
    const old = { startTime: '2026-04-20T09:00:00' };
    expect(startOf(old).getTime()).toBe(new Date('2026-04-20T09:00:00').getTime());
    expect(checkInDeadlineOf(old).getTime() - startOf(old).getTime()).toBe(5 * 60000);
  });
});
