import { Fragment, useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { apiFetch } from '../api';
import { hourTotals, linePoints, percent, weekdayTotals } from '../chartMath';
import Skeleton from '../components/Skeleton';
import '../styles/analytics.css';

const DAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const pad = (n) => String(n).padStart(2, '0');

const BAR_ROOM = 150;   // the height in pixels of the tallest bar

// Upright bars, one per entry of `items` ({ label, count }), each with its count on top.
function Bars({ items, label }) {
  const top = Math.max(...items.map((item) => item.count), 1);
  return (
    <div className="bars" role="img" aria-label={`${label}: ${items.map((item) => `${item.label} ${item.count}`).join(', ')}`}>
      {items.map((item) => (
        <div key={item.label} className="bars__col" aria-hidden="true">
          <span className="bars__count num">{item.count}</span>
          <span className="bars__bar" style={{ height: item.count ? Math.max(Math.round((item.count / top) * BAR_ROOM), 3) : 0 }} />
          <span className="bars__label num">{item.label}</span>
        </div>
      ))}
    </div>
  );
}

// Bookings per day as a line, with the count over each point.
function Trend({ days }) {
  const W = 720;
  const H = 240;
  const box = { top: 28, bottom: 40, left: 36, right: 16 };
  const plotW = W - box.left - box.right;
  const plotH = H - box.top - box.bottom;
  const top = Math.max(...days.map((day) => day.totalBookings), 1);
  const points = linePoints(days.map((day) => day.totalBookings), plotW, plotH)
    .map((point, index) => ({ ...point, x: point.x + box.left, y: point.y + box.top, date: days[index].date }));
  const every = Math.max(1, Math.ceil(days.length / 8));
  return (
    <svg
      className="trend"
      viewBox={`0 0 ${W} ${H}`}
      role="img"
      aria-label={`Bookings per day: ${days.map((day) => `${day.date} ${day.totalBookings}`).join(', ')}`}
    >
      {[0, 0.5, 1].map((part) => {
        const y = box.top + plotH - part * plotH;
        return (
          <g key={part}>
            <line className="trend__grid" x1={box.left} x2={W - box.right} y1={y} y2={y} />
            <text className="trend__axis" x={box.left - 8} y={y + 4} textAnchor="end">{Math.round(part * top)}</text>
          </g>
        );
      })}
      <polyline className="trend__line" points={points.map((point) => `${point.x},${point.y}`).join(' ')} />
      {points.map((point, index) => (
        <g key={point.date}>
          <circle className="trend__dot" cx={point.x} cy={point.y} r="4" />
          {(index % every === 0 || index === points.length - 1) && (
            <>
              <text className="trend__value" x={point.x} y={point.y - 10} textAnchor="middle">{point.value}</text>
              <text className="trend__axis" x={point.x} y={H - 14} textAnchor="middle">{point.date.slice(5)}</text>
            </>
          )}
        </g>
      ))}
    </svg>
  );
}

// Bookings by weekday and hour: the darker the cell, the more bookings.
function Heatmap({ cells }) {
  const top = Math.max(...cells.map((cell) => cell.totalBookings), 1);
  const lookup = {};
  cells.forEach((cell) => { lookup[`${cell.dayOfWeek}-${cell.hour}`] = cell.totalBookings; });
  const seen = cells.map((cell) => cell.hour);
  const hours = [];
  for (let hour = Math.min(...seen, 9); hour <= Math.max(...seen, 18); hour += 1) hours.push(hour);
  return (
    <div className="heat">
      <div className="heat__grid" role="table" aria-label="Bookings by weekday and hour">
        <div role="row" className="heat__row">
          <span role="columnheader" aria-label="Hour" />
          {DAY_NAMES.map((name) => <span key={name} role="columnheader" className="heat__day">{name}</span>)}
        </div>
        {hours.map((hour) => (
          <div key={hour} role="row" className="heat__row">
            <span role="rowheader" className="heat__hour num">{pad(hour)}</span>
            {DAY_NAMES.map((name, day) => {
              const count = lookup[`${day}-${hour}`] || 0;
              const share = count / top;
              return (
                <span
                  key={name}
                  role="cell"
                  className={`heat__cell num ${share > 0.55 ? 'heat__cell--dark' : ''}`}
                  style={count ? { background: `color-mix(in srgb, var(--accent) ${Math.round(18 + share * 82)}%, var(--sheet))` } : undefined}
                  title={`${name} ${pad(hour)}:00, ${count} ${count === 1 ? 'booking' : 'bookings'}`}
                >
                  {count || ''}
                </span>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Analytics({ user }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const navigate = useNavigate();

  useEffect(() => {
    // Nobody is signed in (yet): there is nothing to ask for.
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

  if (!user || user.role !== 'admin') {
    return (
      <main className="page">
        <div className="page-head"><h1 className="page-title display">Analytics</h1></div>
        <div className="empty">
          <h2 className="empty__title display">Admins only</h2>
          <p>{user ? 'This account is not an admin.' : <Link className="btn btn--solid" to="/login">Sign in</Link>}</p>
        </div>
      </main>
    );
  }

  if (loading) {
    return (
      <main className="page" aria-busy="true">
        <div className="page-head"><h1 className="page-title display">Analytics</h1></div>
        <div className="figures">
          {[0, 1, 2, 3].map((index) => <div key={index} className="figure"><Skeleton width="50%" height={40} /><Skeleton width="80%" height={12} /></div>)}
        </div>
        <Skeleton width="100%" height={220} />
      </main>
    );
  }

  if (error) {
    return (
      <main className="page">
        <div className="page-head"><h1 className="page-title display">Analytics</h1></div>
        <div className="empty">
          <h2 className="empty__title display">The numbers could not be loaded</h2>
          <p className="form__error">{error}</p>
        </div>
      </main>
    );
  }

  if (!data) return null;

  const {
    global: g = {}, spaces = [], timeSlots = [], daysOfWeek = [],
    heatmap = [], dateTrends = [], userLeaderboard = [], spaceUtilization = [],
  } = data;

  const figures = [
    { label: 'Bookings', value: g.totalBookings || 0 },
    { label: 'Check-ins', value: g.totalCheckIns || 0, tone: 'free' },
    { label: 'Completed', value: g.totalCompleted || 0 },
    { label: 'Cancellations', value: g.totalCancellations || 0 },
    { label: 'No-shows', value: g.totalReleased || 0, tone: 'taken' },
    // Freed slots (cancelled or no-show) that someone on the waitlist took over
    { label: 'Recovered via waitlist', value: g.totalOffersAccepted || 0, tone: 'held' },
    { label: 'Reviews', value: g.totalReviews || 0 },
  ];
  const hours = hourTotals(timeSlots).map((entry) => ({ label: pad(entry.hour), count: entry.count }));
  const weekdays = weekdayTotals(daysOfWeek).map((entry) => ({ label: DAY_NAMES[entry.day], count: entry.count }));

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title display">Analytics</h1>
          <p className="page-note">Everything booked so far, counted as it happens. Admins only.</p>
        </div>
      </div>

      <dl className="figures">
        {figures.map((figure) => (
          <div key={figure.label} className="figure">
            <dd className="figure__value num">{figure.value}</dd>
            <dt className={`figure__label ${figure.tone ? `lamp lamp--${figure.tone}` : ''}`}>{figure.label}</dt>
          </div>
        ))}
      </dl>

      <section className="section" aria-labelledby="popularity-title">
        <div className="section-head"><h2 className="section-title display" id="popularity-title">Rooms</h2></div>
        {spaces.length === 0 ? (
          <p className="quiet">No booking data yet. Numbers appear as bookings are made.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Room</th>
                  <th scope="col" className="table__n">Bookings</th>
                  <th scope="col" className="table__n">Checked in</th>
                  <th scope="col" className="table__n">Cancelled</th>
                  <th scope="col" className="table__n">No-show</th>
                  <th scope="col" className="table__n">Rating</th>
                  <th scope="col" className="table__n">Reviews</th>
                </tr>
              </thead>
              <tbody>
                {spaces.map((s) => (
                  <tr key={s.spaceId}>
                    <th scope="row">{s.spaceName}</th>
                    <td className="table__n num">{s.totalBookings}</td>
                    <td className={`table__n num ${s.checkInRate >= 0.7 ? 'is-good' : 'is-bad'}`}>{percent(s.checkInRate)}</td>
                    <td className="table__n num">{percent(s.cancellationRate)}</td>
                    <td className={`table__n num ${s.noShowRate >= 0.3 ? 'is-bad' : ''}`}>{percent(s.noShowRate)}</td>
                    <td className="table__n num">{s.avgRating > 0 ? `${s.avgRating} / 5` : '–'}</td>
                    <td className="table__n num">{s.totalReviews}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <div className="charts">
        <section className="section" aria-labelledby="hours-title">
          <div className="section-head">
            <h2 className="section-title display" id="hours-title">By hour of the day</h2>
            <span className="quiet">Bookings starting in each hour</span>
          </div>
          {hours.length === 0 ? <p className="quiet">No data yet.</p> : <Bars items={hours} label="Bookings by hour" />}
        </section>

        <section className="section" aria-labelledby="weekdays-title">
          <div className="section-head"><h2 className="section-title display" id="weekdays-title">By weekday</h2></div>
          <Bars items={weekdays} label="Bookings by weekday" />
        </section>
      </div>

      <section className="section" aria-labelledby="heat-title">
        <div className="section-head">
          <h2 className="section-title display" id="heat-title">Busiest hours</h2>
          <span className="quiet">Darker means more bookings</span>
        </div>
        {heatmap.length === 0 ? <p className="quiet">No data yet.</p> : <Heatmap cells={heatmap} />}
      </section>

      <section className="section" aria-labelledby="trend-title">
        <div className="section-head">
          <h2 className="section-title display" id="trend-title">Last four weeks</h2>
          <span className="quiet">Bookings per day</span>
        </div>
        {dateTrends.length === 0 ? <p className="quiet">No data yet.</p> : <Trend days={dateTrends} />}
      </section>

      <section className="section" aria-labelledby="bookers-title">
        <div className="section-head"><h2 className="section-title display" id="bookers-title">Who books most</h2></div>
        {userLeaderboard.length === 0 ? (
          <p className="quiet">No booking data yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col" className="table__rank">#</th>
                  <th scope="col">Person</th>
                  <th scope="col" className="table__n">Bookings</th>
                  <th scope="col" className="table__n">Checked in</th>
                  <th scope="col" className="table__n">Reviews</th>
                </tr>
              </thead>
              <tbody>
                {userLeaderboard.map((u, i) => (
                  <tr key={u.userId}>
                    <td className="table__rank num">{i + 1}</td>
                    <th scope="row">{u.userName}</th>
                    <td className="table__n num">{u.totalBookings}</td>
                    <td className={`table__n num ${(u.checkInRate || 0) >= 0.7 ? 'is-good' : 'is-bad'}`}>{percent(u.checkInRate)}</td>
                    <td className="table__n num">{u.totalReviews}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section className="section" aria-labelledby="use-title">
        <div className="section-head">
          <h2 className="section-title display" id="use-title">How full each room is</h2>
          <span className="quiet">Booked slots out of the 20 a day has</span>
        </div>
        {spaceUtilization.length === 0 ? (
          <p className="quiet">No data yet.</p>
        ) : (
          <dl className="usage">
            {spaceUtilization.map((s) => {
              const share = Math.round(s.utilization * 100);
              return (
                <Fragment key={s.spaceId}>
                  <dt>{s.spaceName}</dt>
                  <dd>
                    <span className="usage__track"><span className="usage__bar" style={{ width: `${Math.min(share, 100)}%` }} /></span>
                    <span className="num">{share}%</span>
                    <span className="num quiet">{s.totalBookings}/{s.totalDays * 20}</span>
                  </dd>
                </Fragment>
              );
            })}
          </dl>
        )}
      </section>
    </main>
  );
}
