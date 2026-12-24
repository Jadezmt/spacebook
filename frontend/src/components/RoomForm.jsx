import { useEffect, useState } from 'react';
import { ROOM_TYPES } from '../roomFilters';

const AMENITY_CHOICES = [
  'Wi-Fi', 'Whiteboard', 'Projector', 'Power Outlets', 'Video Conferencing', 'Sound System', 'AC',
  'Standing Desks', 'Dual Monitors', 'Mirrors', 'Yoga Mats', 'Free Weights', 'Treadmills', 'Lockers',
  'Towels', 'Catering Available', 'Outdoor Seating',
];

const BLANK = { name: '', type: 'Study Room', capacity: 4, description: '', amenities: [] };

// The form for a new room or an existing one. `onSubmit(form, file)` does the saving and
// may throw; the form shows what it threw.
export default function RoomForm({ room, submitLabel, busyLabel, onSubmit, onCancel }) {
  const [form, setForm] = useState(() => (room ? {
    name: room.name || '',
    type: room.type || 'Study Room',
    capacity: room.capacity || 4,
    description: room.description || '',
    amenities: [...(room.amenities || [])],
  } : BLANK));
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  // The preview is a temporary address for the chosen file; give it back when it changes.
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  const set = (changes) => setForm((current) => ({ ...current, ...changes }));

  const toggleAmenity = (name) => setForm((current) => ({
    ...current,
    amenities: current.amenities.includes(name)
      ? current.amenities.filter((other) => other !== name)
      : [...current.amenities, name],
  }));

  const choosePhoto = (event) => {
    const chosen = event.target.files[0];
    if (!chosen) return;
    setFile(chosen);
    setPreview(URL.createObjectURL(chosen));
  };

  const submit = async (event) => {
    event.preventDefault();
    if (!form.name.trim() || !form.type) return;
    setBusy(true);
    setError('');
    try {
      await onSubmit(form, file);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <form className="form" onSubmit={submit}>
      <label className="field">
        <span className="field__label">Name</span>
        <input className="input" data-autofocus value={form.name} onChange={(event) => set({ name: event.target.value })} required />
      </label>
      <div className="form__row">
        <label className="field">
          <span className="field__label">Type</span>
          <select className="input" value={form.type} onChange={(event) => set({ type: event.target.value })}>
            {ROOM_TYPES.map((entry) => <option key={entry.type} value={entry.type}>{entry.type}</option>)}
          </select>
        </label>
        <label className="field">
          <span className="field__label">Seats</span>
          <input
            className="input num"
            type="number"
            min="1"
            max="100"
            value={form.capacity}
            onChange={(event) => set({ capacity: event.target.value })}
          />
        </label>
      </div>
      <label className="field">
        <span className="field__label">Description</span>
        <textarea className="input" rows={3} value={form.description} onChange={(event) => set({ description: event.target.value })} />
      </label>
      <div className="field">
        <label className="field__label" htmlFor="room-photo">Photo</label>
        <input id="room-photo" className="filepick" type="file" accept="image/*" onChange={choosePhoto} />
        <span className="field__hint">
          {room ? 'Leave empty to keep the picture the room has.' : 'Optional. Without one the room shows a stock photo for its type.'}
        </span>
        {preview && <img className="filepick__preview" src={preview} alt="The photo you chose" />}
      </div>
      <fieldset className="field fieldset">
        <legend className="field__label">Amenities</legend>
        <div className="toggles">
          {AMENITY_CHOICES.map((name) => (
            <button
              key={name}
              type="button"
              className="toggle"
              aria-pressed={form.amenities.includes(name)}
              onClick={() => toggleAmenity(name)}
            >
              {name}
            </button>
          ))}
        </div>
      </fieldset>
      {error && <p className="form__error" role="alert">{error}</p>}
      <div className="dialog__foot">
        <button type="button" className="btn" onClick={onCancel}>Cancel</button>
        <button type="submit" className="btn btn--solid" disabled={busy}>{busy ? busyLabel : submitLabel}</button>
      </div>
    </form>
  );
}
