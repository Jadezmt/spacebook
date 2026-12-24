import { afterEach, describe, expect, it, vi } from 'vitest';
import { API_URL } from '../config';
import { canManage, createRoom, deleteRoom, updateRoom } from '../roomRequests';

const reply = (status, body = {}) => ({ status, ok: status < 400, json: async () => body });
const form = { name: 'Room 9', type: 'Meeting Room', capacity: '6', description: 'Long table', amenities: ['Wi-Fi'] };
const file = { type: 'image/png', name: 'room.png' };
const UPLOAD = 'https://photos.example/put-here?signature=abc';

// Answers the requests of creating or changing a room. `store` is the status the photo store
// gives to the upload.
function api({ store = 200, create = 201 } = {}) {
  return vi.fn(async (url, options = {}) => {
    if (url === UPLOAD) return reply(store);
    if (url.includes('/upload-url')) return reply(200, { uploadUrl: UPLOAD, photoKey: 'spaces/s1/1.png' });
    if (options.method === 'POST') return reply(create, create < 400 ? { spaceId: 's1', name: 'Room 9' } : { error: 'name and type are required' });
    return reply(200, {});
  });
}
const calls = (fetchMock) => fetchMock.mock.calls.map(([url, options = {}]) => `${options.method || 'GET'} ${url}`);
const bodyOf = (fetchMock, index) => JSON.parse(fetchMock.mock.calls[index][1].body);

afterEach(() => vi.unstubAllGlobals());

describe('adding a room', () => {
  it('sends the form once, with the seats as a number', async () => {
    const fetchMock = api();
    vi.stubGlobal('fetch', fetchMock);
    const { room, photoProblem } = await createRoom(form, null);
    expect(calls(fetchMock)).toEqual([`POST ${API_URL}/spaces`]);
    expect(bodyOf(fetchMock, 0)).toEqual({
      name: 'Room 9', type: 'Meeting Room', capacity: 6, description: 'Long table', amenities: ['Wi-Fi'], photoUrl: '',
    });
    expect(room.spaceId).toBe('s1');
    expect(photoProblem).toBe('');
  });

  it('stores a photo in three steps: ask where, put it there, tell the API which file it is', async () => {
    const fetchMock = api();
    vi.stubGlobal('fetch', fetchMock);
    const { photoProblem } = await createRoom(form, file);
    expect(calls(fetchMock)).toEqual([
      `POST ${API_URL}/spaces`,
      `GET ${API_URL}/spaces/s1/upload-url?contentType=image%2Fpng`,
      `PUT ${UPLOAD}`,
      `PUT ${API_URL}/spaces/s1`,
    ]);
    expect(fetchMock.mock.calls[2][1]).toEqual({ method: 'PUT', headers: { 'Content-Type': 'image/png' }, body: file });
    expect(bodyOf(fetchMock, 3)).toEqual({ photoUrl: 'spaces/s1/1.png' });
    expect(photoProblem).toBe('');
  });

  it('reports a photo that could not be stored without failing: the room exists, and trying again would make it twice', async () => {
    const fetchMock = api({ store: 403 });
    vi.stubGlobal('fetch', fetchMock);
    const { room, photoProblem } = await createRoom(form, file);
    expect(room.spaceId).toBe('s1');
    expect(photoProblem).toContain('403');
    // The API is not told about a photo that is not there.
    expect(calls(fetchMock)).not.toContain(`PUT ${API_URL}/spaces/s1`);
  });

  it('reports a photo store that can not be reached the same way', async () => {
    const fetchMock = api();
    fetchMock.mockImplementation(async (url, options = {}) => {
      if (url === UPLOAD) throw new TypeError('Failed to fetch');
      if (url.includes('/upload-url')) return reply(200, { uploadUrl: UPLOAD, photoKey: 'k' });
      return reply(options.method === 'POST' ? 201 : 200, { spaceId: 's1', name: 'Room 9' });
    });
    vi.stubGlobal('fetch', fetchMock);
    await expect(createRoom(form, file)).resolves.toMatchObject({ photoProblem: 'Failed to fetch' });
  });

  it('fails with the API\'s reason when the room itself is refused, and uploads nothing', async () => {
    const fetchMock = api({ create: 400 });
    vi.stubGlobal('fetch', fetchMock);
    await expect(createRoom(form, file)).rejects.toThrow('name and type are required');
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe('changing a room', () => {
  it('sends the fields and leaves the photo alone when none was chosen', async () => {
    const fetchMock = api();
    vi.stubGlobal('fetch', fetchMock);
    await expect(updateRoom('s1', form, null)).resolves.toEqual({ photoProblem: '' });
    expect(calls(fetchMock)).toEqual([`PUT ${API_URL}/spaces/s1`]);
    expect(bodyOf(fetchMock, 0)).toEqual({
      name: 'Room 9', type: 'Meeting Room', capacity: 6, description: 'Long table', amenities: ['Wi-Fi'],
    });
  });

  it('stores a new photo after the fields', async () => {
    const fetchMock = api();
    vi.stubGlobal('fetch', fetchMock);
    await updateRoom('s1', form, file);
    expect(calls(fetchMock)).toEqual([
      `PUT ${API_URL}/spaces/s1`,
      `GET ${API_URL}/spaces/s1/upload-url?contentType=image%2Fpng`,
      `PUT ${UPLOAD}`,
      `PUT ${API_URL}/spaces/s1`,
    ]);
  });

  it('fails when the API refuses the change', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(403, { error: 'Not yours' })));
    await expect(updateRoom('s1', form, null)).rejects.toThrow('Failed to update the room');
  });
});

describe('deleting a room', () => {
  it('asks the API and fails when it refuses', async () => {
    const fetchMock = vi.fn(async () => reply(200));
    vi.stubGlobal('fetch', fetchMock);
    await deleteRoom('s1');
    expect(calls(fetchMock)).toEqual([`DELETE ${API_URL}/spaces/s1`]);

    vi.stubGlobal('fetch', vi.fn(async () => reply(403)));
    await expect(deleteRoom('s1')).rejects.toThrow('Failed to delete the room');
  });
});

describe('who may change a room', () => {
  const room = { spaceId: 's1', createdBy: 'u1' };

  it('is whoever made it, and any admin', () => {
    expect(canManage({ userId: 'u1', role: 'user' }, room)).toBe(true);
    expect(canManage({ userId: 'u2', role: 'admin' }, room)).toBe(true);
    expect(canManage({ userId: 'u2', role: 'user' }, room)).toBe(false);
  });

  it('is nobody who is signed out, and nobody by accident for a room without a maker', () => {
    expect(canManage(null, room)).toBe(false);
    expect(canManage({ userId: undefined, role: 'user' }, { spaceId: 's2' })).toBe(false);
    expect(canManage({ userId: 'u1', role: 'user' }, null)).toBe(false);
  });
});
