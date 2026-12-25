import React, { useCallback, useEffect, useState } from 'react';
import { Clock, Search, ShieldCheck, UserX, X } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import api, { type BackendUser } from '../../services/api';
import type { AcademicRole, AcademicUser } from '../../types/auth';
import { getPersonTint } from '../../utils/courseTheme';
import { ListRowsSkeleton } from '../ui/Skeleton';
import {
  ADMIN_UPDATED_EVENT,
  DEFAULT_ADMIN_ACCOUNT_FILTER,
  emitAdminDataChanged,
  type AdminAccountFilter,
  type AdminRoleFilter,
} from './adminMetrics';
import { GlideGroup } from '../ui/GlideGroup';
import { HoldButton } from '../ui/HoldButton';
import { SkeletonHandoff } from '../ui/SkeletonHandoff';

const ROLE_LABELS: Record<AcademicRole, string> = {
  student: 'Student',
  teacher: 'Teacher',
  admin: 'Administrator',
};

const PAGE_SIZE = 20;

const mapUser = (user: BackendUser): AcademicUser => ({
  id: String(user.user_id),
  email: user.email,
  fullName: user.full_name || user.username,
  role: user.role as AcademicRole,
  avatar: (user.full_name || user.username).split(/\s+/).map((part) => part[0] || '').join('').slice(0, 2).toUpperCase(),
  isVerified: Boolean(user.is_verified),
  isInstitutional: true,
  phone: user.phone || undefined,
});

interface Props {
  filter?: AdminAccountFilter;
  onFilterChange?: (next: AdminAccountFilter) => void;
}

