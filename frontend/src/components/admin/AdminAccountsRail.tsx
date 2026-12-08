import React, { useState } from 'react';
import { ShieldCheck } from 'lucide-react';
import api, { type BackendUser } from '../../services/api';
import { getInitials, getPersonTint } from '../../utils/courseTheme';
import {
  emitAdminDataChanged,
  type AdminAccountFilter,
  type AdminOverviewStats,
  type AdminRoleFilter,
} from './adminMetrics';

const ROLE_META: Array<{
  key: Exclude<AdminRoleFilter, ''>;
  label: string;
  color: string;
}> = [
  { key: 'student', label: 'Students', color: 'var(--data)' },
  { key: 'teacher', label: 'Teachers', color: '#2b2926' },
  { key: 'admin', label: 'Administrators', color: '#7a7267' },
  { key: 'cr', label: 'Class reps', color: '#b7aea0' },
];

const ROLE_SHORT: Record<string, string> = {
  student: 'Student',
  cr: 'Class rep',
  teacher: 'Teacher',
  admin: 'Admin',
};

interface Props {
  stats: AdminOverviewStats;
  activeFilter: AdminAccountFilter;
  onSelectFilter: (next: AdminAccountFilter) => void;
}

export const AdminAccountsRail: React.FC<Props> = ({
  stats,
  activeFilter,
  onSelectFilter,
}) => {
  const [verifyingId, setVerifyingId] = useState<number | null>(null);
  const [queueError, setQueueError] = useState<string | null>(null);

  const handleQuickVerify = async (user: BackendUser) => {
    if (!user.user_id) return;
    setVerifyingId(user.user_id);
    setQueueError(null);
    try {
      await api.updateAdminUser(user.user_id, { is_verified: true });
      emitAdminDataChanged();
    } catch (error) {
      setQueueError(error instanceof Error ? error.message : 'Unable to verify account');
    } finally {
      setVerifyingId(null);
    }
  };

  const visiblePending = stats.pendingUsers.slice(0, 5);
  const totalForShare =
    stats.roleCounts.student
    + stats.roleCounts.teacher
    + stats.roleCounts.admin
    + stats.roleCounts.cr;

  return (
    <aside className="admin-rail" aria-label="Directory summary and verification queue">
      <section className="panel panel-compact" aria-labelledby="rail-queue-title">
        <div className="rail-head">
          <h2 id="rail-queue-title" className="rail-title">Verification queue</h2>
          {stats.isLoaded && stats.pendingCount > 0 ? (
            <button
              type="button"
              className="link-button rail-action-link num"
              onClick={() => onSelectFilter({ role: '', verification: 'pending' })}
            >
              View all ({stats.pendingCount})
            </button>
          ) : (
            <span className="panel-note num">{stats.isLoaded ? '0 pending' : 'Loading…'}</span>
          )}
        </div>

        {queueError && (
          <p className="notice notice-negative" role="alert" style={{ marginBottom: '8px' }}>
            {queueError}
          </p>
        )}

        {!stats.isLoaded ? (
          <p className="rail-empty">Loading verification queue…</p>
        ) : visiblePending.length === 0 ? (
          <p className="rail-empty">
            No accounts awaiting verification. All {stats.totalUsers} directory accounts are active.
          </p>
        ) : (
          <ul className="rail-queue">
            {visiblePending.map((user) => {
              const displayName = user.full_name || user.username;
              const isBusy = verifyingId === user.user_id;
              return (
                <li key={user.user_id ?? user.email} className="rail-queue-row">
                  <span
                    className="avatar avatar-sm"
                    style={{ backgroundColor: getPersonTint(displayName) }}
                    aria-hidden="true"
                  >
                    {getInitials(displayName)}
                  </span>
                  <div className="rail-queue-main">
                    <span className="rail-queue-name truncate">{displayName}</span>
                    <span className="rail-queue-sub truncate">
                      {ROLE_SHORT[user.role] ?? user.role} · <span translate="no">{user.email}</span>
                    </span>
                  </div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm rail-verify-btn"
                    disabled={isBusy}
                    onClick={() => void handleQuickVerify(user)}
                  >
                    <ShieldCheck size={13} aria-hidden="true" />
                    <span>{isBusy ? 'Saving…' : 'Verify'}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="panel panel-compact" aria-labelledby="rail-roles-title">
        <div className="rail-head">
          <h2 id="rail-roles-title" className="rail-title">Directory by role</h2>
          <span className="panel-note num">
            {stats.isLoaded ? `${stats.totalUsers} total` : 'Loading…'}
          </span>
        </div>

        <div className="share-bar" role="img" aria-label="Share of accounts by role">
          {ROLE_META.map((item) => {
            const count = stats.roleCounts[item.key];
            const pct = totalForShare > 0 ? (count / totalForShare) * 100 : 0;
            if (pct <= 0) return null;
            return (
              <span
                key={item.key}
                className="share-bar-seg"
                style={{ width: `${pct}%`, backgroundColor: item.color }}
                title={`${item.label}: ${count} (${Math.round(pct)}%)`}
              />
            );
          })}
        </div>

        <ul className="rail-legend">
          {ROLE_META.map((item) => {
            const count = stats.roleCounts[item.key];
            const pct = totalForShare > 0 ? Math.round((count / totalForShare) * 100) : 0;
            const isSelected = activeFilter.role === item.key && activeFilter.verification === 'all';
            return (
              <li key={item.key}>
                <button
                  type="button"
                  className={`rail-legend-row${isSelected ? ' is-selected' : ''}`}
                  aria-pressed={isSelected}
                  onClick={() =>
                    onSelectFilter({
                      role: isSelected ? '' : item.key,
                      verification: 'all',
                    })
                  }
                >
                  <span className="rail-legend-label">
                    <span
                      className="rail-swatch"
                      style={{ backgroundColor: item.color }}
                      aria-hidden="true"
                    />
                    <span>{item.label}</span>
                  </span>
                  <span className="rail-legend-nums num">
                    <strong className="rail-legend-count">
                      {stats.isLoaded ? count : <span className="skeleton skeleton-num" aria-hidden="true" />}
                    </strong>
                    <span className="rail-legend-pct">{stats.isLoaded ? `${pct}%` : ''}</span>
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </section>
    </aside>
  );
};
