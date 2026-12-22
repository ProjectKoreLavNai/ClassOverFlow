import React, { Suspense, lazy, useCallback, useEffect, useMemo, useState, useTransition } from 'react';
import {
  Archive, ArchiveRestore, ArrowLeft, Copy, Check, LogOut, MoreVertical,
  CheckCircle2, Circle, Plus,
  UserPlus, Lock, Sliders, Search,
} from 'lucide-react';
import { CourseBlueprint, type EnrolledStudent } from '../../patterns/prototype/CoursePrototype';
import { CourseSyllabusComposite } from '../../patterns/composite/SyllabusComposite';
import { ClassroomAcademicFacade } from '../../patterns/facade/ClassroomAcademicFacade';
import type { CourseAnnouncement } from '../../patterns/facade/ClassroomAcademicFacade';
import {
  type MarksDistributionItem,
  getStoredMarksDistribution,
  storeMarksDistribution,
  DEFAULT_MARKS_DISTRIBUTION,
} from '../../utils/marksDistribution';
import { useAuth } from '../../context/AuthContext';
import { getCourseTheme, getInitials, getPersonTint } from '../../utils/courseTheme';
import api, {
  ApiError,
  type BackendAnnouncement,
  type BackendAnnouncementAttachment,
  type BackendAssignment,
  type BackendComment,
  type BackendGradebook,
  type BackendMark,
  type BackendPoll,
  type BackendTopic,
  type CalendarEvent,
  type CourseworkTarget,
} from '../../services/api';
import { AnnouncementCard } from './AnnouncementCard';
import { AttachmentPicker } from './AttachmentPicker';
import { FilePreview } from './FilePreview';
import { PollCard } from './PollCard';
import { ListRowsSkeleton } from '../ui/Skeleton';
import { CourseEmailDomainSettings } from './CourseEmailDomainSettings';
import { SavedLectureDraftsPanel } from './SavedLectureDraftsPanel';

// Lazy-load heavy tabs and modals so opening a course only evaluates the active Stream tab.
const ClassworkTab = lazy(() => import('./ClassworkTab').then((m) => ({ default: m.ClassworkTab })));
const CourseStreamingToggle = lazy(() =>
  import('./CourseStreamingToggle').then((m) => ({ default: m.CourseStreamingToggle }))
);
const CourseAIStudioTab = lazy(() =>
  import('./CourseAIStudioTab').then((m) => ({ default: m.CourseAIStudioTab }))
);
const JoinCourseModal = lazy(() =>
  import('./JoinCourseModal').then((m) => ({ default: m.JoinCourseModal }))
);
const MarksDistributionModal = lazy(() =>
  import('./MarksDistributionModal').then((m) => ({ default: m.MarksDistributionModal }))
);
const AssignmentWeightsModal = lazy(() =>
  import('./AssignmentWeightsModal').then((m) => ({ default: m.AssignmentWeightsModal }))
);
const EmailResultsModal = lazy(() =>
  import('./EmailResultsModal').then((m) => ({ default: m.EmailResultsModal }))
);
const AddTopicModal = lazy(() =>
  import('./AddTopicModal').then((m) => ({ default: m.AddTopicModal }))
);

interface Props {
  course: CourseBlueprint;
  calendarTarget?: CalendarEvent | CourseworkTarget | null;
  onArchiveCourse: (course: CourseBlueprint) => Promise<void>;
  onUnarchiveCourse: (course: CourseBlueprint) => Promise<void>;
  onLeaveCourse: (course: CourseBlueprint) => Promise<void>;
  onBack: () => void;
  onCourseUpdated: (course: CourseBlueprint) => void;
}

type CourseTab = 'stream' | 'classwork' | 'syllabus' | 'attendance' | 'grades' | 'people';

const COURSE_TABS: Array<{ id: CourseTab; label: string }> = [
  { id: 'stream', label: 'Stream' },
  { id: 'classwork', label: 'Classwork' },
  { id: 'syllabus', label: 'Syllabus' },
  { id: 'attendance', label: 'Attendance' },
  { id: 'grades', label: 'Gradebook' },
  { id: 'people', label: 'People' },
];

const ATTENDANCE_MINIMUM = 75;
const ANNOUNCEMENTS_PAGE_SIZE = 10;
const STUDENTS_PAGE_SIZE = 25;
const pct1 = (value: number) => `${value.toFixed(1)}%`;

const mapBackendAnnouncement = (item: BackendAnnouncement, courseCode: string): CourseAnnouncement => {
  const isCR = item.author_role?.toUpperCase() === 'CR';
  const authorName =
    item.author_name ||
    item.author_email?.split('@')[0] ||
    (isCR ? 'Class Representative' : 'Teacher');
  return {
    id: String(item.announcement_id),
    courseCode,
    authorName,
    authorEmail: item.author_email,
    authorRole: isCR ? 'Class Representative (CR)' : 'Teacher',
    authorAvatar: getInitials(authorName),
    title: item.title,
    content: item.content,
    materialId: item.material_id ?? null,
    materialTitle: item.material_title ?? null,
    materialFiles: item.material_files ?? [],
    attachments: item.attachments ?? [],
    attachmentTag: '',
    streamedToDiscord: false,
    createdAt: item.created_at ? new Date(item.created_at).toLocaleString() : '',
    likes: 0,
  };
};

