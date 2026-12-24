import { useRef, useState } from 'react';
import { SLOT_TIMES, endOf, stepFrom } from '../slots';
import Icon from './Icon';

const STATE_WORDS = { free: 'Free', taken: 'Taken', held: 'Held', mine: 'Yours', past: 'Past' };
const STATE_SPOKEN = {
  free: 'free',
  taken: 'taken, the waitlist is open',
  held: 'held for the waitlist, you can join it',
  mine: 'booked by you',
  past: 'over',
};

// The cells of the day in pairs, one pair an hour.
const hoursOf = (cells) => {
  const hours = [];
  for (let index = 0; index < cells.length; index += 2) hours.push(cells.slice(index, index + 2));
  return hours;
};

// The day to choose from: one button per half hour. `chosen` is { index, count } or null. A
// press chooses a cell; Shift with a press, or Shift with an arrow key, stretches the choice.
// The whole day is one stop for the Tab key and the arrow keys walk the cells (left and right
// by half an hour, up and down by an hour).
export default function Timeline({ cells, chosen, onChoose, onStretch, label }) {
  const grid = useRef(null);
  const [focused, setFocused] = useState(-1);

  if (!cells) {
    return (
      <div className="timeline" aria-busy="true" aria-label={label}>
        {hoursOf(SLOT_TIMES).map((pair) => (
          <div key={pair[0]} className="timeline__hour">
            <span className="timeline__label">{pair[0].slice(0, 2)}</span>
            <div className="timeline__pair">
              {pair.map((time) => <span key={time} className="cell cell--loading" />)}
            </div>
          </div>
        ))}
      </div>
    );
  }

  // Which cell Tab lands on: the one last focused, else the chosen one, else the first that
  // can still be used.
  const firstLive = cells.findIndex((cell) => cell.state !== 'past');
  const live = (index) => index >= 0 && cells[index] && cells[index].state !== 'past';
  const stop = live(focused) ? focused : live(chosen?.index ?? -1) ? chosen.index : firstLive;

  const focusCell = (index) => {
    setFocused(index);
    grid.current?.querySelector(`[data-index="${index}"]`)?.focus();
  };

  const onKeyDown = (event) => {
    const index = Number(event.target.dataset?.index);
    if (!Number.isInteger(index)) return;
    const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -2, ArrowDown: 2 }[event.key];
    if (step && event.shiftKey && chosen) {
      event.preventDefault();
      onStretch(chosen.count + Math.sign(step));
      return;
    }
    let target = index;
    if (step) target = stepFrom(cells, index, step);
    else if (event.key === 'Home') target = firstLive;
    else if (event.key === 'End') target = cells.length - 1;
    else return;
    event.preventDefault();
    if (target !== index) focusCell(target);
  };

  const onClick = (event, index) => {
    if (event.shiftKey && chosen && index > chosen.index) onStretch(index - chosen.index + 1);
    else onChoose(index);
  };

  const isChosen = (index) => chosen && index >= chosen.index && index < chosen.index + chosen.count;

  return (
    <div className="timeline" role="group" aria-label={label} ref={grid} onKeyDown={onKeyDown}>
      {hoursOf(cells).map((pair, hour) => (
        <div
          key={pair[0].time}
          className={`timeline__hour ${pair.every((cell) => cell.state === 'past') ? 'timeline__hour--over' : ''}`}
        >
          <span className="timeline__label" aria-hidden="true">{pair[0].time.slice(0, 2)}</span>
          <div className="timeline__pair">
            {pair.map((cell, half) => {
              const index = hour * 2 + half;
              return (
                <button
                  key={cell.time}
                  type="button"
                  data-index={index}
                  className={`cell cell--${cell.state} ${isChosen(index) ? 'is-chosen' : ''} ${cell.current ? 'is-now' : ''}`}
                  style={{ animationDelay: `${index * 14}ms` }}
                  disabled={cell.state === 'past'}
                  aria-pressed={Boolean(isChosen(index))}
                  aria-label={`${cell.time} to ${endOf(cell.time)}, ${STATE_SPOKEN[cell.state]}${cell.current ? ', now' : ''}`}
                  tabIndex={index === stop ? 0 : -1}
                  onFocus={() => setFocused(index)}
                  onClick={(event) => onClick(event, index)}
                >
                  <span className="cell__time">
                    <span className="cell__hour">{cell.time.slice(0, 2)}</span>:{cell.time.slice(3)}
                  </span>
                  <span className="cell__state">
                    {isChosen(index)
                      ? <><Icon name="check" size={14} /><span className="cell__word">Chosen</span></>
                      : STATE_WORDS[cell.state]}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
