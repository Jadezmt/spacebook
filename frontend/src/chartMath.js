// Arithmetic behind the analytics page's charts.

// Bookings per hour of the day from the API's per-slot counts ("09:00", "09:30" -> hour 9),
// one entry for every hour from the earliest to the latest that has any, in order.
export function hourTotals(timeSlots) {
  const totals = new Map();
  for (const slot of timeSlots || []) {
    const hour = Number.parseInt(String(slot.timeSlot).split(':')[0], 10);
    if (Number.isFinite(hour)) totals.set(hour, (totals.get(hour) || 0) + (slot.totalBookings || 0));
  }
  if (!totals.size) return [];
  const hours = [...totals.keys()];
  const filled = [];
  for (let hour = Math.min(...hours); hour <= Math.max(...hours); hour += 1) {
    filled.push({ hour, count: totals.get(hour) || 0 });
  }
  return filled;
}

// Bookings per weekday, Monday first, with a zero for a day nobody booked.
export function weekdayTotals(daysOfWeek) {
  return [0, 1, 2, 3, 4, 5, 6].map((day) => ({
    day,
    count: (daysOfWeek || []).find((entry) => entry.dayOfWeek === day)?.totalBookings || 0,
  }));
}

// Where a series of values sits in a plot `width` by `height`: evenly spread left to right,
// the largest value at the top. A single value sits in the middle.
export function linePoints(values, width, height) {
  const top = Math.max(...values, 1);
  return values.map((value, index) => ({
    x: values.length === 1 ? width / 2 : (index / (values.length - 1)) * width,
    y: height - (value / top) * height,
    value,
  }));
}

// A rate between 0 and 1 as a whole percentage.
export const percent = (rate) => `${((rate || 0) * 100).toFixed(0)}%`;
