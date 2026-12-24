import { Link, NavLink } from 'react-router-dom';

const linkClass = ({ isActive }) => `nav__link ${isActive ? 'is-here' : ''}`;

export default function Navbar({ user, onLogout, notificationCount = 0 }) {
  return (
    <header className="nav">
      <div className="nav__inner">
        <Link to="/" className="nav__brand" aria-label="SpaceBook, home">
          <span className="nav__plate" aria-hidden="true"><i /><i /><i /></span>
          <span className="display">SpaceBook</span>
        </Link>
        <nav className="nav__links" aria-label="Main">
          <NavLink to="/" className={linkClass} end>Now</NavLink>
          <NavLink to="/spaces" className={linkClass}>Rooms</NavLink>
          <NavLink to="/bookings" className={linkClass}>
            My bookings
            {notificationCount > 0 && (
              <span className="nav__count num" aria-label={`${notificationCount} waiting for you`}>
                {notificationCount}
              </span>
            )}
          </NavLink>
          {user && user.role === 'admin' && (
            <NavLink to="/analytics" className={linkClass}>Analytics</NavLink>
          )}
        </nav>
        <div className="nav__account">
          {user ? (
            <>
              <NavLink to="/profile" className={linkClass} title="Your profile">{user.name}</NavLink>
              <button type="button" className="nav__link" onClick={onLogout}>Sign out</button>
            </>
          ) : (
            <NavLink to="/login" className={linkClass}>Sign in</NavLink>
          )}
        </div>
      </div>
    </header>
  );
}
