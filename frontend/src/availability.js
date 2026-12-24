// What a row of cells (see slots.js) says about a room in one line.
import { CLOSES, SLOT_MINUTES, toMinutes, toTime } from './slots';

// Reads the cells of one day (they already know which have passed and which one is now):
//   { kind: 'free-now', until }      the room can be walked into; free up to `until`
//   { kind: 'next-free', at, until } taken at the moment (or not open yet); first free slot
//   { kind: 'full' }                 nothing free in what is left of the day
//   { kind: 'closed' }               the day's last slot has ended
// A slot the viewer holds counts as not free: it is taken, by them.
export function summarize(cells) {
  const open = cells.findIndex((cell) => cell.state !== 'past');
  if (open === -1) return { kind: 'closed' };
  const first = cells.findIndex((cell, index) => index >= open && cell.state === 'free');
  if (first === -1) return { kind: 'full' };
  let last = first;
  while (last + 1 < cells.length && cells[last + 1].state === 'free') last += 1;
  const until = toTime(toMinutes(cells[last].time) + SLOT_MINUTES);
  if (cells[first].current) return { kind: 'free-now', until };
  return { kind: 'next-free', at: cells[first].time, until };
}

// The status colour a summary goes with.
export const summaryTone = (summary) => ({ 'free-now': 'free', 'next-free': 'taken', full: 'taken', closed: 'idle' }[summary.kind]);

// "Free now until 15:30", "Next free 16:00". `day` names the day when the cells are not today's
// ("Tomorrow").
export function summaryText(summary, day = '') {
  switch (summary.kind) {
    case 'free-now':
      return toMinutes(summary.until) >= CLOSES ? 'Free now until closing' : `Free now until ${summary.until}`;
    case 'next-free':
      return day ? `Free ${day.toLowerCase()} from ${summary.at}` : `Next free ${summary.at}`;
    case 'full':
      return day ? `Full ${day.toLowerCase()}` : 'Full for the rest of today';
    default:
      return 'Closed for today';
  }
}

// Order for a board: rooms free now first (longest free stretch first), then by when they
// next come free, then the full and the closed ones.
export function boardRank(summary) {
  if (summary.kind === 'free-now') return -toMinutes(summary.until);
  if (summary.kind === 'next-free') return toMinutes(summary.at);
  return summary.kind === 'full' ? 10000 : 20000;
}

// The same summary as a board row: a status word in a status colour, and a detail beside it.
// `open` is whether the venue is inside its opening hours right now; outside them a room is
// not "taken", it is waiting for the doors. `day` is '' for today's cells, else the day's name.
export function boardLine(summary, { open = true, day = '' } = {}) {
  if (summary.kind === 'free-now') return { tone: 'free', word: 'Free', detail: `until ${summary.until}` };
  if (summary.kind === 'next-free') {
    if (day) return { tone: 'idle', word: day, detail: `from ${summary.at}` };
    if (!open) return { tone: 'idle', word: 'Opens', detail: `at ${summary.at}` };
    return { tone: 'taken', word: 'Taken', detail: `free at ${summary.at}` };
  }
  if (summary.kind === 'full') return { tone: 'taken', word: 'Full', detail: day ? day.toLowerCase() : 'today' };
  return { tone: 'idle', word: 'Closed', detail: 'for today' };
}

// Of `rooms`, the ones whose slot at `time` is neither booked nor held. `answers` maps a room's
// id to what the availability endpoint said for the day; a room without an answer is left out.
export function roomsFreeAt(rooms, answers, time) {
  return rooms.filter((room) => {
    const answer = answers[room.spaceId];
    return Boolean(answer) && !(answer.booked || []).includes(time) && !(answer.held || []).includes(time);
  });
}
