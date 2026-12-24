import { useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { whenText } from '../bookingLists';
import { checkInStatus, offerStatus } from '../countdown';
import CodeBoxes from './CodeBoxes';
import Icon from './Icon';
import RoomPhoto from './RoomPhoto';

function Frame({ booking, room, today, tone, children }) {
  const when = whenText(booking, today);
  // A booking of a room that has since been deleted still knows the room's name and type.
  const shown = room || { spaceId: booking.spaceId, name: booking.spaceName, type: booking.spaceType };
  return (
    <article className={`ticket ticket--${tone}`}>
      <RoomPhoto room={shown} width={220} height={220} className="ticket__photo" />
      <div className="ticket__main">
        <p className="label">{booking.spaceType || shown.type || 'Room'}</p>
        <h3 className="ticket__room display">
          {room
            ? <Link to={`/spaces/${booking.spaceId}`}>{booking.spaceName || room.name}</Link>
            : booking.spaceName || 'A room that is gone'}
        </h3>
        <p className="ticket__when">
          <span className="ticket__day">{when.day}</span>
          <span className="num">{when.span}</span>
        </p>
      </div>
      <div className="ticket__stub">{children}</div>
    </article>
  );
}

// A booking that is coming up or under way. `now` ticks every second while the page is open.
// `checkIn(booking, code)` resolves to '' on success, or to what to show under the code boxes.
export function BookingTicket({ booking, room, now, today, reviewed, justCheckedIn, onCheckIn, onCancel, onReview }) {
  const status = checkInStatus(booking, now);
  const [code, setCode] = useState('');
  const [codeAsked, setCodeAsked] = useState(false);
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const form = useRef(null);
  const wantsCode = codeAsked || Boolean(room?.presence?.required);

  const typeCode = (digits) => {
    setCode(digits);
    setProblem('');
  };

  const checkIn = async (event) => {
    event?.preventDefault();
    setBusy(true);
    const result = await onCheckIn(booking, wantsCode ? code : '');
    setBusy(false);
    if (result?.needsCode) {
      // This room asks for proof of presence: the code on the screen by its door.
      setCodeAsked(true);
      setProblem('');
    } else if (result?.wrongCode) {
      setCode('');
      setProblem(result.wrongCode);
      form.current?.querySelector('input')?.focus();   // ready for another try
    } else {
      setProblem('');
    }
  };

  if (status.phase === 'done') {
    return (
      <Frame booking={booking} room={room} today={today} tone="done">
        <span className={`stamp ticket__stamp ${justCheckedIn ? '' : 'stamp--still'}`}>Checked in</span>
        <p className="quiet">The room is yours until <span className="num">{(booking.endTime || '').slice(11, 16)}</span>.</p>
        {reviewed
          ? <p className="mark">Reviewed</p>
          : <button type="button" className="btn btn--small" onClick={() => onReview(booking)}>Write a review</button>}
      </Frame>
    );
  }

  const open = status.phase === 'open';
  return (
    <Frame booking={booking} room={room} today={today} tone={open ? 'open' : 'before'}>
      <div className="ticket__count" role="timer" aria-label={status.text}>
        <p className="label">{open ? 'Check in within' : 'Check-in opens in'}</p>
        <p className="ticket__clock num">{status.clock}</p>
        {open && (
          <div className="drain" aria-hidden="true">
            <div className="drain__left" style={{ width: `${status.fraction * 100}%` }} />
          </div>
        )}
      </div>
      {open ? (
        <form className="ticket__checkin" onSubmit={checkIn} ref={form}>
          {wantsCode && (
            <>
              <p className="ticket__hint"><Icon name="key" size={16} /> Type the code on the screen by the door.</p>
              <CodeBoxes value={code} onChange={typeCode} disabled={busy} autoFocus={codeAsked} label={`Check-in code for ${booking.spaceName}`} />
              {problem && <p className="form__error" role="alert">{problem}</p>}
            </>
          )}
          <div className="actions">
            <button type="submit" className="btn btn--go" disabled={busy || (wantsCode && code.length !== 6)}>
              <Icon name="check" /> {busy ? 'Checking in…' : 'Check in'}
            </button>
            <button type="button" className="btn" onClick={() => onCancel(booking)}>Cancel</button>
          </div>
        </form>
      ) : (
        <div className="actions">
          <button type="button" className="btn btn--small" onClick={() => onCancel(booking)}>Cancel booking</button>
        </div>
      )}
    </Frame>
  );
}

// A freed slot being held for the user until the countdown ends.
export function OfferTicket({ booking, room, now, today, onConfirm, onDecline }) {
  const status = offerStatus(booking, now);
  return (
    <Frame booking={booking} room={room} today={today} tone="offer">
      <div className="ticket__count" role="timer" aria-label={status.text}>
        <p className="label">Held for you for</p>
        <p className="ticket__clock num">{status.clock}</p>
        <div className="drain drain--held" aria-hidden="true">
          <div className="drain__left" style={{ width: `${status.fraction * 100}%` }} />
        </div>
      </div>
      <div className="actions">
        <button type="button" className="btn btn--go" onClick={() => onConfirm(booking)}>Take it</button>
        <button type="button" className="btn" onClick={() => onDecline(booking)}>Decline</button>
      </div>
    </Frame>
  );
}
