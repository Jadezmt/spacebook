import { useEffect, useRef, useState } from 'react';

// Whether an element has come near the visible part of the page yet. It turns true once and
// stays true: it is for starting work (a request, say) the first time something is looked at.
export default function useInView(margin = '120px') {
  const element = useRef(null);
  // A browser that can not watch for it is told the element has been seen from the start.
  const [seen, setSeen] = useState(() => typeof IntersectionObserver === 'undefined');

  useEffect(() => {
    if (seen || !element.current) return undefined;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) setSeen(true);
    }, { rootMargin: margin });
    observer.observe(element.current);
    return () => observer.disconnect();
  }, [seen, margin]);

  return [element, seen];
}
