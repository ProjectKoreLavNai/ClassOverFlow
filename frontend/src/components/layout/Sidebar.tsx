import React, { useEffect, useMemo, useState } from 'react';
import {
  Archive,
  BookOpen,
  Calendar,
  CheckSquare,
  ChevronDown,
  ChevronUp,
  Clock,
  GraduationCap,
  Home,
  Library,
  Megaphone,
  ScrollText,
  ShieldCheck,
  Users,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import { ClassroomAcademicFacade } from '../../patterns/facade/ClassroomAcademicFacade';
import { getCourseTheme } from '../../utils/courseTheme';
import api from '../../services/api';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
import {
  DEFAULT_ADMIN_ACCOUNT_FILTER,
  type AdminAccountFilter,
  useAdminOverview,
} from '../admin/adminMetrics';

interface Props {
  activeTab: string;
  onSelectTab: (tab: string) => void;
  isOpen: boolean;
  activeCourseCode: string | null;
  onSelectCourse: (code: string) => void;
  adminAccountFilter?: AdminAccountFilter;
  onSelectAdminFilter?: (filter: AdminAccountFilter) => void;
}

export const Sidebar: React.FC<Props> = React.memo(({
  activeTab,
  onSelectTab,
  isOpen,
  activeCourseCode,
  onSelectCourse,
  adminAccountFilter = DEFAULT_ADMIN_ACCOUNT_FILTER,
  onSelectAdminFilter,
}) => {
  const { session, setViolation } = useAuth();
  const isAdmin = session?.role === 'admin';
  const isTeacher = session?.role === 'teacher';
  const isLearner = session?.role === 'student';
  const showCourses = !!session && !isAdmin;
  const facade = ClassroomAcademicFacade.getInstance();
  const [courses, setCourses] = useState<CourseBlueprint[]>(() => facade.getCourses());
  const [courseLoadError, setCourseLoadError] = useState<string | null>(null);
  const [hasCRCourse, setHasCRCourse] = useState(false);
  const [isTeachingExpanded, setIsTeachingExpanded] = useState(true);
  const [isArchivedExpanded, setIsArchivedExpanded] = useState(false);
  const adminOverview = useAdminOverview(isAdmin);

  useEffect(() => {
    if (!showCourses) {
      setCourses([]);
      return;
    }
    let active = true;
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
      });
    if (isLearner) {
      const loadCRAccess = () => {
        api.listCourses(true).then((rows) => {
          if (active) setHasCRCourse(rows.some((course) => course.is_course_cr));
        }).catch(() => {
          if (active) setHasCRCourse(false);
        });
      };
      loadCRAccess();
      window.addEventListener('classoverflow:course-representative-updated', loadCRAccess);
      return () => {
        active = false;
        unsubscribe();
        window.removeEventListener('classoverflow:course-representative-updated', loadCRAccess);
      };
    } else {
      setHasCRCourse(false);
    }
    return () => {
      active = false;
      unsubscribe();
    };
  }, [facade, isLearner, showCourses, session?.id, session?.role]);

  const handleTabClick = (tabId: string) => {
    // Pattern 3: Proxy Pattern (Security Bouncer RBAC Check)
    const check = SecurityBouncerProxy.inspectNavigation(tabId, session);
    if (!check.allowed) {
      setViolation(check);
      return;
    }
    if (tabId === 'admin-accounts' && onSelectAdminFilter) {
      onSelectAdminFilter(DEFAULT_ADMIN_ACCOUNT_FILTER);
      return;
    }
    onSelectTab(tabId);
  };

  const handleAdminQuickFilter = (filter: AdminAccountFilter) => {
    const check = SecurityBouncerProxy.inspectNavigation('admin-accounts', session);
    if (!check.allowed) {
      setViolation(check);
      return;
    }
    onSelectAdminFilter?.(filter);
  };

  const visibleNavItems = useMemo(() => {
    const allNavItems = [
      {
        id: 'classrooms',
        label: isTeacher ? 'Home' : isLearner ? 'My classrooms' : 'All classrooms',
        icon: isTeacher ? Home : BookOpen,
        allowed: session ? session.role !== 'admin' : true
      },
      {
        id: 'todo',
        label: 'To-do',
        icon: CheckSquare,
        allowed: session ? session.canSubmitWork() : false
      },
      {
        id: 'calendar',
        label: 'Calendar',
        icon: Calendar,
        allowed: isTeacher || isLearner
      },
      {
        id: 'crdesk',
        label: 'CR desk',
        icon: Megaphone,
        allowed: session ? (session.canAccessCRDesk() || (isLearner && hasCRCourse)) : false
      },
      {
        id: 'admin-accounts',
        label: 'Accounts',
        icon: Users,
        allowed: session ? session.canAccessAdmin() : false
      },
      {
        id: 'admin-courses',
        label: 'Courses',
        icon: Library,
        allowed: session ? session.canAccessAdmin() : false
      },
      {
        id: 'admin-audit',
        label: 'Audit log',
        icon: ScrollText,
        allowed: session ? session.canAccessAdmin() : false
      },
    ];
    return allNavItems.filter((item) => item.allowed);
  }, [hasCRCourse, isLearner, isTeacher, session]);

  const adminQuickFilters = useMemo(() => ([
    {
      id: 'pending',
      label: 'Pending approval',
      icon: Clock,
      count: adminOverview.pendingCount,
      alert: adminOverview.pendingCount > 0,
      filter: { role: '' as const, verification: 'pending' as const },
      isActive: activeTab === 'admin-accounts' && adminAccountFilter.verification === 'pending' && adminAccountFilter.role === '',
    },
    {
      id: 'student',
      label: 'Students',
      icon: GraduationCap,
      count: adminOverview.roleCounts.student,
      alert: false,
      filter: { role: 'student' as const, verification: 'all' as const },
      isActive: activeTab === 'admin-accounts' && adminAccountFilter.role === 'student' && adminAccountFilter.verification === 'all',
    },
    {
      id: 'teacher',
      label: 'Teachers',
      icon: BookOpen,
      count: adminOverview.roleCounts.teacher,
      alert: false,
      filter: { role: 'teacher' as const, verification: 'all' as const },
      isActive: activeTab === 'admin-accounts' && adminAccountFilter.role === 'teacher' && adminAccountFilter.verification === 'all',
    },
    {
      id: 'admin',
      label: 'Administrators',
      icon: ShieldCheck,
      count: adminOverview.roleCounts.admin,
      alert: false,
      filter: { role: 'admin' as const, verification: 'all' as const },
      isActive: activeTab === 'admin-accounts' && adminAccountFilter.role === 'admin' && adminAccountFilter.verification === 'all',
    },
  ]), [activeTab, adminAccountFilter, adminOverview]);

  const verifiedPct = adminOverview.totalUsers > 0
    ? Math.round((adminOverview.verifiedCount / adminOverview.totalUsers) * 100)
    : 100;

  // Split teacher courses into active Teaching courses vs Archived courses,
  // and student courses into active Enrolled vs Archived courses
  const visibleCourses = !session || !showCourses ? [] : courses;
  const teachingCourses = useMemo(
    () => (isTeacher && session ? visibleCourses.filter((c) => facade.isTeacherCreator(c, session) && c.isActive) : []),
    [facade, isTeacher, session, visibleCourses]
  );
  const archivedCourses = useMemo(
    () => (isTeacher && session ? visibleCourses.filter((c) => facade.isTeacherCreator(c, session) && !c.isActive) : []),
    [facade, isTeacher, session, visibleCourses]
  );
  const studentEnrolledCourses = useMemo(
    () => (isLearner ? visibleCourses.filter((c) => c.isActive && !c.isHidden) : visibleCourses),
    [isLearner, visibleCourses]
  );
  const studentArchivedCourses = useMemo(
    () => (isLearner ? visibleCourses.filter((c) => !c.isActive) : []),
    [isLearner, visibleCourses]
  );

  const isPrimaryAccountsActive =
    activeTab === 'admin-accounts'
    && adminAccountFilter.role === ''
    && adminAccountFilter.verification === 'all';

  return (
    <aside
      className={`app-side${isAdmin ? ' app-side-admin' : ''}${isTeacher ? ' app-side-teacher' : ''}${isOpen ? ' is-open' : ''}`}
      id="app-nav"
    >
      <nav aria-label="Main" className="nav-list">
        {isAdmin && <div className="nav-group-label">Administration</div>}
        {visibleNavItems.map((item) => {
          const Icon = item.icon;
          const isActive =
            item.id === 'admin-accounts'
              ? isPrimaryAccountsActive
              : activeTab === item.id;

          let badge: React.ReactNode = null;
          if (isAdmin && adminOverview.isLoaded) {
            if (item.id === 'admin-accounts') {
              badge = (
                <span className="nav-count num" aria-label={`${adminOverview.totalUsers} accounts`}>
                  {adminOverview.totalUsers}
                </span>
              );
            } else if (item.id === 'admin-courses') {
              badge = (
                <span className="nav-count num" aria-label={`${adminOverview.coursesCount} courses`}>
                  {adminOverview.coursesCount}
                </span>
              );
            }
          }

          return (
            <button
              key={item.id}
              type="button"
              className="nav-item"
              onClick={() => handleTabClick(item.id)}
              aria-current={isActive && !activeCourseCode ? 'page' : undefined}
            >
              <Icon size={16} strokeWidth={1.75} aria-hidden="true" />
              <span className="nav-item-label">{item.label}</span>
              {badge}
            </button>
          );
        })}
      </nav>

      {isAdmin && (
        <>
          <nav aria-label="Quick filters" className="nav-section">
            <div className="nav-group-label">Directory views</div>
            {adminQuickFilters.map((entry) => {
              const Icon = entry.icon;
              return (
                <button
                  key={entry.id}
                  type="button"
                  className="nav-item nav-item-sub"
                  onClick={() => handleAdminQuickFilter(entry.filter)}
                  aria-current={entry.isActive ? 'page' : undefined}
                >
                  <Icon size={15} strokeWidth={1.75} aria-hidden="true" />
                  <span className="nav-item-label">{entry.label}</span>
                  {adminOverview.isLoaded && (
                    <span className={entry.alert ? 'nav-badge is-alert num' : 'nav-count num'}>
                      {entry.count}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="nav-snapshot" aria-label="Directory snapshot">
            <div className="nav-snapshot-head">
              <span>Verification rate</span>
              <strong className="num">
                {adminOverview.isLoaded ? `${verifiedPct}%` : <span className="skeleton skeleton-num" aria-hidden="true" />}
              </strong>
            </div>
            <div className="bar" aria-hidden="true">
              <div
                className="bar-fill nav-snapshot-fill"
                style={{ width: `${adminOverview.isLoaded ? verifiedPct : 0}%` }}
              />
            </div>
            <p className="nav-snapshot-note num">
              {adminOverview.isLoaded
                ? `${adminOverview.verifiedCount} verified · ${adminOverview.pendingCount} pending`
                : 'Syncing platform metrics…'}
            </p>
            <div className="nav-snapshot-grid">
              <div className="nav-snapshot-cell">
                <span className="nav-snapshot-k">Courses</span>
                <span className="nav-snapshot-v num">
                  {adminOverview.isLoaded ? adminOverview.coursesCount : <span className="skeleton skeleton-num" aria-hidden="true" />}
                </span>
              </div>
              <div className="nav-snapshot-cell">
                <span className="nav-snapshot-k">Enrollments</span>
                <span className="nav-snapshot-v num">
                  {adminOverview.isLoaded ? adminOverview.totalEnrollments : <span className="skeleton skeleton-num" aria-hidden="true" />}
                </span>
              </div>
            </div>
          </div>
        </>
      )}

      {isTeacher && showCourses && (
        <>
          <nav aria-label="Teaching courses" className="nav-courses">
            <button
              type="button"
              className="nav-group-toggle"
              aria-expanded={isTeachingExpanded}
              onClick={() => setIsTeachingExpanded((open) => !open)}
            >
              <span className="nav-group-toggle-main">
                <Users size={15} strokeWidth={1.75} aria-hidden="true" />
                <span>Teaching courses</span>
              </span>
              {isTeachingExpanded
                ? <ChevronUp size={15} aria-hidden="true" />
                : <ChevronDown size={15} aria-hidden="true" />}
            </button>
            {isTeachingExpanded && (
              teachingCourses.length > 0 ? teachingCourses.map((course) => {
                const theme = getCourseTheme(course);
                const title = course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '');
                return (
                  <button
                    key={course.code}
                    type="button"
                    className="nav-item nav-course nav-course-compact"
                    onClick={() => onSelectCourse(course.code)}
                    aria-current={activeCourseCode === course.code ? 'page' : undefined}
                  >
                    <span className="nav-course-dot" style={{ backgroundColor: theme.banner }} aria-hidden="true">
                      {title.charAt(0)}
                    </span>
                    <span className="nav-course-text">
                      <span className="truncate">{title}</span>
                      <span className="nav-course-code">{course.code}</span>
                    </span>
                  </button>
                );
              }) : (
                <p className="nav-empty-note">No teaching courses yet</p>
              )
            )}
          </nav>

          <nav aria-label="Archived courses" className="nav-courses">
            <button
              type="button"
              className="nav-group-toggle"
              aria-expanded={isArchivedExpanded}
              onClick={() => setIsArchivedExpanded((open) => !open)}
            >
              <span className="nav-group-toggle-main">
                <Archive size={15} strokeWidth={1.75} aria-hidden="true" />
                <span>Archived courses</span>
              </span>
              {isArchivedExpanded
                ? <ChevronUp size={15} aria-hidden="true" />
                : <ChevronDown size={15} aria-hidden="true" />}
            </button>
            {isArchivedExpanded && (
              archivedCourses.length > 0 ? archivedCourses.map((course) => {
                const theme = getCourseTheme(course);
                const title = course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '');
                return (
                  <button
                    key={course.code}
                    type="button"
                    className="nav-item nav-course nav-course-compact"
                    onClick={() => onSelectCourse(course.code)}
                    aria-current={activeCourseCode === course.code ? 'page' : undefined}
                  >
                    <span className="nav-course-dot" style={{ backgroundColor: theme.banner }} aria-hidden="true">
                      {title.charAt(0)}
                    </span>
                    <span className="nav-course-text">
                      <span className="truncate">{title}</span>
                      <span className="nav-course-code">{course.code}</span>
                    </span>
                  </button>
                );
              }) : (
                <p className="nav-empty-note">No archived courses</p>
              )
            )}
          </nav>
        </>
      )}

      {!isTeacher && showCourses && (
        isLearner ? (
          <>
            <nav aria-label="Enrolled courses" className="nav-courses">
              <button
                type="button"
                className="nav-group-toggle"
                aria-expanded={isTeachingExpanded}
                onClick={() => setIsTeachingExpanded((open) => !open)}
              >
                <span className="nav-group-toggle-main">
                  <GraduationCap size={15} strokeWidth={1.75} aria-hidden="true" />
                  <span>Enrolled</span>
                </span>
                {isTeachingExpanded
                  ? <ChevronUp size={15} aria-hidden="true" />
                  : <ChevronDown size={15} aria-hidden="true" />}
              </button>
              {isTeachingExpanded && (
                studentEnrolledCourses.length > 0 ? studentEnrolledCourses.map((course) => {
                  const theme = getCourseTheme(course);
                  const title = course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '');
                  return (
                    <button
                      key={course.code}
                      type="button"
                      className="nav-item nav-course nav-course-compact"
                      onClick={() => onSelectCourse(course.code)}
                      aria-current={activeCourseCode === course.code ? 'page' : undefined}
                    >
                      <span className="nav-course-dot" style={{ backgroundColor: theme.banner }} aria-hidden="true">
                        {title.charAt(0)}
                      </span>
                      <span className="nav-course-text">
                        <span className="truncate">{title}</span>
                        <span className="nav-course-code">{course.code}</span>
                      </span>
                    </button>
                  );
                }) : (
                  <p className="nav-empty-note">No enrolled courses</p>
                )
              )}
            </nav>

            <nav aria-label="Archived courses" className="nav-courses">
              <button
                type="button"
                className="nav-group-toggle"
                aria-expanded={isArchivedExpanded}
                onClick={() => setIsArchivedExpanded((open) => !open)}
              >
                <span className="nav-group-toggle-main">
                  <Archive size={15} strokeWidth={1.75} aria-hidden="true" />
                  <span>Archived</span>
                </span>
                {isArchivedExpanded
                  ? <ChevronUp size={15} aria-hidden="true" />
                  : <ChevronDown size={15} aria-hidden="true" />}
              </button>
              {isArchivedExpanded && (
                studentArchivedCourses.length > 0 ? studentArchivedCourses.map((course) => {
                  const theme = getCourseTheme(course);
                  const title = course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '');
                  return (
                    <button
                      key={course.code}
                      type="button"
                      className="nav-item nav-course nav-course-compact"
                      onClick={() => onSelectCourse(course.code)}
                      aria-current={activeCourseCode === course.code ? 'page' : undefined}
                    >
                      <span className="nav-course-dot" style={{ backgroundColor: theme.banner }} aria-hidden="true">
                        {title.charAt(0)}
                      </span>
                      <span className="nav-course-text">
                        <span className="truncate">{title}</span>
                        <span className="nav-course-code">{course.code}</span>
                      </span>
                    </button>
                  );
                }) : (
                  <p className="nav-empty-note">No archived courses</p>
                )
              )}
            </nav>
          </>
        ) : courses.length > 0 ? (
          <nav aria-label="Courses" className="nav-courses">
            <button
              type="button"
              className="nav-group-toggle"
              aria-expanded={isTeachingExpanded}
              onClick={() => setIsTeachingExpanded((open) => !open)}
            >
              <span className="nav-group-toggle-main">
                <span>Courses</span>
              </span>
              {isTeachingExpanded
                ? <ChevronUp size={15} aria-hidden="true" />
                : <ChevronDown size={15} aria-hidden="true" />}
            </button>
            {isTeachingExpanded && visibleCourses.map((course) => {
              const theme = getCourseTheme(course);
              const title = course.title.replace(/^[A-Z]{2,4}[\s-]\d{3,4}:\s*/i, '');
              return (
                <button
                  key={course.code}
                  type="button"
                  className="nav-item nav-course"
                  onClick={() => onSelectCourse(course.code)}
                  aria-current={activeCourseCode === course.code ? 'page' : undefined}
                >
                  <span className="nav-course-dot" style={{ backgroundColor: theme.banner }} aria-hidden="true">
                    {title.charAt(0)}
                  </span>
                  <span className="nav-course-text">
                    <span className="truncate">{title}</span>
                    <span className="nav-course-code">{course.code}</span>
                  </span>
                </button>
              );
            })}
          </nav>
        ) : null
      )}
      {showCourses && courseLoadError && <p className="nav-group-label" role="alert">{courseLoadError}</p>}

      <div className="nav-foot">
        {isAdmin ? 'Admin Console · Semester 3-1' : 'Semester 3-1'}
        <br />
        Computer Science &amp; Engineering
      </div>
    </aside>
  );
});
