import React from 'react';
import { AdminUserManagement } from '../admin/AdminUserManagement';
import { AdminStatStrip } from '../admin/AdminStatStrip';
import { AdminAccountsRail } from '../admin/AdminAccountsRail';
import {
  DEFAULT_ADMIN_ACCOUNT_FILTER,
  type AdminAccountFilter,
  useAdminOverview,
} from '../admin/adminMetrics';

interface Props {
  filter?: AdminAccountFilter;
  onFilterChange?: (next: AdminAccountFilter) => void;
  onNavigateCourses?: () => void;
}

export const AdminAccountsView: React.FC<Props> = ({
  filter = DEFAULT_ADMIN_ACCOUNT_FILTER,
  onFilterChange,
  onNavigateCourses,
}) => {
  const stats = useAdminOverview(true);

  const findingLine = !stats.isLoaded
    ? 'Semester 3-1 · Computer Science & Engineering directory'
    : stats.pendingCount > 0
      ? `${stats.pendingCount} of ${stats.totalUsers} ${stats.totalUsers === 1 ? 'account' : 'accounts'} awaiting verification across Semester 3-1.`
      : `All ${stats.totalUsers} directory ${stats.totalUsers === 1 ? 'account is' : 'accounts are'} verified across Semester 3-1.`;

  const handleFilterChange = (next: AdminAccountFilter) => {
    onFilterChange?.(next);
  };

  return (
    <div className="page page-admin">
      <div className="page-head page-head-compact">
        <div>
          <h1 className="page-title">Account management</h1>
          <p className="page-sub num">{findingLine}</p>
        </div>
      </div>

      <div className="stack stack-compact">
        <AdminStatStrip
          stats={stats}
          activeSection="accounts"
          accountFilter={filter}
          onSelectAccountFilter={handleFilterChange}
          onSelectCourses={onNavigateCourses}
        />

        <div className="admin-workspace">
          <AdminUserManagement filter={filter} onFilterChange={handleFilterChange} />
          <AdminAccountsRail
            stats={stats}
            activeFilter={filter}
            onSelectFilter={handleFilterChange}
          />
        </div>
      </div>
    </div>
  );
};
