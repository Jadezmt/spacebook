import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, endSession, forgetSession, signIn, SIGNED_OUT } from '../api';
import { API_URL } from '../config';

const reply = (status) => ({ status, ok: status < 400, json: async () => ({}) });
const callsTo = (fetchMock, path) => fetchMock.mock.calls.filter(([url]) => url === `${API_URL}${path}`);

describe('apiFetch', () => {
  let signedOut;

  beforeEach(() => {
    localStorage.clear();
    signedOut = vi.fn();
    window.addEventListener(SIGNED_OUT, signedOut);
  });

  afterEach(() => {
    window.removeEventListener(SIGNED_OUT, signedOut);
    vi.unstubAllGlobals();
  });

  it('calls the API under the page\'s own address, where the browser attaches the session', () => {
    expect(API_URL).toBe('/api');
  });

  it('sends nothing that says who the caller is: no token, no header of its own', async () => {
    localStorage.setItem('user', '{"userId":"u1","name":"A"}');
    const fetchMock = vi.fn(async () => reply(200));
    vi.stubGlobal('fetch', fetchMock);

    await apiFetch('/bookings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API_URL}/bookings`);
    expect(options.headers).toEqual({ 'Content-Type': 'application/json' });
    expect(options.body).toBe('{}');
    // The cookie only travels to the page's own address; nothing here may widen that.
    expect(options.credentials).toBeUndefined();
    expect(options.mode).toBeUndefined();
  });

  it('ends the session when the server no longer accepts it', async () => {
    localStorage.setItem('user', '{"name":"A"}');
    const fetchMock = vi.fn(async () => reply(401));
    vi.stubGlobal('fetch', fetchMock);

    const res = await apiFetch('/bookings');

    expect(res.status).toBe(401);
    expect(localStorage.getItem('user')).toBeNull();
    expect(signedOut).toHaveBeenCalledTimes(1);
    // ... and has the server expire the cookie
    expect(callsTo(fetchMock, '/users/logout')).toHaveLength(1);
    expect(callsTo(fetchMock, '/users/logout')[0][1]).toEqual({ method: 'POST' });
  });

  it('does not treat a refusal as a lost session when nobody was signed in', async () => {
    const fetchMock = vi.fn(async () => reply(401));
    vi.stubGlobal('fetch', fetchMock);
    await apiFetch('/bookings');
    expect(signedOut).not.toHaveBeenCalled();
    expect(callsTo(fetchMock, '/users/logout')).toHaveLength(0);
  });

  it('keeps the session on other refusals', async () => {
    localStorage.setItem('user', '{"name":"A"}');
    vi.stubGlobal('fetch', vi.fn(async () => reply(403)));
    await apiFetch('/analytics');
    expect(localStorage.getItem('user')).toBe('{"name":"A"}');
    expect(signedOut).not.toHaveBeenCalled();
  });
});

describe('signIn', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('asks for the session as a cookie and stores nothing', async () => {
    localStorage.clear();
    const answer = { userId: 'u1', name: 'A', email: 'a@example.com', role: 'user', expiresAt: 1 };
    const fetchMock = vi.fn(async () => ({ status: 200, ok: true, json: async () => answer }));
    vi.stubGlobal('fetch', fetchMock);

    const res = await signIn('a@example.com', 'correct horse');

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API_URL}/users/login`);
    expect(JSON.parse(options.body)).toEqual({ email: 'a@example.com', password: 'correct horse', session: 'cookie' });
    expect(await res.json()).toEqual(answer);
    expect(localStorage.length).toBe(0);
  });
});

describe('ending a session', () => {
  let heard;

  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem('user', '{"name":"A"}');
    localStorage.setItem('token', 'left by an earlier version');
    heard = vi.fn();
    window.addEventListener(SIGNED_OUT, heard);
  });

  afterEach(() => {
    window.removeEventListener(SIGNED_OUT, heard);
    vi.unstubAllGlobals();
  });

  it('endSession clears what was stored, expires the cookie and tells the app', () => {
    const fetchMock = vi.fn(async () => reply(200));
    vi.stubGlobal('fetch', fetchMock);
    endSession();
    expect(localStorage.length).toBe(0);
    expect(callsTo(fetchMock, '/users/logout')).toHaveLength(1);
    expect(heard).toHaveBeenCalledTimes(1);
  });

  it('forgetSession does the same without telling the app: the user asked for it', () => {
    const fetchMock = vi.fn(async () => reply(200));
    vi.stubGlobal('fetch', fetchMock);
    forgetSession();
    expect(localStorage.length).toBe(0);
    expect(callsTo(fetchMock, '/users/logout')).toHaveLength(1);
    expect(heard).not.toHaveBeenCalled();
  });

  it('signing out works when the server can not be reached', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('network'); }));
    endSession();
    await Promise.resolve();
    expect(localStorage.length).toBe(0);
    expect(heard).toHaveBeenCalledTimes(1);
  });
});
