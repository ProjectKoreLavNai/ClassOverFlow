import React, { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { BarChart3, LogOut, Menu, X } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import api, { type BackendPoll } from '../../services/api';
import { BrandMark } from './BrandMark';
import { getPersonTint } from '../../utils/courseTheme';

const ProfileModal = lazy(() => import('../profile/ProfileModal').then((m) => ({ default: m.ProfileModal })));

interface Props {
  onNavigateHome: () => void;
  onOpenPoll: (courseCode: string) => void;
  isNavOpen: boolean;
  onToggleNav: () => void;
}

export const TopBar: React.FC<Props> = React.memo(({ onNavigateHome, onOpenPoll, isNavOpen, onToggleNav }) => {
  const { session, logout } = useAuth();
  const [isProfileOpen, setIsProfileOpen] = useState(false);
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
              <span>Polls</span>
              <span className="poll-badge num">{unvotedPollsCount}</span>
            </button>
          )}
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

          <button type="button" onClick={logout} className="btn btn-ghost btn-sm" aria-label="Sign out">
            <LogOut size={15} aria-hidden="true" />
            <span className="signout-label">Sign out</span>
          </button>
        </div>
      </header>

      {/* User Profile Modal Interface — mounted & downloaded only when opened */}
      {isProfileOpen && (
        <Suspense fallback={null}>
          <ProfileModal isOpen={isProfileOpen} onClose={() => setIsProfileOpen(false)} />
        </Suspense>
      )}
    </>
  );
});
