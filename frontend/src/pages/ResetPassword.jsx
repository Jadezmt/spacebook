import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import { passwordProblem, tokenFromHash } from '../account';
import AuthFrame from '../components/AuthFrame';
import '../styles/account.css';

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
        <p>Your password was changed, and every device was signed out.</p>
        <button type="button" className="btn btn--solid btn--wide" onClick={() => navigate('/login')}>Sign in</button>
      </>
    );
  } else if (!token) {
    content = (
      <p>
        This page is opened from the link in a reset mail, and this address carries no link.{' '}
        <Link className="link" to="/forgot-password">Ask for a new one</Link>.
      </p>
    );
  } else {
    content = (
      <form className="form" onSubmit={handleSubmit}>
        <label className="field">
          <span className="field__label">New password</span>
          <input
            className="input"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            minLength={8}
            autoComplete="new-password"
            required
          />
          <span className="field__hint">At least 8 characters.</span>
        </label>
        <label className="field">
          <span className="field__label">The same password again</span>
          <input
            className="input"
            type="password"
            value={repeated}
            onChange={(e) => setRepeated(e.target.value)}
            autoComplete="new-password"
            required
          />
        </label>
        {error && (
          <p className="form__error" role="alert">
            {error}{' '}
            <Link className="link" to="/forgot-password">Ask for a new link</Link>
          </p>
        )}
        <button className="btn btn--solid btn--wide" type="submit" disabled={loading}>
          {loading ? 'One moment…' : 'Set the new password'}
        </button>
      </form>
    );
  }

  return <AuthFrame title={done ? 'Password changed' : 'Choose a new password'}>{content}</AuthFrame>;
}
