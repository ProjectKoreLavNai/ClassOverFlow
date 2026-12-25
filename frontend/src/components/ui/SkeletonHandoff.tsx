import React, { useState } from 'react';

interface Props {
  loading: boolean;
  skeleton: React.ReactNode;
  /** Layout classes for the content, such as `stack`. */
  className?: string;
  children: React.ReactNode;
}

/**
 * Cross-fades a skeleton into the content that replaces it. Content that was ready
 * from the start appears at once, because there is nothing to hand over from.
 */
export const SkeletonHandoff: React.FC<Props> = ({ loading, skeleton, className = '', children }) => {
  const [wasLoading, setWasLoading] = useState(loading);
  const [isLeaving, setIsLeaving] = useState(false);
  if (wasLoading !== loading) {
    setWasLoading(loading);
    setIsLeaving(!loading);
  }

  if (loading) return <>{skeleton}</>;
  return (
    <div className="handoff" data-handoff={isLeaving || undefined}>
      <div className={`handoff-content ${className}`}>{children}</div>
      {isLeaving && (
        <div
          className="handoff-skeleton"
          aria-hidden="true"
          onAnimationEnd={(event) => {
            if (event.target === event.currentTarget) setIsLeaving(false);
          }}
        >
          {skeleton}
        </div>
      )}
    </div>
  );
};
