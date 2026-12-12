import React, { Suspense, lazy, useState, useEffect, useCallback, useTransition } from 'react';
import { AuthProvider, useAuth } from './context/AuthContext';
import { TopBar } from './components/layout/TopBar';
import { Sidebar } from './components/layout/Sidebar';
import { PageSkeleton } from './components/ui/Skeleton';
import {
  DEFAULT_ADMIN_ACCOUNT_FILTER,
  type AdminAccountFilter,
} from './components/admin/adminMetrics';

// Lazy-load views and modals so each role downloads only the code it actually visits.
const AuthPage = lazy(() => import('./components/auth/AuthPage').then((m) => ({ default: m.AuthPage })));
const ForbiddenModal = lazy(() => import('./components/security/ForbiddenModal').then((m) => ({ default: m.ForbiddenModal })));
const ClassroomsHome = lazy(() => import('./components/views/ClassroomsHome').then((m) => ({ default: m.ClassroomsHome })));
const CRDeskView = lazy(() => import('./components/views/CRDeskView').then((m) => ({ default: m.CRDeskView })));
const StudentTodoView = lazy(() => import('./components/views/StudentTodoView').then((m) => ({ default: m.StudentTodoView })));
const AdminAccountsView = lazy(() => import('./components/views/AdminAccountsView').then((m) => ({ default: m.AdminAccountsView })));
const AdminCoursesView = lazy(() => import('./components/views/AdminCoursesView').then((m) => ({ default: m.AdminCoursesView })));
const AIStudioView = lazy(() => import('./components/views/AIStudioView').then((m) => ({ default: m.AIStudioView })));

const MainApplication: React.FC = () => {
  const { session, securityViolation, clearViolation } = useAuth();
  const [activeTab, setActiveTab] = useState<string>('classrooms');
  const [isNavOpen, setIsNavOpen] = useState(false);
  const [openCourseCode, setOpenCourseCode] = useState<string | null>(null);
  const [adminAccountFilter, setAdminAccountFilter] = useState<AdminAccountFilter>(DEFAULT_ADMIN_ACCOUNT_FILTER);
  const [, startTransition] = useTransition();

  const selectCourseCode = useCallback((code: string | null) => {
    startTransition(() => setOpenCourseCode(code));
  }, []);

  // Whenever a session logs in or switches, jump to their authorized landing route
  useEffect(() => {
    if (session) {
      setActiveTab(session.getLandingRoute());
      setOpenCourseCode(null);
      setAdminAccountFilter(DEFAULT_ADMIN_ACCOUNT_FILTER);
    }
  }, [session?.id, session?.role]);

  const selectTab = useCallback((tab: string) => {
    setIsNavOpen(false);
    startTransition(() => {
      setActiveTab(tab);
      setOpenCourseCode(null);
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

  const openCourse = useCallback((code: string) => {
    setIsNavOpen(false);
    startTransition(() => {
      setActiveTab('classrooms');
      setOpenCourseCode(code);
    });
  }, []);

  const handleNavigateHome = useCallback(() => {
    if (session) selectTab(session.getLandingRoute());
  }, [session, selectTab]);

  const handleToggleNav = useCallback(() => {
    setIsNavOpen((open) => !open);
  }, []);

  // If user is unauthenticated, show the Split-Card Auth Page
  if (!session) {
    return (
      <Suspense fallback={<PageSkeleton title="sign in" />}>
        <AuthPage />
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
            {activeTab === 'classrooms' && <ClassroomsHome selectedCode={openCourseCode} onSelectCode={selectCourseCode} />}
            {activeTab === 'calendar' && (
              <div className="page page-teacher">
                <div className="page-head page-head-compact">
                  <div>
                    <h1 className="page-title">Calendar</h1>
                    <p className="page-sub">Upcoming classes and deadlines across your courses</p>
                  </div>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => selectTab('classrooms')}>
                    Back to Home
                  </button>
                </div>
                <div className="panel panel-compact" style={{ maxWidth: '560px' }}>
                  <h2 className="panel-title">Calendar view coming soon</h2>
                  <p className="muted" style={{ marginTop: '6px', fontSize: '0.9rem' }}>
                    Scheduled class sessions, assignment due dates, and quiz windows will appear here.
                  </p>
                </div>
              </div>
            )}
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
