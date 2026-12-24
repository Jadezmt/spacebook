import { describe, expect, it } from 'vitest';
import { addDays, dayLabel, dayParts, daysFrom, fullDate, venueNow } from '../venueClock';

describe('the venue clock', () => {
  it('reads the wall clock of the venue, not of the browser', () => {
    const instant = new Date('2026-04-20T16:05:09Z');
    expect(venueNow(instant, 'America/Los_Angeles')).toEqual({
      date: '2026-04-20', minutes: 9 * 60 + 5, time: '09:05', seconds: '09:05:09',
    });
    // The same moment is already the evening in Berlin.
    expect(venueNow(instant, 'Europe/Berlin')).toMatchObject({ date: '2026-04-20', time: '18:05' });
  });

  it('knows the venue can be on another day than UTC', () => {
    expect(venueNow(new Date('2026-04-21T03:30:00Z'), 'America/Los_Angeles')).toMatchObject({
      date: '2026-04-20', time: '20:30',
    });
  });

  it('writes midnight as 00:00', () => {
    expect(venueNow(new Date('2026-04-20T07:00:00Z'), 'America/Los_Angeles')).toMatchObject({
      date: '2026-04-20', minutes: 0, time: '00:00',
    });
  });

  it('follows the venue through a clock change', () => {
    // 8 March 2026: Los Angeles skips from 02:00 to 03:00.
    expect(venueNow(new Date('2026-03-08T09:59:00Z'), 'America/Los_Angeles').time).toBe('01:59');
    expect(venueNow(new Date('2026-03-08T10:00:00Z'), 'America/Los_Angeles').time).toBe('03:00');
  });
});

describe('calendar days', () => {
  it('adds days across months, years and leap days', () => {
    expect(addDays('2026-12-23', 14)).toBe('2027-01-06');
    expect(addDays('2028-02-28', 1)).toBe('2028-02-29');
    expect(addDays('2026-03-01', -1)).toBe('2026-02-28');
  });

  it('does not lose a day when the clocks change', () => {
    expect(daysFrom('2026-03-07', 3)).toEqual(['2026-03-07', '2026-03-08', '2026-03-09']);
    expect(daysFrom('2026-10-31', 3)).toEqual(['2026-10-31', '2026-11-01', '2026-11-02']);
  });

  it('names a day by what the calendar says', () => {
    expect(dayParts('2026-12-23')).toEqual({ weekday: 'Wed', day: 23, month: 'Dec' });
    expect(dayLabel('2026-12-23', '2026-12-23')).toBe('Today');
    expect(dayLabel('2026-12-24', '2026-12-23')).toBe('Tomorrow');
    expect(dayLabel('2026-12-25', '2026-12-23')).toBe('Fri 25 Dec');
    expect(dayLabel('2027-01-01', '2026-12-31')).toBe('Tomorrow');
    expect(fullDate('2026-12-03')).toBe('3 Dec 2026');
  });
});
