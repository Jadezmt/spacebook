import { useEffect, useRef } from 'react';
import { dayLabel, dayParts } from '../venueClock';

// The days that can be booked, side by side. One of them is always chosen. The strip is one
// stop for the Tab key; the arrow keys move along it.
export default function DateStrip({ days, today, value, onChange }) {
  const strip = useRef(null);

  // Keep the chosen day in sight when the strip is wider than the screen. Only the strip is
  // moved, sideways; the page stays where the reader has it.
  useEffect(() => {
    const row = strip.current;
    const day = row?.querySelector('[aria-pressed="true"]');
    if (!row || !day) return;
    const left = day.offsetLeft - row.offsetLeft;
    if (left < row.scrollLeft) row.scrollLeft = left - 8;
    else if (left + day.offsetWidth > row.scrollLeft + row.clientWidth) row.scrollLeft = left + day.offsetWidth - row.clientWidth + 8;
  }, [value]);

  const onKeyDown = (event) => {
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[event.key];
    let target = step ? days.indexOf(value) + step : -1;
    if (event.key === 'Home') target = 0;
    if (event.key === 'End') target = days.length - 1;
    if (target < 0 || target >= days.length) return;
    event.preventDefault();
    onChange(days[target]);
    strip.current?.querySelectorAll('button')[target]?.focus();
  };

  return (
    <div className="datestrip" role="group" aria-label="Day" ref={strip} onKeyDown={onKeyDown}>
      {days.map((date, index) => {
        const { weekday, day, month } = dayParts(date);
        const weekend = weekday === 'Sat' || weekday === 'Sun';
        return (
          <button
            key={date}
            type="button"
            className={`datestrip__day ${weekend ? 'datestrip__day--weekend' : ''}`}
            aria-pressed={date === value}
            aria-label={dayLabel(date, today) === 'Today' || dayLabel(date, today) === 'Tomorrow'
              ? `${dayLabel(date, today)}, ${weekday} ${day} ${month}`
              : `${weekday} ${day} ${month}`}
            tabIndex={date === value ? 0 : -1}
            onClick={() => onChange(date)}
          >
            <span className="datestrip__weekday">{date === today ? 'Today' : weekday}</span>
            <span className="datestrip__number">{day}</span>
            <span className="datestrip__month">{index === 0 || day === 1 ? month : ' '}</span>
          </button>
        );
      })}
    </div>
  );
}
