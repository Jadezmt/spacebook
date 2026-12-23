import { useState, useEffect } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { apiFetch } from '../api';
import { timeSlots } from '../data/mockData';
import StarRating from '../components/StarRating';

const defaultPhoto = 'https://images.unsplash.com/photo-1497366216548-37526070297c?w=600&h=400&fit=crop';
const amenityOptions = ['Wi-Fi', 'Whiteboard', 'Projector', 'Power Outlets', 'Video Conferencing', 'Sound System', 'AC', 'Standing Desks', 'Dual Monitors', 'Mirrors', 'Yoga Mats', 'Free Weights', 'Treadmills', 'Lockers', 'Towels', 'Catering Available', 'Outdoor Seating'];
const toISO = (date, timeStr) => {
  const [time, meridiem] = timeStr.split(' ');
  let [hours, minutes] = time.split(':').map(Number);
  if (meridiem === 'PM' && hours !== 12) hours += 12;
  if (meridiem === 'AM' && hours === 12) hours = 0;
  return `${date}T${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:00`;
};

const SLOT_MINUTES = 30;
const pad = (n) => String(n).padStart(2, '0');

// End of the slot that starts at timeStr, computed on the clock so the last slot of the day works too.
const slotEnd = (date, timeStr) => {
  const [h, m] = toISO(date, timeStr).split('T')[1].split(':').map(Number);
  const total = h * 60 + m + SLOT_MINUTES;
  return `${date}T${pad(Math.floor(total / 60))}:${pad(total % 60)}:00`;
};

// "13:30" -> "01:30 PM", the label used by the slot buttons
const toLabel = (hhmm) => {
  const [h, m] = hhmm.split(':').map(Number);
  return `${pad(h % 12 || 12)}:${pad(m)} ${h >= 12 ? 'PM' : 'AM'}`;
};

const endLabel = (date, timeStr) => toLabel(slotEnd(date, timeStr).split('T')[1].slice(0, 5));

const isPast = (date, timeStr) => {
  const slotTime = new Date(toISO(date, timeStr));
  return slotTime < new Date();
};

