import { StrictMode, act } from 'react';
import { createRoot } from 'react-dom/client';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import VerifyNotice from '../components/VerifyNotice';
import { API_URL } from '../config';
import ForgotPassword from '../pages/ForgotPassword';
import ResetPassword from '../pages/ResetPassword';
import VerifyEmail from '../pages/VerifyEmail';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const reply = (status, body = {}) => ({ status, ok: status < 400, json: async () => body });

let container;
let root;

// Where the router is now, path and fragment, written into the page for the tests to read.
function Address() {
  const location = useLocation();
  return <span data-address={location.pathname + location.hash} />;
}

const address = () => container.querySelector('[data-address]').dataset.address;

// Rendered the way main.jsx renders the app: inside StrictMode, which runs every effect twice.
async function show(path, element, at) {
  await act(async () => {
    root.render(
      <StrictMode>
        <MemoryRouter initialEntries={[at]}>
          <Address />
          <Routes>
            <Route path={path} element={element} />
            <Route path="*" element={null} />
          </Routes>
        </MemoryRouter>
      </StrictMode>,
    );
  });
}

async function type(input, value) {
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  await act(async () => {
    setValue.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

async function submit() {
  await act(async () => {
    container.querySelector('form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
  });
}

const sentBody = (fetchMock, call = 0) => JSON.parse(fetchMock.mock.calls[call][1].body);

beforeEach(() => {
  localStorage.clear();
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.unstubAllGlobals();
});

describe('the page a confirmation link opens', () => {
  it('hands the token to the server once and takes it out of the address', async () => {
    const fetchMock = vi.fn(async () => reply(200, { emailVerified: true }));
    vi.stubGlobal('fetch', fetchMock);
    const onConfirmed = vi.fn();

    await show('/verify-email', <VerifyEmail user={null} onConfirmed={onConfirmed} />, '/verify-email#token=user-1.s3cret');

    expect(fetchMock).toHaveBeenCalledTimes(1);       // a link works once: a second request would be refused
    expect(fetchMock.mock.calls[0][0]).toBe(`${API_URL}/users/verify-email`);
    expect(sentBody(fetchMock)).toEqual({ token: 'user-1.s3cret' });
    expect(container.textContent).toContain('Email address confirmed');
    expect(onConfirmed).toHaveBeenCalledTimes(1);
    expect(address()).toBe('/verify-email');
  });

  it('shows the refusal of a link that is used up or out of date', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(400, { error: 'This link is not valid or has expired. Ask for a new one.' })));
    const onConfirmed = vi.fn();

    await show('/verify-email', <VerifyEmail user={null} onConfirmed={onConfirmed} />, '/verify-email#token=user-1.old');

    expect(container.textContent).toContain('Not confirmed');
    expect(container.textContent).toContain('not valid or has expired');
    expect(onConfirmed).not.toHaveBeenCalled();
  });

  it('asks the server nothing when the address carries no link', async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    await show('/verify-email', <VerifyEmail user={null} onConfirmed={vi.fn()} />, '/verify-email');
    expect(fetchMock).not.toHaveBeenCalled();
    expect(container.textContent).toContain('Not confirmed');
  });
});

