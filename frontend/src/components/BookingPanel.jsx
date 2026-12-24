import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../api';
import useAvailability from '../hooks/useAvailability';
import useNow from '../hooks/useNow';
import {
  HORIZON_DAYS, MAX_SLOTS_PER_BOOKING, SLOT_TIMES, appointment, cellStates, endOf, firstOpenDay, freeRun,
  heldTimes, lengthText,
} from '../slots';
import { dayLabel, dayName, daysFrom, venueNow } from '../venueClock';
import DateStrip from './DateStrip';
import Dialog from './Dialog';
import Icon from './Icon';
import Meter from './Meter';
import Timeline from './Timeline';
import { useFeedback } from './feedbackContext';

const JSON_HEADERS = { 'Content-Type': 'application/json' };

// Choosing a day and a time in one room, and booking it or queueing for it. `wanted` is the
// day and slot a link asked for ({ date, time }, either may be empty).
export default function BookingPanel({ room, user, wanted }) {
  const { notify } = useFeedback();
  const instant = useNow(15000);
  const clock = useMemo(() => venueNow(instant), [instant]);
  const today = clock.date;
  const days = useMemo(() => daysFrom(today, HORIZON_DAYS + 1), [today]);

  const [picked, setPicked] = useState(wanted.date);
  // A day that has slipped into the past (the page was left open overnight) is not kept.
  const date = picked && picked >= today ? picked : firstOpenDay(clock);
  // The choice: the first cell and how many cells, on a given day.
  const [choice, setChoice] = useState(() => {
    const index = SLOT_TIMES.indexOf(wanted.time);
    return wanted.date && index >= 0 ? { date: wanted.date, index, count: 1 } : null;
  });
  const [limits, setLimits] = useState(null);
  const [bookings, setBookings] = useState([]);
  // The question being asked before a request, and what came of it:
  // { kind: 'book' | 'wait', phase: 'ask' | 'working' | 'done', key, entry }
  const [ask, setAsk] = useState(null);

  const spaceId = room.spaceId;
  const userId = user?.userId;
  const { data, refresh } = useAvailability(spaceId, date);

  // What the signed-in user already holds on the chosen day, next to what one person may hold.
  const loadLimits = useCallback(async () => {
    if (!userId) return;
    try {
      const res = await apiFetch(`/limits?date=${date}`);
      setLimits(res.ok ? await res.json() : null);
    } catch {
      setLimits(null);
    }
  }, [userId, date]);

  // The user's own bookings, to draw their slots as theirs.
  const loadBookings = useCallback(async () => {
    if (!userId) return;
    try {
      const res = await apiFetch('/bookings');
      if (res.ok) setBookings((await res.json()).bookings || []);
    } catch {
      /* the day still shows them, as taken */
    }
  }, [userId]);

  useEffect(() => { loadLimits(); }, [loadLimits]);
  useEffect(() => { loadBookings(); }, [loadBookings]);

  const cells = useMemo(() => data && cellStates({
    date,
    booked: data.booked,
    held: data.held,
    mine: userId ? heldTimes(bookings, spaceId, date) : [],
    now: clock,
  }), [data, date, bookings, spaceId, userId, clock]);

  // How much the user may still book today: whatever is left of the day's allowance, and
  // never more than one booking can cover. Admins are not limited.
  const dayLimits = limits && limits.date === date && limits.limited ? limits : null;
  const slotsLeft = dayLimits ? Math.max(0, dayLimits.slotsPerDay - dayLimits.slotsUsed) : MAX_SLOTS_PER_BOOKING;
  const bookingsLeft = dayLimits ? Math.max(0, dayLimits.maxActiveBookings - dayLimits.activeBookings) : 1;

  // The choice as it stands against the cells of the moment: a slot that passed is dropped, a
  // stretch is cut back to what is still free.
  const chosen = useMemo(() => {
    if (!cells || !choice || choice.date !== date) return null;
    const cell = cells[choice.index];
    if (!cell || cell.state === 'past') return null;
    if (cell.state !== 'free') return { index: choice.index, count: 1, state: cell.state, most: 1 };
    const most = Math.max(1, freeRun(cells, choice.index, Math.min(MAX_SLOTS_PER_BOOKING, Math.max(1, slotsLeft))));
    return { index: choice.index, count: Math.min(choice.count, most), state: 'free', most };
  }, [cells, choice, date, slotsLeft]);

  const choose = (index) => {
    setChoice(chosen && chosen.index === index && chosen.count === 1 ? null : { date, index, count: 1 });
  };

  const stretch = (count) => {
    if (!chosen || chosen.state !== 'free') return;
    setChoice({ date, index: chosen.index, count: Math.max(1, Math.min(chosen.most, count)) });
  };

  const changeDay = (next) => {
    setPicked(next);
    setChoice(null);
  };

  const from = chosen ? SLOT_TIMES[chosen.index] : '';
  const to = chosen ? endOf(from, chosen.count) : '';
  const span = chosen ? `${from}–${to}` : '';
  const waiting = chosen && (chosen.state === 'taken' || chosen.state === 'held');
  // Why the choice can not be booked as it is, if it can not.
  let blocked = '';
  if (chosen?.state === 'free' && dayLimits) {
    // Nobody may hold two rooms at the same time: `held` lists the times the user has that day.
    const times = SLOT_TIMES.slice(chosen.index, chosen.index + chosen.count);
    if (times.some((time) => (dayLimits.held || []).includes(time))) blocked = 'You have another booking at that time.';
    else if (slotsLeft < 1) blocked = `You have booked your ${dayLimits.slotsPerDay / 2} hours for this day.`;
    else if (bookingsLeft < 1) blocked = `You hold ${dayLimits.maxActiveBookings} bookings already. Finish or cancel one first.`;
  }

  const open = (kind) => setAsk({ kind, phase: 'ask', key: crypto.randomUUID() });

  const afterChange = () => {
    refresh();
    loadLimits();
    loadBookings();
  };

  const book = async () => {
    setAsk((current) => ({ ...current, phase: 'working' }));
    try {
      // One key per attempt: if the request is retried, the server returns the first result.
      const res = await apiFetch('/bookings', {
        method: 'POST',
        headers: { ...JSON_HEADERS, 'Idempotency-Key': ask.key },
        body: JSON.stringify({
          spaceId,
          spaceName: room.name,
          spaceType: room.type || '',
          ...appointment(date, from, chosen.count),
          notes: '',
        }),
      });
      const body = await res.json();
      if (res.status === 409 && body.code === 'SLOT_TAKEN') {
        // Someone else got there first: show it as taken, so it can be queued for instead.
        throw new Error('That slot was just taken. You can join the waitlist for it.');
      }
      if (!res.ok) throw new Error(body.error || 'Failed to book');
      setAsk((current) => ({ ...current, phase: 'done', span, day: date }));
      setChoice(null);
    } catch (err) {
      setAsk(null);
      notify(err.message, 'bad');
    }
    afterChange();
  };

  const joinWaitlist = async () => {
    setAsk((current) => ({ ...current, phase: 'working' }));
    try {
      const res = await apiFetch('/waitlist', {
        method: 'POST',
        headers: JSON_HEADERS,
        body: JSON.stringify({ spaceId, ...appointment(date, from, 1) }),
      });
      const body = await res.json();
      if (!res.ok) throw new Error(body.error || 'Failed to join the waitlist');
      setAsk((current) => ({ ...current, phase: 'done', span, day: date, entry: body.entry }));
      setChoice(null);
    } catch (err) {
      setAsk(null);
      notify(err.message, 'bad');
    }
    afterChange();
  };

  let action;
  if (!chosen) {
    action = <button type="button" className="btn btn--go btn--wide" disabled>Choose a time above</button>;
  } else if (chosen.state === 'mine') {
    action = <Link className="btn btn--wide" to="/bookings">This one is yours. Open My bookings <Icon name="arrow-right" /></Link>;
  } else if (!user) {
    // After signing in the visitor comes back to this room with the same time chosen.
    action = (
      <Link className="btn btn--go btn--wide" to="/login" state={{ from: `/spaces/${spaceId}?date=${date}&time=${from}` }}>
        Sign in to {waiting ? 'join the waitlist' : 'book'} <Icon name="arrow-right" />
      </Link>
    );
  } else if (waiting) {
    action = (
      <button type="button" className="btn btn--held btn--wide btn--wrap" onClick={() => open('wait')}>
        Join the waitlist for <span className="num">{span}</span>
      </button>
    );
  } else {
    action = (
      <button type="button" className="btn btn--go btn--wide btn--wrap" onClick={() => open('book')} disabled={Boolean(blocked)}>
        Book <span className="num">{span}</span>
      </button>
    );
  }

  const offered = ask?.entry?.status === 'offered';
  // When the dialog turns from the question into the result, the keyboard moves to the result's
  // main link (the button that was pressed is gone).
  const focusWhenShown = useCallback((element) => element?.focus(), []);

  return (
    <section className="section booking" aria-labelledby="booking-title">
      <div className="section-head">
        <h2 className="section-title display" id="booking-title">Pick a time</h2>
        <span className="quiet">Times are the venue&apos;s. It is <span className="num">{clock.time}</span> there.</span>
      </div>

      <DateStrip days={days} today={today} value={date} onChange={changeDay} />

      <div className="booking__day">
        <div className="booking__dayhead">
          <h3 className="booking__date display">{dayLabel(date, today)}{dayLabel(date, today) !== dayName(date) && <span className="quiet"> {dayName(date)}</span>}</h3>
          <ul className="legend" aria-hidden="true">
            <li className="legend__item"><span className="legend__swatch" />Free</li>
            <li className="legend__item"><span className="legend__swatch legend__swatch--taken" />Taken</li>
            <li className="legend__item"><span className="legend__swatch legend__swatch--held" />Held</li>
            {user && <li className="legend__item"><span className="legend__swatch legend__swatch--mine" />Yours</li>}
            <li className="legend__item"><span className="legend__swatch legend__swatch--past" />Past</li>
          </ul>
        </div>
        <Timeline
          key={date}
          cells={cells}
          chosen={chosen}
          onChoose={choose}
          onStretch={stretch}
          label={`Half hours on ${dayName(date)}`}
        />
        {cells && cells.every((cell) => cell.state === 'past') && (
          <p className="booking__over">The last slot of this day has ended. Pick another day above.</p>
        )}
      </div>

      <div className={`booking__bar ${dayLimits ? '' : 'booking__bar--plain'}`}>
        <div className="booking__choice" aria-live="polite">
          {chosen ? (
            <>
              <p className="label">{waiting ? 'Taken, but you can queue' : chosen.state === 'mine' ? 'Your booking' : 'Your choice'}</p>
              <p className="booking__span num">{span}</p>
              <p className="quiet">{dayName(date)} · {lengthText(chosen.count)}</p>
              {chosen.state === 'free' && (
                <div className="booking__length" role="group" aria-label="Length">
                  <button type="button" className="btn btn--small" onClick={() => stretch(chosen.count - 1)} disabled={chosen.count <= 1} aria-label="Half an hour shorter">
                    <Icon name="minus" size={16} />
                  </button>
                  <span className="num">{lengthText(chosen.count)}</span>
                  <button type="button" className="btn btn--small" onClick={() => stretch(chosen.count + 1)} disabled={chosen.count >= chosen.most} aria-label="Half an hour longer">
                    <Icon name="plus" size={16} />
                  </button>
                </div>
              )}
            </>
          ) : (
            <>
              <p className="label">Your choice</p>
              <p className="booking__span booking__span--none">Nothing yet</p>
              <p className="quiet">Press a free half hour. A taken one lets you join its waitlist.</p>
            </>
          )}
        </div>

        {dayLimits && (
          <div className="booking__allowance">
            <Meter
              label="Your hours this day"
              total={dayLimits.slotsPerDay}
              used={dayLimits.slotsUsed}
              adding={chosen?.state === 'free' ? chosen.count : 0}
              caption={`${(dayLimits.slotsUsed + (chosen?.state === 'free' ? chosen.count : 0)) / 2} of ${dayLimits.slotsPerDay / 2} h`}
            />
            <Meter
              label="Bookings you hold"
              total={dayLimits.maxActiveBookings}
              used={dayLimits.activeBookings}
              adding={chosen?.state === 'free' ? 1 : 0}
              caption={`${dayLimits.activeBookings + (chosen?.state === 'free' ? 1 : 0)} of ${dayLimits.maxActiveBookings}`}
            />
          </div>
        )}

        <div className="booking__action">
          {action}
          {blocked && <p className="form__error">{blocked}</p>}
          {room.presence?.required && (
            <p className="booking__note"><Icon name="key" size={16} /> Check-in here needs the code on the screen by the door.</p>
          )}
        </div>
      </div>

      {ask && (
        <Dialog
          narrow
          title={ask.phase === 'done' ? (ask.kind === 'book' ? 'It is yours' : offered ? 'It just opened up' : 'You are in line') : ask.kind === 'book' ? 'Book this?' : 'Join the waitlist?'}
          onClose={() => setAsk(null)}
        >
          <div className="stub">
            <p className="label">{room.type}</p>
            <p className="stub__room display">{room.name}</p>
            <p className="stub__when num">{ask.phase === 'done' ? ask.span : span}</p>
            <p className="quiet">{dayName(ask.phase === 'done' ? ask.day : date)}</p>
            {ask.phase === 'done' && (
              <span className={`stamp stub__stamp ${ask.kind === 'wait' ? 'stamp--held' : ''}`}>
                {ask.kind === 'book' ? 'Booked' : offered ? 'Held' : 'Queued'}
              </span>
            )}
          </div>
          {ask.phase !== 'done' && ask.kind === 'book' && (
            <p>
              Check in from 10 minutes before the start until 5 minutes after it, or the room is released
              to the next person.
            </p>
          )}
          {ask.phase !== 'done' && ask.kind === 'wait' && (
            <p>
              This time is taken. If it is cancelled or the person does not show up, it is offered to the
              waitlist in order, and you get 10 minutes to confirm.
            </p>
          )}
          {ask.phase === 'done' && ask.kind === 'book' && (
            <p>Check in under My bookings when you get there. The countdown is on your ticket.</p>
          )}
          {ask.phase === 'done' && ask.kind === 'wait' && (
            <p>
              {offered
                ? 'The slot is being held for you. Confirm it under My bookings within 10 minutes.'
                : 'If it frees up, it is offered to you under My bookings.'}
            </p>
          )}
          <div className="dialog__foot">
            {ask.phase === 'done' ? (
              <>
                <button type="button" className="btn" onClick={() => setAsk(null)}>Done</button>
                <Link className="btn btn--solid" ref={focusWhenShown} to="/bookings">My bookings <Icon name="arrow-right" /></Link>
              </>
            ) : (
              <>
                <button type="button" className="btn" onClick={() => setAsk(null)}>Not now</button>
                <button
                  type="button"
                  data-autofocus
                  className={`btn ${ask.kind === 'book' ? 'btn--go' : 'btn--held'}`}
                  onClick={ask.kind === 'book' ? book : joinWaitlist}
                  disabled={ask.phase === 'working'}
                >
                  {ask.phase === 'working' ? 'One moment…' : ask.kind === 'book' ? 'Book it' : 'Join the waitlist'}
                </button>
              </>
            )}
          </div>
        </Dialog>
      )}
    </section>
  );
}
