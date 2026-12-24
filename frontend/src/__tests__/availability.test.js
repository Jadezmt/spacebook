import { describe, expect, it } from 'vitest';
import { boardLine, boardRank, roomsFreeAt, summarize, summaryText, summaryTone } from '../availability';
import { cellStates } from '../slots';

const day = '2026-04-20';
const at = (time, date = day) => {
  const [hours, minutes] = time.split(':').map(Number);
  return { date, minutes: hours * 60 + minutes };
};
const read = (now, booked = [], extra = {}) => summarize(cellStates({ date: day, booked, now, ...extra }));

describe('a room in one line', () => {
  it('is free now until the next booking begins', () => {
    const summary = read(at('14:10'), ['15:30']);
    expect(summary).toEqual({ kind: 'free-now', until: '15:30' });
    expect(summaryText(summary)).toBe('Free now until 15:30');
    expect(summaryTone(summary)).toBe('free');
  });

  it('is free until closing when nothing else is booked', () => {
    const summary = read(at('14:10'));
    expect(summary).toEqual({ kind: 'free-now', until: '19:00' });
    expect(summaryText(summary)).toBe('Free now until closing');
  });

  it('names the next free slot while the room is taken', () => {
    const summary = read(at('14:10'), ['14:00', '14:30', '15:00']);
    expect(summary).toEqual({ kind: 'next-free', at: '15:30', until: '19:00' });
    expect(summaryText(summary)).toBe('Next free 15:30');
    expect(summaryTone(summary)).toBe('taken');
  });

  it('does not call a slot free while it is held for the waitlist, or held by the viewer', () => {
    expect(read(at('14:10'), [], { held: ['14:00'] })).toMatchObject({ kind: 'next-free', at: '14:30' });
    expect(read(at('14:10'), ['14:00'], { mine: ['14:00'] })).toMatchObject({ kind: 'next-free', at: '14:30' });
  });

  it('is not free "now" before the doors open', () => {
    const summary = read(at('07:30'), ['10:00']);
    expect(summary).toEqual({ kind: 'next-free', at: '09:00', until: '10:00' });
  });

  it('is full when every slot that is left is taken', () => {
    const summary = read(at('18:10'), ['18:00', '18:30']);
    expect(summary).toEqual({ kind: 'full' });
    expect(summaryText(summary)).toBe('Full for the rest of today');
  });

  it('is closed once the last slot has ended', () => {
    const summary = read(at('19:00'));
    expect(summary).toEqual({ kind: 'closed' });
    expect(summaryText(summary)).toBe('Closed for today');
    expect(summaryTone(summary)).toBe('idle');
  });

  it('speaks of tomorrow when the cells are tomorrow\'s', () => {
    const now = at('20:00');
    const tomorrow = summarize(cellStates({ date: '2026-04-21', booked: ['09:00'], now }));
    expect(tomorrow).toEqual({ kind: 'next-free', at: '09:30', until: '19:00' });
    expect(summaryText(tomorrow, 'Tomorrow')).toBe('Free tomorrow from 09:30');
  });
});

describe('the order of a board', () => {
  it('puts free rooms first, the longest free first, then the soonest to come free', () => {
    const now = at('14:10');
    const rooms = {
      short: read(now, ['15:00']),
      long: read(now),
      soon: read(now, ['14:00']),
      later: read(now, ['14:00', '14:30', '15:00']),
      full: summarize(cellStates({ date: day, booked: ['14:00', '14:30', '15:00', '15:30', '16:00', '16:30', '17:00', '17:30', '18:00', '18:30'], now })),
    };
    const order = Object.keys(rooms).sort((a, b) => boardRank(rooms[a]) - boardRank(rooms[b]));
    expect(order).toEqual(['long', 'short', 'soon', 'later', 'full']);
  });
});

describe('a row of the board', () => {
  it('says free, and until when', () => {
    expect(boardLine(read(at('14:10'), ['15:30']))).toEqual({ tone: 'free', word: 'Free', detail: 'until 15:30' });
  });

  it('says taken, and when the room comes free', () => {
    expect(boardLine(read(at('14:10'), ['14:00']))).toEqual({ tone: 'taken', word: 'Taken', detail: 'free at 14:30' });
  });

  it('does not call a room taken before the doors open', () => {
    const early = at('07:30');
    expect(boardLine(read(early), { open: false })).toEqual({ tone: 'idle', word: 'Opens', detail: 'at 09:00' });
  });

  it('speaks of tomorrow after closing', () => {
    const now = at('20:00');
    const tomorrow = summarize(cellStates({ date: '2026-04-21', now }));
    expect(boardLine(tomorrow, { open: false, day: 'Tomorrow' })).toEqual({ tone: 'idle', word: 'Tomorrow', detail: 'from 09:00' });
  });

  it('says full and closed', () => {
    expect(boardLine({ kind: 'full' })).toEqual({ tone: 'taken', word: 'Full', detail: 'today' });
    expect(boardLine({ kind: 'closed' })).toEqual({ tone: 'idle', word: 'Closed', detail: 'for today' });
  });
});

describe('rooms free at a time', () => {
  const rooms = [{ spaceId: 'a' }, { spaceId: 'b' }, { spaceId: 'c' }, { spaceId: 'd' }];
  const answers = {
    a: { booked: ['14:30'], held: [] },
    b: { booked: ['15:00'], held: [] },
    c: { booked: [], held: ['14:30'] },
    // d: the request for it failed
  };

  it('are the ones neither booked nor held then', () => {
    expect(roomsFreeAt(rooms, answers, '14:30')).toEqual([{ spaceId: 'b' }]);
    expect(roomsFreeAt(rooms, answers, '15:00').map((room) => room.spaceId)).toEqual(['a', 'c']);
  });

  it('never include a room whose availability is unknown', () => {
    expect(roomsFreeAt(rooms, {}, '14:30')).toEqual([]);
  });
});
