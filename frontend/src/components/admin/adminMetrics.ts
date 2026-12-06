import { useCallback, useEffect, useState } from 'react';
import api, { type BackendCourse, type BackendUser } from '../../services/api';

export type AdminRoleFilter = '' | 'student' | 'cr' | 'teacher' | 'admin';
export type AdminVerificationFilter = 'all' | 'pending' | 'verified';

export interface AdminAccountFilter {
  role: AdminRoleFilter;
  verification: AdminVerificationFilter;
}

export const DEFAULT_ADMIN_ACCOUNT_FILTER: AdminAccountFilter = {
  role: '',
  verification: 'all',
};

export interface AdminRoleCounts {
  student: number;
  cr: number;
  teacher: number;
  admin: number;
}

export interface AdminOverviewStats {
  totalUsers: number;
  pendingCount: number;
  verifiedCount: number;
  pendingUsers: BackendUser[];
  roleCounts: AdminRoleCounts;
  coursesCount: number;
  emptyCoursesCount: number;
  totalEnrollments: number;
  topCourses: BackendCourse[];
  isLoaded: boolean;
}

const EMPTY_OVERVIEW: AdminOverviewStats = {
  totalUsers: 0,
  pendingCount: 0,
  verifiedCount: 0,
  pendingUsers: [],
  roleCounts: { student: 0, cr: 0, teacher: 0, admin: 0 },
  coursesCount: 0,
  emptyCoursesCount: 0,
  totalEnrollments: 0,
  topCourses: [],
  isLoaded: false,
};

export const ADMIN_UPDATED_EVENT = 'classoverflow:admin-updated';

export const emitAdminDataChanged = (): void => {
  window.dispatchEvent(new CustomEvent(ADMIN_UPDATED_EVENT));
};

const countRoles = (users: BackendUser[]): AdminRoleCounts => {
  const counts: AdminRoleCounts = { student: 0, cr: 0, teacher: 0, admin: 0 };
  for (const user of users) {
    if (user.role === 'student') counts.student += 1;
    else if (user.role === 'cr') counts.cr += 1;
    else if (user.role === 'teacher') counts.teacher += 1;
    else if (user.role === 'admin') counts.admin += 1;
  }
  return counts;
};

export const fetchAdminOverview = async (bypassCache = false): Promise<AdminOverviewStats> => {
  const [usersRes, courses] = await Promise.all([
    api.listUsersPage({ limit: 100, offset: 0, bypassCache }),
    api.listCourses(bypassCache),
  ]);

  const totalUsers = usersRes.meta.total ?? usersRes.data.length;
  const pendingUsers = usersRes.data.filter((u) => !u.is_verified);
  const pendingCount = usersRes.meta.pending_count ?? pendingUsers.length;
  const verifiedCount = Math.max(0, totalUsers - pendingCount);

  let roleCounts: AdminRoleCounts;
  if (!usersRes.meta.has_more) {
    roleCounts = countRoles(usersRes.data);
  } else {
    const [studentsRes, crsRes, teachersRes, adminsRes] = await Promise.all([
      api.listUsersPage({ role: 'student', limit: 1, offset: 0, bypassCache }),
      api.listUsersPage({ role: 'cr', limit: 1, offset: 0, bypassCache }),
      api.listUsersPage({ role: 'teacher', limit: 1, offset: 0, bypassCache }),
      api.listUsersPage({ role: 'admin', limit: 1, offset: 0, bypassCache }),
    ]);
    roleCounts = {
      student: studentsRes.meta.total ?? 0,
      cr: crsRes.meta.total ?? 0,
      teacher: teachersRes.meta.total ?? 0,
      admin: adminsRes.meta.total ?? 0,
    };
  }

  const totalEnrollments = courses.reduce((sum, course) => sum + (course.students_count ?? 0), 0);
  const emptyCoursesCount = courses.filter((course) => (course.students_count ?? 0) === 0).length;
  const topCourses = [...courses]
    .sort((a, b) => (b.students_count ?? 0) - (a.students_count ?? 0) || a.course_code.localeCompare(b.course_code))
    .slice(0, 6);

  return {
    totalUsers,
    pendingCount,
    verifiedCount,
    pendingUsers,
    roleCounts,
    coursesCount: courses.length,
    emptyCoursesCount,
    totalEnrollments,
    topCourses,
    isLoaded: true,
  };
};

export const useAdminOverview = (enabled: boolean): AdminOverviewStats => {
  const [overview, setOverview] = useState<AdminOverviewStats>(EMPTY_OVERVIEW);

  const load = useCallback(async (bypassCache = false) => {
    if (!enabled) return;
    try {
      const next = await fetchAdminOverview(bypassCache);
      setOverview(next);
    } catch {
      // Keep previous stats if a background refresh fails; active views display full error banners.
    }
  }, [enabled]);

  useEffect(() => {
    if (!enabled) {
      setOverview(EMPTY_OVERVIEW);
      return;
    }
    let active = true;
    fetchAdminOverview(false)
      .then((next) => {
        if (active) setOverview(next);
      })
      .catch(() => {
        // Non-blocking overview fetch
      });

    const handleUpdated = () => {
      void load(true);
    };
    window.addEventListener(ADMIN_UPDATED_EVENT, handleUpdated);
    return () => {
      active = false;
      window.removeEventListener(ADMIN_UPDATED_EVENT, handleUpdated);
    };
  }, [enabled, load]);

  return overview;
};
