import React, { useRef } from 'react';

const PULL = 0.18;
const MAX_PX = 6;
const clamp = (value: number) => Math.max(-MAX_PX, Math.min(MAX_PX, value));

/**
 * Lets the single action on an otherwise empty screen lean toward a nearby mouse.
 * Mouse only, and off when the reader asked for less motion.
 */
export const Magnetic: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const pullRef = useRef<HTMLSpanElement>(null);

  const handleMove = (event: React.PointerEvent<HTMLSpanElement>) => {
    const pull = pullRef.current;
    if (!pull || event.pointerType !== 'mouse') return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    // Measured from the still outer zone; the moving part would feed back into itself.
    const zone = event.currentTarget.getBoundingClientRect();
    const x = clamp((event.clientX - zone.left - zone.width / 2) * PULL);
    const y = clamp((event.clientY - zone.top - zone.height / 2) * PULL);
    pull.style.transform = `translate(${x}px, ${y}px)`;
  };

  return (
    <span
      className="magnetic"
      onPointerMove={handleMove}
      onPointerLeave={() => { if (pullRef.current) pullRef.current.style.transform = ''; }}
    >
      <span ref={pullRef} className="magnetic-pull">{children}</span>
    </span>
  );
};
