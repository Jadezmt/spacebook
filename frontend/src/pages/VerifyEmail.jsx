import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import { tokenFromHash } from '../account';
import AuthFrame from '../components/AuthFrame';
import '../styles/account.css';

// The page a confirmation link opens: hands the link's token to the server, once.
export default function VerifyEmail({ user, onConfirmed }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [token] = useState(() => tokenFromHash(location.hash));
  const [state, setState] = useState(token ? 'working' : 'failed');
  const [message, setMessage] = useState(token ? '' : 'This address carries no confirmation link.');
  // A link works once, so the request must be sent once, also when React runs effects twice.
  const asked = useRef(false);

  useEffect(() => {
    if (!token || asked.current) return;
    asked.current = true;
    navigate(location.pathname, { replace: true });   // keep the token out of the history
    (async () => {
      try {
        const res = await apiFetch('/users/verify-email', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ token }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.error || 'That did not work. Please try again in a moment.');
        onConfirmed();
        setState('done');
      } catch (err) {
        setMessage(err.message);
        setState('failed');
      }
    })();
  }, [token, navigate, location.pathname, onConfirmed]);

  return (
    <AuthFrame
      title={state === 'done' ? 'Email address confirmed' : state === 'failed' ? 'Not confirmed' : 'Confirming your email address…'}
    >
      {state === 'done' && (
        <>
          <p>Thank you. Nothing else is needed.</p>
          <button type="button" className="btn btn--solid btn--wide" onClick={() => navigate(user ? '/spaces' : '/login')}>
            {user ? 'Find a room' : 'Sign in'}
          </button>
        </>
      )}
      {state === 'failed' && (
        <p>
          {message}{' '}
          {user
            ? 'If your address is still unconfirmed, use "Send it again" at the top of the page.'
            : <>To get a new link, <Link className="link" to="/login">sign in</Link> first.</>}
        </p>
      )}
    </AuthFrame>
  );
}
