import { useState, useEffect, useCallback, useMemo } from 'react';
import { Link, Routes, Route, useLocation, useNavigate } from 'react-router-dom';
import { notificationCount as countNotifications } from './bookingLists';
import FeedbackProvider from './components/Feedback';
import Navbar from './components/Navbar';
import VerifyNotice from './components/VerifyNotice';
import useNow from './hooks/useNow';
import Home from './pages/Home';
import Spaces from './pages/Spaces';
import SpaceDetail from './pages/SpaceDetail';
import Bookings from './pages/Bookings';
import Login from './pages/Login';
import Profile from './pages/Profile';
import Analytics from './pages/Analytics';
import Display from './pages/Display';
import ForgotPassword from './pages/ForgotPassword';
import ResetPassword from './pages/ResetPassword';
import VerifyEmail from './pages/VerifyEmail';
import { apiFetch, forgetSession, SIGNED_OUT } from './api';
import { VENUE_TIMEZONE } from './venueClock';

// Who signed in here last. Whether that session still exists is the server's to say: the
// first request it refuses ends it (see apiFetch).
function rememberedUser() {
  try {
    return JSON.parse(localStorage.getItem('user')) || null;
  } catch {
    return null;
  }
}

export default function App() {
  const [user, setUser] = useState(rememberedUser);
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    localStorage.removeItem('token');   // earlier versions of this app kept the token here
  }, []);

  // Every page starts at its top.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [location.pathname]);

  // The server stopped accepting our session (it expired, or the password was changed).
  useEffect(() => {
    const signedOut = () => {
      setUser(null);
      navigate('/login');
    };
    window.addEventListener(SIGNED_OUT, signedOut);
    return () => window.removeEventListener(SIGNED_OUT, signedOut);
  }, [navigate]);

  // The count on the navigation bar depends on the time (a check-in window opens, an offer
  // runs out), so it is worked out again every few seconds.
  const now = useNow(5000);
  // The signed-in user's bookings, tagged with whose they are so that nobody sees a count
  // left over from the account before.
  const [held, setHeld] = useState({ userId: '', bookings: [] });
  const userId = user?.userId;

  // Poll for bookings to update notifications
  useEffect(() => {
    if (!userId) return undefined;
    let current = true;
    const check = async () => {
      try {
        const res = await apiFetch('/bookings');
        if (!res.ok) return;
        const data = await res.json();
        if (current) setHeld({ userId, bookings: data.bookings || [] });
      } catch {
        /* ignore */
      }
    };
    check();
    const interval = setInterval(check, 30000);
    return () => {
      current = false;
      clearInterval(interval);
    };
  }, [userId]);

  // The bookings page reads the bookings more often and changes them; it passes on what it knows.
  const takeBookings = useCallback((bookings) => {
    if (userId) setHeld({ userId, bookings });
  }, [userId]);

  const notificationCount = useMemo(
    () => (userId && held.userId === userId ? countNotifications(held.bookings, now) : 0),
    [held, userId, now],
  );

  const handleLogin = (userData) => {
    setUser(userData);
    localStorage.setItem('user', JSON.stringify(userData));
  };

  const handleLogout = useCallback(() => {
    setUser(null);
    forgetSession();
  }, []);

  // Add what is now known about the signed-in account to what the browser remembers of it.
  const updateUser = useCallback((changes) => {
    const stored = localStorage.getItem('user');
    if (!stored) return;   // signed out in the meantime
    const updated = { ...JSON.parse(stored), ...changes };
    setUser(updated);
    localStorage.setItem('user', JSON.stringify(updated));
  }, []);

  // Whether the account's email address is confirmed, and whether this deployment asks for
  // that, comes from the server: the link may have been opened on another device, and a
  // sign-in remembered from before does not say. Asked when someone signs in or the app loads,
  // and again when a confirmation link was just used in this browser (the link may have been
  // for another account than the one signed in here, so the page does not assume).
  const [confirmations, setConfirmations] = useState(0);
  const askAgain = useCallback(() => setConfirmations((count) => count + 1), []);
  useEffect(() => {
    if (!userId) return undefined;
    let current = true;
    (async () => {
      try {
        const res = await apiFetch(`/users/${userId}`);
        if (!res.ok || !current) return;
        const data = await res.json();
        updateUser({ emailVerified: data.emailVerified, emailVerification: data.emailVerification });
      } catch {
        /* the reminder is a convenience; the server decides what an account may do */
      }
    })();
    return () => { current = false; };
  }, [userId, confirmations, updateUser]);

  // The screen by a room's door shows nothing but its check-in code.
  if (location.pathname.startsWith('/display/')) {
    return (
      <Routes>
        <Route path="/display/:id" element={<Display />} />
      </Routes>
    );
  }

  return (
    <FeedbackProvider>
      <Navbar user={user} onLogout={handleLogout} notificationCount={notificationCount} />
      {location.pathname !== '/verify-email' && <VerifyNotice key={user?.email} user={user} onConfirmed={askAgain} />}
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/spaces" element={<Spaces user={user} />} />
        <Route path="/spaces/:id" element={<SpaceDetail user={user} />} />
        <Route path="/bookings" element={<Bookings user={user} onBookings={takeBookings} />} />
        <Route path="/login" element={<Login user={user} onLogin={handleLogin} />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword onSignedOut={handleLogout} />} />
        <Route path="/verify-email" element={<VerifyEmail user={user} onConfirmed={askAgain} />} />
        <Route path="/profile" element={<Profile key={user?.userId} user={user} onLogin={handleLogin} />} />
        <Route path="/analytics" element={<Analytics user={user} />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
      <footer className="site-foot">
        <span>SpaceBook</span>
        <span>All times are the venue&apos;s own ({VENUE_TIMEZONE.replace(/_/g, ' ')})</span>
      </footer>
    </FeedbackProvider>
  );
}

function NotFound() {
  return (
    <main className="page">
      <div className="empty">
        <h1 className="empty__title display">Nothing at this address</h1>
        <p><Link className="link" to="/">Back to the board</Link></p>
      </div>
    </main>
  );
}
