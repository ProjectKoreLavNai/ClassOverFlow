import React from 'react';
import type { AdminAccountFilter, AdminOverviewStats } from './adminMetrics';

interface Props {
  stats: AdminOverviewStats;
  activeSection: 'accounts' | 'courses';
  accountFilter?: AdminAccountFilter;
  onSelectAccountFilter?: (filter: AdminAccountFilter) => void;
  onSelectCourses?: () => void;
}

export const AdminStatStrip: React.FC<Props> = ({
  stats,
  activeSection,
  accountFilter,
  onSelectAccountFilter,
  onSelectCourses,
}) => {
  const isPendingFocused = activeSection === 'accounts' && accountFilter?.verification === 'pending';
  const isAllAccountsFocused =
    activeSection === 'accounts'
    && (!accountFilter || (accountFilter.role === '' && accountFilter.verification === 'all'));
  const isFacultyFocused =
    activeSection === 'accounts'
    && accountFilter?.role === 'teacher'
    && accountFilter?.verification === 'all';

  return (
    <section className="admin-kpi-strip" aria-label="Platform overview">
      <div className="stat-strip stat-strip-compact">
        <button
          type="button"
          className={`stat stat-action${isAllAccountsFocused ? ' is-current' : ''}`}
          onClick={() => onSelectAccountFilter?.({ role: '', verification: 'all' })}
        >
          <span className="stat-label">Total accounts</span>
          <span className="stat-value num">
            {stats.isLoaded ? stats.totalUsers : <span className="skeleton skeleton-kpi" aria-hidden="true" />}
          </span>
          <span className="stat-note num">
            {stats.isLoaded ? `${stats.verifiedCount} verified` : 'Loading directory…'}
          </span>
        </button>

        <button
          type="button"
          className={`stat stat-action${isPendingFocused ? ' is-current' : ''}`}
          onClick={() => onSelectAccountFilter?.({ role: '', verification: 'pending' })}
        >
          <span className="stat-label">Pending verification</span>
          <span
            className={`stat-value num${stats.isLoaded && stats.pendingCount > 0 ? ' is-attention' : stats.isLoaded ? ' is-clear' : ''}`}
          >
            {stats.isLoaded ? stats.pendingCount : <span className="skeleton skeleton-kpi" aria-hidden="true" />}
          </span>
          <span className="stat-note">
            {!stats.isLoaded
              ? 'Checking queue…'
              : stats.pendingCount > 0
                ? 'Awaiting approval'
                : 'All accounts verified'}
          </span>
        </button>

        <button
          type="button"
          className={`stat stat-action${activeSection === 'courses' ? ' is-current' : ''}`}
          onClick={() => onSelectCourses?.()}
        >
          <span className="stat-label">Active courses</span>
          <span className="stat-value num">
            {stats.isLoaded ? stats.coursesCount : <span className="skeleton skeleton-kpi" aria-hidden="true" />}
          </span>
          <span className="stat-note num">
            {stats.isLoaded ? `${stats.totalEnrollments} enrollments` : 'Loading courses…'}
          </span>
        </button>

        <button
          type="button"
          className={`stat stat-action${isFacultyFocused ? ' is-current' : ''}`}
          onClick={() => onSelectAccountFilter?.({ role: 'teacher', verification: 'all' })}
        >
          <span className="stat-label">Faculty</span>
          <span className="stat-value num">
            {stats.isLoaded ? stats.roleCounts.teacher : <span className="skeleton skeleton-kpi" aria-hidden="true" />}
          </span>
          <span className="stat-note num">
            {stats.isLoaded
              ? `${stats.roleCounts.student} students · ${stats.roleCounts.cr} CR · ${stats.roleCounts.admin} admin`
              : 'Loading roles…'}
          </span>
        </button>
      </div>
    </section>
  );
};