export const AdminUserManagement: React.FC<Props> = ({ filter, onFilterChange }) => {
  const { session } = useAuth();
  const [internalFilter, setInternalFilter] = useState<AdminAccountFilter>(DEFAULT_ADMIN_ACCOUNT_FILTER);
  const activeFilter = filter ?? internalFilter;
  const roleFilter = activeFilter.role;
  const verificationFilter = activeFilter.verification;

  const updateFilter = useCallback((next: AdminAccountFilter) => {
    if (onFilterChange) onFilterChange(next);
    else setInternalFilter(next);
    setPage(0);
  }, [onFilterChange]);

  const [users, setUsers] = useState<AcademicUser[]>([]);
  const [totalUsers, setTotalUsers] = useState(0);
  const [pendingCount, setPendingCount] = useState(0);
  const [page, setPage] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

  // Reset to page 0 when sidebar quick filters change externally
  useEffect(() => {
    setPage(0);
  }, [roleFilter, verificationFilter]);

  // Debounce server-side search so typing stays instant without firing a query per keystroke.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(0);
    }, 280);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const fetchPage = useCallback(async (bypassCache = false) => {
    setIsLoading(true);
    try {
      if (verificationFilter === 'all') {
        const res = await api.listUsersPage({
          role: roleFilter || undefined,
          search: debouncedSearch || undefined,
          limit: PAGE_SIZE,
          offset: page * PAGE_SIZE,
          bypassCache,
        });
        setUsers(res.data.map(mapUser));
        setTotalUsers(res.meta.total ?? res.data.length);
        setPendingCount(res.meta.pending_count ?? res.data.filter((u) => !u.is_verified).length);
        setHasMore(Boolean(res.meta.has_more));
        setLoadError(null);
      } else {
        // Fetch matching role/search rows across pages so verification filters stay complete
        const collected: BackendUser[] = [];
        for (let offset = 0; ; offset += 100) {
          const res = await api.listUsersPage({
            role: roleFilter || undefined,
            search: debouncedSearch || undefined,
            limit: 100,
            offset,
            bypassCache,
          });
          collected.push(...res.data);
          if (!res.meta.has_more || res.data.length < 100) break;
        }
        const wantVerified = verificationFilter === 'verified';
        const matched = collected.filter((u) => Boolean(u.is_verified) === wantVerified);
        const start = page * PAGE_SIZE;
        const slice = matched.slice(start, start + PAGE_SIZE);
        setUsers(slice.map(mapUser));
        setTotalUsers(matched.length);
        setPendingCount(collected.filter((u) => !u.is_verified).length);
        setHasMore(start + slice.length < matched.length);
        setLoadError(null);
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to load users';
      setLoadError(message);
      setToastMessage(message);
    } finally {
      setIsLoading(false);
    }
  }, [roleFilter, verificationFilter, debouncedSearch, page]);

  useEffect(() => {
    void fetchPage(false);
  }, [fetchPage]);

  useEffect(() => {
    const handleExternalUpdate = () => {
      void fetchPage(true);
    };
    window.addEventListener(ADMIN_UPDATED_EVENT, handleExternalUpdate);
    return () => window.removeEventListener(ADMIN_UPDATED_EVENT, handleExternalUpdate);
  }, [fetchPage]);

  const showToast = (msg: string) => {
    setToastMessage(msg);
    window.setTimeout(() => setToastMessage(null), 3000);
  };

  const handleVerificationChange = async (user: AcademicUser, isVerified: boolean) => {
    if (session && Number(user.id) === Number(session.id)) {
      showToast('Administrators cannot block or unblock their own account.');
      return;
    }
    if (
      !isVerified
      && !window.confirm(
        `Block ${user.fullName}? This will return the account to pending verification.`,
      )
    ) {
      return;
    }

    try {
      const updated = await api.updateAdminUser(Number(user.id), { is_verified: isVerified });
      const leavesCurrentFilter =
        (isVerified && verificationFilter === 'pending')
        || (!isVerified && verificationFilter === 'verified');
      if (leavesCurrentFilter) {
        setUsers((current) => current.filter((entry) => entry.id !== user.id));
        setTotalUsers((count) => Math.max(0, count - 1));
      } else {
        setUsers((current) => current.map((entry) => (entry.id === user.id ? mapUser(updated) : entry)));
      }
      setPendingCount((count) => Math.max(0, count + (isVerified ? -1 : 1)));
      emitAdminDataChanged();
      showToast(
        isVerified
          ? `${user.email} verified.`
          : `${user.email} returned to pending verification.`,
      );
    } catch (error) {
      showToast(error instanceof Error ? error.message : 'Unable to update verification status');
    }
  };

  const handleDelete = async (user: AcademicUser) => {
    if (session && Number(user.id) === Number(session.id)) {
      showToast('Administrators cannot delete their own account.');
      return;
    }
    try {
      await api.deleteAdminUser(Number(user.id));
      setUsers((current) => current.filter((entry) => entry.id !== user.id));
      setTotalUsers((count) => Math.max(0, count - 1));
      if (!user.isVerified) setPendingCount((count) => Math.max(0, count - 1));
      emitAdminDataChanged();
      showToast(`Account for ${user.fullName} deleted.`);
    } catch (error) {
      showToast(error instanceof Error ? error.message : 'Unable to delete account');
    }
  };

  const totalPages = Math.max(1, Math.ceil(totalUsers / PAGE_SIZE));
  const accountNoun = totalUsers === 1 ? 'account' : 'accounts';
  const summaryNote =
    toastMessage
    ?? loadError
    ?? (verificationFilter === 'pending'
      ? `${totalUsers} ${accountNoun} awaiting verification`
      : `${totalUsers} ${accountNoun} · ${pendingCount === 0 ? 'all verified' : `${pendingCount} pending`}`);

  return (
    <section className="panel panel-compact" aria-label="Accounts directory">
      <div className="admin-toolbar">
        <div className="admin-toolbar-controls">
          <label className="search-field admin-search">
            <Search size={15} aria-hidden="true" className="search-icon" />
            <input
              className="input"
              type="search"
              name="admin-users-search"
              autoComplete="off"
              spellCheck={false}
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search name, username or email…"
              aria-label="Search accounts"
            />
          </label>

          <GlideGroup className="segmented" role="group" aria-label="Filter accounts by role">
            {([
              ['', 'All'],
              ['student', 'Students'],
              ['teacher', 'Teachers'],
              ['admin', 'Admins'],
            ] as Array<[AdminRoleFilter, string]>).map(([value, label]) => (
              <button
                key={value || 'all'}
                type="button"
                aria-pressed={roleFilter === value}
                onClick={() => updateFilter({ ...activeFilter, role: value })}
              >
                {label}
              </button>
            ))}
          </GlideGroup>

          <button
            type="button"
            className={`btn btn-sm admin-filter-toggle${verificationFilter === 'pending' ? ' is-active' : ''}`}
            aria-pressed={verificationFilter === 'pending'}
            onClick={() =>
              updateFilter({
                ...activeFilter,
                verification: verificationFilter === 'pending' ? 'all' : 'pending',
              })
            }
          >
            <Clock size={13} aria-hidden="true" />
            <span>Pending only</span>
            {verificationFilter === 'pending' && <X size={13} aria-hidden="true" />}
          </button>
        </div>

        <span className="panel-note num" aria-live="polite">
          {summaryNote}
        </span>
      </div>

      <SkeletonHandoff
        loading={isLoading && users.length === 0}
        skeleton={<ListRowsSkeleton rows={6} />}
      >
        <div className="table-wrap" style={{ opacity: isLoading ? 0.65 : 1, transition: 'opacity 0.15s ease' }}>
          <table className="table table-compact table-stack" style={{ minWidth: '720px' }}>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Status</th>
                <th>Role</th>
                <th style={{ textAlign: 'right' }}>
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => {
                const isCurrentAdmin =
                  session?.role === 'admin' && Number(user.id) === Number(session.id);
                const isAdminAccount = user.role === 'admin';
                return (
                <tr key={user.id}>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '9px' }}>
                      <span className="avatar avatar-sm" style={{ backgroundColor: getPersonTint(user.fullName) }} aria-hidden="true">
                        {user.avatar}
                      </span>
                      <div>
                        <span style={{ fontWeight: 500 }}>{user.fullName}</span>
                        {user.roll && <span className="cell-sub">Roll {user.roll}</span>}
                      </div>
                    </div>
                  </td>

                  <td className="muted" translate="no">{user.email}</td>

                  <td>
                    {user.isVerified ? (
                      <span className="status-chip chip-verified">Verified</span>
                    ) : (
                      <span className="status-chip chip-unverified">Pending</span>
                    )}
                  </td>

                  <td>
                    <span>{ROLE_LABELS[user.role]}</span>
                  </td>

                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: '4px' }}>
                      {isCurrentAdmin ? (
                        <span className="panel-note">Current admin</span>
                      ) : user.isVerified ? (
                        <button
                          className="btn btn-secondary btn-sm"
                          onClick={() => void handleVerificationChange(user, false)}
                        >
                          <UserX size={14} aria-hidden="true" />
                          <span>Block</span>
                        </button>
                      ) : (
                        <button
                          className="btn btn-primary btn-sm"
                          onClick={() => void handleVerificationChange(user, true)}
                        >
                          <ShieldCheck size={14} aria-hidden="true" />
                          <span>Verify</span>
                        </button>
                      )}

                      <HoldButton
                        className="btn btn-ghost btn-sm btn-icon"
                        style={{ color: 'var(--negative)' }}
                        action={`delete the account of ${user.fullName}`}
                        consequence="This cannot be undone."
                        onConfirm={() => void handleDelete(user)}
                        aria-label={isAdminAccount ? 'Admin accounts cannot be deleted' : `Delete account for ${user.fullName}`}
                        disabled={isAdminAccount}
                      >
                        <UserX size={15} aria-hidden="true" />
                      </HoldButton>
                    </div>
                  </td>
                </tr>
                );
              })}
              {users.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted">
                    {verificationFilter === 'pending'
                      ? 'No pending accounts waiting for verification.'
                      : 'No accounts match your filter.'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </SkeletonHandoff>

      {(page > 0 || hasMore) && (
        <div className="pagination-bar admin-pagination">
          <span className="panel-note num">
            Page {page + 1} of {totalPages} · {totalUsers} total
          </span>
          <div style={{ display: 'flex', gap: '8px' }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={page === 0 || isLoading}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              Previous
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={!hasMore || isLoading}
              onClick={() => setPage((p) => p + 1)}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </section>
  );
};
