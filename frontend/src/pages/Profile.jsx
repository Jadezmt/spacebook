import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiFetch, endSession } from '../api';

export default function Profile({ user, onLogin }) {
  const navigate = useNavigate();
  const [name, setName] = useState(user?.name || '');
  const [email, setEmail] = useState(user?.email || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [toast, setToast] = useState('');
  const [loading, setLoading] = useState(false);

  if (!user) {
    return (
      <div className="page" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '70vh' }}>
        <div className="card" style={{ padding: 36, textAlign: 'center', cursor: 'default' }}>
          <p style={{ marginBottom: 16 }}>Please log in to view your profile.</p>
          <button className="btn btn-primary" onClick={() => navigate('/login')}>Go to Login</button>
        </div>
      </div>
    );
  }

  const showToast = (msg) => {
    setToast(msg);
    setTimeout(() => setToast(''), 3000);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);

    try {
      const body = {};
      if (name.trim() && name.trim() !== user.name) body.name = name.trim();
      if (email.trim().toLowerCase() !== user.email) body.email = email.trim().toLowerCase();
      // A new email address or password needs the current password; a new name does not.
      if (newPassword || body.email) {
        if (!currentPassword) {
          showToast('Current password is required to change the email address or the password');
          setLoading(false);
          return;
        }
        body.currentPassword = currentPassword;
        if (newPassword) body.newPassword = newPassword;
      }

      if (Object.keys(body).length === 0) {
        showToast('No changes to save');
        setLoading(false);
        return;
      }

      const res = await apiFetch(`/users/${user.userId}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });

      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Update failed');
      if (data.signedOut) {
        // A new password signs every device out, this one included.
        showToast('Password changed. Please sign in again.');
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
      showToast(body.email && user.emailVerification && user.emailVerification !== 'off'
        ? 'Profile updated. We mailed a link to the new address to confirm it.'
        : 'Profile updated successfully!');
    } catch (err) {
      showToast(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="page" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '70vh' }}>
      <div className="card" style={{ padding: 36, width: 440, maxWidth: '100%', cursor: 'default' }}>
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <div style={{ fontSize: 40, marginBottom: 8 }}>&#9881;</div>
          <h2 style={{ fontWeight: 800, fontSize: 24 }}>Edit Profile</h2>
          <p style={{ color: '#7a6a5a', fontSize: 14 }}>Update your account information</p>
        </div>

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          <label style={{ fontSize: 13, fontWeight: 600, color: '#5a4a3a' }}>Name</label>
          <input
            className="input"
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            required
          />

          <label style={{ fontSize: 13, fontWeight: 600, color: '#5a4a3a' }}>Email</label>
          <input
            className="input"
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />

          <hr style={{ border: 'none', borderTop: '1px solid #e8e0d8', margin: '8px 0' }} />

          <label style={{ fontSize: 13, fontWeight: 600, color: '#5a4a3a' }}>Current Password</label>
          <input
            className="input"
            type="password"
            placeholder="Required to change email or password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
          />

          <label style={{ fontSize: 13, fontWeight: 600, color: '#5a4a3a' }}>New Password</label>
          <input
            className="input"
            type="password"
            placeholder="Leave blank to keep current"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
          />

          <button
            className="btn btn-primary"
            type="submit"
            disabled={loading}
            style={{ padding: 14, fontSize: 16, marginTop: 8, opacity: loading ? 0.6 : 1 }}
          >
            {loading ? 'Saving...' : 'Save Changes'}
          </button>
        </form>
      </div>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
