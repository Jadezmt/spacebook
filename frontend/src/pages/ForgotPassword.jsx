import { useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../api';
import AuthFrame from '../components/AuthFrame';
import '../styles/account.css';

// Asks for a reset link. The server answers the same whether or not the address has an account,
// and so does this page.
export default function ForgotPassword() {
  const [email, setEmail] = useState('');
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError('');
    try {
      const res = await apiFetch('/users/password-reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email }),
      });
      if (res.ok) {
        setSent(true);
      } else {
        const data = await res.json().catch(() => ({}));
        setError(data.error || 'That did not work. Please try again in a moment.');
      }
    } catch {
      setError('Could not reach the server. Please try again.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthFrame
      title={sent ? 'Check your mail' : 'Forgot your password?'}
      note={sent ? '' : 'We will mail you a link to choose a new one.'}
    >
      {sent ? (
        <p>
          If <strong>{email}</strong> has an account, a mail with a link is on its way. The link works once,
          for 30 minutes.
        </p>
      ) : (
        <form className="form" onSubmit={handleSubmit}>
          <label className="field">
            <span className="field__label">Email</span>
            <input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          </label>
          {error && <p className="form__error" role="alert">{error}</p>}
          <button className="btn btn--solid btn--wide" type="submit" disabled={loading}>
            {loading ? 'One moment…' : 'Send the link'}
          </button>
        </form>
      )}
      <p className="auth__switch"><Link className="link" to="/login">Back to sign in</Link></p>
    </AuthFrame>
  );
}
