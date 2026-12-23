import { useState, useEffect } from 'react';
import { apiFetch } from '../api';

export default function Bookings({ onDismiss, onNotificationsUpdate }) {
  const [bookings, setBookings] = useState([]);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState('');


  const [showReviewModal, setShowReviewModal] = useState(false);
  const [reviewTarget, setReviewTarget] = useState(null);
  const [reviewForm, setReviewForm] = useState({ rating: 5, comment: '' });
  const [reviewedBookingIds, setReviewedBookingIds] = useState(new Set());
  const [now, setNow] = useState(() => new Date());
  const [waitlist, setWaitlist] = useState([]);
  // Set while the user is typing the code from a room's display: { bookingId, spaceName, error }
  const [codePrompt, setCodePrompt] = useState(null);
  const [code, setCode] = useState('');

  const user = JSON.parse(localStorage.getItem('user') || '{}');

  const fetchBookings = async () => {
    try {
      const res = await apiFetch('/bookings');
      const data = await res.json();
      const items = data.bookings || [];
      setBookings(items);

      // Sync red dot count immediately
      if (onNotificationsUpdate) {
        const dNow = new Date();
        
        let sysCount = 0;
        let remCount = 0;
        
        items.forEach((b) => {
          // System notifications for released or completed bookings
          if ((b.status === 'released' || b.status === 'completed') && !b.notificationRead) {
            sysCount++;
            return;
          }
          
          if (b.status === 'confirmed' && !b.checkedIn) {
            const startTime = new Date(b.startTime);
            const expirationTime = new Date(startTime.getTime() + 5 * 60000);
            
            // If the 5 minute check-in window has passed, treat it as released locally
            if (dNow > expirationTime) {
              if (!b.notificationRead) {
                sysCount++;
              }
              return;
            }
            
            // Otherwise, it's a reminder if it's within 10 mins before start time
            const tenMinsFromNow = new Date(dNow.getTime() + 10 * 60000);
            if (startTime <= tenMinsFromNow) {
              remCount++;
            }
          }
        });
        
        onNotificationsUpdate(sysCount + remCount);
      }
    } catch (err) {
      console.error('Failed to fetch bookings:', err);
    } finally {
      setLoading(false);
    }
  };

  const fetchWaitlist = async () => {
    try {
      const res = await apiFetch('/waitlist');
      const data = await res.json();
      setWaitlist(data.entries || []);
    } catch (err) {
      console.error('Failed to fetch waitlist:', err);
    }
  };

  const fetchReviewedBookings = async () => {
    try {
      const res = await apiFetch(`/reviews?userId=${user.userId}`);
      const data = await res.json();
      const ids = new Set((data.reviews || []).map(r => r.bookingId));
      setReviewedBookingIds(ids);
    } catch (err) {
      console.error('Failed to fetch reviewed bookings:', err);
    }
  };

  useEffect(() => {
    fetchBookings();
    fetchReviewedBookings();
    fetchWaitlist();
    const interval = setInterval(() => setNow(new Date()), 1000);
    // An offer can arrive at any moment while this page is open.
    const refresh = setInterval(() => { fetchBookings(); fetchWaitlist(); }, 15000);
    return () => { clearInterval(interval); clearInterval(refresh); };
  }, []);

  const handleConfirmOffer = async (bookingId, spaceName) => {
    try {
      const res = await apiFetch(`/bookings/${bookingId}/confirm`, { method: 'PUT' });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to confirm');
      setToast(`"${spaceName}" is yours. Remember to check in.`);
    } catch (err) {
      setToast(err.message);
    }
    fetchBookings();
    fetchWaitlist();
    setTimeout(() => setToast(''), 3000);
  };

  const handleLeaveWaitlist = async (waitlistId) => {
    try {
      const res = await apiFetch(`/waitlist/${waitlistId}`, { method: 'DELETE' });
      if (!res.ok) throw new Error('Failed to leave the waitlist');
      setToast('Removed from the waitlist.');
    } catch (err) {
      setToast(err.message);
    }
    fetchWaitlist();
    setTimeout(() => setToast(''), 3000);
  };

  const timeLeft = (isoString) => {
    const seconds = Math.max(0, Math.floor((new Date(isoString) - now) / 1000));
    return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
  };


  const handleCheckIn = async (bookingId, spaceName, typedCode = '') => {
    try {
      const res = await apiFetch(`/bookings/${bookingId}/checkin`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(typedCode ? { code: typedCode } : {}),
      });
      const data = await res.json();
      if (data.code === 'CODE_REQUIRED') {
        // This room asks for proof of presence: the code on the screen by its door.
        setCode('');
        setCodePrompt({ bookingId, spaceName, error: '' });
        return;
      }
      if (data.code === 'WRONG_CODE') {
        setCode('');
        setCodePrompt({
          bookingId, spaceName,
          error: `That is not the code on the display. ${data.attemptsLeft} ${data.attemptsLeft === 1 ? 'try' : 'tries'} left.`,
        });
        return;
      }
      setCodePrompt(null);
      if (!res.ok) throw new Error(data.error);
      setToast(`"${spaceName}" checked in successfully!`);
      fetchBookings();
    } catch (err) {
      if (err.message.includes('not started')) {
        setToast('Your booking has not started yet.');
      } else if (err.message.includes('5 minutes')) {
        setToast('Check-in window has closed. You must check in within 5 minutes of start time.');
      } else {
        setToast(err.message);
      }
    }
    setTimeout(() => setToast(''), 3000);
  };

  const handleCancel = async (bookingId, spaceName) => {
    try {
      const res = await apiFetch(`/bookings/${bookingId}/cancel`, { method: 'PUT' });
      if (!res.ok) throw new Error('Failed to cancel bookings');
      setToast(`"${spaceName}" cancelled.`);
      fetchBookings();
      fetchWaitlist();
    } catch (err) {
      setToast(err.message);
    }
    setTimeout(() => setToast(''), 3000);
  };

  const handleSubmitReview = async () => {
    try {
      const res = await apiFetch(`/reviews`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          spaceId: reviewTarget.spaceId,
          spaceName: reviewTarget.spaceName,
          bookingId: reviewTarget.bookingId,
          rating: reviewForm.rating,
          comment: reviewForm.comment,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to review');
      setToast('Review submitted!');
      setShowReviewModal(false);
      fetchReviewedBookings();
    } catch (err) {
      setToast(err.message);
    }
    setReviewForm({ rating: 5, comment: '' });
    setTimeout(() => setToast(''), 3000);
  };

  const handleDismiss = async (bookingId) => {
    // Instant UI update — hide this notification and decrement red dot
    setBookings((prev) => prev.map((b) =>
      b.bookingId === bookingId ? { ...b, notificationRead: true } : b
    ));
    if (onDismiss) onDismiss();

    // Persist to backend
    try {
      await apiFetch(`/bookings/${bookingId}/dismiss`, { method: 'PUT' });
    } catch (err) {
      console.error('Failed to dismiss notification:', err);
    }
  };

  const formatTime = (isoString) => {
    const date = new Date(isoString);
    return date.toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      hour12: true,
    });
  };

  const getNotificationMessage = (booking) => {
    if (booking.status === 'released') {
      const hist = (booking.statusHistory || []).find(h => h.status === 'released');
      if (hist?.reason === 'no_show') {
        return `Your booking for "${booking.spaceName}" was released — you didn't check in within 5 minutes.`;
      }
      return `Your booking for "${booking.spaceName}" was released.`;
    }
    if (booking.status === 'completed') {
      return `Your session at "${booking.spaceName}" has ended. Time's up!`;
    }
    return null;
  };

  // System notifications: released or completed bookings not yet dismissed
  const notifications = [];
  const active = [];
  const past = [];
  const checkinReminders = [];
  // Waitlist offers still open, and the entries still waiting for one.
  const offers = bookings.filter((b) => b.status === 'offered' && new Date(b.offerExpiresAt) > now);
  const waiting = waitlist.filter((w) => w.status === 'waiting');

  bookings.forEach((b) => {
    // Determine dynamic status for un-checked-in, confirmed bookings past 5 minutes
    let currentStatus = b.status;
    let isFakeReleased = false;

    if (currentStatus === 'confirmed' && !b.checkedIn) {
      const startTime = new Date(b.startTime);
      const expirationTime = new Date(startTime.getTime() + 5 * 60000);
      
      if (now > expirationTime) {
        currentStatus = 'released';
        isFakeReleased = true;
      }
    }

    const fakeHist = isFakeReleased ? [{ status: 'released', reason: 'no_show', at: now.toISOString() }] : b.statusHistory;
    const computedBooking = { ...b, status: currentStatus, statusHistory: fakeHist };

    // Categorize based on the determined status
    if ((currentStatus === 'released' || currentStatus === 'completed') && !b.notificationRead) {
      notifications.push(computedBooking);
    }

    if (currentStatus === 'confirmed' || currentStatus === 'checked_in') {
      active.push(computedBooking);
      
      const startTime = new Date(b.startTime);
      const tenMinsFromNow = new Date(now.getTime() + 10 * 60000);
      // It is confirmed and still not expired. Show it if we are within 10 minutes prior to start time.
      if (currentStatus === 'confirmed' && startTime <= tenMinsFromNow && !b.checkedIn) {
        checkinReminders.push(computedBooking);
      }
    } else if (currentStatus === 'cancelled' || currentStatus === 'released' || currentStatus === 'completed'
      || currentStatus === 'offer_expired' || (currentStatus === 'offered' && !offers.includes(b))) {
      past.push(computedBooking);
    }
  });

  return (
    <div className="page">
      <h1 className="section-title">My Bookings</h1>
      <p className="section-subtitle"><span>Manage your upcoming reservations</span></p>

      {!loading && active.length === 0 && past.length === 0 && notifications.length === 0 && offers.length === 0 && waiting.length === 0 && (
        <div className="empty-state">
          <div className="emoji">📭</div>
          <p>No bookings yet. Go find a space!</p>
        </div>
      )}

      {/* Combined Notifications Section */}
      {(checkinReminders.length > 0 || notifications.length > 0) && (
        <div style={{ marginBottom: 24 }}>
          <h3 style={{ fontWeight: 700, marginBottom: 12, fontSize: 16, color: '#5a4a3a' }}>
            Notifications ({notifications.length + checkinReminders.length})
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {/* Reminders */}
            {checkinReminders.map((b) => (
              <div key={`rem-${b.bookingId}`} style={{
                display: 'flex',
                alignItems: 'center',
                padding: '14px 20px',
                background: 'linear-gradient(135deg, #e0f2fe, #bae6fd)',
                borderRadius: 16,
                border: '1px solid #7dd3fc',
                gap: 12,
              }}>
                <span style={{ fontSize: 20 }}>⏰</span>
                <span style={{ flex: 1, fontSize: 13, color: '#0369a1', fontWeight: 600 }}>
                  It's time! You can check in now for {b.spaceName}.
                </span>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button
                    onClick={() => handleCheckIn(b.bookingId, b.spaceName)}
                    style={{
                      background: '#0284c7',
                      border: 'none',
                      cursor: 'pointer',
                      fontSize: 13,
                      color: 'white',
                      padding: '8px 12px',
                      borderRadius: '8px',
                      fontWeight: 600
                    }}
                  >
                    Check In
                  </button>
                </div>
              </div>
            ))}

            {/* System Notifications */}
            {notifications.map((b) => (
              <div key={b.bookingId} style={{
                display: 'flex',
                alignItems: 'center',
                padding: '14px 20px',
                background: 'linear-gradient(135deg, #fff7ed, #fef3c7)',
                borderRadius: 16,
                border: '1px solid #fcd34d',
                gap: 12,
              }}>
                <span style={{ fontSize: 20 }}>⚠️</span>
                <span style={{ flex: 1, fontSize: 13, color: '#92400e', fontWeight: 500 }}>
                  {getNotificationMessage(b)}
                </span>
                <button
                  onClick={() => handleDismiss(b.bookingId)}
                  style={{
                    background: 'none',
                    border: 'none',
                    cursor: 'pointer',
                    fontSize: 18,
                    color: '#92400e',
                    padding: '0 4px',
                    lineHeight: 1,
                  }}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Waitlist offers: a freed slot held for this user until the countdown ends */}
      {offers.length > 0 && (
        <div style={{ marginBottom: 24 }}>
          <h3 style={{ fontWeight: 700, marginBottom: 12, fontSize: 16, color: '#5a4a3a' }}>
            A slot opened up ({offers.length})
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {offers.map((b) => (
              <div key={`offer-${b.bookingId}`} style={{
                display: 'flex',
                alignItems: 'center',
                padding: '14px 20px',
                background: 'linear-gradient(135deg, #ecfdf5, #d1fae5)',
                borderRadius: 16,
                border: '1px solid #6ee7b7',
                gap: 12,
                flexWrap: 'wrap',
              }}>
                <span style={{ fontSize: 20 }}>🎟️</span>
                <span style={{ flex: 1, minWidth: 200, fontSize: 13, color: '#065f46', fontWeight: 600 }}>
                  {b.spaceName}, {formatTime(b.startTime)} ~ {formatTime(b.endTime)}.
                  Held for you for {timeLeft(b.offerExpiresAt)}.
                </span>
                <div style={{ display: 'flex', gap: 8 }}>
                  <button className="btn btn-success" style={{ fontSize: 13 }}
                    onClick={() => handleConfirmOffer(b.bookingId, b.spaceName)}>
                    Confirm
                  </button>
                  <button className="btn btn-secondary" style={{ fontSize: 13 }}
                    onClick={() => handleCancel(b.bookingId, b.spaceName)}>
                    Decline
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {waiting.length > 0 && (
        <div style={{ marginBottom: 24 }}>
          <h3 style={{ fontWeight: 700, marginBottom: 12, fontSize: 16, color: '#5a4a3a' }}>
            Waitlist ({waiting.length})
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            {waiting.map((w) => (
              <div key={w.waitlistId} className="card" style={{ display: 'flex', alignItems: 'center', padding: '14px 20px', cursor: 'default', gap: 12, flexWrap: 'wrap' }}>
                <div style={{ flex: 1, minWidth: 200 }}>
                  <h4 style={{ fontWeight: 700, marginBottom: 2, fontSize: 14 }}>{w.spaceName}</h4>
                  <p style={{ fontSize: 13, color: '#7a6a5a' }}>
                    {formatTime(w.startTime)} ~ {formatTime(w.endTime)}. Offered to you if it frees up.
                  </p>
                </div>
                <button className="btn btn-secondary" style={{ fontSize: 13 }}
                  onClick={() => handleLeaveWaitlist(w.waitlistId)}>
                  Leave
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {active.length > 0 && (
        <>
          <h3 style={{ fontWeight: 700, marginBottom: 16, fontSize: 16, color: '#5a4a3a' }}>
            Upcoming ({active.length})
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16, marginBottom: 36 }}>
            {active.map((b) => (
              <div key={b.bookingId} className="card" style={{ display: 'flex', alignItems: 'center', padding: '20px 24px', cursor: 'default', gap: 20, flexWrap: 'wrap' }}>
                <div style={{ flex: 1, minWidth: 200 }}>
                  <h4 style={{ fontWeight: 700, marginBottom: 4 }}>{b.spaceName || b.spaceId || 'Unknown Space'}</h4>
                  <p style={{ fontSize: 13, color: '#7a6a5a' }}>
                    {formatTime(b.startTime)} ~ {formatTime(b.endTime)}
                  </p>
                </div>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  {b.checkedIn ? (
                    <span className="badge badge-status-confirmed" style={{ padding: '6px 16px' }}>
                      ✓ Checked In
                    </span>
                  ) : (
                    <button className="btn btn-success" onClick={() => handleCheckIn(b.bookingId, b.spaceName)} style={{ fontSize: 13 }}>
                      Check In
                    </button>
                  )}
                  {!b.checkedIn && (
                    <button className="btn btn-danger" onClick={() => handleCancel(b.bookingId, b.spaceName)} style={{ fontSize: 13 }}>
                      Cancel
                    </button>
                  )}

                  {b.checkedIn && (
                    reviewedBookingIds.has(b.bookingId) ? (
                      <span className="badge badge-status-confirmed" style={{ padding: '6px 16px' }}>
                        ✓ Reviewed
                      </span>
                    ) : (
                      <button className="btn btn-primary" style={{ fontSize: 13 }}
                        onClick={() => { setReviewTarget(b); setShowReviewModal(true); }}>
                        Write a Review
                      </button>
                    )
                  )}
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {past.length > 0 && (
        <>
          <h3 style={{ fontWeight: 700, marginBottom: 16, fontSize: 16, color: '#5a4a3a' }}>
            Past ({past.length})
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            {past.map((b) => (
              <div key={b.bookingId} className="card" style={{ display: 'flex', alignItems: 'center', padding: '20px 24px', cursor: 'default', gap: 20, opacity: 0.6, flexWrap: 'wrap' }}>
                <div style={{ flex: 1, minWidth: 200 }}>
                  <h4 style={{ fontWeight: 700, marginBottom: 4 }}>{b.spaceName}</h4>
                  <p style={{ fontSize: 13, color: '#7a6a5a' }}>
                    {formatTime(b.startTime)} ~ {formatTime(b.endTime)}
                  </p>
                </div>
                <span className={`badge ${b.status === 'completed' ? 'badge-status-confirmed' : 'badge-status-cancelled'}`} style={{ padding: '6px 16px' }}>
                  {{ cancelled: 'Cancelled', released: 'Released', completed: 'Completed', offer_expired: 'Offer expired', offered: 'Offer expired' }[b.status] || b.status}
                </span>
              </div>
            ))}
          </div>
        </>
      )}

      {codePrompt && (
        <div className="modal-overlay" onClick={() => setCodePrompt(null)}>
          <form className="modal" style={{ padding: 24, maxWidth: 360 }} onClick={(e) => e.stopPropagation()}
            onSubmit={(e) => { e.preventDefault(); handleCheckIn(codePrompt.bookingId, codePrompt.spaceName, code); }}>
            <h3 style={{ fontWeight: 800, fontSize: 18, marginBottom: 4, textAlign: 'center' }}>Check in</h3>
            <p style={{ textAlign: 'center', color: '#7a6a5a', fontSize: 13, marginBottom: 16 }}>
              Enter the 6-digit code shown on the screen at {codePrompt.spaceName}.
            </p>
            <input className="input" autoFocus inputMode="numeric" autoComplete="one-time-code" maxLength={7}
              placeholder="000000" value={code}
              onChange={(e) => setCode(e.target.value.replace(/[^0-9 ]/g, ''))}
              style={{ width: '100%', textAlign: 'center', fontSize: 28, letterSpacing: 8, fontWeight: 700, marginBottom: 10 }} />
            {codePrompt.error && (
              <p style={{ color: '#b91c1c', fontSize: 13, textAlign: 'center', marginBottom: 10 }}>{codePrompt.error}</p>
            )}
            <div style={{ display: 'flex', gap: 10 }}>
              <button type="button" className="btn btn-secondary" style={{ flex: 1 }} onClick={() => setCodePrompt(null)}>Cancel</button>
              <button type="submit" className="btn btn-primary" style={{ flex: 1 }}
                disabled={code.replace(/ /g, '').length !== 6}>Check in</button>
            </div>
          </form>
        </div>
      )}

      {showReviewModal && reviewTarget && (
        <div className="modal-overlay" onClick={() => setShowReviewModal(false)}>
          <div className="modal" style={{ padding: 24 }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontWeight: 800, fontSize: 18, marginBottom: 4, textAlign: 'center' }}>Write a Review</h3>
            <p style={{ textAlign: 'center', color: '#7a6a5a', fontSize: 13, marginBottom: 16 }}>{reviewTarget.spaceName}</p>

            <div style={{ marginBottom: 14 }}>
              <label style={{ fontSize: 12, color: '#7a6a5a', marginBottom: 6, display: 'block' }}>Rating</label>
              <div style={{ display: 'flex', gap: 8 }}>
                {[1, 2, 3, 4, 5].map((star) => (
                  <button key={star} type="button" onClick={() => setReviewForm({ ...reviewForm, rating: star })}
                    style={{
                      fontSize: 22, background: 'none', border: 'none', cursor: 'pointer',
                      color: star <= reviewForm.rating ? '#d4713b' : '#ccc'
                    }}>
                    ★
                  </button>
                ))}
              </div>
            </div>

            <textarea className="input" placeholder="Share your experience..."
              value={reviewForm.comment}
              onChange={(e) => setReviewForm({ ...reviewForm, comment: e.target.value })}
              rows={4} style={{ width: '100%', resize: 'vertical', marginBottom: 16 }} />

            <div style={{ display: 'flex', gap: 10 }}>
              <button className="btn btn-secondary" style={{ flex: 1 }} onClick={() => { setShowReviewModal(false); setReviewForm({ rating: 5, comment: '' }); }}>Cancel</button>
              <button className="btn btn-primary" style={{ flex: 1 }} onClick={handleSubmitReview}>Submit</button>
            </div>
          </div>
        </div>
      )}

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
