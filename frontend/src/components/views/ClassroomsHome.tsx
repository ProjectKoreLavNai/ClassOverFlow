import React, { Suspense, lazy, useEffect, useMemo, useState } from 'react';
import { Plus, UserPlus } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import { ClassroomAcademicFacade } from '../../patterns/facade/ClassroomAcademicFacade';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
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

// A thin ring in the course's colour; the track is the whole syllabus, the arc the covered share.
const CoverageRing: React.FC<{ pct: number | null; color: string }> = React.memo(({ pct, color }) => {
  const r = 28;
  const circumference = 2 * Math.PI * r;
  return (
    <div className="ring" role="img" aria-label={pct === null ? 'No syllabus topics yet' : `${pct}% of the syllabus covered`}>
      <svg width="68" height="68" viewBox="0 0 68 68" aria-hidden="true">
        <circle cx="34" cy="34" r={r} fill="none" stroke="var(--track)" strokeWidth="6" />
        {(pct ?? 0) > 0 && (
          <circle
            cx="34"
            cy="34"
            r={r}
            fill="none"
            stroke={color}
            strokeWidth="6"
            strokeLinecap="round"
            strokeDasharray={`${(circumference * (pct ?? 0)) / 100} ${circumference}`}
            transform="rotate(-90 34 34)"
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

  const isStudent = session?.role === 'student' || session?.role === 'cr';
  // The backend course list is already scoped to courses this user can access.
  const displayedCourses = courses;
  const paginatedCourses = useMemo(
    () => displayedCourses.slice(0, visibleCount),
    [displayedCourses, visibleCount]
  );

  // If a course is selected, render the Course Detail Workspace
  const selectedCourse = selectedCode ? facade.getCourseByCode(selectedCode) ?? null : null;
  // For students, ONLY enrolled courses can be opened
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

  return (
    <div className="page">
      {/* Title & Action Bar */}
      <div className="page-head">
        <div>
          <h1 className="page-title">{isStudent || session?.role === 'teacher' ? 'My classrooms' : 'All classrooms'}</h1>
          <p className="page-sub">
            {isLoadingCourses
              ? 'Loading classrooms…'
              : courseCount === 1
                ? '1 course this semester'
                : `${courseCount} courses this semester`}
          </p>
        </div>

        <div className="page-actions">
          {/* Join Course for students, CRs, and teachers */}
          {session?.canJoinCourse() && (
            <button className="btn btn-primary" onClick={handleJoinCourseClick} id="btn-join-course-home">
              <UserPlus size={16} aria-hidden="true" />
              <span>Join course</span>
            </button>
          )}

          {/* Feature only visible if user has course creation authority */}
          {session?.canCreateCourse() && (
            <button className="btn btn-primary" onClick={handleCreateCourseClick}>
              <Plus size={16} aria-hidden="true" />
              <span>Create course</span>
            </button>
          )}
        </div>
      </div>

      {isLoadingCourses && displayedCourses.length === 0 ? (
        <CourseGridSkeleton count={4} />
      ) : displayedCourses.length === 0 ? (
        <div className="panel" style={{ maxWidth: '560px' }}>
          <h2 className="panel-title">{courseLoadError ? 'Courses could not be loaded' : "You haven't joined a course yet"}</h2>
          <p className="muted" style={{ margin: '6px 0 16px' }}>
            {courseLoadError || 'Ask your teacher or CR for the class code, then join with it here.'}
          </p>
          {isStudent && <button className="btn btn-primary" onClick={handleJoinCourseClick}>
            <UserPlus size={16} aria-hidden="true" />
            <span>Join with a class code</span>
          </button>}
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

              // Title without its code prefix; section and room without the credits
              const cleanTitle = course.title.replace(/^[A-Z]{2,4}-\d{3,4}:\s*/, '');
              const sectionParts = course.sectionInfo.split('•').map((s) => s.trim()).filter((s) => !/credit/i.test(s));
              const subtitle = [...sectionParts.slice(0, 2), course.instructor].join(' · ');

              const upcomingText = (course.duePreview || '').replace(/^Due\s+/i, '').replace(/^Upcoming:\s*/i, '');

              return (
                <li key={course.code} className="course-card" data-course-card onClick={() => onSelectCode(course.code)}>
                  <div className="course-banner" style={{ backgroundColor: theme.banner }}>
                    <div className="course-code">{course.code}</div>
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

                    <p className="upcoming" title={upcomingText || undefined}>
                      <strong>Upcoming:</strong>
                      <span className="truncate">{upcomingText || 'Nothing due'}</span>
                    </p>
                  </div>

                  <div className="course-foot">
                    <span className="num">
                      {course.studentsCount === 1 ? '1 student' : `${course.studentsCount} students`}
                    </span>

                    <div style={{ display: 'flex', alignItems: 'center', gap: '4px' }}>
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

      {/* Create Course Modal — mounted & downloaded only when opened */}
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

      {/* Join Course Modal — mounted & downloaded only when opened */}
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
