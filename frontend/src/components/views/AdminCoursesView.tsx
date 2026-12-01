import React, { useEffect, useMemo, useState } from 'react';
import { Search, Trash2 } from 'lucide-react';
import api, { type BackendCourse } from '../../services/api';
import { ListRowsSkeleton } from '../ui/Skeleton';

const COURSES_PAGE_SIZE = 15;

export const AdminCoursesView: React.FC = () => {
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
    if (!window.confirm(`Permanently decommission ${course.course_code}: ${course.course_name}?`)) return;
    try {
      await api.deleteCourse(course.course_id);
      setCourses((current) => current.filter((entry) => entry.course_id !== course.course_id));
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
        || (c.teacher_email || '').toLowerCase().includes(term)
    );
  }, [courses, search]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / COURSES_PAGE_SIZE));
  const safePage = Math.min(page, totalPages - 1);
  const pagedCourses = filtered.slice(safePage * COURSES_PAGE_SIZE, (safePage + 1) * COURSES_PAGE_SIZE);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">Course management</h1>
          <p className="page-sub">Review every course and retire old ones</p>
        </div>
      </div>

      <div className="stack">
        <section className="panel" aria-labelledby="courses-title">
          <div className="panel-head" style={{ marginBottom: '4px' }}>
            <h2 id="courses-title" className="panel-title">Courses</h2>
            <span className="panel-note num">{filtered.length} courses</span>
          </div>
          <p className="panel-desc" style={{ marginTop: 0, marginBottom: '12px' }}>
            Only administrators can decommission a course.
          </p>

          {courses.length > 6 && (
            <div style={{ marginBottom: '12px', maxWidth: '340px' }}>
              <label className="search-field">
                <Search size={15} aria-hidden="true" className="search-icon" />
                <input
                  className="input"
                  type="search"
                  name="admin-courses-search"
                  autoComplete="off"
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setPage(0);
                  }}
                  placeholder="Search courses or teacher…"
                  aria-label="Search courses"
                />
              </label>
            </div>
          )}

          {isLoading && courses.length === 0 ? (
            <ListRowsSkeleton rows={5} />
          ) : (
            <ul className="rows">
              {courseError && <li className="row notice notice-negative" role="alert">{courseError}</li>}
              {pagedCourses.map((course) => (
                <li key={course.course_id} className="row">
                  <div className="row-main">
                    <span className="row-title">{course.course_code}: {course.course_name}</span>
                    <span className="row-meta">
                      {course.teacher_email || 'Teacher'} · {course.students_count ?? 0} students
                    </span>
                  </div>
                  <button
                    className="btn btn-destructive btn-sm"
                    onClick={() => void decommissionCourse(course)}
                  >
                    <Trash2 size={14} aria-hidden="true" />
                    <span>Decommission</span>
                  </button>
                </li>
              ))}
              {pagedCourses.length === 0 && !courseError && (
                <li className="row muted">No courses match your search.</li>
              )}
            </ul>
          )}

          {totalPages > 1 && (
            <div className="pagination-bar" style={{ marginTop: '14px', paddingTop: '12px', borderTop: '1px solid var(--rule)' }}>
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
      </div>
    </div>
  );
};