describe('the page a reset link opens', () => {
  it('sets the new password with the token and ends the sign-in this browser held', async () => {
    const fetchMock = vi.fn(async () => reply(200, { message: 'ok' }));
    vi.stubGlobal('fetch', fetchMock);
    const onSignedOut = vi.fn();

    await show('/reset-password', <ResetPassword onSignedOut={onSignedOut} />, '/reset-password#token=user-1.s3cret');
    expect(address()).toBe('/reset-password');         // the token is kept in memory, not in the history
    const [password, repeated] = container.querySelectorAll('input');

    await type(password, 'a brand new password');
    await type(repeated, 'a brand new passwort');
    await submit();
    expect(fetchMock).not.toHaveBeenCalled();
    expect(container.textContent).toContain('not the same');

    await type(repeated, 'a brand new password');
    await submit();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe(`${API_URL}/users/password-reset/confirm`);
    expect(sentBody(fetchMock)).toEqual({ token: 'user-1.s3cret', newPassword: 'a brand new password' });
    expect(onSignedOut).toHaveBeenCalledTimes(1);
    expect(container.textContent).toContain('Password changed');
  });

  it('shows the refusal and keeps the form when the link is no longer good', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(400, { error: 'This link is not valid or has expired. Ask for a new one.' })));
    const onSignedOut = vi.fn();
    await show('/reset-password', <ResetPassword onSignedOut={onSignedOut} />, '/reset-password#token=user-1.used');
    const [password, repeated] = container.querySelectorAll('input');
    await type(password, 'a brand new password');
    await type(repeated, 'a brand new password');
    await submit();
    expect(container.textContent).toContain('not valid or has expired');
    expect(container.querySelector('a[href="/forgot-password"]')).not.toBeNull();
    expect(onSignedOut).not.toHaveBeenCalled();
  });

  it('offers no form without a link', async () => {
    await show('/reset-password', <ResetPassword onSignedOut={vi.fn()} />, '/reset-password');
    expect(container.querySelector('form')).toBeNull();
    expect(container.querySelector('a[href="/forgot-password"]')).not.toBeNull();
  });
});

describe('asking for a reset link', () => {
  it('says the same thing whatever the address is', async () => {
    const fetchMock = vi.fn(async () => reply(202, { message: 'If that address has an account, ...' }));
    vi.stubGlobal('fetch', fetchMock);
    await show('/forgot-password', <ForgotPassword />, '/forgot-password');
    await type(container.querySelector('input'), 'someone@example.com');
    await submit();
    expect(fetchMock.mock.calls[0][0]).toBe(`${API_URL}/users/password-reset`);
    expect(sentBody(fetchMock)).toEqual({ email: 'someone@example.com' });
    expect(container.textContent).toContain('If someone@example.com has an account');
  });
});

describe('the reminder for an unconfirmed account', () => {
  const account = { userId: 'u1', email: 'a@example.com', emailVerified: false, emailVerification: 'required' };

  it('is not shown to a confirmed account, or where no mail is sent', async () => {
    await show('/', <VerifyNotice user={{ ...account, emailVerified: true }} onConfirmed={vi.fn()} />, '/');
    expect(container.textContent).toBe('');
    await show('/', <VerifyNotice user={{ ...account, emailVerification: 'off' }} onConfirmed={vi.fn()} />, '/');
    expect(container.textContent).toBe('');
  });

  it('sends the link again as the signed-in user', async () => {
    const fetchMock = vi.fn(async () => reply(200, { emailVerified: false, sent: true }));
    vi.stubGlobal('fetch', fetchMock);
    await show('/', <VerifyNotice user={account} onConfirmed={vi.fn()} />, '/');
    expect(container.textContent).toContain('Confirm your email address to book');

    await act(async () => container.querySelector('button').click());

    expect(fetchMock.mock.calls[0][0]).toBe(`${API_URL}/users/verify-email/resend`);
    // Who is asking is in the session cookie the browser attaches, not in anything the page sends.
    expect(fetchMock.mock.calls[0][1]).toEqual({ method: 'POST', headers: {} });
    expect(container.textContent).toContain('Sent.');
  });

  it('shows why the mail could not be sent', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(429, { error: 'Too many confirmation mails for this account. Try again later.' })));
    await show('/', <VerifyNotice user={account} onConfirmed={vi.fn()} />, '/');
    await act(async () => container.querySelector('button').click());
    expect(container.textContent).toContain('Too many confirmation mails');
  });

  it('goes away when the server says the address was confirmed in the meantime', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => reply(200, { emailVerified: true, sent: false })));
    const onConfirmed = vi.fn();
    await show('/', <VerifyNotice user={account} onConfirmed={onConfirmed} />, '/');
    await act(async () => container.querySelector('button').click());
    expect(onConfirmed).toHaveBeenCalledTimes(1);
  });
});
