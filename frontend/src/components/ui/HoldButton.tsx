import React, { useCallback, useEffect, useRef, useState } from 'react';

const HOLD_MS = 900;
const HINT_MS = 2600;

interface Props extends Omit<
  React.ButtonHTMLAttributes<HTMLButtonElement>,
  'onClick' | 'type' | 'title' | 'onPointerDown' | 'onKeyDown'
> {
  /** What the hold does, e.g. "delete this announcement". Completes "Hold to …". */
  action: string;
  /** What else is lost. Shown while the button is held. */
  consequence?: string;
  onConfirm: () => void;
}

/**
 * Press-and-hold for actions that cannot be undone (pointer, Enter or Space).
 * A plain press only explains itself. Assistive technology that sends a click and
 * cannot hold gets the browser's confirm dialog instead.
 */
export const HoldButton: React.FC<Props> = ({
  action, consequence, onConfirm, className = '', children, disabled, ...rest
}) => {
  const buttonRef = useRef<HTMLButtonElement>(null);
  const hintRef = useRef<HTMLSpanElement>(null);
  const holdTimer = useRef<number | undefined>(undefined);
  const hintTimer = useRef<number | undefined>(undefined);
  const [isHolding, setIsHolding] = useState(false);
  const [isHintOpen, setIsHintOpen] = useState(false);

  const release = useCallback(() => {
    window.clearTimeout(holdTimer.current);
    setIsHolding(false);
  }, []);

  const showHint = () => {
    setIsHintOpen(true);
    window.clearTimeout(hintTimer.current);
    hintTimer.current = window.setTimeout(() => setIsHintOpen(false), HINT_MS);
  };

  const start = () => {
    if (disabled) return;
    showHint();
    setIsHolding(true);
    window.clearTimeout(holdTimer.current);
    holdTimer.current = window.setTimeout(() => {
      setIsHolding(false);
      setIsHintOpen(false);
      onConfirm();
    }, HOLD_MS);
  };

  useEffect(() => () => {
    window.clearTimeout(holdTimer.current);
    window.clearTimeout(hintTimer.current);
  }, []);

  // The hint opens in the top layer, so tables and dialogs that scroll cannot clip it.
  useEffect(() => {
    const hint = hintRef.current;
    const button = buttonRef.current;
    if (!isHintOpen || !hint || !button || typeof hint.showPopover !== 'function') return;
    hint.showPopover();
    const anchor = button.getBoundingClientRect();
    const box = hint.getBoundingClientRect();
    const left = Math.min(Math.max(8, anchor.left + anchor.width / 2 - box.width / 2), window.innerWidth - box.width - 8);
    const above = anchor.top - box.height - 8;
    hint.style.left = `${left}px`;
    hint.style.top = `${above < 8 ? anchor.bottom + 8 : above}px`;

    const close = () => setIsHintOpen(false);
    window.addEventListener('scroll', close, { capture: true, passive: true });
    return () => {
      window.removeEventListener('scroll', close, { capture: true });
      if (hint.isConnected) hint.hidePopover();
    };
  }, [isHintOpen]);

  return (
    <>
      <button
        {...rest}
        ref={buttonRef}
        type="button"
        disabled={disabled}
        className={`${className} hold-button`}
        data-holding={isHolding || undefined}
        style={{ ...rest.style, '--hold-ms': `${HOLD_MS}ms` } as React.CSSProperties}
        title={`Hold to ${action}`}
        onPointerDown={(event) => { if (event.button === 0) start(); }}
        onPointerUp={release}
        onPointerLeave={release}
        onPointerCancel={release}
        onContextMenu={(event) => { if (isHolding) event.preventDefault(); }}
        onKeyDown={(event) => {
          if (event.key !== 'Enter' && event.key !== ' ') return;
          event.preventDefault();
          if (!event.repeat) start();
        }}
        onKeyUp={(event) => {
          if (event.key === ' ') event.preventDefault();
          release();
        }}
        onBlur={release}
        onClick={(event) => {
          // detail is 0 only for clicks no pointer made (screen readers, voice control).
          if (event.detail !== 0) return;
          const question = `Do you want to ${action}?${consequence ? ` ${consequence}` : ''}`;
          if (window.confirm(question)) onConfirm();
        }}
      >
        {children}
      </button>
      <span ref={hintRef} popover="manual" role="status" className="hold-hint">
        {isHintOpen && (
          <>
            <strong>Hold to {action}</strong>
            {consequence && <span>{consequence}</span>}
          </>
        )}
      </span>
    </>
  );
};
