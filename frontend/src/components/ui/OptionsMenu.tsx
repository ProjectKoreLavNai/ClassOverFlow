import React, { useEffect, useRef, useState } from 'react';
import { MoreVertical } from 'lucide-react';

interface Props {
  label: string;
  /** The menu's buttons. Choosing one closes the menu. */
  children: React.ReactNode;
}

const EDGE_PX = 8;

/** A "more options" menu that opens on the side with room and grows out of its button. */
export const OptionsMenu: React.FC<Props> = ({ label, children }) => {
  const rootRef = useRef<HTMLDetailsElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const [isOpen, setIsOpen] = useState(false);

  useEffect(() => {
    const root = rootRef.current;
    if (!isOpen || !root) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!root.contains(event.target as Node)) root.open = false;
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      root.open = false;
      root.querySelector('summary')?.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [isOpen]);

  const handleToggle = () => {
    const root = rootRef.current;
    const menu = menuRef.current;
    if (!root || !menu) return;
    setIsOpen(root.open);
    if (!root.open) return;
    const trigger = root.getBoundingClientRect();
    const alignStart = trigger.right - menu.offsetWidth < EDGE_PX;
    const openUp = trigger.bottom + menu.offsetHeight + EDGE_PX > window.innerHeight
      && trigger.top > menu.offsetHeight + EDGE_PX;
    menu.dataset.align = alignStart ? 'start' : 'end';
    menu.dataset.side = openUp ? 'top' : 'bottom';
  };

  return (
    <details ref={rootRef} className="course-options" onToggle={handleToggle}>
      <summary className="btn btn-ghost btn-sm btn-icon" aria-label={label} title={label}>
        <MoreVertical size={18} aria-hidden="true" />
      </summary>
      <div
        ref={menuRef}
        className="course-options-menu"
        onClick={(event) => {
          if ((event.target as HTMLElement).closest('button') && rootRef.current) rootRef.current.open = false;
        }}
      >
        {children}
      </div>
    </details>
  );
};
