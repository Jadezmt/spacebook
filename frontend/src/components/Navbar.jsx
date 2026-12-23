import { NavLink } from 'react-router-dom';

export default function Navbar({ user, onLogout, notificationCount = 0 }) {
  return (
    <nav className="navbar">
      <NavLink to="/" className="navbar-brand">SpaceBook</NavLink>
      <div className="navbar-links">
        <NavLink to="/" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`} end>
          Home
        </NavLink>
        <NavLink to="/spaces" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
          Spaces
        </NavLink>
        <NavLink to="/bookings" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`} style={{ position: 'relative' }}>
          My Bookings
          {notificationCount > 0 && (
            <span style={{
              position: 'absolute',
              top: -4,
              right: -10,
              width: 18,
              height: 18,
              borderRadius: '50%',
              background: '#e24b4a',
              color: '#fff',
              fontSize: 10,
              fontWeight: 700,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              lineHeight: 1,
            }}>
              {notificationCount}
            </span>
          )}
        </NavLink>
        {user && user.role === 'admin' && (
          <NavLink to="/analytics" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            Analytics
          </NavLink>
        )}
        {user ? (
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <NavLink to="/profile" style={{
              fontSize: 13,
              fontWeight: 700,
              color: '#d4713b',
              padding: '6px 12px',
              background: 'rgba(212,113,59,0.1)',
              borderRadius: 16,
              textDecoration: 'none',
            }}>
              Hi, {user.name}
            </NavLink>
            <button
              onClick={onLogout}
              className="nav-link"
              style={{ fontSize: 13 }}
            >
              Logout
            </button>
          </div>
        ) : (
          <NavLink to="/login" className={({ isActive }) => `nav-link ${isActive ? 'active' : ''}`}>
            Login
          </NavLink>
        )}
      </div>
    </nav>
  );
}
