import React, { Suspense, lazy, useCallback, useEffect, useMemo, useState } from 'react';
import { Archive, ArchiveRestore, ArrowRight, Check, Copy, EyeOff, GraduationCap, LogOut, Plus, Search, UserPlus, Users } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import { ClassroomAcademicFacade } from '../../patterns/facade/ClassroomAcademicFacade';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
import api from '../../services/api';
import { getCourseTheme } from '../../utils/courseTheme';
import { CourseGridSkeleton, PageSkeleton } from '../ui/Skeleton';

const CourseDetailView = lazy(() =>
  import('../classroom/CourseDetailView').then((m) => ({ default: m.CourseDetailView }))
);
const CreateCourseModal = lazy(() =>
  import('../classroom/CreateCourseModal').then((m) => ({ default: m.CreateCourseModal }))
);
const JoinCourseModal = lazy(() =>
  import('../classroom/JoinCourseModal').then((m) => ({ default: m.JoinCourseModal }))
);

const COURSES_PAGE_SIZE = 12;
type TeacherCourseFilter = 'teaching' | 'archived' | 'enrolled';

// Compact helper to copy text with clipboard fallback
const copyText = async (text: string): Promise<boolean> => {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const input = document.createElement('textarea');
    input.value = text;
    input.setAttribute('readonly', '');
    input.style.position = 'fixed';
    input.style.opacity = '0';
    document.body.appendChild(input);
    let copied = false;
    try {
      input.select();
      copied = document.execCommand('copy');
    } finally {
      input.remove();
    }
    return copied;
  }
};

// A thin ring in the course's colour; used on student/CR cards.
const CoverageRing: React.FC<{ pct: number | null; color: string }> = React.memo(({ pct, color }) => {
  const r = 24;
  const circumference = 2 * Math.PI * r;
  return (
    <div className="ring" role="img" aria-label={pct === null ? 'No syllabus topics yet' : `${pct}% of the syllabus covered`}>
      <svg width="58" height="58" viewBox="0 0 58 58" aria-hidden="true">
        <circle cx="29" cy="29" r={r} fill="none" stroke="var(--track)" strokeWidth="5" />
        {(pct ?? 0) > 0 && (
          <circle
            cx="29"
            cy="29"
            r={r}
            fill="none"
            stroke={color}
            strokeWidth="5"
            strokeLinecap="round"
            strokeDasharray={`${(circumference * (pct ?? 0)) / 100} ${circumference}`}
            transform="rotate(-90 29 29)"
          />
        )}
      </svg>
      <span className="ring-value num">{pct === null ? '–' : `${pct}%`}</span>
    </div>
  );
});

interface Props {
  // The open course lives in App so the sidebar's course list can open one too.
  selectedCode: string | null;
  onSelectCode: (code: string | null) => void;
}

