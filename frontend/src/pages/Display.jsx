import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { API_URL } from '../config';
import { CODE_SECONDS, codeFor, keyFromText, stepAt } from '../checkinCode';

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

  const page = {
    minHeight: '100vh', display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
    background: '#2b2118', color: '#fdf6ee', textAlign: 'center', padding: 24,
  };

  if (!code) {
    return (
      <div style={page}>
        <h1 style={{ fontSize: 28, fontWeight: 800, marginBottom: 12 }}>This display is not set up</h1>
        <p style={{ color: '#c9b8a4', maxWidth: 460 }}>
          Open the display link from the space&apos;s page (Check-in code, Set up display) on this screen.
        </p>
      </div>
    );
  }

  return (
    <div style={page}>
      <p style={{ fontSize: 22, color: '#c9b8a4', marginBottom: 8 }}>{name || 'Check in'}</p>
      <p style={{ fontSize: 18, color: '#c9b8a4', marginBottom: 28 }}>Enter this code in SpaceBook to check in</p>
      <div style={{ fontSize: 'min(22vw, 200px)', fontWeight: 800, letterSpacing: '0.08em', fontVariantNumeric: 'tabular-nums', lineHeight: 1 }}>
        {code.slice(0, 3)} {code.slice(3)}
      </div>
      <div style={{ width: 'min(70vw, 520px)', height: 8, borderRadius: 4, background: '#4a3a2c', marginTop: 36, overflow: 'hidden' }}>
        <div style={{
          width: `${(secondsLeft / CODE_SECONDS) * 100}%`, height: '100%', background: '#e8a065',
          transition: 'width 0.5s linear',
        }} />
      </div>
      <p style={{ fontSize: 14, color: '#8f7d6a', marginTop: 12 }}>New code in {secondsLeft}s</p>
    </div>
  );
}
