// Star display rules (based on Google Maps convention):
// x.0 - x.2 → round down (full stars only)
// x.3 - x.7 → half star
// x.8 - x.0 → round up (full stars only)
function getStarType(rating, position) {
  const full = Math.floor(rating);
  const decimal = Math.round((rating - full) * 10) / 10;

  if (position <= full) return 'full';
  if (position === full + 1 && decimal >= 0.3 && decimal <= 0.7) return 'half';
  if (position === full + 1 && decimal > 0.7) return 'full';
  return 'empty';
}

export default function StarRating({ rating, size = 14 }) {
  const stars = [];
  for (let i = 1; i <= 5; i++) {
    const type = getStarType(rating, i);
    if (type === 'full') {
      stars.push(
        <span key={i} style={{ color: '#d4713b', fontSize: size }}>★</span>
      );
    } else if (type === 'half') {
      stars.push(
        <span key={i} style={{ position: 'relative', display: 'inline-block', fontSize: size }}>
          <span style={{ color: '#ddd' }}>★</span>
          <span style={{ position: 'absolute', left: 0, top: 0, width: '50%', overflow: 'hidden', color: '#d4713b' }}>★</span>
        </span>
      );
    } else {
      stars.push(
        <span key={i} style={{ color: '#ddd', fontSize: size }}>★</span>
      );
    }
  }
  return <span>{stars}</span>;
}
