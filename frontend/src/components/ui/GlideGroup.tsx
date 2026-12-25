import React, { useCallback, useEffect, useLayoutEffect, useRef } from 'react';

interface Props extends React.HTMLAttributes<HTMLDivElement> {
  /** `fill` sits behind the selected option; `underline` runs along its bottom edge. */
  variant?: 'fill' | 'underline';
}

const SELECTED = ':scope > [aria-pressed="true"], :scope > [aria-selected="true"]';
const UNDERLINE_PX = 3;

/**
 * A row of options whose selected marker glides to the new choice.
 * The marker is one full-size layer revealed through clip-path, so moving it never
 * causes layout. Selection stays in aria-pressed / aria-selected on the buttons.
 */
export const GlideGroup: React.FC<Props> = ({ variant = 'fill', className = '', children, ...rest }) => {
  const groupRef = useRef<HTMLDivElement>(null);
  const markerRef = useRef<HTMLSpanElement>(null);
  const lastClip = useRef('');

  const place = useCallback((animate: boolean) => {
    const group = groupRef.current;
    const marker = markerRef.current;
    if (!group || !marker) return;
    const selected = group.querySelector<HTMLElement>(SELECTED);
    if (!selected || selected.offsetWidth === 0) {
      marker.style.opacity = '0';
      lastClip.current = '';
      return;
    }
    // A scrolling row is wider than its box, and the marker has to cover all of it.
    const width = group.scrollWidth;
    const height = group.clientHeight;
    const top = variant === 'underline' ? height - UNDERLINE_PX : selected.offsetTop;
    const bottom = variant === 'underline' ? 0 : height - selected.offsetTop - selected.offsetHeight;
    const right = width - selected.offsetLeft - selected.offsetWidth;
    const clip = `inset(${top}px ${right}px ${bottom}px ${selected.offsetLeft}px round var(--glide-radius))`;
    if (clip === lastClip.current) return;

    marker.style.transitionDuration = animate && lastClip.current ? '' : '0s';
    marker.style.width = `${width}px`;
    marker.style.clipPath = clip;
    marker.style.opacity = '1';
    lastClip.current = clip;
  }, [variant]);

  // Runs after every render: the parent owns the selection, and labels can change width.
  useLayoutEffect(() => place(true));

  useEffect(() => {
    const group = groupRef.current;
    if (!group || typeof ResizeObserver === 'undefined') return;
    // Covers window resizes and the late swap to the web fonts. Not a choice, so no glide.
    const observer = new ResizeObserver(() => place(false));
    observer.observe(group);
    group.querySelectorAll(':scope > button').forEach((button) => observer.observe(button));
    return () => observer.disconnect();
  }, [place]);

  return (
    <div {...rest} ref={groupRef} className={`glide glide-${variant} ${className}`}>
      <span ref={markerRef} className="glide-marker" aria-hidden="true" />
      {children}
    </div>
  );
};
