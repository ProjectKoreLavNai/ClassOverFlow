import React, { useEffect, useState } from 'react';
import {
  ArrowLeft, Copy, Check, ExternalLink,
  CheckCircle2, Circle,
  Send, UserPlus, Lock, Pencil, Trash2,
  Sliders
} from 'lucide-react';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
import { CourseStreamingToggle } from './CourseStreamingToggle';
import { ClassroomAcademicFacade } from '../../patterns/facade/ClassroomAcademicFacade';
import type { CourseAnnouncement } from '../../patterns/facade/ClassroomAcademicFacade';
import { JoinCourseModal } from './JoinCourseModal';
import {
  MarksDistributionModal,
  type MarksDistributionItem,
  getStoredMarksDistribution,
  storeMarksDistribution,
  DEFAULT_MARKS_DISTRIBUTION,
} from './MarksDistributionModal';
import { useAuth } from '../../context/AuthContext';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import { getCourseTheme, getInitials, getPersonTint } from '../../utils/courseTheme';
import api, {
  ApiError,
  type BackendAnnouncement,
  type BackendAssignment,
  type BackendAssignmentFile,
  type BackendComment,
  type BackendGradebook,
  type BackendMark,
  type BackendSubmission,
} from '../../services/api';

interface Props {
  course: CourseBlueprint;
  onBack: () => void;
  onCourseUpdated: (course: CourseBlueprint) => void;
}

type CourseTab = 'stream' | 'classwork' | 'syllabus' | 'attendance' | 'grades' | 'people' | 'aistudio';

const COURSE_TABS: Array<{ id: CourseTab; label: string }> = [
  { id: 'stream', label: 'Stream' },
  { id: 'classwork', label: 'Classwork' },
  { id: 'syllabus', label: 'Syllabus' },
  { id: 'attendance', label: 'Attendance' },
  { id: 'grades', label: 'Gradebook' },
  { id: 'people', label: 'People' },
  { id: 'aistudio', label: 'AI studio' },
];

