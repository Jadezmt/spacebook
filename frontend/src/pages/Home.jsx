import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../api';
import { boardLine, boardRank, summarize } from '../availability';
import DayRow from '../components/DayRow';
import Icon from '../components/Icon';
import useNow from '../hooks/useNow';
import { ROOM_TYPES } from '../roomFilters';
import { typePhoto } from '../roomPhotos';
import { CLOSES, OPENS, SLOT_TIMES, cellStates, firstOpenDay } from '../slots';
import { dayLabel, dayName, venueNow } from '../venueClock';
import '../styles/home.css';

const REFRESH_MS = 30000;

// Which of a type's two stock photographs stands for the type on this page.
const TYPE_PICTURES = { study: 0, meeting: 0, gym: 1 };

// Every room's taken and held slots for `day`, asked for together and again every half
// minute and whenever the window gets the focus back. Maps a room's id to its answer.
function useBoard(rooms, day) {
  const [answers, setAnswers] = useState({ day: '', byRoom: {} });

  useEffect(() => {
    if (!rooms.length) return undefined;
    let current = true;
    const load = async () => {
      const entries = await Promise.all(rooms.map(async (room) => {
        try {
          const res = await apiFetch(`/spaces/${room.spaceId}/availability?date=${day}`);
          return res.ok ? [room.spaceId, await res.json()] : null;
        } catch {
          return null;
        }
      }));
      if (!current) return;
      // A room that did not answer this time keeps what it said last time.
      setAnswers((before) => ({
        day,
        byRoom: { ...(before.day === day ? before.byRoom : {}), ...Object.fromEntries(entries.filter(Boolean)) },
      }));
    };
    load();
    // A tab nobody is looking at does not keep asking; it catches up when it is looked at again.
    const timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    window.addEventListener('focus', load);
    return () => {
      current = false;
      clearInterval(timer);
      window.removeEventListener('focus', load);
    };
  }, [rooms, day]);

  return answers.day === day ? answers.byRoom : {};
}

// One piece of a row that turns over like a flap. Give it its text as `key` and it turns over
// again whenever the text changes.
function Flap({ children, className = '', delay = 0 }) {
  return (
    <span className={`flap ${className}`} style={{ animationDelay: `${delay}ms` }}>
      {children}
    </span>
  );
}

