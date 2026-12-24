import Icon from './Icon';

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
  return (
    <span className="stars" role="img" aria-label={`${rating} out of 5`}>
      {[1, 2, 3, 4, 5].map((position) => {
        const type = getStarType(rating, position);
        return (
          <span key={position} className={`stars__star stars__star--${type}`}>
            <Icon name="star" size={size} />
            {type === 'half' && (
              <span className="stars__half"><Icon name="star" size={size} /></span>
            )}
          </span>
        );
      })}
    </span>
  );
}
