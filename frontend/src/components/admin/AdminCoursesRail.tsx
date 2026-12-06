import React from 'react';
import type { AdminAccountFilter, AdminOverviewStats } from './adminMetrics';

interface Props {
  stats: AdminOverviewStats;
  onSelectAccounts?: (filter: AdminAccountFilter) => void;
}

export const AdminCoursesRail: React.FC<Props> = ({ stats, onSelectAccounts }) => {
  const maxStudents = stats.topCourses.reduce(
    (max, course) => Math.max(max, course.students_count ?? 0),
    0
  );
  const avgEnrollment = stats.coursesCount > 0
    ? (stats.totalEnrollments / stats.coursesCount).toFixed(1)
    : '0.0';

  return (
    <aside className="admin-rail" aria-label="Course enrollment overview">
      <section className="panel panel-compact" aria-labelledby="rail-enrollment-title">
        <div className="rail-head">
          <h2 id="rail-enrollment-title" className="rail-title">Largest courses</h2>
          <span className="panel-note num">
            {stats.isLoaded ? `${stats.totalEnrollments} enrollments` : 'Loading…'}
          </span>
        </div>

        {!stats.isLoaded ? (
          <p className="rail-empty">Loading course enrollments…</p>
        ) : stats.topCourses.length === 0 ? (
          <p className="rail-empty">No courses created in this semester yet.</p>
        ) : (
          <ul className="rail-bars">
            {stats.topCourses.map((course, idx) => {
              const count = course.students_count ?? 0;
              const widthPct = maxStudents > 0 ? Math.round((count / maxStudents) * 100) : 0;
              return (
                <li key={course.course_id} className="rail-bar-item">
                  <div className="rail-bar-head">
                    <span className="rail-bar-name truncate">
                      <span className="rail-bar-code num">{course.course_code}</span>
                      {' · '}
                      {course.course_name}
                    </span>
                    <span className="rail-bar-val num">{count}</span>
                  </div>
                  <div className="rail-bar-track" aria-hidden="true">
                    {widthPct > 0 && (
                      <span
                        className={`rail-bar-fill${idx === 0 ? ' is-lead' : ''}`}
                        style={{ width: `${widthPct}%` }}
                      />
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="panel panel-compact" aria-labelledby="rail-health-title">
        <div className="rail-head">
          <h2 id="rail-health-title" className="rail-title">Catalog summary</h2>
        </div>

        <dl className="rail-kv">
          <div className="rail-kv-row">
            <dt>Active courses</dt>
            <dd className="num">
              {stats.isLoaded ? stats.coursesCount : <span className="skeleton skeleton-num" aria-hidden="true" />}
            </dd>
          </div>
          <div className="rail-kv-row">
            <dt>Average class size</dt>
            <dd className="num">
              {stats.isLoaded ? `${avgEnrollment} students` : <span className="skeleton skeleton-num" aria-hidden="true" />}
            </dd>
          </div>
          <div className="rail-kv-row">
            <dt>Zero-enrollment courses</dt>
            <dd className={`num${stats.isLoaded && stats.emptyCoursesCount > 0 ? ' is-muted-warn' : ''}`}>
              {stats.isLoaded ? stats.emptyCoursesCount : <span className="skeleton skeleton-num" aria-hidden="true" />}
            </dd>
          </div>
          <div className="rail-kv-row">
            <dt>Faculty accounts</dt>
            <dd className="num">
              {stats.isLoaded ? stats.roleCounts.teacher : <span className="skeleton skeleton-num" aria-hidden="true" />}
            </dd>
          </div>
        </dl>

        {stats.isLoaded && stats.pendingCount > 0 && onSelectAccounts && (
          <div className="rail-callout">
            <span className="num">
              {stats.pendingCount} {stats.pendingCount === 1 ? 'account' : 'accounts'} waiting for verification
            </span>
            <button
              type="button"
              className="link-button"
              onClick={() => onSelectAccounts({ role: '', verification: 'pending' })}
            >
              Review
            </button>
          </div>
        )}
      </section>
    </aside>
  );
};
