import { describe, expect, it } from 'vitest';
import {
  SLOT_TIMES, appointment, cellStates, endOf, firstOpenDay, freeRun, heldTimes, lengthText,
  requestedSlot, stepFrom, upcomingSlot,
} from '../slots';

const at = (date, time) => {
  const [hours, minutes] = time.split(':').map(Number);
  return { date, minutes: hours * 60 + minutes };
};
const stateAt = (cells, time) => cells.find((cell) => cell.time === time).state;

describe('the grid of the day', () => {
  it('runs in half hours from 09:00 to 19:00', () => {
    expect(SLOT_TIMES).toHaveLength(20);
    expect(SLOT_TIMES[0]).toBe('09:00');
    expect(SLOT_TIMES[1]).toBe('09:30');
    expect(SLOT_TIMES.at(-1)).toBe('18:30');
  });

  it('writes a booking the way the API reads it', () => {
    expect(appointment('2026-04-20', '09:30')).toEqual({
      startTime: '2026-04-20T09:30:00', endTime: '2026-04-20T10:00:00',
    });
    expect(appointment('2026-04-20', '18:30', 1).endTime).toBe('2026-04-20T19:00:00');
    expect(appointment('2026-04-20', '14:00', 3).endTime).toBe('2026-04-20T15:30:00');
    expect(endOf('09:30', 2)).toBe('10:30');
  });

  it('says how long a number of slots is', () => {
    expect(lengthText(1)).toBe('30 min');
    expect(lengthText(2)).toBe('1 h');
    expect(lengthText(3)).toBe('1 h 30 min');
    expect(lengthText(8)).toBe('4 h');
  });
});

describe('the state of each cell', () => {
  const day = '2026-04-20';

  it('tells free, taken, held and the viewer\'s own apart', () => {
    const cells = cellStates({
      date: day, booked: ['10:00', '10:30', '15:00'], held: ['11:00'], mine: ['15:00'], now: at(day, '08:00'),
    });
    expect(stateAt(cells, '09:00')).toBe('free');
    expect(stateAt(cells, '10:00')).toBe('taken');
    expect(stateAt(cells, '11:00')).toBe('held');
    // The availability the API returns lists the viewer's own slot as booked like any other.
    expect(stateAt(cells, '15:00')).toBe('mine');
  });

  it('keeps the slot in progress bookable and marks it as the current one', () => {
    const cells = cellStates({ date: day, now: at(day, '14:10') });
    expect(stateAt(cells, '13:30')).toBe('past');
    expect(stateAt(cells, '14:00')).toBe('free');
    expect(cells.find((cell) => cell.current).time).toBe('14:00');
    expect(cells.filter((cell) => cell.current)).toHaveLength(1);
  });

  it('counts a slot as past from the minute it ends', () => {
    expect(stateAt(cellStates({ date: day, now: at(day, '14:29') }), '14:00')).toBe('free');
    expect(stateAt(cellStates({ date: day, now: at(day, '14:30') }), '14:00')).toBe('past');
  });

  it('shows a taken slot that has ended as past, whoever had it', () => {
    const cells = cellStates({ date: day, booked: ['09:00'], mine: ['09:30'], now: at(day, '12:00') });
    expect(stateAt(cells, '09:00')).toBe('past');
    expect(stateAt(cells, '09:30')).toBe('past');
  });

  it('has nothing past on a later day, everything past on an earlier one, and no current slot on either', () => {
    const tomorrow = cellStates({ date: '2026-04-21', now: at(day, '18:59') });
    expect(tomorrow.every((cell) => cell.state === 'free' && !cell.current)).toBe(true);
    const yesterday = cellStates({ date: '2026-04-19', now: at(day, '09:00') });
    expect(yesterday.every((cell) => cell.state === 'past' && !cell.current)).toBe(true);
  });
});

