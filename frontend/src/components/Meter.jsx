// An allowance as a row of units: `used` are filled, the next `adding` are what the current
// choice would take, and any of those past `total` show as over the limit.
export default function Meter({ label, total, used, adding = 0, caption }) {
  const units = Array.from({ length: Math.max(total, used + adding) }, (_, index) => {
    if (index >= total) return 'over';
    if (index < used) return 'used';
    return index < used + adding ? 'adding' : 'left';
  });
  return (
    <div className="meter" role="img" aria-label={`${label}: ${caption}`}>
      <div className="meter__head" aria-hidden="true">
        <span className="label">{label}</span>
        <span className="num">{caption}</span>
      </div>
      <div className="meter__track" aria-hidden="true">
        {units.map((kind, index) => <span key={index} className={`meter__unit meter__unit--${kind}`} />)}
      </div>
    </div>
  );
}
