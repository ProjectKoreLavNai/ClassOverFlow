import { useLayoutEffect, type RefObject } from 'react';

/**
 * Marks every [data-reveal] inside `root` with .is-in once, as it scrolls into view.
 * The hidden state exists only under [data-motion], which is set here, so without this
 * hook (or without IntersectionObserver) everything is simply visible.
 */
export const useReveal = (root: RefObject<HTMLElement | null>): void => {
  useLayoutEffect(() => {
    const element = root.current;
    if (!element || !('IntersectionObserver' in window)) return;

    element.dataset.motion = '';
    const targets = [...element.querySelectorAll('[data-reveal]')];
    let revealed = 0;
    const observer = new IntersectionObserver(
      (entries) => {
        // Everything before the furthest visible element counts as seen too: a jump to an
        // anchor passes over sections without the observer ever reporting them.
        const furthest = Math.max(
          ...entries.map((entry) => (entry.isIntersecting ? targets.indexOf(entry.target) : -1))
        );
        for (; revealed <= furthest; revealed += 1) {
          targets[revealed].classList.add('is-in');
          observer.unobserve(targets[revealed]);
        }
      },
      { rootMargin: '0px 0px -8% 0px' }
    );
    targets.forEach((target) => observer.observe(target));

    return () => {
      observer.disconnect();
      delete element.dataset.motion;
    };
  }, [root]);
};
