import { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { API_URL } from '../config';

export default function Login({ user, onLogin }) {
  const navigate = useNavigate();
  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [toast, setToast] = useState('');
  const [loading, setLoading] = useState(false);

  // Already logged in
  if (user) {
    return (
      <div className="page" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '70vh' }}>
        <div className="card" style={{ padding: 36, width: 400, maxWidth: '100%', cursor: 'default', textAlign: 'center' }}>
          <div style={{ fontSize: 40, marginBottom: 12 }}>👋</div>
          <h2 style={{ fontWeight: 800, fontSize: 22, marginBottom: 6 }}>Hi, {user.name}!</h2>
          <p style={{ color: '#7a6a5a', fontSize: 14, marginBottom: 20 }}>{user.email}</p>
          <button
            className="btn btn-primary"
            onClick={() => navigate('/spaces')}
            style={{ padding: '12px 28px', fontSize: 15 }}
          >
            Browse Spaces
          </button>
        </div>
      </div>
    );
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);

    try {
      if (isRegister) {
        const res = await fetch(`${API_URL}/users/register`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, email, password }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Registration failed');
        setToast(data.verificationMailSent
          ? 'Account created! We mailed you a link to confirm your address. Please sign in.'
          : 'Account created! Please sign in.');
        setIsRegister(false);
        setName('');
      } else {
        const res = await fetch(`${API_URL}/users/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ email, password }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Login failed');
        localStorage.setItem('token', data.token);
        onLogin({
          userId: data.userId, name: data.name, email: data.email, role: data.role,
          emailVerified: data.emailVerified, emailVerification: data.emailVerification,
        });
        navigate('/');
      }
    } catch (err) {
      setToast(err.message);
    } finally {
      setLoading(false);
      setTimeout(() => setToast(''), 3000);
    }
  };

  return (
    <div className="page" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '70vh' }}>
      <div className="card" style={{ padding: 36, width: 400, maxWidth: '100%', cursor: 'default' }}>
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <div style={{ fontSize: 40, marginBottom: 8 }}>{isRegister ? '👋' : '🔐'}</div>
          <h2 style={{ fontWeight: 800, fontSize: 24 }}>
            {isRegister ? 'Create Account' : 'Welcome Back'}
          </h2>
          <p style={{ color: '#7a6a5a', fontSize: 14 }}>
            {isRegister ? 'Join SpaceBook today' : 'Sign in to your account'}
          </p>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {isRegister && (
            <input
              className="input"
              type="text"
              placeholder="Full Name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          )}
          <input
            className="input"
            type="email"
            placeholder="Email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
          <input
            className="input"
            type="password"
            placeholder={isRegister ? 'Password (at least 8 characters)' : 'Password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            minLength={isRegister ? 8 : undefined}
            required
          />
          <button
            className="btn btn-primary"
            type="submit"
            disabled={loading}
            style={{ padding: 14, fontSize: 16, marginTop: 4, opacity: loading ? 0.6 : 1 }}
          >
            {loading ? 'Please wait...' : isRegister ? 'Sign Up' : 'Sign In'}
          </button>
        </form>

        {!isRegister && (
          <p style={{ textAlign: 'center', marginTop: 14, fontSize: 14 }}>
            <Link to="/forgot-password" style={{ color: '#d4713b', fontWeight: 700 }}>Forgot password?</Link>
          </p>
        )}

        <p style={{ textAlign: 'center', marginTop: 20, fontSize: 14, color: '#7a6a5a' }}>
          {isRegister ? 'Already have an account?' : "Don't have an account?"}{' '}
          <button
            onClick={() => setIsRegister(!isRegister)}
            style={{ background: 'none', color: '#d4713b', fontWeight: 700, fontSize: 14, padding: 0 }}
          >
            {isRegister ? 'Sign In' : 'Sign Up'}
          </button>
        </p>
      </div>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
