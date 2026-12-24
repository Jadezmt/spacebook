import { useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch, endSession } from '../api';
import { useFeedback } from '../components/feedbackContext';
import '../styles/account.css';

export default function Profile({ user, onLogin }) {
  const { notify } = useFeedback();
  const [name, setName] = useState(user?.name || '');
  const [email, setEmail] = useState(user?.email || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [problem, setProblem] = useState('');
  const [loading, setLoading] = useState(false);

  if (!user) {
    return (
      <main className="page">
        <div className="page-head"><h1 className="page-title display">Profile</h1></div>
        <div className="empty">
          <h2 className="empty__title display">Sign in to see it</h2>
          <p><Link className="btn btn--solid" to="/login">Sign in</Link></p>
        </div>
      </main>
    );
  }

  const handleSubmit = async (e) => {
    e.preventDefault();
    setProblem('');

    const body = {};
    if (name.trim() && name.trim() !== user.name) body.name = name.trim();
    if (email.trim().toLowerCase() !== user.email) body.email = email.trim().toLowerCase();
    // A new email address or password needs the current password; a new name does not.
    if (newPassword || body.email) {
      if (!currentPassword) {
        setProblem('Current password is required to change the email address or the password');
        return;
      }
      body.currentPassword = currentPassword;
      if (newPassword) body.newPassword = newPassword;
    }

    if (Object.keys(body).length === 0) {
      notify('There is nothing to save: nothing was changed.');
      return;
    }

    setLoading(true);
    try {
      const res = await apiFetch(`/users/${user.userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Update failed');
      if (data.signedOut) {
        // A new password signs every device out, this one included.
        notify('Password changed. Please sign in again.', 'good');
        setTimeout(endSession, 1500);
        return;
      }

      onLogin({
        ...user, userId: data.userId, name: data.name, email: data.email, role: data.role,
        emailVerified: data.emailVerified,
      });
      setCurrentPassword('');
      setNewPassword('');
      // A new address starts out unconfirmed; where mail is sent, a link went to it.
      notify(body.email && user.emailVerification && user.emailVerification !== 'off'
        ? 'Profile updated. We mailed a link to the new address to confirm it.'
        : 'Profile updated.', 'good');
    } catch (err) {
      setProblem(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title display">Profile</h1>
          <p className="profile__who page-note">
            {user.email}
            <span className="mark">{user.role === 'admin' ? 'Admin' : 'Member'}</span>
            {user.emailVerified === true && <span className="mark mark--free">Email confirmed</span>}
            {user.emailVerified === false && <span className="mark mark--held">Email not confirmed</span>}
          </p>
        </div>
      </div>

      <form className="form profile" onSubmit={handleSubmit}>
        <div className="profile__group" role="group" aria-labelledby="profile-who">
          <h2 className="profile__heading display" id="profile-who">Who you are</h2>
          <label className="field">
            <span className="field__label">Name</span>
            <input className="input" type="text" autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} required />
          </label>
          <label className="field">
            <span className="field__label">Email</span>
            <input className="input" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
            <span className="field__hint">Changing it needs your current password.</span>
          </label>
        </div>

        <div className="profile__group" role="group" aria-labelledby="profile-password">
          <h2 className="profile__heading display" id="profile-password">Password</h2>
          <label className="field">
            <span className="field__label">Current password</span>
            <input
              className="input"
              type="password"
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
            />
            <span className="field__hint">Only needed to change the email address or the password.</span>
          </label>
          <label className="field">
            <span className="field__label">New password</span>
            <input
              className="input"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
            />
            <span className="field__hint">Leave empty to keep the one you have. A new one signs every device out.</span>
          </label>
        </div>

        {problem && <p className="form__error" role="alert">{problem}</p>}
        <div className="actions">
          <button className="btn btn--solid" type="submit" disabled={loading}>{loading ? 'Saving…' : 'Save changes'}</button>
        </div>
      </form>
    </main>
  );
}
