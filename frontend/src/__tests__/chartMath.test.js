import { describe, expect, it } from 'vitest';
import { hourTotals, linePoints, percent, weekdayTotals } from '../chartMath';

describe('bookings per hour', () => {
  it('adds the two half hours of an hour together', () => {
    const totals = hourTotals([
      { timeSlot: '09:00', totalBookings: 2 },
      { timeSlot: '09:30', totalBookings: 3 },
      { timeSlot: '10:00', totalBookings: 1 },
    ]);
    expect(totals).toEqual([{ hour: 9, count: 5 }, { hour: 10, count: 1 }]);
  });

  it('keeps the hours in order and shows an hour nobody booked as zero', () => {
    const totals = hourTotals([
      { timeSlot: '14:00', totalBookings: 4 },
      { timeSlot: '11:30', totalBookings: 1 },
    ]);
    expect(totals.map((entry) => entry.hour)).toEqual([11, 12, 13, 14]);
    expect(totals.map((entry) => entry.count)).toEqual([1, 0, 0, 4]);
  });

  it('is empty without data', () => {
    expect(hourTotals([])).toEqual([]);
    expect(hourTotals(undefined)).toEqual([]);
  });
});

describe('bookings per weekday', () => {
  it('has all seven days, Monday first', () => {
    const totals = weekdayTotals([{ dayOfWeek: 2, totalBookings: 7 }, { dayOfWeek: 6, totalBookings: 1 }]);
    expect(totals.map((entry) => entry.count)).toEqual([0, 0, 7, 0, 0, 0, 1]);
    expect(weekdayTotals(undefined)).toHaveLength(7);
  });
});

describe('points of a line', () => {
  it('spread from the left edge to the right, the largest value on top', () => {
    const points = linePoints([0, 5, 10], 200, 100);
    expect(points.map((point) => point.x)).toEqual([0, 100, 200]);
    expect(points.map((point) => point.y)).toEqual([100, 50, 0]);
  });

  it('put a single value in the middle', () => {
    expect(linePoints([3], 200, 100)).toEqual([{ x: 100, y: 0, value: 3 }]);
  });

  it('keep a flat line of zeros on the floor instead of dividing by zero', () => {
    expect(linePoints([0, 0], 200, 100).map((point) => point.y)).toEqual([100, 100]);
  });
});

describe('a rate as a percentage', () => {
  it('rounds to a whole number and treats a missing rate as none', () => {
    expect(percent(0.666)).toBe('67%');
    expect(percent(1)).toBe('100%');
    expect(percent(undefined)).toBe('0%');
  });
});
