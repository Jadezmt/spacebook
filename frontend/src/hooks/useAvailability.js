import { useCallback, useEffect, useState } from 'react';
import { apiFetch } from '../api';

const REFRESH_MS = 30000;

// The taken and held slots of one room on one day, kept fresh: asked for when `enabled` turns
// true, every half minute after that, and whenever the window gets the focus back. `data` is
// null until the first answer; `refresh()` asks again at once.
export default function useAvailability(spaceId, date, enabled = true) {
  const [answer, setAnswer] = useState({ key: '', data: null });
  const [round, setRound] = useState(0);
  const key = `${spaceId}|${date}`;

  useEffect(() => {
    if (!enabled || !spaceId || !date) return undefined;
    let current = true;
    const load = async () => {
      try {
        const res = await apiFetch(`/spaces/${spaceId}/availability?date=${date}`);
        if (!res.ok) return;
        const data = await res.json();
        if (current) setAnswer({ key: `${spaceId}|${date}`, data: { booked: data.booked || [], held: data.held || [] } });
      } catch {
        /* keep showing the last answer; the next round asks again */
      }
    };
    load();
    // A tab nobody is looking at does not keep asking; it catches up when it is looked at again.
    const timer = setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
    window.addEventListener('focus', load);
    return () => {
      current = false;
      clearInterval(timer);
      window.removeEventListener('focus', load);
    };
  }, [enabled, spaceId, date, round]);

  const refresh = useCallback(() => setRound((count) => count + 1), []);

  // An answer for another room or day is not this one's.
  return { data: answer.key === key ? answer.data : null, refresh };
}
