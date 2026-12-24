import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { apiFetch } from '../api';
import BookingPanel from '../components/BookingPanel';
import Dialog from '../components/Dialog';
import Icon from '../components/Icon';
import PresenceSetup from '../components/PresenceSetup';
import RoomForm from '../components/RoomForm';
import RoomPhoto from '../components/RoomPhoto';
import Skeleton from '../components/Skeleton';
import StarRating from '../components/StarRating';
import { useFeedback } from '../components/feedbackContext';
import { canManage, deleteRoom, updateRoom } from '../roomRequests';
import { requestedSlot } from '../slots';
import { fullDate, venueNow } from '../venueClock';
import '../styles/room.css';

function reviewDate(createdAt) {
  const written = new Date(createdAt);
  return Number.isNaN(written.getTime()) ? '' : fullDate(venueNow(written).date);
}

export default function SpaceDetail({ user }) {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const { notify, confirm } = useFeedback();

  // What is known about the room, tagged with the room it is about: a page that moves on to
  // another room starts from nothing again.
  const [loaded, setLoaded] = useState({ id: '', room: null });
  const [reviews, setReviews] = useState([]);
  const loading = loaded.id !== id;
  const room = loading ? null : loaded.room;

  // Counted up to read the room again after it was changed.
  const [round, setRound] = useState(0);
  const fetchRoom = useCallback(() => setRound((count) => count + 1), []);

  useEffect(() => {
    let current = true;
    apiFetch(`/spaces/${id}`)
      .then((res) => (res.ok ? res.json() : null))
      .catch(() => null)
      .then((found) => { if (current) setLoaded({ id, room: found }); });
    return () => { current = false; };
  }, [id, round]);

  useEffect(() => {
    let current = true;
    apiFetch(`/reviews?spaceId=${id}`)
      .then((res) => (res.ok ? res.json() : {}))
      .then((data) => { if (current) setReviews(data.reviews || []); })
      .catch(() => {});
    return () => { current = false; };
  }, [id]);

  // The day and slot the link asked for, read once: later changes are the visitor's own.
  const [wanted] = useState(() => requestedSlot(searchParams, venueNow()));

  const manages = canManage(user, room);
  // The edit form is open while the address says ?edit=true, so the list page can link to it.
  const editing = manages && searchParams.get('edit') === 'true';
  const setEditing = (on) => {
    const next = new URLSearchParams(searchParams);
    if (on) next.set('edit', 'true');
    else next.delete('edit');
    setSearchParams(next, { replace: true, state: location.state });
  };

  const backTo = `/spaces${location.state?.back || ''}`;
  const sortedReviews = useMemo(
    () => [...reviews].sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt))),
    [reviews],
  );

  if (loading) {
    return (
      <main className="page" aria-busy="true">
        <div className="room">
          <Skeleton className="room__photo-loading" />
          <div className="room__facts">
            <Skeleton width="30%" height={12} />
            <Skeleton width="85%" height={56} />
            <Skeleton lines={3} />
          </div>
        </div>
      </main>
    );
  }

  if (!room) {
    return (
      <main className="page">
        <div className="empty">
          <h1 className="empty__title display">No such room</h1>
          <p>It may have been removed. <Link className="link" to="/spaces">See all rooms</Link></p>
        </div>
      </main>
    );
  }

  const amenities = room.amenities || [];

  const save = async (form, file) => {
    const { photoProblem } = await updateRoom(id, form, file);
    if (photoProblem) notify(`The room was updated, but its photo could not be stored (${photoProblem}).`, 'bad');
    else notify('The room was updated.', 'good');
    setEditing(false);
    fetchRoom();
  };

  const remove = async () => {
    const sure = await confirm({
      title: 'Delete this room?',
      body: `${room.name} will be removed from the list. This can not be undone.`,
      action: 'Delete it',
      danger: true,
    });
    if (!sure) return;
    try {
      await deleteRoom(id);
      notify(`${room.name} was deleted.`, 'good');
      navigate('/spaces');
    } catch (err) {
      notify(err.message, 'bad');
    }
  };

  return (
    <main className="page">
      <div className="room__top">
        <Link className="room__back" to={backTo}><Icon name="arrow-left" size={18} /> All rooms</Link>
        {manages && (
          <div className="actions">
            <button type="button" className="btn btn--small" onClick={() => setEditing(true)}><Icon name="pencil" size={16} /> Edit</button>
            <button type="button" className="btn btn--small btn--danger" onClick={remove}><Icon name="trash" size={16} /> Delete</button>
          </div>
        )}
      </div>

      <div className="room">
        <figure className="room__picture">
          <RoomPhoto room={room} width={720} height={480} eager />
          {!room.photoUrl && <figcaption className="room__caption">A stock photo for this kind of room, not this room itself.</figcaption>}
        </figure>
        <div className="room__facts">
          <p className="label">{room.type}</p>
          <h1 className="room__name display">{room.name}</h1>
          {room.description && <p className="room__description">{room.description}</p>}
          <dl className="room__list">
            <div>
              <dt className="label">Seats</dt>
              <dd className="num">{room.capacity}</dd>
            </div>
            <div>
              <dt className="label">Rating</dt>
              <dd>
                {room.reviewCount > 0 ? (
                  <><StarRating rating={room.rating || 0} size={16} /> <span className="num">{room.rating}</span> <span className="quiet">({room.reviewCount})</span></>
                ) : (
                  <span className="quiet">No reviews yet</span>
                )}
              </dd>
            </div>
            <div>
              <dt className="label">Check-in</dt>
              <dd>{room.presence?.required ? 'Code at the door' : 'One tap'}</dd>
            </div>
          </dl>
          {amenities.length > 0 && (
            <ul className="room__amenities" aria-label="Amenities">
              {amenities.map((name) => <li key={name}><Icon name="check" size={16} /> {name}</li>)}
            </ul>
          )}
        </div>
      </div>

      <BookingPanel key={id} room={room} user={user} wanted={wanted} />

      {manages && <PresenceSetup room={room} onChanged={fetchRoom} />}

      <section className="section" aria-labelledby="reviews-title">
        <div className="section-head">
          <h2 className="section-title display" id="reviews-title">Reviews</h2>
          <span className="num quiet">{reviews.length}</span>
        </div>
        {sortedReviews.length === 0 ? (
          <p className="quiet">Nobody has reviewed this room yet. You can after you have checked in to a booking here.</p>
        ) : (
          <ul className="reviews">
            {sortedReviews.map((review) => (
              <li key={review.reviewId} className="review">
                <div className="review__head">
                  <StarRating rating={review.rating} />
                  {/* when it was written is an instant; the page shows the venue's date for it */}
                  <time className="num quiet" dateTime={review.createdAt}>{reviewDate(review.createdAt)}</time>
                </div>
                {review.comment && <p>{review.comment}</p>}
              </li>
            ))}
          </ul>
        )}
      </section>

      {editing && (
        <Dialog title="Edit the room" onClose={() => setEditing(false)}>
          <RoomForm room={room} submitLabel="Save changes" busyLabel="Saving…" onSubmit={save} onCancel={() => setEditing(false)} />
        </Dialog>
      )}
    </main>
  );
}