export default function SpaceDetail({ user }) {
  const { id } = useParams();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  const [space, setSpace] = useState(null);
  const [loading, setLoading] = useState(true);
  const [selectedDate, setSelectedDate] = useState('');
  const [selectedTime, setSelectedTime] = useState('');
  const [showModal, setShowModal] = useState(false);
  const [showEdit, setShowEdit] = useState(false);
  const [toast, setToast] = useState('');
  const [reviews, setReviews] = useState([])
  const [bookedSlots, setBookedSlots] = useState([])
  const [heldSlots, setHeldSlots] = useState([])
  // One key per booking attempt: if the request is retried, the server returns the first result.
  const [attemptKey, setAttemptKey] = useState('')
  // What the signed-in user already holds on the selected day, next to what one person may hold.
  const [limits, setLimits] = useState(null)
  // The owner's view of the check-in code setting, including the link for the room's display.
  const [displaySetup, setDisplaySetup] = useState(null)

  // Edit form state
  const [editForm, setEditForm] = useState(null);
  const [editImage, setEditImage] = useState(null);
  const [editImagePreview, setEditImagePreview] = useState('');
  const [saving, setSaving] = useState(false);

  const fetchSpace = async () => {
    try {
      const res = await apiFetch(`/spaces/${id}`);
      if (res.ok) {
        const data = await res.json();
        setSpace(data);
      }
    } catch (err) {
      console.error('Failed to fetch space:', err);
    } finally {
      setLoading(false);
    }
  };

  const fetchReviews = async () => {
    const res = await apiFetch(`/reviews?spaceId=${id}`);
    const data = await res.json();
    setReviews(data.reviews || []);
  }

  const fetchBookedSlots = async (date) => {
    const res = await apiFetch(`/spaces/${id}/availability?date=${date}`);
    const data = await res.json();
    setBookedSlots((data.booked || []).map(toLabel));
    // Just freed and being offered to the waitlist; bookable in a moment if nobody takes it.
    setHeldSlots((data.held || []).map(toLabel));
  }

  useEffect(() => {
    fetchSpace();
    fetchReviews();
  }, [id]);

  const fetchLimits = async (date) => {
    if (!user || !date) return setLimits(null);
    const res = await apiFetch(`/limits?date=${date}`);
    setLimits(res.ok ? await res.json() : null);
  };

  useEffect(() => {
    fetchLimits(selectedDate);
  }, [selectedDate, user?.userId]);

  // Turn the check-in code on or off, or replace its key. The answer carries the display's key.
  const setPresence = async (required, rotate = false) => {
    const res = await apiFetch(`/spaces/${id}/presence`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ required, rotate }),
    });
    const data = await res.json();
    if (!res.ok) {
      setToast(data.error || 'Could not change the setting');
      setTimeout(() => setToast(''), 3000);
      return;
    }
    setDisplaySetup(data.required ? data : null);
    fetchSpace();
  };

  const displayLink = displaySetup ? `${window.location.origin}/display/${id}#${displaySetup.displayKey}` : '';

  // Refetch booked slots when page regains focus or every 30s
  useEffect(() => {
    if (!selectedDate) return;
    const handleFocus = () => fetchBookedSlots(selectedDate);
    window.addEventListener('focus', handleFocus);
    const interval = setInterval(() => fetchBookedSlots(selectedDate), 30000);
    return () => {
      window.removeEventListener('focus', handleFocus);
      clearInterval(interval);
    };
  }, [selectedDate]);

  // Auto-open edit modal if ?edit=true
  useEffect(() => {
    if (
      space &&
      user &&
      space.createdBy === user.userId &&
      searchParams.get('edit') === 'true' &&
      !showEdit
    ) {
      setEditForm({
        name: space.name || '',
        type: space.type || 'Study Room',
        capacity: space.capacity || 4,
        description: space.description || '',
        amenities: [...(space.amenities || [])],
      });
      setEditImage(null);
      setEditImagePreview('');
      setShowEdit(true);
    }
  }, [space]);

  if (loading) {
    return <div className="page empty-state"><p>Loading...</p></div>;
  }

  if (!space) {
    return (
      <div className="page empty-state">
        <div className="emoji">😕</div>
        <p>Space not found</p>
      </div>
    );
  }

  const isOwner = user && space.createdBy && user.userId === space.createdBy;
  const photo = space.photoUrl || space.photo || defaultPhoto;
  const rating = space.rating || 0;
  const reviewCount = space.reviewCount || 0;
  const amenities = space.amenities || [];


  const selectedIsTaken = bookedSlots.includes(selectedTime) || heldSlots.includes(selectedTime);

  const handleBook = () => {
    if (!selectedDate || !selectedTime) return;
    setAttemptKey(crypto.randomUUID());
    setShowModal(true);
  };

  const joinWaitlist = async () => {
    const res = await apiFetch(`/waitlist`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        spaceId: id,
        startTime: toISO(selectedDate, selectedTime),
        endTime: slotEnd(selectedDate, selectedTime),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'Failed to join the waitlist');
    return data.entry;
  };

  const confirmBooking = async () => {
    setShowModal(false);
    try {
      if (selectedIsTaken) {
        const entry = await joinWaitlist();
        setToast(entry.status === 'offered'
          ? `The slot just opened up. Confirm it under My Bookings within 10 minutes.`
          : `You are on the waitlist for ${selectedDate} at ${selectedTime}. If it frees up, it is offered to you under My Bookings.`);
        setSelectedTime('');
        fetchBookedSlots(selectedDate);
        setTimeout(() => setToast(''), 6000);
        return;
      }
      const startTime = toISO(selectedDate, selectedTime);
      const endTime = slotEnd(selectedDate, selectedTime);

      const res = await apiFetch(`/bookings`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': attemptKey },
        body: JSON.stringify({
          spaceId: id,
          spaceName: space.name,
          spaceType: space.type || '',
          startTime,
          endTime,
          notes: '',
        }),
      });
      const data = await res.json();
      if (res.status === 409 && data.code === 'SLOT_TAKEN') {
        // Someone else got there first: show it as taken, so it can be queued for instead.
        await fetchBookedSlots(selectedDate);
        throw new Error('That slot was just taken. You can join the waitlist for it.');
      }
      if (!res.ok) throw new Error(data.error || 'Failed to book');
      setToast(`Booked for ${selectedDate} at ${selectedTime}. Please check in within 5 minutes of start time or your booking will be released.`);
      setLimits(null);
      setSelectedDate('');
      setSelectedTime('');
    } catch (err) {
      setToast(err.message);
    }
    setTimeout(() => setToast(''), 5000);
  };

  const openEdit = () => {
    setEditForm({
      name: space.name || '',
      type: space.type || 'Study Room',
      capacity: space.capacity || 4,
      description: space.description || '',
      amenities: [...(space.amenities || [])],
    });
    setEditImage(null);
    setEditImagePreview('');
    setShowEdit(true);
  };


  const toggleEditAmenity = (amenity) => {
    setEditForm((prev) => ({
      ...prev,
      amenities: prev.amenities.includes(amenity)
        ? prev.amenities.filter((a) => a !== amenity)
        : [...prev.amenities, amenity],
    }));
  };

  const handleEditImageSelect = (e) => {
    const file = e.target.files[0];
    if (file) {
      setEditImage(file);
      setEditImagePreview(URL.createObjectURL(file));
    }
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (!editForm.name.trim()) return;
    setSaving(true);

    try {
      // 1. Update space fields
      const res = await apiFetch(`/spaces/${id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: editForm.name,
          type: editForm.type,
          capacity: Number(editForm.capacity),
          description: editForm.description,
          amenities: editForm.amenities,
        }),
      });
      if (!res.ok) throw new Error('Failed to update space');

      // 2. If new image, upload to S3 and update photoUrl
      if (editImage) {
        const contentType = editImage.type || 'image/jpeg';
        const uploadRes = await apiFetch(`/spaces/${id}/upload-url?contentType=${encodeURIComponent(contentType)}`
        );
        const uploadData = await uploadRes.json();
        if (!uploadRes.ok) throw new Error('Failed to get upload URL');

        const s3Res = await fetch(uploadData.uploadUrl, {
          method: 'PUT',
          headers: { 'Content-Type': contentType },
          body: editImage,
        });
        if (!s3Res.ok) throw new Error(`S3 upload failed: ${s3Res.status}`);

        await apiFetch(`/spaces/${id}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ photoUrl: uploadData.photoKey }),
        });
      }

      setToast('Space updated!');
      setShowEdit(false);
      // Remove ?edit=true from URL to prevent auto-reopen
      navigate(`/spaces/${id}`, { replace: true });
      fetchSpace(); // refresh
    } catch (err) {
      setToast(err.message);
    } finally {
      setSaving(false);
      setTimeout(() => setToast(''), 3000);
    }
  };

  return (
    <div className="page" style={{ padding: '16px 24px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 12 }}>
        <button
          onClick={() => navigate(-1)}
          className="btn btn-secondary"
          style={{ fontSize: 12, padding: '6px 14px' }}
        >
          ← Back
        </button>
        {isOwner && (
          <div style={{ display: 'flex', gap: 8 }}>
            <button
              onClick={openEdit}
              className="btn btn-primary"
              style={{ fontSize: 12, padding: '6px 14px' }}
            >
              Edit
            </button>
            <button
              onClick={async () => {
                if (!window.confirm(`Delete "${space.name}"?`)) return;
                try {
                  await apiFetch(`/spaces/${id}`, { method: 'DELETE' });
                  navigate('/spaces');
                } catch (err) {
                  console.error(err);
                }
              }}
              className="btn btn-danger"
              style={{ fontSize: 12, padding: '6px 14px' }}
            >
              Delete
            </button>
          </div>
        )}
      </div>

      <div className="card" style={{ cursor: 'default', display: 'flex', flexWrap: 'wrap' }}>
        {/* Left: image + info */}
        <div style={{ flex: '1 1 340px', minWidth: 0 }}>
          <img
            src={photo}
            alt={space.name}
            style={{ width: '100%', height: 180, objectFit: 'cover' }}
          />
          <div style={{ padding: '14px 18px 16px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 6 }}>
              <span className="badge badge-type" style={{ fontSize: 11 }}>{space.type}</span>
              <span style={{ fontSize: 12, color: '#7a6a5a' }}>
                <StarRating rating={rating} size={13} /> <span style={{ fontSize: 12 }}>{rating} ({reviewCount})</span>
              </span>
            </div>
            <h2 style={{ fontSize: 20, fontWeight: 800, margin: '2px 0' }}>{space.name}</h2>
            <p style={{ color: '#7a6a5a', fontSize: 12, marginBottom: 8 }}>Up to {space.capacity} people</p>
            <p style={{ fontSize: 13, lineHeight: 1.5, color: '#5a4a3a', marginBottom: 10 }}>
              {space.description}
            </p>
            <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
              {amenities.map((a) => (
                <span key={a} className="badge badge-amenity" style={{ fontSize: 10, padding: '2px 8px' }}>{a}</span>
              ))}
            </div>
          </div>
        </div>

        {/* Right: booking */}
        <div style={{
          flex: '1 1 320px',
          minWidth: 0,
          background: 'linear-gradient(135deg, #fdf5ee, #fef9f3)',
          padding: '18px 20px',
          borderLeft: '1px solid rgba(180,160,140,0.15)',
        }}>
          <h3 style={{ fontWeight: 700, marginBottom: 12, fontSize: 16 }}>Book This Space</h3>

          <input
            type="date"
            className="input"
            value={selectedDate}
            onChange={(e) => { setSelectedDate(e.target.value); setSelectedTime(''); fetchBookedSlots(e.target.value); }}
            min={new Date().toLocaleDateString('en-CA')}
            style={{ width: '100%', marginBottom: 14, fontSize: 13, padding: '8px 12px' }}
          />

          {selectedDate && (
            <>
              <p style={{ fontSize: 12, color: '#7a6a5a', marginBottom: 6 }}>Select a time slot:</p>
              <div style={{ display: 'flex', gap: 8, marginBottom: 10, fontSize: 11, color: '#7a6a5a' }}>
                <span style={{ display: 'flex', alignItems: 'center', gap: 3 }}>
                  <span style={{ width: 10, height: 10, borderRadius: 3, background: 'rgba(212,113,59,0.08)', border: '1px solid rgba(212,113,59,0.3)', display: 'inline-block' }} />
                  Available
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 3 }}>
                  <span style={{ width: 10, height: 10, borderRadius: 3, background: 'linear-gradient(135deg, #d4713b, #e8a065)', display: 'inline-block' }} />
                  Selected
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 3 }}>
                  <span style={{ width: 10, height: 10, borderRadius: 3, background: '#e8e0d8', display: 'inline-block' }} />
                  Past
                </span>
                <span style={{ display: 'flex', alignItems: 'center', gap: 3 }}>
                  <span style={{ width: 10, height: 10, borderRadius: 3, background: '#f3ece4', border: '1px dashed #b0a090', display: 'inline-block' }} />
                  Taken (join waitlist)
                </span>
              </div>
              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 14 }}>
                {timeSlots.map((t) => {
                  const isBooked = bookedSlots.includes(t) || heldSlots.includes(t);
                  const isPastSlot = selectedDate ? isPast(selectedDate, t) : false;
                  // A taken slot stays selectable: selecting it offers the waitlist.
                  const isDisabled = isPastSlot || (isBooked && !user);
                  const isSelected = selectedTime === t;
                  return (
                    <button
                      key={t}
                      disabled={isDisabled}
                      onClick={() => setSelectedTime(t)}
                      className="btn"
                      style={{
                        padding: '4px 10px',
                        fontSize: 11,
                        background: isDisabled
                          ? '#e8e0d8'
                          : isSelected
                            ? 'linear-gradient(135deg, #d4713b, #e8a065)'
                            : isBooked
                              ? '#f3ece4'
                              : 'rgba(212, 113, 59, 0.08)',
                        color: isDisabled ? '#b0a090' : isSelected ? 'white' : isBooked ? '#7a6a5a' : '#d4713b',
                        border: isBooked && !isDisabled && !isSelected ? '1px dashed #b0a090' : undefined,
                        cursor: isDisabled ? 'not-allowed' : 'pointer',
                        textDecoration: isDisabled ? 'line-through' : 'none',
                        borderRadius: 10,
                      }}
                    >
                      {t}
                    </button>
                  );
                })}
              </div>
            </>
          )}

          {limits && limits.limited && (
            <p style={{ fontSize: 11, color: '#7a6a5a', marginBottom: 8 }}>
              You have booked {limits.slotsUsed / 2} of {limits.slotsPerDay / 2} hours for this day,
              and hold {limits.activeBookings} of {limits.maxActiveBookings} bookings.
            </p>
          )}
          {space.presence?.required && (
            <p style={{ fontSize: 11, color: '#7a6a5a', marginBottom: 8 }}>
              Check-in here needs the code shown on the screen by the door.
            </p>
          )}

          <button
            className="btn btn-primary"
            onClick={handleBook}
            disabled={!selectedDate || !selectedTime}
            style={{
              width: '100%',
              padding: '10px',
              fontSize: 14,
              opacity: (!selectedDate || !selectedTime) ? 0.5 : 1,
            }}
          >
            {selectedDate && selectedTime
              ? selectedIsTaken
                ? `Join waitlist for ${selectedDate} at ${selectedTime}`
                : `Book for ${selectedDate} at ${selectedTime}`
              : 'Select date & time to book'}
          </button>
        </div>
      </div>

      {isOwner && (
        <div className="card" style={{ cursor: 'default', padding: '14px 20px', marginTop: 12 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            <div style={{ flex: 1, minWidth: 220 }}>
              <h4 style={{ fontWeight: 700, fontSize: 14, marginBottom: 2 }}>Check-in code</h4>
              <p style={{ fontSize: 12, color: '#7a6a5a' }}>
                {space.presence?.required
                  ? 'On: people check in with the code on the screen by the door.'
                  : 'Off: people check in with one tap, from anywhere.'}
              </p>
            </div>
            {space.presence?.required ? (
              <>
                <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => setPresence(true)}>
                  Set up display
                </button>
                <button className="btn btn-secondary" style={{ fontSize: 12 }}
                  onClick={() => window.confirm('Replace the key? The current display stops working until it is set up again.') && setPresence(true, true)}>
                  Replace key
                </button>
                <button className="btn btn-danger" style={{ fontSize: 12 }} onClick={() => setPresence(false)}>
                  Turn off
                </button>
              </>
            ) : (
              <button className="btn btn-primary" style={{ fontSize: 12 }} onClick={() => setPresence(true)}>
                Require code
              </button>
            )}
          </div>
          {displaySetup && (
            <div style={{ marginTop: 12, fontSize: 12, color: '#5a4a3a' }}>
              <p style={{ marginBottom: 6 }}>
                Open this link once on the screen by the door. It contains the key the codes are made from:
                anyone who has it can check in from anywhere, so do not share it.
              </p>
              <div style={{ display: 'flex', gap: 8 }}>
                <input className="input" readOnly value={displayLink} onFocus={(e) => e.target.select()}
                  style={{ flex: 1, fontSize: 11, fontFamily: 'monospace' }} />
                <button className="btn btn-secondary" style={{ fontSize: 12 }}
                  onClick={() => navigator.clipboard.writeText(displayLink)}>
                  Copy
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Booking confirmation modal */}
      {showModal && (
        <div className="modal-overlay" onClick={() => setShowModal(false)}>
          <div className="modal" style={{ padding: 24 }} onClick={(e) => e.stopPropagation()}>
            <div style={{ textAlign: 'center' }}>
              <div style={{ fontSize: 40, marginBottom: 8 }}>{selectedIsTaken ? '⏳' : '🎉'}</div>
              <h3 style={{ fontWeight: 800, fontSize: 18, marginBottom: 6 }}>
                {selectedIsTaken ? 'Join Waitlist' : 'Confirm Booking'}
              </h3>
              <p style={{ color: '#7a6a5a', fontSize: 13, marginBottom: 16 }}>
                <strong>{space.name}</strong><br />
                {selectedDate}<br />
                {selectedTime} ~ {endLabel(selectedDate, selectedTime)}
                {selectedIsTaken && (
                  <>
                    <br /><br />
                    This time is taken. If it is cancelled or the person does not show up, it is
                    offered to the waitlist in order, and you get 10 minutes to confirm.
                  </>
                )}
              </p>
              <div style={{ display: 'flex', gap: 10, justifyContent: 'center' }}>
                <button className="btn btn-secondary" style={{ fontSize: 13 }} onClick={() => setShowModal(false)}>Cancel</button>
                <button className="btn btn-primary" style={{ fontSize: 13 }} onClick={confirmBooking}>Confirm</button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Edit Space Modal */}
      {showEdit && editForm && (
        <div className="modal-overlay" onClick={() => setShowEdit(false)}>
          <div className="modal" style={{ maxWidth: 520, maxHeight: '85vh', overflowY: 'auto' }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontWeight: 800, fontSize: 20, marginBottom: 16, textAlign: 'center' }}>Edit Space</h3>
            <form onSubmit={handleSaveEdit} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <input
                className="input"
                placeholder="Space Name"
                value={editForm.name}
                onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                required
              />
              <select
                className="input"
                value={editForm.type}
                onChange={(e) => setEditForm({ ...editForm, type: e.target.value })}
              >
                <option value="Study Room">Study Room</option>
                <option value="Meeting Room">Meeting Room</option>
                <option value="Gym Slot">Gym Slot</option>
              </select>
              <div>
                <label style={{ fontSize: 12, color: '#7a6a5a', marginBottom: 4, display: 'block' }}>Capacity</label>
                <input
                  className="input"
                  type="number"
                  min="1"
                  max="100"
                  value={editForm.capacity}
                  onChange={(e) => setEditForm({ ...editForm, capacity: e.target.value })}
                  style={{ width: '100%' }}
                />
              </div>
              <textarea
                className="input"
                placeholder="Description"
                value={editForm.description}
                onChange={(e) => setEditForm({ ...editForm, description: e.target.value })}
                rows={3}
                style={{ resize: 'vertical' }}
              />
              <div>
                <label style={{ fontSize: 12, color: '#7a6a5a', marginBottom: 4, display: 'block' }}>Update Photo (optional)</label>
                <input
                  type="file"
                  accept="image/*"
                  onChange={handleEditImageSelect}
                  style={{ fontSize: 13, color: '#5a4a3a' }}
                />
                {editImagePreview && (
                  <img
                    src={editImagePreview}
                    alt="Preview"
                    style={{ width: '100%', height: 120, objectFit: 'cover', borderRadius: 10, marginTop: 8 }}
                  />
                )}
              </div>
              <div>
                <label style={{ fontSize: 12, color: '#7a6a5a', marginBottom: 6, display: 'block' }}>Amenities</label>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {amenityOptions.map((a) => (
                    <button
                      key={a}
                      type="button"
                      onClick={() => toggleEditAmenity(a)}
                      className="btn"
                      style={{
                        fontSize: 11,
                        padding: '4px 10px',
                        borderRadius: 12,
                        background: editForm.amenities.includes(a)
                          ? 'linear-gradient(135deg, #d4713b, #e8a065)'
                          : 'rgba(212,113,59,0.08)',
                        color: editForm.amenities.includes(a) ? 'white' : '#d4713b',
                      }}
                    >
                      {a}
                    </button>
                  ))}
                </div>
              </div>
              <div style={{ display: 'flex', gap: 10, marginTop: 8 }}>
                <button type="button" className="btn btn-secondary" onClick={() => setShowEdit(false)} style={{ flex: 1 }}>
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={saving}
                  style={{ flex: 1, opacity: saving ? 0.6 : 1 }}
                >
                  {saving ? 'Saving...' : 'Save Changes'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <div style={{ marginTop: 24 }}>
        <h3 style={{ fontWeight: 700, fontSize: 16, marginBottom: 12 }}>
          Reviews ({reviews.length})
        </h3>
        {reviews.length === 0 ? (
          <p style={{ color: '#7a6a5a', fontSize: 13 }}>No reviews yet.</p>
        ) : (
          reviews.map((r) => (
            <div key={r.reviewId} className="card" style={{ marginBottom: 12, padding: '14px 18px', cursor: 'default' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                <StarRating rating={r.rating} size={14} />
                <span style={{ fontSize: 11, color: '#7a6a5a' }}>{new Date(r.createdAt).toLocaleDateString()}</span>
              </div>
              <p style={{ fontSize: 13, color: '#5a4a3a' }}>{r.comment}</p>
            </div>
          ))
        )}
      </div>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
