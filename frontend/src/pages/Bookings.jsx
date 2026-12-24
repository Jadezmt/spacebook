import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../api';
import { PAST_LABELS, noticeText, sortBookings, whenText } from '../bookingLists';
import Dialog from '../components/Dialog';
import Icon from '../components/Icon';
import Skeleton from '../components/Skeleton';
import { BookingTicket, OfferTicket } from '../components/Ticket';
import { useFeedback } from '../components/feedbackContext';
import useNow from '../hooks/useNow';
import { venueNow } from '../venueClock';
import '../styles/bookings.css';

const REFRESH_MS = 15000;   // an offer can arrive at any moment while this page is open

function ReviewDialog({ booking, onClose, onSent }) {
  const { notify } = useFeedback();
  const [rating, setRating] = useState(5);
  const [hover, setHover] = useState(0);
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    try {
      const res = await apiFetch('/reviews', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          spaceId: booking.spaceId,
          spaceName: booking.spaceName,
          bookingId: booking.bookingId,
          rating,
          comment,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to review');
      notify('Thank you. Your review is on the room\'s page.', 'good');
      onSent();
    } catch (err) {
      notify(err.message, 'bad');
      setBusy(false);
    }
  };

  // The stars are one control: the arrow keys change the rating.
  const onKeyDown = (event) => {
    const step = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const next = Math.max(1, Math.min(5, rating + step));
    setRating(next);
    event.currentTarget.querySelectorAll('button')[next - 1]?.focus();
  };

  return (
    <Dialog title="Write a review" narrow onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <p className="quiet">{booking.spaceName}</p>
        <div className="field">
          <span className="field__label" id="rating-label">Rating</span>
          <div className="star-pick" role="radiogroup" aria-labelledby="rating-label" onKeyDown={onKeyDown} onMouseLeave={() => setHover(0)}>
            {[1, 2, 3, 4, 5].map((star) => (
              <button
                key={star}
                type="button"
                role="radio"
                aria-checked={rating === star}
                aria-label={`${star} ${star === 1 ? 'star' : 'stars'}`}
                tabIndex={rating === star ? 0 : -1}
                className={`star-pick__star ${star <= (hover || rating) ? 'star-pick__star--lit' : ''}`}
                onMouseEnter={() => setHover(star)}
                onClick={() => setRating(star)}
              >
                <Icon name="star" size={28} />
              </button>
            ))}
          </div>
        </div>
        <label className="field">
          <span className="field__label">What was it like?</span>
          <textarea className="input" rows={4} value={comment} onChange={(event) => setComment(event.target.value)} />
        </label>
        <div className="dialog__foot">
          <button type="button" className="btn" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn--solid" disabled={busy}>{busy ? 'Sending…' : 'Send the review'}</button>
        </div>
      </form>
    </Dialog>
  );
}

