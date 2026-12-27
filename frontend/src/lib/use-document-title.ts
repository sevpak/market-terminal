import { useEffect } from 'react';

const SITE_NAME = 'Terminal';

/** Sets document.title for the lifetime of the calling route, restoring the
 * previous title on unmount -- see issue #142 (every route previously
 * showed the same static tab title, including deep-linked Token/Player
 * Detail pages). Pass null/undefined while data hasn't loaded yet to keep
 * the current title rather than flashing a placeholder. */
export function useDocumentTitle(title: string | null | undefined) {
  useEffect(() => {
    if (!title) return;
    const previous = document.title;
    document.title = title === SITE_NAME ? title : `${title} · ${SITE_NAME}`;
    return () => {
      document.title = previous;
    };
  }, [title]);
}
