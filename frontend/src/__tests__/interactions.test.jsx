import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import CodeBoxes from '../components/CodeBoxes';
import Meter from '../components/Meter';
import RoomPhoto from '../components/RoomPhoto';
import Timeline from '../components/Timeline';
import { cellStates } from '../slots';

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;

beforeEach(() => {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

const show = (element) => act(async () => root.render(element));

async function type(input, value) {
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
  await act(async () => {
    setValue.call(input, value);
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
}

const press = (element, key, options = {}) => act(async () => {
  element.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...options }));
});

describe('the six boxes of a check-in code', () => {
  function Boxes({ seen }) {
    const [code, setCode] = useState('');
    seen(code);
    return <CodeBoxes value={code} onChange={setCode} />;
  }
  let code;
  const boxes = () => [...container.querySelectorAll('input')];
  beforeEach(() => show(<Boxes seen={(value) => { code = value; }} />));

  it('move on to the next box with every digit', async () => {
    expect(boxes()).toHaveLength(6);
    await act(async () => boxes()[0].focus());
    await type(boxes()[0], '4');
    expect(document.activeElement).toBe(boxes()[1]);
    await type(boxes()[1], '2');
    expect(code).toBe('42');
    expect(document.activeElement).toBe(boxes()[2]);
    expect(boxes().map((box) => box.value)).toEqual(['4', '2', '', '', '', '']);
  });

  it('take a pasted code whole, and no more than six digits of it', async () => {
    await type(boxes()[0], '086 563 9');
    expect(code).toBe('086563');
    expect(document.activeElement).toBe(boxes()[5]);
  });

  it('take nothing that is not a digit', async () => {
    await type(boxes()[0], 'x');
    expect(code).toBe('');
    await type(boxes()[0], '7');
    await type(boxes()[1], '-');
    expect(code).toBe('7');
  });

  it('go back with Backspace from an empty box', async () => {
    await type(boxes()[0], '123');
    expect(document.activeElement).toBe(boxes()[3]);
    await press(boxes()[3], 'Backspace');
    expect(code).toBe('12');
    expect(document.activeElement).toBe(boxes()[2]);
  });

  it('replace one digit without losing the ones after it', async () => {
    await type(boxes()[0], '123456');
    await type(boxes()[1], '9');
    expect(code).toBe('193456');
  });
});

describe('the day to choose from', () => {
  const day = '2026-04-20';
  // 09:00 and 09:30 have passed, 11:00 is taken.
  const cells = cellStates({ date: day, booked: ['11:00'], now: { date: day, minutes: 10 * 60 + 5 } });
  let chosen;
  let onChoose;
  let onStretch;
  const cell = (index) => container.querySelector(`[data-index="${index}"]`);
  const render = () => show(
    <Timeline cells={cells} chosen={chosen} onChoose={onChoose} onStretch={onStretch} label="Half hours" />,
  );

  beforeEach(() => {
    chosen = null;
    onChoose = vi.fn();
    onStretch = vi.fn();
    return render();
  });

  it('is one button per half hour, saying what each one is', () => {
    expect(container.querySelectorAll('button')).toHaveLength(20);
    expect(cell(0).getAttribute('aria-label')).toBe('09:00 to 09:30, over');
    expect(cell(2).getAttribute('aria-label')).toBe('10:00 to 10:30, free, now');
    expect(cell(4).getAttribute('aria-label')).toBe('11:00 to 11:30, taken, the waitlist is open');
  });

  it('can not be pressed where the time has passed, and can where it is taken', async () => {
    expect(cell(0).disabled).toBe(true);
    expect(cell(4).disabled).toBe(false);
    await act(async () => cell(4).click());
    expect(onChoose).toHaveBeenCalledWith(4);
  });

  it('is one stop for the Tab key: the first cell that has not passed', () => {
    const stops = [...container.querySelectorAll('button')].filter((button) => button.tabIndex === 0);
    expect(stops).toEqual([cell(2)]);
  });

  it('walks with the arrow keys and does not walk into the past', async () => {
    await act(async () => cell(2).focus());
    await press(cell(2), 'ArrowRight');
    expect(document.activeElement).toBe(cell(3));
    await press(cell(3), 'ArrowDown');                // down is an hour
    expect(document.activeElement).toBe(cell(5));
    await press(cell(5), 'End');
    expect(document.activeElement).toBe(cell(19));
    await press(cell(19), 'Home');
    expect(document.activeElement).toBe(cell(2));
    await press(cell(2), 'ArrowLeft');
    expect(document.activeElement).toBe(cell(2));
    expect(onChoose).not.toHaveBeenCalled();          // moving is not choosing
  });

  it('marks the chosen stretch and stretches it with Shift and an arrow', async () => {
    chosen = { index: 2, count: 2 };
    await render();
    expect([2, 3, 4].map((index) => cell(index).getAttribute('aria-pressed'))).toEqual(['true', 'true', 'false']);
    await press(cell(2), 'ArrowRight', { shiftKey: true });
    expect(onStretch).toHaveBeenCalledWith(3);
    await press(cell(2), 'ArrowLeft', { shiftKey: true });
    expect(onStretch).toHaveBeenLastCalledWith(1);
  });

  it('stretches to a later cell pressed with Shift', async () => {
    chosen = { index: 5, count: 1 };
    await render();
    await act(async () => cell(7).dispatchEvent(new MouseEvent('click', { bubbles: true, shiftKey: true })));
    expect(onStretch).toHaveBeenCalledWith(3);
    expect(onChoose).not.toHaveBeenCalled();
  });

  it('shows the shape of the day while it is loading, with nothing to press', async () => {
    await show(<Timeline cells={null} chosen={null} onChoose={onChoose} onStretch={onStretch} label="Half hours" />);
    expect(container.querySelectorAll('button')).toHaveLength(0);
    expect(container.querySelectorAll('.cell--loading')).toHaveLength(20);
  });
});

describe('an allowance drawn as units', () => {
  const kinds = () => [...container.querySelectorAll('.meter__unit')].map((unit) => unit.className.replace('meter__unit meter__unit--', ''));

  it('fills what is used and marks what the choice would add', async () => {
    await show(<Meter label="Hours" total={8} used={3} adding={2} caption="2.5 of 4 h" />);
    expect(kinds()).toEqual(['used', 'used', 'used', 'adding', 'adding', 'left', 'left', 'left']);
    expect(container.querySelector('[role="img"]').getAttribute('aria-label')).toBe('Hours: 2.5 of 4 h');
  });

  it('shows what goes over the limit as over', async () => {
    await show(<Meter label="Bookings" total={3} used={3} adding={1} caption="4 of 3" />);
    expect(kinds()).toEqual(['used', 'used', 'used', 'over']);
  });
});

describe('a room\'s picture', () => {
  const failToLoad = () => act(async () => container.querySelector('img').dispatchEvent(new Event('error')));

  it('falls back from the uploaded photo to the stock one, and from that to a drawing', async () => {
    const room = { spaceId: 'gym-2', type: 'Gym Slot', name: 'Yoga Studio', photoUrl: 'https://photos.example/yoga.jpg' };
    await show(<RoomPhoto room={room} width={640} height={400} />);
    expect(container.querySelector('img').getAttribute('src')).toBe('https://photos.example/yoga.jpg');
    expect(container.querySelector('img').getAttribute('alt')).toBe('Photo of Yoga Studio');

    await failToLoad();
    expect(container.querySelector('img').getAttribute('src')).toContain('gym-yoga');   // the app's own stock picture

    await failToLoad();
    expect(container.querySelector('img')).toBeNull();           // never a broken-image icon
    expect(container.querySelector('svg[role="img"]').getAttribute('aria-label')).toContain('Yoga Studio');
  });

  it('is loaded lazily, at a stated size, unless it is the one at the top of the page', async () => {
    const room = { spaceId: 'study-a', type: 'Study Room', name: 'Sunny' };
    await show(<RoomPhoto room={room} width={640} height={400} />);
    const image = container.querySelector('img');
    expect([image.getAttribute('loading'), image.getAttribute('width'), image.getAttribute('height')]).toEqual(['lazy', '640', '400']);
    await show(<RoomPhoto room={room} width={640} height={400} eager />);
    expect(container.querySelector('img').getAttribute('loading')).toBe('eager');
  });
});
