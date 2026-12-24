import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { API_URL } from '../config';
import { CODE_SECONDS, codeFor, keyFromText, stepAt } from '../checkinCode';
import '../styles/display.css';

// The screen by a room's door. It is set up once by opening /display/<spaceId>#<key> (the link
// the space's owner gets); after that it computes the code from the key and the clock and needs
// no connection. The key is kept in this browser and taken out of the address bar.
export default function Display() {
  const { id } = useParams();
  const storageKey = `display-key:${id}`;
  const [keyText] = useState(() => {
    const fromLink = window.location.hash.slice(1);
    if (fromLink) {
      localStorage.setItem(storageKey, fromLink);
      window.history.replaceState(null, '', window.location.pathname);
    }
    return fromLink || localStorage.getItem(storageKey) || '';
  });
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [secondsLeft, setSecondsLeft] = useState(CODE_SECONDS);

  useEffect(() => {
    fetch(`${API_URL}/spaces/${id}`)
      .then((res) => (res.ok ? res.json() : {}))
      .then((space) => setName(space.name || ''))
      .catch(() => {});
  }, [id]);

  useEffect(() => {
    if (!keyText) return undefined;
    let key;
    try {
      key = keyFromText(keyText);
    } catch {
      return undefined;
    }
    let shownStep = -1;
    const tick = async () => {
      const now = Date.now();
      const step = stepAt(now);
      setSecondsLeft(CODE_SECONDS - (Math.floor(now / 1000) % CODE_SECONDS));
      if (step !== shownStep) {
        shownStep = step;
        setCode(await codeFor(key, step));
      }
    };
    tick();
    const timer = setInterval(tick, 500);
    return () => clearInterval(timer);
  }, [keyText]);

  if (!code) {
    return (
      <main className="doorsign doorsign--off">
        <p className="doorsign__brand display">SpaceBook</p>
        <h1 className="doorsign__room display">This display is not set up</h1>
        <p className="doorsign__how">
          Open the display link from the room&apos;s page (Check-in code, Set up display) on this screen.
        </p>
      </main>
    );
  }

  return (
    <main className="doorsign">
      <header className="doorsign__head">
        <p className="doorsign__label">Room</p>
        <h1 className="doorsign__room display">{name || 'Check in'}</h1>
      </header>
      <section className="doorsign__code" aria-label={`Check-in code ${code.split('').join(' ')}`}>
        <p className="doorsign__label">Check-in code</p>
        {/* Each new code turns its tiles over. */}
        <div className="doorsign__digits" key={code} aria-hidden="true">
          {code.split('').map((digit, index) => (
            <span key={index} className="doorsign__digit num" style={{ animationDelay: `${index * 45}ms` }}>{digit}</span>
          ))}
        </div>
        <div className="doorsign__drain" aria-hidden="true">
          <div className="doorsign__left" style={{ width: `${(secondsLeft / CODE_SECONDS) * 100}%` }} />
        </div>
        <p className="doorsign__next">New code in <span className="num">{secondsLeft}</span> s</p>
      </section>
      <footer className="doorsign__foot">
        <span className="display">SpaceBook</span>
        <span>Type this code under My bookings to check in</span>
      </footer>
    </main>
  );
}
