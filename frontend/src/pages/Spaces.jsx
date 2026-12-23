import { useState, useEffect } from 'react';
import SpaceCard from '../components/SpaceCard';
import { API_URL } from '../config';

const types = ['All', 'Study Room', 'Meeting Room', 'Gym Slot'];
const amenityOptions = ['Wi-Fi', 'Whiteboard', 'Projector', 'Power Outlets', 'Video Conferencing', 'Sound System', 'AC', 'Standing Desks', 'Dual Monitors', 'Mirrors', 'Yoga Mats', 'Free Weights', 'Treadmills', 'Lockers', 'Towels', 'Catering Available', 'Outdoor Seating'];

export default function Spaces({ user }) {
  const [spaces, setSpaces] = useState([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState('All');
  const [search, setSearch] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [toast, setToast] = useState('');

  // Add space form state
  const [form, setForm] = useState({
    name: '',
    type: 'Study Room',
    capacity: 4,
    description: '',
    amenities: [],
  });
  const [imageFile, setImageFile] = useState(null);
  const [imagePreview, setImagePreview] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const fetchSpaces = async () => {
    try {
      const res = await fetch(`${API_URL}/spaces`);
      const data = await res.json();
      setSpaces(data.spaces || []);
    } catch (err) {
      console.error('Failed to fetch spaces:', err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchSpaces();
  }, []);

  const filtered = spaces.filter((s) => {
    const matchType = filter === 'All' || s.type === filter;
    const matchSearch = (s.name || '').toLowerCase().includes(search.toLowerCase());
    return matchType && matchSearch;
  });

  const handleDelete = async (spaceId, spaceName) => {
    if (!window.confirm(`Delete "${spaceName}"?`)) return;
    try {
      const res = await fetch(`${API_URL}/spaces/${spaceId}`, { method: 'DELETE' });
      if (!res.ok) throw new Error('Failed to delete space');
      setToast(`"${spaceName}" deleted.`);
      fetchSpaces();
    } catch (err) {
      setToast(err.message);
    }
    setTimeout(() => setToast(''), 3000);
  };

  const toggleAmenity = (amenity) => {
    setForm((prev) => ({
      ...prev,
      amenities: prev.amenities.includes(amenity)
        ? prev.amenities.filter((a) => a !== amenity)
        : [...prev.amenities, amenity],
    }));
  };

  const handleImageSelect = (e) => {
    const file = e.target.files[0];
    if (file) {
      setImageFile(file);
      setImagePreview(URL.createObjectURL(file));
    }
  };

  const handleAddSpace = async (e) => {
    e.preventDefault();
    if (!form.name.trim() || !form.type) return;
    setSubmitting(true);

    try {
      // 1. Create the space
      const res = await fetch(`${API_URL}/spaces`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: form.name,
          type: form.type,
          capacity: Number(form.capacity),
          description: form.description,
          photoUrl: '',
          amenities: form.amenities,
          createdBy: user?.userId || '',
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Failed to create space');

      // 2. If image selected, upload to S3
      if (imageFile) {
        const contentType = imageFile.type || 'image/jpeg';
        const uploadRes = await fetch(
          `${API_URL}/spaces/${data.spaceId}/upload-url?contentType=${encodeURIComponent(contentType)}`
        );
        const uploadData = await uploadRes.json();
        if (!uploadRes.ok) throw new Error('Failed to get upload URL');

        const s3Res = await fetch(uploadData.uploadUrl, {
          method: 'PUT',
          headers: { 'Content-Type': contentType },
          body: imageFile,
        });
        if (!s3Res.ok) throw new Error(`S3 upload failed: ${s3Res.status}`);

        // 3. Update space with the S3 photo key
        await fetch(`${API_URL}/spaces/${data.spaceId}`, {
          method: 'PUT',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ photoUrl: uploadData.photoKey }),
        });
      }

      setToast(`"${data.name}" created successfully!`);
      setShowAdd(false);
      setForm({ name: '', type: 'Study Room', capacity: 4, description: '', amenities: [] });
      setImageFile(null);
      setImagePreview('');
      fetchSpaces();
    } catch (err) {
      setToast(err.message);
    } finally {
      setSubmitting(false);
      setTimeout(() => setToast(''), 3000);
    }
  };

  return (
    <div className="page">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 4 }}>
        <h1 className="section-title" style={{ marginBottom: 0 }}>All Spaces</h1>
        <button className="btn btn-primary" onClick={() => setShowAdd(true)} style={{ fontSize: 13 }}>
          + Add Space
        </button>
      </div>
      <p className="section-subtitle"><span>Find and book the space that fits your needs</span></p>

      {/* Filters */}
      <div style={{ display: 'flex', gap: 12, marginBottom: 28, flexWrap: 'wrap', alignItems: 'center' }}>
        <input
          className="input"
          placeholder="Search spaces..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ flex: '1 1 200px' }}
        />
        <div style={{ display: 'flex', gap: 6 }}>
          {types.map((t) => (
            <button
              key={t}
              className={`btn ${filter === t ? 'btn-primary' : 'btn-secondary'}`}
              onClick={() => setFilter(t)}
              style={{ fontSize: 13, padding: '8px 16px' }}
            >
              {t}
            </button>
          ))}
        </div>
      </div>

      {/* Grid */}
      {loading ? (
        <div className="empty-state">
          <p>Loading spaces...</p>
        </div>
      ) : filtered.length > 0 ? (
        <div className="spaces-grid">
          {filtered.map((s) => (
            <SpaceCard key={s.spaceId || s.id} space={s} user={user} onDelete={handleDelete} />
          ))}
        </div>
      ) : (
        <div className="empty-state">
          <div className="emoji">🔍</div>
          <p>No spaces found. Be the first to add one!</p>
        </div>
      )}

      {/* Add Space Modal */}
      {showAdd && (
        <div className="modal-overlay" onClick={() => setShowAdd(false)}>
          <div className="modal" style={{ maxWidth: 520, maxHeight: '85vh', overflowY: 'auto' }} onClick={(e) => e.stopPropagation()}>
            <h3 style={{ fontWeight: 800, fontSize: 20, marginBottom: 16, textAlign: 'center' }}>Add New Space</h3>
            <form onSubmit={handleAddSpace} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <input
                className="input"
                placeholder="Space Name"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
                required
              />
              <select
                className="input"
                value={form.type}
                onChange={(e) => setForm({ ...form, type: e.target.value })}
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
                  value={form.capacity}
                  onChange={(e) => setForm({ ...form, capacity: e.target.value })}
                  style={{ width: '100%' }}
                />
              </div>
              <div>
                <label style={{ fontSize: 12, color: '#7a6a5a', marginBottom: 4, display: 'block' }}>Photo (optional)</label>
                <input
                  type="file"
                  accept="image/*"
                  onChange={handleImageSelect}
                  style={{ fontSize: 13, color: '#5a4a3a' }}
                />
                {imagePreview && (
                  <img
                    src={imagePreview}
                    alt="Preview"
                    style={{ width: '100%', height: 120, objectFit: 'cover', borderRadius: 10, marginTop: 8 }}
                  />
                )}
              </div>
              <textarea
                className="input"
                placeholder="Description"
                value={form.description}
                onChange={(e) => setForm({ ...form, description: e.target.value })}
                rows={3}
                style={{ resize: 'vertical' }}
              />
              <div>
                <label style={{ fontSize: 12, color: '#7a6a5a', marginBottom: 6, display: 'block' }}>Amenities</label>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  {amenityOptions.map((a) => (
                    <button
                      key={a}
                      type="button"
                      onClick={() => toggleAmenity(a)}
                      className="btn"
                      style={{
                        fontSize: 11,
                        padding: '4px 10px',
                        borderRadius: 12,
                        background: form.amenities.includes(a)
                          ? 'linear-gradient(135deg, #d4713b, #e8a065)'
                          : 'rgba(212,113,59,0.08)',
                        color: form.amenities.includes(a) ? 'white' : '#d4713b',
                      }}
                    >
                      {a}
                    </button>
                  ))}
                </div>
              </div>
              <div style={{ display: 'flex', gap: 10, marginTop: 8 }}>
                <button type="button" className="btn btn-secondary" onClick={() => setShowAdd(false)} style={{ flex: 1 }}>
                  Cancel
                </button>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={submitting}
                  style={{ flex: 1, opacity: submitting ? 0.6 : 1 }}
                >
                  {submitting ? 'Creating...' : 'Create Space'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
