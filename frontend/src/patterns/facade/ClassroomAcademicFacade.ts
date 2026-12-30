/**
 * Milestone 2.2: Course Management & Announcements
 * Pattern 6: Facade Pattern (Classroom Academic Operations Facade)
 * 
 * Target: Provides a unified, simplified interface over multiple underlying
 * subsystems: Course Registry, Announcement Feed, Observer Event Publisher,
 * Security RBAC Enforcement, and Discord Webhook Streaming.
 * Satisfies the strict ≤3-click usability requirement.
 */

import { CourseBlueprint, type EnrolledStudent } from '../prototype/CoursePrototype';
import { CourseEventPublisher } from '../observer/CourseEventPublisher';
import { SecurityBouncerProxy } from '../proxy/SecurityBouncerProxy';
import type { IUserSession } from '../../types/auth';
import api from '../../services/api';
import type { BackendAnnouncementAttachment } from '../../services/api';

export interface CourseAnnouncement {
  id: string;
  courseCode: string;
  authorName: string;
  authorEmail?: string;
  authorRole: string;
  authorAvatar: string;
  title?: string | null;
  content: string;
  materialId?: number | null;
  materialTitle?: string | null;
  materialFiles?: Array<{
    file_id: number;
    file_name: string;
    file_size: number;
    mime_type: string;
    uploaded_at?: string;
  }>;
  attachments?: BackendAnnouncementAttachment[];
  attachmentTag: string;
  streamedToDiscord: boolean;
  createdAt: string;
  likes: number;
}

type CourseListener = (courses: CourseBlueprint[]) => void;

const COURSE_SYNC_TTL_MS = 30_000;

export class ClassroomAcademicFacade {
  private static instance: ClassroomAcademicFacade | null = null;
  private publisher: CourseEventPublisher;
  private courses: CourseBlueprint[] = [];
  private announcements: CourseAnnouncement[] = [];
  private syncPromise: Promise<void> | null = null;
  private lastSyncedAt = 0;
  private membersLoadedFor = new Set<number>();
  private memberRequests = new Map<number, Promise<EnrolledStudent[]>>();
  private listeners = new Set<CourseListener>();

  private constructor() {
    this.publisher = CourseEventPublisher.getInstance();
    this.courses = this.loadCoursesFromStorage();
    this.announcements = this.loadAnnouncementsFromStorage();
  }

