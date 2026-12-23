import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import SpaceCard from '../components/SpaceCard';
import { API_URL } from '../config';

export default function Home() {
  const [featured, setFeatured] = useState([]);

  useEffect(() => {
    const fetchSpaces = async () => {
      try {
        const res = await fetch(`${API_URL}/spaces`);
        const data = await res.json();
        setFeatured((data.spaces || []).slice(0, 3));
      } catch (err) {
        console.error('Failed to fetch spaces:', err);
      }
    };
    fetchSpaces();
  }, []);

  return (
    <div className="page">
      {/* Hero */}
      <div style={{ textAlign: 'center', padding: '48px 0 56px' }}>
        <div style={{ fontSize: 56, marginBottom: 12 }}>🏢</div>
        <h1 className="section-title" style={{ fontSize: 40 }}>
          Find Your Perfect Space
        </h1>
        <p style={{
          color: '#3b2f2f',
          fontSize: 16,
          fontWeight: 700,
          maxWidth: 480,
          margin: '0 auto 28px',
          background: 'rgba(255,255,255,0.7)',
          padding: '8px 20px',
          borderRadius: 12,
        }}>
          Book study rooms, meeting rooms, and gym slots in seconds. No more double-bookings!
        </p>
        <div>
          <Link to="/spaces" className="btn btn-primary" style={{ padding: '14px 36px', fontSize: 16, display: 'inline-block' }}>
            Browse Spaces
          </Link>
        </div>
      </div>

      {/* Stats */}
      <div style={{
        display: 'flex', justifyContent: 'center', gap: 32, marginBottom: 48,
        flexWrap: 'wrap',
      }}>
        {[
          { num: '6+', label: 'Spaces' },
          { num: '100+', label: 'Bookings' },
          { num: '4.6', label: 'Avg Rating' },
        ].map(({ num, label }) => (
          <div key={label} style={{
            textAlign: 'center',
            background: 'rgba(255,255,255,0.75)',
            borderRadius: 16,
            padding: '16px 28px',
          }}>
            <div style={{ fontSize: 32, fontWeight: 800, color: '#d4713b' }}>{num}</div>
            <div style={{ fontSize: 13, color: '#5a4a3a', fontWeight: 600 }}>{label}</div>
          </div>
        ))}
      </div>

      {/* Featured */}
      <h2 className="section-title">Featured Spaces</h2>
      <p className="section-subtitle"><span>Our most popular picks this week</span></p>
      {featured.length > 0 ? (
        <div className="spaces-grid">
          {featured.map((s) => (
            <SpaceCard key={s.spaceId || s.id} space={s} />
          ))}
        </div>
      ) : (
        <div className="empty-state">
          <div className="emoji">🏗</div>
          <p>No spaces yet. <Link to="/spaces" style={{ color: '#d4713b', fontWeight: 700 }}>Add one!</Link></p>
        </div>
      )}

      {/* How it works */}
      <div style={{ marginTop: 64, textAlign: 'center' }}>
        <h2 className="section-title">How It Works</h2>
        <p className="section-subtitle"><span>Three simple steps to your perfect space</span></p>
        <div style={{ display: 'flex', justifyContent: 'center', gap: 32, flexWrap: 'wrap' }}>
          {[
            { icon: '🔍', title: 'Browse', desc: 'Explore available spaces with photos & details' },
            { icon: '📅', title: 'Book', desc: 'Pick a time slot and confirm instantly' },
            { icon: '✅', title: 'Check In', desc: 'One-click check-in when you arrive' },
          ].map(({ icon, title, desc }) => (
            <div key={title} className="card" style={{ padding: 28, width: 220, cursor: 'default' }}>
              <div style={{ fontSize: 36, marginBottom: 12 }}>{icon}</div>
              <h3 style={{ fontWeight: 700, marginBottom: 6 }}>{title}</h3>
              <p style={{ fontSize: 13, color: '#7a6a5a' }}>{desc}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Footer */}
      <div style={{ textAlign: 'center', marginTop: 64, padding: '24px 0', color: '#9a8a7a', fontSize: 13 }}>
        Made with ♥ by SpaceBook Team
      </div>
    </div>
  );
}
