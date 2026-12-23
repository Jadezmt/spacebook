import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, endSession, SIGNED_OUT } from '../api';
import { API_URL } from '../config';

const reply = (status) => ({ status, ok: status < 400, json: async () => ({}) });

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

  it('sends the token and nothing that says who the caller is', async () => {
    localStorage.setItem('token', 'abc');
    const fetchMock = vi.fn(async () => reply(200));
    vi.stubGlobal('fetch', fetchMock);

    await apiFetch('/bookings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe(`${API_URL}/bookings`);
    expect(options.headers).toEqual({ 'Content-Type': 'application/json', Authorization: 'Bearer abc' });
    expect(options.body).toBe('{}');
  });

  it('sends no Authorization header when nobody is signed in', async () => {
    const fetchMock = vi.fn(async () => reply(200));
    vi.stubGlobal('fetch', fetchMock);
    await apiFetch('/spaces');
    expect(fetchMock.mock.calls[0][1].headers).toEqual({});
  });

  it('ends the session when a token is refused', async () => {
    localStorage.setItem('token', 'abc');
    localStorage.setItem('user', '{"name":"A"}');
    vi.stubGlobal('fetch', vi.fn(async () => reply(401)));

    const res = await apiFetch('/bookings');

    expect(res.status).toBe(401);
    expect(localStorage.getItem('token')).toBeNull();
    expect(localStorage.getItem('user')).toBeNull();
    expect(signedOut).toHaveBeenCalledTimes(1);
  });

  it('does not treat a wrong password on the sign-in form as a lost session', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(401)));
    await apiFetch('/users/login', { method: 'POST' });
    expect(signedOut).not.toHaveBeenCalled();
  });

  it('keeps the session on other refusals', async () => {
    localStorage.setItem('token', 'abc');
    vi.stubGlobal('fetch', vi.fn(async () => reply(403)));
    await apiFetch('/analytics');
    expect(localStorage.getItem('token')).toBe('abc');
    expect(signedOut).not.toHaveBeenCalled();
  });
});

describe('endSession', () => {
  it('clears what was stored and tells the app', () => {
    localStorage.setItem('token', 'abc');
    const heard = vi.fn();
    window.addEventListener(SIGNED_OUT, heard);
    endSession();
    window.removeEventListener(SIGNED_OUT, heard);
    expect(localStorage.getItem('token')).toBeNull();
    expect(heard).toHaveBeenCalledTimes(1);
  });
});
