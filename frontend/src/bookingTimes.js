// When a booking starts and when its check-in window closes, as moments in time.
//
// The API stores two kinds of time. `startTime` and `endTime` are the venue's wall-clock time
// ("2026-04-20T09:00:00"): that is what to show. `startAt`, `checkInDeadline` and the other
// deadlines are instants in UTC ("2026-04-20T16:00:00Z"): that is what to compare with now, so
// a browser in another time zone, or a night when the clocks change, gets the same answer as
// the server.

export const startOf = (booking) => new Date(booking.startAt || booking.startTime);

export const checkInDeadlineOf = (booking) =>
  booking.checkInDeadline ? new Date(booking.checkInDeadline) : new Date(startOf(booking).getTime() + 5 * 60000);
