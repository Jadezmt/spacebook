import { describe, expect, it } from 'vitest';
import { checkInStatus, clockText, offerStatus } from '../countdown';

const booking = {
  status: 'confirmed',
  startTime: '2026-04-20T09:00:00',
  startAt: '2026-04-20T16:00:00Z',
  checkInDeadline: '2026-04-20T16:05:00Z',
};
const at = (text) => new Date(text);

describe('a length of time as a clock', () => {
  it('shows minutes and seconds, then hours, then days', () => {
    expect(clockText(0)).toBe('00:00');
    expect(clockText(201000)).toBe('03:21');
    expect(clockText(724999)).toBe('12:04');          // a started second is not yet gone
    expect(clockText(3600000)).toBe('1:00:00');
    expect(clockText(4324000)).toBe('1:12:04');
    expect(clockText(2 * 86400000 + 5 * 3600000 + 59000)).toBe('2 d 5 h');
  });

  it('never runs below zero', () => {
    expect(clockText(-5000)).toBe('00:00');
  });
});

describe('check-in on a booking', () => {
  it('counts down to the opening, ten minutes before the start', () => {
    const status = checkInStatus(booking, at('2026-04-20T15:37:56Z'));
    expect(status.phase).toBe('before');
    expect(status.clock).toBe('12:04');
    expect(status.text).toBe('Check-in opens in 12:04');
  });

  it('opens ten minutes before the start and counts down to the deadline', () => {
    const opening = checkInStatus(booking, at('2026-04-20T15:50:00Z'));
    expect(opening.phase).toBe('open');
    expect(opening.fraction).toBe(1);
    expect(opening.text).toBe('Check in within 15:00');

    const late = checkInStatus(booking, at('2026-04-20T16:01:39Z'));
    expect(late.phase).toBe('open');
    expect(late.clock).toBe('03:21');
    expect(late.text).toBe('Check in within 03:21');
    expect(late.fraction).toBeCloseTo(201 / 900, 5);
  });

  it('is still open at the deadline itself and closed after it', () => {
    expect(checkInStatus(booking, at('2026-04-20T16:05:00Z')).phase).toBe('open');
    expect(checkInStatus(booking, at('2026-04-20T16:05:00Z')).fraction).toBe(0);
    expect(checkInStatus(booking, at('2026-04-20T16:05:01Z')).phase).toBe('closed');
  });

  it('follows the deadline the server set, not five minutes after the start', () => {
    // Booked at 09:12 for a slot that began at 09:00: the window runs from the booking.
    const late = { ...booking, checkInDeadline: '2026-04-20T16:17:00Z' };
    expect(checkInStatus(late, at('2026-04-20T16:12:00Z'))).toMatchObject({ phase: 'open', text: 'Check in within 05:00' });
  });

  it('has nothing to count once checked in', () => {
    expect(checkInStatus({ ...booking, checkedIn: true }, at('2026-04-20T16:01:00Z')).phase).toBe('done');
    expect(checkInStatus({ ...booking, status: 'checked_in' }, at('2026-04-20T18:00:00Z')).phase).toBe('done');
  });

  it('gives the same answer for a booking that carries no instants', () => {
    const old = { status: 'confirmed', startTime: '2026-04-20T09:00:00' };
    const start = new Date('2026-04-20T09:00:00').getTime();
    expect(checkInStatus(old, new Date(start - 11 * 60000)).phase).toBe('before');
    expect(checkInStatus(old, new Date(start + 4 * 60000)).phase).toBe('open');
    expect(checkInStatus(old, new Date(start + 6 * 60000)).phase).toBe('closed');
  });
});

describe('a waitlist offer', () => {
  const offer = {
    status: 'offered',
    offerExpiresAt: '2026-04-20T16:10:00Z',
    statusHistory: [{ status: 'offered', at: '2026-04-20T16:00:00Z' }],
  };

  it('counts down to its expiry', () => {
    const status = offerStatus(offer, at('2026-04-20T16:01:48Z'));
    expect(status.open).toBe(true);
    expect(status.clock).toBe('08:12');
    expect(status.text).toBe('Held for you for 08:12');
    expect(status.fraction).toBeCloseTo(492 / 600, 5);
  });

  it('is over at its expiry', () => {
    expect(offerStatus(offer, at('2026-04-20T16:10:00Z'))).toMatchObject({ open: false, left: 0, fraction: 0 });
    expect(offerStatus(offer, at('2026-04-20T17:00:00Z')).open).toBe(false);
  });

  it('assumes the usual ten minutes when the booking does not say when the offer was made', () => {
    const bare = { status: 'offered', offerExpiresAt: '2026-04-20T16:10:00Z' };
    expect(offerStatus(bare, at('2026-04-20T16:05:00Z')).fraction).toBeCloseTo(0.5, 5);
  });
});
