import { API_URL } from './config';

export const SIGNED_OUT = 'spacebook:signed-out';

// The session is a cookie the server sets at sign-in. It is marked HttpOnly, so nothing in this
// code can read it, and neither can a script that should not be in the page; the browser attaches
// it to requests to our own address by itself. What this code keeps (in localStorage, under
// 'user') is only who signed in: name, email and role, to draw the page. It grants nothing.
const signedIn = () => localStorage.getItem('user') !== null;

// Calls the API as the signed-in user. The server takes the caller's identity from the session
// and from nowhere else, so requests do not say who they are for.
export async function apiFetch(path, options = {}) {
  const hadSession = signedIn();
  const res = await fetch(`${API_URL}${path}`, { ...options, headers: { ...(options.headers || {}) } });
  if (res.status === 401 && hadSession) {
    // The session expired or was ended (for example by a password change on another device).
    endSession();
  }
  return res;
}

// Exchange an email and a password for the session cookie. The answer says who signed in; it
// does not contain the token.
export function signIn(email, password) {
  return fetch(`${API_URL}/users/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password, session: 'cookie' }),
  });
}

// Forget who was signed in and have the server expire the cookie. Nothing waits for the answer:
// if the request is lost, the cookie runs out by itself with the token inside it.
export function forgetSession() {
  localStorage.removeItem('user');
  localStorage.removeItem('token');   // where earlier versions of this app kept the token
  fetch(`${API_URL}/users/logout`, { method: 'POST' }).catch(() => {});
}

// The same, when it was not the user's own doing: also tells the app, which shows the sign-in page.
export function endSession() {
  forgetSession();
  window.dispatchEvent(new Event(SIGNED_OUT));
}
