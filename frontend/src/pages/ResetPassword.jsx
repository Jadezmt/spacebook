import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import { passwordProblem, tokenFromHash } from '../account';

// The page a reset link opens: choose a new password with the token the link carries.
export default function ResetPassword({ onSignedOut }) {
  const location = useLocation();
  const navigate = useNavigate();
  // Read once, then taken out of the address bar so that it does not stay in the history.
  const [token] = useState(() => tokenFromHash(location.hash));
  const [password, setPassword] = useState('');
  const [repeated, setRepeated] = useState('');
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (location.hash) navigate(location.pathname, { replace: true });
  }, [location.hash, location.pathname, navigate]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    const problem = passwordProblem(password, repeated);
    if (problem) {
      setError(problem);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/users/password-reset/confirm', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, newPassword: password }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'That did not work. Please try again in a moment.');
      // The new password ended every sign-in, including one this browser may still hold.
      onSignedOut();
      setDone(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  let content;
  if (done) {
    content = (
      <>
        <p style={{ fontSize: 14, color: '#5a4a3a', lineHeight: 1.5, marginBottom: 20 }}>
          Your password was changed, and every device was signed out.
        </p>
        <button className="btn btn-primary" onClick={() => navigate('/login')} style={{ padding: 14, fontSize: 16, width: '100%' }}>
          Sign in
        </button>
      </>
    );
  } else if (!token) {
    content = (
      <p style={{ fontSize: 14, color: '#5a4a3a', lineHeight: 1.5 }}>
        This page is opened from the link in a reset mail, and this address carries no link.{' '}
        <Link to="/forgot-password" style={{ color: '#d4713b', fontWeight: 700 }}>Ask for a new one</Link>.
      </p>
    );
  } else {
    content = (
      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <input
          className="input"
          type="password"
          placeholder="New password (at least 8 characters)"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          minLength={8}
          autoComplete="new-password"
          required
        />
        <input
          className="input"
          type="password"
          placeholder="The same password again"
          value={repeated}
          onChange={(e) => setRepeated(e.target.value)}
          autoComplete="new-password"
          required
        />
        {error && (
          <p style={{ color: '#e24b4a', fontSize: 13 }}>
            {error}{' '}
            <Link to="/forgot-password" style={{ color: '#d4713b', fontWeight: 700 }}>Ask for a new link</Link>
          </p>
        )}
        <button
          className="btn btn-primary"
          type="submit"
          disabled={loading}
          style={{ padding: 14, fontSize: 16, marginTop: 4, opacity: loading ? 0.6 : 1 }}
        >
          {loading ? 'Please wait...' : 'Set the new password'}
        </button>
      </form>
    );
  }

  return (
    <div className="page" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '70vh' }}>
      <div className="card" style={{ padding: 36, width: 400, maxWidth: '100%', cursor: 'default' }}>
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <h2 style={{ fontWeight: 800, fontSize: 24 }}>{done ? 'Password changed' : 'Choose a new password'}</h2>
        </div>
        {content}
      </div>
    </div>
  );
}
