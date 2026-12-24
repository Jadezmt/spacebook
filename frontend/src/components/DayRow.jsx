import { SLOT_TIMES } from '../slots';

const HOURS = SLOT_TIMES.filter((time) => time.endsWith(':00')).map((time) => time.slice(0, 2));

// A day in miniature: twenty cells to read at a glance. It says nothing to a screen reader;
// whatever shows it puts the same thing in words beside it. Without `cells` it draws the row
// as still loading.
export default function DayRow({ cells, board = false, hours = true }) {
  return (
    <div className={`dayrow ${board ? 'dayrow--board' : ''}`} aria-hidden="true">
      <div className="dayrow__cells">
        {cells
          ? cells.map((cell, index) => (
            <span
              key={cell.time}
              className={`dayrow__cell dayrow__cell--${cell.state} ${cell.current ? 'is-now' : ''}`}
              style={{ animationDelay: `${index * 16}ms` }}
            />
          ))
          : SLOT_TIMES.map((time) => <span key={time} className="dayrow__cell dayrow__cell--loading" />)}
      </div>
      {hours && (
        <div className="dayrow__hours">
          {HOURS.map((hour) => <span key={hour}>{hour}</span>)}
        </div>
      )}
    </div>
  );
}
