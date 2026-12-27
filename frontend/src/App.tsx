import React, { Suspense, lazy, useState, useEffect, useCallback, useTransition } from 'react';
import { AuthProvider, useAuth } from './context/AuthContext';
import { TopBar } from './components/layout/TopBar';
import { Sidebar } from './components/layout/Sidebar';
import { PageSkeleton } from './components/ui/Skeleton';
import type { CalendarEvent, CourseworkTarget } from './services/api';
import { usePublicPage } from './utils/usePublicPage';
import {
  DEFAULT_ADMIN_ACCOUNT_FILTER,
  type AdminAccountFilter,
} from './components/admin/adminMetrics';

// Lazy-load views and modals so each role downloads only the code it actually visits.
const HomePage = lazy(() => import('./components/home/HomePage').then((m) => ({ default: m.HomePage })));
const AuthPage = lazy(() => import('./components/auth/AuthPage').then((m) => ({ default: m.AuthPage })));
const ForbiddenModal = lazy(() => import('./components/security/ForbiddenModal').then((m) => ({ default: m.ForbiddenModal })));
const ClassroomsHome = lazy(() => import('./components/views/ClassroomsHome').then((m) => ({ default: m.ClassroomsHome })));
const CRDeskView = lazy(() => import('./components/views/CRDeskView').then((m) => ({ default: m.CRDeskView })));
const StudentTodoView = lazy(() => import('./components/views/StudentTodoView').then((m) => ({ default: m.StudentTodoView })));
const CalendarView = lazy(() => import('./components/views/CalendarView').then((m) => ({ default: m.CalendarView })));
const AdminAccountsView = lazy(() => import('./components/views/AdminAccountsView').then((m) => ({ default: m.AdminAccountsView })));
const AdminCoursesView = lazy(() => import('./components/views/AdminCoursesView').then((m) => ({ default: m.AdminCoursesView })));
const AdminAuditLogsView = lazy(() => import('./components/views/AdminAuditLogsView').then((m) => ({ default: m.AdminAuditLogsView })));
const AIStudioView = lazy(() => import('./components/views/AIStudioView').then((m) => ({ default: m.AIStudioView })));

const MainApplication: React.FC = () => {
  const { session, securityViolation, clearViolation } = useAuth();
  const publicPage = usePublicPage(session !== null);
  const [activeTab, setActiveTab] = useState<string>('classrooms');
  const [isNavOpen, setIsNavOpen] = useState(false);
  const [openCourseCode, setOpenCourseCode] = useState<string | null>(null);
  const [calendarTarget, setCalendarTarget] = useState<CalendarEvent | CourseworkTarget | null>(null);
  const [adminAccountFilter, setAdminAccountFilter] = useState<AdminAccountFilter>(DEFAULT_ADMIN_ACCOUNT_FILTER);
  const [, startTransition] = useTransition();

  const selectCourseCode = useCallback((code: string | null) => {
    if (code === null) setCalendarTarget(null);
    setOpenCourseCode(code);
  }, []);

  // Whenever a session logs in or switches, jump to their authorized landing route
  useEffect(() => {
    if (session) {
      setActiveTab(session.getLandingRoute());
      setOpenCourseCode(null);
      setCalendarTarget(null);
      setAdminAccountFilter(DEFAULT_ADMIN_ACCOUNT_FILTER);
    }
  }, [session?.id, session?.role]);

  const selectTab = useCallback((tab: string) => {
    setIsNavOpen(false);
    startTransition(() => {
      setActiveTab(tab);
      setOpenCourseCode(null);
      setCalendarTarget(null);
    });
  }, []);

  const selectAdminFilter = useCallback((nextFilter: AdminAccountFilter) => {
    setIsNavOpen(false);
    setAdminAccountFilter(nextFilter);
    startTransition(() => {
      setActiveTab('admin-accounts');
      setOpenCourseCode(null);
    });
  }, []);

  const openCourse = useCallback((code: string, target?: CourseworkTarget) => {
    setIsNavOpen(false);
    setCalendarTarget(target ?? null);
    setActiveTab('classrooms');
    setOpenCourseCode(code);
  }, []);

  const openCalendarEvent = useCallback((event: CalendarEvent) => {
    setIsNavOpen(false);
    setActiveTab('classrooms');
    setOpenCourseCode(event.course_code);
    setCalendarTarget(event);
  }, []);

  const handleNavigateHome = useCallback(() => {
    if (session) selectTab(session.getLandingRoute());
  }, [session, selectTab]);

  const handleToggleNav = useCallback(() => {
    setIsNavOpen((open) => !open);
  }, []);

  // Signed out: the home page first, then the Split-Card Auth Page
  if (!session) {
    if (publicPage === 'home') {
      return (
        <Suspense fallback={null}>
          <HomePage />
        </Suspense>
      );
    }
    return (
      <Suspense fallback={<PageSkeleton title="sign in" />}>
        <AuthPage key={publicPage} initialMode={publicPage} />
      </Suspense>
    );
  }

  return (
    <div className="app">
      {/* Top bar: product mark and scope, the account, sign out; the menu button on a phone */}
      <TopBar
        onNavigateHome={handleNavigateHome}
        onOpenPoll={openCourse}
        isNavOpen={isNavOpen}
        onToggleNav={handleToggleNav}
      />

      <div className="app-body">
        {/* Left sidebar with RBAC Proxy navigation checks; a full-screen sheet on a phone */}
        <Sidebar
          activeTab={activeTab}
          onSelectTab={selectTab}
          isOpen={isNavOpen}
          activeCourseCode={activeTab === 'classrooms' ? openCourseCode : null}
          onSelectCourse={openCourse}
          adminAccountFilter={adminAccountFilter}
          onSelectAdminFilter={selectAdminFilter}
        />

        {/* Dynamic Workspace View */}
        <main className="app-main" id="main">
          <Suspense fallback={<PageSkeleton />}>
            {activeTab === 'classrooms' && (
              <ClassroomsHome
                selectedCode={openCourseCode}
                onSelectCode={selectCourseCode}
                calendarTarget={calendarTarget}
              />
            )}
            {activeTab === 'calendar' && <CalendarView onOpenEvent={openCalendarEvent} />}
            {activeTab === 'todo' && <StudentTodoView onOpenCourse={openCourse} />}
            {activeTab === 'crdesk' && <CRDeskView />}
            {activeTab === 'admin-accounts' && (
              <AdminAccountsView
                filter={adminAccountFilter}
                onFilterChange={setAdminAccountFilter}
                onNavigateCourses={() => selectTab('admin-courses')}
              />
            )}
            {activeTab === 'admin-courses' && (
              <AdminCoursesView
                onNavigateAccounts={selectAdminFilter}
              />
            )}
            {activeTab === 'admin-audit' && (
              <AdminAuditLogsView
                onNavigateAccounts={selectAdminFilter}
                onNavigateCourses={() => selectTab('admin-courses')}
              />
            )}
            {activeTab === 'aistudio' && <AIStudioView />}
          </Suspense>
        </main>
      </div>

      {/* 403 Forbidden Security Bouncer Modal (Proxy Pattern) */}
      {securityViolation && (
        <Suspense fallback={null}>
          <ForbiddenModal
            violation={securityViolation}
            onClose={clearViolation}
          />
        </Suspense>
      )}
    </div>
  );
};

export const App: React.FC = () => {
  return (
    <AuthProvider>
      <MainApplication />
    </AuthProvider>
  );
};

export default App;