export const ClassroomsHome: React.FC<Props> = ({ selectedCode, onSelectCode }) => {
  const { session, setViolation } = useAuth();
  const facade = ClassroomAcademicFacade.getInstance();

  const [courses, setCourses] = useState<CourseBlueprint[]>(() => facade.getCourses());
  const [isLoadingCourses, setIsLoadingCourses] = useState<boolean>(() => !facade.hasSynced());
  const [courseLoadError, setCourseLoadError] = useState<string | null>(null);
  const [visibleCount, setVisibleCount] = useState<number>(COURSES_PAGE_SIZE);
  const [, setRenderTrigger] = useState(0);
  const refreshCourses = () => {
    setCourses(facade.getCourses());
    setRenderTrigger((n) => n + 1);
  };
  const [isCreateOpen, setIsCreateOpen] = useState(false);
  const [isJoinOpen, setIsJoinOpen] = useState(false);
  const [joinPrefillCode, setJoinPrefillCode] = useState('');
  const [studentClassView, setStudentClassView] = useState<'active' | 'archived' | 'hidden'>('active');

  // Teacher workspace filter, search, and quick class-code copy
  const [teacherFilter, setTeacherFilter] = useState<TeacherCourseFilter>('teaching');
  const [teacherSearch, setTeacherSearch] = useState('');
  const [copiedCourseCode, setCopiedCourseCode] = useState<string | null>(null);
  const [copyAnnouncement, setCopyAnnouncement] = useState<string>('');

  useEffect(() => {
    let active = true;
    if (!facade.hasSynced()) {
      setIsLoadingCourses(true);
    }
    const unsubscribe = facade.subscribe((nextCourses) => {
      if (active) setCourses(nextCourses);
    });
    facade.syncWithBackend()
      .then(() => {
        if (active) {
          setCourses(facade.getCourses());
          setCourseLoadError(null);
        }
      })
      .catch((error: unknown) => {
        if (active) setCourseLoadError(error instanceof Error ? error.message : 'Unable to load courses');
      })
      .finally(() => {
        if (active) setIsLoadingCourses(false);
      });
    return () => {
      active = false;
      unsubscribe();
    };
  }, [facade, session?.id, session?.role]);

  const handleCreateCourseClick = () => {
    // Pattern 3: Proxy Check
    const check = SecurityBouncerProxy.inspectAction('create_course', session);
    if (!check.allowed) {
      setViolation(check);
      return;
    }
    setIsCreateOpen(true);
  };

  const handleJoinCourseClick = () => {
    // Pattern 3: Proxy Check
    const check = SecurityBouncerProxy.inspectAction('join_course', session);
    if (!check.allowed) {
      setViolation(check);
      return;
    }
    setJoinPrefillCode('');
    setIsJoinOpen(true);
  };

  const handleQuickCopyCode = useCallback(async (course: CourseBlueprint) => {
    let classCode = course.cohortCode;
    if (!classCode && course.courseId) {
      try {
        const res = await api.generateCourseClassCode(course.courseId);
        classCode = res.class_code;
        course.cohortCode = classCode;
      } catch {
        setCopyAnnouncement(`Unable to fetch class code for ${course.code}.`);
        return;
      }
    }
    if (!classCode) return;
    const ok = await copyText(classCode);
    if (ok) {
      setCopiedCourseCode(course.code);
      setCopyAnnouncement(`Copied class code ${classCode} for ${course.code}.`);
      window.setTimeout(() => {
        setCopiedCourseCode((current) => (current === course.code ? null : current));
      }, 2400);
    }
  }, []);

  const handleArchiveCourse = async (course: CourseBlueprint) => {
    if (!course.courseId) return;
    try {
      await api.archiveCourse(course.courseId);
      await facade.syncWithBackend(true);
      refreshCourses();
    } catch (error) {
      setCourseLoadError(error instanceof Error ? error.message : 'Unable to archive course');
    }
  };

  const handleUnarchiveCourse = async (course: CourseBlueprint) => {
    if (!course.courseId) return;
    try {
      await api.unarchiveCourse(course.courseId);
      await facade.syncWithBackend(true);
      refreshCourses();
    } catch (error) {
      setCourseLoadError(error instanceof Error ? error.message : 'Unable to unarchive course');
    }
  };

  const handleHideCourse = async (course: CourseBlueprint) => {
    if (!course.courseId) return;
    try {
      await api.hideCourse(course.courseId);
      await facade.syncWithBackend(true);
      refreshCourses();
    } catch (error) {
      setCourseLoadError(error instanceof Error ? error.message : 'Unable to hide course');
    }
  };

  const handleUnhideCourse = async (course: CourseBlueprint) => {
    if (!course.courseId) return;
    try {
      await api.unhideCourse(course.courseId);
      await facade.syncWithBackend(true);
      refreshCourses();
    } catch (error) {
      setCourseLoadError(error instanceof Error ? error.message : 'Unable to unhide course');
    }
  };

  const handleLeaveCourse = async (course: CourseBlueprint) => {
    if (!course.courseId) return;
    if (!window.confirm(`Leave ${course.code}: ${course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '')}? Your submitted work and history will be preserved.`)) return;
    try {
      await api.leaveCourse(course.courseId);
      await facade.syncWithBackend(true);
      refreshCourses();
    } catch (error) {
      setCourseLoadError(error instanceof Error ? error.message : 'Unable to leave course');
    }
  };

  const isTeacher = session?.role === 'teacher';
  const isStudent = session?.role === 'student' || session?.role === 'cr';
  const activeStudentCourses = courses.filter((course) => course.isActive && !course.isHidden);
  const archivedStudentCourses = courses.filter((course) => !course.isActive);
  const hiddenStudentCourses = courses.filter((course) => course.isActive && course.isHidden);
  const displayedCourses = isStudent
    ? studentClassView === 'archived'
      ? archivedStudentCourses
      : studentClassView === 'hidden'
        ? hiddenStudentCourses
        : activeStudentCourses
    : courses;

  const teachingCourses = useMemo(
    () => (isTeacher && session ? displayedCourses.filter((c) => facade.isTeacherCreator(c, session) && c.isActive) : []),
    [displayedCourses, facade, isTeacher, session]
  );

  const archivedTeachingCourses = useMemo(
    () => (isTeacher && session ? displayedCourses.filter((c) => facade.isTeacherCreator(c, session) && !c.isActive) : []),
    [displayedCourses, facade, isTeacher, session]
  );

  const enrolledCourses = useMemo(
    () => (isTeacher && session ? displayedCourses.filter((c) => !facade.isTeacherCreator(c, session)) : []),
    [displayedCourses, facade, isTeacher, session]
  );

  const filteredTeacherCourses = useMemo(() => {
    if (!isTeacher) return displayedCourses;
    const base = teacherFilter === 'teaching'
      ? teachingCourses
      : teacherFilter === 'archived'
        ? archivedTeachingCourses
        : enrolledCourses;
    const term = teacherSearch.trim().toLowerCase();
    if (!term) return base;
    return base.filter((c) => (
      c.code.toLowerCase().includes(term)
      || c.title.toLowerCase().includes(term)
      || (c.cohortCode || '').toLowerCase().includes(term)
    ));
  }, [archivedTeachingCourses, displayedCourses, enrolledCourses, isTeacher, teacherFilter, teacherSearch, teachingCourses]);

  const paginatedCourses = useMemo(
    () => (isTeacher ? filteredTeacherCourses : displayedCourses).slice(0, visibleCount),
    [displayedCourses, filteredTeacherCourses, isTeacher, visibleCount]
  );

  // If a course is selected, render the Course Detail Workspace
  const selectedCourse = selectedCode ? facade.getCourseByCode(selectedCode) ?? null : null;
  const isBlocked = !!selectedCourse && !displayedCourses.some((item) => item.courseId === selectedCourse.courseId);
  useEffect(() => {
    if (!isLoadingCourses && (isBlocked || (selectedCode && !selectedCourse))) onSelectCode(null);
  }, [isLoadingCourses, isBlocked, selectedCode, selectedCourse, onSelectCode]);

  if (selectedCourse && !isBlocked) {
    return (
      <Suspense fallback={<PageSkeleton title={selectedCourse.code} />}>
        <CourseDetailView
          course={selectedCourse}
          onBack={() => {
            onSelectCode(null);
            refreshCourses();
          }}
          onCourseUpdated={(updated) => {
            onSelectCode(updated.code);
            refreshCourses();
          }}
        />
      </Suspense>
    );
  }

  const courseCount = displayedCourses.length;

  // ============================================================================
  // TEACHER HOME WORKSPACE (simple, clean Google Classroom–inspired grid)
  // ============================================================================
  if (isTeacher) {
    const activeGroupCourses = teacherFilter === 'teaching'
      ? teachingCourses
      : teacherFilter === 'archived'
        ? archivedTeachingCourses
        : enrolledCourses;
    const activeGroupCount = activeGroupCourses.length;
    const subtitleLine = isLoadingCourses
      ? 'Loading classrooms…'
      : teacherFilter === 'teaching'
        ? activeGroupCount === 1
          ? '1 course you created'
          : `${activeGroupCount} courses you created`
        : teacherFilter === 'archived'
          ? activeGroupCount === 1
            ? '1 archived course'
            : `${activeGroupCount} archived courses`
          : activeGroupCount === 1
          ? '1 course you joined'
          : `${activeGroupCount} courses you joined`;

    return (
      <div className="page page-teacher">
        <div className="page-head page-head-compact">
          <div>
            <h1 className="page-title">
              {teacherFilter === 'teaching' ? 'Active Courses' : teacherFilter === 'archived' ? 'Archived Courses' : 'Enrolled'}
            </h1>
            <p className="page-sub num">{subtitleLine}</p>
          </div>

          <div className="page-actions">
            {session?.canJoinCourse() && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={handleJoinCourseClick}
                id="btn-join-course-home"
              >
                <UserPlus size={15} aria-hidden="true" />
                <span>Join course</span>
              </button>
            )}
            {session?.canCreateCourse() && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={handleCreateCourseClick}
              >
                <Plus size={15} aria-hidden="true" />
                <span>Create course</span>
              </button>
            )}
          </div>
        </div>

        <span className="visually-hidden" aria-live="polite">{copyAnnouncement}</span>

        <div className="stack stack-compact">
          {/* Google Classroom–inspired Teaching / Enrolled switcher + search */}
          <div className="teacher-toolbar">
            <div className="teacher-segment" role="group" aria-label="Course membership view">
              <button
                type="button"
                className={`teacher-segment-btn${teacherFilter === 'teaching' ? ' is-selected' : ''}`}
                aria-pressed={teacherFilter === 'teaching'}
                onClick={() => {
                  setTeacherFilter('teaching');
                  setVisibleCount(COURSES_PAGE_SIZE);
                }}
              >
                {teacherFilter === 'teaching'
                  ? <Check size={14} strokeWidth={2.2} aria-hidden="true" />
                  : <Users size={14} strokeWidth={1.75} aria-hidden="true" />}
                <span>Teaching</span>
              </button>

              <button
                type="button"
                className={`teacher-segment-btn${teacherFilter === 'enrolled' ? ' is-selected' : ''}`}
                aria-pressed={teacherFilter === 'enrolled'}
                onClick={() => {
                  setTeacherFilter('enrolled');
                  setVisibleCount(COURSES_PAGE_SIZE);
                }}
              >
                {teacherFilter === 'enrolled'
                  ? <Check size={14} strokeWidth={2.2} aria-hidden="true" />
                  : <GraduationCap size={14} strokeWidth={1.75} aria-hidden="true" />}
                <span>Enrolled</span>
              </button>
              <button
                type="button"
                className={`teacher-segment-btn${teacherFilter === 'archived' ? ' is-selected' : ''}`}
                aria-pressed={teacherFilter === 'archived'}
                onClick={() => {
                  setTeacherFilter('archived');
                  setVisibleCount(COURSES_PAGE_SIZE);
                }}
              >
                {teacherFilter === 'archived'
                  ? <Check size={14} strokeWidth={2.2} aria-hidden="true" />
                  : <Archive size={14} strokeWidth={1.75} aria-hidden="true" />}
                <span>Archived Courses</span>
              </button>
            </div>

            {activeGroupCount > 3 && (
              <label className="search-field teacher-search">
                <Search size={14} aria-hidden="true" className="search-icon" />
                <input
                  className="input"
                  type="search"
                  name="teacher-course-search"
                  autoComplete="off"
                  spellCheck={false}
                  value={teacherSearch}
                  onChange={(e) => {
                    setTeacherSearch(e.target.value);
                    setVisibleCount(COURSES_PAGE_SIZE);
                  }}
                  placeholder="Search courses…"
                  aria-label="Search your courses"
                />
              </label>
            )}
          </div>

          {isLoadingCourses && displayedCourses.length === 0 ? (
            <CourseGridSkeleton count={6} />
          ) : activeGroupCount === 0 ? (
            <div className="panel panel-compact" style={{ maxWidth: '520px' }}>
              <h2 className="panel-title">
                {courseLoadError
                  ? 'Courses could not be loaded'
                  : teacherFilter === 'teaching'
                    ? 'No courses created yet'
                    : teacherFilter === 'archived'
                      ? 'No archived courses'
                      : 'No enrolled courses yet'}
              </h2>
              <p className="muted" style={{ margin: '6px 0 14px', fontSize: '0.9rem' }}>
                {courseLoadError
                  || (teacherFilter === 'teaching'
                    ? 'Create a course to share its class code and manage classwork, attendance, and grades.'
                    : teacherFilter === 'archived'
                      ? 'Courses you archive will appear here. Restore one to make it active for everyone again.'
                      : 'Courses you join with a class code appear here.')}
              </p>
              {teacherFilter === 'teaching' ? (
                <button type="button" className="btn btn-primary btn-sm" onClick={handleCreateCourseClick}>
                  <Plus size={15} aria-hidden="true" />
                  <span>Create course</span>
                </button>
              ) : session?.canJoinCourse() ? (
                <button type="button" className="btn btn-primary btn-sm" onClick={handleJoinCourseClick}>
                  <UserPlus size={15} aria-hidden="true" />
                  <span>Join course</span>
                </button>
              ) : null}
            </div>
          ) : paginatedCourses.length === 0 ? (
            <div className="panel panel-compact">
              <p className="muted" style={{ fontSize: '0.9rem' }}>
                No courses match your search.{' '}
                <button
                  type="button"
                  className="link-button"
                  onClick={() => setTeacherSearch('')}
                >
                  Clear search
                </button>
              </p>
            </div>
          ) : (
            <>
              <ul className="course-grid course-grid-compact" style={{ listStyle: 'none' }}>
                {paginatedCourses.map((course) => {
                  const totalTopics = course.topicsCount ?? course.units.flatMap((u) => u.topics).length;
                  const coveredTopics = course.completedTopicsCount ?? course.units.flatMap((u) => u.topics).filter((t) => t.isCompleted).length;
                  const pct = totalTopics > 0
                    ? Math.round(course.syllabusCoveragePct ?? ((coveredTopics / totalTopics) * 100))
                    : null;

                  const theme = getCourseTheme(course);
                  const cleanTitle = course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '');
                  const sectionParts = course.sectionInfo
                    .split('•')
                    .map((s) => s.trim())
                    .filter((s) => s && !/credit/i.test(s));
                  const subtitle = sectionParts.slice(0, 2).join(' · ') || course.term;
                  const upcomingText = (course.duePreview || '')
                    .replace(/^Due\s+/i, '')
                    .replace(/^Upcoming:\s*/i, '');
                  const isCopied = copiedCourseCode === course.code;

                  return (
                    <li
                      key={course.code}
                      className="course-card course-card-compact"
                      data-course-card
                      onClick={() => onSelectCode(course.code)}
                    >
                      <div className="course-banner course-banner-compact" style={{ backgroundColor: theme.banner }}>
                        <div className="course-banner-top">
                          <span className="course-code truncate">{course.code}</span>
                          {course.cohortCode && (
                            <button
                              type="button"
                              className="course-code-copy"
                              aria-label={`Copy class code ${course.cohortCode} for ${cleanTitle}`}
                              title={`Copy class code: ${course.cohortCode}`}
                              onClick={(e) => {
                                e.stopPropagation();
                                void handleQuickCopyCode(course);
                              }}
                            >
                              {isCopied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
                              <span>{isCopied ? 'Copied' : 'Code'}</span>
                            </button>
                          )}
                        </div>

                        <h2 className="course-title course-title-compact">
                          <button
                            type="button"
                            className="course-open"
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectCode(course.code);
                            }}
                          >
                            {cleanTitle}
                          </button>
                        </h2>
                        <div className="course-meta truncate" title={subtitle}>{subtitle}</div>
                      </div>

                      <div className="course-body course-body-compact">
                        <div className="course-progress-row">
                          <span className="course-progress-label">Syllabus</span>
                          <span className="course-progress-val num">
                            {pct === null ? 'No topics yet' : `${pct}% · ${coveredTopics}/${totalTopics}`}
                          </span>
                        </div>
                        <div className="bar bar-sm" aria-hidden="true">
                          {(pct ?? 0) > 0 && (
                            <div
                              className="bar-fill"
                              style={{ width: `${pct ?? 0}%`, backgroundColor: theme.accent }}
                            />
                          )}
                        </div>

                        {upcomingText && (
                          <p className="course-due-line truncate" title={upcomingText}>
                            <strong>Due:</strong> {upcomingText}
                          </p>
                        )}
                      </div>

                      <div className="course-foot course-foot-compact">
                        <span className="num">
                          {course.studentsCount === 1 ? '1 student' : `${course.studentsCount} students`}
                        </span>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                          <span className="num" style={{ color: course.isActive ? 'var(--success, #2f7d32)' : 'var(--muted)' }}>
                            {course.isActive ? 'Active' : 'Archived'}
                          </span>
                          {course.courseId && session && facade.isTeacherCreator(course, session) && (
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={(e) => {
                                e.stopPropagation();
                                if (course.isActive) void handleArchiveCourse(course);
                                else void handleUnarchiveCourse(course);
                              }}
                            >
                              {course.isActive
                                ? <Archive size={13} aria-hidden="true" />
                                : <ArchiveRestore size={13} aria-hidden="true" />}
                              <span>{course.isActive ? 'Archive Course' : 'Restore Course'}</span>
                            </button>
                          )}
                          <span className="course-foot-open" aria-hidden="true">
                            <span>Open</span>
                            <ArrowRight size={13} />
                          </span>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>

              {filteredTeacherCourses.length > visibleCount && (
                <div className="pagination-bar" style={{ justifyContent: 'center' }}>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setVisibleCount((count) => count + COURSES_PAGE_SIZE)}
                  >
                    Show more courses ({filteredTeacherCourses.length - visibleCount} remaining)
                  </button>
                </div>
              )}
            </>
          )}
        </div>

        {/* Create Course Modal */}
        {isCreateOpen && (
          <Suspense fallback={null}>
            <CreateCourseModal
              isOpen={isCreateOpen}
              onClose={() => setIsCreateOpen(false)}
              onCreated={(newCourse) => {
                refreshCourses();
                onSelectCode(newCourse.code);
              }}
            />
          </Suspense>
        )}

        {/* Join Course Modal */}
        {isJoinOpen && (
          <Suspense fallback={null}>
            <JoinCourseModal
              isOpen={isJoinOpen}
              initialCode={joinPrefillCode}
              onClose={() => setIsJoinOpen(false)}
              onJoined={(joinedCourse) => {
                refreshCourses();
                onSelectCode(joinedCourse.code);
              }}
            />
          </Suspense>
        )}
      </div>
    );
  }

  // ============================================================================
  // STUDENT & CR CLASSROOMS HOME (clean, compact)
  // ============================================================================
  return (
    <div className="page">
      <div className="page-head page-head-compact">
        <div>
          <h1 className="page-title">{isStudent ? 'My classrooms' : 'All classrooms'}</h1>
          <p className="page-sub">
            {isLoadingCourses
              ? 'Loading classrooms…'
              : courseCount === 1
                ? '1 course this semester'
                : `${courseCount} courses this semester`}
          </p>
        </div>

        <div className="page-actions">
          {session?.canJoinCourse() && (
            <button className="btn btn-primary btn-sm" onClick={handleJoinCourseClick} id="btn-join-course-home">
              <UserPlus size={15} aria-hidden="true" />
              <span>Join course</span>
            </button>
          )}
          {session?.canCreateCourse() && (
            <button className="btn btn-primary btn-sm" onClick={handleCreateCourseClick}>
              <Plus size={15} aria-hidden="true" />
              <span>Create course</span>
            </button>
          )}
        </div>
      </div>

      {isStudent && (
        <div className="teacher-segment" role="group" aria-label="Class list">
          <button
            type="button"
            className={`teacher-segment-btn${studentClassView === 'active' ? ' is-selected' : ''}`}
            aria-pressed={studentClassView === 'active'}
            onClick={() => setStudentClassView('active')}
          >
            <Users size={14} aria-hidden="true" />
            <span>Active Courses</span>
            <span className="num">{activeStudentCourses.length}</span>
          </button>
          <button
            type="button"
            className={`teacher-segment-btn${studentClassView === 'archived' ? ' is-selected' : ''}`}
            aria-pressed={studentClassView === 'archived'}
            onClick={() => setStudentClassView('archived')}
          >
            <Archive size={14} aria-hidden="true" />
            <span>Archived Courses</span>
            <span className="num">{archivedStudentCourses.length}</span>
          </button>
          <button
            type="button"
            className={`teacher-segment-btn${studentClassView === 'hidden' ? ' is-selected' : ''}`}
            aria-pressed={studentClassView === 'hidden'}
            onClick={() => setStudentClassView('hidden')}
          >
            <EyeOff size={14} aria-hidden="true" />
            <span>Hidden Courses</span>
            <span className="num">{hiddenStudentCourses.length}</span>
          </button>
        </div>
      )}

      {isLoadingCourses && displayedCourses.length === 0 ? (
        <CourseGridSkeleton count={4} />
      ) : displayedCourses.length === 0 ? (
        <div className="panel" style={{ maxWidth: '560px' }}>
          <h2 className="panel-title">
            {courseLoadError
              ? 'Courses could not be loaded'
              : studentClassView === 'archived'
                ? 'No archived classes'
                : studentClassView === 'hidden'
                  ? 'No hidden courses'
                  : "You haven't joined a course yet"}
          </h2>
          <p className="muted" style={{ margin: '6px 0 16px' }}>
            {courseLoadError
              || (studentClassView === 'archived'
                ? 'Classes archived by your teacher will appear here. You remain enrolled and can still open their materials.'
                : studentClassView === 'hidden'
                  ? 'Courses you hide remain enrolled and can be restored to your active list anytime.'
                  : 'Ask your teacher or CR for the class code, then join with it here.')}
          </p>
          {isStudent && studentClassView === 'active' && (
            <button className="btn btn-primary" onClick={handleJoinCourseClick}>
              <UserPlus size={16} aria-hidden="true" />
              <span>Join with a class code</span>
            </button>
          )}
        </div>
      ) : (
        <>
          <ul className="course-grid" style={{ listStyle: 'none' }}>
            {paginatedCourses.map((course) => {
              const totalTopics = course.topicsCount ?? course.units.flatMap((u) => u.topics).length;
              const coveredTopics = course.completedTopicsCount ?? course.units.flatMap((u) => u.topics).filter((t) => t.isCompleted).length;
              const pct = totalTopics > 0
                ? Math.round(course.syllabusCoveragePct ?? ((coveredTopics / totalTopics) * 100))
                : null;

              const theme = getCourseTheme(course);
              const isEnrolled = isStudent
                ? true
                : session ? facade.isStudentEnrolled(course.code, session.email) : false;

              const cleanTitle = course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '');
              const sectionParts = course.sectionInfo.split('•').map((s) => s.trim()).filter((s) => !/credit/i.test(s));
              const subtitle = [...sectionParts.slice(0, 2), course.instructor].join(' · ');
              const upcomingText = (course.duePreview || '').replace(/^Due\s+/i, '').replace(/^Upcoming:\s*/i, '');

              return (
                <li key={course.code} className="course-card" data-course-card onClick={() => onSelectCode(course.code)}>
                  <div className="course-banner" style={{ backgroundColor: theme.banner }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', gap: '8px' }}>
                      <div className="course-code">{course.code}</div>
                      {!course.isActive && <span className="course-code">Archived</span>}
                    </div>
                    <h2 className="course-title">
                      <button
                        type="button"
                        className="course-open"
                        onClick={(e) => {
                          e.stopPropagation();
                          onSelectCode(course.code);
                        }}
                      >
                        {cleanTitle}
                      </button>
                    </h2>
                    <div className="course-meta truncate" title={subtitle}>{subtitle}</div>
                  </div>

                  <div className="course-body">
                    <div className="coverage">
                      <div style={{ minWidth: 0 }}>
                        <h3 className="coverage-title">Syllabus coverage</h3>
                        <p className="coverage-sub num">
                          {totalTopics === 0 ? 'No topics in the syllabus yet' : `${coveredTopics} of ${totalTopics} topics covered`}
                        </p>
                      </div>
                      <CoverageRing pct={pct} color={theme.accent} />
                    </div>

                    {upcomingText && (
                      <p className="upcoming" title={upcomingText}>
                        <strong>Upcoming:</strong>
                        <span className="truncate">{upcomingText}</span>
                      </p>
                    )}
                  </div>

                  <div className="course-foot">
                    <span className="num">
                      {course.studentsCount === 1 ? '1 student' : `${course.studentsCount} students`}
                    </span>

                    <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
                      {isStudent && isEnrolled && course.isActive && studentClassView === 'active' && (
                        <>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={(e) => {
                              e.stopPropagation();
                              void handleHideCourse(course);
                            }}
                          >
                            <EyeOff size={13} aria-hidden="true" />
                            <span>Hide Course</span>
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={(e) => {
                              e.stopPropagation();
                              void handleLeaveCourse(course);
                            }}
                          >
                            <LogOut size={13} aria-hidden="true" />
                            <span>Leave Course</span>
                          </button>
                        </>
                      )}
                      {isStudent && isEnrolled && course.isActive && studentClassView === 'hidden' && course.courseId && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleUnhideCourse(course);
                          }}
                        >
                          <ArchiveRestore size={13} aria-hidden="true" />
                          <span>Unhide Course</span>
                        </button>
                      )}
                      {isStudent && !isEnrolled && (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            setJoinPrefillCode(course.cohortCode);
                            setIsJoinOpen(true);
                          }}
                        >
                          <UserPlus size={14} aria-hidden="true" />
                          <span>Join</span>
                        </button>
                      )}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>

          {displayedCourses.length > visibleCount && (
            <div className="pagination-bar" style={{ justifyContent: 'center', marginTop: '20px' }}>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setVisibleCount((count) => count + COURSES_PAGE_SIZE)}
              >
                Show more courses ({displayedCourses.length - visibleCount} remaining)
              </button>
            </div>
          )}
        </>
      )}

      {isCreateOpen && (
        <Suspense fallback={null}>
          <CreateCourseModal
            isOpen={isCreateOpen}
            onClose={() => setIsCreateOpen(false)}
            onCreated={(newCourse) => {
              refreshCourses();
              onSelectCode(newCourse.code);
            }}
          />
        </Suspense>
      )}

      {isJoinOpen && (
        <Suspense fallback={null}>
          <JoinCourseModal
            isOpen={isJoinOpen}
            initialCode={joinPrefillCode}
            onClose={() => setIsJoinOpen(false)}
            onJoined={(joinedCourse) => {
              refreshCourses();
              onSelectCode(joinedCourse.code);
            }}
          />
        </Suspense>
      )}
    </div>
  );
};
