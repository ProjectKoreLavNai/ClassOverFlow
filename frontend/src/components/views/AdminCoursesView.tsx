import React, { useEffect, useMemo, useState } from 'react';
import { Search, Trash2 } from 'lucide-react';
import api, { type BackendCourse } from '../../services/api';
import { getCourseTheme } from '../../utils/courseTheme';
import { ListRowsSkeleton } from '../ui/Skeleton';
import { AdminStatStrip } from '../admin/AdminStatStrip';
import { AdminCoursesRail } from '../admin/AdminCoursesRail';
import {
  emitAdminDataChanged,
  type AdminAccountFilter,
  useAdminOverview,
} from '../admin/adminMetrics';
import { HoldButton } from '../ui/HoldButton';
import { SkeletonHandoff } from '../ui/SkeletonHandoff';

const COURSES_PAGE_SIZE = 15;

interface Props {
  onNavigateAccounts?: (filter: AdminAccountFilter) => void;
}

export const AdminCoursesView: React.FC<Props> = ({ onNavigateAccounts }) => {
  const stats = useAdminOverview(true);
  const [courses, setCourses] = useState<BackendCourse[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [courseError, setCourseError] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);

  useEffect(() => {
    let active = true;
    setIsLoading(true);
    api.listCourses()
      .then((list) => {
        if (!active) return;
        setCourses(list);
        setCourseError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setCourseError(error instanceof Error ? error.message : 'Unable to load courses');
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => { active = false; };
  }, []);

  const decommissionCourse = async (course: BackendCourse) => {
    try {
      await api.deleteCourse(course.course_id);
      setCourses((current) => current.filter((entry) => entry.course_id !== course.course_id));
      emitAdminDataChanged();
    } catch (error) {
      setCourseError(error instanceof Error ? error.message : 'Unable to decommission course');
    }
  };

  const filtered = useMemo(() => {
    const term = search.trim().toLowerCase();
    if (!term) return courses;
    return courses.filter(
      (c) =>
        c.course_code.toLowerCase().includes(term)
        || c.course_name.toLowerCase().includes(term)
        || (c.teacher_name || '').toLowerCase().includes(term)
        || (c.teacher_email || '').toLowerCase().includes(term)
    );
  }, [courses, search]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / COURSES_PAGE_SIZE));
  const safePage = Math.min(page, totalPages - 1);
  const pagedCourses = filtered.slice(safePage * COURSES_PAGE_SIZE, (safePage + 1) * COURSES_PAGE_SIZE);

  const findingLine = !stats.isLoaded
    ? 'Semester 3-1 · Computer Science & Engineering catalog'
    : stats.emptyCoursesCount > 0
      ? `${stats.coursesCount} active ${stats.coursesCount === 1 ? 'course' : 'courses'} with ${stats.totalEnrollments} enrollments · ${stats.emptyCoursesCount} with no students yet.`
      : `${stats.coursesCount} active ${stats.coursesCount === 1 ? 'course' : 'courses'} with ${stats.totalEnrollments} total enrollments in Semester 3-1.`;

  return (
    <div className="page page-admin">
      <div className="page-head page-head-compact">
        <div>
          <h1 className="page-title">Course management</h1>
          <p className="page-sub num">{findingLine}</p>
        </div>
      </div>

      <div className="stack stack-compact">
        <AdminStatStrip
          stats={stats}
          activeSection="courses"
          onSelectAccountFilter={onNavigateAccounts}
        />

        <div className="admin-workspace">
          <section className="panel panel-compact" aria-label="Courses directory">
          <div className="admin-toolbar">
            <div className="admin-toolbar-controls">
              <label className="search-field admin-search">
                <Search size={15} aria-hidden="true" className="search-icon" />
                <input
                  className="input"
                  type="search"
                  name="admin-courses-search"
                  autoComplete="off"
                  spellCheck={false}
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setPage(0);
                  }}
                  placeholder="Search code, title, or instructor…"
                  aria-label="Search courses"
                />
              </label>
            </div>

            <span className="panel-note num">
              {filtered.length === courses.length
                ? `${courses.length} courses · Admin decommission authority`
                : `${filtered.length} of ${courses.length} courses`}
            </span>
          </div>

          {courseError && (
            <div className="notice notice-negative" role="alert" style={{ marginBottom: '12px' }}>
              {courseError}
            </div>
          )}

          <SkeletonHandoff
            loading={isLoading && courses.length === 0}
            skeleton={<ListRowsSkeleton rows={5} />}
          >
            <div className="table-wrap">
              <table className="table table-compact table-stack" style={{ minWidth: '790px' }}>
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Course</th>
                    <th>Instructor</th>
                    <th>Class representative</th>
                    <th className="num">Enrolled</th>
                    <th style={{ textAlign: 'right' }}>
                      <span className="visually-hidden">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {pagedCourses.map((course) => {
                    const theme = getCourseTheme({ code: course.course_code });
                    const hasCoverage = typeof course.syllabus_coverage_pct === 'number';
                    return (
                      <tr key={course.course_id}>
                        <td>
                          <span className="admin-course-code">
                            <span
                              className="admin-course-swatch"
                              style={{ backgroundColor: theme.banner }}
                              aria-hidden="true"
                            />
                            <span className="num">{course.course_code}</span>
                          </span>
                        </td>

                        <td>
                          <span style={{ fontWeight: 500 }}>{course.course_name}</span>
                          {hasCoverage && (
                            <span className="cell-sub num">
                              Syllabus {Math.round(course.syllabus_coverage_pct ?? 0)}% covered
                            </span>
                          )}
                        </td>

                        <td className="muted">
                          {course.teacher_name ? (
                            <>
                              <span style={{ color: 'var(--text)' }}>{course.teacher_name}</span>
                              {course.teacher_email && (
                                <span className="cell-sub" translate="no">{course.teacher_email}</span>
                              )}
                            </>
                          ) : (
                            <span translate="no">{course.teacher_email || 'Unassigned'}</span>
                          )}
                        </td>

                        <td>
                          {course.representative_name ? (
                            <span>
                              <span style={{ color: 'var(--text)', fontWeight: 500 }}>{course.representative_name}</span>
                              <span className="cell-sub">Appointed by course teacher</span>
                            </span>
                          ) : <span className="muted">Not appointed</span>}
                        </td>

                        <td className="num">
                          <span className="pill num">{course.students_count ?? 0} students</span>
                        </td>

                        <td style={{ textAlign: 'right' }}>
                          <HoldButton
                            className="btn btn-destructive btn-sm"
                            action={`decommission ${course.course_code}`}
                            consequence="The course is removed permanently."
                            onConfirm={() => void decommissionCourse(course)}
                          >
                            <Trash2 size={14} aria-hidden="true" />
                            <span>Decommission</span>
                          </HoldButton>
                        </td>
                      </tr>
                    );
                  })}
                  {pagedCourses.length === 0 && !courseError && (
                    <tr>
                      <td colSpan={6} className="muted">
                        {courses.length === 0 ? 'No courses created yet.' : 'No courses match your search.'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </SkeletonHandoff>

          {totalPages > 1 && (
            <div className="pagination-bar admin-pagination">
              <span className="panel-note num">Page {safePage + 1} of {totalPages}</span>
              <div style={{ display: 'flex', gap: '8px' }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={safePage === 0}
                  onClick={() => setPage((p) => Math.max(0, p - 1))}
                >
                  Previous
                </button>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={safePage >= totalPages - 1}
                  onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
                >
                  Next
                </button>
              </div>
            </div>
          )}
          </section>

          <AdminCoursesRail stats={stats} onSelectAccounts={onNavigateAccounts} />
        </div>
      </div>
    </div>
  );
};
