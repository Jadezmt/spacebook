import { API_URL } from './config';

export const SIGNED_OUT = 'spacebook:signed-out';

// Calls the API as the signed-in user. The server takes the caller's identity from the token
// and from nowhere else, so requests do not say who they are for.
export async function apiFetch(path, options = {}) {
  const token = localStorage.getItem('token');
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`${API_URL}${path}`, { ...options, headers });
  if (res.status === 401 && token) {
    // The token expired or was revoked (for example by a password change on another device).
    endSession();
  }
  return res;
}

export function endSession() {
  localStorage.removeItem('token');
  localStorage.removeItem('user');
  window.dispatchEvent(new Event(SIGNED_OUT));
}
