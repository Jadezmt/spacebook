// The requests that create and change a room, shared by the two pages that have the form.
import { apiFetch } from './api';

const JSON_HEADERS = { 'Content-Type': 'application/json' };

// Store a photo for a room: ask the API where to put it, send the file there, then tell the
// API which stored file is the room's photo.
async function uploadPhoto(spaceId, file) {
  const contentType = file.type || 'image/jpeg';
  const uploadRes = await apiFetch(`/spaces/${spaceId}/upload-url?contentType=${encodeURIComponent(contentType)}`);
  const uploadData = await uploadRes.json();
  if (!uploadRes.ok) throw new Error('Failed to get upload URL');

  const stored = await fetch(uploadData.uploadUrl, {
    method: 'PUT',
    headers: { 'Content-Type': contentType },
    body: file,
  });
  if (!stored.ok) throw new Error(`Photo upload failed: ${stored.status}`);

  await apiFetch(`/spaces/${spaceId}`, {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify({ photoUrl: uploadData.photoKey }),
  });
}

const fieldsOf = (form) => ({
  name: form.name,
  type: form.type,
  capacity: Number(form.capacity),
  description: form.description,
  amenities: form.amenities,
});

// The photo is stored after the room itself is saved. If only the photo fails, the room is
// still saved, so that is not reported as a failure of the whole thing (trying again would
// make the room twice): the answer carries what went wrong with the photo instead.
async function photoProblemOf(spaceId, file) {
  if (!file) return '';
  try {
    await uploadPhoto(spaceId, file);
    return '';
  } catch (err) {
    return err.message || 'The photo could not be stored';
  }
}

// Resolves to { room, photoProblem }: the room as the API created it, and '' or why its
// photo could not be stored.
export async function createRoom(form, file) {
  const res = await apiFetch('/spaces', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ ...fieldsOf(form), photoUrl: '' }),
  });
  const room = await res.json();
  if (!res.ok) throw new Error(room.error || 'Failed to create the room');
  return { room, photoProblem: await photoProblemOf(room.spaceId, file) };
}

// Resolves to { photoProblem }, as above.
export async function updateRoom(spaceId, form, file) {
  const res = await apiFetch(`/spaces/${spaceId}`, {
    method: 'PUT',
    headers: JSON_HEADERS,
    body: JSON.stringify(fieldsOf(form)),
  });
  if (!res.ok) throw new Error('Failed to update the room');
  return { photoProblem: await photoProblemOf(spaceId, file) };
}

export async function deleteRoom(spaceId) {
  const res = await apiFetch(`/spaces/${spaceId}`, { method: 'DELETE' });
  if (!res.ok) throw new Error('Failed to delete the room');
}

// Who may edit or delete a room: whoever created it, and any admin.
export const canManage = (user, room) =>
  Boolean(user && room && (user.role === 'admin' || (room.createdBy && room.createdBy === user.userId)));
