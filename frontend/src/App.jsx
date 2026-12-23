import { useState, useEffect } from 'react';
import { Routes, Route } from 'react-router-dom';
import Navbar from './components/Navbar';
import Home from './pages/Home';
import Spaces from './pages/Spaces';
import SpaceDetail from './pages/SpaceDetail';
import Bookings from './pages/Bookings';
import Login from './pages/Login';
import Profile from './pages/Profile';
import Analytics from './pages/Analytics';
import { API_URL } from './config';
import './App.css';

export default function App() {
  const [user, setUser] = useState(null);
  const [notificationCount, setNotificationCount] = useState(0);

  useEffect(() => {
    const stored = localStorage.getItem('user');
    if (stored) {
      setUser(JSON.parse(stored));
    }
  }, []);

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
        const res = await fetch(`${API_URL}/bookings?userId=${user.userId}`);
        const data = await res.json();
        setBookings(data.bookings || []);
      } catch (e) {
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
      
      if (b.status === 'confirmed' && !b.checkedIn) {
        const startTime = new Date(b.startTime);
        const expirationTime = new Date(startTime.getTime() + 5 * 60000);
        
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

  const handleLogout = () => {
    setUser(null);
    localStorage.removeItem('user');
    localStorage.removeItem('token');
  };

  return (
    <>
      <Navbar user={user} onLogout={handleLogout} notificationCount={notificationCount} />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/spaces" element={<Spaces user={user} />} />
        <Route path="/spaces/:id" element={<SpaceDetail user={user} />} />
        <Route path="/bookings" element={<Bookings onDismiss={() => setNotificationCount((c) => Math.max(0, c - 1))} onNotificationsUpdate={setNotificationCount} />} />
        <Route path="/login" element={<Login user={user} onLogin={handleLogin} />} />
        <Route path="/profile" element={<Profile user={user} onLogin={handleLogin} />} />
        <Route path="/analytics" element={<Analytics user={user} />} />
      </Routes>
    </>
  );
}