  public subscribe(listener: CourseListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private notifyListeners(): void {
    const snapshot = this.getCourses();
    this.listeners.forEach((listener) => {
      try {
        listener(snapshot);
      } catch (error) {
        console.error('Course listener error', error);
      }
    });
  }

  public clearCache(): void {
    this.courses = [];
    this.lastSyncedAt = 0;
    this.membersLoadedFor.clear();
    this.memberRequests.clear();
    this.notifyListeners();
  }

  public hasSynced(): boolean {
    return this.lastSyncedAt > 0;
  }

  public async syncWithBackend(force = false): Promise<void> {
    if (!force && this.lastSyncedAt > 0 && Date.now() - this.lastSyncedAt < COURSE_SYNC_TTL_MS) {
      return;
    }
    if (this.syncPromise) {
      return this.syncPromise;
    }
    this.syncPromise = (async () => {
      try {
        // Fetch ONLY the course list here — student rosters are lazy-loaded on demand
        // when opening a course's People tab instead of firing N+1 member requests upfront.
        const backendCourses = await api.listCourses(force);
        const existingById = new Map<number, CourseBlueprint>();
        for (const existing of this.courses) {
          if (existing.courseId !== undefined) {
            existingById.set(existing.courseId, existing);
          }
        }

        this.courses = backendCourses.map((backendCourse) => {
          const previous = existingById.get(backendCourse.course_id);
          return new CourseBlueprint(
            backendCourse.course_code,
            `${backendCourse.course_code}: ${backendCourse.course_name}`,
            backendCourse.teacher_name || backendCourse.teacher_email || 'Course teacher',
            'Current term',
            backendCourse.class_code || previous?.cohortCode || '',
            '#eeeeee',
            backendCourse.students_count ?? 0,
            previous?.units ?? [],
            previous?.gradingWeights ?? { quizzes: 20, assignments: 30, attendance: 10, finalExam: 40 },
            backendCourse.description || '',
            previous?.duePreview ?? '',
            previous?.tags ?? [],
            backendCourse.created_at || new Date().toISOString(),
            previous?.enrolledStudents ?? [],
            backendCourse.course_id,
            backendCourse.teacher_email,
            backendCourse.syllabus_coverage_pct ?? null,
            backendCourse.topics_count ?? 0,
            backendCourse.completed_topics_count ?? 0,
            backendCourse.is_active ?? true,
            backendCourse.is_hidden ?? false
          );
        });
        this.lastSyncedAt = Date.now();
        this.saveCoursesToStorage(this.courses);
        this.notifyListeners();
      } finally {
        this.syncPromise = null;
      }
    })();
    return this.syncPromise;
  }

  public async loadCourseMembers(courseId: number, force = false): Promise<EnrolledStudent[]> {
    const course = this.courses.find((item) => item.courseId === courseId);
    if (!force && this.membersLoadedFor.has(courseId) && course) {
      return course.enrolledStudents ?? [];
    }
    const existingRequest = this.memberRequests.get(courseId);
    if (existingRequest && !force) {
      return existingRequest;
    }

    const request = (async () => {
      const rawMembers = await api.listCourseMembers(courseId, force);
      const members: EnrolledStudent[] = rawMembers.map((member) => ({
        id: String(member.student_id),
        name: member.full_name,
        email: member.email,
        avatar: member.full_name.split(/\s+/).map((part) => part[0] || '').join('').slice(0, 2).toUpperCase(),
        joinedAt: member.enrolled_at ? new Date(member.enrolled_at).toLocaleDateString() : '',
        isCourseCr: member.is_course_cr,
      }));
      this.membersLoadedFor.add(courseId);
      const target = this.courses.find((item) => item.courseId === courseId);
      if (target) {
        target.enrolledStudents = members;
        target.studentsCount = Math.max(target.studentsCount, members.length);
      }
      return members;
    })().finally(() => {
      this.memberRequests.delete(courseId);
    });

    this.memberRequests.set(courseId, request);
    return request;
  }

  public hasLoadedMembers(courseId: number): boolean {
    return this.membersLoadedFor.has(courseId);
  }

  public static getInstance(): ClassroomAcademicFacade {
    if (!ClassroomAcademicFacade.instance) {
      ClassroomAcademicFacade.instance = new ClassroomAcademicFacade();
    }
    return ClassroomAcademicFacade.instance;
  }

  /**
   * The exact 4 academic courses matching index.html lines 1442–1560
   */
  private loadCoursesFromStorage(): CourseBlueprint[] {
    return [];
  }

  private saveCoursesToStorage(courses: CourseBlueprint[]): void {
    try {
      localStorage.setItem('classoverflow_courses_v2_6', JSON.stringify(courses));
    } catch {
      // ignore storage quota failures
    }
  }

  private loadAnnouncementsFromStorage(): CourseAnnouncement[] {
    try {
      const data = localStorage.getItem('classoverflow_announcements_v2_4');
      if (data) return JSON.parse(data);
    } catch {}

    const defaultAnnouncements: CourseAnnouncement[] = [
      {
        id: 'ann-1',
        courseCode: 'CSE-3102',
        authorName: 'Gojo Satoru',
        authorRole: 'Teacher',
        authorAvatar: 'AH',
        title: 'Milestone 2.1 & 2.2 Architectural Guidelines Published',
        content: 'Please study the 4 design patterns implemented in Milestone 2.1 alongside Milestone 2.2 Prototype, Facade, and Observer patterns. Viva review will take place this Thursday.',
        attachmentTag: 'Syllabus & Viva Notice',
        streamedToDiscord: true,
        createdAt: 'Today, 10:15 AM',
        likes: 18
      },
      {
        id: 'ann-2',
        courseCode: 'CSE-3102',
        authorName: 'Daemon Targaryen',
        authorRole: 'CR (Roll 55)',
        authorAvatar: 'NO',
        title: 'Class Schedule Update: Lab Room Shift to Room 402',
        content: 'Due to network maintenance in Lab 2, our Software Engineering Lab session will temporarily shift to Room 402 with full projector support.',
        attachmentTag: 'CR Schedule Coordination',
        streamedToDiscord: true,
        createdAt: 'Yesterday, 3:40 PM',
        likes: 24
      }
    ];
    this.saveAnnouncementsToStorage(defaultAnnouncements);
    return defaultAnnouncements;
  }

  private saveAnnouncementsToStorage(announcements: CourseAnnouncement[]): void {
    localStorage.setItem('classoverflow_announcements_v2_4', JSON.stringify(announcements));
  }

  // ================= FACADE HIGH-LEVEL UNIFIED OPERATIONS =================

  /**
   * Facade Method: Clone Course via Prototype Pattern
   * Duplicates an existing course with all its curriculum units and topics,
   * resets completed checkboxes to 0%, assigns new term/code in <150ms.
   */
  public cloneCourseBlueprint(
    sourceCourseCode: string,
    newCourseTitle: string,
    newTerm: string,
    newCode: string,
    session: IUserSession
  ): { success: boolean; message: string; clonedCourse?: CourseBlueprint } {
    const check = SecurityBouncerProxy.inspectAction('create_course', session);
    if (!check.allowed) {
      return { success: false, message: check.violation?.resource || 'Unauthorized action' };
    }

    const source = this.courses.find((c) => c.code === sourceCourseCode);
    if (!source) {
      return { success: false, message: `Source course ${sourceCourseCode} not found.` };
    }

    // Prototype Pattern invocation
    const cloned = source.cloneForNewCohort(newCourseTitle, newTerm, newCode);
    cloned.instructor = session.name;
    cloned.instructorEmail = session.email;
    this.courses.unshift(cloned);
    this.saveCoursesToStorage(this.courses);

    // Observer notification
    this.publisher.notify({
      id: `evt-clone-${Date.now()}`,
      type: 'COURSE_CLONED',
      courseCode: cloned.code,
      actor: session.name,
      actorRole: session.getRoleLabel(),
      payload: {
        title: cloned.title,
        content: `Cloned full syllabus from ${source.code} with ${cloned.units.reduce((acc, u) => acc + u.topics.length, 0)} curriculum topics.`,
        extra: { sourceCode: sourceCourseCode, newCohortCode: cloned.cohortCode }
      },
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    });

    return {
      success: true,
      message: `Course successfully cloned via Prototype Pattern! New Join Code: ${cloned.cohortCode}`,
      clonedCourse: cloned
    };
  }

  public getCourses(): CourseBlueprint[] {
    return [...this.courses];
  }

  public getCourseByCode(code: string): CourseBlueprint | undefined {
    return this.courses.find((c) => c.code.toLowerCase() === code.toLowerCase());
  }

  public getAnnouncements(courseCode?: string): CourseAnnouncement[] {
    if (!courseCode) return [...this.announcements];
    return this.announcements.filter((a) => a.courseCode.toLowerCase() === courseCode.toLowerCase());
  }

  public likeAnnouncement(id: string): void {
    const item = this.announcements.find((a) => a.id === id);
    if (item) {
      item.likes += 1;
      this.saveAnnouncementsToStorage(this.announcements);
    }
  }

  public updateCourseCoverage(
    courseId: number,
    coveragePct: number | null,
    topicsCount: number,
    completedTopicsCount: number
  ): CourseBlueprint | undefined {
    const course = this.courses.find((c) => c.courseId === courseId);
    if (!course) return undefined;
    course.syllabusCoveragePct = coveragePct;
    course.topicsCount = topicsCount;
    course.completedTopicsCount = completedTopicsCount;
    this.saveCoursesToStorage(this.courses);
    return course;
  }

  public toggleTopicCompletion(courseCode: string, topicId: string): void {
    const course = this.getCourseByCode(courseCode);
    if (!course) return;
    for (const unit of course.units) {
      for (const topic of unit.topics) {
        if (topic.id === topicId) {
          topic.isCompleted = !topic.isCompleted;
          this.saveCoursesToStorage(this.courses);
          return;
        }
      }
    }
  }

  public isTeacherCreator(course: CourseBlueprint, session: IUserSession): boolean {
    if (!session) return false;
    if (course.instructorEmail && session.email) {
      if (course.instructorEmail.trim().toLowerCase() === session.email.trim().toLowerCase()) {
        return true;
      }
    }
    return course.instructor.trim().toLowerCase() === session.name.trim().toLowerCase();
  }

  public isStudentEnrolled(courseCode: string, studentEmailOrId?: string): boolean {
    if (!studentEmailOrId) return false;
    const course = this.getCourseByCode(courseCode);
    if (!course || !course.enrolledStudents) return false;
    const query = studentEmailOrId.toLowerCase();
    return course.enrolledStudents.some(
      (s) => s.email.toLowerCase() === query || s.id.toLowerCase() === query
    );
  }

  public getCourseByInvitationId(invitationId: string): CourseBlueprint | undefined {
    const clean = (invitationId || '').trim().toLowerCase();
    if (!clean) return undefined;
    return this.courses.find(
      (c) => c.cohortCode.trim().toLowerCase() === clean || c.code.trim().toLowerCase() === clean
    );
  }
}
