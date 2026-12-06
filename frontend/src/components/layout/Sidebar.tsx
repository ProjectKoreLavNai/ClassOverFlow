import React, { useEffect, useMemo, useState } from 'react';
import {
  BookOpen,
  CheckSquare,
  Clock,
  GraduationCap,
  Library,
  Megaphone,
  ShieldCheck,
  Users,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import { ClassroomAcademicFacade } from '../../patterns/facade/ClassroomAcademicFacade';
import { getCourseTheme } from '../../utils/courseTheme';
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
  const isLearner = session?.role === 'student' || session?.role === 'cr';
  const showCourses = !!session && !isAdmin;
  const facade = ClassroomAcademicFacade.getInstance();
  const [courses, setCourses] = useState<CourseBlueprint[]>(() => facade.getCourses());
  const [courseLoadError, setCourseLoadError] = useState<string | null>(null);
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
    return () => {
      active = false;
      unsubscribe();
    };
  }, [facade, showCourses, session?.id, session?.role]);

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
        label: isLearner ? 'My classrooms' : 'All classrooms',
        icon: BookOpen,
        allowed: session ? session.role !== 'admin' : true
      },
      {
        id: 'todo',
        label: 'To-do',
        icon: CheckSquare,
        allowed: session ? session.canSubmitWork() : false
      },
      {
        id: 'crdesk',
        label: 'CR desk',
        icon: Megaphone,
        allowed: session ? session.canAccessCRDesk() : false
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
    ];
    return allNavItems.filter((item) => item.allowed);
  }, [isLearner, session]);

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
      id: 'cr',
      label: 'Class reps',
      icon: Megaphone,
      count: adminOverview.roleCounts.cr,
      alert: false,
      filter: { role: 'cr' as const, verification: 'all' as const },
      isActive: activeTab === 'admin-accounts' && adminAccountFilter.role === 'cr' && adminAccountFilter.verification === 'all',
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

  // Like Google Classroom: the classes you teach or are enrolled in, one click away
  const visibleCourses = !session || !showCourses ? [] : courses;

  const isPrimaryAccountsActive =
    activeTab === 'admin-accounts'
    && adminAccountFilter.role === ''
    && adminAccountFilter.verification === 'all';

  return (
    <aside className={`app-side${isAdmin ? ' app-side-admin' : ''}${isOpen ? ' is-open' : ''}`} id="app-nav">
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

      {showCourses && courses.length > 0 && (
        <nav aria-label={isLearner ? 'Enrolled courses' : 'Courses'} className="nav-courses">
          <div className="nav-group-label">{session?.role === 'teacher' ? 'Teaching' : isLearner ? 'Enrolled' : 'Courses'}</div>
          {visibleCourses.map((course) => {
            const theme = getCourseTheme(course);
            const title = course.title.replace(/^[A-Z]{2,4}-\d{3,4}:\s*/, '');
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
