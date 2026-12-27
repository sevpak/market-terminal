import { useEffect, useRef, useState } from 'react';

/** Enable below-fold work once it is close to the viewport; stays enabled after the first entry. */
export function useNearViewport<T extends HTMLElement>(rootMargin = '300px') {
  const ref = useRef<T>(null);
  const [nearViewport, setNearViewport] = useState(false);

  useEffect(() => {
    if (nearViewport || !ref.current) return;
    if (!('IntersectionObserver' in window)) {
      setNearViewport(true);
      return;
    }

    const observer = new IntersectionObserver(([entry]) => {
      if (entry?.isIntersecting) {
        setNearViewport(true);
        observer.disconnect();
      }
    }, { rootMargin });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [nearViewport, rootMargin]);

  return [ref, nearViewport] as const;
}