export default function Bookings({ user, onBookings }) {
  const { notify, confirm } = useFeedback();
  const [bookings, setBookings] = useState(null);     // null while the first answer is on its way
  const [waitlist, setWaitlist] = useState([]);
  const [rooms, setRooms] = useState({});
  const [reviewedIds, setReviewedIds] = useState(() => new Set());
  const [reviewing, setReviewing] = useState(null);
  const [justCheckedIn, setJustCheckedIn] = useState('');
  const now = useNow(1000);
  const today = venueNow(now).date;
  const userId = user?.userId;

  // Whatever this page learns about the bookings, the navigation bar's count learns too.
  const keep = useCallback((items) => {
    setBookings(items);
    onBookings?.(items);
  }, [onBookings]);

  const fetchBookings = useCallback(async () => {
    try {
      const res = await apiFetch('/bookings');
      const data = await res.json();
      keep(data.bookings || []);
    } catch {
      setBookings((current) => current || []);
    }
  }, [keep]);

  const fetchWaitlist = useCallback(async () => {
    try {
      const res = await apiFetch('/waitlist');
      const data = await res.json();
      setWaitlist(data.entries || []);
    } catch {
      /* the next round asks again */
    }
  }, []);

  const fetchReviewed = useCallback(async () => {
    try {
      const res = await apiFetch(`/reviews?userId=${userId}`);
      const data = await res.json();
      setReviewedIds(new Set((data.reviews || []).map((review) => review.bookingId)));
    } catch {
      /* without it every checked-in booking offers a review; the server refuses a second one */
    }
  }, [userId]);

  useEffect(() => {
    if (!userId) return undefined;
    fetchBookings();
    fetchWaitlist();
    fetchReviewed();
    // The rooms, for their pictures and for which of them want a code at check-in.
    apiFetch('/spaces')
      .then((res) => (res.ok ? res.json() : {}))
      .then((data) => setRooms(Object.fromEntries((data.spaces || []).map((room) => [room.spaceId, room]))))
      .catch(() => {});
    const refresh = setInterval(() => { fetchBookings(); fetchWaitlist(); }, REFRESH_MS);
    return () => clearInterval(refresh);
  }, [userId, fetchBookings, fetchWaitlist, fetchReviewed]);

  const lists = useMemo(() => sortBookings(bookings || [], now), [bookings, now]);
  const waiting = waitlist.filter((entry) => entry.status === 'waiting');

  // Resolves to nothing on success, { needsCode } or { wrongCode } when the room's display
  // has to be read first.
  const checkIn = async (booking, typedCode) => {
    try {
      const res = await apiFetch(`/bookings/${booking.bookingId}/checkin`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(typedCode ? { code: typedCode } : {}),
      });
      const data = await res.json();
      if (data.code === 'CODE_REQUIRED') return { needsCode: true };
      if (data.code === 'WRONG_CODE') {
        return {
          wrongCode: `That is not the code on the display. ${data.attemptsLeft} ${data.attemptsLeft === 1 ? 'try' : 'tries'} left.`,
        };
      }
      if (!res.ok) throw new Error(data.error || 'Check-in failed');
      setJustCheckedIn(booking.bookingId);
      notify(`You are checked in to ${booking.spaceName}.`, 'good');
    } catch (err) {
      if (err.message.includes('not started')) notify('Your booking has not started yet.', 'bad');
      else if (err.message.includes('5 minutes')) notify('The check-in window has closed.', 'bad');
      else notify(err.message, 'bad');
    }
    fetchBookings();
    return null;
  };

  const cancel = async (booking) => {
    const sure = await confirm({
      title: 'Cancel this booking?',
      body: `${booking.spaceName}, ${whenText(booking, today).day.toLowerCase()} ${whenText(booking, today).span}. The room goes to whoever is waiting for it.`,
      action: 'Cancel the booking',
      cancel: 'Keep it',
      danger: true,
    });
    if (!sure) return;
    try {
      const res = await apiFetch(`/bookings/${booking.bookingId}/cancel`, { method: 'PUT' });
      if (!res.ok) throw new Error('The booking could not be cancelled');
      notify(`${booking.spaceName} was cancelled.`);
    } catch (err) {
      notify(err.message, 'bad');
    }
    fetchBookings();
    fetchWaitlist();
  };

  const confirmOffer = async (booking) => {
    try {
      const res = await apiFetch(`/bookings/${booking.bookingId}/confirm`, { method: 'PUT' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to confirm');
      notify(`${booking.spaceName} is yours. Remember to check in.`, 'good');
    } catch (err) {
      notify(err.message, 'bad');
    }
    fetchBookings();
    fetchWaitlist();
  };

  const declineOffer = async (booking) => {
    try {
      const res = await apiFetch(`/bookings/${booking.bookingId}/cancel`, { method: 'PUT' });
      if (!res.ok) throw new Error('The offer could not be declined');
      notify('Declined. It goes to the next person in line.');
    } catch (err) {
      notify(err.message, 'bad');
    }
    fetchBookings();
    fetchWaitlist();
  };

  const leaveWaitlist = async (entry) => {
    try {
      const res = await apiFetch(`/waitlist/${entry.waitlistId}`, { method: 'DELETE' });
      if (!res.ok) throw new Error('Failed to leave the waitlist');
      notify('You left the waitlist.');
    } catch (err) {
      notify(err.message, 'bad');
    }
    fetchWaitlist();
  };

  const dismiss = async (booking) => {
    // Shown as read at once; the server is told after.
    keep(bookings.map((other) => (other.bookingId === booking.bookingId ? { ...other, notificationRead: true } : other)));
    try {
      await apiFetch(`/bookings/${booking.bookingId}/dismiss`, { method: 'PUT' });
    } catch {
      /* it comes back with the next refresh and can be dismissed again */
    }
  };

  if (!user) {
    return (
      <main className="page">
        <div className="page-head"><h1 className="page-title display">My bookings</h1></div>
        <div className="empty">
          <h2 className="empty__title display">Sign in to see them</h2>
          <p><Link className="btn btn--solid" to="/login">Sign in</Link></p>
        </div>
      </main>
    );
  }

  const nothing = bookings !== null && !lists.offers.length && !lists.notices.length
    && !lists.upcoming.length && !lists.past.length && !waiting.length;

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title display">My bookings</h1>
          <p className="page-note">Check in from 10 minutes before the start. Five minutes after it, the room is released.</p>
        </div>
        <Link className="btn" to="/spaces">Find a room <Icon name="arrow-right" /></Link>
      </div>

      {bookings === null && (
        <div className="tickets" aria-busy="true">
          {[0, 1].map((index) => (
            <div key={index} className="ticket ticket--loading">
              <Skeleton className="ticket__photo" />
              <div className="ticket__main">
                <Skeleton width="30%" height={12} />
                <Skeleton width="70%" height={36} />
                <Skeleton width="45%" height={18} />
              </div>
              <div className="ticket__stub"><Skeleton width="60%" height={40} /></div>
            </div>
          ))}
        </div>
      )}

      {nothing && (
        <div className="empty">
          <h2 className="empty__title display">Nothing booked</h2>
          <p>Your tickets show up here, with a countdown to check-in.</p>
          <p><Link className="btn btn--solid" to="/spaces">Find a room</Link></p>
        </div>
      )}

      {lists.notices.length > 0 && (
        <section className="section" aria-labelledby="notices-title">
          <h2 className="visually-hidden" id="notices-title">Notices</h2>
          <ul className="notices">
            {lists.notices.map((booking) => (
              <li key={booking.bookingId} className={`notice notice--${booking.status}`}>
                <span className={`mark ${booking.status === 'completed' ? '' : 'mark--taken'}`}>
                  {booking.status === 'completed' ? 'Ended' : 'Released'}
                </span>
                <span className="notice__text">{noticeText(booking)}</span>
                <button type="button" className="icon-btn" onClick={() => dismiss(booking)} aria-label="Dismiss this notice">
                  <Icon name="close" size={18} />
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Waitlist offers: a freed slot held for this user until the countdown ends */}
      {lists.offers.length > 0 && (
        <section className="section" aria-labelledby="offers-title">
          <div className="section-head">
            <h2 className="section-title display" id="offers-title">A slot opened up</h2>
            <span className="num quiet">{lists.offers.length}</span>
          </div>
          <div className="tickets">
            {lists.offers.map((booking) => (
              <OfferTicket
                key={booking.bookingId}
                booking={booking}
                room={rooms[booking.spaceId]}
                now={now}
                today={today}
                onConfirm={confirmOffer}
                onDecline={declineOffer}
              />
            ))}
          </div>
        </section>
      )}

      {lists.upcoming.length > 0 && (
        <section className="section" aria-labelledby="upcoming-title">
          <div className="section-head">
            <h2 className="section-title display" id="upcoming-title">Upcoming</h2>
            <span className="num quiet">{lists.upcoming.length}</span>
          </div>
          <div className="tickets">
            {lists.upcoming.map((booking) => (
              <BookingTicket
                key={booking.bookingId}
                booking={booking}
                room={rooms[booking.spaceId]}
                now={now}
                today={today}
                reviewed={reviewedIds.has(booking.bookingId)}
                justCheckedIn={justCheckedIn === booking.bookingId}
                onCheckIn={checkIn}
                onCancel={cancel}
                onReview={setReviewing}
              />
            ))}
          </div>
        </section>
      )}

      {waiting.length > 0 && (
        <section className="section" aria-labelledby="waiting-title">
          <div className="section-head">
            <h2 className="section-title display" id="waiting-title">Waitlist</h2>
            <span className="num quiet">{waiting.length}</span>
          </div>
          <ul className="rows">
            {waiting.map((entry) => {
              const when = whenText(entry, today);
              return (
                <li key={entry.waitlistId} className="row">
                  <span className="row__when"><span>{when.day}</span> <span className="num">{when.span}</span></span>
                  <span className="row__room">
                    <Link to={`/spaces/${entry.spaceId}`}>{entry.spaceName}</Link>
                    <span className="quiet"> · offered to you if it frees up</span>
                  </span>
                  <span className="mark mark--held">In line</span>
                  <button type="button" className="text-btn" onClick={() => leaveWaitlist(entry)}>Leave</button>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {lists.past.length > 0 && (
        <section className="section" aria-labelledby="past-title">
          <div className="section-head">
            <h2 className="section-title display" id="past-title">Past</h2>
            <span className="num quiet">{lists.past.length}</span>
          </div>
          <ul className="rows rows--past">
            {lists.past.map((booking) => {
              const when = whenText(booking, today);
              return (
                <li key={booking.bookingId} className="row">
                  <span className="row__when"><span>{when.day}</span> <span className="num">{when.span}</span></span>
                  <span className="row__room">{booking.spaceName}</span>
                  <span className={`mark ${booking.status === 'completed' ? 'mark--free' : ''}`}>
                    {PAST_LABELS[booking.status] || booking.status}
                  </span>
                  {booking.status === 'completed' && booking.checkedIn && !reviewedIds.has(booking.bookingId)
                    ? <button type="button" className="text-btn" onClick={() => setReviewing(booking)}>Review</button>
                    : <span />}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {reviewing && (
        <ReviewDialog
          booking={reviewing}
          onClose={() => setReviewing(null)}
          onSent={() => { setReviewing(null); fetchReviewed(); }}
        />
      )}
    </main>
  );
}
