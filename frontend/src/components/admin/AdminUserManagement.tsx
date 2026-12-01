import React, { useCallback, useEffect, useState } from 'react';
import { Search, ShieldCheck, UserX } from 'lucide-react';
import api, { type BackendUser } from '../../services/api';
import type { AcademicRole, AcademicUser } from '../../types/auth';
import { getPersonTint } from '../../utils/courseTheme';
import { ListRowsSkeleton } from '../ui/Skeleton';

const ROLE_LABELS: Record<AcademicRole, string> = {
  student: 'Student',
  cr: 'Class representative',
  teacher: 'Teacher',
  admin: 'Administrator',
};

const PAGE_SIZE = 20;

const mapUser = (user: BackendUser): AcademicUser => ({
  id: String(user.user_id),
  email: user.email,
  fullName: user.full_name || user.username,
  role: user.role as AcademicRole,
  department: '',
  avatar: (user.full_name || user.username).split(/\s+/).map((part) => part[0] || '').join('').slice(0, 2).toUpperCase(),
  isVerified: Boolean(user.is_verified),
  isInstitutional: true,
  phone: user.phone || undefined,
});

export const AdminUserManagement: React.FC = () => {
  const [users, setUsers] = useState<AcademicUser[]>([]);
  const [totalUsers, setTotalUsers] = useState(0);
  const [pendingCount, setPendingCount] = useState(0);
  const [page, setPage] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [roleFilter, setRoleFilter] = useState<string>('');
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [toastMessage, setToastMessage] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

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
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to load users';
      setLoadError(message);
      setToastMessage(message);
    } finally {
      setIsLoading(false);
    }
  }, [roleFilter, debouncedSearch, page]);

  useEffect(() => {
    void fetchPage(false);
  }, [fetchPage]);

  const showToast = (msg: string) => {
    setToastMessage(msg);
    window.setTimeout(() => setToastMessage(null), 3000);
  };

  const handleRoleChange = async (user: AcademicUser, newRole: AcademicRole) => {
    try {
      const updated = await api.updateAdminUser(Number(user.id), { role: newRole });
      setUsers((current) => current.map((entry) => (entry.id === user.id ? mapUser(updated) : entry)));
      showToast(`${user.email} is now ${ROLE_LABELS[newRole].toLowerCase()}.`);
    } catch (error) {
      showToast(error instanceof Error ? error.message : 'Unable to update user role');
    }
  };

  const handleVerify = async (user: AcademicUser) => {
    try {
      const updated = await api.updateAdminUser(Number(user.id), { is_verified: true });
      setUsers((current) => current.map((entry) => (entry.id === user.id ? mapUser(updated) : entry)));
      setPendingCount((count) => Math.max(0, count - 1));
      showToast(`${user.email} verified.`);
    } catch (error) {
      showToast(error instanceof Error ? error.message : 'Unable to verify user');
    }
  };

  const handleDelete = async (user: AcademicUser) => {
    if (window.confirm(`Are you sure you want to permanently delete account for ${user.fullName} (${user.email})?`)) {
      try {
        await api.deleteAdminUser(Number(user.id));
        setUsers((current) => current.filter((entry) => entry.id !== user.id));
        setTotalUsers((count) => Math.max(0, count - 1));
        if (!user.isVerified) setPendingCount((count) => Math.max(0, count - 1));
        showToast(`Account for ${user.fullName} deleted.`);
      } catch (error) {
        showToast(error instanceof Error ? error.message : 'Unable to delete account');
      }
    }
  };

  const totalPages = Math.max(1, Math.ceil(totalUsers / PAGE_SIZE));

  return (
    <section className="panel" aria-labelledby="accounts-title">
      <div className="panel-head" style={{ marginBottom: '12px' }}>
        <h2 id="accounts-title" className="panel-title" style={{ fontSize: '1.4rem' }}>Accounts</h2>
        <span className="panel-note num" aria-live="polite">
          {toastMessage ?? loadError ?? `${totalUsers} accounts · ${pendingCount === 0 ? 'all verified' : `${pendingCount} waiting for verification`}`}
        </span>
      </div>

      <div className="toolbar" style={{ marginBottom: '12px' }}>
        <label className="search-field" style={{ flex: '1 1 240px', maxWidth: '340px' }}>
          <Search size={15} aria-hidden="true" className="search-icon" />
          <input
            className="input"
            type="search"
            name="admin-users-search"
            autoComplete="off"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search name, username or email…"
            aria-label="Search accounts"
          />
        </label>

        <div className="segmented" role="group" aria-label="Filter accounts by role">
          {[
            ['', 'All'],
            ['student', 'Students'],
            ['cr', 'CRs'],
            ['teacher', 'Teachers'],
            ['admin', 'Admins'],
          ].map(([value, label]) => (
            <button
              key={value || 'all'}
              type="button"
              aria-pressed={roleFilter === value}
              onClick={() => {
                setRoleFilter(value);
                setPage(0);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {isLoading && users.length === 0 ? (
        <ListRowsSkeleton rows={6} />
      ) : (
        <div className="table-wrap" style={{ opacity: isLoading ? 0.65 : 1, transition: 'opacity 0.15s ease' }}>
          <table className="table table-stack" style={{ minWidth: '760px' }}>
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Verification</th>
                <th>Role</th>
                <th style={{ textAlign: 'right' }}>
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {users.map((user) => (
                <tr key={user.id}>
                  <td>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
                      <span className="avatar" style={{ backgroundColor: getPersonTint(user.fullName) }} aria-hidden="true">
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
                    <select
                      className="select"
                      value={user.role}
                      onChange={(e) => void handleRoleChange(user, e.target.value as AcademicRole)}
                      aria-label={`Role for ${user.fullName}`}
                      style={{ minHeight: '32px', height: '32px', padding: '0 8px', width: 'auto' }}
                    >
                      <option value="student">Student</option>
                      <option value="cr">Class representative</option>
                      <option value="teacher">Teacher</option>
                      <option value="admin">Administrator</option>
                    </select>
                  </td>

                  <td style={{ textAlign: 'right' }}>
                    <div style={{ display: 'inline-flex', gap: '4px' }}>
                      {!user.isVerified && (
                        <button className="btn btn-primary btn-sm" onClick={() => void handleVerify(user)}>
                          <ShieldCheck size={14} aria-hidden="true" />
                          <span>Verify</span>
                        </button>
                      )}

                      <button
                        className="btn btn-ghost btn-sm btn-icon"
                        style={{ color: 'var(--negative)' }}
                        onClick={() => void handleDelete(user)}
                        aria-label={`Delete account for ${user.fullName}`}
                        title="Delete account"
                      >
                        <UserX size={15} aria-hidden="true" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {users.length === 0 && (
                <tr>
                  <td colSpan={5} className="muted">No accounts match your filter.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {(page > 0 || hasMore) && (
        <div className="pagination-bar" style={{ marginTop: '14px', paddingTop: '12px', borderTop: '1px solid var(--rule)' }}>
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
