import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { signIn } from '../api';
import AuthFrame from '../components/AuthFrame';
import { useFeedback } from '../components/feedbackContext';
import { API_URL } from '../config';
import '../styles/account.css';

export default function Login({ user, onLogin }) {
  const navigate = useNavigate();
  // A page that sent the visitor here to sign in says where to go back to.
  const from = useLocation().state?.from;
  const { notify } = useFeedback();
  const [isRegister, setIsRegister] = useState(false);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [problem, setProblem] = useState('');
  const [loading, setLoading] = useState(false);

  // Already logged in
  if (user) {
    return (
      <AuthFrame title={`Hello, ${user.name}`} note={`You are signed in as ${user.email}.`}>
        <div className="actions">
          <Link className="btn btn--solid" to="/spaces">Find a room</Link>
          <Link className="btn" to="/bookings">My bookings</Link>
        </div>
      </AuthFrame>
    );
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setProblem('');

    try {
      if (isRegister) {
        const res = await fetch(`${API_URL}/users/register`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ name, email, password }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Registration failed');
        notify(data.verificationMailSent
          ? 'Account created. We mailed you a link to confirm your address. Please sign in.'
          : 'Account created. Please sign in.', 'good');
        setIsRegister(false);
        setName('');
      } else {
        // The session arrives as a cookie this code never sees; the answer says who signed in.
        const res = await signIn(email, password);
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || 'Login failed');
        onLogin({
          userId: data.userId, name: data.name, email: data.email, role: data.role,
          emailVerified: data.emailVerified, emailVerification: data.emailVerification,
        });
        navigate(typeof from === 'string' && from.startsWith('/') ? from : '/');
      }
    } catch (err) {
      setProblem(err.message);
    } finally {
      setLoading(false);
    }
  };

  const switchMode = () => {
    setIsRegister(!isRegister);
    setProblem('');
  };

  return (
    <AuthFrame
      title={isRegister ? 'New here' : 'Sign in'}
      note={isRegister ? 'An account lets you book rooms and join waitlists.' : 'To book a room, join a waitlist or check in.'}
    >
      <form className="form" onSubmit={handleSubmit}>
        {isRegister && (
          <label className="field">
            <span className="field__label">Name</span>
            <input className="input" type="text" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} required />
          </label>
        )}
        <label className="field">
          <span className="field__label">Email</span>
          <input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label className="field">
          <span className="field__label">Password</span>
          <input
            className="input"
            type="password"
            autoComplete={isRegister ? 'new-password' : 'current-password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            minLength={isRegister ? 8 : undefined}
            required
          />
          {isRegister && <span className="field__hint">At least 8 characters.</span>}
        </label>
        {problem && <p className="form__error" role="alert">{problem}</p>}
        <button className="btn btn--solid btn--wide" type="submit" disabled={loading}>
          {loading ? 'One moment…' : isRegister ? 'Create the account' : 'Sign in'}
        </button>
      </form>

      {!isRegister && <p><Link className="link" to="/forgot-password">Forgot password?</Link></p>}

      <p className="auth__switch">
        {isRegister ? 'Already have an account?' : 'No account yet?'}{' '}
        <button type="button" className="text-btn" onClick={switchMode}>
          {isRegister ? 'Sign in' : 'Create one'}
        </button>
      </p>
    </AuthFrame>
  );
}
