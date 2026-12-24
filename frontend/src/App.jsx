import { useState, useEffect, useCallback } from 'react';
import { Routes, Route, useLocation, useNavigate } from 'react-router-dom';
import { checkInDeadlineOf, startOf } from './bookingTimes';
import Navbar from './components/Navbar';
import VerifyNotice from './components/VerifyNotice';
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
import './App.css';

export default function App() {
  const [user, setUser] = useState(null);
  const [notificationCount, setNotificationCount] = useState(0);
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    // Who signed in here last. Whether that session still exists is the server's to say: the
    // first request it refuses ends it (see apiFetch).
    const stored = localStorage.getItem('user');
    if (stored) {
      setUser(JSON.parse(stored));
    }
    localStorage.removeItem('token');   // earlier versions of this app kept the token here
  }, []);

  // The server stopped accepting our session (it expired, or the password was changed).
  useEffect(() => {
    const signedOut = () => {
      setUser(null);
      navigate('/login');
    };
    window.addEventListener(SIGNED_OUT, signedOut);
    return () => window.removeEventListener(SIGNED_OUT, signedOut);
  }, [navigate]);

  const [now, setNow] = useState(() => new Date());
  
  // Timer to keep 'now' up to date every 5 seconds
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 5000);
    return () => clearInterval(timer);
  }, []);

  const [bookings, setBookings] = useState([]);

  // Poll for bookings to update notifications
  useEffect(() => {
    if (!user) {
      setBookings([]);
      return;
    }
    const check = async () => {
      try {
        const res = await apiFetch('/bookings');
        if (!res.ok) return;
        const data = await res.json();
        setBookings(data.bookings || []);
      } catch {
        /* ignore */
      }
    };
    check();
    const interval = setInterval(check, 30000);
    return () => clearInterval(interval);
  }, [user]);

  // Compute notification count dynamically based on the current 'now' state
  useEffect(() => {
    let sysCount = 0;
    let remCount = 0;

    bookings.forEach((b) => {
      if ((b.status === 'released' || b.status === 'completed') && !b.notificationRead) {
        sysCount++;
        return;
      }

      // A waitlist offer waiting to be confirmed
      if (b.status === 'offered' && new Date(b.offerExpiresAt) > now) {
        sysCount++;
        return;
      }
      
      if (b.status === 'confirmed' && !b.checkedIn) {
        const startTime = startOf(b);
        const expirationTime = checkInDeadlineOf(b);
        
        if (now > expirationTime) {
          if (!b.notificationRead) {
            sysCount++;
          }
          return;
        }

        const tenMinsFromNow = new Date(now.getTime() + 10 * 60000);
        if (startTime <= tenMinsFromNow) {
          remCount++;
        }
      }
    });
    setNotificationCount(sysCount + remCount);
  }, [bookings, now]);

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
  const userId = user?.userId;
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
    <>
      <Navbar user={user} onLogout={handleLogout} notificationCount={notificationCount} />
      {location.pathname !== '/verify-email' && <VerifyNotice key={user?.email} user={user} onConfirmed={askAgain} />}
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/spaces" element={<Spaces user={user} />} />
        <Route path="/spaces/:id" element={<SpaceDetail user={user} />} />
        <Route path="/bookings" element={<Bookings onDismiss={() => setNotificationCount((c) => Math.max(0, c - 1))} onNotificationsUpdate={setNotificationCount} />} />
        <Route path="/login" element={<Login user={user} onLogin={handleLogin} />} />
        <Route path="/forgot-password" element={<ForgotPassword />} />
        <Route path="/reset-password" element={<ResetPassword onSignedOut={handleLogout} />} />
        <Route path="/verify-email" element={<VerifyEmail user={user} onConfirmed={askAgain} />} />
        <Route path="/profile" element={<Profile user={user} onLogin={handleLogin} />} />
        <Route path="/analytics" element={<Analytics user={user} />} />
      </Routes>
    </>
  );
}
