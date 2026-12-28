import { useEffect, useLayoutEffect, useRef, useState } from 'react';

/** What a visitor without a session sees. Any other hash is an anchor on the home page. */
export type PublicPage = 'home' | 'signin' | 'register';

const readPage = (): PublicPage => {
  const hash = window.location.hash.slice(1);
  return hash === 'signin' || hash === 'register' ? hash : 'home';
};

/**
 * Keeps the signed-out page in the URL hash, so links, refresh and the Back button work without a
 * router. Signing in clears the hash; a session that ends lands on sign-in, not on the home page.
 */
export const usePublicPage = (isSignedIn: boolean): PublicPage => {
  const [page, setPage] = useState<PublicPage>(readPage);
  const wasSignedIn = useRef(isSignedIn);

  useEffect(() => {
    const handleHashChange = () => setPage(readPage());
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  // Layout effect: the swap happens before paint, so the home page never flashes on sign-out.
  useLayoutEffect(() => {
    if (isSignedIn === wasSignedIn.current) return;
    wasSignedIn.current = isSignedIn;
    const { pathname, search } = window.location;
    window.history.replaceState(null, '', isSignedIn ? pathname + search : '#signin');
    setPage(readPage());
  }, [isSignedIn]);

  return page;
};