export const CourseDetailView: React.FC<Props> = ({
  course,
  calendarTarget,
  onArchiveCourse,
  onUnarchiveCourse,
  onLeaveCourse,
  onBack,
  onCourseUpdated,
}) => {
  const { session, setViolation } = useAuth();
  const facade = ClassroomAcademicFacade.getInstance();
  const isTeacher = session?.role === 'teacher';
  const isArchived = course.isActive === false;
  const canEditCourseGrades = !isArchived && Boolean(session?.canEditGrades());
  const theme = getCourseTheme(course);

  const [activeTab, setActiveTab] = useState<CourseTab>(() => (
    calendarTarget && calendarTarget.event_type !== 'CLASS' ? 'classwork' : 'stream'
  ));
  const [lectureDraftsRefreshKey, setLectureDraftsRefreshKey] = useState(0);
  const [, startTabTransition] = useTransition();

  // Stream / announcements state (paginated + batched comments)
  const [announcements, setAnnouncements] = useState<CourseAnnouncement[]>([]);
  const [commentsByAnnouncement, setCommentsByAnnouncement] = useState<Record<number, BackendComment[]>>({});
  const [isLoadingAnnouncements, setIsLoadingAnnouncements] = useState(true);
  const [isLoadingMoreAnnouncements, setIsLoadingMoreAnnouncements] = useState(false);
  const [hasMoreAnnouncements, setHasMoreAnnouncements] = useState(false);
  const [announcementsError, setAnnouncementsError] = useState<string | null>(null);

  // Assignments, polls & gradebook state
  const [upcoming, setUpcoming] = useState<BackendAssignment[]>([]);
  const [coursePolls, setCoursePolls] = useState<BackendPoll[]>([]);
  const [coursePollsError, setCoursePollsError] = useState<string | null>(null);
  const [gradebook, setGradebook] = useState<BackendGradebook | null>(null);
  const [dataError, setDataError] = useState<string | null>(null);

  // Attendance & gradebook editing state
  const [attendanceDate, setAttendanceDate] = useState(new Date().toISOString().slice(0, 10));
  const [attendanceStatuses, setAttendanceStatuses] = useState<Record<number, 'PRESENT' | 'ABSENT'>>({});
  const [isSavingAttendance, setIsSavingAttendance] = useState(false);
  const [attendanceFeedback, setAttendanceFeedback] = useState<string | null>(null);
  const [attendanceSearch, setAttendanceSearch] = useState('');
  const [attendancePage, setAttendancePage] = useState(0);

  const [markDrafts, setMarkDrafts] = useState<Record<string, string>>({});
  const [isSavingGradebook, setIsSavingGradebook] = useState(false);
  const [gradebookFeedback, setGradebookFeedback] = useState<string | null>(null);
  const [gradebookSearch, setGradebookSearch] = useState('');
  const [gradebookPage, setGradebookPage] = useState(0);
  const [showAIInsights, setShowAIInsights] = useState(false);

  const [isEmailResultsOpen, setIsEmailResultsOpen] = useState(false);
  const [isDistributionModalOpen, setIsDistributionModalOpen] = useState(false);
  const [isWeightsModalOpen, setIsWeightsModalOpen] = useState(false);
  const [distributionLoadedFor, setDistributionLoadedFor] = useState<number | null>(null);
  const [activeDistribution, setActiveDistribution] = useState<MarksDistributionItem[]>(() =>
    course.courseId ? getStoredMarksDistribution(course.courseId) : DEFAULT_MARKS_DISTRIBUTION
  );

  // People tab lazy-loaded roster state
  const [enrolledMembers, setEnrolledMembers] = useState<EnrolledStudent[]>(() => course.enrolledStudents ?? []);
  const [isLoadingMembers, setIsLoadingMembers] = useState(false);
  const [membersError, setMembersError] = useState<string | null>(null);
  const [crUpdateStudentId, setCrUpdateStudentId] = useState<number | null>(null);
  const [crAssignmentFeedback, setCrAssignmentFeedback] = useState<string | null>(null);
  const [peopleSearch, setPeopleSearch] = useState('');
  const [peopleVisibleCount, setPeopleVisibleCount] = useState(STUDENTS_PAGE_SIZE);

  // Announcement composer state
  const [isComposerExpanded, setIsComposerExpanded] = useState(false);
  const [postTitle, setPostTitle] = useState('');
  const [postContent, setPostContent] = useState('');
  const [streamDiscord, setStreamDiscord] = useState(true);
  const [isPublishing, setIsPublishing] = useState(false);
  const [publishFeedback, setPublishFeedback] = useState<string | null>(null);
  const [publishError, setPublishError] = useState<string | null>(null);
  const [postFiles, setPostFiles] = useState<File[]>([]);
  const [pendingAnnouncementId, setPendingAnnouncementId] = useState<number | null>(null);
  const [postPreview, setPostPreview] = useState<{ fileName: string; blob: Blob } | null>(null);

  // Class code & syllabus state
  const [copiedCode, setCopiedCode] = useState(false);
  const [classCodeFeedback, setClassCodeFeedback] = useState<string | null>(null);
  const [isJoinOpen, setIsJoinOpen] = useState(false);
  const [topics, setTopics] = useState<BackendTopic[]>([]);
  const [isAddTopicOpen, setIsAddTopicOpen] = useState(false);
  const [togglingTopicId, setTogglingTopicId] = useState<number | null>(null);
  const [syllabusError, setSyllabusError] = useState<string | null>(null);

  const isLearner = session?.role === 'student';
  const isEnrolled = isLearner
    ? Boolean(course.courseId)
    : session ? facade.isStudentEnrolled(course.code, session.email) : false;
  const isCourseTeacher = Boolean(
    session?.role === 'teacher' && facade.isTeacherCreator(course, session)
  );
  const canManageCourse = isCourseTeacher && !isArchived;
  const canPostAnnouncement = canManageCourse;
  const canComment = Boolean(session && !isArchived && (isLearner ? isEnrolled : isCourseTeacher));

  const handleCourseRepresentativeChange = async (studentId: number | null) => {
    if (!course.courseId) return;
    setCrUpdateStudentId(studentId ?? -1);
    setCrAssignmentFeedback(null);
    try {
      const representative = await api.setCourseRepresentative(course.courseId, studentId);
      const members = await facade.loadCourseMembers(course.courseId, true);
      setEnrolledMembers(members);
      setCrAssignmentFeedback(representative ? `${representative.full_name} is the CR for this course.` : 'Course CR appointment removed.');
    } catch (error) {
      setCrAssignmentFeedback(error instanceof Error ? error.message : 'Unable to update course CR.');
    } finally {
      setCrUpdateStudentId(null);
    }
  };

  // Targeted data loaders — each section refreshes independently without refetching everything else.
  const loadAnnouncementsPage = useCallback(async (offset = 0, append = false, bypassCache = false) => {
    if (!course.courseId) return;
    if (append) {
      setIsLoadingMoreAnnouncements(true);
    } else {
      setIsLoadingAnnouncements(true);
    }
    try {
      const page = await api.listAnnouncementsPage(course.courseId, {
        limit: ANNOUNCEMENTS_PAGE_SIZE,
        offset,
        includeComments: true,
        bypassCache,
      });
      setAnnouncementsError(null);
      const mapped = page.data.map((item) => mapBackendAnnouncement(item, course.code));
      const newComments: Record<number, BackendComment[]> = {};
      for (const item of page.data) {
        newComments[item.announcement_id] = item.comments ?? [];
      }
      setAnnouncements((current) => (append ? [...current, ...mapped] : mapped));
      setCommentsByAnnouncement((current) => (append ? { ...current, ...newComments } : newComments));
      setHasMoreAnnouncements(Boolean(page.meta.has_more));
    } catch (error) {
      setAnnouncementsError(
        error instanceof ApiError && error.status === 403
          ? 'Announcements for this course are not available to your role.'
          : error instanceof Error ? error.message : 'Unable to load announcements'
      );
    } finally {
      setIsLoadingAnnouncements(false);
      setIsLoadingMoreAnnouncements(false);
    }
  }, [course.courseId, course.code]);

  const refreshAssignments = useCallback(async () => {
    if (!course.courseId) return;
    try {
      const rows = await api.listCourseAssignments(course.courseId, true);
      setUpcoming(rows);
      setDataError(null);
    } catch (error) {
      setDataError(error instanceof Error ? error.message : 'Unable to load coursework');
    }
  }, [course.courseId]);

  const refreshStreamForMaterials = useCallback(() => {
    void loadAnnouncementsPage(0, false, true);
  }, [loadAnnouncementsPage]);

  const refreshGradebook = useCallback(async (bypassCache = false) => {
    if (!course.courseId) return;
    try {
      const gradebookData = await api.getGradebook(course.courseId, bypassCache);
      setGradebook(gradebookData);
      setDataError(null);
    } catch (error) {
      setDataError(error instanceof Error ? error.message : 'Unable to load gradebook');
    }
  }, [course.courseId]);

  useEffect(() => {
    const handleGradebookUpdated = () => {
      void refreshGradebook(true);
    };
    window.addEventListener('classoverflow:gradebook-updated', handleGradebookUpdated);
    return () => {
      window.removeEventListener('classoverflow:gradebook-updated', handleGradebookUpdated);
    };
  }, [refreshGradebook]);

  // Initial load for a course: 3 parallel requests instead of 25+ sequential/N+1 calls.
  useEffect(() => {
    if (!course.courseId) return;
    const courseId = course.courseId;
    setAnnouncements([]);
    setCommentsByAnnouncement({});
    setHasMoreAnnouncements(false);
    setAnnouncementsError(null);
    setIsLoadingAnnouncements(true);
    setUpcoming([]);
    setCoursePolls([]);
    setCoursePollsError(null);
    setGradebook(null);
    setDataError(null);
    setActiveDistribution(getStoredMarksDistribution(courseId));
    setDistributionLoadedFor(null);
    setEnrolledMembers(course.enrolledStudents ?? []);
    setMembersError(null);
    setTopics([]);
    setSyllabusError(null);
    setAttendancePage(0);
    setGradebookPage(0);
    setPeopleVisibleCount(STUDENTS_PAGE_SIZE);

    let active = true;
    void loadAnnouncementsPage(0, false, false);
    Promise.all([
      api.listCourseAssignments(courseId),
      api.getGradebook(courseId),
    ])
      .then(([upcomingRows, gradebookData]) => {
        if (!active) return;
        setUpcoming(upcomingRows);
        setGradebook(gradebookData);
        setDataError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setDataError(error instanceof Error ? error.message : 'Unable to load course records');
      });

    api.listTopics(courseId)
      .then((syllabus) => {
        if (!active) return;
        setTopics(syllabus.topics);
        setSyllabusError(null);
        const synced = facade.updateCourseCoverage(
          courseId,
          syllabus.coverage_pct,
          syllabus.total_count,
          syllabus.completed_count
        );
        if (synced) onCourseUpdated(synced);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setSyllabusError(error instanceof Error ? error.message : 'Unable to load syllabus topics');
      });

    const refreshCoursePolls = (bypassCache = false) => {
      api.listCoursePolls(courseId, bypassCache)
        .then((rows) => {
          if (active) {
            setCoursePolls(rows);
            setCoursePollsError(null);
          }
        })
        .catch((error: unknown) => {
          if (active) {
            setCoursePollsError(error instanceof Error ? error.message : 'Unable to load course polls');
          }
        });
    };
    refreshCoursePolls(false);
    const onPollsUpdated = () => refreshCoursePolls(true);
    const onAnnouncementsUpdated = (event: Event) => {
      const detail = (event as CustomEvent<{ courseId?: number }>).detail;
      if (!detail?.courseId || detail.courseId === courseId) {
        void loadAnnouncementsPage(0, false, true);
      }
    };
    window.addEventListener('classoverflow:polls-updated', onPollsUpdated);
    window.addEventListener('classoverflow:announcements-updated', onAnnouncementsUpdated);

    return () => {
      active = false;
      window.removeEventListener('classoverflow:polls-updated', onPollsUpdated);
      window.removeEventListener('classoverflow:announcements-updated', onAnnouncementsUpdated);
    };
  }, [course.courseId, loadAnnouncementsPage]);

  // Lazy-load marks distribution only when Attendance or Gradebook tab is opened.
  useEffect(() => {
    if (!course.courseId) return;
    if (activeTab !== 'attendance' && activeTab !== 'grades') return;
    if (distributionLoadedFor === course.courseId) return;

    let active = true;
    api.getMarksDistribution(course.courseId)
      .then((items) => {
        if (!active) return;
        setActiveDistribution(items);
        storeMarksDistribution(course.courseId!, items);
        setDistributionLoadedFor(course.courseId!);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setGradebookFeedback(error instanceof Error ? error.message : 'Unable to load marks distribution');
      });
    return () => { active = false; };
  }, [activeTab, course.courseId, distributionLoadedFor]);

  // Lazy-load People roster only when People tab is opened.
  useEffect(() => {
    if (activeTab !== 'people' || !course.courseId) return;
    if (facade.hasLoadedMembers(course.courseId)) {
      setEnrolledMembers(course.enrolledStudents ?? []);
      return;
    }
    let active = true;
    setIsLoadingMembers(true);
    setMembersError(null);
    facade.loadCourseMembers(course.courseId)
      .then((members) => {
        if (active) setEnrolledMembers(members);
      })
      .catch((error: unknown) => {
        if (active) setMembersError(error instanceof Error ? error.message : 'Unable to load enrolled students');
      })
      .finally(() => {
        if (active) setIsLoadingMembers(false);
      });
    return () => { active = false; };
  }, [activeTab, course.courseId, course.enrolledStudents, facade]);

  useEffect(() => {
    if (!gradebook || gradebook.sessions.length === 0) return;
    if (!canEditCourseGrades) {
      const hasCurrentDate = gradebook.sessions.some((item) => item.session_date === attendanceDate);
      if (!hasCurrentDate) {
        const latestSession = [...gradebook.sessions].sort((a, b) =>
          b.session_date.localeCompare(a.session_date)
        )[0];
        if (latestSession) {
          setAttendanceDate(latestSession.session_date);
        }
      }
    }
  }, [gradebook, session, attendanceDate]);

  useEffect(() => {
    const selectedSession = gradebook?.sessions.find((item) => item.session_date === attendanceDate);
    if (selectedSession) {
      setAttendanceStatuses(Object.fromEntries(
        selectedSession.records.map((record) => [record.student_id, record.status])
      ));
    } else if (gradebook) {
      setAttendanceStatuses(Object.fromEntries(
        gradebook.students.map((student) => [student.student_id, 'ABSENT'])
      ));
    }
  }, [attendanceDate, gradebook]);

  const belowMinimum = gradebook?.below_minimum ?? [];
  const averageAttendance = gradebook?.average_attendance;
  const averageTotal = useMemo(() => {
    if (!gradebook?.students.length) return null;
    const sum = gradebook.students.reduce((acc, student) => {
      const marks = student.marks.reduce((total, mark) => total + Number(mark.marks_obtained), 0);
      return acc + marks;
    }, 0);
    return sum / gradebook.students.length;
  }, [gradebook]);

  const getStudentMark = useCallback(
    (marks: BackendMark[], name: string) =>
      marks.find((mark) => mark.assessment_name.toLowerCase() === name.toLowerCase()),
    []
  );
  const getMarkValue = useCallback(
    (studentId: number, name: string, mark?: BackendMark) =>
      markDrafts[`${studentId}:${name}`] ?? (mark ? String(mark.marks_obtained) : ''),
    [markDrafts]
  );

  // Announcement callbacks — mutate local state directly without refetching the entire course.
  const handleAnnouncementCreated = useCallback((created: BackendAnnouncement) => {
    const mapped = mapBackendAnnouncement(created, course.code);
    setAnnouncements((current) => [mapped, ...current]);
    setCommentsByAnnouncement((current) => ({ ...current, [created.announcement_id]: [] }));
  }, [course.code]);

  const handleAnnouncementUpdated = useCallback((updated: {
    announcement_id: number;
    title: string;
    content: string;
    attachments?: BackendAnnouncementAttachment[];
  }) => {
    setAnnouncements((current) =>
      current.map((entry) =>
        Number(entry.id) === updated.announcement_id
          ? {
              ...entry,
              title: updated.title,
              content: updated.content,
              attachments: updated.attachments ?? entry.attachments,
            }
          : entry
      )
    );
  }, []);

  const handleAnnouncementDeleted = useCallback((announcementId: number) => {
    setAnnouncements((current) => current.filter((item) => Number(item.id) !== announcementId));
    setCommentsByAnnouncement((current) => {
      const remaining = { ...current };
      delete remaining[announcementId];
      return remaining;
    });
  }, []);

  const handleCommentAdded = useCallback((announcementId: number, comment: BackendComment) => {
    setCommentsByAnnouncement((current) => ({
      ...current,
      [announcementId]: [...(current[announcementId] || []), comment],
    }));
  }, []);

  const handleCommentUpdated = useCallback((announcementId: number, updatedComment: BackendComment) => {
    setCommentsByAnnouncement((current) => ({
      ...current,
      [announcementId]: (current[announcementId] || []).map((comment) =>
        comment.comment_id === updatedComment.comment_id ? updatedComment : comment
      ),
    }));
  }, []);

  const handleCommentDeleted = useCallback((announcementId: number, commentId: number) => {
    setCommentsByAnnouncement((current) => ({
      ...current,
      [announcementId]: (current[announcementId] || []).filter(
        (comment) => comment.comment_id !== commentId
      ),
    }));
  }, []);

  const handleCopyCode = async () => {
    try {
      let classCode = course.cohortCode;
      if (!classCode && course.courseId) {
        const result = await api.generateCourseClassCode(course.courseId);
        classCode = result.class_code;
        course.cohortCode = classCode;
        onCourseUpdated(course);
      }
      if (!classCode) throw new Error('Class code is not available for this course');

      try {
        await navigator.clipboard.writeText(classCode);
      } catch {
        const input = document.createElement('textarea');
        input.value = classCode;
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
        if (!copied) throw new Error('Clipboard access is unavailable');
      }

      setCopiedCode(true);
      setClassCodeFeedback('Class code copied.');
      window.setTimeout(() => {
        setCopiedCode(false);
        setClassCodeFeedback(null);
      }, 3000);
    } catch (error) {
      setCopiedCode(false);
      setClassCodeFeedback(error instanceof Error ? error.message : 'Unable to copy class code');
    }
  };

  const handlePublish = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!session || !course.courseId || isPublishing) return;
    setIsPublishing(true);
    setPublishError(null);
    let announcementId = pendingAnnouncementId;
    let wasCreated = false;
    try {
      if (announcementId === null) {
        const created = await api.createAnnouncement(course.courseId, {
          title: postTitle.trim() || 'Course Stream Memo',
          content: postContent.trim(),
        });
        announcementId = created.announcement_id;
        wasCreated = true;
        setPendingAnnouncementId(announcementId);
        handleAnnouncementCreated(created);
      }
      if (postFiles.length > 0) {
        const attachments = await api.uploadAnnouncementAttachments(announcementId, postFiles);
        handleAnnouncementUpdated({
          announcement_id: announcementId,
          title: postTitle.trim() || 'Course Stream Memo',
          content: postContent.trim(),
          attachments,
        });
      }
      setPostTitle('');
      setPostContent('');
      setPostFiles([]);
      setPendingAnnouncementId(null);
      setIsComposerExpanded(false);
      setPublishFeedback(
        postFiles.length > 0
          ? 'Announcement and attachments posted to the course stream.'
          : 'Announcement published to course stream.',
      );
      window.setTimeout(() => setPublishFeedback(null), 4000);
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to publish announcement';
      setPublishError(
        wasCreated
          ? `Announcement posted, but its attachments could not be uploaded: ${message}`
          : message,
      );
    } finally {
      setIsPublishing(false);
    }
  };

  const handleSaveAttendance = async () => {
    if (!course.courseId || !gradebook) return;
    setIsSavingAttendance(true);
    setAttendanceFeedback(null);
    try {
      await api.saveAttendance(course.courseId, {
        session_date: attendanceDate,
        records: gradebook.students.map((student) => ({
          student_id: student.student_id,
          status: attendanceStatuses[student.student_id] || 'ABSENT',
        })),
      });
      await refreshGradebook(true);
      setAttendanceFeedback(`Daily attendance saved for ${attendanceDate}.`);
    } catch (error) {
      setAttendanceFeedback(error instanceof Error ? error.message : 'Unable to save attendance');
      await refreshGradebook(true);
    } finally {
      setIsSavingAttendance(false);
    }
  };

  const handleSaveGradebook = async () => {
    if (!course.courseId || !gradebook) return;
    setIsSavingGradebook(true);
    setGradebookFeedback(null);
    try {
      const marksToSave: Array<{
        mark_id?: number;
        student_id: number;
        assessment_name: string;
        marks_obtained: number;
        total_marks: number;
      }> = [];
      const deleteMarkIds: number[] = [];
      for (const student of gradebook.students) {
        for (const assessment of activeDistribution) {
          const mark = getStudentMark(student.marks, assessment.name);
          const draft = markDrafts[`${student.student_id}:${assessment.name}`];
          if (draft === undefined) continue;
          if (draft.trim() === '') {
            if (mark) deleteMarkIds.push(mark.mark_id);
            continue;
          }
          const obtained = Number(draft);
          if (!mark || Number(mark.marks_obtained) !== obtained || Number(mark.total_marks) !== assessment.total_marks) {
            marksToSave.push({
              ...(mark ? { mark_id: mark.mark_id } : {}),
              student_id: student.student_id,
              assessment_name: assessment.name,
              marks_obtained: obtained,
              total_marks: assessment.total_marks,
            });
          }
        }
      }
      await api.saveGradebook(course.courseId, {
        marks: marksToSave,
        delete_mark_ids: deleteMarkIds,
      });
      setMarkDrafts({});
      await refreshGradebook(true);
      setGradebookFeedback('Marks saved.');
    } catch (error) {
      setGradebookFeedback(error instanceof Error ? error.message : 'Unable to save marks');
      await refreshGradebook(true);
    } finally {
      setIsSavingGradebook(false);
    }
  };

  const syncSyllabusState = (nextTopics: BackendTopic[]) => {
    setTopics(nextTopics);
    if (!course.courseId) return;
    const composite = new CourseSyllabusComposite(nextTopics);
    const updated = facade.updateCourseCoverage(
      course.courseId,
      composite.getCoveragePercent(),
      composite.getTotalCount(),
      composite.getCompletedCount()
    );
    if (updated) onCourseUpdated(updated);
  };

  const handleTopicCreated = (created: BackendTopic) => {
    setSyllabusError(null);
    syncSyllabusState([...topics, created]);
  };

  const handleToggleTopic = async (topic: BackendTopic) => {
    if (!course.courseId || !canManageCourse || togglingTopicId === topic.topic_id) return;
    setTogglingTopicId(topic.topic_id);
    setSyllabusError(null);
    try {
      const updatedTopic = await api.updateTopic(course.courseId, topic.topic_id, {
        is_completed: !topic.is_completed,
      });
      syncSyllabusState(
        topics.map((item) => (item.topic_id === updatedTopic.topic_id ? updatedTopic : item))
      );
    } catch (error) {
      setSyllabusError(error instanceof Error ? error.message : 'Unable to update topic');
    } finally {
      setTogglingTopicId(null);
    }
  };

  const {
    completedTopicsCount,
    totalTopicsCount,
    totalWeightage,
    completedWeightage,
    progressPercent,
  } = useMemo(() => {
    const composite = new CourseSyllabusComposite(topics);
    return {
      completedTopicsCount: composite.getCompletedCount(),
      totalTopicsCount: composite.getTotalCount(),
      totalWeightage: composite.getTotalWeightage(),
      completedWeightage: composite.getCompletedWeightage(),
      progressPercent: composite.getCoveragePercent(),
    };
  }, [topics]);

  const cleanTitle = course.title.replace(/^[A-Z]{2,4}-\d{3,4}:\s*/, '');
  const sectionLine = course.sectionInfo.split('•').map((s) => s.trim()).filter((s) => !/credit/i.test(s)).join(' · ');
  const discordChannel = `#${course.code.toLowerCase().replace(/[^a-z0-9]/g, '')}-announcements`;

  const filteredAttendanceStudents = useMemo(() => {
    const students = gradebook?.students || [];
    const term = attendanceSearch.trim().toLowerCase();
    if (!term) return students;
    return students.filter(
      (s) => s.full_name.toLowerCase().includes(term) || s.username.toLowerCase().includes(term) || String(s.student_id).includes(term)
    );
  }, [gradebook?.students, attendanceSearch]);

  const filteredGradebookStudents = useMemo(() => {
    const students = gradebook?.students || [];
    const term = gradebookSearch.trim().toLowerCase();
    if (!term) return students;
    return students.filter(
      (s) => s.full_name.toLowerCase().includes(term) || s.username.toLowerCase().includes(term) || String(s.student_id).includes(term)
    );
  }, [gradebook?.students, gradebookSearch]);

  const filteredPeople = useMemo(() => {
    const term = peopleSearch.trim().toLowerCase();
    if (!term) return enrolledMembers;
    return enrolledMembers.filter(
      (s) => s.name.toLowerCase().includes(term) || s.email.toLowerCase().includes(term) || (s.roll || '').toLowerCase().includes(term)
    );
  }, [enrolledMembers, peopleSearch]);

  if (isLearner && !isEnrolled) {
    return (
      <div className="page">
        <div className="panel" style={{ maxWidth: '560px' }}>
          <Lock size={20} aria-hidden="true" style={{ color: 'var(--muted)', marginBottom: '12px' }} />
          <h1 className="panel-title" style={{ fontSize: '1.6rem' }}>You're not enrolled in {course.code}</h1>
          <p className="muted" style={{ margin: '6px 0 20px' }}>
            Students can only open the courses they have joined. Join {cleanTitle} with its class code to see its stream and classwork.
          </p>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            <button className="btn btn-primary" onClick={() => setIsJoinOpen(true)}>
              <UserPlus size={15} aria-hidden="true" />
              <span>Join with code</span>
            </button>
            <button className="btn btn-secondary" onClick={onBack}>
              <ArrowLeft size={15} aria-hidden="true" />
              <span>Back to my classrooms</span>
            </button>
          </div>
          {isJoinOpen && (
            <Suspense fallback={null}>
              <JoinCourseModal
                isOpen={isJoinOpen}
                onClose={() => setIsJoinOpen(false)}
                onJoined={() => {
                  setIsJoinOpen(false);
                  const updated = facade.getCourseByCode(course.code);
                  if (updated) onCourseUpdated(updated);
                }}
              />
            </Suspense>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="page page-course">
      {/* Back */}
      <button onClick={onBack} className="btn btn-ghost btn-sm course-back-btn">
        <ArrowLeft size={14} aria-hidden="true" />
        <span>{isTeacher ? 'Teaching' : isLearner ? 'My classrooms' : 'All classrooms'}</span>
      </button>

      {/* Course header: compact identity band, then one compact strip split by dividers */}
      <section className="course-header course-header-compact" aria-labelledby="course-title">
        <div className="course-header-band" style={{ backgroundColor: theme.banner }}>
          <div style={{ minWidth: 0 }}>
            <div className="course-header-title-row">
              <span className="course-code-badge" translate="no">{course.code}</span>
              <h1 id="course-title" className="course-header-title">{cleanTitle}</h1>
            </div>
            <p className="course-meta course-header-meta">
              {course.instructor}{sectionLine ? ` · ${sectionLine}` : ''}
            </p>
          </div>

          <div className="page-actions">
            {session?.role === 'teacher' && !isArchived ? (
              <>
                <button
                  onClick={() => void handleCopyCode()}
                  className="btn btn-secondary btn-sm"
                  aria-label={course.cohortCode ? `Copy class code ${course.cohortCode}` : 'Copy class code'}
                >
                  {copiedCode ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                  <span>Class code</span>
                  {course.cohortCode && <span className="course-code-token num" translate="no">{course.cohortCode}</span>}
                </button>
                {classCodeFeedback && (
                  <span className="course-code-status" aria-live="polite" role={!copiedCode ? 'alert' : 'status'}>
                    {classCodeFeedback}
                  </span>
                )}
              </>
            ) : isLearner && isEnrolled ? (
              <>
                <span className="pill"><Check size={12} aria-hidden="true" /> Enrolled · {course.term}</span>
                {!isArchived && (
                  <details className="course-options">
                    <summary className="btn btn-ghost btn-sm btn-icon" aria-label="Course options" title="Course options">
                      <MoreVertical size={18} aria-hidden="true" />
                    </summary>
                    <div className="course-options-menu">
                      <button
                        type="button"
                        onClick={(event) => {
                          event.currentTarget.closest('details')?.removeAttribute('open');
                          void onLeaveCourse(course);
                        }}
                      >
                        <LogOut size={16} aria-hidden="true" />
                        <span>Leave course</span>
                      </button>
                    </div>
                  </details>
                )}
              </>
            ) : isLearner ? (
              <button onClick={() => setIsJoinOpen(true)} className="btn btn-primary btn-sm">
                <UserPlus size={14} aria-hidden="true" />
                <span>Join course</span>
              </button>
            ) : null}
            {isCourseTeacher && course.courseId && (
              <details className="course-options">
                <summary className="btn btn-ghost btn-sm btn-icon" aria-label="Course options" title="Course options">
                  <MoreVertical size={18} aria-hidden="true" />
                </summary>
                <div className="course-options-menu">
                  {isArchived ? (
                    <button
                      type="button"
                      onClick={(event) => {
                        event.currentTarget.closest('details')?.removeAttribute('open');
                        void onUnarchiveCourse(course);
                      }}
                    >
                      <ArchiveRestore size={16} aria-hidden="true" />
                      <span>Restore course</span>
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={(event) => {
                        event.currentTarget.closest('details')?.removeAttribute('open');
                        if (window.confirm(`Archive “${cleanTitle}”? Students will keep access to its materials, but the course will become read-only.`)) {
                          void onArchiveCourse(course);
                        }
                      }}
                    >
                      <Archive size={16} aria-hidden="true" />
                      <span>Archive course</span>
                    </button>
                  )}
                </div>
              </details>
            )}
          </div>
        </div>

        <div className="stat-strip stat-strip-compact">
          <div className="stat">
            <div className="stat-label">Syllabus covered</div>
            <div className="stat-value num">{progressPercent === null ? '–' : <>{Math.round(progressPercent)}<span className="stat-unit">%</span></>}</div>
            <div className="bar bar-sm" style={{ marginTop: '6px', maxWidth: '160px' }} aria-hidden="true">
              <div className="bar-fill" style={{ width: `${progressPercent ?? 0}%` }} />
            </div>
          </div>
          <div className="stat">
            <div className="stat-label">Students enrolled</div>
            <div className="stat-value num">{course.studentsCount}</div>
            <div className="stat-note">{course.term}</div>
          </div>
          <div className="stat">
            <div className="stat-label">{isLearner ? 'Your attendance' : 'Average attendance'}</div>
            <div className="stat-value num">
              {averageAttendance === null || averageAttendance === undefined
                ? '–'
                : <>{averageAttendance.toFixed(1)}<span className="stat-unit">%</span></>}
            </div>
            <div className="stat-note num">Over {gradebook?.classes_held ?? 0} classes held</div>
          </div>
          <div className="stat">
            <div className="stat-label">{isLearner ? 'Attendance status' : `Below ${ATTENDANCE_MINIMUM}% attendance`}</div>
            <div className="stat-value num" style={{ color: belowMinimum.length > 0 ? 'var(--negative)' : undefined }}>
              {gradebook
                ? (isLearner
                  ? gradebook.classes_held === 0
                    ? '–'
                    : belowMinimum.length > 0 ? 'At risk' : 'OK'
                  : belowMinimum.length)
                : '–'}
            </div>
            <div className="stat-note truncate">
              {!gradebook
                ? 'Loading attendance…'
                : gradebook.classes_held === 0
                  ? 'No attendance recorded yet'
                  : belowMinimum.length > 0
                    ? isLearner
                      ? `Below ${ATTENDANCE_MINIMUM}% minimum`
                      : belowMinimum.map((student) => student.full_name).join(', ')
                    : isLearner
                      ? `At or above ${ATTENDANCE_MINIMUM}%`
                      : 'Everyone above minimum'}
            </div>
          </div>
        </div>
      </section>

      {isArchived && (
        <p className="notice" role="status">
          This course is archived and read-only. You can still view its materials and submitted work.
        </p>
      )}

      {/* Course tabs */}
      <div className="tabs tabs-compact" role="tablist" aria-label="Course sections">
        {COURSE_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            aria-selected={activeTab === tab.id}
            aria-controls="course-panel"
            className="tab"
            onClick={() => startTabTransition(() => setActiveTab(tab.id))}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div id="course-panel" role="tabpanel" aria-labelledby={`tab-${activeTab}`}>

 {/* TAB 1: STREAM */}
{activeTab === 'stream' && (
  <div className="stream stream-compact">
    <div className="stack stack-compact">
      {(canManageCourse || (session?.role === 'admin' && !isArchived)) && course.courseId && (
        <CourseEmailDomainSettings courseId={course.courseId} />
      )}

              {isLearner && !isArchived && course.courseId && (
                <Suspense fallback={<div className="panel panel-compact muted" style={{ fontSize: '0.82rem' }}>Loading stream alerts…</div>}>
                  <CourseStreamingToggle courseId={course.courseId} />
                </Suspense>
              )}

            </div>

            <div className="stack stack-compact" style={{ minWidth: 0 }}>
              {(coursePollsError || coursePolls.length > 0) && (
                <section className="panel panel-compact" aria-labelledby="course-polls-title">
                  <div className="rail-head">
                    <h2 id="course-polls-title" className="rail-title">Class polls</h2>
                    {coursePolls.length > 0 && <span className="panel-note num">{coursePolls.length}</span>}
                  </div>
                  {coursePollsError && <p className="notice notice-negative" role="alert">{coursePollsError}</p>}
                  {coursePolls.length > 0 && (
                    <div className="stack" style={{ gap: '10px' }}>
                      {coursePolls.map((poll) => (
                        <PollCard
                          key={poll.poll_id}
                          poll={poll}
                          canVote={isLearner && !isArchived}
                          onUpdated={(updated) => setCoursePolls((current) => current.map((p) => (p.poll_id === updated.poll_id ? updated : p)))}
                        />
                      ))}
                    </div>
                  )}
                </section>
              )}

              {announcementsError && (
                <p className="notice notice-negative" role="alert" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
                  <span>{announcementsError}</span>
                  <button type="button" className="link-button" onClick={() => void loadAnnouncementsPage(0, false, true)}>Retry</button>
                </p>
              )}

              {canPostAnnouncement && (
                <div className="panel panel-compact" style={{ padding: isComposerExpanded ? undefined : '10px 14px' }}>
                  {!isComposerExpanded ? (
                    <button type="button" className="composer-open" onClick={() => setIsComposerExpanded(true)}>
                      {session && (
                        <span className="avatar" style={{ backgroundColor: getPersonTint(session.name) }} aria-hidden="true">
                          {session.avatar}
                        </span>
                      )}
                      <span>Announce something to your class…</span>
                    </button>
                  ) : (
                    <form onSubmit={(e) => void handlePublish(e)} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                      <h2 className="panel-title" style={{ fontSize: '1.25rem' }}>New announcement</h2>

                      <label className="field">
                        <span className="field-label">Title</span>
                        <input
                          className="input"
                          type="text"
                          name="announcement-title"
                          autoComplete="off"
                          value={postTitle}
                          onChange={(e) => setPostTitle(e.target.value)}
                          placeholder="e.g. Lab moved to Room 402…"
                          required
                        />
                      </label>

                      <label className="field">
                        <span className="field-label">Message</span>
                        <textarea
                          className="textarea"
                          name="announcement-body"
                          value={postContent}
                          onChange={(e) => setPostContent(e.target.value)}
                          rows={4}
                          required
                        />
                      </label>

                      <AttachmentPicker
                        files={postFiles}
                        onChange={setPostFiles}
                        onPreview={(file) => setPostPreview({ fileName: file.name, blob: file })}
                        disabled={isPublishing}
                        label="Announcement attachments"
                        inputTestId="announcement"
                      />

                      <label className="check">
                        <input
                          type="checkbox"
                          checked={streamDiscord}
                          onChange={(e) => setStreamDiscord(e.target.checked)}
                        />
                        <span>Also post to <span translate="no">{discordChannel}</span> on Discord and the Messenger group</span>
                      </label>

                      <div className="modal-actions">
                        <button type="button" className="btn btn-ghost" onClick={() => setIsComposerExpanded(false)} disabled={isPublishing}>
                          Cancel
                        </button>
                        <button type="submit" className="btn btn-primary" disabled={isPublishing}>
                          {isPublishing
                            ? pendingAnnouncementId !== null ? 'Uploading…' : 'Posting…'
                            : pendingAnnouncementId !== null ? 'Retry attachment upload' : 'Post announcement'}
                        </button>
                      </div>
                    </form>
                  )}

                  {publishError && (
                    <p className="notice notice-negative" role="alert" style={{ marginTop: '12px' }}>
                      {publishError}
                    </p>
                  )}
                  <div aria-live="polite">
                    {publishFeedback && (
                      <p className="notice notice-positive" style={{ marginTop: '12px' }}>{publishFeedback}</p>
                    )}
                  </div>
                  {postPreview && (
                    <FilePreview
                      fileName={postPreview.fileName}
                      blob={postPreview.blob}
                      onClose={() => setPostPreview(null)}
                    />
                  )}
                </div>
              )}

              {isLoadingAnnouncements && announcements.length === 0 ? (
                <ListRowsSkeleton rows={3} />
              ) : (
                <>
                  {announcements.length === 0 && !announcementsError && (
                    <p className="panel muted">
                      {canPostAnnouncement
                        ? 'No announcements yet. Posts you make here show up for every student in the class.'
                        : 'No announcements yet. Your teacher’s posts will appear here.'}
                    </p>
                  )}
                  {announcements.map((item) => (
                    <AnnouncementCard
                      key={item.id}
                      item={item}
                      comments={commentsByAnnouncement[Number(item.id)] || []}
                      session={session}
                      isCourseTeacher={canManageCourse}
                      canComment={canComment}
                      onAnnouncementUpdated={handleAnnouncementUpdated}
                      onAnnouncementDeleted={handleAnnouncementDeleted}
                      onCommentAdded={handleCommentAdded}
                      onCommentUpdated={handleCommentUpdated}
                      onCommentDeleted={handleCommentDeleted}
                    />
                  ))}
                  {hasMoreAnnouncements && (
                    <div className="pagination-bar" style={{ justifyContent: 'center' }}>
                      <button
                        type="button"
                        className="btn btn-secondary"
                        disabled={isLoadingMoreAnnouncements}
                        onClick={() => void loadAnnouncementsPage(announcements.length, true, false)}
                      >
                        {isLoadingMoreAnnouncements ? 'Loading older announcements…' : 'Load older announcements'}
                      </button>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        )}

        {/* TAB 2: CLASSWORK */}
        {activeTab === 'classwork' && (
          <Suspense fallback={<ListRowsSkeleton rows={4} />}>
            <ClassworkTab
              courseId={course.courseId}
              assignments={upcoming}
              dataError={dataError}
              isLearner={isLearner}
              canManage={isCourseTeacher}
              topics={topics}
              readOnly={isArchived}
              focusAssignmentId={calendarTarget?.event_type === 'ASSIGNMENT' ? calendarTarget.event_id : undefined}
              focusQuizId={calendarTarget?.event_type === 'QUIZ' ? calendarTarget.event_id : undefined}
              onRefresh={refreshAssignments}
              onMaterialsChanged={refreshStreamForMaterials}
            />
          </Suspense>
        )}

        {/* TAB 3: SYLLABUS COVERAGE */}
        {activeTab === 'syllabus' && (
          <div className="stack stack-compact">
            <Suspense fallback={<ListRowsSkeleton rows={2} />}>
              <CourseAIStudioTab
                course={course}
                session={session}
                isTeacher={canManageCourse}
                topics={topics}
                onViolation={setViolation}
                onDraftsChanged={() => setLectureDraftsRefreshKey((key) => key + 1)}
              />
            </Suspense>
            {canManageCourse && (
              <SavedLectureDraftsPanel
                courseId={course.courseId}
                refreshKey={lectureDraftsRefreshKey}
              />
            )}
            <section className="panel panel-compact" aria-labelledby="topics-title">
              <div className="panel-head" style={{ alignItems: 'center', marginBottom: '12px' }}>
                <div>
                  <h2 id="topics-title" className="section-title-compact">Syllabus topics</h2>
                  <p className="panel-note num">
                    {totalTopicsCount === 0
                      ? 'No topics added yet'
                      : `${completedTopicsCount} of ${totalTopicsCount} covered · ${completedWeightage}% of ${totalWeightage}% weighted${isCourseTeacher ? ' · Click a topic to mark covered' : ''}`}
                  </p>
                </div>
                <div className="page-actions">
                  {progressPercent !== null && (
                    <span className="pill pill-data num">{Math.round(progressPercent)}% covered</span>
                  )}
                  {canManageCourse && (
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => setIsAddTopicOpen(true)}
                    >
                      <Plus size={15} aria-hidden="true" />
                      <span>Add topic</span>
                    </button>
                  )}
                </div>
              </div>

              {totalTopicsCount > 0 && (
                <div className="bar bar-sm" aria-hidden="true" style={{ marginBottom: '12px' }}>
                  <div
                    className="bar-fill"
                    style={{ width: `${progressPercent ?? 0}%` }}
                  />
                </div>
              )}

              {syllabusError && (
                <p className="notice notice-negative" role="alert" style={{ marginBottom: '12px' }}>
                  {syllabusError}
                </p>
              )}

              {topics.length === 0 ? (
                <p className="rail-empty">This course has no syllabus topics yet.</p>
              ) : (
                <ul className="rows rows-compact">
                  {topics.map((topic) => (
                    <li key={topic.topic_id} className="row">
                      <div className="row-main">
                        <span className="row-title">{topic.topic_name}</span>
                        <span className="row-meta">
                          {topic.description ? `${topic.description} · ` : ''}{topic.weightage_pct}% weight
                        </span>
                      </div>
                      <div className="row-end">
                        <span className="row-meta" style={{ marginTop: 0, color: topic.is_completed ? 'var(--text)' : undefined }}>
                          {topic.is_completed ? 'Covered' : 'Not yet covered'}
                        </span>
                        {canManageCourse ? (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm btn-icon"
                            onClick={() => void handleToggleTopic(topic)}
                            disabled={togglingTopicId === topic.topic_id}
                            aria-pressed={topic.is_completed}
                            aria-label={`Mark "${topic.topic_name}" as ${topic.is_completed ? 'not covered' : 'covered'}`}
                            style={{ color: topic.is_completed ? 'var(--data)' : 'var(--muted)' }}
                          >
                            {topic.is_completed ? <CheckCircle2 size={18} aria-hidden="true" /> : <Circle size={18} aria-hidden="true" />}
                          </button>
                        ) : (
                          <span style={{ display: 'inline-flex', color: topic.is_completed ? 'var(--data)' : 'var(--control)' }} aria-hidden="true">
                            {topic.is_completed ? <CheckCircle2 size={18} /> : <Circle size={18} />}
                          </span>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}

        {/* TAB 4: ATTENDANCE */}
        {activeTab === 'attendance' && (
          <div className="stack">
            {(() => {
              const attDist = activeDistribution.find((d) => d.name.toLowerCase() === 'attendance');
              const chronologicalSessions = [...(gradebook?.sessions || [])].sort((a, b) =>
                a.session_date.localeCompare(b.session_date)
              );
              const selectedClassIndex = chronologicalSessions.findIndex(
                (item) => item.session_date === attendanceDate
              );
              const selectedSession = selectedClassIndex >= 0 ? chronologicalSessions[selectedClassIndex] : undefined;
              const todayDate = new Date().toISOString().slice(0, 10);
              const isTodayRecorded = chronologicalSessions.some((item) => item.session_date === todayDate);
              const selectedClassNumber = selectedClassIndex >= 0
                ? selectedClassIndex + 1
                : chronologicalSessions.length + 1;
              const classesHeld = gradebook?.classes_held ?? 0;

              const totalPages = Math.max(1, Math.ceil(filteredAttendanceStudents.length / STUDENTS_PAGE_SIZE));
              const safePage = Math.min(attendancePage, totalPages - 1);
              const pagedStudents = filteredAttendanceStudents.slice(
                safePage * STUDENTS_PAGE_SIZE,
                (safePage + 1) * STUDENTS_PAGE_SIZE
              );

              return (
                <>
                  <div className="page-head page-head-compact" style={{ marginBottom: 0 }}>
                    <div>
                      <h2 className="section-title-compact">Daily attendance</h2>
                      <p className="page-sub">
                        {!gradebook || classesHeld === 0
                          ? 'No attendance has been recorded yet.'
                          : isLearner
                            ? belowMinimum.length > 0
                              ? `Your attendance is below the ${ATTENDANCE_MINIMUM}% minimum.`
                              : `Your attendance is at or above the ${ATTENDANCE_MINIMUM}% minimum.`
                            : belowMinimum.length === 0
                              ? `Everyone is above the ${ATTENDANCE_MINIMUM}% attendance minimum.`
                              : `${belowMinimum.map((student) => `${student.full_name} (${pct1(student.attendance_percent)})`).join(', ')} ${belowMinimum.length === 1 ? 'is' : 'are'} below the ${ATTENDANCE_MINIMUM}% attendance minimum.`}
                      </p>
                    </div>
                    <div className="page-actions">
                      {(chronologicalSessions.length > 0 || canEditCourseGrades) && (
                        <select
                          className="select num"
                          value={attendanceDate}
                          onChange={(event) => {
                            setAttendanceDate(event.target.value);
                            setAttendanceFeedback(null);
                          }}
                          aria-label="Select class number"
                          style={{ width: 'auto', minHeight: '32px', height: '32px', padding: '0 10px' }}
                        >
                          {chronologicalSessions.map((sess, idx) => (
                            <option key={sess.session_id} value={sess.session_date}>
                              Class {idx + 1}
                            </option>
                          ))}
                          {canEditCourseGrades && selectedClassIndex === -1 && (
                            <option value={attendanceDate}>
                              Class {chronologicalSessions.length + 1} (new)
                            </option>
                          )}
                          {canEditCourseGrades && selectedClassIndex >= 0 && !isTodayRecorded && (
                            <option value={todayDate}>
                              Class {chronologicalSessions.length + 1} (new)
                            </option>
                          )}
                        </select>
                      )}
                      {canEditCourseGrades ? (
                        <>
                          <input
                            className="input num"
                            type="date"
                            value={attendanceDate}
                            onChange={(event) => {
                              setAttendanceDate(event.target.value);
                              setAttendanceFeedback(null);
                            }}
                            aria-label="Attendance session date"
                            style={{ width: 'auto', minHeight: '32px', height: '32px', padding: '0 10px' }}
                          />
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={!gradebook || gradebook.students.length === 0}
                            onClick={() => {
                              if (!gradebook) return;
                              setAttendanceStatuses(
                                Object.fromEntries(gradebook.students.map((s) => [s.student_id, 'PRESENT']))
                              );
                            }}
                          >
                            Mark all present
                          </button>
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => void handleSaveAttendance()}
                            disabled={isSavingAttendance || !gradebook || gradebook.students.length === 0}
                          >
                            {isSavingAttendance ? 'Saving…' : 'Save attendance'}
                          </button>
                        </>
                      ) : chronologicalSessions.length > 0 ? (
                        <input
                          className="input num"
                          type="date"
                          value={attendanceDate}
                          readOnly
                          disabled
                          aria-label="Selected class date"
                          style={{ width: 'auto', minHeight: '32px', height: '32px', padding: '0 10px' }}
                        />
                      ) : null}
                    </div>
                  </div>

                  {dataError && <p className="notice notice-negative" role="alert">{dataError}</p>}
                  {attendanceFeedback && <p className="notice" role="status" aria-live="polite">{attendanceFeedback}</p>}

                  {(gradebook?.students.length ?? 0) > STUDENTS_PAGE_SIZE && (
                    <div className="toolbar">
                      <label className="search-field" style={{ maxWidth: '300px' }}>
                        <Search size={15} aria-hidden="true" className="search-icon" />
                        <input
                          className="input"
                          type="search"
                          name="attendance-search"
                          autoComplete="off"
                          value={attendanceSearch}
                          onChange={(e) => {
                            setAttendanceSearch(e.target.value);
                            setAttendancePage(0);
                          }}
                          placeholder="Filter students…"
                          aria-label="Filter students in attendance"
                        />
                      </label>
                      <span className="panel-note num">
                        Showing {pagedStudents.length} of {filteredAttendanceStudents.length}
                      </span>
                    </div>
                  )}

                  <div className="panel panel-compact" style={{ paddingTop: '8px', paddingBottom: '8px' }}>
                    <div className="table-wrap">
                      <table className="table table-compact" style={{ minWidth: '640px' }}>
                        <thead>
                          <tr>
                            <th style={{ width: '48px' }}>Roll</th>
                            <th>Student</th>
                            <th className="num">Attended</th>
                            <th className="num">
                              Overall{' '}
                              <span className="muted" style={{ fontWeight: 400 }}>
                                (min {ATTENDANCE_MINIMUM}%{attDist ? ` · /${attDist.total_marks}m` : ''})
                              </span>
                            </th>
                            <th className="num">
                              Class {selectedClassNumber}{' '}
                              <span className="muted num" style={{ fontWeight: 400 }}>
                                ({attendanceDate})
                              </span>
                            </th>
                            <th>Status</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pagedStudents.map((student) => {
                            const attendancePercent = student.attendance_percent;
                            const isShort = attendancePercent !== null && attendancePercent < ATTENDANCE_MINIMUM;
                            const compAtt = attDist && classesHeld > 0 && attendancePercent !== null
                              ? Math.round(((attendancePercent / 100) * attDist.total_marks) * 10) / 10
                              : 0;
                            const recordedForDate = selectedSession?.records.find(
                              (r) => r.student_id === student.student_id
                            )?.status;

                            return (
                              <tr key={student.student_id}>
                                <td className="muted num">{student.student_id}</td>
                                <td>
                                  <span style={{ fontWeight: 500 }}>{student.full_name}</span>
                                  <span className="cell-sub">{student.username}</span>
                                </td>
                                <td className="num">
                                  <span>{student.attended} / {classesHeld}</span>
                                  {attDist && (
                                    <span className="cell-sub">{compAtt} / {attDist.total_marks} m</span>
                                  )}
                                </td>
                                <td className="num">
                                  <div className="attend" title={`${student.attended} of ${classesHeld} classes`}>
                                    <span className="attend-track" aria-hidden="true">
                                      <span className={`attend-fill${isShort ? ' is-short' : ''}`} style={{ width: `${attendancePercent ?? 0}%` }} />
                                      <span className="attend-min" style={{ left: `${ATTENDANCE_MINIMUM}%` }} />
                                    </span>
                                    <span className="attend-value" style={{ color: isShort ? 'var(--negative)' : undefined }}>
                                      {attendancePercent === null ? '–' : pct1(attendancePercent)}
                                    </span>
                                  </div>
                                </td>
                                <td className="num">
                                  {canEditCourseGrades ? (
                                    <div className="segmented" role="group" aria-label={`Attendance for ${student.full_name} on ${attendanceDate}`}>
                                      <button
                                        type="button"
                                        aria-pressed={(attendanceStatuses[student.student_id] || 'ABSENT') === 'PRESENT'}
                                        onClick={() => setAttendanceStatuses((current) => ({
                                          ...current,
                                          [student.student_id]: 'PRESENT',
                                        }))}
                                      >
                                        Present
                                      </button>
                                      <button
                                        type="button"
                                        aria-pressed={(attendanceStatuses[student.student_id] || 'ABSENT') === 'ABSENT'}
                                        onClick={() => setAttendanceStatuses((current) => ({
                                          ...current,
                                          [student.student_id]: 'ABSENT',
                                        }))}
                                      >
                                        Absent
                                      </button>
                                    </div>
                                  ) : recordedForDate === 'PRESENT' ? (
                                    <span className="status-chip chip-verified">Present</span>
                                  ) : recordedForDate === 'ABSENT' ? (
                                    <span className="status-chip chip-unverified">Absent</span>
                                  ) : (
                                    <span className="muted">Not recorded</span>
                                  )}
                                </td>
                                <td>
                                  {attendancePercent !== null && attendancePercent >= ATTENDANCE_MINIMUM ? (
                                    <span className="status-chip chip-verified">Requirement met</span>
                                  ) : isShort ? (
                                    <span className="status-chip chip-unverified">Attendance risk</span>
                                  ) : (
                                    <span className="muted">No sessions yet</span>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                          {filteredAttendanceStudents.length === 0 && (
                            <tr><td colSpan={6} className="muted">{gradebook ? 'No matching students.' : 'Loading attendance…'}</td></tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {totalPages > 1 && (
                    <div className="pagination-bar">
                      <span className="panel-note num">Page {safePage + 1} of {totalPages}</span>
                      <div style={{ display: 'flex', gap: '8px' }}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={safePage === 0}
                          onClick={() => setAttendancePage((p) => Math.max(0, p - 1))}
                        >
                          Previous
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={safePage >= totalPages - 1}
                          onClick={() => setAttendancePage((p) => Math.min(totalPages - 1, p + 1))}
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  )}
                </>
              );
            })()}
          </div>
        )}

        {/* TAB 5: GRADEBOOK */}
        {activeTab === 'grades' && (
          <div className="stack stack-compact">
            <div className="page-head page-head-compact" style={{ marginBottom: 0 }}>
              <div>
                <h2 className="section-title-compact">Gradebook</h2>
                <p className="page-sub">Course assessment marks and grading breakdown</p>
              </div>
              <div className="page-actions">
                <button className="btn btn-secondary btn-sm" onClick={() => setShowAIInsights(!showAIInsights)} aria-expanded={showAIInsights}>
                  {showAIInsights ? 'Hide AI summary' : 'AI summary'}
                </button>
                {canEditCourseGrades && (
                  <>
                    <button
                      className="btn btn-secondary btn-sm"
                      onClick={() => setIsDistributionModalOpen(true)}
                      title="Configure marks distribution for this course"
                      style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                    >
                      <Sliders size={14} aria-hidden="true" />
                      Distribution
                    </button>
                    {canManageCourse && (
                      <button className="btn btn-secondary btn-sm" onClick={() => setIsWeightsModalOpen(true)}>
                        Assignment weights
                      </button>
                    )}
                    {canManageCourse && (
                      <button
                        className="btn btn-secondary btn-sm"
                        onClick={() => setIsEmailResultsOpen(true)}
                        disabled={!gradebook}
                      >
                        Email results
                      </button>
                    )}
                    <button
                      className="btn btn-primary btn-sm"
                      onClick={() => void handleSaveGradebook()}
                      disabled={isSavingGradebook || !gradebook}
                    >
                      {isSavingGradebook ? 'Saving…' : 'Save marks'}
                    </button>
                  </>
                )}
              </div>
            </div>
            {dataError && <p className="notice notice-negative" role="alert">{dataError}</p>}
            {gradebookFeedback && <p className="notice" role="status" aria-live="polite">{gradebookFeedback}</p>}

            {showAIInsights && (
              <section className="panel" aria-labelledby="ai-summary-title">
                <h3 id="ai-summary-title" className="panel-title" style={{ fontSize: '1.2rem', marginBottom: '6px' }}>AI summary</h3>
                <p style={{ maxWidth: '72ch' }}>
                  {isLearner ? 'Your marks average ' : 'The class averages '}
                  <span className="num">{averageTotal?.toFixed(1) ?? '–'}</span> of 100 so far, and {isLearner ? 'your attendance is ' : 'attendance averages '}
                  <span className="num">{averageAttendance === null || averageAttendance === undefined ? '–' : pct1(averageAttendance)}</span> over {gradebook?.classes_held ?? 0} classes.
                  {belowMinimum.length > 0 && (
                    <> {isLearner ? 'Your attendance is' : belowMinimum.map((student) => student.full_name).join(', ')} {isLearner ? '' : belowMinimum.length === 1 ? 'is' : 'are'} below the {ATTENDANCE_MINIMUM}% minimum.</>
                  )}
                </p>
              </section>
            )}

            {(gradebook?.students.length ?? 0) > STUDENTS_PAGE_SIZE && (
              <div className="toolbar">
                <label className="search-field" style={{ maxWidth: '300px' }}>
                  <Search size={15} aria-hidden="true" className="search-icon" />
                  <input
                    className="input"
                    type="search"
                    name="gradebook-search"
                    autoComplete="off"
                    value={gradebookSearch}
                    onChange={(e) => {
                      setGradebookSearch(e.target.value);
                      setGradebookPage(0);
                    }}
                    placeholder="Filter students…"
                    aria-label="Filter students in gradebook"
                  />
                </label>
                <span className="panel-note num">
                  {filteredGradebookStudents.length} students
                </span>
              </div>
            )}

            {(() => {
              const attDist = activeDistribution.find((d) => d.name.toLowerCase() === 'attendance');
              const nonAttDistribution = activeDistribution.filter((d) => d.name.toLowerCase() !== 'attendance');
              const distributionSum = activeDistribution.reduce((acc, item) => acc + item.total_marks, 0);
              const totalPages = Math.max(1, Math.ceil(filteredGradebookStudents.length / STUDENTS_PAGE_SIZE));
              const safePage = Math.min(gradebookPage, totalPages - 1);
              const pagedStudents = filteredGradebookStudents.slice(
                safePage * STUDENTS_PAGE_SIZE,
                (safePage + 1) * STUDENTS_PAGE_SIZE
              );

              return (
                <>
                  <div className="panel panel-compact" style={{ paddingTop: '8px', paddingBottom: '8px' }}>
                    <div className="table-wrap">
                      <table className="table table-compact table-gradebook" style={{ minWidth: '660px' }}>
                        <thead>
                          <tr>
                            <th style={{ width: '48px' }}>Roll</th>
                            <th style={{ minWidth: '170px' }}>Student</th>
                            {attDist && (
                              <th className="num">
                                {attDist.name}{' '}
                                <span className="muted" style={{ fontWeight: 400 }}>/{attDist.total_marks}</span>
                              </th>
                            )}
                            {nonAttDistribution.map((item) => (
                              <th className="num" key={item.name}>
                                {item.name}{' '}
                                <span className="muted" style={{ fontWeight: 400 }}>/{item.total_marks}</span>
                              </th>
                            ))}
                            <th className="num">Total /{distributionSum}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {pagedStudents.map((student) => {
                            const attendancePercent = student.attendance_percent;
                            const compAtt = attDist && (gradebook?.classes_held ?? 0) > 0 && attendancePercent !== null
                              ? Math.round(((attendancePercent / 100) * attDist.total_marks) * 10) / 10
                              : 0;

                            let rowTotal = compAtt;
                            nonAttDistribution.forEach((dist) => {
                              const draft = markDrafts[`${student.student_id}:${dist.name}`];
                              const mark = getStudentMark(student.marks, dist.name);
                              if (draft !== undefined && draft.trim() !== '') {
                                rowTotal += Number(draft) || 0;
                              } else if (mark) {
                                rowTotal += Number(mark.marks_obtained) || 0;
                              }
                            });

                            return (
                              <tr key={student.student_id}>
                                <td className="muted num">{student.student_id}</td>
                                <td>
                                  <span style={{ fontWeight: 500 }}>{student.full_name}</span>
                                  <span className="cell-sub">{student.username}</span>
                                </td>
                                {attDist && (
                                  <td className="num">
                                    <span className="num">{compAtt}</span>
                                    <span className="cell-sub">
                                      {attendancePercent === null ? '0 classes' : `${pct1(attendancePercent)} attendance`}
                                    </span>
                                  </td>
                                )}
                                {nonAttDistribution.map((item) => {
                                  const mark = getStudentMark(student.marks, item.name);
                                  const rawVal = getMarkValue(student.student_id, item.name, mark);

                                  return (
                                    <td className="num" key={item.name}>
                                      {canEditCourseGrades ? (
                                        <div className="grade-cell-input">
                                          <input
                                            className="input grade-input num"
                                            type="number"
                                            step="any"
                                            value={rawVal}
                                            onChange={(event) => setMarkDrafts((current) => ({
                                              ...current,
                                              [`${student.student_id}:${item.name}`]: event.target.value,
                                            }))}
                                            aria-label={`${item.name} marks for ${student.full_name}`}
                                            title={`Out of ${item.total_marks}`}
                                          />
                                        </div>
                                      ) : mark ? `${mark.marks_obtained}/${item.total_marks}` : '–'}
                                    </td>
                                  );
                                })}
                                <td className="num" style={{ fontWeight: 600 }}>{rowTotal.toFixed(1)}</td>
                              </tr>
                            );
                          })}
                          {filteredGradebookStudents.length === 0 && (
                            <tr>
                              <td colSpan={3 + (attDist ? 1 : 0) + nonAttDistribution.length} className="muted">
                                {gradebook ? 'No matching students.' : 'Loading gradebook…'}
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </div>

                  {totalPages > 1 && (
                    <div className="pagination-bar">
                      <span className="panel-note num">Page {safePage + 1} of {totalPages}</span>
                      <div style={{ display: 'flex', gap: '8px' }}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={safePage === 0}
                          onClick={() => setGradebookPage((p) => Math.max(0, p - 1))}
                        >
                          Previous
                        </button>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={safePage >= totalPages - 1}
                          onClick={() => setGradebookPage((p) => Math.min(totalPages - 1, p + 1))}
                        >
                          Next
                        </button>
                      </div>
                    </div>
                  )}
                </>
              );
            })()}
          </div>
        )}

        {/* TAB 6: PEOPLE (LAZY-LOADED ROSTER) */}
        {activeTab === 'people' && (
          <div className="people-layout">
            <section className="panel panel-compact" aria-labelledby="teachers-title">
              <div className="rail-head">
                <h2 id="teachers-title" className="rail-title">Teacher</h2>
              </div>
              <ul className="rows rows-compact">
                <li className="row">
                  <div className="post-author">
                    <span className="avatar" style={{ backgroundColor: getPersonTint(course.instructor) }} aria-hidden="true">
                      {getInitials(course.instructor)}
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <span className="row-title truncate">{course.instructor}</span>
                      <span className="row-meta">Course teacher</span>
                    </div>
                  </div>
                  <button className="btn btn-secondary btn-sm" onClick={() => alert(`Contacting ${course.instructor}`)}>
                    Message
                  </button>
                </li>
              </ul>
            </section>

            <section className="panel panel-compact" aria-labelledby="students-title">
              <div className="rail-head">
                <h2 id="students-title" className="rail-title">Students</h2>
                <span className="panel-note num">
                  {isLoadingMembers
                    ? 'Loading roster…'
                    : enrolledMembers.length < course.studentsCount
                      ? `Showing ${enrolledMembers.length} of ${course.studentsCount} enrolled`
                      : `${Math.max(course.studentsCount, enrolledMembers.length)} enrolled`}
                </span>
              </div>
              {canManageCourse && (
                <p className="panel-note" style={{ margin: '0 0 10px' }}>
                  Appoint one enrolled student as this course’s CR. The appointment applies only here.
                </p>
              )}

              {membersError && <p className="notice notice-negative" role="alert" style={{ marginBottom: '12px' }}>{membersError}</p>}
              {crAssignmentFeedback && <p className="notice" role="status" style={{ marginBottom: '12px' }}>{crAssignmentFeedback}</p>}

              {enrolledMembers.length > 10 && (
                <div style={{ margin: '8px 0 12px', maxWidth: '300px' }}>
                  <label className="search-field">
                    <Search size={15} aria-hidden="true" className="search-icon" />
                    <input
                      className="input"
                      type="search"
                      name="people-search"
                      autoComplete="off"
                      value={peopleSearch}
                      onChange={(e) => {
                        setPeopleSearch(e.target.value);
                        setPeopleVisibleCount(STUDENTS_PAGE_SIZE);
                      }}
                      placeholder="Search classmates…"
                      aria-label="Search enrolled students"
                    />
                  </label>
                </div>
              )}

              {isLoadingMembers && enrolledMembers.length === 0 ? (
                <div style={{ paddingTop: '8px' }}>
                  <ListRowsSkeleton rows={4} />
                </div>
              ) : filteredPeople.length > 0 ? (
                <>
                  <ul className="rows rows-compact">
                    {filteredPeople.slice(0, peopleVisibleCount).map((stud) => {
                      const isCurrentUser = session?.email.toLowerCase() === stud.email.toLowerCase();
                      const isCR = Boolean(stud.isCourseCr);
                      return (
                        <li key={stud.email} className="row">
                          <div className="post-author">
                            <span className="avatar" style={{ backgroundColor: getPersonTint(stud.name) }} aria-hidden="true">
                              {stud.avatar || getInitials(stud.name)}
                            </span>
                            <div style={{ minWidth: 0 }}>
                              <span className="row-title" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                                {stud.name}
                                {isCR && <span className="pill">CR</span>}
                                {isCurrentUser && <span className="pill">You</span>}
                              </span>
                              <span className="row-meta">{stud.roll || '–'} · {stud.email}</span>
                            </div>
                          </div>

                          {canManageCourse && (
                            <button
                              type="button"
                              className={isCR ? 'btn btn-secondary btn-sm' : 'btn btn-secondary btn-sm'}
                              disabled={crUpdateStudentId !== null}
                              onClick={() => void handleCourseRepresentativeChange(isCR ? null : Number(stud.id))}
                            >
                              {crUpdateStudentId === Number(stud.id) || crUpdateStudentId === -1
                                ? 'Saving…'
                                : isCR ? 'Remove CR' : 'Appoint CR'}
                            </button>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                  {filteredPeople.length > peopleVisibleCount && (
                    <div className="pagination-bar" style={{ justifyContent: 'center', marginTop: '12px' }}>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => setPeopleVisibleCount((c) => c + STUDENTS_PAGE_SIZE)}
                      >
                        Show more students ({filteredPeople.length - peopleVisibleCount} remaining)
                      </button>
                    </div>
                  )}
                </>
              ) : (
                <p className="rail-empty">
                  {peopleSearch ? 'No students match your search.' : 'No students have joined yet. Share the class code to let them in.'}
                </p>
              )}
            </section>
          </div>
        )}

      </div>

      {isJoinOpen && (
        <Suspense fallback={null}>
          <JoinCourseModal
            isOpen={isJoinOpen}
            initialCode={course.cohortCode}
            onClose={() => setIsJoinOpen(false)}
            onJoined={(joinedCourse) => {
              onCourseUpdated(joinedCourse);
            }}
          />
        </Suspense>
      )}

      {isDistributionModalOpen && canEditCourseGrades && course.courseId && (
        <Suspense fallback={null}>
          <MarksDistributionModal
            isOpen={isDistributionModalOpen}
            onClose={() => setIsDistributionModalOpen(false)}
            courseId={course.courseId}
            initialDistribution={activeDistribution}
            onSaved={(newDist) => {
              setActiveDistribution(newDist);
              setGradebookFeedback('Marks distribution updated successfully.');
              // Assignment marks follow the category's new name and total.
              void refreshGradebook(true);
            }}
          />
        </Suspense>
      )}

      {isEmailResultsOpen && canManageCourse && course.courseId && gradebook && (
        <Suspense fallback={null}>
          <EmailResultsModal
            courseId={course.courseId}
            studentCount={gradebook.students.length}
            distribution={activeDistribution}
            hasUnsavedMarks={Object.keys(markDrafts).length > 0}
            onClose={() => setIsEmailResultsOpen(false)}
            onSent={setGradebookFeedback}
          />
        </Suspense>
      )}

      {isWeightsModalOpen && canManageCourse && course.courseId && (
        <Suspense fallback={null}>
          <AssignmentWeightsModal
            courseId={course.courseId}
            assignments={upcoming}
            distribution={activeDistribution}
            onClose={() => setIsWeightsModalOpen(false)}
            onSaved={() => {
              setGradebookFeedback('Assignment weights saved.');
              void refreshAssignments();
              void refreshGradebook(true);
            }}
          />
        </Suspense>
      )}

      {/* Add Syllabus Topic Modal (for course owner teacher) */}
      {isAddTopicOpen && canManageCourse && course.courseId && (
        <Suspense fallback={null}>
          <AddTopicModal
            courseId={course.courseId}
            isOpen={isAddTopicOpen}
            onClose={() => setIsAddTopicOpen(false)}
            onCreated={handleTopicCreated}
          />
        </Suspense>
      )}
    </div>
  );
};
