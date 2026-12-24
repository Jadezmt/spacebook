// A grey block in the shape of what is loading. `lines` draws that many lines of text instead.
export default function Skeleton({ width, height, lines, className = '' }) {
  if (lines) {
    return (
      <span aria-hidden="true">
        {Array.from({ length: lines }, (_, index) => (
          <span
            key={index}
            className={`skeleton skeleton--text ${className}`}
            style={{ width: index === lines - 1 ? '60%' : '100%' }}
          />
        ))}
      </span>
    );
  }
  return <span aria-hidden="true" className={`skeleton ${className}`} style={{ width, height }} />;
}