describe('the viewer\'s own slots', () => {
  const bookings = [
    { spaceId: 'a', status: 'confirmed', startTime: '2026-04-20T09:00:00', endTime: '2026-04-20T10:30:00' },
    { spaceId: 'a', status: 'checked_in', startTime: '2026-04-20T14:00:00', endTime: '2026-04-20T14:30:00' },
    { spaceId: 'a', status: 'cancelled', startTime: '2026-04-20T16:00:00', endTime: '2026-04-20T16:30:00' },
    { spaceId: 'a', status: 'offered', startTime: '2026-04-20T17:00:00', endTime: '2026-04-20T17:30:00' },
    { spaceId: 'b', status: 'confirmed', startTime: '2026-04-20T11:00:00', endTime: '2026-04-20T11:30:00' },
    { spaceId: 'a', status: 'confirmed', startTime: '2026-04-21T12:00:00', endTime: '2026-04-21T12:30:00' },
  ];

  it('are every slot of the bookings that hold this room on this day', () => {
    expect(heldTimes(bookings, 'a', '2026-04-20')).toEqual(['09:00', '09:30', '10:00', '14:00']);
    expect(heldTimes(bookings, 'b', '2026-04-20')).toEqual(['11:00']);
    expect(heldTimes(bookings, 'a', '2026-04-22')).toEqual([]);
    expect(heldTimes(undefined, 'a', '2026-04-20')).toEqual([]);
  });
});

describe('choosing a stretch of time', () => {
  const day = '2026-04-20';
  const cells = cellStates({ date: day, booked: ['11:00'], now: at(day, '09:40') });

  it('lets a booking run over the free cells in a row and no further', () => {
    expect(freeRun(cells, 1)).toBe(3);            // 09:30, 10:00, 10:30; 11:00 is taken
    expect(freeRun(cells, 1, 2)).toBe(2);         // capped by what the viewer may still book
    expect(freeRun(cells, 4)).toBe(0);            // a taken cell starts no booking
    expect(freeRun(cells, 5)).toBe(8);            // never more than one booking may cover
    expect(freeRun(cells, 18)).toBe(2);           // stops at closing time
  });

  it('moves the keyboard over the cells that have not passed', () => {
    expect(stepFrom(cells, 5, 1)).toBe(6);
    expect(stepFrom(cells, 5, -1)).toBe(4);
    expect(stepFrom(cells, 5, 2)).toBe(7);
    expect(stepFrom(cells, 1, -1)).toBe(1);       // 09:00 has passed: stay
    expect(stepFrom(cells, 19, 1)).toBe(19);      // nothing after the last cell
    expect(stepFrom(cells, 19, 2)).toBe(19);
  });
});

describe('which day and slot to open with', () => {
  it('opens on today while a slot of today is left, then on tomorrow', () => {
    expect(firstOpenDay(at('2026-04-20', '18:59'))).toBe('2026-04-20');
    expect(firstOpenDay(at('2026-04-20', '19:00'))).toBe('2026-04-21');
    expect(firstOpenDay(at('2026-04-20', '06:00'))).toBe('2026-04-20');
  });

  it('finds the next slot to begin', () => {
    expect(upcomingSlot(at('2026-04-20', '14:10'))).toEqual({ date: '2026-04-20', time: '14:30' });
    expect(upcomingSlot(at('2026-04-20', '14:30'))).toEqual({ date: '2026-04-20', time: '14:30' });
    expect(upcomingSlot(at('2026-04-20', '07:00'))).toEqual({ date: '2026-04-20', time: '09:00' });
    expect(upcomingSlot(at('2026-04-20', '18:31'))).toEqual({ date: '2026-04-21', time: '09:00' });
    expect(upcomingSlot(at('2026-12-31', '22:00'))).toEqual({ date: '2027-01-01', time: '09:00' });
  });

  it('takes a day and a slot from a link only when they can be booked', () => {
    const now = at('2026-04-20', '10:00');
    const ask = (query) => requestedSlot(new URLSearchParams(query), now);
    expect(ask('date=2026-04-22&time=14:30')).toEqual({ date: '2026-04-22', time: '14:30' });
    expect(ask('date=2026-05-04&time=09:00')).toEqual({ date: '2026-05-04', time: '09:00' });   // 14 days ahead
    expect(ask('date=2026-05-05&time=09:00')).toEqual({ date: '', time: '' });                  // too far
    expect(ask('date=2026-04-19&time=09:00')).toEqual({ date: '', time: '' });                  // gone
    expect(ask('date=2026-04-22&time=14:15')).toEqual({ date: '2026-04-22', time: '' });        // not on the grid
    expect(ask('date=tomorrow&time=14:30')).toEqual({ date: '', time: '' });
    expect(ask('time=14:30')).toEqual({ date: '', time: '' });
    expect(ask('')).toEqual({ date: '', time: '' });
  });
});
