import React, { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { BarChart3, LogOut, Menu, X } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import api, { type BackendPoll } from '../../services/api';
import { BrandMark } from './BrandMark';
import { ThemeToggle } from '../ui/ThemeToggle';
import { getPersonTint } from '../../utils/courseTheme';

const ProfileModal = lazy(() => import('../profile/ProfileModal').then((m) => ({ default: m.ProfileModal })));

interface Props {
  onNavigateHome: () => void;
  onOpenPoll: (courseCode: string) => void;
  isNavOpen: boolean;
  onToggleNav: () => void;
}

export const TopBar: React.FC<Props> = React.memo(({ onNavigateHome, onOpenPoll, isNavOpen, onToggleNav }) => {
  const { session, logout, isLoggingOut } = useAuth();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
  const [isLogoutConfirmOpen, setIsLogoutConfirmOpen] = useState(false);
  const [unvotedPollsCount, setUnvotedPollsCount] = useState(0);
  const [firstUnvotedPoll, setFirstUnvotedPoll] = useState<BackendPoll | null>(null);

  const isLearner = session?.role === 'student';

  const refreshPollBadge = useCallback(() => {
    if (!isLearner) {
      setUnvotedPollsCount(0);
      return;
    }
    api.listMyPolls(true)
      .then((rows) => {
        const unvoted = rows.filter((poll) => poll.is_open && poll.my_vote === null);
        setUnvotedPollsCount(unvoted.length);
        setFirstUnvotedPoll(unvoted[0] ?? null);
      })
      .catch(() => {
        // Non-blocking badge fetch
      });
  }, [isLearner]);

  useEffect(() => {
    if (!session || !isLearner) return;
    refreshPollBadge();
    const handler = () => refreshPollBadge();
    window.addEventListener('classoverflow:polls-updated', handler);
    return () => window.removeEventListener('classoverflow:polls-updated', handler);
  }, [session, isLearner, refreshPollBadge]);

  useEffect(() => {
    if (!isLogoutConfirmOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !isLoggingOut) {
        setIsLogoutConfirmOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isLogoutConfirmOpen, isLoggingOut]);

  if (!session) return null;

  return (
    <>
      <header className="app-top">
        <div style={{ display: 'flex', alignItems: 'center', gap: '4px', minWidth: 0 }}>
          <button
            type="button"
            className="btn btn-ghost btn-icon menu-toggle"
            onClick={onToggleNav}
            aria-label={isNavOpen ? 'Close navigation' : 'Open navigation'}
            aria-expanded={isNavOpen}
            aria-controls="app-nav"
          >
            {isNavOpen ? <X size={18} aria-hidden="true" /> : <Menu size={18} aria-hidden="true" />}
          </button>

          {/* Brand */}
          <button type="button" className="app-brand" onClick={onNavigateHome}>
            <BrandMark />
            <span translate="no">ClassOverflow</span>
          </button>
          <span className="app-scope">Semester 3-1 · Computer Science &amp; Engineering</span>
        </div>

        {/* Right: the account (opens the profile) and sign out */}
        <div className="app-account">
          {isLearner && firstUnvotedPoll && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => onOpenPoll(firstUnvotedPoll.course_code)}
              aria-label={`${unvotedPollsCount} ${unvotedPollsCount === 1 ? 'poll' : 'polls'} awaiting your vote. Open the first poll in ${firstUnvotedPoll.course_code}`}
              title={`${unvotedPollsCount} class ${unvotedPollsCount === 1 ? 'poll' : 'polls'} awaiting your vote`}
            >
              <BarChart3 size={15} aria-hidden="true" />
              <span className="polls-label">Polls</span>
              <span className="poll-badge num">{unvotedPollsCount}</span>
            </button>
          )}
          <ThemeToggle />
          <button
            type="button"
            className="account-button"
            onClick={() => setIsProfileOpen(true)}
            aria-label={`${session.name}, ${session.getRoleLabel()}. Open profile`}
          >
            <span className="avatar" style={{ backgroundColor: getPersonTint(session.name) }} aria-hidden="true">
              {session.avatar}
            </span>
            <span className="account-text">
              <span className="account-name">{session.name}</span>
              <span className="account-role">{session.getRoleLabel()}</span>
            </span>
          </button>

          <button
            type="button"
            onClick={() => setIsLogoutConfirmOpen(true)}
            disabled={isLoggingOut}
            className="btn btn-ghost btn-sm"
            aria-label={isLoggingOut ? 'Signing out' : 'Sign out'}
          >
            <LogOut size={15} aria-hidden="true" />
            <span className="signout-label">{isLoggingOut ? 'Signing out…' : 'Sign out'}</span>
          </button>
        </div>
      </header>

      {/* User Profile Modal Interface — mounted & downloaded only when opened */}
      {isProfileOpen && (
        <Suspense fallback={null}>
          <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
        </Suspense>
      )}

      {/* Logout Confirmation Modal */}
      {isLogoutConfirmOpen && (
        <div
          className="modal-overlay"
          onClick={() => {
            if (!isLoggingOut) setIsLogoutConfirmOpen(false);
          }}
        >
          <div
            className="modal"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="logout-confirm-title"
            aria-describedby="logout-confirm-desc"
            onClick={(e) => e.stopPropagation()}
            style={{ maxWidth: '400px' }}
          >
            <button
              type="button"
              onClick={() => setIsLogoutConfirmOpen(false)}
              disabled={isLoggingOut}
              className="btn btn-ghost btn-sm btn-icon modal-close"
              aria-label="Close"
            >
              <X size={18} aria-hidden="true" />
            </button>

            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '8px' }}>
              <LogOut size={20} style={{ color: 'var(--negative)', flexShrink: 0 }} aria-hidden="true" />
              <h2 id="logout-confirm-title" className="modal-title" style={{ margin: 0 }}>
                Sign out of ClassOverflow?
              </h2>
            </div>

            <p id="logout-confirm-desc" className="modal-desc" style={{ marginBottom: '20px' }}>
              You can sign back in at any time.
            </p>

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setIsLogoutConfirmOpen(false)}
                disabled={isLoggingOut}
              >
                Cancel
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => void logout()}
                disabled={isLoggingOut}
              >
                {isLoggingOut ? 'Signing out…' : 'Sign out'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
});
