import { useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../api';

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
    <div className="page" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '70vh' }}>
      <div className="card" style={{ padding: 36, width: 400, maxWidth: '100%', cursor: 'default' }}>
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <h2 style={{ fontWeight: 800, fontSize: 24 }}>Forgot your password?</h2>
          <p style={{ color: '#7a6a5a', fontSize: 14 }}>
            {sent ? 'Check your mail' : 'We will mail you a link to choose a new one'}
          </p>
        </div>

        {sent ? (
          <p style={{ fontSize: 14, color: '#5a4a3a', lineHeight: 1.5 }}>
            If <strong>{email}</strong> has an account, a mail with a link is on its way. The link works once,
            for 30 minutes.
          </p>
        ) : (
          <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <input
              className="input"
              type="email"
              placeholder="Email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
            {error && <p style={{ color: '#e24b4a', fontSize: 13 }}>{error}</p>}
            <button
              className="btn btn-primary"
              type="submit"
              disabled={loading}
              style={{ padding: 14, fontSize: 16, marginTop: 4, opacity: loading ? 0.6 : 1 }}
            >
              {loading ? 'Please wait...' : 'Send the link'}
            </button>
          </form>
        )}

        <p style={{ textAlign: 'center', marginTop: 20, fontSize: 14 }}>
          <Link to="/login" style={{ color: '#d4713b', fontWeight: 700 }}>Back to sign in</Link>
        </p>
      </div>
    </div>
  );
}
