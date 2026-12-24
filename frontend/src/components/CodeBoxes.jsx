import { useRef } from 'react';

const LENGTH = 6;

// The six digits of a check-in code, one box each. Typing moves on to the next box, Backspace
// goes back, and a pasted code fills them all. `value` is the digits typed so far.
export default function CodeBoxes({ value, onChange, disabled = false, autoFocus = false, label = 'Check-in code' }) {
  const boxes = useRef([]);
  const digits = Array.from({ length: LENGTH }, (_, index) => value[index] || '');

  const focusBox = (index) => boxes.current[Math.max(0, Math.min(LENGTH - 1, index))]?.focus();

  const onInput = (index, text) => {
    const typed = text.replace(/\D/g, '');
    if (!typed) {
      onChange(value.slice(0, index));
      return;
    }
    // One digit replaces the one in this box; several (a pasted code) run on from here.
    const next = typed.length === 1
      ? (value.slice(0, index) + typed + value.slice(index + 1)).slice(0, LENGTH)
      : (value.slice(0, index) + typed).slice(0, LENGTH);
    onChange(next);
    focusBox(typed.length === 1 ? index + 1 : next.length);
  };

  const onKeyDown = (index, event) => {
    if (event.key === 'Backspace' && !digits[index] && index > 0) {
      event.preventDefault();
      onChange(value.slice(0, index - 1));
      focusBox(index - 1);
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      focusBox(index - 1);
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      focusBox(Math.min(index + 1, value.length));
    }
  };

  return (
    <div className="codeboxes" role="group" aria-label={label}>
      {digits.map((digit, index) => (
        <input
          key={index}
          ref={(element) => { boxes.current[index] = element; }}
          className="codeboxes__box"
          value={digit}
          inputMode="numeric"
          pattern="[0-9]*"
          autoComplete={index === 0 ? 'one-time-code' : 'off'}
          maxLength={LENGTH}
          disabled={disabled}
          autoFocus={autoFocus && index === 0}
          aria-label={`Digit ${index + 1} of ${LENGTH}`}
          onChange={(event) => onInput(index, event.target.value)}
          onKeyDown={(event) => onKeyDown(index, event)}
          onFocus={(event) => event.target.select()}
        />
      ))}
    </div>
  );
}
