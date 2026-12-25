import React from 'react';

interface Props extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  busy: boolean;
  busyLabel: string;
  /** 0 to 1 when the amount done is known. Leave out when it is not. */
  progress?: number | null;
}

/**
 * A button that becomes the progress bar for the work it started. It fills only with
 * measured progress; anything unmeasured gets a moving bar and no number.
 */
export const ProgressButton: React.FC<Props> = ({
  busy, busyLabel, progress = null, className = '', disabled, children, ...rest
}) => {
  // Sent in full: the server is still storing the files, and that part cannot be measured.
  const measured = busy && progress !== null && progress < 1 ? progress : null;
  return (
    <button
      {...rest}
      className={`${className} progress-button`}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      data-progress={busy ? (measured === null ? 'unknown' : 'known') : undefined}
    >
      {busy && (
        <span
          className="progress-button-fill"
          aria-hidden="true"
          style={measured === null ? undefined : { transform: `scaleX(${measured})` }}
        />
      )}
      {/* Both labels share one cell, so the button keeps its width when the work starts. */}
      <span className="progress-button-label" aria-hidden={busy || undefined}>{children}</span>
      <span className="progress-button-label" aria-hidden={!busy || undefined}>
        <span className="num">{measured === null ? busyLabel : `${busyLabel} ${Math.round(measured * 100)}%`}</span>
      </span>
    </button>
  );
};
