import { useMemo, useState } from 'react';
import { photoSources } from '../roomPhotos';

// A plan-like drawing in the app's own colours, for when no photograph can be loaded.
function Drawing({ width, height, label }) {
  const columns = Math.ceil(width / 40);
  const rows = Math.ceil(height / 40);
  return (
    <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid slice" role="img" aria-label={label}>
      <rect width={width} height={height} fill="#e6e1d3" />
      <g stroke="#cfc9b9" strokeWidth="1">
        {Array.from({ length: columns }, (_, index) => (
          <line key={`c${index}`} x1={index * 40} y1="0" x2={index * 40} y2={height} />
        ))}
        {Array.from({ length: rows }, (_, index) => (
          <line key={`r${index}`} x1="0" y1={index * 40} x2={width} y2={index * 40} />
        ))}
      </g>
      {/* a door in a wall, seen from above */}
      <g fill="none" stroke="#17181a" strokeWidth="3" strokeLinecap="square">
        <path d={`M${width * 0.2} ${height * 0.7}H${width * 0.42}M${width * 0.58} ${height * 0.7}H${width * 0.8}`} />
        <path d={`M${width * 0.42} ${height * 0.7}V${height * 0.7 - width * 0.16}`} />
        <path
          d={`M${width * 0.42} ${height * 0.7 - width * 0.16}A${width * 0.16} ${width * 0.16} 0 0 1 ${width * 0.58} ${height * 0.7}`}
          strokeWidth="1.5"
          strokeDasharray="5 5"
        />
      </g>
    </svg>
  );
}

// A room's picture at a fixed shape: its uploaded photo, else the stock photograph for its
// type, else a drawing. `eager` is for the one picture at the top of a page.
export default function RoomPhoto({ room, width, height, className = '', eager = false }) {
  const sources = useMemo(() => photoSources(room), [room]);
  // How many of the sources have failed to load, per set of sources.
  const [failed, setFailed] = useState({ key: '', count: 0 });
  const key = sources.map((source) => source.src).join(' ');
  const skip = failed.key === key ? failed.count : 0;
  const source = sources[skip];

  return (
    <div className={`photo ${className}`} style={{ aspectRatio: `${width} / ${height}` }}>
      {source ? (
        <img
          key={source.src}
          src={source.src}
          alt={source.alt}
          width={width}
          height={height}
          loading={eager ? 'eager' : 'lazy'}
          decoding="async"
          onError={() => setFailed({ key, count: skip + 1 })}
        />
      ) : (
        <Drawing width={width} height={height} label={`${room?.name || 'Room'} (no photo could be loaded)`} />
      )}
    </div>
  );
}
