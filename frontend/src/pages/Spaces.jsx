import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { apiFetch } from '../api';
import { roomsFreeAt } from '../availability';
import Dialog from '../components/Dialog';
import Icon from '../components/Icon';
import RoomCard from '../components/RoomCard';
import RoomForm from '../components/RoomForm';
import Skeleton from '../components/Skeleton';
import { useFeedback } from '../components/feedbackContext';
import useNow from '../hooks/useNow';
import {
  NO_FILTERS, ROOM_TYPES, SEAT_STEPS, SORTS, activeFilterCount, amenitiesOf, filterRooms, readFilters,
  sortRooms, writeFilters,
} from '../roomFilters';
import { canManage, createRoom, deleteRoom } from '../roomRequests';
import { firstOpenDay, heldTimes, upcomingSlot } from '../slots';
import { dayLabel, venueNow } from '../venueClock';
import '../styles/rooms.css';

const still = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
const pause = (milliseconds) => new Promise((resolve) => { setTimeout(resolve, milliseconds); });

export default function Spaces({ user }) {
  const navigate = useNavigate();
  const { notify, confirm } = useFeedback();
  const [params, setParams] = useSearchParams();
  const [rooms, setRooms] = useState(null);          // null while the first answer is on its way
  const [failed, setFailed] = useState(false);
  const [bookings, setBookings] = useState([]);
  const [adding, setAdding] = useState(false);
  const [spot, setSpot] = useState('');              // the room "Surprise me" is on
  const [picking, setPicking] = useState(false);
  // The amenity choices are folded away until asked for, unless the address already uses them.
  const [moreOpen, setMoreOpen] = useState(() => readFilters(params).amenities.length > 0);
  const alive = useRef(true);
  const instant = useNow(30000);
  const clock = useMemo(() => venueNow(instant), [instant]);
  const userId = user?.userId;

  const filters = useMemo(() => readFilters(params), [params]);
  // The filters live in the address, so a filtered list can be bookmarked, shared and come
  // back to. Typing replaces the entry instead of adding one for every letter.
  const change = (changes) => setParams(writeFilters({ ...filters, ...changes }), { replace: true });

  // Counted up to read the list again after a room was added or deleted.
  const [round, setRound] = useState(0);
  const loadRooms = () => setRound((count) => count + 1);

  useEffect(() => {
    let current = true;
    apiFetch('/spaces')
      .then((res) => res.json())
      .then((data) => {
        if (!current) return;
        setRooms(data.spaces || []);
        setFailed(false);
      })
      .catch(() => {
        if (!current) return;
        setFailed(true);
        setRooms((before) => before || []);
      });
    return () => { current = false; };
  }, [round]);

  // Whether this page is still on screen, for work that goes on after a wait.
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, []);

  // The viewer's own bookings, to draw their slots as theirs on the cards.
  useEffect(() => {
    if (!userId) return undefined;
    let current = true;
    apiFetch('/bookings')
      .then((res) => (res.ok ? res.json() : {}))
      .then((data) => { if (current) setBookings(data.bookings || []); })
      .catch(() => {});
    return () => { current = false; };
  }, [userId]);

  const shown = useMemo(() => sortRooms(filterRooms(rooms || [], filters), filters.sort), [rooms, filters]);
  const amenityChoices = useMemo(() => amenitiesOf(rooms || []), [rooms]);
  const narrowed = activeFilterCount(filters);
  const day = firstOpenDay(clock);
  const back = params.toString() ? `?${params.toString()}` : '';

  const toggleAmenity = (name) => change({
    amenities: filters.amenities.includes(name)
      ? filters.amenities.filter((other) => other !== name)
      : [...filters.amenities, name],
  });

  // Pick one of the listed rooms that is free in the next slot and open it with that slot
  // chosen. The highlight runs over a few of the free rooms first, then stops on the pick.
  const surprise = async () => {
    if (picking || !shown.length) return;
    setPicking(true);
    const slot = upcomingSlot(clock);
    const answers = {};
    await Promise.all(shown.map(async (room) => {
      try {
        const res = await apiFetch(`/spaces/${room.spaceId}/availability?date=${slot.date}`);
        if (res.ok) answers[room.spaceId] = await res.json();
      } catch {
        /* a room that did not answer is not offered */
      }
    }));
    const free = roomsFreeAt(shown, answers, slot.time);
    if (!alive.current) return;
    if (!free.length) {
      notify(`None of ${narrowed ? 'these rooms' : 'the rooms'} is free at ${slot.time} ${dayLabel(slot.date, clock.date).toLowerCase()}.`, 'bad');
      setPicking(false);
      return;
    }
    const pick = free[Math.floor(Math.random() * free.length)];
    if (!still() && free.length > 1) {
      for (let pass = 0; pass < 8; pass += 1) {
        setSpot(free[pass % free.length].spaceId);
        await pause(70 + pass * 18);
        if (!alive.current) return;
      }
    }
    setSpot(pick.spaceId);
    await pause(still() ? 0 : 450);
    if (!alive.current) return;
    navigate(`/spaces/${pick.spaceId}?date=${slot.date}&time=${slot.time}`, { state: { back } });
  };

  const remove = async (room) => {
    const sure = await confirm({
      title: 'Delete this room?',
      body: `${room.name} will be removed from the list. This can not be undone.`,
      action: 'Delete it',
      danger: true,
    });
    if (!sure) return;
    try {
      await deleteRoom(room.spaceId);
      notify(`${room.name} was deleted.`, 'good');
      loadRooms();
    } catch (err) {
      notify(err.message, 'bad');
    }
  };

  const add = async (form, file) => {
    const { room, photoProblem } = await createRoom(form, file);
    setAdding(false);
    if (photoProblem) notify(`${room.name} was added, but its photo could not be stored (${photoProblem}). Try again from Edit.`, 'bad');
    else notify(`${room.name} was added.`, 'good');
    loadRooms();
  };

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title display">Rooms</h1>
          <p className="page-note">Every room, with how its day looks {day === clock.date ? 'today' : 'tomorrow'}.</p>
        </div>
        <div className="actions">
          <button type="button" className="btn" onClick={surprise} disabled={picking || !shown.length}>
            <Icon name="shuffle" /> {picking ? 'Picking…' : 'Surprise me'}
          </button>
          {user && (
            <button type="button" className="btn btn--solid" onClick={() => setAdding(true)}>
              <Icon name="plus" /> Add a room
            </button>
          )}
        </div>
      </div>

      <section className="finder" aria-label="Find a room">
        <div className="finder__row">
          <label className="finder__search">
            <span className="visually-hidden">Search rooms</span>
            <Icon name="search" />
            <input
              className="input"
              type="search"
              placeholder="Search by name or description"
              value={filters.q}
              onChange={(event) => change({ q: event.target.value })}
            />
          </label>
          <div className="toggles toggles--joined" role="group" aria-label="Type of room">
            <button type="button" className="toggle" aria-pressed={!filters.type} onClick={() => change({ type: '' })}>All</button>
            {ROOM_TYPES.map((entry) => (
              <button
                key={entry.slug}
                type="button"
                className="toggle"
                aria-pressed={filters.type === entry.slug}
                onClick={() => change({ type: filters.type === entry.slug ? '' : entry.slug })}
              >
                {entry.label}
              </button>
            ))}
          </div>
          <label className="finder__pick">
            <span className="label">Seats</span>
            <select className="input" value={filters.seats} onChange={(event) => change({ seats: Number(event.target.value) })}>
              {[...new Set([...SEAT_STEPS, filters.seats])].sort((a, b) => a - b).map((seats) => (
                <option key={seats} value={seats}>{seats ? `${seats} or more` : 'Any'}</option>
              ))}
            </select>
          </label>
          <label className="finder__pick">
            <span className="label">Order</span>
            <select className="input" value={filters.sort} onChange={(event) => change({ sort: event.target.value })}>
              {SORTS.map((entry) => <option key={entry.value} value={entry.value}>{entry.label}</option>)}
            </select>
          </label>
        </div>
        {amenityChoices.length > 0 && (
          <details className="finder__more" open={moreOpen} onToggle={(event) => setMoreOpen(event.currentTarget.open)}>
            <summary>
              <Icon name="filter" size={16} />
              Amenities{filters.amenities.length > 0 && <span className="num"> ({filters.amenities.length})</span>}
            </summary>
            <div className="toggles" role="group" aria-label="Amenities the room must have">
              {amenityChoices.map((name) => (
                <button
                  key={name}
                  type="button"
                  className="toggle"
                  aria-pressed={filters.amenities.includes(name)}
                  onClick={() => toggleAmenity(name)}
                >
                  {name}
                </button>
              ))}
            </div>
          </details>
        )}
        <div className="finder__status">
          <p role="status">
            {rooms === null
              ? 'Loading the rooms…'
              : <><span className="num">{shown.length}</span> of <span className="num">{rooms.length}</span> rooms</>}
          </p>
          {narrowed > 0 && (
            <button type="button" className="text-btn" onClick={() => setParams(writeFilters({ ...NO_FILTERS, sort: filters.sort }), { replace: true })}>
              Clear {narrowed === 1 ? 'the filter' : `${narrowed} filters`}
            </button>
          )}
        </div>
      </section>

      {rooms === null ? (
        <div className="rooms-grid" aria-busy="true">
          {[0, 1, 2].map((index) => (
            <div key={index} className="roomcard roomcard--loading">
              <Skeleton className="roomcard__photo-loading" />
              <div className="roomcard__body">
                <Skeleton width="40%" height={12} />
                <Skeleton width="80%" height={34} />
                <Skeleton lines={2} />
              </div>
            </div>
          ))}
        </div>
      ) : shown.length > 0 ? (
        <div className="rooms-grid">
          {shown.map((room) => (
            <RoomCard
              key={room.spaceId}
              room={room}
              clock={clock}
              mine={heldTimes(bookings, room.spaceId, day)}
              back={back}
              spot={spot === room.spaceId}
              manage={canManage(user, room) ? { onDelete: remove } : null}
            />
          ))}
        </div>
      ) : (
        <div className="empty">
          <h2 className="empty__title display">{failed ? 'The rooms could not be loaded' : rooms.length ? 'No room matches' : 'No rooms yet'}</h2>
          {failed ? (
            <p><button type="button" className="text-btn" onClick={loadRooms}>Try again</button></p>
          ) : rooms.length ? (
            <p>
              Nothing fits all of that.{' '}
              <button type="button" className="text-btn" onClick={() => setParams(writeFilters({ ...NO_FILTERS, sort: filters.sort }), { replace: true })}>
                Clear the filters
              </button>
            </p>
          ) : (
            <p>{user ? 'Add the first one with the button above.' : 'Sign in to add the first one.'}</p>
          )}
        </div>
      )}

      {adding && (
        <Dialog title="Add a room" onClose={() => setAdding(false)}>
          <RoomForm submitLabel="Add the room" busyLabel="Adding…" onSubmit={add} onCancel={() => setAdding(false)} />
        </Dialog>
      )}
    </main>
  );
}