const ATTENDANCE_MINIMUM = 75;
const pct1 = (value: number) => `${value.toFixed(1)}%`;
const toDateTimeLocal = (value: string | null) => {
  if (!value) return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

export const CourseDetailView: React.FC<Props> = ({ course, onBack, onCourseUpdated }) => {
  const { session, setViolation } = useAuth();
  const facade = ClassroomAcademicFacade.getInstance();
  const isTeacher = session?.role === 'teacher';
  const theme = getCourseTheme(course);

  // Course workspace tabs: STREAM, CLASSWORK, SYLLABUS COVERAGE, GRADEBOOK, PEOPLE, AI STUDIO
  const [activeTab, setActiveTab] = useState<CourseTab>('stream');
  const [assignmentClock, setAssignmentClock] = useState(Date.now());

  // Announcements
  const [announcements, setAnnouncements] = useState<CourseAnnouncement[]>([]);
  const [commentsByAnnouncement, setCommentsByAnnouncement] = useState<Record<number, BackendComment[]>>({});
  const [commentsError, setCommentsError] = useState<string | null>(null);
  const [commentDrafts, setCommentDrafts] = useState<Record<number, string>>({});
  const [commentFeedback, setCommentFeedback] = useState<Record<number, string>>({});
  const [editingCommentId, setEditingCommentId] = useState<number | null>(null);
  const [editingCommentText, setEditingCommentText] = useState('');
  const [commentActionError, setCommentActionError] = useState<Record<number, string>>({});
  const [deletingCommentId, setDeletingCommentId] = useState<number | null>(null);
  const [submittingCommentFor, setSubmittingCommentFor] = useState<number | null>(null);
  const [upcoming, setUpcoming] = useState<BackendAssignment[]>([]);
  const [gradebook, setGradebook] = useState<BackendGradebook | null>(null);
  const [dataError, setDataError] = useState<string | null>(null);
  const [attendanceDate, setAttendanceDate] = useState(new Date().toISOString().slice(0, 10));
  const [attendanceStatuses, setAttendanceStatuses] = useState<Record<number, 'PRESENT' | 'ABSENT'>>({});
  const [isSavingAttendance, setIsSavingAttendance] = useState(false);
  const [attendanceFeedback, setAttendanceFeedback] = useState<string | null>(null);
  const [markDrafts, setMarkDrafts] = useState<Record<string, string>>({});
  const [isSavingGradebook, setIsSavingGradebook] = useState(false);
  const [gradebookFeedback, setGradebookFeedback] = useState<string | null>(null);
  const [isDistributionModalOpen, setIsDistributionModalOpen] = useState(false);
  const [activeDistribution, setActiveDistribution] = useState<MarksDistributionItem[]>(() =>
    course.courseId ? getStoredMarksDistribution(course.courseId) : DEFAULT_MARKS_DISTRIBUTION
  );

  // Composer state
  const [isComposerExpanded, setIsComposerExpanded] = useState(false);
  const [postTitle, setPostTitle] = useState('');
  const [postContent, setPostContent] = useState('');
  const [streamDiscord, setStreamDiscord] = useState(true);
  const [publishFeedback, setPublishFeedback] = useState<string | null>(null);
  const [editingAnnouncementId, setEditingAnnouncementId] = useState<number | null>(null);
  const [editingAnnouncementTitle, setEditingAnnouncementTitle] = useState('');
  const [editingAnnouncementContent, setEditingAnnouncementContent] = useState('');
  const [announcementActionError, setAnnouncementActionError] = useState<string | null>(null);
  const [announcementActionInProgress, setAnnouncementActionInProgress] = useState(false);

  const [assignmentTitle, setAssignmentTitle] = useState('');
  const [assignmentDescription, setAssignmentDescription] = useState('');
  const [assignmentDeadline, setAssignmentDeadline] = useState('');
  const [assignmentTotalMarks, setAssignmentTotalMarks] = useState('100');
  const [editingAssignmentId, setEditingAssignmentId] = useState<number | null>(null);
  const [editAssignmentTitle, setEditAssignmentTitle] = useState('');
  const [editAssignmentDescription, setEditAssignmentDescription] = useState('');
  const [editAssignmentDeadline, setEditAssignmentDeadline] = useState('');
  const [editAssignmentTotalMarks, setEditAssignmentTotalMarks] = useState('');
  const [editAssignmentStatus, setEditAssignmentStatus] = useState<
    'DRAFT' | 'PUBLISHED' | 'CLOSED' | 'ARCHIVED'
  >('PUBLISHED');
  const [assignmentFeedback, setAssignmentFeedback] = useState<string | null>(null);
  const [assignmentBusyId, setAssignmentBusyId] = useState<number | null>(null);
  const [assignmentSubmissions, setAssignmentSubmissions] = useState<Record<number, BackendSubmission[]>>({});
  const [gradeMarks, setGradeMarks] = useState<Record<number, string>>({});
  const [gradeFeedback, setGradeFeedback] = useState<Record<number, string>>({});
  const [legacyOverrideChecks, setLegacyOverrideChecks] = useState<Record<number, boolean>>({});
  const [legacyOverrideReasons, setLegacyOverrideReasons] = useState<Record<number, string>>({});

  // Class code state
  const [copiedCode, setCopiedCode] = useState(false);
  const [classCodeFeedback, setClassCodeFeedback] = useState<string | null>(null);
  const [isJoinOpen, setIsJoinOpen] = useState(false);

  const isLearner = session?.role === 'student' || session?.role === 'cr';
  const isEnrolled = isLearner
    ? Boolean(course.courseId)
    : session ? facade.isStudentEnrolled(course.code, session.email) : false;
  const isCourseTeacher = Boolean(
    session?.role === 'teacher' && facade.isTeacherCreator(course, session)
  );
  const canManageAssignments = isCourseTeacher;
  // Access-control matrix: only the course's assigned teacher creates, edits or deletes
  // official announcements. Enrolled students and CRs read and comment; admins read only.
  const canPostAnnouncement = isCourseTeacher;
  const canComment = Boolean(
    session
    && (isLearner ? isEnrolled : isCourseTeacher)
  );
  const isAssignmentAcceptingSubmissions = (assignment: BackendAssignment) => (
    assignment.status === 'PUBLISHED'
    && Boolean(assignment.deadline)
    && Date.parse(assignment.deadline ?? '') >= assignmentClock
  );
  const [announcementsError, setAnnouncementsError] = useState<string | null>(null);
  const isOwnComment = (comment: BackendComment) => Boolean(
    session && (
      session.email.trim().toLowerCase() === comment.author_email?.trim().toLowerCase()
      || session.id.replace(/^usr_/, '') === String(comment.user_id)
    )
  );

  const handleCreateAssignment = async () => {
    const totalMarks = Number(assignmentTotalMarks);
    if (
      !course.courseId
      || !assignmentTitle.trim()
      || !assignmentDeadline
      || !Number.isFinite(totalMarks)
      || totalMarks <= 0
    ) {
      setAssignmentFeedback('Title, deadline, and a positive total mark value are required.');
      return;
    }
    setAssignmentBusyId(-1);
    try {
      await api.createAssignment(course.courseId, {
        title: assignmentTitle.trim(),
        description: assignmentDescription.trim() || null,
        deadline: new Date(assignmentDeadline).toISOString(),
        total_marks: totalMarks,
      });
      setAssignmentTitle('');
      setAssignmentDescription('');
      setAssignmentDeadline('');
      setAssignmentTotalMarks('100');
      setAssignmentFeedback('Assignment published.');
      await refreshCourseData();
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to publish assignment');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleStartAssignmentEdit = (assignment: BackendAssignment) => {
    setEditingAssignmentId(assignment.assignment_id);
    setEditAssignmentTitle(assignment.title);
    setEditAssignmentDescription(assignment.description ?? '');
    setEditAssignmentDeadline(toDateTimeLocal(assignment.deadline));
    setEditAssignmentTotalMarks(String(assignment.total_marks));
    setEditAssignmentStatus(
      assignment.status === 'DRAFT'
        || assignment.status === 'CLOSED'
        || assignment.status === 'ARCHIVED'
        ? assignment.status
        : 'PUBLISHED'
    );
  };

  const handleSaveAssignmentEdit = async () => {
    if (editingAssignmentId === null) return;
    const totalMarks = Number(editAssignmentTotalMarks);
    if (
      !editAssignmentTitle.trim()
      || !editAssignmentDeadline
      || !Number.isFinite(totalMarks)
      || totalMarks <= 0
    ) {
      setAssignmentFeedback('Enter a title, deadline, and positive total mark value.');
      return;
    }

    setAssignmentBusyId(editingAssignmentId);
    try {
      await api.updateAssignment(editingAssignmentId, {
        title: editAssignmentTitle.trim(),
        description: editAssignmentDescription.trim() || null,
        deadline: new Date(editAssignmentDeadline).toISOString(),
        total_marks: totalMarks,
        status: editAssignmentStatus,
      });
      setEditingAssignmentId(null);
      setAssignmentFeedback('Assignment updated.');
      await refreshCourseData();
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to update assignment');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleUploadSubmission = async (assignmentId: number, files: File[]) => {
    const assignment = upcoming.find((item) => item.assignment_id === assignmentId);
    if (!files.length || !assignment || !isAssignmentAcceptingSubmissions(assignment)) {
      setAssignmentFeedback('This assignment is no longer accepting submissions.');
      return;
    }
    setAssignmentBusyId(assignmentId);
    try {
      await api.uploadAssignmentSubmission(assignmentId, files);
      setAssignmentFeedback('Files added. Review your work, then turn it in.');
      await refreshCourseData();
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to add files');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleUploadAssignmentAttachments = async (assignmentId: number, files: File[]) => {
    if (!files.length) return;
    setAssignmentBusyId(assignmentId);
    try {
      await api.uploadAssignmentAttachments(assignmentId, files);
      setAssignmentFeedback('Instruction files added.');
      await refreshCourseData();
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to add instruction files');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const saveDownload = (blob: Blob, fileName: string) => {
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
  };

  const handleDownloadAssignmentAttachment = async (assignmentId: number, file: BackendAssignmentFile) => {
    try {
      saveDownload(
        await api.downloadAssignmentAttachment(assignmentId, file.file_id),
        file.file_name
      );
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to download instruction file');
    }
  };

  const handleDownloadSubmissionFile = async (submissionId: number, file: BackendAssignmentFile) => {
    try {
      saveDownload(
        await api.downloadSubmissionFile(submissionId, file.file_id),
        file.file_name
      );
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to download submission file');
    }
  };

  const handleRemoveSubmissionFile = async (submissionId: number, fileId: number) => {
    setAssignmentBusyId(submissionId);
    try {
      await api.deleteSubmissionFile(submissionId, fileId);
      setAssignmentFeedback('File removed from your work.');
      await refreshCourseData();
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to remove file');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleSubmitSubmission = async (submissionId: number) => {
    const assignment = upcoming.find(
      (item) => item.submission?.submission_id === submissionId
    );
    if (!assignment || !isAssignmentAcceptingSubmissions(assignment)) {
      setAssignmentFeedback('This assignment is no longer accepting submissions.');
      return;
    }
    setAssignmentBusyId(submissionId);
    try {
      await api.updateSubmission(submissionId, { action: 'submit' });
      setAssignmentFeedback('Submission turned in. You can unsubmit and edit it before the deadline.');
      await refreshCourseData();
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to submit');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleUnsubmitSubmission = async (submissionId: number) => {
    const assignment = upcoming.find(
      (item) => item.submission?.submission_id === submissionId
    );
    if (
      !assignment
      || assignment.submission?.status !== 'SUBMITTED'
      || !isAssignmentAcceptingSubmissions(assignment)
    ) {
      setAssignmentFeedback('You can only unsubmit turned-in work before the deadline.');
      return;
    }

    setAssignmentBusyId(submissionId);
    try {
      await api.updateSubmission(submissionId, { action: 'unsubmit' });
      setAssignmentFeedback('Work returned to draft. Edit your files and turn it in again before the deadline.');
      await refreshCourseData();
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to unsubmit work');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleLoadSubmissions = async (assignmentId: number) => {
    setAssignmentBusyId(assignmentId);
    try {
      const submissions = await api.listAssignmentSubmissions(assignmentId);
      setAssignmentSubmissions((current) => ({ ...current, [assignmentId]: submissions }));
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to load submissions');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleGradeSubmission = async (submission: BackendSubmission, totalMarks: number) => {
    const submissionId = submission.submission_id;
    if (submission.status !== 'SUBMITTED' || typeof submissionId !== 'number') {
      setAssignmentFeedback('Only turned-in work can be graded.');
      return;
    }
    const rawMarks = gradeMarks[submissionId] ?? '';
    const marks = Number(rawMarks);
    const useLegacyOverride = (
      !submission.wax_seal_signature_valid
      && legacyOverrideChecks[submissionId] === true
    );
    const overrideReason = legacyOverrideReasons[submissionId] ?? '';
    if (!rawMarks.trim() || !Number.isFinite(marks) || marks < 0 || marks > totalMarks) {
      setAssignmentFeedback(`Enter a score between 0 and ${totalMarks}.`);
      return;
    }
    if (!submission.wax_seal_signature_valid && !useLegacyOverride) {
      setAssignmentFeedback('Verify the submission evidence before grading.');
      return;
    }
    if (
      useLegacyOverride
      && (!submission.legacy_override_available || overrideReason.trim().length < 10)
    ) {
      setAssignmentFeedback('An integrity override requires unavailable original evidence and a reason of at least 10 characters.');
      return;
    }
    setAssignmentBusyId(submissionId);
    try {
      await api.updateSubmission(submissionId, {
        marks_obtained: marks,
        feedback: gradeFeedback[submissionId] ?? '',
        legacy_override: useLegacyOverride,
        ...(useLegacyOverride ? { legacy_override_reason: overrideReason.trim() } : {}),
      });
      setAssignmentFeedback('Submission graded.');
      await handleLoadSubmissions(submission.assignment_id);
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to grade submission');
    } finally {
      setAssignmentBusyId(null);
    }
  };

  const handleDownloadSubmission = async (submissionId: number) => {
    try {
      const blob = await api.downloadSubmission(submissionId);
      saveDownload(blob, `submission-${submissionId}.zip`);
    } catch (error) {
      setAssignmentFeedback(error instanceof Error ? error.message : 'Unable to download submission');
    }
  };

  const refreshCourseData = async () => {
    if (!course.courseId) return;
    const courseId = course.courseId;

    // Start announcements, upcoming coursework, and gradebook in parallel instead of sequentially
    const announcementsTask = (async () => {
      try {
        const announcementRows: BackendAnnouncement[] = await api.listAnnouncements(courseId);
        setAnnouncementsError(null);
        setAnnouncements(announcementRows.map((item) => ({
          id: String(item.announcement_id),
          courseCode: course.code,
          authorName: item.author_email?.split('@')[0] || 'Teacher',
          authorEmail: item.author_email,
          authorRole: 'Teacher',
          authorAvatar: getInitials(item.author_email?.split('@')[0] || 'Teacher'),
          title: item.title,
          content: item.content,
          attachmentTag: '',
          streamedToDiscord: false,
          createdAt: item.created_at ? new Date(item.created_at).toLocaleString() : '',
          likes: 0,
        })));

        const commentResults = await Promise.allSettled(
          announcementRows.map(async (announcement) => [
            Number(announcement.announcement_id),
            await api.listComments(announcement.announcement_id),
          ] as const)
        );
        const loadedComments: Record<number, BackendComment[]> = {};
        let failedCommentRequests = false;
        for (const result of commentResults) {
          if (result.status === 'fulfilled') {
            loadedComments[result.value[0]] = result.value[1];
          } else {
            failedCommentRequests = true;
          }
        }
        setCommentsByAnnouncement(loadedComments);
        setCommentsError(failedCommentRequests ? 'Some announcement comments could not be loaded.' : null);
      } catch (error) {
        setAnnouncementsError(
          error instanceof ApiError && error.status === 403
            ? 'Announcements for this course are not available to your role.'
            : error instanceof Error ? error.message : 'Unable to load announcements'
        );
      }
    })();

    const recordsTask = (async () => {
      try {
        const [upcomingRows, gradebookData] = await Promise.all([
          api.listCourseAssignments(courseId),
          api.getGradebook(courseId),
        ]);
        setUpcoming(upcomingRows);
        setGradebook(gradebookData);
        setDataError(null);
      } catch (error) {
        setDataError(error instanceof Error ? error.message : 'Unable to load course records');
      }
    })();

    await Promise.all([announcementsTask, recordsTask]);
  };

  useEffect(() => {
    void refreshCourseData();
    if (course.courseId) {
      const stored = getStoredMarksDistribution(course.courseId);
      setActiveDistribution(stored);
      api.getMarksDistribution(course.courseId)
        .then((items) => {
          setActiveDistribution(items);
          storeMarksDistribution(course.courseId!, items);
        })
        .catch((error: unknown) => {
          setGradebookFeedback(error instanceof Error ? error.message : 'Unable to load marks distribution');
        });
    }
  }, [course.courseId]);

  useEffect(() => {
    if (activeTab !== 'classwork') return;
    const nextDeadline = upcoming
      .map((assignment) => assignment.deadline ? Date.parse(assignment.deadline) : NaN)
      .filter((deadline) => Number.isFinite(deadline) && deadline > assignmentClock)
      .sort((left, right) => left - right)[0];
    if (nextDeadline === undefined) return;
    const timeout = window.setTimeout(
      () => setAssignmentClock(Date.now()),
      Math.max(0, nextDeadline - assignmentClock + 1)
    );
    return () => window.clearTimeout(timeout);
  }, [activeTab, upcoming, assignmentClock]);

  useEffect(() => {
    if (!gradebook || gradebook.sessions.length === 0) return;
    if (!session?.canEditGrades()) {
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
  }, [gradebook, session]);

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
  const averageTotal = gradebook?.students.length
    ? gradebook.students.reduce((sum, student) => {
      const marks = student.marks.reduce((total, mark) => total + Number(mark.marks_obtained), 0);
      return sum + marks;
    }, 0) / gradebook.students.length
    : null;
  const getStudentMark = (marks: BackendMark[], name: string) =>
    marks.find((mark) => mark.assessment_name.toLowerCase() === name.toLowerCase());
  const getMarkValue = (studentId: number, name: string, mark?: BackendMark) =>
    markDrafts[`${studentId}:${name}`] ?? (mark ? String(mark.marks_obtained) : '');

  // AI insights card state in gradebook
  const [showAIInsights, setShowAIInsights] = useState(false);

  // ==========================================
  // AI STUDIO INTEGRATION (3 TOOLS & RBAC)
  // ==========================================
  // Tool 1: Draft AI Lecture Plan (Teacher only)
  const [planTopic, setPlanTopic] = useState(`${course.code}: Architectural Design Patterns & UML Modeling`);
  const [isGeneratingPlan, setIsGeneratingPlan] = useState(false);
  const [generatedPlan, setGeneratedPlan] = useState<string | null>(null);
  const [planPublished, setPlanPublished] = useState(false);

  // Tool 2: Formative 10-Question Quiz Engine (Teacher only)
  const [quizTopic, setQuizTopic] = useState(`${course.code} Formative Quiz: GoF Patterns & Architecture`);
  const [isGeneratingQuiz, setIsGeneratingQuiz] = useState(false);
  const [generatedQuiz, setGeneratedQuiz] = useState<Array<{ q: string; options: string[]; answer: number; explanation: string }> | null>(null);
  const [quizAssigned, setQuizAssigned] = useState(false);

  // Tool 3: Slide & Lecture Summarizer (Available for Students & Teachers)
  const [slideDeck, setSlideDeck] = useState(`${course.code} Lecture 01-04: Core Architectural Principles`);
  const [isGeneratingSummary, setIsGeneratingSummary] = useState(false);
  const [generatedSummary, setGeneratedSummary] = useState<{
    overview: string;
    keyTakeaways: string[];
    definitions: Array<{ term: string; definition: string }>;
    examFocus: string[];
  } | null>(null);
  const [copiedSummary, setCopiedSummary] = useState(false);

  // Tool 1 Handler
  const handleGeneratePlan = () => {
    const check = SecurityBouncerProxy.inspectAction('draft_lecture_plan', session);
    if (!check.allowed) {
      setViolation(check);
      return;
    }
    setIsGeneratingPlan(true);
    setTimeout(() => {
      setIsGeneratingPlan(false);
      setGeneratedPlan(`Lecture plan for ${course.code} (${course.title})
• Core objective: analyse GoF structural & creational patterns in enterprise software design.
• Flow:
  1. Introduction (15m): software decoupling and anti-patterns.
  2. Live walkthrough (30m): step-by-step UML modelling of Proxy and Facade boundaries.
  3. Student drill (25m): identifying RBAC security bouncers in transaction pipelines.
• Formative assessment: 10 MCQ quiz on architectural trade-offs.`);
    }, 900);
  };

  const handlePublishPlanToStream = async () => {
    if (!generatedPlan || !session || !course.courseId || !canPostAnnouncement) return;
    try {
      await api.createAnnouncement(course.courseId, {
        title: `AI Lecture Plan: ${planTopic}`,
        content: generatedPlan,
      });
      await refreshCourseData();
      setPlanPublished(true);
      setTimeout(() => setPlanPublished(false), 4000);
    } catch (error) {
      setPublishFeedback(error instanceof Error ? error.message : 'Unable to publish lecture plan');
    }
  };

  // Tool 2 Handler
  const handleGenerateQuiz = () => {
    const check = SecurityBouncerProxy.inspectAction('generate_quiz', session);
    if (!check.allowed) {
      setViolation(check);
      return;
    }
    setIsGeneratingQuiz(true);
    setTimeout(() => {
      setIsGeneratingQuiz(false);
      setGeneratedQuiz([
        { q: 'Which GoF pattern provides a surrogate or bouncer to control access to a target object?', options: ['Adapter', 'Proxy', 'Facade', 'Composite'], answer: 1, explanation: 'Proxy controls access to another object (e.g. RBAC security bouncer).' },
        { q: 'What is the primary role of a Facade pattern in enterprise architectural design?', options: ['Manage object creation lifecycles', 'Provide a simplified, unified interface to a complex subsystem', 'Serialize network buffers', 'Enforce immutable database schema'], answer: 1, explanation: 'Facade encapsulates subsystem complexity behind a simple coarse-grained interface.' },
        { q: 'In Role-Based Access Control (RBAC), at which layer should the security proxy intercept unauthorized requests?', options: ['Database write trigger', 'Client rendering cycle', 'Application Gateway / Service Boundary', 'Physical disk controller'], answer: 2, explanation: 'Service boundaries intercept unauthorized calls before business logic executes.' },
        { q: 'Which pattern is ideal when cloning an existing syllabus blueprint without subclass coupling?', options: ['Singleton', 'Prototype', 'Observer', 'State'], answer: 1, explanation: 'Prototype permits cloning existing objects via clone interfaces.' },
        { q: 'How does an Academic Facade prevent tight coupling in classroom management workflows?', options: ['By exposing raw SQL queries', 'By encapsulating grade calculation, attendance, and roster synchronization behind single calls', 'By running background daemons', 'By bypassing role validation'], answer: 1, explanation: 'It orchestrates complex operations through a clean, unified API.' },
        { q: 'In multi-channel academic notifications, which pattern notifies Discord and Messenger listeners concurrently?', options: ['Observer', 'Command', 'Memento', 'Interpreter'], answer: 0, explanation: 'Observer defines a one-to-many subscription model between subjects and notification sinks.' },
        { q: 'When is Chain of Responsibility preferable over nested if-else validation statements?', options: ['When only one single check is ever needed', 'When sequential authentication and institutional verification filters must be decoupled', 'When sorting array elements', 'When compiling WebAssembly code'], answer: 1, explanation: 'Chain of Responsibility links independent handlers without rigid coupling.' },
        { q: 'Which statement best describes the Singleton pattern in session authentication state?', options: ['Creates a new session object per HTTP request', 'Ensures a single shared instance manages global authentication state', 'Requires multiple inheritance', 'Disables garbage collection'], answer: 1, explanation: 'Singleton guarantees only one instance exists and provides a global access point.' },
        { q: 'What is the key benefit of formative assessment quizzes over summative examinations?', options: ['Formative quizzes award final graduation degrees', 'They provide immediate feedback for continuous learning rather than final grading judgment', 'They take 3 hours to grade manually', 'They require external invigilators'], answer: 1, explanation: 'Formative quizzes assess real-time student understanding and pinpoint syllabus gaps.' },
        { q: 'In UML Class Diagrams, how is a dependency relationship between an interface and implementer represented?', options: ['Solid line with solid arrowhead', 'Dashed line with hollow triangle arrowhead', 'Dotted red circle', 'Double parallel lines'], answer: 1, explanation: 'Interface realization is denoted with a dashed line ending with a hollow triangular arrowhead.' }
      ]);
    }, 1000);
  };

  const handleAssignQuiz = () => {
    setQuizAssigned(true);
    setTimeout(() => setQuizAssigned(false), 4000);
  };

  // Tool 3 Handler (Available for Students & Teachers)
  const handleGenerateSummary = () => {
    setIsGeneratingSummary(true);
    setTimeout(() => {
      setIsGeneratingSummary(false);
      setGeneratedSummary({
        overview: `Revision brief for ${course.code} from the slide deck "${slideDeck}", focused on the exam's learning objectives and structural design principles.`,
        keyTakeaways: [
          'Creational vs Structural Patterns: Factory and Prototype manage object creation; Proxy and Facade manage architectural composition and security.',
          'RBAC Security Proxy: Protects critical course assets (grades, quizzes, lecture plans) from unauthorized execution (HTTP 403 Forbidden).',
          'Academic Facade: Consolidates syllabus coverage, student roster, and automated attendance registers into a unified interface.',
          'Exam Weightage: 70% of midterm questions test UML diagrams, GoF structural patterns, and architectural trade-offs.'
        ],
        definitions: [
          { term: 'Proxy Pattern', definition: 'A structural pattern that provides a surrogate or placeholder to control and authenticate access to another resource.' },
          { term: 'Facade Pattern', definition: 'A pattern that provides a simplified, higher-level interface to a complex library or subsystem.' },
          { term: 'Prototype Pattern', definition: 'A pattern that allows cloning existing course objects without coupling code to their specific classes.' }
        ],
        examFocus: [
          'Be prepared to diagram Proxy vs Facade interactions using standard UML notation.',
          'Explain why separating Teacher, Student, CR, and Admin personas using the Factory Method pattern prevents privilege escalation.'
        ]
      });
    }, 850);
  };

  const handleCopySummary = () => {
    if (!generatedSummary) return;
    const text = `CLASS REVISION BRIEF: ${course.code} - ${slideDeck}\n\nOVERVIEW:\n${generatedSummary.overview}\n\nKEY TAKEAWAYS:\n${generatedSummary.keyTakeaways.map((k) => `• ${k}`).join('\n')}\n\nEXAM FOCUS:\n${generatedSummary.examFocus.map((f) => `• ${f}`).join('\n')}`;
    navigator.clipboard.writeText(text);
    setCopiedSummary(true);
    setTimeout(() => setCopiedSummary(false), 3000);
  };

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
      setTimeout(() => {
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
    if (!session || !course.courseId) return;
    try {
      await api.createAnnouncement(course.courseId, {
        title: postTitle.trim() || 'Course Stream Memo',
        content: postContent.trim(),
      });
      await refreshCourseData();
      setPostTitle('');
      setPostContent('');
      setIsComposerExpanded(false);
      setPublishFeedback('Announcement published to course stream.');
      setTimeout(() => setPublishFeedback(null), 4000);
    } catch (error) {
      setPublishFeedback(error instanceof Error ? error.message : 'Unable to publish announcement');
    }
  };

  const handleUpdateAnnouncement = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (editingAnnouncementId === null) return;
    setAnnouncementActionInProgress(true);
    setAnnouncementActionError(null);
    try {
      await api.updateAnnouncement(editingAnnouncementId, {
        title: editingAnnouncementTitle.trim(),
        content: editingAnnouncementContent.trim(),
      });
      await refreshCourseData();
      setEditingAnnouncementId(null);
    } catch (error) {
      setAnnouncementActionError(error instanceof Error ? error.message : 'Unable to update announcement');
    } finally {
      setAnnouncementActionInProgress(false);
    }
  };

  const handleDeleteAnnouncement = async (announcementId: number, title: string) => {
    if (!window.confirm(`Delete the announcement "${title}" and all its comments?`)) return;
    setAnnouncementActionInProgress(true);
    setAnnouncementActionError(null);
    try {
      await api.deleteAnnouncement(announcementId);
      setAnnouncements((current) => current.filter((item) => Number(item.id) !== announcementId));
      setCommentsByAnnouncement((current) => {
        const remaining = { ...current };
        delete remaining[announcementId];
        return remaining;
      });
    } catch (error) {
      setAnnouncementActionError(error instanceof Error ? error.message : 'Unable to delete announcement');
    } finally {
      setAnnouncementActionInProgress(false);
    }
  };

  const handleComment = async (e: React.FormEvent<HTMLFormElement>, announcementId: number) => {
    e.preventDefault();
    const commentText = (commentDrafts[announcementId] || '').trim();
    if (!commentText || !canComment) return;

    setSubmittingCommentFor(announcementId);
    setCommentFeedback((current) => ({ ...current, [announcementId]: '' }));
    try {
      const comment = await api.createComment(announcementId, commentText);
      setCommentsByAnnouncement((current) => ({
        ...current,
        [announcementId]: [...(current[announcementId] || []), comment],
      }));
      setCommentDrafts((current) => ({ ...current, [announcementId]: '' }));
    } catch (error) {
      setCommentFeedback((current) => ({
        ...current,
        [announcementId]: error instanceof Error ? error.message : 'Unable to post comment',
      }));
    } finally {
      setSubmittingCommentFor(null);
    }
  };

  const handleUpdateComment = async (e: React.FormEvent<HTMLFormElement>, announcementId: number, commentId: number) => {
    e.preventDefault();
    const commentText = editingCommentText.trim();
    if (!commentText) return;

    setCommentActionError((current) => ({ ...current, [commentId]: '' }));
    try {
      const updatedComment = await api.updateComment(announcementId, commentId, commentText);
      setCommentsByAnnouncement((current) => ({
        ...current,
        [announcementId]: (current[announcementId] || []).map((comment) =>
          comment.comment_id === commentId ? updatedComment : comment
        ),
      }));
      setEditingCommentId(null);
      setEditingCommentText('');
    } catch (error) {
      setCommentActionError((current) => ({
        ...current,
        [commentId]: error instanceof Error ? error.message : 'Unable to edit comment',
      }));
    }
  };

  const handleDeleteComment = async (announcementId: number, commentId: number) => {
    setDeletingCommentId(commentId);
    setCommentActionError((current) => ({ ...current, [commentId]: '' }));
    try {
      await api.deleteComment(announcementId, commentId);
      setCommentsByAnnouncement((current) => ({
        ...current,
        [announcementId]: (current[announcementId] || []).filter(
          (comment) => comment.comment_id !== commentId
        ),
      }));
      if (editingCommentId === commentId) {
        setEditingCommentId(null);
        setEditingCommentText('');
      }
    } catch (error) {
      setCommentActionError((current) => ({
        ...current,
        [commentId]: error instanceof Error ? error.message : 'Unable to delete comment',
      }));
    } finally {
      setDeletingCommentId(null);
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
      await refreshCourseData();
      setAttendanceFeedback(`Daily attendance saved for ${attendanceDate}.`);
    } catch (error) {
      setAttendanceFeedback(error instanceof Error ? error.message : 'Unable to save attendance');
      await refreshCourseData();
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
          // Negative marks and marks above the category total are rejected by the backend.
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
      await refreshCourseData();
      setGradebookFeedback('Marks saved.');
    } catch (error) {
      setGradebookFeedback(error instanceof Error ? error.message : 'Unable to save marks');
      await refreshCourseData();
    } finally {
      setIsSavingGradebook(false);
    }
  };

  const handleToggleTopic = (topicId: string) => {
    facade.toggleTopicCompletion(course.code, topicId);
    const updated = facade.getCourseByCode(course.code);
    if (updated) onCourseUpdated(updated);
  };

  const allTopics = course.units.flatMap((u) => u.topics);
  const completedTopics = allTopics.filter((t) => t.isCompleted);
  const progressPercent = allTopics.length > 0 ? Math.round((completedTopics.length / allTopics.length) * 100) : null;
  const totalHours = allTopics.reduce((sum, t) => sum + t.durationHours, 0);
  const coveredHours = completedTopics.reduce((sum, t) => sum + t.durationHours, 0);

  const cleanTitle = course.title.replace(/^[A-Z]{2,4}-\d{3,4}:\s*/, '');
  const sectionLine = course.sectionInfo.split('•').map((s) => s.trim()).filter((s) => !/credit/i.test(s)).join(' · ');
  const discordChannel = `#${course.code.toLowerCase().replace(/[^a-z0-9]/g, '')}-announcements`;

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
          <JoinCourseModal
            isOpen={isJoinOpen}
            onClose={() => setIsJoinOpen(false)}
            onJoined={() => {
              setIsJoinOpen(false);
              const updated = facade.getCourseByCode(course.code);
              if (updated) onCourseUpdated(updated);
            }}
          />
        </div>
      </div>
    );
  }

  return (
    <div className="page">

      {/* Back */}
      <button onClick={onBack} className="btn btn-ghost btn-sm" style={{ marginLeft: '-10px', marginBottom: '12px' }}>
        <ArrowLeft size={15} aria-hidden="true" />
        <span>{isLearner ? 'My classrooms' : 'All classrooms'}</span>
      </button>

      {/* Course header: identity band, then one strip split by dividers */}
      <section className="course-header" aria-labelledby="course-title">
        <div className="course-header-band" style={{ backgroundColor: theme.banner }}>
          <div style={{ minWidth: 0 }}>
            <div className="course-code">{course.code}</div>
            <h1 id="course-title" className="page-title" style={{ marginTop: '2px' }}>{cleanTitle}</h1>
            <p className="course-meta" style={{ fontFamily: 'var(--font-body)', fontSize: '0.95rem' }}>
              {course.instructor}{sectionLine ? ` · ${sectionLine}` : ''}
            </p>
          </div>

          <div className="page-actions">
            {/* Requirement: REMOVE showing classroom code in students account */}
            {session?.role === 'teacher' ? (
              <>
                <button
                  onClick={() => void handleCopyCode()}
                  className="btn btn-secondary btn-sm"
                  aria-label={course.cohortCode ? `Copy class code ${course.cohortCode}` : 'Copy class code'}
                >
                  {copiedCode ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                  <span>Class code</span>
                  {course.cohortCode && <span className="mono" translate="no">{course.cohortCode}</span>}
                </button>
                <span aria-live="polite" role={classCodeFeedback && !copiedCode ? 'alert' : 'status'}>
                  {classCodeFeedback}
                </span>
              </>
            ) : isLearner && isEnrolled ? (
              <span className="pill"><Check size={12} aria-hidden="true" /> Enrolled · {course.term}</span>
            ) : isLearner ? (
              <button onClick={() => setIsJoinOpen(true)} className="btn btn-primary btn-sm">
                <UserPlus size={14} aria-hidden="true" />
                <span>Join course</span>
              </button>
            ) : null}
          </div>
        </div>

        <div className="stat-strip">
          <div className="stat">
            <div className="stat-label">Syllabus covered</div>
            <div className="stat-value">{progressPercent === null ? '–' : <>{progressPercent}<span className="stat-unit">%</span></>}</div>
            <div className="bar" style={{ marginTop: '10px', maxWidth: '200px' }} aria-hidden="true">
              <div className="bar-fill" style={{ width: `${progressPercent ?? 0}%` }} />
            </div>
          </div>
          <div className="stat">
            <div className="stat-label">Students enrolled</div>
            <div className="stat-value">{course.studentsCount}</div>
            <div className="stat-note">{course.term}</div>
          </div>
          <div className="stat">
            <div className="stat-label">{isLearner ? 'Your attendance' : 'Average attendance'}</div>
            <div className="stat-value">
              {averageAttendance === null || averageAttendance === undefined
                ? '–'
                : <>{averageAttendance.toFixed(1)}<span className="stat-unit">%</span></>}
            </div>
            <div className="stat-note">Over {gradebook?.classes_held ?? 0} classes held</div>
          </div>
          <div className="stat">
            <div className="stat-label">{isLearner ? 'Attendance status' : `Below ${ATTENDANCE_MINIMUM}% attendance`}</div>
            <div className="stat-value" style={{ color: belowMinimum.length > 0 ? 'var(--negative)' : undefined }}>
              {gradebook
                ? (isLearner
                  ? gradebook.classes_held === 0
                    ? '–'
                    : belowMinimum.length > 0 ? 'At risk' : 'OK'
                  : belowMinimum.length)
                : '–'}
            </div>
            <div className="stat-note">
              {!gradebook
                ? 'Loading attendance data'
                : gradebook.classes_held === 0
                  ? 'No attendance recorded yet'
                  : belowMinimum.length > 0
                    ? isLearner
                      ? `Your attendance is below ${ATTENDANCE_MINIMUM}%.`
                      : belowMinimum.map((student) => student.full_name).join(', ')
                    : isLearner
                      ? `Your attendance is at least ${ATTENDANCE_MINIMUM}%.`
                      : 'Everyone is above the minimum'}
            </div>
          </div>
        </div>
      </section>

      {/* Course tabs */}
      <div className="tabs" role="tablist" aria-label="Course sections" style={{ marginTop: '16px' }}>
        {COURSE_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            id={`tab-${tab.id}`}
            aria-selected={activeTab === tab.id}
            aria-controls="course-panel"
            className="tab"
            onClick={() => setActiveTab(tab.id)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <div id="course-panel" role="tabpanel" aria-labelledby={`tab-${activeTab}`}>

      {/* ====================================================================
          TAB 1: STREAM
          ==================================================================== */}
      {activeTab === 'stream' && (
        <div className="stream">

          {/* Left Column: Upcoming Deadlines & External Streaming */}
          <div className="stack">
            <aside className="panel" aria-labelledby="upcoming-title">
              <h2 id="upcoming-title" className="panel-title" style={{ marginBottom: '4px' }}>Upcoming</h2>
              {dataError && <p className="notice notice-negative" role="alert">{dataError}</p>}
              <ul className="rows">
                {upcoming.map((item) => (
                  <li key={item.assignment_id} className="row" style={{ minHeight: '56px' }}>
                    <div className="row-main">
                      <span className="row-title">{item.title}</span>
                      <span className="row-meta">
                        Due {item.deadline ? new Date(item.deadline).toLocaleString() : 'No deadline'} · {item.total_marks} marks
                      </span>
                    </div>
                  </li>
                ))}
                {upcoming.length === 0 && <li className="row muted">No upcoming coursework.</li>}
              </ul>
            </aside>

            {isLearner && course.courseId && (
              <CourseStreamingToggle courseId={course.courseId} />
            )}
          </div>

          {/* Right Column: Announcements Feed */}
          <div className="stack">
            {announcementsError && (
              <p className="notice notice-negative" role="alert" style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
                <span>{announcementsError}</span>
                <button type="button" className="link-button" onClick={() => void refreshCourseData()}>Retry</button>
              </p>
            )}
            {commentsError && <p className="notice notice-negative" role="alert">{commentsError}</p>}

            {/* Announcement Composer: the course's assigned teacher only */}
            {canPostAnnouncement && (
              <div className="panel" style={{ padding: isComposerExpanded ? undefined : '12px 16px' }}>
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
                  <form onSubmit={handlePublish} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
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

                    {/* External Platform Streaming Toggle */}
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={streamDiscord}
                        onChange={(e) => setStreamDiscord(e.target.checked)}
                      />
                      <span>Also post to <span translate="no">{discordChannel}</span> on Discord and the Messenger group</span>
                    </label>

                    <div className="modal-actions">
                      <button type="button" className="btn btn-ghost" onClick={() => setIsComposerExpanded(false)}>
                        Cancel
                      </button>
                      <button type="submit" className="btn btn-primary">
                        Post announcement
                      </button>
                    </div>
                  </form>
                )}

                <div aria-live="polite">
                  {publishFeedback && (
                    <p className="notice notice-positive" style={{ marginTop: '12px' }}>{publishFeedback}</p>
                  )}
                </div>
              </div>
            )}

            {/* Stream Feed */}
            {announcements.length === 0 && !announcementsError && (
              <p className="panel muted">
                {canPostAnnouncement
                  ? 'No announcements yet. Posts you make here show up for every student in the class.'
                  : 'No announcements yet. Your teacher’s posts will appear here.'}
              </p>
            )}
            {announcements.map((item) => (
              <article key={item.id} className="panel">
                <div className="post-head">
                  <div className="post-author">
                    <span className="avatar" style={{ backgroundColor: getPersonTint(item.authorName) }} aria-hidden="true">
                      {getInitials(item.authorName)}
                    </span>
                    <div style={{ minWidth: 0 }}>
                      <span className="row-title">{item.authorName}</span>
                      <span className="row-meta" style={{ marginTop: 0 }}>{item.authorRole} · {item.createdAt}</span>
                    </div>
                  </div>
                  {isCourseTeacher
                    && session?.email.trim().toLowerCase() === item.authorEmail?.trim().toLowerCase()
                    && (
                      <div style={{ display: 'flex', gap: '8px' }}>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => {
                            setAnnouncementActionError(null);
                            setEditingAnnouncementId(Number(item.id));
                            setEditingAnnouncementTitle(item.title);
                            setEditingAnnouncementContent(item.content);
                          }}
                          aria-label={`Edit announcement: ${item.title}`}
                          disabled={announcementActionInProgress}
                        >
                          <Pencil size={13} aria-hidden="true" />
                          <span>Edit</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm"
                          onClick={() => void handleDeleteAnnouncement(Number(item.id), item.title)}
                          aria-label={`Delete announcement: ${item.title}`}
                          disabled={announcementActionInProgress}
                        >
                          <Trash2 size={13} aria-hidden="true" />
                          <span>Delete</span>
                        </button>
                      </div>
                    )}
                </div>

                {editingAnnouncementId === Number(item.id) ? (
                  <form onSubmit={(event) => void handleUpdateAnnouncement(event)} style={{ marginTop: '14px' }}>
                    <label className="field">
                      <span className="field-label">Announcement title</span>
                      <input
                        className="input"
                        value={editingAnnouncementTitle}
                        onChange={(event) => setEditingAnnouncementTitle(event.target.value)}
                        required
                      />
                    </label>
                    <label className="field">
                      <span className="field-label">Announcement message</span>
                      <textarea
                        className="textarea"
                        value={editingAnnouncementContent}
                        onChange={(event) => setEditingAnnouncementContent(event.target.value)}
                        rows={4}
                        required
                      />
                    </label>
                    <div className="modal-actions">
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => setEditingAnnouncementId(null)}
                        disabled={announcementActionInProgress}
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        className="btn btn-primary btn-sm"
                        disabled={
                          announcementActionInProgress
                          || !editingAnnouncementTitle.trim()
                          || !editingAnnouncementContent.trim()
                        }
                      >
                        Save announcement
                      </button>
                    </div>
                  </form>
                ) : (
                  <>
                    <h3 className="post-title">{item.title}</h3>
                    <p className="post-body">{item.content}</p>
                  </>
                )}
                {announcementActionError && (
                  <p className="notice notice-negative" role="alert" style={{ marginTop: '8px' }}>
                    {announcementActionError}
                  </p>
                )}

                {item.streamedToDiscord && (
                  <div className="post-foot">
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px', whiteSpace: 'nowrap' }}>
                      <ExternalLink size={12} aria-hidden="true" />
                      Also posted to Discord
                    </span>
                  </div>
                )}

                <section aria-label={`Comments on ${item.title}`} style={{ marginTop: '16px', borderTop: '1px solid var(--border)', paddingTop: '14px' }}>
                  <h4 className="panel-title" style={{ fontSize: '1rem', marginBottom: '10px' }}>
                    Comments ({commentsByAnnouncement[Number(item.id)]?.length ?? 0})
                  </h4>
                  {(commentsByAnnouncement[Number(item.id)] || []).map((comment) => (
                    <div key={comment.comment_id} className="post-author" style={{ alignItems: 'flex-start', marginBottom: '12px' }}>
                      <span className="avatar" style={{ backgroundColor: getPersonTint(comment.author_name) }} aria-hidden="true">
                        {getInitials(comment.author_name)}
                      </span>
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div style={{ display: 'flex', alignItems: 'baseline', gap: '8px', flexWrap: 'wrap' }}>
                          <span className="row-title">{comment.author_name}</span>
                          <span className="row-meta" style={{ marginTop: 0 }}>
                            {comment.author_role} · {comment.created_at ? new Date(comment.created_at).toLocaleString() : 'Just now'}
                          </span>
                        </div>
                        {editingCommentId === comment.comment_id ? (
                          <form
                            onSubmit={(event) => void handleUpdateComment(event, Number(item.id), comment.comment_id)}
                            style={{ marginTop: '6px' }}
                          >
                            <label className="field">
                              <span className="field-label">Edit comment</span>
                              <textarea
                                className="textarea"
                                value={editingCommentText}
                                onChange={(event) => setEditingCommentText(event.target.value)}
                                rows={2}
                                maxLength={5000}
                                aria-label={`Edit comment by ${comment.author_name}`}
                                required
                              />
                            </label>
                            <div className="modal-actions">
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                onClick={() => {
                                  setEditingCommentId(null);
                                  setEditingCommentText('');
                                }}
                              >
                                Cancel
                              </button>
                              <button
                                type="submit"
                                className="btn btn-primary btn-sm"
                                disabled={!editingCommentText.trim()}
                              >
                                Save edit
                              </button>
                            </div>
                          </form>
                        ) : (
                          <p className="post-body" style={{ marginTop: '4px', whiteSpace: 'pre-wrap' }}>{comment.comment_text}</p>
                        )}
                        {commentActionError[comment.comment_id] && (
                          <p className="notice notice-negative" role="alert" style={{ marginTop: '8px' }}>
                            {commentActionError[comment.comment_id]}
                          </p>
                        )}
                        {editingCommentId !== comment.comment_id && (
                          <div style={{ display: 'flex', gap: '8px', marginTop: '6px' }}>
                            {isOwnComment(comment) && (
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                onClick={() => {
                                  setEditingCommentId(comment.comment_id);
                                  setEditingCommentText(comment.comment_text);
                                  setCommentActionError((current) => ({ ...current, [comment.comment_id]: '' }));
                                }}
                                aria-label="Edit your comment"
                              >
                                <Pencil size={13} aria-hidden="true" />
                                <span>Edit</span>
                              </button>
                            )}
                            {(isOwnComment(comment) || isCourseTeacher) && (
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm"
                                onClick={() => void handleDeleteComment(Number(item.id), comment.comment_id)}
                                disabled={deletingCommentId === comment.comment_id}
                                aria-label={isCourseTeacher && !isOwnComment(comment)
                                  ? `Delete ${comment.author_name}'s comment`
                                  : 'Delete your comment'}
                              >
                                <Trash2 size={13} aria-hidden="true" />
                                <span>Delete</span>
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  ))}
                  {(commentsByAnnouncement[Number(item.id)] || []).length === 0 && (
                    <p className="muted" style={{ margin: '0 0 12px' }}>No comments yet.</p>
                  )}
                  {canComment && (
                    <form onSubmit={(event) => void handleComment(event, Number(item.id))} style={{ display: 'flex', alignItems: 'flex-end', gap: '8px' }}>
                      <label className="field" style={{ flex: 1, marginBottom: 0 }}>
                        <span className="field-label">Add a comment</span>
                        <textarea
                          className="textarea"
                          name={`comment-${item.id}`}
                          value={commentDrafts[Number(item.id)] || ''}
                          onChange={(event) => setCommentDrafts((current) => ({
                            ...current,
                            [Number(item.id)]: event.target.value,
                          }))}
                          rows={2}
                          maxLength={5000}
                          placeholder="Share a comment with your class…"
                          aria-label={`Add a comment to ${item.title}`}
                          required
                        />
                      </label>
                      <button
                        type="submit"
                        className="btn btn-primary btn-sm"
                        aria-label="Post comment"
                        disabled={!commentDrafts[Number(item.id)]?.trim() || submittingCommentFor === Number(item.id)}
                      >
                        <Send size={14} aria-hidden="true" />
                      </button>
                    </form>
                  )}
                  {commentFeedback[Number(item.id)] && (
                    <p className="notice notice-negative" role="alert" style={{ marginTop: '8px' }}>
                      {commentFeedback[Number(item.id)]}
                    </p>
                  )}
                </section>
              </article>
            ))}
          </div>
        </div>
      )}

      {/* ====================================================================
          TAB 2: CLASSWORK
          ==================================================================== */}
      {activeTab === 'classwork' && (
        <div className="stack">
          <div className="page-head" style={{ marginBottom: 0 }}>
            <div>
              <h2 className="section-title" style={{ marginBottom: 0 }}>Classwork</h2>
              <p className="page-sub">Assignments and quizzes for this course</p>
            </div>
          </div>
          {dataError && <p className="notice notice-negative" role="alert">{dataError}</p>}
          {canManageAssignments && (
            <section className="panel" aria-label="Create assignment">
              <input
                className="input"
                value={assignmentTitle}
                onChange={(event) => setAssignmentTitle(event.target.value)}
                placeholder="Assignment title"
              />
              <textarea
                className="input"
                value={assignmentDescription}
                onChange={(event) => setAssignmentDescription(event.target.value)}
                placeholder="Instructions"
                rows={3}
              />
              <input
                className="input"
                type="number"
                min="0.01"
                step="0.01"
                value={assignmentTotalMarks}
                onChange={(event) => setAssignmentTotalMarks(event.target.value)}
                aria-label="Assignment total marks"
                placeholder="Total marks"
              />
              <input
                className="input"
                type="datetime-local"
                value={assignmentDeadline}
                onChange={(event) => setAssignmentDeadline(event.target.value)}
              />
              <button
                className="btn primary"
                type="button"
                disabled={assignmentBusyId === -1}
                onClick={() => void handleCreateAssignment()}
              >
                Publish assignment
              </button>
            </section>
          )}
          {assignmentFeedback && <p className="notice" role="status">{assignmentFeedback}</p>}
          <section className="panel" aria-label="Course assignments and quizzes">
            {upcoming.length === 0 ? (
              <p className="assignment-empty">
                {dataError ? 'Classwork could not be loaded.' : 'No assignments have been published yet.'}
              </p>
            ) : (
              <div className="assignment-list">
                {upcoming.map((item) => {
                  const hasLoadedSubmissions = Object.prototype.hasOwnProperty.call(
                    assignmentSubmissions,
                    item.assignment_id
                  );
                  const submissions = assignmentSubmissions[item.assignment_id] ?? [];
                  const returnedCount = submissions.filter((submission) => submission.status !== 'UNSUBMITTED').length;
                  const needsGradingCount = submissions.filter((submission) => submission.status === 'SUBMITTED').length;
                  const notTurnedInCount = submissions.filter((submission) => submission.status === 'UNSUBMITTED').length;
                  const submissionId = item.submission?.submission_id;
                  const canTurnIn = isLearner
                    && isAssignmentAcceptingSubmissions(item)
                    && item.submission?.status !== 'SUBMITTED'
                    && item.submission?.status !== 'GRADED';

                  return (
                    <article className="assignment-card" key={item.assignment_id}>
                      <header className="assignment-card-header">
                        <div className="assignment-card-copy">
                          <div className="assignment-title-line">
                            <h3 className="assignment-title">{item.title}</h3>
                            {item.submission?.status && (
                              <span className={`assignment-status status-${item.submission.status.toLowerCase()}`}>
                                {item.submission.status === 'UNSUBMITTED' ? 'In progress' : item.submission.status}
                              </span>
                            )}
                          </div>
                          {item.description && <p className="assignment-description">{item.description}</p>}
                          <div className="assignment-facts">
                            <span>Due {item.deadline ? new Date(item.deadline).toLocaleString() : 'No deadline'}</span>
                            <span>{item.total_marks} points</span>
                            {canManageAssignments && hasLoadedSubmissions && (
                              <span>
                                {returnedCount} turned in · {needsGradingCount} to grade · {notTurnedInCount} not turned in
                              </span>
                            )}
                          </div>
                        </div>
                        <div className="assignment-actions">
                          {canTurnIn && (
                            <>
                              <label className="btn assignment-file-button">
                                Add work
                                <input
                                  type="file"
                                  accept=".pdf,.jpg,.jpeg,.png,.docx,.pptx,.zip"
                                  multiple
                                  aria-label={`Add work for ${item.title}`}
                                  disabled={assignmentBusyId === item.assignment_id}
                                  onChange={(event) => {
                                    const selected = Array.from(event.target.files ?? []);
                                    if (selected.length) {
                                      void handleUploadSubmission(item.assignment_id, selected);
                                    }
                                    event.target.value = '';
                                  }}
                                />
                              </label>
                              {typeof submissionId === 'number' && (
                                <button
                                  className="btn btn-primary"
                                  type="button"
                                  disabled={
                                    assignmentBusyId === submissionId
                                    || (item.submission?.files ?? []).length === 0
                                  }
                                  onClick={() => void handleSubmitSubmission(submissionId)}
                                >
                                  Turn in
                                </button>
                              )}
                            </>
                          )}
                          {isLearner
                            && item.submission?.status === 'SUBMITTED'
                            && isAssignmentAcceptingSubmissions(item)
                            && typeof submissionId === 'number' && (
                            <button
                              className="btn btn-secondary"
                              type="button"
                              disabled={assignmentBusyId === submissionId}
                              onClick={() => void handleUnsubmitSubmission(submissionId)}
                            >
                              Unsubmit
                            </button>
                          )}
                          {canManageAssignments && (
                            <>
                              <button
                                className="btn btn-secondary"
                                type="button"
                                onClick={() => handleStartAssignmentEdit(item)}
                              >
                                Edit assignment
                              </button>
                              <label className="btn assignment-file-button">
                                Add instructions
                                <input
                                  type="file"
                                  accept=".pdf,.jpg,.jpeg,.png,.docx,.pptx,.zip"
                                  multiple
                                  aria-label={`Add instruction files for ${item.title}`}
                                  disabled={assignmentBusyId === item.assignment_id}
                                  onChange={(event) => {
                                    const selected = Array.from(event.target.files ?? []);
                                    if (selected.length) {
                                      void handleUploadAssignmentAttachments(item.assignment_id, selected);
                                    }
                                    event.target.value = '';
                                  }}
                                />
                              </label>
                              <button
                                className="btn btn-primary"
                                type="button"
                                disabled={assignmentBusyId === item.assignment_id}
                                onClick={() => void handleLoadSubmissions(item.assignment_id)}
                              >
                                {hasLoadedSubmissions
                                  ? `Refresh submissions${submissions.length ? ` (${submissions.length})` : ''}`
                                  : 'View student submissions'}
                              </button>
                            </>
                          )}
                        </div>
                      </header>

                      {editingAssignmentId === item.assignment_id && (
                        <form
                          className="assignment-edit-form"
                          aria-label={`Edit ${item.title}`}
                          onSubmit={(event) => {
                            event.preventDefault();
                            void handleSaveAssignmentEdit();
                          }}
                        >
                          <label className="field">
                            <span className="field-label">Assignment title</span>
                            <input
                              className="input"
                              value={editAssignmentTitle}
                              onChange={(event) => setEditAssignmentTitle(event.target.value)}
                              maxLength={200}
                              required
                            />
                          </label>
                          <label className="field">
                            <span className="field-label">Instructions</span>
                            <textarea
                              className="textarea"
                              value={editAssignmentDescription}
                              onChange={(event) => setEditAssignmentDescription(event.target.value)}
                              rows={3}
                            />
                          </label>
                          <div className="assignment-edit-fields">
                            <label className="field">
                              <span className="field-label">Due date</span>
                              <input
                                className="input"
                                type="datetime-local"
                                value={editAssignmentDeadline}
                                onChange={(event) => setEditAssignmentDeadline(event.target.value)}
                                required
                              />
                            </label>
                            <label className="field">
                              <span className="field-label">Total points</span>
                              <input
                                className="input"
                                type="number"
                                min="0.01"
                                step="0.01"
                                value={editAssignmentTotalMarks}
                                onChange={(event) => setEditAssignmentTotalMarks(event.target.value)}
                                required
                              />
                            </label>
                            <label className="field">
                              <span className="field-label">Visibility</span>
                              <select
                                className="input"
                                value={editAssignmentStatus}
                                onChange={(event) => setEditAssignmentStatus(
                                  event.target.value as 'DRAFT' | 'PUBLISHED' | 'CLOSED' | 'ARCHIVED'
                                )}
                              >
                                <option value="PUBLISHED">Published</option>
                                <option value="DRAFT">Draft</option>
                                <option value="CLOSED">Closed</option>
                                <option value="ARCHIVED">Archived</option>
                              </select>
                            </label>
                          </div>
                          <div className="assignment-edit-actions">
                            <button
                              className="btn btn-primary"
                              type="submit"
                              disabled={assignmentBusyId === item.assignment_id}
                            >
                              Save changes
                            </button>
                            <button
                              className="btn btn-secondary"
                              type="button"
                              onClick={() => setEditingAssignmentId(null)}
                            >
                              Cancel
                            </button>
                          </div>
                        </form>
                      )}

                      {(item.attachments ?? []).length > 0 && (
                        <div className="assignment-resource-section">
                          <h4>Instructions and materials</h4>
                          <div className="assignment-file-list">
                            {(item.attachments ?? []).map((file) => (
                              <button
                                className="assignment-file-link"
                                type="button"
                                key={file.file_id}
                                onClick={() => void handleDownloadAssignmentAttachment(item.assignment_id, file)}
                              >
                                {file.file_name}
                                <span>{Math.ceil(file.file_size / 1024)} KB</span>
                              </button>
                            ))}
                          </div>
                        </div>
                      )}

                      {isLearner && (
                        <div className="assignment-student-work">
                          {!isAssignmentAcceptingSubmissions(item) && (
                            <span className="assignment-deadline-note">
                              {item.deadline && Date.parse(item.deadline) < Date.now()
                                ? 'The submission deadline has passed.'
                                : 'Submissions are not currently available.'}
                            </span>
                          )}
                          {(item.submission?.files ?? []).length > 0 && (
                            <>
                              <strong>Your work</strong>
                              <div className="assignment-file-list">
                                {(item.submission?.files ?? []).map((file) => (
                                  <div className="assignment-file-item" key={file.file_id}>
                                    <button
                                      className="assignment-file-link"
                                      type="button"
                                      onClick={() => {
                                        if (typeof submissionId === 'number') {
                                          void handleDownloadSubmissionFile(submissionId, file);
                                        }
                                      }}
                                    >
                                      {file.file_name}
                                      <span>{Math.ceil(file.file_size / 1024)} KB</span>
                                    </button>
                                    {item.submission?.status === 'UNSUBMITTED'
                                      && isAssignmentAcceptingSubmissions(item)
                                      && typeof submissionId === 'number' && (
                                      <button
                                        className="btn btn-sm"
                                        type="button"
                                        disabled={assignmentBusyId === submissionId}
                                        onClick={() => void handleRemoveSubmissionFile(submissionId, file.file_id)}
                                      >
                                        Remove
                                      </button>
                                    )}
                                  </div>
                                ))}
                              </div>
                            </>
                          )}
                          {item.submission?.status === 'SUBMITTED' && (
                            <span className="assignment-integrity">
                              Submission integrity: {item.submission.wax_seal_signature_valid ? 'verified' : 'unverified'}
                            </span>
                          )}
                          {item.submission?.status === 'GRADED' && (
                            <div className="assignment-grade-result">
                              <strong>Grade: {item.submission.marks_obtained ?? '—'} / {item.total_marks}</strong>
                              {item.submission.feedback && <p>{item.submission.feedback}</p>}
                            </div>
                          )}
                        </div>
                      )}

                      {canManageAssignments && hasLoadedSubmissions && (
                        <section className="assignment-submissions" aria-label={`Submissions for ${item.title}`}>
                          <div className="assignment-submissions-heading">
                            <div>
                              <h4>Student work</h4>
                              <p>
                                {needsGradingCount} to grade · {notTurnedInCount} not turned in.
                                Scores are out of {item.total_marks} points.
                              </p>
                            </div>
                            <span className="assignment-submission-count">
                              {returnedCount} turned in
                            </span>
                          </div>
                          {submissions.length === 0 ? (
                            <p className="assignment-empty">
                              No students are enrolled in this course yet.
                            </p>
                          ) : (
                            <div className="submission-list">
                              {submissions.map((submission) => {
                                const submissionKey = submission.submission_id ?? submission.student_id;
                                return (
                                <article className="submission-card" key={submission.student_id}>
                                  <div className="submission-card-heading">
                                    <div>
                                      <h5>
                                        {submission.full_name || submission.username || `Student ${submission.student_id}`}
                                      </h5>
                                      <span className="submission-timestamp">
                                        {submission.status === 'UNSUBMITTED'
                                          ? 'Work has not been turned in'
                                          : `Turned in ${submission.submitted_at
                                            ? new Date(submission.submitted_at).toLocaleString()
                                            : '—'}`}
                                      </span>
                                    </div>
                                    <span className={`assignment-status status-${submission.status.toLowerCase()}`}>
                                      {submission.status === 'GRADED'
                                        ? 'Graded'
                                        : submission.status === 'SUBMITTED'
                                          ? 'Needs grading'
                                          : 'Not turned in'}
                                    </span>
                                  </div>

                                  {submission.status !== 'UNSUBMITTED' && (
                                    <div className="submission-files">
                                      <strong>Attached work</strong>
                                      {(submission.files ?? []).length === 0 ? (
                                        <span className="submission-timestamp">No files are attached.</span>
                                      ) : (
                                        (submission.files ?? []).map((file) => (
                                          <button
                                            className="assignment-file-link"
                                            type="button"
                                            key={file.file_id}
                                            disabled={typeof submission.submission_id !== 'number'}
                                            onClick={() => {
                                              if (typeof submission.submission_id === 'number') {
                                                void handleDownloadSubmissionFile(submission.submission_id, file);
                                              }
                                            }}
                                          >
                                            {file.file_name}
                                            <span>{Math.ceil(file.file_size / 1024)} KB</span>
                                          </button>
                                        ))
                                      )}
                                      {(submission.files ?? []).length > 1
                                        && typeof submission.submission_id === 'number' && (
                                        <button
                                          className="btn btn-sm"
                                          type="button"
                                          onClick={() => {
                                            if (typeof submission.submission_id === 'number') {
                                              void handleDownloadSubmission(submission.submission_id);
                                            }
                                          }}
                                        >
                                          Download all as ZIP
                                        </button>
                                      )}
                                    </div>
                                  )}

                                  {submission.status === 'GRADED' ? (
                                    <div className="assignment-grade-result">
                                      <strong>Grade: {submission.marks_obtained ?? '—'} / {item.total_marks}</strong>
                                      {submission.feedback && <p>{submission.feedback}</p>}
                                    </div>
                                  ) : submission.status === 'SUBMITTED' ? (
                                    <div className="submission-grade-panel">
                                      <h5>Grade this submission</h5>
                                      {!submission.wax_seal_signature_valid && (
                                        <p className="assignment-integrity">
                                          {submission.legacy_override_available
                                            ? 'Integrity evidence is unavailable for this older submission. Review the files before grading.'
                                            : 'Submission integrity could not be verified.'}
                                        </p>
                                      )}
                                      {!submission.wax_seal_signature_valid && submission.legacy_override_available && (
                                        <>
                                          <label className="assignment-override">
                                            <input
                                              type="checkbox"
                                              checked={legacyOverrideChecks[submissionKey] ?? false}
                                              onChange={(event) => setLegacyOverrideChecks((current) => ({
                                                ...current,
                                                [submissionKey]: event.target.checked,
                                              }))}
                                            />
                                            I reviewed the files and approve grading without original integrity evidence.
                                          </label>
                                          {legacyOverrideChecks[submissionKey] && (
                                            <label className="field">
                                              <span className="field-label">Reason for accepting this submission</span>
                                              <textarea
                                                className="textarea"
                                                value={legacyOverrideReasons[submissionKey] ?? ''}
                                                onChange={(event) => setLegacyOverrideReasons((current) => ({
                                                  ...current,
                                                  [submissionKey]: event.target.value,
                                                }))}
                                                placeholder="Explain the reason (at least 10 characters)"
                                                rows={2}
                                              />
                                            </label>
                                          )}
                                        </>
                                      )}
                                      <div className="submission-grade-form">
                                        <label className="field">
                                          <span className="field-label">Score (out of {item.total_marks})</span>
                                          <input
                                            className="input"
                                            type="number"
                                            min="0"
                                            max={item.total_marks}
                                            step="0.01"
                                            value={gradeMarks[submissionKey] ?? ''}
                                            onChange={(event) => setGradeMarks((current) => ({
                                              ...current,
                                              [submissionKey]: event.target.value,
                                            }))}
                                          />
                                        </label>
                                        <label className="field">
                                          <span className="field-label">Feedback (optional)</span>
                                          <textarea
                                            className="textarea"
                                            value={gradeFeedback[submissionKey] ?? ''}
                                            onChange={(event) => setGradeFeedback((current) => ({
                                              ...current,
                                              [submissionKey]: event.target.value,
                                            }))}
                                            placeholder="Write feedback for the student"
                                            rows={2}
                                          />
                                        </label>
                                        <button
                                          className="btn btn-primary"
                                          type="button"
                                          disabled={
                                            assignmentBusyId === submission.submission_id
                                            || (
                                              !submission.wax_seal_signature_valid
                                              && (
                                                !submission.legacy_override_available
                                                || !legacyOverrideChecks[submissionKey]
                                                || (legacyOverrideReasons[submissionKey] ?? '').trim().length < 10
                                              )
                                            )
                                          }
                                          onClick={() => void handleGradeSubmission(submission, item.total_marks)}
                                        >
                                          Save grade
                                        </button>
                                      </div>
                                    </div>
                                  ) : (
                                    <p className="assignment-empty">
                                      The student can add files and turn in the work before the deadline.
                                    </p>
                                  )}
                                </article>
                                );
                              })}
                            </div>
                          )}
                        </section>
                      )}
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      )}

      {/* ====================================================================
          TAB 3: SYLLABUS COVERAGE
          ==================================================================== */}
      {activeTab === 'syllabus' && (
        <div className="stack">
          <section className="panel" aria-labelledby="coverage-title">
            <div className="panel-head" style={{ alignItems: 'flex-end' }}>
              <div>
                <h2 id="coverage-title" className="panel-title" style={{ fontSize: '2.2rem' }}>Syllabus coverage</h2>
                <p className="panel-note num">
                  {completedTopics.length} of {allTopics.length} topics · {coveredHours} of {totalHours} lecture hours
                </p>
              </div>
              <span className="stat-value" style={{ marginTop: 0 }}>
                {progressPercent === null ? '–' : <>{progressPercent}<span className="stat-unit">%</span></>}
              </span>
            </div>

            {/* One track per unit, as long as the unit's hours */}
            <ul className="rows">
              {course.units.map((unit) => {
                const unitHours = unit.topics.reduce((s, t) => s + t.durationHours, 0);
                const unitDone = unit.topics.filter((t) => t.isCompleted).reduce((s, t) => s + t.durationHours, 0);
                return (
                  <li key={unit.title} className="row" style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) minmax(120px, 2fr) 72px', alignItems: 'center' }}>
                    <span className="row-title" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{unit.title}</span>
                    <div className="bar" aria-hidden="true">
                      <div className="bar-fill" style={{ width: unitHours > 0 ? `${(unitDone / unitHours) * 100}%` : '0%' }} />
                    </div>
                    <span className="num muted" style={{ textAlign: 'right', fontSize: '0.82rem' }}>{unitDone} / {unitHours} h</span>
                  </li>
                );
              })}
            </ul>
          </section>

          {/* Topic-by-Topic Checklist */}
          <section className="panel" aria-labelledby="topics-title">
            <div className="panel-head">
              <h2 id="topics-title" className="panel-title" style={{ fontSize: '1.4rem' }}>Topics</h2>
              {session?.canEditGrades() && <span className="panel-note">Tick a topic once it's been taught</span>}
            </div>
            {allTopics.length === 0 ? (
              <p className="muted">This course has no syllabus topics yet.</p>
            ) : (
              <ul className="rows">
                {allTopics.map((topic) => (
                  <li key={topic.id} className="row">
                    <div className="row-main">
                      <span className="row-title">{topic.title}</span>
                      <span className="row-meta">
                        {topic.learningObjectives.join(', ')} · {topic.durationHours} h
                      </span>
                    </div>
                    <div className="row-end">
                      <span className="row-meta" style={{ marginTop: 0, color: topic.isCompleted ? 'var(--text)' : undefined }}>
                        {topic.isCompleted ? 'Covered' : 'Not yet covered'}
                      </span>
                      {session?.canEditGrades() ? (
                        <button
                          type="button"
                          className="btn btn-ghost btn-sm btn-icon"
                          onClick={() => handleToggleTopic(topic.id)}
                          aria-pressed={topic.isCompleted}
                          aria-label={`Mark "${topic.title}" as ${topic.isCompleted ? 'not covered' : 'covered'}`}
                          style={{ color: topic.isCompleted ? 'var(--data)' : 'var(--muted)' }}
                        >
                          {topic.isCompleted ? <CheckCircle2 size={18} aria-hidden="true" /> : <Circle size={18} aria-hidden="true" />}
                        </button>
                      ) : (
                        <span style={{ display: 'inline-flex', color: topic.isCompleted ? 'var(--data)' : 'var(--control)' }} aria-hidden="true">
                          {topic.isCompleted ? <CheckCircle2 size={18} /> : <Circle size={18} />}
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

      {/* ====================================================================
          TAB 4: ATTENDANCE (SAVED ON A DAILY BASIS)
          ==================================================================== */}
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

            return (
              <>
                <div className="page-head" style={{ marginBottom: 0 }}>
                  <div>
                    <h2 className="section-title" style={{ marginBottom: 0 }}>Daily attendance</h2>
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
                    {(chronologicalSessions.length > 0 || session?.canEditGrades()) && (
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
                        {session?.canEditGrades() && selectedClassIndex === -1 && (
                          <option value={attendanceDate}>
                            Class {chronologicalSessions.length + 1} (new)
                          </option>
                        )}
                        {session?.canEditGrades() && selectedClassIndex >= 0 && !isTodayRecorded && (
                          <option value={todayDate}>
                            Class {chronologicalSessions.length + 1} (new)
                          </option>
                        )}
                      </select>
                    )}
                    {session?.canEditGrades() ? (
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
                {attendanceFeedback && <p className="notice" role="status">{attendanceFeedback}</p>}

                <div className="panel" style={{ paddingTop: '8px', paddingBottom: '8px' }}>
                  <div className="table-wrap">
                    <table className="table" style={{ minWidth: '680px' }}>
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
                        {(gradebook?.students || []).map((student) => {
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
                                {session?.canEditGrades() ? (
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
                        {gradebook?.students.length === 0 && (
                          <tr><td colSpan={6} className="muted">No students are enrolled in this course.</td></tr>
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </>
            );
          })()}
        </div>
      )}

      {/* ====================================================================
          TAB 5: GRADEBOOK (COURSE ASSESSMENT MARKS — NOT DAILY)
          ==================================================================== */}
      {activeTab === 'grades' && (
        <div className="stack">
          <div className="page-head" style={{ marginBottom: 0 }}>
            <div>
              <h2 className="section-title" style={{ marginBottom: 0 }}>Gradebook</h2>
              <p className="page-sub">
                Course assessment marks and grading breakdown
              </p>
            </div>
            <div className="page-actions">
              <button className="btn btn-secondary btn-sm" onClick={() => setShowAIInsights(!showAIInsights)} aria-expanded={showAIInsights}>
                {showAIInsights ? 'Hide AI summary' : 'AI summary'}
              </button>
              {session?.canEditGrades() && (
                <>
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => setIsDistributionModalOpen(true)}
                    title="Configure marks distribution for this course"
                    style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}
                  >
                    <Sliders size={14} />
                    Distribution
                  </button>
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
          {gradebookFeedback && <p className="notice" role="status">{gradebookFeedback}</p>}

          {/* AI summary, built from the same rows as the table */}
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

          {(() => {
            const attDist = activeDistribution.find((d) => d.name.toLowerCase() === 'attendance');
            const nonAttDistribution = activeDistribution.filter((d) => d.name.toLowerCase() !== 'attendance');
            const distributionSum = activeDistribution.reduce((acc, item) => acc + item.total_marks, 0);

            return (
              <div className="panel" style={{ paddingTop: '8px', paddingBottom: '8px' }}>
                <div className="table-wrap">
                  <table className="table" style={{ minWidth: '720px' }}>
                    <thead>
                      <tr>
                        <th style={{ width: '48px' }}>Roll</th>
                        <th>Student</th>
                        {attDist && (
                          <th className="num">
                            {attDist.name}{' '}
                            <span className="muted" style={{ fontWeight: 400 }}>
                              /{attDist.total_marks}
                            </span>
                          </th>
                        )}
                        {nonAttDistribution.map((item) => (
                          <th className="num" key={item.name}>
                            {item.name}{' '}
                            <span className="muted" style={{ fontWeight: 400 }}>
                              /{item.total_marks}
                            </span>
                          </th>
                        ))}
                        <th className="num">Total /{distributionSum}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(gradebook?.students || []).map((student) => {
                        const attendancePercent = student.attendance_percent;
                        const compAtt = attDist && (gradebook?.classes_held ?? 0) > 0 && attendancePercent !== null
                          ? Math.round(((attendancePercent / 100) * attDist.total_marks) * 10) / 10
                          : 0;

                        let rowTotal = 0;
                        if (attDist) {
                          const attMark = getStudentMark(student.marks, attDist.name);
                          const attDraft = markDrafts[`${student.student_id}:${attDist.name}`];
                          if (attDraft !== undefined && attDraft.trim() !== '') {
                            rowTotal += Number(attDraft) || 0;
                          } else if (attMark) {
                            rowTotal += Number(attMark.marks_obtained) || 0;
                          } else {
                            rowTotal += compAtt;
                          }
                        }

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
                                  {session?.canEditGrades() ? (
                                    <div style={{ display: 'inline-flex', flexDirection: 'column', alignItems: 'flex-end' }}>
                                      <input
                                        className="input"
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
                      {gradebook?.students.length === 0 && (
                        <tr><td colSpan={3 + (attDist ? 1 : 0) + nonAttDistribution.length} className="muted">No students are enrolled in this course.</td></tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })()}
        </div>
      )}

      {/* ====================================================================
          TAB 5: PEOPLE (ROSTER)
          ==================================================================== */}
      {activeTab === 'people' && (
        <div className="stack">
          {/* Instructors & Faculty */}
          <section className="panel" aria-labelledby="teachers-title">
            <div className="panel-head" style={{ marginBottom: '4px' }}>
              <h2 id="teachers-title" className="panel-title" style={{ fontSize: '1.85rem' }}>Teacher</h2>
            </div>
            <ul className="rows">
              <li className="row">
                <div className="post-author">
                  <span className="avatar avatar-lg" style={{ backgroundColor: getPersonTint(course.instructor) }} aria-hidden="true">
                    {getInitials(course.instructor)}
                  </span>
                  <div>
                    <span className="row-title">{course.instructor}</span>
                    <span className="row-meta">Course teacher</span>
                  </div>
                </div>
                <button className="btn btn-secondary btn-sm" onClick={() => alert(`Contacting ${course.instructor}`)}>
                  Message
                </button>
              </li>
            </ul>
          </section>

          {/* Classmates & Batch Roster */}
          <section className="panel" aria-labelledby="students-title">
            <div className="panel-head" style={{ marginBottom: '4px' }}>
              <h2 id="students-title" className="panel-title" style={{ fontSize: '1.85rem' }}>Students</h2>
              <span className="panel-note num">
                {(course.enrolledStudents?.length ?? 0) < course.studentsCount
                  ? `Showing ${course.enrolledStudents?.length ?? 0} of ${course.studentsCount} enrolled`
                  : `${course.studentsCount} enrolled`}
              </span>
            </div>

            {(course.enrolledStudents && course.enrolledStudents.length > 0) ? (
              <ul className="rows">
                {course.enrolledStudents.map((stud) => {
                  const isCurrentUser = session?.email.toLowerCase() === stud.email.toLowerCase();
                  const isCR = stud.email.includes('.cr@');
                  return (
                    <li key={stud.email} className="row">
                      <div className="post-author">
                        <span className="avatar avatar-lg" style={{ backgroundColor: getPersonTint(stud.name) }} aria-hidden="true">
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

                      {isCR && !isCurrentUser && (
                        <button className="btn btn-secondary btn-sm" onClick={() => alert('Opening CR Coordination Chat')}>
                          Message CR
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : (
              <p className="muted">No students have joined yet. Share the class code to let them in.</p>
            )}
          </section>
        </div>
      )}

      {/* ====================================================================
          TAB 6: AI STUDIO (INTEGRATED INSIDE COURSE PANEL)
          1. Draft AI Lecture Plan (Teacher Only)
          2. Formative 10-Question Quiz Engine (Teacher Only)
          3. Slide and Lecture Summarizer (Available for Students & Teachers)
          ==================================================================== */}
      {activeTab === 'aistudio' && (
        <div className="stack">
          {/* Tools 1 & 2 Grid (Rendered strictly for Course Teachers / Faculty) */}
          {isTeacher && (
            <div className="split">
              {/* Tool 1: Draft AI Lecture Plan */}
              <section className="panel" aria-labelledby="plan-title">
                <h2 id="plan-title" className="panel-title" style={{ fontSize: '1.25rem', marginBottom: '4px' }}>Lecture plan</h2>
                <p className="panel-desc" style={{ marginTop: 0 }}>
                  Drafts a timed lesson plan with class activities from the syllabus outcomes for one topic.
                </p>

                <label className="field" style={{ marginBottom: '14px' }}>
                  <span className="field-label">Lecture topic</span>
                  <input
                    className="input"
                    type="text"
                    name="plan-topic"
                    autoComplete="off"
                    value={planTopic}
                    onChange={(e) => setPlanTopic(e.target.value)}
                  />
                </label>

                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                  <button className="btn btn-primary btn-sm" disabled={isGeneratingPlan} onClick={handleGeneratePlan}>
                    {isGeneratingPlan ? 'Drafting…' : 'Draft lecture plan'}
                  </button>

                  {generatedPlan && canPostAnnouncement && (
                    <button className="btn btn-secondary btn-sm" onClick={handlePublishPlanToStream}>
                      <Send size={13} aria-hidden="true" />
                      <span>Post to stream</span>
                    </button>
                  )}
                </div>

                <div aria-live="polite">
                  {planPublished && (
                    <p className="notice notice-positive" style={{ marginTop: '12px' }}>
                      Posted to the stream and sent to Discord.
                    </p>
                  )}
                </div>

                {generatedPlan && (
                  <div style={{ marginTop: '16px', padding: '14px 16px', backgroundColor: 'var(--color-surface-sunken)', borderRadius: 'var(--radius-control)', fontSize: '0.84rem', whiteSpace: 'pre-line', lineHeight: 1.6 }}>
                    {generatedPlan}
                  </div>
                )}
              </section>

              {/* Tool 2: Formative 10-Question Quiz Engine */}
              <section className="panel" aria-labelledby="quiz-title">
                <h2 id="quiz-title" className="panel-title" style={{ fontSize: '1.25rem', marginBottom: '4px' }}>10-question quiz</h2>
                <p className="panel-desc" style={{ marginTop: 0 }}>
                  Writes 10 multiple-choice questions with an answer key, graded automatically when students submit.
                </p>

                <label className="field" style={{ marginBottom: '14px' }}>
                  <span className="field-label">Unit or quiz topic</span>
                  <input
                    className="input"
                    type="text"
                    name="quiz-topic"
                    autoComplete="off"
                    value={quizTopic}
                    onChange={(e) => setQuizTopic(e.target.value)}
                  />
                </label>

                <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
                  <button className={`btn btn-sm ${generatedQuiz ? 'btn-secondary' : 'btn-primary'}`} disabled={isGeneratingQuiz} onClick={handleGenerateQuiz}>
                    {isGeneratingQuiz ? 'Writing questions…' : generatedQuiz ? 'Write again' : 'Write quiz'}
                  </button>

                  {generatedQuiz && (
                    <button className="btn btn-primary btn-sm" onClick={handleAssignQuiz}>
                      Assign to classwork
                    </button>
                  )}
                </div>

                <div aria-live="polite">
                  {quizAssigned && (
                    <p className="notice notice-positive" style={{ marginTop: '12px' }}>
                      Quiz added to Classwork with automatic grading.
                    </p>
                  )}
                </div>

                {generatedQuiz && (
                  <ol style={{ marginTop: '16px', maxHeight: '320px', overflowY: 'auto', overscrollBehavior: 'contain', paddingLeft: '20px', display: 'flex', flexDirection: 'column', gap: '12px', fontSize: '0.82rem' }}>
                    {generatedQuiz.map((item, idx) => (
                      <li key={idx}>
                        <span style={{ fontWeight: 500 }}>{item.q}</span>
                        <ul style={{ listStyle: 'none', margin: '4px 0', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '2px 12px' }}>
                          {item.options.map((opt, optIdx) => (
                            <li key={optIdx} style={{ color: optIdx === item.answer ? 'var(--text)' : 'var(--muted)', fontWeight: optIdx === item.answer ? 500 : 400 }}>
                              {String.fromCharCode(65 + optIdx)}. {opt}{optIdx === item.answer && ' (answer)'}
                            </li>
                          ))}
                        </ul>
                        <span className="muted" style={{ fontSize: '0.74rem' }}>{item.explanation}</span>
                      </li>
                    ))}
                  </ol>
                )}
              </section>
            </div>
          )}

          {/* Tool 3: Slide & Lecture Summarizer (Available for Students, removed for Teacher context) */}
          {!isTeacher && (
            <section className="panel" aria-labelledby="summary-title">
              <h2 id="summary-title" className="panel-title" style={{ fontSize: '1.4rem', marginBottom: '4px' }}>Lecture summary</h2>
              <p className="panel-desc" style={{ marginTop: 0 }}>
                Turns a {course.code} slide deck into revision notes: key takeaways, terms and what the exam focuses on.
              </p>

              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '20px', alignItems: 'start' }}>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', maxWidth: '400px' }}>
                  <label className="field">
                    <span className="field-label">Slide deck</span>
                    <select className="select" value={slideDeck} onChange={(e) => setSlideDeck(e.target.value)}>
                      <option value={`${course.code} Lecture 01-04: Software Architecture & Requirements`}>
                        {course.code} Lecture 01-04: Software Architecture & Requirements
                      </option>
                      <option value={`${course.code} Lecture 05-08: GoF Creational & Structural Patterns`}>
                        {course.code} Lecture 05-08: GoF Creational & Structural Patterns
                      </option>
                      <option value={`${course.code} Lecture 09-12: Behavioral Patterns & State Machines`}>
                        {course.code} Lecture 09-12: Behavioral Patterns & State Machines
                      </option>
                      <option value={`${course.code} Lecture 13-15: Database Transactions & ACID Boundaries`}>
                        {course.code} Lecture 13-15: Database Transactions & ACID Boundaries
                      </option>
                    </select>
                  </label>

                  <button className="btn btn-primary" disabled={isGeneratingSummary} onClick={handleGenerateSummary} style={{ alignSelf: 'flex-start' }}>
                    {isGeneratingSummary ? 'Summarising…' : 'Summarise deck'}
                  </button>
                </div>

                <div>
                  {generatedSummary ? (
                    <div style={{ padding: '16px', backgroundColor: 'var(--color-surface-sunken)', borderRadius: 'var(--radius-card)' }}>
                      <div className="panel-head">
                        <h3 className="panel-title" style={{ fontSize: '1.1rem' }}>{slideDeck}</h3>
                        <button onClick={handleCopySummary} className="btn btn-ghost btn-sm">
                          {copiedSummary ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                          <span aria-live="polite">{copiedSummary ? 'Copied' : 'Copy notes'}</span>
                        </button>
                      </div>

                      <p style={{ fontSize: '0.85rem', marginBottom: '14px', maxWidth: '72ch' }}>{generatedSummary.overview}</p>

                      <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '4px' }}>Key takeaways</h4>
                      <ul style={{ paddingLeft: '18px', fontSize: '0.82rem', lineHeight: 1.55, marginBottom: '14px' }}>
                        {generatedSummary.keyTakeaways.map((item, idx) => (
                          <li key={idx} style={{ marginBottom: '4px' }}>{item}</li>
                        ))}
                      </ul>

                      <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '4px' }}>For the exam</h4>
                      <ul style={{ paddingLeft: '18px', fontSize: '0.82rem', lineHeight: 1.55, marginBottom: '14px' }}>
                        {generatedSummary.examFocus.map((f, idx) => (
                          <li key={idx} style={{ marginBottom: '4px' }}>{f}</li>
                        ))}
                      </ul>

                      <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '6px' }}>Terms</h4>
                      <dl style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '8px' }}>
                        {generatedSummary.definitions.map((d, idx) => (
                          <div key={idx} style={{ padding: '10px 12px', backgroundColor: 'var(--surface)', borderRadius: 'var(--radius-control)', fontSize: '0.78rem' }}>
                            <dt style={{ fontWeight: 500 }}>{d.term}</dt>
                            <dd className="muted">{d.definition}</dd>
                          </div>
                        ))}
                      </dl>
                    </div>
                  ) : (
                    <p style={{ padding: '16px', border: '1px dashed var(--control)', borderRadius: 'var(--radius-card)', color: 'var(--muted)', fontSize: '0.88rem' }}>
                      Pick a deck and choose <strong style={{ color: 'var(--text)', fontWeight: 500 }}>Summarise deck</strong>. Your notes appear here.
                    </p>
                  )}
                </div>
              </div>
            </section>
          )}
        </div>
      )}
      </div>

      {/* Join Course Modal (for student accounts) */}
      <JoinCourseModal
        isOpen={isJoinOpen}
        initialCode={course.cohortCode}
        onClose={() => setIsJoinOpen(false)}
        onJoined={(joinedCourse) => {
          onCourseUpdated(joinedCourse);
        }}
      />

      {/* Marks Distribution Configuration Modal (for teachers) */}
      {session?.canEditGrades() && course.courseId && (
        <MarksDistributionModal
          isOpen={isDistributionModalOpen}
          onClose={() => setIsDistributionModalOpen(false)}
          courseId={course.courseId}
          initialDistribution={activeDistribution}
          onSaved={(newDist) => {
            setActiveDistribution(newDist);
            setGradebookFeedback('Marks distribution updated successfully.');
          }}
        />
      )}
    </div>
  );
};
