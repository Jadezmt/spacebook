import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import { tokenFromHash } from '../account';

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
    <div className="page" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '70vh' }}>
      <div className="card" style={{ padding: 36, width: 400, maxWidth: '100%', cursor: 'default', textAlign: 'center' }}>
        <h2 style={{ fontWeight: 800, fontSize: 24, marginBottom: 12 }}>
          {state === 'done' ? 'Email address confirmed' : state === 'failed' ? 'Not confirmed' : 'Confirming your email address...'}
        </h2>
        {state === 'done' && (
          <>
            <p style={{ color: '#7a6a5a', fontSize: 14, marginBottom: 20 }}>Thank you. Nothing else is needed.</p>
            <button className="btn btn-primary" onClick={() => navigate(user ? '/spaces' : '/login')} style={{ padding: '12px 28px', fontSize: 15 }}>
              {user ? 'Browse Spaces' : 'Sign in'}
            </button>
          </>
        )}
        {state === 'failed' && (
          <p style={{ color: '#7a6a5a', fontSize: 14, lineHeight: 1.5 }}>
            {message}{' '}
            {user
              ? 'If your address is still unconfirmed, use "Send it again" at the top of the page.'
              : <>To get a new link, <Link to="/login" style={{ color: '#d4713b', fontWeight: 700 }}>sign in</Link> first.</>}
          </p>
        )}
      </div>
    </div>
  );
}
