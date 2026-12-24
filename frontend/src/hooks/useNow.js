import { useEffect, useState } from 'react';

// The current moment, refreshed every `everyMs`. Components that show a clock or a countdown
// render from this instead of each keeping a timer.
export default function useNow(everyMs = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), everyMs);
    return () => clearInterval(timer);
  }, [everyMs]);
  return now;
}