export default function Home() {
  const [rooms, setRooms] = useState(null);     // null while the first answer is on its way
  const instant = useNow(1000);
  const clock = useMemo(() => venueNow(instant), [instant]);
  // The board changes by the minute, not by the second: only the clock in its corner ticks.
  const minute = useMemo(() => ({ date: clock.date, minutes: clock.minutes }), [clock.date, clock.minutes]);

  useEffect(() => {
    let current = true;
    apiFetch('/spaces')
      .then((res) => (res.ok ? res.json() : {}))
      .then((data) => { if (current) setRooms(data.spaces || []); })
      .catch(() => { if (current) setRooms([]); });
    return () => { current = false; };
  }, []);

  const list = useMemo(() => rooms || [], [rooms]);
  const day = firstOpenDay(minute);
  const isToday = day === minute.date;
  const open = isToday && minute.minutes >= OPENS && minute.minutes < CLOSES;
  const answers = useBoard(list, day);

  const rows = useMemo(() => list.map((room) => {
    const answer = answers[room.spaceId];
    if (!answer) return { room, rank: 30000 };
    const cells = cellStates({ date: day, booked: answer.booked, held: answer.held, now: minute });
    const summary = summarize(cells);
    const line = boardLine(summary, { open, day: isToday ? '' : dayLabel(day, minute.date) });
    // Open the room with the slot the row is talking about already chosen.
    const time = summary.kind === 'free-now'
      ? cells.find((cell) => cell.current)?.time
      : summary.kind === 'next-free' ? summary.at : '';
    return { room, cells, line, rank: boardRank(summary), to: time ? `?date=${day}&time=${time}` : '' };
  }).sort((a, b) => a.rank - b.rank || (a.room.name || '').localeCompare(b.room.name || '')), [list, answers, day, minute, open, isToday]);

  const freeNow = rows.filter((row) => row.line?.tone === 'free').length;
  const known = rows.filter((row) => row.line).length;

  return (
    <main className="page">
      <section className="board" aria-labelledby="board-title">
        <header className="board__head">
          <div>
            <h1 className="board__title display" id="board-title">{open ? 'Free right now' : isToday ? 'Before opening' : 'After hours'}</h1>
            <p className="board__sub">
              {open && known > 0 && <><span className="num">{freeNow}</span> of <span className="num">{known}</span> rooms can be walked into</>}
              {open && known === 0 && 'Reading the rooms…'}
              {!open && isToday && `The rooms open at ${SLOT_TIMES[0]}. This is the day ahead.`}
              {!open && !isToday && `Today's last slot has ended. This is ${dayLabel(day, minute.date).toLowerCase()}.`}
            </p>
          </div>
          <p className="board__clock" aria-label={`The time at the venue is ${clock.time}`}>
            <span className="board__time num">{clock.seconds}</span>
            <span className="board__date">{dayName(clock.date)}</span>
          </p>
        </header>

        <div className="board__cols" aria-hidden="true">
          <span>Room</span><span>Seats</span><span>{isToday ? 'Today' : dayLabel(day, minute.date)} 09–19</span><span>Status</span>
        </div>

        {rooms === null && (
          <ul className="board__rows" aria-busy="true">
            {[0, 1, 2, 3].map((index) => (
              <li key={index} className="board__row board__row--loading"><span /><span /><DayRow board hours={false} /><span /></li>
            ))}
          </ul>
        )}

        {rooms !== null && rows.length === 0 && (
          <p className="board__empty">There are no rooms yet. <Link className="board__link" to="/spaces">Add the first one</Link></p>
        )}

        {rows.length > 0 && (
          <ul className="board__rows">
            {rows.map((row, index) => (
              <li key={row.room.spaceId}>
                <Link className="board__row" to={`/spaces/${row.room.spaceId}${row.to || ''}`}>
                  <span className="board__room">
                    <span className="board__name display">{row.room.name}</span>
                    <span className="board__type">{row.room.type}</span>
                  </span>
                  <span className="board__seats num"><Icon name="seats" size={16} label="Seats" /> {row.room.capacity}</span>
                  <DayRow board hours={false} cells={row.cells} />
                  <span className="board__status">
                    {row.line ? (
                      <>
                        <Flap key={`word ${row.line.word}`} className={`board__word board__word--${row.line.tone}`} delay={index * 60}>{row.line.word}</Flap>
                        <Flap key={`detail ${row.line.detail}`} className="board__detail num" delay={index * 60 + 80}>{row.line.detail}</Flap>
                      </>
                    ) : (
                      <span className="board__detail">…</span>
                    )}
                  </span>
                  <Icon name="arrow-right" className="board__go" />
                </Link>
              </li>
            ))}
          </ul>
        )}

        <footer className="board__foot">
          <span>Updates by itself every half minute</span>
          <Link className="board__link" to="/spaces">All rooms and filters <Icon name="arrow-right" size={16} /></Link>
        </footer>
      </section>

      <section className="section kinds" aria-labelledby="kinds-title">
        <div className="section-head">
          <h2 className="section-title display" id="kinds-title">Three kinds of room</h2>
          <span className="quiet">Booked by the half hour, {SLOT_TIMES[0]} to 19:00</span>
        </div>
        <div className="kinds__grid">
          {ROOM_TYPES.map((entry) => {
            const photo = typePhoto(entry.type, TYPE_PICTURES[entry.slug]);
            const count = list.filter((room) => room.type === entry.type).length;
            return (
              <Link key={entry.slug} className={`kind kind--${entry.slug}`} to={`/spaces?type=${entry.slug}`}>
                <div className="photo kind__photo">
                  <img
                    src={photo.file}
                    alt={`${entry.plural}: ${photo.shows}`}
                    width="1200"
                    height="800"
                    loading="lazy"
                    decoding="async"
                  />
                </div>
                <div className="kind__text">
                  <h3 className="kind__name display">{entry.plural}</h3>
                  <p className="quiet">
                    {rooms === null ? ' ' : <><span className="num">{count}</span> {count === 1 ? 'room' : 'rooms'}</>}
                  </p>
                </div>
              </Link>
            );
          })}
        </div>
      </section>

      <section className="section" aria-labelledby="rules-title">
        <div className="section-head">
          <h2 className="section-title display" id="rules-title">House rules</h2>
        </div>
        <ol className="rules">
          <li>
            <span className="rules__n num">30</span>
            <h3>Minutes at a time</h3>
            <p>Every room is cut into half hours. Take one, or up to eight in a row. One person holds at most four hours a day and three bookings at once.</p>
          </li>
          <li>
            <span className="rules__n num">05</span>
            <h3>Minutes to show up</h3>
            <p>Check-in opens ten minutes before the start and closes five minutes after it. Some rooms ask for the code on the screen by their door.</p>
          </li>
          <li>
            <span className="rules__n num">10</span>
            <h3>Minutes to say yes</h3>
            <p>Miss your check-in and the room goes to the waitlist. Whoever is first in line has ten minutes to take it.</p>
          </li>
        </ol>
      </section>
    </main>
  );
}
