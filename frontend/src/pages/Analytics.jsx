import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';

const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

export default function Analytics({ user }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const navigate = useNavigate();

  useEffect(() => {
    // user is null while localStorage is still loading — wait
    if (!user) return;

    if (user.role !== 'admin') {
      navigate('/');
      return;
    }

    const fetchAnalytics = async () => {
      try {
        const res = await apiFetch('/analytics');
        const result = await res.json();
        if (!res.ok) throw new Error(result.error || 'Failed to fetch analytics');
        setData(result);
      } catch (err) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    };
    fetchAnalytics();
  }, [user, navigate]);

  // Still loading user from localStorage
  if (!user) {
    return <div className="page" style={{ textAlign: 'center', paddingTop: 80 }}><p>Loading...</p></div>;
  }

  if (user.role !== 'admin') {
    return (
      <div className="page" style={{ textAlign: 'center', paddingTop: 80 }}>
        <h2>Access Denied</h2>
        <p style={{ color: '#7a6a5a' }}>Only admins can view analytics.</p>
      </div>
    );
  }

  if (loading) {
    return <div className="page" style={{ textAlign: 'center', paddingTop: 80 }}><p>Loading analytics...</p></div>;
  }

  if (error) {
    return (
      <div className="page" style={{ textAlign: 'center', paddingTop: 80 }}>
        <h2>Error</h2>
        <p style={{ color: '#dc2626' }}>{error}</p>
      </div>
    );
  }

  if (!data) return null;

  const {
    global: g = {}, spaces = [], timeSlots = [], daysOfWeek = [],
    heatmap = [], dateTrends = [], userLeaderboard = [], spaceUtilization = [],
  } = data;

  return (
    <div className="page">
      <h1 className="section-title">Analytics Dashboard</h1>
      <p className="section-subtitle"><span>Admin-only booking analytics overview</span></p>

      {/* Global Stats Cards */}
      <div style={{ display: 'flex', gap: 16, marginBottom: 32, flexWrap: 'wrap' }}>
        {[
          { label: 'Total Bookings', value: g.totalBookings || 0, color: '#d4713b' },
          { label: 'Check-ins', value: g.totalCheckIns || 0, color: '#34d399' },
          { label: 'Cancellations', value: g.totalCancellations || 0, color: '#f87171' },
          { label: 'No-Shows', value: g.totalReleased || 0, color: '#fbbf24' },
          { label: 'Completed', value: g.totalCompleted || 0, color: '#60a5fa' },
          { label: 'Reviews', value: g.totalReviews || 0, color: '#a78bfa' },
          // Freed slots (cancelled or no-show) that someone on the waitlist took over
          { label: 'Recovered via Waitlist', value: g.totalOffersAccepted || 0, color: '#10b981' },
        ].map(({ label, value, color }) => (
          <div key={label} className="card" style={{
            flex: '1 1 140px',
            padding: '20px 16px',
            textAlign: 'center',
            cursor: 'default',
          }}>
            <div style={{ fontSize: 32, fontWeight: 800, color }}>{value}</div>
            <div style={{ fontSize: 13, color: '#5a4a3a', fontWeight: 600 }}>{label}</div>
          </div>
        ))}
      </div>

      {/* Space Popularity Table */}
      <h2 style={{ fontWeight: 700, fontSize: 18, marginBottom: 12, color: '#3b2f2f' }}>
        Space Popularity
      </h2>
      <div className="card" style={{ cursor: 'default', overflow: 'auto', marginBottom: 32 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13, minWidth: 700 }}>
          <thead>
            <tr style={{ borderBottom: '2px solid #e8e0d8', textAlign: 'left' }}>
              <th style={{ padding: '12px 16px', color: '#5a4a3a' }}>Space</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Bookings</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Check-in Rate</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Cancel Rate</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>No-Show Rate</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Avg Rating</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Reviews</th>
            </tr>
          </thead>
          <tbody>
            {spaces.map((s, i) => (
              <tr key={s.spaceId} style={{
                borderBottom: '1px solid #f0e8e0',
                background: i % 2 === 0 ? 'transparent' : 'rgba(212,113,59,0.03)',
              }}>
                <td style={{ padding: '10px 16px', fontWeight: 600 }}>{s.spaceName}</td>
                <td style={{ padding: '10px 8px', textAlign: 'center', fontWeight: 700 }}>{s.totalBookings}</td>
                <td style={{ padding: '10px 8px', textAlign: 'center' }}>
                  <span style={{ color: s.checkInRate >= 0.7 ? '#059669' : '#dc2626' }}>
                    {(s.checkInRate * 100).toFixed(0)}%
                  </span>
                </td>
                <td style={{ padding: '10px 8px', textAlign: 'center' }}>
                  {(s.cancellationRate * 100).toFixed(0)}%
                </td>
                <td style={{ padding: '10px 8px', textAlign: 'center' }}>
                  <span style={{ color: s.noShowRate >= 0.3 ? '#dc2626' : '#059669' }}>
                    {(s.noShowRate * 100).toFixed(0)}%
                  </span>
                </td>
                <td style={{ padding: '10px 8px', textAlign: 'center' }}>
                  {s.avgRating > 0 ? `${s.avgRating} / 5` : '-'}
                </td>
                <td style={{ padding: '10px 8px', textAlign: 'center' }}>{s.totalReviews}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {spaces.length === 0 && (
          <div style={{ padding: 24, textAlign: 'center', color: '#7a6a5a' }}>
            No booking data yet. Analytics will appear as bookings are created.
          </div>
        )}
      </div>

      {/* Time Slot Popularity */}
      <h2 style={{ fontWeight: 700, fontSize: 18, marginBottom: 12, color: '#3b2f2f' }}>
        Popular Time Slots
      </h2>
      <div className="card" style={{ padding: 24, cursor: 'default', marginBottom: 32 }}>
        {timeSlots.length === 0 ? (
          <p style={{ color: '#7a6a5a', fontSize: 13, textAlign: 'center' }}>No data yet.</p>
        ) : (() => {
          // Group by hour for a cleaner view
          const hourMap = {};
          timeSlots.forEach((t) => {
            const hour = parseInt(t.timeSlot.split(':')[0], 10);
            hourMap[hour] = (hourMap[hour] || 0) + t.totalBookings;
          });
          const hours = Object.keys(hourMap).map(Number).sort((a, b) => a - b);
          const maxBookings = Math.max(...Object.values(hourMap), 1);

          const formatHour = (h) => {
            if (h === 0) return '12 AM';
            if (h < 12) return `${h} AM`;
            if (h === 12) return '12 PM';
            return `${h - 12} PM`;
          };

          const W = 700, H = 220;
          const pad = { top: 30, bottom: 40, left: 40, right: 20 };
          const plotW = W - pad.left - pad.right;
          const plotH = H - pad.top - pad.bottom;
          const n = hours.length;

          const points = hours.map((h, i) => {
            const x = pad.left + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW);
            const y = pad.top + plotH - (hourMap[h] / maxBookings) * plotH;
            return { x, y, h, count: hourMap[h] };
          });

          const lineStr = points.map(p => `${p.x},${p.y}`).join(' ');
          const areaPath = `M ${points[0].x},${pad.top + plotH} L ${lineStr} L ${points[n - 1].x},${pad.top + plotH} Z`;

          return (
            <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }}>
              <defs>
                <linearGradient id="areaGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#d4713b" stopOpacity="0.2" />
                  <stop offset="100%" stopColor="#d4713b" stopOpacity="0.02" />
                </linearGradient>
              </defs>

              {/* Grid lines */}
              {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
                const y = pad.top + plotH - frac * plotH;
                const label = Math.round(frac * maxBookings);
                return (
                  <g key={frac}>
                    <line x1={pad.left} x2={W - pad.right} y1={y} y2={y} stroke="#e8e0d8" strokeWidth="1" />
                    <text x={pad.left - 8} y={y + 4} textAnchor="end" fill="#9a8a7a" fontSize="10">{label}</text>
                  </g>
                );
              })}

              {/* Area + Line */}
              <path d={areaPath} fill="url(#areaGrad)" />
              <polyline points={lineStr} fill="none" stroke="#d4713b" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />

              {/* Points + labels */}
              {points.map((p) => (
                <g key={p.h}>
                  <circle cx={p.x} cy={p.y} r="4" fill="#fff" stroke="#d4713b" strokeWidth="1.5" />
                  <text x={p.x} y={p.y - 10} textAnchor="middle" fill="#d4713b" fontSize="11" fontWeight="700">
                    {p.count}
                  </text>
                  <text x={p.x} y={pad.top + plotH + 18} textAnchor="middle" fill="#5a4a3a" fontSize="10" fontWeight="600">
                    {formatHour(p.h)}
                  </text>
                </g>
              ))}
            </svg>
          );
        })()}
      </div>

      {/* Day of Week Popularity */}
      <h2 style={{ fontWeight: 700, fontSize: 18, marginBottom: 12, color: '#3b2f2f' }}>
        Bookings by Day of Week
      </h2>
      <div className="card" style={{ padding: 20, cursor: 'default', marginBottom: 32 }}>
        <div style={{ display: 'flex', gap: 12, justifyContent: 'center', flexWrap: 'wrap' }}>
          {[0, 1, 2, 3, 4, 5, 6].map((dayNum) => {
            const dayData = daysOfWeek.find(d => d.dayOfWeek === dayNum);
            const count = dayData ? dayData.totalBookings : 0;
            const maxDay = Math.max(...daysOfWeek.map(d => d.totalBookings), 1);
            const heightPct = (count / maxDay) * 100;
            return (
              <div key={dayNum} style={{ textAlign: 'center', flex: '1 1 60px' }}>
                <div style={{
                  height: 120,
                  display: 'flex',
                  alignItems: 'flex-end',
                  justifyContent: 'center',
                  marginBottom: 4,
                }}>
                  <div style={{
                    width: 36,
                    height: `${Math.max(heightPct, 5)}%`,
                    background: 'linear-gradient(180deg, #d4713b, #e8a065)',
                    borderRadius: '6px 6px 0 0',
                    transition: 'height 0.3s',
                  }} />
                </div>
                <div style={{ fontSize: 11, fontWeight: 700, color: '#d4713b' }}>{count}</div>
                <div style={{ fontSize: 11, fontWeight: 600, color: '#5a4a3a' }}>{DAY_NAMES[dayNum]}</div>
              </div>
            );
          })}
        </div>
      </div>
      {/* Booking Heatmap */}
      <h2 style={{ fontWeight: 700, fontSize: 18, marginBottom: 12, color: '#3b2f2f' }}>
        Booking Heatmap
      </h2>
      <div className="card" style={{ padding: 24, cursor: 'default', marginBottom: 32 }}>
        {heatmap.length === 0 ? (
          <p style={{ color: '#7a6a5a', fontSize: 13, textAlign: 'center' }}>No data yet.</p>
        ) : (() => {
          const maxCount = Math.max(...heatmap.map(h => h.totalBookings), 1);
          const lookup = {};
          heatmap.forEach(h => { lookup[`${h.dayOfWeek}-${h.hour}`] = h.totalBookings; });
          const hours = heatmap.map(h => h.hour);
          const minHour = Math.min(...hours, 8);
          const maxHour = Math.max(...hours, 18);
          const hmHours = [];
          for (let h = minHour; h <= maxHour; h++) hmHours.push(h);
          const fmtHr = (h) => {
            if (h === 0) return '12 AM';
            if (h < 12) return `${h} AM`;
            if (h === 12) return '12 PM';
            return `${h - 12} PM`;
          };
          const getColor = (count) => {
            if (!count) return '#f5f0eb';
            const t = count / maxCount;
            return `rgb(${Math.round(245 - t * 33)}, ${Math.round(240 - t * 127)}, ${Math.round(235 - t * 176)})`;
          };
          return (
            <div style={{ overflowX: 'auto' }}>
              <div style={{ display: 'grid', gridTemplateColumns: '60px repeat(7, 1fr)', gap: 3, minWidth: 500 }}>
                <div />
                {DAY_NAMES.map(d => (
                  <div key={d} style={{ textAlign: 'center', fontSize: 12, fontWeight: 700, color: '#5a4a3a', padding: 4 }}>{d}</div>
                ))}
                {hmHours.map(hour => (
                  <React.Fragment key={hour}>
                    <div style={{ fontSize: 11, fontWeight: 600, color: '#5a4a3a', display: 'flex', alignItems: 'center', justifyContent: 'flex-end', paddingRight: 8 }}>
                      {fmtHr(hour)}
                    </div>
                    {[0, 1, 2, 3, 4, 5, 6].map(day => {
                      const count = lookup[`${day}-${hour}`] || 0;
                      return (
                        <div key={`${day}-${hour}`} title={`${DAY_NAMES[day]} ${fmtHr(hour)}: ${count} bookings`}
                          style={{
                            background: getColor(count), borderRadius: 4, height: 28,
                            display: 'flex', alignItems: 'center', justifyContent: 'center',
                            fontSize: 10, fontWeight: 600,
                            color: count > maxCount * 0.5 ? '#fff' : '#5a4a3a',
                          }}>
                          {count > 0 ? count : ''}
                        </div>
                      );
                    })}
                  </React.Fragment>
                ))}
              </div>
            </div>
          );
        })()}
      </div>

      {/* Booking Trend */}
      <h2 style={{ fontWeight: 700, fontSize: 18, marginBottom: 12, color: '#3b2f2f' }}>
        Booking Trend (Last 4 Weeks)
      </h2>
      <div className="card" style={{ padding: 24, cursor: 'default', marginBottom: 32 }}>
        {dateTrends.length === 0 ? (
          <p style={{ color: '#7a6a5a', fontSize: 13, textAlign: 'center' }}>No data yet.</p>
        ) : (() => {
          const maxB = Math.max(...dateTrends.map(d => d.totalBookings), 1);
          const W = 700, H = 240;
          const pad = { top: 30, bottom: 50, left: 40, right: 20 };
          const plotW = W - pad.left - pad.right;
          const plotH = H - pad.top - pad.bottom;
          const n = dateTrends.length;
          const pts = dateTrends.map((d, i) => ({
            x: pad.left + (n === 1 ? plotW / 2 : (i / (n - 1)) * plotW),
            y: pad.top + plotH - (d.totalBookings / maxB) * plotH,
            ...d,
          }));
          const lineStr = pts.map(p => `${p.x},${p.y}`).join(' ');
          const areaPath = `M ${pts[0].x},${pad.top + plotH} L ${lineStr} L ${pts[n - 1].x},${pad.top + plotH} Z`;
          const labelInterval = Math.max(1, Math.floor(n / 7));
          return (
            <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }}>
              <defs>
                <linearGradient id="trendGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#60a5fa" stopOpacity="0.2" />
                  <stop offset="100%" stopColor="#60a5fa" stopOpacity="0.02" />
                </linearGradient>
              </defs>
              {[0, 0.25, 0.5, 0.75, 1].map((frac) => {
                const y = pad.top + plotH - frac * plotH;
                return (
                  <g key={frac}>
                    <line x1={pad.left} x2={W - pad.right} y1={y} y2={y} stroke="#e8e0d8" strokeWidth="1" />
                    <text x={pad.left - 8} y={y + 4} textAnchor="end" fill="#9a8a7a" fontSize="11">{Math.round(frac * maxB)}</text>
                  </g>
                );
              })}
              <path d={areaPath} fill="url(#trendGrad)" />
              <polyline points={lineStr} fill="none" stroke="#60a5fa" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
              {pts.map((p, i) => (
                <g key={p.date}>
                  <circle cx={p.x} cy={p.y} r="3.5" fill="#fff" stroke="#60a5fa" strokeWidth="1.5" />
                  <text x={p.x} y={p.y - 10} textAnchor="middle" fill="#60a5fa" fontSize="11" fontWeight="700">{p.totalBookings}</text>
                  {i % labelInterval === 0 && (
                    <text x={p.x} y={pad.top + plotH + 18} textAnchor="middle" fill="#5a4a3a" fontSize="10" fontWeight="600"
                      transform={`rotate(-35, ${p.x}, ${pad.top + plotH + 18})`}>
                      {p.date.slice(5)}
                    </text>
                  )}
                </g>
              ))}
            </svg>
          );
        })()}
      </div>

      {/* User Leaderboard */}
      <h2 style={{ fontWeight: 700, fontSize: 18, marginBottom: 12, color: '#3b2f2f' }}>
        Top Bookers
      </h2>
      <div className="card" style={{ cursor: 'default', overflow: 'auto', marginBottom: 32 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
          <thead>
            <tr style={{ borderBottom: '2px solid #e8e0d8', textAlign: 'left' }}>
              <th style={{ padding: '12px 16px', color: '#5a4a3a', width: 40 }}>#</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a' }}>User</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Bookings</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Check-in Rate</th>
              <th style={{ padding: '12px 8px', color: '#5a4a3a', textAlign: 'center' }}>Reviews</th>
            </tr>
          </thead>
          <tbody>
            {userLeaderboard.map((u, i) => (
              <tr key={u.userId} style={{
                borderBottom: '1px solid #f0e8e0',
                background: i % 2 === 0 ? 'transparent' : 'rgba(212,113,59,0.03)',
              }}>
                <td style={{ padding: '10px 16px', fontWeight: 700, color: i < 3 ? '#d4713b' : '#5a4a3a' }}>{i + 1}</td>
                <td style={{ padding: '10px 8px', fontWeight: 600 }}>{u.userName}</td>
                <td style={{ padding: '10px 8px', textAlign: 'center', fontWeight: 700 }}>{u.totalBookings}</td>
                <td style={{ padding: '10px 8px', textAlign: 'center' }}>
                  <span style={{ color: (u.checkInRate || 0) >= 0.7 ? '#059669' : '#dc2626' }}>
                    {((u.checkInRate || 0) * 100).toFixed(0)}%
                  </span>
                </td>
                <td style={{ padding: '10px 8px', textAlign: 'center' }}>{u.totalReviews}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {userLeaderboard.length === 0 && (
          <div style={{ padding: 24, textAlign: 'center', color: '#7a6a5a' }}>No booking data yet.</div>
        )}
      </div>

      {/* Space Utilization */}
      <h2 style={{ fontWeight: 700, fontSize: 18, marginBottom: 12, color: '#3b2f2f' }}>
        Space Utilization (Overall)
      </h2>
      <div className="card" style={{ padding: 24, cursor: 'default', marginBottom: 32 }}>
        {spaceUtilization.length === 0 ? (
          <p style={{ color: '#7a6a5a', fontSize: 13, textAlign: 'center' }}>No data yet.</p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            {spaceUtilization.map(s => {
              const pct = Math.round(s.utilization * 100);
              const barColor = pct >= 80 ? '#f87171' : pct >= 50 ? '#fbbf24' : '#34d399';
              return (
                <div key={s.spaceId}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                    <span style={{ fontSize: 13, fontWeight: 600, color: '#3b2f2f', whiteSpace: 'nowrap' }}>
                      {s.spaceName}
                    </span>
                    <span style={{ fontSize: 13, fontWeight: 700, color: barColor, whiteSpace: 'nowrap' }}>
                      {pct}% ({s.totalBookings}/{s.totalDays * 20} slots)
                    </span>
                  </div>
                  <div style={{ height: 10, background: '#f0e8e0', borderRadius: 5, overflow: 'hidden' }}>
                    <div style={{
                      width: `${Math.min(pct, 100)}%`, height: '100%',
                      background: `linear-gradient(90deg, ${barColor}, ${barColor}dd)`,
                      borderRadius: 5, transition: 'width 0.5s ease',
                    }} />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
