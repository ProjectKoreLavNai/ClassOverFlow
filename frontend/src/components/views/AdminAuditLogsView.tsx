import React, { useCallback, useEffect, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  Download,
  RefreshCw,
  Search,
  ShieldAlert,
  X,
} from 'lucide-react';
import api, { type AuditActionType, type BackendAuditLog } from '../../services/api';
import { ListRowsSkeleton } from '../ui/Skeleton';
import { AdminStatStrip } from '../admin/AdminStatStrip';
import {
  type AdminAccountFilter,
  useAdminOverview,
} from '../admin/adminMetrics';
import { SkeletonHandoff } from '../ui/SkeletonHandoff';

const PAGE_SIZE = 25;

interface ActionMeta {
  label: string;
  tone: 'positive' | 'negative' | 'warn' | 'info' | 'neutral';
}

const ACTION_META: Record<string, ActionMeta> = {
  ACCOUNT_VERIFICATION: { label: 'Account verification', tone: 'positive' },
  ROLE_CHANGE: { label: 'Role change', tone: 'warn' },
  CR_STATUS_CHANGE: { label: 'CR status', tone: 'info' },
  MARKS_INSERT: { label: 'Marks added', tone: 'positive' },
  MARKS_UPDATE: { label: 'Marks updated', tone: 'warn' },
  MARKS_DELETE: { label: 'Marks deleted', tone: 'negative' },
  COURSE_DELETE: { label: 'Course deleted', tone: 'negative' },
  SUBMISSION_HISTORY: { label: 'Submission history', tone: 'neutral' },
};

const ACTION_OPTIONS: Array<{ value: '' | AuditActionType; label: string }> = [
  { value: '', label: 'All actions' },
  { value: 'ACCOUNT_VERIFICATION', label: 'Account verification' },
  { value: 'ROLE_CHANGE', label: 'Role change' },
  { value: 'CR_STATUS_CHANGE', label: 'CR status change' },
  { value: 'MARKS_INSERT', label: 'Marks added' },
  { value: 'MARKS_UPDATE', label: 'Marks updated' },
  { value: 'MARKS_DELETE', label: 'Marks deleted' },
  { value: 'COURSE_DELETE', label: 'Course deleted' },
  { value: 'SUBMISSION_HISTORY', label: 'Submission history' },
];

const formatTimestamp = (raw: string | null): { date: string; time: string } => {
  if (!raw) return { date: '—', time: '' };
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return { date: raw, time: '' };
  return {
    date: parsed.toLocaleDateString(undefined, {
      year: 'numeric',
      month: 'short',
      day: '2-digit',
    }),
    time: parsed.toLocaleTimeString(undefined, {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    }),
  };
};

const formatScalar = (value: unknown): string => {
  if (value === null || value === undefined) return 'null';
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'number') return String(value);
  if (typeof value === 'string') return value.length > 60 ? `${value.slice(0, 57)}…` : value;
  const serialized = JSON.stringify(value);
  return serialized.length > 60 ? `${serialized.slice(0, 57)}…` : serialized;
};

// What the API sends in place of marks, feedback and override reasons.
const HIDDEN_VALUE = '[hidden]';

interface ChangeSummaryLine {
  key: string;
  before?: string;
  after?: string;
}

const summarizeChanges = (entry: BackendAuditLog): ChangeSummaryLine[] => {
  const oldObj = entry.old_values && typeof entry.old_values === 'object' ? entry.old_values : null;
  const newObj = entry.new_values && typeof entry.new_values === 'object' ? entry.new_values : null;
  const keys = Array.from(new Set([...Object.keys(oldObj ?? {}), ...Object.keys(newObj ?? {})]));
  return keys.slice(0, 3).map((key) => {
    const hasOld = oldObj !== null && Object.prototype.hasOwnProperty.call(oldObj, key);
    const hasNew = newObj !== null && Object.prototype.hasOwnProperty.call(newObj, key);
    return {
      key,
      before: hasOld ? formatScalar(oldObj[key]) : undefined,
      after: hasNew ? formatScalar(newObj[key]) : undefined,
    };
  });
};

const escapeCsvCell = (value: unknown): string => {
  const raw = value === null || value === undefined ? '' : String(value);
  const safe = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw;
  return `"${safe.replace(/"/g, '""')}"`;
};

interface Props {
  onNavigateAccounts?: (filter: AdminAccountFilter) => void;
  onNavigateCourses?: () => void;
}

export const AdminAuditLogsView: React.FC<Props> = ({
  onNavigateAccounts,
  onNavigateCourses,
}) => {
  const stats = useAdminOverview(true);
  const [logs, setLogs] = useState<BackendAuditLog[]>([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [page, setPage] = useState(0);

  const [actionType, setActionType] = useState<'' | AuditActionType>('');
  const [includeSubmissions, setIncludeSubmissions] = useState(false);
  const [searchInput, setSearchInput] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');

  const [expandedIds, setExpandedIds] = useState<Set<number>>(() => new Set());
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
      setPage(0);
    }, 280);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const fetchLogs = useCallback(async (bypassCache = false) => {
    setIsLoading(true);
    try {
      const res = await api.listAuditLogsPage({
        actionType: actionType || undefined,
        search: debouncedSearch || undefined,
        dateFrom: dateFrom || undefined,
        dateTo: dateTo || undefined,
        includeSubmissionHistory: includeSubmissions || actionType === 'SUBMISSION_HISTORY',
        limit: PAGE_SIZE,
        offset: page * PAGE_SIZE,
        bypassCache,
      });
      setLogs(res.data);
      setTotal(res.meta.total ?? res.data.length);
      setHasMore(Boolean(res.meta.has_more));
      setLoadError(null);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Unable to load audit logs');
    } finally {
      setIsLoading(false);
    }
  }, [actionType, debouncedSearch, dateFrom, dateTo, includeSubmissions, page]);

  useEffect(() => {
    void fetchLogs();
  }, [fetchLogs]);

  const hasActiveFilters = Boolean(
    actionType || debouncedSearch || dateFrom || dateTo || includeSubmissions
  );

  const resetFilters = () => {
    setActionType('');
    setIncludeSubmissions(false);
    setSearchInput('');
    setDebouncedSearch('');
    setDateFrom('');
    setDateTo('');
    setPage(0);
  };

  const toggleExpanded = (auditId: number) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(auditId)) next.delete(auditId);
      else next.add(auditId);
      return next;
    });
  };

  const handleExportCsv = () => {
    if (logs.length === 0) return;
    const headers = [
      'audit_id',
      'created_at',
      'actor_user_id',
      'actor_name',
      'actor_email',
      'actor_role',
      'action_type',
      'target_table',
      'target_record_id',
      'old_values',
      'new_values',
    ];
    const rows = logs.map((entry) => [
      entry.audit_id,
      entry.created_at ?? '',
      entry.actor_user_id ?? '',
      entry.actor_name ?? '',
      entry.actor_email ?? '',
      entry.actor_role ?? '',
      entry.action_type,
      entry.target_table,
      entry.target_record_id,
      entry.old_values ? JSON.stringify(entry.old_values) : '',
      entry.new_values ? JSON.stringify(entry.new_values) : '',
    ]);
    const csv = [
      headers.map(escapeCsvCell).join(','),
      ...rows.map((row) => row.map(escapeCsvCell).join(',')),
    ].join('\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `classoverflow-audit-logs-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  };

  const startIndex = total === 0 ? 0 : page * PAGE_SIZE + 1;
  const endIndex = page * PAGE_SIZE + logs.length;

  const findingLine = isLoading && logs.length === 0
    ? 'Append-only PostgreSQL security ledger · Read-only for administrators'
    : total === 0
      ? 'No audit events match the current filter.'
      : `${total} immutable audit ${total === 1 ? 'record' : 'records'} captured by database security triggers.`;

  return (
    <div className="page page-admin">
      <div className="page-head page-head-compact">
        <div>
          <h1 className="page-title">Audit log</h1>
          <p className="page-sub num">{findingLine}</p>
        </div>
        <div className="row" style={{ gap: '8px' }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void fetchLogs(true)}
            disabled={isLoading}
          >
            <RefreshCw size={14} aria-hidden="true" />
            Refresh
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={handleExportCsv}
            disabled={logs.length === 0}
          >
            <Download size={14} aria-hidden="true" />
            Export CSV
          </button>
        </div>
      </div>

      <div className="stack stack-compact">
        <AdminStatStrip
          stats={stats}
          activeSection="audit"
          onSelectAccountFilter={onNavigateAccounts}
          onSelectCourses={onNavigateCourses}
        />

        <section className="panel panel-compact" aria-label="Security audit log">
          <div className="admin-toolbar">
            <div className="admin-toolbar-controls">
              <label className="search-field admin-search">
                <Search size={15} aria-hidden="true" className="search-icon" />
                <input
                  className="input"
                  type="search"
                  name="admin-audit-search"
                  autoComplete="off"
                  spellCheck={false}
                  value={searchInput}
                  onChange={(e) => setSearchInput(e.target.value)}
                  placeholder="Search actor, table, ID, or values…"
                  aria-label="Search audit logs"
                />
              </label>

              <select
                className="select audit-action-select"
                aria-label="Filter by action type"
                value={actionType}
                onChange={(e) => {
                  const next = e.target.value as '' | AuditActionType;
                  setActionType(next);
                  setPage(0);
                }}
              >
                {ACTION_OPTIONS.map((opt) => (
                  <option key={opt.value || 'all'} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>

              <div className="admin-audit-dates">
                <input
                  className="input admin-audit-date"
                  type="date"
                  aria-label="From date"
                  value={dateFrom}
                  onChange={(e) => {
                    setDateFrom(e.target.value);
                    setPage(0);
                  }}
                />
                <span className="muted" aria-hidden="true">–</span>
                <input
                  className="input admin-audit-date"
                  type="date"
                  aria-label="To date"
                  value={dateTo}
                  onChange={(e) => {
                    setDateTo(e.target.value);
                    setPage(0);
                  }}
                />
              </div>

              {actionType !== 'SUBMISSION_HISTORY' && (
                <button
                  type="button"
                  className={`btn btn-sm admin-filter-toggle${includeSubmissions ? ' is-active-neutral' : ''}`}
                  aria-pressed={includeSubmissions}
                  onClick={() => {
                    setIncludeSubmissions((prev) => !prev);
                    setPage(0);
                  }}
                >
                  Include submissions
                </button>
              )}

              {hasActiveFilters && (
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  onClick={resetFilters}
                >
                  <X size={13} aria-hidden="true" />
                  Clear
                </button>
              )}
            </div>

            <span className="panel-note num">
              {total === 0 ? '0 events' : `${startIndex}–${endIndex} of ${total}`}
            </span>
          </div>

          {loadError && (
            <div className="notice notice-negative" role="alert" style={{ marginTop: '12px' }}>
              <ShieldAlert size={16} aria-hidden="true" />
              <span>{loadError}</span>
            </div>
          )}

          <SkeletonHandoff
            loading={isLoading}
            skeleton={(
              <div style={{ paddingTop: '8px' }}>
                <ListRowsSkeleton rows={8} />
              </div>
            )}
          >
            {logs.length === 0 ? (
              <div className="empty-state" style={{ padding: '36px 16px' }}>
                <p className="empty-title">No audit events found</p>
                <p className="empty-sub">
                  {hasActiveFilters
                    ? 'Try adjusting your action filter, date range, or search query.'
                    : 'Database security triggers automatically log account verifications, role/CR changes, gradebook edits, and course deletions.'}
                </p>
              </div>
            ) : (
              <div className="table-wrap">
                <table className="table table-compact">
                  <thead>
                    <tr>
                      <th style={{ width: '32px' }} aria-label="Details" />
                      <th>Timestamp</th>
                      <th>Actor</th>
                      <th>Action</th>
                      <th>Target</th>
                      <th>Summary</th>
                    </tr>
                  </thead>
                  <tbody>
                    {logs.map((entry) => {
                      const meta = ACTION_META[entry.action_type] ?? {
                        label: entry.action_type,
                        tone: 'neutral' as const,
                      };
                      const ts = formatTimestamp(entry.created_at);
                      const summary = summarizeChanges(entry);
                      const isExpanded = expandedIds.has(entry.audit_id);
                      const totalFieldCount = new Set([
                        ...Object.keys(entry.old_values ?? {}),
                        ...Object.keys(entry.new_values ?? {}),
                      ]).size;

                      return (
                        <React.Fragment key={entry.audit_id}>
                          <tr
                            className={isExpanded ? 'audit-row-expanded' : undefined}
                            onClick={() => toggleExpanded(entry.audit_id)}
                            style={{ cursor: 'pointer' }}
                          >
                            <td>
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm btn-icon"
                                aria-label={isExpanded ? 'Collapse details' : 'Expand details'}
                                aria-expanded={isExpanded}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  toggleExpanded(entry.audit_id);
                                }}
                              >
                                {isExpanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                              </button>
                            </td>
                            <td className="num" style={{ whiteSpace: 'nowrap' }}>
                              <div>{ts.date}</div>
                              {ts.time && <div className="muted" style={{ fontSize: '0.75rem' }}>{ts.time}</div>}
                            </td>
                            <td>
                              {entry.actor_name || entry.actor_email ? (
                                <div>
                                  <div style={{ fontWeight: 500 }}>
                                    {entry.actor_name || entry.actor_email}
                                  </div>
                                  <div className="muted" style={{ fontSize: '0.75rem' }}>
                                    {entry.actor_email ?? `User #${entry.actor_user_id}`}
                                    {entry.actor_role ? ` · ${entry.actor_role}` : ''}
                                  </div>
                                </div>
                              ) : (
                                <span className="muted">
                                  {entry.actor_user_id ? `User #${entry.actor_user_id}` : 'System / trigger'}
                                </span>
                              )}
                            </td>
                            <td style={{ whiteSpace: 'nowrap' }}>
                              <span className={`pill audit-pill-${meta.tone}`}>{meta.label}</span>
                            </td>
                            <td className="num" style={{ whiteSpace: 'nowrap' }}>
                              <span className="audit-target">
                                {entry.target_table} #{entry.target_record_id}
                              </span>
                            </td>
                            <td>
                              {summary.length === 0 ? (
                                <span className="muted">—</span>
                              ) : (
                                <div className="audit-diff-list">
                                  {summary.map((line) => (
                                    <span key={line.key} className="audit-diff-chip">
                                      <span className="audit-diff-key">{line.key}:</span>{' '}
                                      {line.before === HIDDEN_VALUE || line.after === HIDDEN_VALUE ? (
                                        <span className="muted">hidden</span>
                                      ) : line.before !== undefined && line.after !== undefined ? (
                                        <>
                                          <span className="audit-diff-old">{line.before}</span>
                                          <span className="muted"> → </span>
                                          <span className="audit-diff-new">{line.after}</span>
                                        </>
                                      ) : line.after !== undefined ? (
                                        <span className="audit-diff-new">{line.after}</span>
                                      ) : (
                                        <span className="audit-diff-old">{line.before}</span>
                                      )}
                                    </span>
                                  ))}
                                  {totalFieldCount > summary.length && (
                                    <span className="muted" style={{ fontSize: '0.75rem' }}>
                                      +{totalFieldCount - summary.length} more
                                    </span>
                                  )}
                                </div>
                              )}
                            </td>
                          </tr>
                          {isExpanded && (
                            <tr className="audit-detail-row">
                              <td colSpan={6}>
                                <div className="audit-json-grid">
                                  <div>
                                    <div className="audit-json-label">Previous values (old_values)</div>
                                    <pre className="audit-json-pre">
                                      {entry.old_values ? JSON.stringify(entry.old_values, null, 2) : 'null'}
                                    </pre>
                                  </div>
                                  <div>
                                    <div className="audit-json-label">Updated values (new_values)</div>
                                    <pre className="audit-json-pre">
                                      {entry.new_values ? JSON.stringify(entry.new_values, null, 2) : 'null'}
                                    </pre>
                                  </div>
                                </div>
                              </td>
                            </tr>
                          )}
                        </React.Fragment>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </SkeletonHandoff>

          {(page > 0 || hasMore) && (
            <div className="pagination-bar admin-pagination">
              <span className="muted num" style={{ fontSize: '0.82rem' }}>
                Page {page + 1} · Showing {startIndex}–{endIndex} of {total}
              </span>
              <div className="row" style={{ gap: '8px' }}>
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
      </div>
    </div>
  );
};
