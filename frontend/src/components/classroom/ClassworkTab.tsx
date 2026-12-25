import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, ClipboardList, Download, Eye, FileText, Paperclip, Pencil, Plus, Trash2, X } from 'lucide-react';
import api, {
  type BackendAssignment,
  type BackendAssignmentFile,
  type BackendSubmission,
  type BackendSubmissionHistoryEvent,
  type BackendTopic,
} from '../../services/api';
import { getInitials, getPersonTint } from '../../utils/courseTheme';
import {
  ATTACHMENT_ACCEPT,
  ATTACHMENT_TYPES_LABEL,
  MAX_ATTACHMENT_FILES,
  MAX_ATTACHMENT_FILE_MB,
  MAX_ATTACHMENT_TOTAL_MB,
  formatBytes,
  formatDue,
  formatRelative,
  stageFiles,
  toDateTimeLocal,
} from '../../utils/assignmentFormat';
import { AssignToField } from './AssignToField';
import { AttachmentPicker } from './AttachmentPicker';
import { FilePreview } from './FilePreview';
import { QuizPanel } from './QuizPanel';
import { MaterialsPanel } from './MaterialsPanel';
import { saveDownload } from '../../utils/fileDownload';
import { HoldButton } from '../ui/HoldButton';
import { ProgressButton } from '../ui/ProgressButton';

const ASSIGNMENTS_PAGE_SIZE = 8;
const ROSTER_PAGE_SIZE = 15;

type Visibility = 'DRAFT' | 'PUBLISHED' | 'CLOSED' | 'ARCHIVED';
type Tone = 'neutral' | 'positive' | 'negative';
interface Feedback { text: string; tone: Tone }

interface Props {
  courseId?: number;
  assignments: BackendAssignment[];
  dataError: string | null;
  isLearner: boolean;
  canManage: boolean;
  topics: BackendTopic[];
  readOnly?: boolean;
  focusAssignmentId?: number;
  focusQuizId?: number;
  onMaterialsChanged?: () => void;
  onRefresh: () => Promise<void>;
}

const CREATE_KEY = -1;
const errorText = (error: unknown, fallback: string) => (error instanceof Error ? error.message : fallback);
const studentName = (submission: BackendSubmission) => (
  submission.full_name || submission.username || `Student ${submission.student_id}`
);
const recipientsLabel = ({ student_ids }: BackendAssignment) => (
  student_ids ? ` · For ${student_ids.length} ${student_ids.length === 1 ? 'student' : 'students'}` : ''
);
const sameStudents = (left: number[] | null, right: number[] | null) => (
  left === right
  || (left !== null && right !== null && left.length === right.length && left.every((id) => right.includes(id)))
);
const announceGradebookChange = () => window.dispatchEvent(new Event('classoverflow:gradebook-updated'));
const ROSTER_ORDER: Record<BackendSubmission['status'], number> = { SUBMITTED: 0, UNSUBMITTED: 1, GRADED: 2 };
const assignmentStatusPill = (status: string | undefined) => {
  if (status === 'PUBLISHED') return { label: 'Published', tone: 'pill-positive' };
  if (status === 'CLOSED') return { label: 'Closed', tone: '' };
  if (status === 'ARCHIVED') return { label: 'Archived', tone: '' };
  return { label: 'Draft', tone: 'pill-warning' };
};

/** Graded, waiting and missing work as one bar at their true shares of the class. */
const TurnInBar: React.FC<{ graded: number; toGrade: number; missing: number }> = React.memo(({ graded, toGrade, missing }) => {
  const total = graded + toGrade + missing;
  const share = (count: number) => `${total ? (count / total) * 100 : 0}%`;
  return (
    <div
      className="turnin"
      role="img"
      aria-label={`${toGrade} to grade, ${graded} graded, ${missing} not turned in, of ${total} students`}
    >
      <div className="turnin-legend" aria-hidden="true">
        <span><i className="turnin-swatch is-tograde" />{toGrade} to grade</span>
        <span><i className="turnin-swatch is-graded" />{graded} graded</span>
        <span><i className="turnin-swatch is-missing" />{missing} not turned in</span>
      </div>
      <div className="turnin-track" aria-hidden="true">
        {toGrade > 0 && <span className="turnin-seg is-tograde" style={{ width: share(toGrade) }} />}
        {graded > 0 && <span className="turnin-seg is-graded" style={{ width: share(graded) }} />}
      </div>
    </div>
  );
});

const FileLink: React.FC<{
  file: BackendAssignmentFile;
  onPreview: () => void;
  onDownload: () => void;
  disabled?: boolean;
}> = React.memo(({
  file,
  onPreview,
  onDownload,
  disabled,
}) => (
  <div className="file-link-actions">
    <button
      className="file-row file-link"
      type="button"
      onClick={onPreview}
      disabled={disabled}
      aria-label={`Preview ${file.file_name}, ${formatBytes(file.file_size)}`}
      title={`Preview ${file.file_name}`}
    >
      <FileText size={16} aria-hidden="true" className="file-row-icon" />
      <span className="file-row-name truncate">{file.file_name}</span>
      <span className="file-row-meta num">{formatBytes(file.file_size)}</span>
      <Eye size={16} aria-hidden="true" className="file-row-icon" />
    </button>
    <button
      className="btn btn-ghost btn-sm btn-icon"
      type="button"
      onClick={onDownload}
      disabled={disabled}
      aria-label={`Download ${file.file_name}`}
      title={`Download ${file.file_name}`}
    >
      <Download size={16} aria-hidden="true" />
    </button>
  </div>
));

interface SubmissionHistoryDialogProps {
  studentName: string;
  totalMarks: number;
  events: BackendSubmissionHistoryEvent[];
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onPreviewFile: (version: number, fileIndex: number, fileName: string) => void;
  onDownloadFile: (version: number, fileIndex: number, fileName: string) => void;
  onClose: () => void;
}

const SubmissionHistoryDialog: React.FC<SubmissionHistoryDialogProps> = ({
  studentName,
  totalMarks,
  events,
  loading,
  error,
  onRetry,
  onPreviewFile,
  onDownloadFile,
  onClose,
}) => {
  const submissionsCount = events.filter((event) => event.event_type === 'SUBMITTED').length;
  return (
    <div className="modal-overlay" onClick={onClose}>
      <section
        className="modal submission-history-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="submission-history-title"
        onClick={(event) => event.stopPropagation()}
      >
        <button
          type="button"
          className="btn btn-ghost btn-sm btn-icon modal-close"
          aria-label="Close submission history"
          onClick={onClose}
        >
          <X size={18} aria-hidden="true" />
        </button>
        <h2 className="modal-title" id="submission-history-title">Submission history</h2>
        <p className="modal-desc">{studentName} · {submissionsCount} {submissionsCount === 1 ? 'submission' : 'submissions'}</p>
        {loading ? (
          <p role="status">Loading submission history…</p>
        ) : error ? (
          <p className="notice notice-negative" role="alert">
            {error}{' '}
            <button type="button" className="link-button" onClick={onRetry}>Retry</button>
          </p>
        ) : events.length === 0 ? (
          <p className="block-empty">No submission history is available.</p>
        ) : (
          <ol className="submission-history-list">
            {events.map((event, index) => {
              const previousGrade = event.event_type === 'GRADED'
                ? events.slice(0, index).reverse().find((item) => item.event_type === 'GRADED')
                : undefined;
              return (
                <li
                  className="submission-history-event"
                  key={`${event.version}-${event.event_type}-${event.event_at}`}
                >
                  <div className="submission-history-event-head">
                    <strong>
                      {event.event_type === 'SUBMITTED' ? `Submission ${event.version}` : 'Grade recorded'}
                    </strong>
                    {event.is_current && <span className="pill pill-positive">Current</span>}
                    {event.event_at && (
                      <time className="num" dateTime={event.event_at}>{formatDue(event.event_at)}</time>
                    )}
                  </div>
                  {event.event_type === 'SUBMITTED' ? (
                    event.files.length > 0 ? (
                      <ul className="submission-history-files">
                        {event.files.map((file, fileIndex) => (
                          <li key={`${file.file_name}-${fileIndex}`}>
                            <FileText size={14} aria-hidden="true" />
                            <span>{file.file_name}</span>
                            <span className="num">{formatBytes(file.file_size)}</span>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm btn-icon"
                              aria-label={`Preview ${file.file_name}`}
                              title={`Preview ${file.file_name}`}
                              onClick={() => onPreviewFile(event.version, file.file_index, file.file_name)}
                            >
                              <Eye size={15} aria-hidden="true" />
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm btn-icon"
                              aria-label={`Download ${file.file_name}`}
                              title={`Download ${file.file_name}`}
                              onClick={() => onDownloadFile(event.version, file.file_index, file.file_name)}
                            >
                              <Download size={15} aria-hidden="true" />
                            </button>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="submission-history-note">No files recorded.</p>
                    )
                  ) : (
                    <>
                      <p className="submission-history-grade num">
                        {previousGrade
                          ? `Grade changed from ${previousGrade.marks_obtained} to ${event.marks_obtained}`
                          : `Grade recorded: ${event.marks_obtained}`}
                        <span> / {totalMarks}</span>
                      </p>
                      {event.feedback && <p className="submission-history-note">{event.feedback}</p>}
                    </>
                  )}
                </li>
              );
            })}
          </ol>
        )}
        <div className="modal-actions">
          <button type="button" className="btn btn-primary" onClick={onClose}>Close</button>
        </div>
      </section>
    </div>
  );
};

export const ClassworkTab: React.FC<Props> = ({
  courseId,
  assignments,
  dataError,
  isLearner,
  canManage,
  topics,
  readOnly = false,
  focusAssignmentId,
  focusQuizId,
  onMaterialsChanged,
  onRefresh,
}) => {
  const [clock, setClock] = useState(Date.now());

  useEffect(() => {
    if (readOnly) {
      setIsComposerOpen(false);
      setEditingId(null);
    }
  }, [readOnly]);

  // New assignment
  const [isComposerOpen, setIsComposerOpen] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newDescription, setNewDescription] = useState('');
  const [newDeadline, setNewDeadline] = useState('');
  const [newNoDeadline, setNewNoDeadline] = useState(false);
  const [newTotalMarks, setNewTotalMarks] = useState('100');
  const [newFiles, setNewFiles] = useState<File[]>([]);
  const [creatingAs, setCreatingAs] = useState<'DRAFT' | 'PUBLISHED'>('PUBLISHED');
  const [uploadProgress, setUploadProgress] = useState<number | null>(null);
  const [newStudentIds, setNewStudentIds] = useState<number[] | null>(null);
  const titleInputRef = useRef<HTMLInputElement>(null);

  // Edit
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editDescription, setEditDescription] = useState('');
  const [editDeadline, setEditDeadline] = useState('');
  const [editNoDeadline, setEditNoDeadline] = useState(false);
  const [editTotalMarks, setEditTotalMarks] = useState('');
  const [editStatus, setEditStatus] = useState<Visibility>('PUBLISHED');
  const [editFiles, setEditFiles] = useState<File[]>([]);
  const [editStudentIds, setEditStudentIds] = useState<number[] | null>(null);

  // Messages live beside the thing they are about: key -1 is the new-assignment form.
  const [feedback, setFeedback] = useState<Record<number, Feedback>>({});
  const [busyId, setBusyId] = useState<number | null>(null);
  const [preview, setPreview] = useState<{
    fileName: string;
    blob?: Blob;
    sourceUrl?: string;
    onDownload?: () => void;
  } | null>(null);
  const [submissionHistory, setSubmissionHistory] = useState<{
    submissionId: number;
    assignmentId: number;
    studentName: string;
    totalMarks: number;
    events: BackendSubmissionHistoryEvent[];
    loading: boolean;
    error: string | null;
  } | null>(null);
  const historyRequestId = useRef(0);

  // Student work (teacher) — lazy-loaded per assignment when expanded, rather than N+1 upfront.
  const [submissionsById, setSubmissionsById] = useState<Record<number, BackendSubmission[]>>({});
  const [loadState, setLoadState] = useState<Record<number, 'loading' | 'error'>>({});
  const [rosterOpen, setRosterOpen] = useState<Record<number, boolean>>({});
  const [rosterVisibleCount, setRosterVisibleCount] = useState<Record<number, number>>({});
  const [visibleAssignmentsCount, setVisibleAssignmentsCount] = useState<number>(ASSIGNMENTS_PAGE_SIZE);
  const [collapsedAssignmentGroups, setCollapsedAssignmentGroups] = useState<Record<'current' | 'past', boolean>>({
    current: false,
    past: false,
  });
  const [selectedAssignmentId, setSelectedAssignmentId] = useState<number | null>(null);
  const handledCalendarAssignmentId = useRef<number | null>(null);
  const [gradeMarks, setGradeMarks] = useState<Record<number, string>>({});
  const [gradeFeedback, setGradeFeedback] = useState<Record<number, string>>({});
  const [regradingId, setRegradingId] = useState<number | null>(null);
  const [overrideChecks, setOverrideChecks] = useState<Record<number, boolean>>({});
  const [overrideReasons, setOverrideReasons] = useState<Record<number, string>>({});

  useEffect(() => {
    if (
      focusAssignmentId === undefined
      || handledCalendarAssignmentId.current === focusAssignmentId
      || !assignments.some((assignment) => assignment.assignment_id === focusAssignmentId)
    ) {
      return;
    }
    handledCalendarAssignmentId.current = focusAssignmentId;
    setVisibleAssignmentsCount(assignments.length);
    setCollapsedAssignmentGroups({ current: false, past: false });
    setSelectedAssignmentId(focusAssignmentId);
  }, [assignments, focusAssignmentId]);

  // Confirmations fade after a few seconds; problems stay until the next action replaces them.
  const say = (key: number, text: string, tone: Tone = 'neutral') => {
    setFeedback((current) => ({ ...current, [key]: { text, tone } }));
    if (tone !== 'negative') {
      window.setTimeout(() => setFeedback((current) => {
        if (current[key]?.text !== text) return current;
        const next = { ...current };
        delete next[key];
        return next;
      }), 6000);
    }
  };
  const clear = (key: number) => setFeedback((current) => {
    const next = { ...current };
    delete next[key];
    return next;
  });

  const isAccepting = (assignment: BackendAssignment) => (
    assignment.status === 'PUBLISHED'
    && (!assignment.deadline || Date.parse(assignment.deadline) >= clock)
  );

  // Re-render when the next deadline passes, so Turn in disappears on time.
  useEffect(() => {
    const nextDeadline = assignments
      .map((assignment) => (assignment.deadline ? Date.parse(assignment.deadline) : NaN))
      .filter((deadline) => Number.isFinite(deadline) && deadline > clock)
      .sort((left, right) => left - right)[0];
    if (nextDeadline === undefined) return;
    const timeout = window.setTimeout(() => setClock(Date.now()), Math.max(0, nextDeadline - clock + 1));
    return () => window.clearTimeout(timeout);
  }, [assignments, clock]);

  const loadSubmissions = useCallback(async (assignmentId: number) => {
    setLoadState((current) => ({ ...current, [assignmentId]: 'loading' }));
    try {
      const rows = await api.listAssignmentSubmissions(assignmentId);
      setSubmissionsById((current) => ({ ...current, [assignmentId]: rows }));
      setLoadState((current) => {
        const next = { ...current };
        delete next[assignmentId];
        return next;
      });
    } catch {
      setLoadState((current) => ({ ...current, [assignmentId]: 'error' }));
    }
  }, []);

  const toggleRoster = useCallback((assignmentId: number, currentlyOpen: boolean) => {
    const nextOpen = !currentlyOpen;
    setRosterOpen((current) => ({ ...current, [assignmentId]: nextOpen }));
    if (nextOpen && !submissionsById[assignmentId] && loadState[assignmentId] !== 'loading') {
      void loadSubmissions(assignmentId);
    }
  }, [submissionsById, loadState, loadSubmissions]);

  /* ---------------------------------------------------------------- create */

  const resetComposer = () => {
    setNewTitle('');
    setNewDescription('');
    setNewDeadline('');
    setNewNoDeadline(false);
    setNewTotalMarks('100');
    setNewFiles([]);
    setNewStudentIds(null);
  };

  const handleCreate = async (status: 'DRAFT' | 'PUBLISHED') => {
    const totalMarks = Number(newTotalMarks);
    if (!courseId || !newTitle.trim() || (!newNoDeadline && !newDeadline) || !Number.isFinite(totalMarks) || totalMarks <= 0) {
      say(CREATE_KEY, 'Add a title, choose a due-date option and enter a points value above zero.', 'negative');
      return;
    }
    if (!newNoDeadline && Date.parse(newDeadline) <= Date.now()) {
      say(CREATE_KEY, 'Choose a due date in the future.', 'negative');
      return;
    }
    if (newStudentIds?.length === 0) {
      say(CREATE_KEY, 'Choose at least one student, or assign it to everyone.', 'negative');
      return;
    }
    setBusyId(CREATE_KEY);
    setCreatingAs(status);
    clear(CREATE_KEY);
    let created: BackendAssignment;
    try {
      created = await api.createAssignment(courseId, {
        title: newTitle.trim(),
        description: newDescription.trim() || null,
        deadline: newNoDeadline ? null : new Date(newDeadline).toISOString(),
        total_marks: totalMarks,
        status,
        student_ids: newStudentIds,
      });
    } catch (error) {
      say(
        CREATE_KEY,
        errorText(error, status === 'DRAFT' ? 'Unable to save the draft. Try again.' : 'Unable to publish the assignment. Try again.'),
        'negative',
      );
      setBusyId(null);
      return;
    }

    const filesToUpload = newFiles;
    if (filesToUpload.length) {
      try {
        await api.uploadAssignmentAttachments(created.assignment_id, filesToUpload, setUploadProgress);
        say(
          CREATE_KEY,
          `${status === 'DRAFT' ? 'Draft saved' : 'Published'} with ${filesToUpload.length} attached ${filesToUpload.length === 1 ? 'file' : 'files'}.`,
          'positive',
        );
      } catch (error) {
        say(
          CREATE_KEY,
          `${status === 'DRAFT' ? 'Draft saved' : 'Published'}, but the files didn't upload: ${errorText(error, 'upload failed')}. Add them again from Edit.`,
          'negative',
        );
      }
    } else {
      say(CREATE_KEY, status === 'DRAFT' ? 'Draft saved.' : 'Published.', 'positive');
    }
    // Closed only now, so the button can show the upload. It closes after a failed upload
    // too: the assignment exists, and publishing again would create a second one.
    setUploadProgress(null);
    resetComposer();
    setIsComposerOpen(false);
    await onRefresh();
    setBusyId(null);
  };

  /* ------------------------------------------------------------------ edit */

  const startEdit = (assignment: BackendAssignment) => {
    setEditingId(assignment.assignment_id);
    setEditTitle(assignment.title);
    setEditDescription(assignment.description ?? '');
    setEditDeadline(toDateTimeLocal(assignment.deadline));
    setEditNoDeadline(assignment.deadline === null);
    setEditTotalMarks(String(assignment.total_marks));
    setEditFiles([]);
    setEditStudentIds(assignment.student_ids ?? null);
    setEditStatus(
      assignment.status === 'DRAFT' || assignment.status === 'CLOSED' || assignment.status === 'ARCHIVED'
        ? assignment.status
        : 'PUBLISHED',
    );
    clear(assignment.assignment_id);
  };

  const handleSaveEdit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (editingId === null) return;
    const assignmentId = editingId;
    const totalMarks = Number(editTotalMarks);
    if (!editTitle.trim() || (!editNoDeadline && !editDeadline) || !Number.isFinite(totalMarks) || totalMarks <= 0) {
      say(assignmentId, 'Add a title, choose a due-date option and enter a points value above zero.', 'negative');
      return;
    }
    const savedStudentIds = assignments.find((item) => item.assignment_id === assignmentId)?.student_ids ?? null;
    const recipientsChanged = !sameStudents(savedStudentIds, editStudentIds);
    if (recipientsChanged && editStudentIds?.length === 0) {
      say(assignmentId, 'Choose at least one student, or assign it to everyone.', 'negative');
      return;
    }
    setBusyId(assignmentId);
    try {
      await api.updateAssignment(assignmentId, {
        title: editTitle.trim(),
        description: editDescription.trim() || null,
        deadline: editNoDeadline ? null : new Date(editDeadline).toISOString(),
        total_marks: totalMarks,
        status: editStatus,
        ...(recipientsChanged ? { student_ids: editStudentIds } : {}),
      });
    } catch (error) {
      say(assignmentId, errorText(error, 'Unable to save the changes. Try again.'), 'negative');
      setBusyId(null);
      return;
    }
    if (recipientsChanged && submissionsById[assignmentId]) void loadSubmissions(assignmentId);
    announceGradebookChange();
    if (editFiles.length) {
      try {
        await api.uploadAssignmentAttachments(assignmentId, editFiles);
      } catch (error) {
        say(assignmentId, `Changes saved, but the files didn't upload: ${errorText(error, 'upload failed')}.`, 'negative');
        await onRefresh();
        setBusyId(null);
        return;
      }
    }
    say(
      assignmentId,
      editFiles.length ? `Changes saved and ${editFiles.length} ${editFiles.length === 1 ? 'file' : 'files'} added.` : 'Changes saved.',
      'positive',
    );
    setEditingId(null);
    setEditFiles([]);
    await onRefresh();
    setBusyId(null);
  };

  const handleDeleteAssignment = async (assignment: BackendAssignment) => {
    const assignmentId = assignment.assignment_id;
    setBusyId(assignmentId);
    try {
      await api.deleteAssignment(assignmentId);
      announceGradebookChange();
      await onRefresh();
    } catch (error) {
      say(assignmentId, errorText(error, 'Unable to delete the assignment. Try again.'), 'negative');
    } finally {
      setBusyId(null);
    }
  };

  const handleSetAssignmentStatus = async (
    assignment: BackendAssignment,
    status: 'PUBLISHED' | 'CLOSED',
  ) => {
    const assignmentId = assignment.assignment_id;
    setBusyId(assignmentId);
    try {
      await api.updateAssignment(assignmentId, { status });
      await onRefresh();
      say(
        assignmentId,
        status === 'CLOSED'
          ? 'Assignment closed. Students can no longer submit work.'
          : 'Draft published.',
        'positive',
      );
    } catch (error) {
      say(assignmentId, errorText(error, 'Unable to update the assignment status. Try again.'), 'negative');
    } finally {
      setBusyId(null);
    }
  };

  /* -------------------------------------------------------- student's work */

  const handleUploadWork = async (assignment: BackendAssignment, files: File[]) => {
    if (!files.length || !isAccepting(assignment)) {
      say(assignment.assignment_id, 'This assignment is no longer accepting work.', 'negative');
      return;
    }
    const existingFiles = assignment.submission?.files ?? [];
    const staged = stageFiles([], files, {
      count: existingFiles.length,
      bytes: existingFiles.reduce((sum, file) => sum + file.file_size, 0),
    });
    if (staged.error) {
      say(assignment.assignment_id, staged.error, 'negative');
      return;
    }
    const uploadFiles = staged.files;
    if (!uploadFiles.length) return;
    setBusyId(assignment.assignment_id);
    try {
      await api.uploadAssignmentSubmission(assignment.assignment_id, uploadFiles);
      say(assignment.assignment_id, 'Files added. Check them, then turn in.');
      await onRefresh();
    } catch (error) {
      say(assignment.assignment_id, errorText(error, 'Unable to add the files. Try again.'), 'negative');
    } finally {
      setBusyId(null);
    }
  };

  const handleRemoveWorkFile = async (assignment: BackendAssignment, submissionId: number, fileId: number) => {
    setBusyId(submissionId);
    try {
      await api.deleteSubmissionFile(submissionId, fileId);
      say(assignment.assignment_id, 'File removed.');
      await onRefresh();
    } catch (error) {
      say(assignment.assignment_id, errorText(error, 'Unable to remove the file. Try again.'), 'negative');
    } finally {
      setBusyId(null);
    }
  };

  const handleTurnIn = async (assignment: BackendAssignment, submissionId: number) => {
    if (!isAccepting(assignment)) {
      say(assignment.assignment_id, 'This assignment is no longer accepting work.', 'negative');
      return;
    }
    setBusyId(submissionId);
    try {
      await api.updateSubmission(submissionId, { action: 'submit' });
      say(
        assignment.assignment_id,
        assignment.deadline
          ? 'Turned in. You can unsubmit and change it until the due date.'
          : 'Turned in. You can unsubmit and change it while the assignment is open.',
        'positive',
      );
      await onRefresh();
    } catch (error) {
      say(assignment.assignment_id, errorText(error, 'Unable to turn in. Try again.'), 'negative');
    } finally {
      setBusyId(null);
    }
  };

  const handleUnsubmit = async (assignment: BackendAssignment, submissionId: number) => {
    if (assignment.submission?.status !== 'SUBMITTED' || !isAccepting(assignment)) {
      say(
        assignment.assignment_id,
        assignment.deadline
          ? 'You can only unsubmit before the due date.'
          : 'You can only unsubmit while the assignment is open.',
        'negative',
      );
      return;
    }
    setBusyId(submissionId);
    try {
      await api.updateSubmission(submissionId, { action: 'unsubmit' });
      say(
        assignment.assignment_id,
        assignment.deadline
          ? 'Unsubmitted. Change your files and turn in again before the due date.'
          : 'Unsubmitted. Change your files and turn in again while the assignment is open.',
      );
      await onRefresh();
    } catch (error) {
      say(assignment.assignment_id, errorText(error, 'Unable to unsubmit. Try again.'), 'negative');
    } finally {
      setBusyId(null);
    }
  };

  /* ---------------------------------------------------------------- grading */

  const startRegrade = (submission: BackendSubmission) => {
    const submissionId = submission.submission_id;
    if (typeof submissionId !== 'number') return;
    setGradeMarks((current) => ({ ...current, [submissionId]: String(submission.marks_obtained ?? '') }));
    setGradeFeedback((current) => ({ ...current, [submissionId]: submission.feedback ?? '' }));
    setRegradingId(submissionId);
  };

  const handleGrade = async (submission: BackendSubmission, totalMarks: number) => {
    const submissionId = submission.submission_id;
    const assignmentId = submission.assignment_id;
    if (submission.status === 'UNSUBMITTED' || typeof submissionId !== 'number') {
      say(assignmentId, 'Only turned-in work can be graded.', 'negative');
      return;
    }
    const rawMarks = gradeMarks[submissionId] ?? '';
    const marks = Number(rawMarks);
    const useOverride = !submission.wax_seal_signature_valid && overrideChecks[submissionId] === true;
    const reason = overrideReasons[submissionId] ?? '';
    if (!rawMarks.trim() || !Number.isFinite(marks) || marks < 0 || marks > totalMarks) {
      say(assignmentId, `Enter a score from 0 to ${totalMarks} for ${studentName(submission)}.`, 'negative');
      return;
    }
    if (!submission.wax_seal_signature_valid && !useOverride) {
      say(assignmentId, 'Verify the submission evidence before grading.', 'negative');
      return;
    }
    if (useOverride && (!submission.legacy_override_available || reason.trim().length < 10)) {
      say(assignmentId, 'An integrity override needs unavailable original evidence and a reason of at least 10 characters.', 'negative');
      return;
    }
    setBusyId(submissionId);
    try {
      await api.updateSubmission(submissionId, {
        marks_obtained: marks,
        feedback: gradeFeedback[submissionId] ?? '',
        legacy_override: useOverride,
        ...(useOverride ? { legacy_override_reason: reason.trim() } : {}),
      });
      say(assignmentId, `Graded ${studentName(submission)}: ${marks} / ${totalMarks}.`, 'positive');
      setRegradingId(null);
      announceGradebookChange();
      await loadSubmissions(assignmentId);
    } catch (error) {
      say(assignmentId, errorText(error, 'Unable to save the grade. Try again.'), 'negative');
    } finally {
      setBusyId(null);
    }
  };

  const download = async (load: () => Promise<Blob>, fileName: string, assignmentId: number) => {
    try {
      saveDownload(await load(), fileName);
    } catch (error) {
      say(assignmentId, errorText(error, `Unable to download ${fileName}. Try again.`), 'negative');
    }
  };

  const openPreview = async (load: () => Promise<Blob>, fileName: string, assignmentId: number) => {
    try {
      setPreview({ fileName, blob: await load() });
    } catch (error) {
      say(assignmentId, errorText(error, `Unable to preview ${fileName}. Try again.`), 'negative');
    }
  };

  const downloadHistoryFile = async (
    submissionId: number,
    assignmentId: number,
    version: number,
    fileIndex: number,
    fileName: string,
  ) => {
    try {
      const { url } = await api.getSubmissionHistoryFileUrl(
        submissionId,
        version,
        fileIndex,
        true,
      );
      window.location.assign(url);
    } catch (error) {
      say(assignmentId, errorText(error, `Unable to download ${fileName}. Try again.`), 'negative');
    }
  };

  const openHistoryFilePreview = async (
    submissionId: number,
    assignmentId: number,
    version: number,
    fileIndex: number,
    fileName: string,
  ) => {
    try {
      const { url } = await api.getSubmissionHistoryFileUrl(
        submissionId,
        version,
        fileIndex,
      );
      setPreview({
        fileName,
        sourceUrl: url,
        onDownload: () => void downloadHistoryFile(
          submissionId,
          assignmentId,
          version,
          fileIndex,
          fileName,
        ),
      });
    } catch (error) {
      say(assignmentId, errorText(error, `Unable to preview ${fileName}. Try again.`), 'negative');
    }
  };

  const loadSubmissionHistory = async (
    submissionId: number,
    assignmentId: number,
    name: string,
    totalMarks: number,
  ) => {
    const requestId = ++historyRequestId.current;
    setSubmissionHistory({
      submissionId,
      assignmentId,
      studentName: name,
      totalMarks,
      events: [],
      loading: true,
      error: null,
    });
    try {
      const events = await api.getSubmissionHistory(submissionId);
      if (requestId === historyRequestId.current) {
        setSubmissionHistory({
          submissionId,
          assignmentId,
          studentName: name,
          totalMarks,
          events,
          loading: false,
          error: null,
        });
      }
    } catch (error) {
      if (requestId === historyRequestId.current) {
        setSubmissionHistory((current) => current && ({
          ...current,
          loading: false,
          error: errorText(error, 'Unable to load submission history.'),
        }));
      }
    }
  };

  const closeSubmissionHistory = () => {
    historyRequestId.current += 1;
    setSubmissionHistory(null);
  };

  /* ------------------------------------------------------------- the title */

  const { summary, visibleAssignments } = useMemo(() => {
    const upcomingDeadlines = assignments
      .filter((assignment) => (
        assignment.status === 'PUBLISHED'
        && assignment.deadline
        && Date.parse(assignment.deadline) > clock
      ))
      .sort((left, right) => Date.parse(left.deadline ?? '') - Date.parse(right.deadline ?? ''));
    const nextDue = upcomingDeadlines[0];
    const undatedOpenCount = assignments.filter(
      (assignment) => assignment.status === 'PUBLISHED' && assignment.deadline === null,
    ).length;
    const nextDueText = nextDue
      ? `next due ${formatDue(nextDue.deadline)}`
      : undatedOpenCount
        ? `${undatedOpenCount} open without a due date`
        : 'nothing due';

    let nextSummary: string;
    if (assignments.length === 0) {
      nextSummary = canManage ? 'Nothing assigned yet.' : 'Nothing has been assigned yet.';
    } else if (canManage) {
      const hasCounts = assignments.every(
        (assignment) => Boolean(submissionsById[assignment.assignment_id] || assignment.submission_summary)
      );
      const toGrade = assignments.reduce((sum, assignment) => {
        const loadedRows = submissionsById[assignment.assignment_id];
        if (loadedRows) {
          return sum + loadedRows.filter((row) => row.status === 'SUBMITTED').length;
        }
        return sum + (assignment.submission_summary?.submitted ?? 0);
      }, 0);
      nextSummary = [
        `${assignments.length} ${assignments.length === 1 ? 'assignment' : 'assignments'}`,
        hasCounts ? `${toGrade} to grade` : null,
        nextDueText,
      ].filter(Boolean).join(' · ');
    } else {
      const open = assignments.filter((assignment) => (
        isAccepting(assignment)
        && assignment.submission?.status !== 'SUBMITTED'
        && assignment.submission?.status !== 'GRADED'
      )).length;
      nextSummary = open ? `${open} to turn in · ${nextDueText}` : 'Everything due is turned in.';
    }

    return {
      summary: nextSummary,
      visibleAssignments: assignments.slice(0, visibleAssignmentsCount),
    };
  }, [assignments, canManage, clock, submissionsById, visibleAssignmentsCount]);

  const assignmentGroups = useMemo(() => {
    const groups = [
      { id: 'current' as const, label: 'Current classwork', items: [] as BackendAssignment[] },
      { id: 'past' as const, label: 'Past due', items: [] as BackendAssignment[] },
    ];
    visibleAssignments.forEach((assignment) => {
      const isPastDue = Boolean(assignment.deadline && Date.parse(assignment.deadline) < clock);
      groups[assignment.status === 'CLOSED' || isPastDue ? 1 : 0].items.push(assignment);
    });
    return groups.filter((group) => group.items.length > 0);
  }, [clock, visibleAssignments]);

  const renderFeedback = (key: number) => {
    const item = feedback[key];
    if (!item) return null;
    return (
      <p className={`inline-note is-${item.tone}`} role={item.tone === 'negative' ? 'alert' : 'status'}>
        {item.text}
      </p>
    );
  };

  /* ------------------------------------------------------------------ view */

  return (
    <div className="stack stack-compact classwork">
      <div className="page-head page-head-compact classwork-head">
        <div>
          <h2 className="section-title-compact">Classwork</h2>
          <p className="page-sub">{summary}</p>
        </div>
        {canManage && !readOnly && !isComposerOpen && (
          <button
            className="btn btn-primary btn-sm"
            type="button"
            aria-expanded={false}
            aria-controls="new-assignment"
            onClick={() => {
              setIsComposerOpen(true);
              clear(CREATE_KEY);
              window.requestAnimationFrame(() => titleInputRef.current?.focus());
            }}
          >
            <Plus size={15} aria-hidden="true" />
            New assignment
          </button>
        )}
      </div>

      {!isComposerOpen && renderFeedback(CREATE_KEY)}
      {dataError && <p className="notice notice-negative" role="alert">{dataError}</p>}

      <MaterialsPanel
        courseId={courseId}
        topics={topics}
        canManage={canManage}
        readOnly={readOnly}
        onMaterialsChanged={onMaterialsChanged}
      />

      {canManage && !readOnly && isComposerOpen && (
        <form
          id="new-assignment"
          className="panel composer-form"
          aria-labelledby="new-assignment-heading"
          onSubmit={(event) => {
            event.preventDefault();
            void handleCreate('PUBLISHED');
          }}
          noValidate
        >
          <div className="composer-head">
            <h3 id="new-assignment-heading" className="composer-title">New assignment</h3>
            <button
              type="button"
              className="btn btn-ghost btn-sm btn-icon"
              aria-label="Close without publishing"
              onClick={() => setIsComposerOpen(false)}
            >
              <X size={16} aria-hidden="true" />
            </button>
          </div>

          <div className="composer-grid">
            <div className="composer-main">
              <label className="field">
                <span className="field-label">Title</span>
                <input
                  ref={titleInputRef}
                  id="new-assignment-title"
                  className="input"
                  name="title"
                  autoComplete="off"
                  maxLength={200}
                  value={newTitle}
                  onChange={(event) => setNewTitle(event.target.value)}
                  placeholder="e.g. Lab 3: DFA minimisation…"
                  required
                />
              </label>
              <label className="field">
                <span className="field-label">Instructions <span className="field-optional">(optional)</span></span>
                <textarea
                  className="textarea"
                  name="instructions"
                  value={newDescription}
                  onChange={(event) => setNewDescription(event.target.value)}
                  placeholder="What to do, how it's marked, what to hand in…"
                  rows={6}
                />
              </label>
            </div>

            <div className="composer-side">
              <div className="composer-pair">
                <label className="field">
                  <span className="field-label">Due</span>
                  <input
                    className="input num"
                    type="datetime-local"
                    name="deadline"
                    min={toDateTimeLocal(clock)}
                    value={newDeadline}
                    onChange={(event) => setNewDeadline(event.target.value)}
                    disabled={newNoDeadline}
                    required
                  />
                </label>
                <label className="field">
                  <span className="field-label">Points</span>
                  <span className="input-suffixed">
                    <input
                      className="input num"
                      type="number"
                      name="points"
                      inputMode="decimal"
                      min="0.01"
                      step="0.01"
                      value={newTotalMarks}
                      onChange={(event) => setNewTotalMarks(event.target.value)}
                      required
                    />
                    <span className="input-suffix" aria-hidden="true">pts</span>
                  </span>
                </label>
              </div>
              <label className="check">
                <input
                  type="checkbox"
                  checked={newNoDeadline}
                  onChange={(event) => setNewNoDeadline(event.target.checked)}
                />
                <span>No due date</span>
              </label>
              {courseId && (
                <AssignToField
                  courseId={courseId}
                  value={newStudentIds}
                  onChange={setNewStudentIds}
                  disabled={busyId === CREATE_KEY}
                />
              )}
              <AttachmentPicker
                files={newFiles}
                onChange={setNewFiles}
                onPreview={(file) => setPreview({ fileName: file.name, blob: file })}
                disabled={busyId === CREATE_KEY}
                inputTestId="create"
              />
            </div>
          </div>

          <div className="composer-foot">
            {renderFeedback(CREATE_KEY)}
            <div className="composer-actions">
              <button
                type="button"
                className="btn btn-secondary"
                disabled={busyId === CREATE_KEY}
                onClick={() => {
                  resetComposer();
                  clear(CREATE_KEY);
                  setIsComposerOpen(false);
                }}
              >
                Discard
              </button>
              <ProgressButton
                type="button"
                className="btn btn-secondary"
                busy={busyId === CREATE_KEY && creatingAs === 'DRAFT'}
                busyLabel={uploadProgress === null ? 'Saving…' : 'Uploading…'}
                progress={uploadProgress}
                disabled={busyId === CREATE_KEY}
                onClick={() => void handleCreate('DRAFT')}
              >
                Save as draft
              </ProgressButton>
              <ProgressButton
                className="btn btn-primary"
                type="submit"
                busy={busyId === CREATE_KEY && creatingAs === 'PUBLISHED'}
                busyLabel={uploadProgress === null ? 'Publishing…' : 'Uploading…'}
                progress={uploadProgress}
                disabled={busyId === CREATE_KEY}
              >
                Publish assignment
              </ProgressButton>
            </div>
          </div>
        </form>
      )}

      {assignments.length === 0 ? (
        <section className="panel classwork-empty" aria-label="Assignments">
          <p>{dataError ? 'Classwork could not be loaded.' : 'No assignments have been published yet.'}</p>
          {canManage && !readOnly && !isComposerOpen && (
            <button type="button" className="link-button" onClick={() => setIsComposerOpen(true)}>
              Create the first assignment
            </button>
          )}
        </section>
      ) : (
        <div className="assignment-groups" role="group" aria-label="Assignments">
          {assignmentGroups.map((group) => (
            <section className="assignment-group" key={group.id} aria-labelledby={`assignment-group-${group.id}`}>
              <button
                className="assignment-group-head"
                type="button"
                aria-expanded={!collapsedAssignmentGroups[group.id]}
                aria-controls={`assignment-list-${group.id}`}
                onClick={() => setCollapsedAssignmentGroups((current) => ({
                  ...current,
                  [group.id]: !current[group.id],
                }))}
              >
                <span className="assignment-group-title" id={`assignment-group-${group.id}`}>{group.label}</span>
                <span className="assignment-group-count">{group.items.length}</span>
                <ChevronDown size={17} aria-hidden="true" data-open={!collapsedAssignmentGroups[group.id] || undefined} />
              </button>
              {!collapsedAssignmentGroups[group.id] && (
                <ol className="assignment-list" id={`assignment-list-${group.id}`}>
          {group.items.map((item) => {
            const id = item.assignment_id;
            const accepting = isAccepting(item);
            const deadlineMs = item.deadline ? Date.parse(item.deadline) : NaN;
            const isPast = Number.isFinite(deadlineMs) && deadlineMs < clock;
            const isClosed = item.status === 'CLOSED';
            const isUnavailable = isPast || isClosed;
            const mySubmission = item.submission ?? null;
            const myStatus = mySubmission?.status ?? null;
            const myFiles = mySubmission?.files ?? [];
            const submissionId = mySubmission?.submission_id;
            const isDone = myStatus === 'SUBMITTED' || myStatus === 'GRADED';
            const isMissing = isLearner && !isDone && isUnavailable;
            const isDueSoon = isLearner && !isDone && !isUnavailable && deadlineMs - clock < 48 * 3600000;

            const rows = submissionsById[id];
            const summaryCounts = item.submission_summary;
            const sortedRows = rows
              ? [...rows].sort((left, right) => (
                ROSTER_ORDER[left.status] - ROSTER_ORDER[right.status]
                || studentName(left).localeCompare(studentName(right))
              ))
              : [];
            const toGrade = rows
              ? rows.filter((row) => row.status === 'SUBMITTED').length
              : (summaryCounts?.submitted ?? 0);
            const graded = rows
              ? rows.filter((row) => row.status === 'GRADED').length
              : (summaryCounts?.graded ?? 0);
            const missing = rows
              ? rows.filter((row) => row.status === 'UNSUBMITTED').length
              : (summaryCounts?.unsubmitted ?? 0);
            const totalStudents = rows ? rows.length : (summaryCounts?.total_students ?? 0);
            const hasSummaryOrRows = Boolean(rows || summaryCounts);
            const isRosterOpen = rosterOpen[id] ?? false;
            const rosterLimit = rosterVisibleCount[id] ?? ROSTER_PAGE_SIZE;
            const visibleRosterRows = sortedRows.slice(0, rosterLimit);
            const isEditing = editingId === id;

            const statusPill = assignmentStatusPill(
              isPast && item.status === 'PUBLISHED' ? 'CLOSED' : item.status,
            );
            let workPill: { label: string; tone: string } | null = null;
            if (isLearner) {
              if (myStatus === 'GRADED') workPill = { label: 'Graded', tone: 'pill-positive' };
              else if (myStatus === 'SUBMITTED') workPill = { label: 'Turned in', tone: '' };
              else if (isMissing) workPill = { label: 'Missing', tone: 'pill-negative' };
              else if (myFiles.length) workPill = { label: 'Not turned in yet', tone: 'pill-warning' };
            }

            return (
              <li key={id}>
                <button
                  type="button"
                  className="assignment-preview"
                  aria-haspopup="dialog"
                  aria-label={`Open assignment: ${item.title}`}
                  onClick={() => setSelectedAssignmentId(id)}
                >
                  <span className="assignment-preview-mark" aria-hidden="true"><ClipboardList size={18} /></span>
                  <span className="assignment-preview-copy">
                    <span className="assignment-preview-title">
                      <strong>{item.title}</strong>
                      <span className={`pill ${statusPill.tone}`}>{statusPill.label}</span>
                      {workPill && <span className={`pill ${workPill.tone}`}>{workPill.label}</span>}
                    </span>
                    <span className="assignment-preview-meta">
                      {item.deadline ? `Due ${formatDue(item.deadline)}` : 'No due date'} · {item.total_marks} points
                      {item.deadline && ` · ${isClosed ? 'Closed' : isPast ? `Closed ${formatRelative(item.deadline, clock)}` : formatRelative(item.deadline, clock)}`}
                      {recipientsLabel(item)}
                    </span>
                    {canManage && hasSummaryOrRows && (
                      <span className="assignment-preview-meta">
                        {toGrade} to grade · {graded} graded · {missing} not turned in
                      </span>
                    )}
                  </span>
                  <ChevronRight className="assignment-preview-arrow" size={18} aria-hidden="true" />
                </button>
                {selectedAssignmentId === id && (
                  <div className="modal-overlay" onClick={() => setSelectedAssignmentId(null)}>
                    <section
                      className="modal assignment-detail-modal"
                      role="dialog"
                      aria-modal="true"
                      aria-labelledby={`assignment-${id}-title`}
                      onClick={(event) => event.stopPropagation()}
                      onKeyDown={(event) => {
                        if (event.key === 'Escape') setSelectedAssignmentId(null);
                      }}
                    >
                      <button type="button" className="btn btn-ghost btn-sm btn-icon modal-close" aria-label="Close assignment details" onClick={() => setSelectedAssignmentId(null)}>
                        <X size={18} aria-hidden="true" />
                      </button>
                <article className="panel assignment" aria-labelledby={`assignment-${id}-title`}>
                  <header className="assignment-head">
                    <div className="assignment-head-main">
                      <div className="assignment-title-line">
                        <h3 className="assignment-title" id={`assignment-${id}-title`}>{item.title}</h3>
                        <span className={`pill ${statusPill.tone}`}>{statusPill.label}</span>
                        {workPill && <span className={`pill ${workPill.tone}`}>{workPill.label}</span>}
                      </div>
                      <p className="assignment-meta num">
                        <span>{item.deadline ? `Due ${formatDue(item.deadline)}` : 'No due date'}</span>
                        {item.deadline && (
                          <span className={isMissing ? 'is-negative' : isDueSoon ? 'is-warning' : undefined}>
                          {isClosed ? 'Closed' : isPast ? `closed ${formatRelative(item.deadline, clock)}` : formatRelative(item.deadline, clock)}
                          </span>
                        )}
                        <span>{item.total_marks} points{recipientsLabel(item)}</span>
                      </p>
                    </div>
                    {canManage && !readOnly && !isEditing && (
                      <div className="row-actions">
                        {item.status === 'DRAFT' && (
                          <button
                            className="btn btn-primary btn-sm"
                            type="button"
                            onClick={() => void handleSetAssignmentStatus(item, 'PUBLISHED')}
                            disabled={busyId === id}
                          >
                            Publish
                          </button>
                        )}
                        {item.status === 'PUBLISHED' && !item.deadline && (
                          <button
                            className="btn btn-secondary btn-sm"
                            type="button"
                            onClick={() => void handleSetAssignmentStatus(item, 'CLOSED')}
                            disabled={busyId === id}
                          >
                            Close assignment
                          </button>
                        )}
                        <button
                          className="btn btn-secondary btn-sm"
                          type="button"
                          onClick={() => startEdit(item)}
                          disabled={busyId === id}
                        >
                          <Pencil size={14} aria-hidden="true" />
                          Edit
                        </button>
                        <HoldButton
                          className="btn btn-destructive btn-sm"
                          action="delete this assignment"
                          consequence="All student submissions and attached files are deleted too."
                          onConfirm={() => void handleDeleteAssignment(item)}
                          disabled={busyId === id}
                        >
                          <Trash2 size={14} aria-hidden="true" />
                          Delete
                        </HoldButton>
                      </div>
                    )}
                  </header>

                  {isEditing ? (
                    <form
                      className="assignment-edit"
                      aria-label={`Edit ${item.title}`}
                      onSubmit={(event) => void handleSaveEdit(event)}
                      noValidate
                    >
                      <div className="composer-grid">
                        <div className="composer-main">
                          <label className="field">
                            <span className="field-label">Title</span>
                            <input
                              className="input"
                              name="title"
                              autoComplete="off"
                              value={editTitle}
                              onChange={(event) => setEditTitle(event.target.value)}
                              maxLength={200}
                              required
                            />
                          </label>
                          <label className="field">
                            <span className="field-label">Instructions <span className="field-optional">(optional)</span></span>
                            <textarea
                              className="textarea"
                              name="instructions"
                              value={editDescription}
                              onChange={(event) => setEditDescription(event.target.value)}
                              rows={6}
                            />
                          </label>
                        </div>
                        <div className="composer-side">
                          <div className="composer-pair">
                            <label className="field">
                              <span className="field-label">Due</span>
                              <input
                                className="input num"
                                type="datetime-local"
                                name="deadline"
                                value={editDeadline}
                                onChange={(event) => setEditDeadline(event.target.value)}
                                disabled={editNoDeadline}
                                required
                              />
                            </label>
                            <label className="field">
                              <span className="field-label">Points</span>
                              <span className="input-suffixed">
                                <input
                                  className="input num"
                                  type="number"
                                  name="points"
                                  inputMode="decimal"
                                  min="0.01"
                                  step="0.01"
                                  value={editTotalMarks}
                                  onChange={(event) => setEditTotalMarks(event.target.value)}
                                  required
                                />
                                <span className="input-suffix" aria-hidden="true">pts</span>
                              </span>
                            </label>
                          </div>
                          <label className="check">
                            <input
                              type="checkbox"
                              checked={editNoDeadline}
                              onChange={(event) => setEditNoDeadline(event.target.checked)}
                            />
                            <span>No due date</span>
                          </label>
                          <label className="field">
                            <span className="field-label">Visibility</span>
                            <select
                              className="select input"
                              name="visibility"
                              value={editStatus}
                              onChange={(event) => setEditStatus(event.target.value as Visibility)}
                            >
                              <option value="PUBLISHED">Published</option>
                              <option value="DRAFT">Draft (hidden from students)</option>
                              <option value="CLOSED">Closed (no new work)</option>
                              <option value="ARCHIVED">Archived</option>
                            </select>
                          </label>
                          {courseId && (
                            <AssignToField
                              courseId={courseId}
                              value={editStudentIds}
                              onChange={setEditStudentIds}
                              disabled={busyId === id}
                            />
                          )}
                          <AttachmentPicker
                            files={editFiles}
                            onChange={setEditFiles}
                            existing={item.attachments ?? []}
                            onPreview={(file) => setPreview({ fileName: file.name, blob: file })}
                            onPreviewExisting={(file) => void openPreview(
                              () => api.downloadAssignmentAttachment(id, file.file_id),
                              file.file_name,
                              id,
                            )}
                            disabled={busyId === id}
                          />
                        </div>
                      </div>
                      <div className="composer-foot">
                        {renderFeedback(id)}
                        <div className="composer-actions">
                          <button
                            className="btn btn-secondary"
                            type="button"
                            onClick={() => {
                              setEditingId(null);
                              setEditFiles([]);
                              clear(id);
                            }}
                          >
                            Cancel
                          </button>
                          <button className="btn btn-primary" type="submit" disabled={busyId === id}>
                            {busyId === id ? 'Saving…' : 'Save changes'}
                          </button>
                        </div>
                      </div>
                    </form>
                  ) : (
                    <>
                      {item.description && <p className="assignment-description">{item.description}</p>}

                      {(item.attachments ?? []).length > 0 && (
                        <section className="assignment-block" aria-labelledby={`assignment-${id}-materials`}>
                          <h4 className="block-title" id={`assignment-${id}-materials`}>Materials</h4>
                          <div className="file-grid">
                            {(item.attachments ?? []).map((file) => (
                              <FileLink
                                key={file.file_id}
                                file={file}
                                onPreview={() => void openPreview(
                                  () => api.downloadAssignmentAttachment(id, file.file_id),
                                  file.file_name,
                                  id,
                                )}
                                onDownload={() => void download(
                                  () => api.downloadAssignmentAttachment(id, file.file_id),
                                  file.file_name,
                                  id,
                                )}
                              />
                            ))}
                          </div>
                        </section>
                      )}
                      {renderFeedback(id)}
                    </>
                  )}

                  {/* -------------------------------------------- the student's own work */}
                  {isLearner && (
                    <section className="assignment-block your-work" aria-labelledby={`assignment-${id}-yours`}>
                      <div className="block-head">
                        <h4 className="block-title" id={`assignment-${id}-yours`}>Your work</h4>
                        <span className="block-note num">
                          {myStatus === 'GRADED' || myStatus === 'SUBMITTED'
                            ? `Turned in ${formatDue(mySubmission?.submitted_at)}`
                            : isClosed
                              ? 'Assignment closed'
                              : isPast
                              ? 'The due date has passed'
                              : !accepting
                                ? 'Not accepting work right now'
                                : `${myFiles.length} of ${MAX_ATTACHMENT_FILES} files`}
                        </span>
                      </div>

                      {myStatus === 'GRADED' && (
                        <div className="grade-result">
                          <p className="grade-score num">
                            {mySubmission?.marks_obtained ?? '—'}
                            <span> / {item.total_marks}</span>
                          </p>
                          {mySubmission?.feedback && <blockquote className="grade-feedback">{mySubmission.feedback}</blockquote>}
                        </div>
                      )}

                      {myFiles.length > 0 ? (
                        <ul className="file-rows">
                          {myFiles.map((file) => (
                            <li className="file-row-wrap" key={file.file_id}>
                              <FileLink
                                file={file}
                                disabled={typeof submissionId !== 'number'}
                                onPreview={() => {
                                  if (typeof submissionId === 'number') {
                                    void openPreview(() => api.downloadSubmissionFile(submissionId, file.file_id), file.file_name, id);
                                  }
                                }}
                                onDownload={() => {
                                  if (typeof submissionId === 'number') {
                                    void download(() => api.downloadSubmissionFile(submissionId, file.file_id), file.file_name, id);
                                  }
                                }}
                              />
                              {!readOnly && myStatus === 'UNSUBMITTED' && accepting && typeof submissionId === 'number' && (
                                <button
                                  className="btn btn-ghost btn-sm btn-icon"
                                  type="button"
                                  aria-label={`Remove ${file.file_name}`}
                                  disabled={busyId === submissionId}
                                  onClick={() => void handleRemoveWorkFile(item, submissionId, file.file_id)}
                                >
                                  <X size={16} aria-hidden="true" />
                                </button>
                              )}
                            </li>
                          ))}
                        </ul>
                      ) : (
                        !isDone && accepting && <p className="block-empty">No files added yet.</p>
                      )}

                      {myStatus === 'SUBMITTED' && (
                        <p className="block-note">
                          {mySubmission?.wax_seal_signature_valid ? 'Integrity seal verified.' : 'Integrity seal not verified.'}
                        </p>
                      )}

                      {!readOnly && accepting && !isDone && (
                        <div className="work-actions">
                          <label
                            className="btn btn-secondary file-button"
                            data-disabled={busyId === id || myFiles.length >= MAX_ATTACHMENT_FILES || undefined}
                          >
                            <Paperclip size={14} aria-hidden="true" />
                            {busyId === id ? 'Uploading…' : 'Add files'}
                            <input
                              className="visually-hidden"
                              type="file"
                              accept={ATTACHMENT_ACCEPT}
                              multiple
                              aria-label={`Add files to your work for ${item.title}`}
                              aria-describedby={`assignment-${id}-types`}
                              disabled={busyId === id || myFiles.length >= MAX_ATTACHMENT_FILES}
                              onChange={(event) => {
                                const selected = Array.from(event.target.files ?? []);
                                if (selected.length) void handleUploadWork(item, selected);
                                event.target.value = '';
                              }}
                            />
                          </label>
                          {typeof submissionId === 'number' && (
                            <button
                              className="btn btn-primary"
                              type="button"
                              disabled={busyId === submissionId || myFiles.length === 0}
                              onClick={() => void handleTurnIn(item, submissionId)}
                            >
                              {busyId === submissionId ? 'Turning in…' : 'Turn in'}
                            </button>
                          )}
                          <span className="field-hint" id={`assignment-${id}-types`}>
                            {ATTACHMENT_TYPES_LABEL}, up to {MAX_ATTACHMENT_FILE_MB}&nbsp;MB per file, {MAX_ATTACHMENT_FILES} files and {MAX_ATTACHMENT_TOTAL_MB}&nbsp;MB total.
                          </span>
                        </div>
                      )}

                      {!readOnly && myStatus === 'SUBMITTED' && accepting && typeof submissionId === 'number' && (
                        <div className="work-actions">
                          <button
                            className="btn btn-secondary"
                            type="button"
                            disabled={busyId === submissionId}
                            onClick={() => void handleUnsubmit(item, submissionId)}
                          >
                            {busyId === submissionId ? 'Unsubmitting…' : 'Unsubmit'}
                          </button>
                          <span className="field-hint">
                            {item.deadline
                              ? "You can change your work until it's due."
                              : 'You can change your work while the assignment is open.'}
                          </span>
                        </div>
                      )}
                    </section>
                  )}

                  {/* -------------------------------------------- the class's work (teacher) */}
                  {canManage && (
                    <section className="assignment-block" aria-labelledby={`assignment-${id}-work`}>
                      <div className="block-head">
                        <h4 className="block-title" id={`assignment-${id}-work`}>Student work</h4>
                        {(!hasSummaryOrRows || totalStudents > 0) && (
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm roster-toggle"
                            aria-expanded={isRosterOpen}
                            aria-controls={`assignment-${id}-roster`}
                            onClick={() => toggleRoster(id, isRosterOpen)}
                          >
                            {isRosterOpen
                              ? 'Hide students'
                              : totalStudents > 0
                                ? `Show ${totalStudents} ${totalStudents === 1 ? 'student' : 'students'}`
                                : 'View submissions'}
                            <ChevronDown size={14} aria-hidden="true" data-open={isRosterOpen || undefined} />
                          </button>
                        )}
                      </div>

                      {loadState[id] === 'error' ? (
                        <p className="block-empty">
                          Couldn't load student work.{' '}
                          <button type="button" className="link-button" onClick={() => void loadSubmissions(id)}>Retry</button>
                        </p>
                      ) : !hasSummaryOrRows ? (
                        <p className="block-empty">Select “View submissions” to inspect student work.</p>
                      ) : totalStudents === 0 ? (
                        <p className="block-empty">
                          {item.student_ids ? 'The selected students have left this course.' : 'No students are enrolled yet.'}
                        </p>
                      ) : (
                        <TurnInBar graded={graded} toGrade={toGrade} missing={missing} />
                      )}

                      {isRosterOpen && loadState[id] === 'loading' && !rows && (
                        <div className="turnin is-loading" aria-busy="true" style={{ marginTop: '12px' }}>
                          <div className="turnin-legend"><span>Loading student submissions…</span></div>
                          <div className="turnin-track" />
                        </div>
                      )}

                      {rows && rows.length > 0 && isRosterOpen && (
                        <>
                        <ul className="roster" id={`assignment-${id}-roster`}>
                          {visibleRosterRows.map((submission) => {
                            const key = submission.submission_id ?? submission.student_id;
                            const name = studentName(submission);
                            const files = submission.files ?? [];
                            const sid = submission.submission_id;
                            const needsOverride = !submission.wax_seal_signature_valid;
                            return (
                              <li className="roster-row" key={submission.student_id} data-status={submission.status.toLowerCase()}>
                                <div className="roster-line">
                                  <span className="avatar" style={{ backgroundColor: getPersonTint(name) }} aria-hidden="true">
                                    {getInitials(name)}
                                  </span>
                                  <div className="roster-who">
                                    <span className="roster-name">{name}</span>
                                    <span className="roster-when num">
                                      {submission.status === 'UNSUBMITTED'
                                        ? (isClosed ? 'Assignment closed before turn-in' : isPast ? 'Not turned in by the due date' : 'Not turned in yet')
                                        : `Turned in ${formatDue(submission.submitted_at)}`}
                                    </span>
                                  </div>
                                  {/* One status mark per row: before the due date, "not turned in yet" is enough. */}
                                  {submission.status === 'GRADED' && <span className="pill pill-positive">Graded</span>}
                                  {submission.status === 'SUBMITTED' && <span className="pill pill-data">To grade</span>}
                                  {submission.status === 'UNSUBMITTED' && isUnavailable && <span className="pill pill-negative">Missing</span>}
                                  <span className="roster-score num">
                                    {submission.status === 'GRADED'
                                      ? <>{submission.marks_obtained ?? '—'}<span> / {item.total_marks}</span></>
                                      : <span>—</span>}
                                  </span>
                                </div>

                                {submission.status !== 'UNSUBMITTED' && (
                                  <div className="roster-detail">
                                    {typeof sid === 'number' && (
                                      <div className="submission-history-action">
                                        <button
                                          type="button"
                                          className="btn btn-ghost btn-sm"
                                          aria-haspopup="dialog"
                                          onClick={() => void loadSubmissionHistory(
                                            sid,
                                            id,
                                            name,
                                            item.total_marks,
                                          )}
                                        >
                                          See history
                                        </button>
                                      </div>
                                    )}
                                    {files.length === 0 ? (
                                      <p className="block-empty">Turned in with no files.</p>
                                    ) : (
                                      <div className="file-grid">
                                        {files.map((file) => (
                                          <FileLink
                                            key={file.file_id}
                                            file={file}
                                            disabled={typeof sid !== 'number'}
                                            onPreview={() => {
                                              if (typeof sid === 'number') {
                                                void openPreview(() => api.downloadSubmissionFile(sid, file.file_id), file.file_name, id);
                                              }
                                            }}
                                            onDownload={() => {
                                              if (typeof sid === 'number') {
                                                void download(() => api.downloadSubmissionFile(sid, file.file_id), file.file_name, id);
                                              }
                                            }}
                                          />
                                        ))}
                                      </div>
                                    )}
                                    {files.length > 1 && typeof sid === 'number' && (
                                      <button
                                        type="button"
                                        className="link-button roster-zip"
                                        onClick={() => void download(() => api.downloadSubmission(sid), `submission-${sid}.zip`, id)}
                                      >
                                        Download all {files.length} as ZIP
                                      </button>
                                    )}

                                    {submission.status === 'GRADED' && regradingId !== sid && (
                                      <>
                                        {submission.feedback && <blockquote className="grade-feedback">{submission.feedback}</blockquote>}
                                        {!readOnly && (
                                          <button
                                            type="button"
                                            className="btn btn-secondary btn-sm"
                                            style={{ justifySelf: 'start' }}
                                            onClick={() => startRegrade(submission)}
                                          >
                                            Change grade
                                          </button>
                                        )}
                                      </>
                                    )}

                                    {(submission.status === 'SUBMITTED' || regradingId === sid) && !readOnly && (
                                      <div className="grade-form">
                                        {needsOverride && (
                                          <p className="inline-note is-negative">
                                            {submission.legacy_override_available
                                              ? 'Integrity evidence is missing for this older submission. Review the files before grading.'
                                              : "This submission's integrity seal could not be verified."}
                                          </p>
                                        )}
                                        {needsOverride && submission.legacy_override_available && (
                                          <>
                                            <label className="check grade-override">
                                              <input
                                                type="checkbox"
                                                checked={overrideChecks[key] ?? false}
                                                onChange={(event) => setOverrideChecks((current) => ({ ...current, [key]: event.target.checked }))}
                                              />
                                              I reviewed the files and approve grading without the original evidence.
                                            </label>
                                            {overrideChecks[key] && (
                                              <label className="field">
                                                <span className="field-label">Reason for accepting</span>
                                                <textarea
                                                  className="textarea"
                                                  name="override-reason"
                                                  value={overrideReasons[key] ?? ''}
                                                  onChange={(event) => setOverrideReasons((current) => ({ ...current, [key]: event.target.value }))}
                                                  placeholder="At least 10 characters…"
                                                  rows={2}
                                                />
                                              </label>
                                            )}
                                          </>
                                        )}
                                        <div className="grade-fields">
                                          <label className="field">
                                            <span className="field-label">Score</span>
                                            <span className="input-suffixed">
                                              <input
                                                className="input num"
                                                type="number"
                                                name="score"
                                                inputMode="decimal"
                                                min="0"
                                                max={item.total_marks}
                                                step="0.01"
                                                value={gradeMarks[key] ?? ''}
                                                onChange={(event) => setGradeMarks((current) => ({ ...current, [key]: event.target.value }))}
                                              />
                                              <span className="input-suffix num" aria-hidden="true">/ {item.total_marks}</span>
                                            </span>
                                          </label>
                                          <label className="field">
                                            <span className="field-label">Feedback <span className="field-optional">(optional)</span></span>
                                            <input
                                              className="input"
                                              name="feedback"
                                              autoComplete="off"
                                              value={gradeFeedback[key] ?? ''}
                                              onChange={(event) => setGradeFeedback((current) => ({ ...current, [key]: event.target.value }))}
                                              placeholder={`A note for ${name.split(' ')[0]}…`}
                                            />
                                          </label>
                                          <div className="composer-actions">
                                            <button
                                              className="btn btn-primary"
                                              type="button"
                                              disabled={
                                                busyId === sid
                                                || (needsOverride && (
                                                  !submission.legacy_override_available
                                                  || !overrideChecks[key]
                                                  || (overrideReasons[key] ?? '').trim().length < 10
                                                ))
                                              }
                                              onClick={() => void handleGrade(submission, item.total_marks)}
                                            >
                                              {busyId === sid ? 'Saving…' : 'Save grade'}
                                            </button>
                                            {regradingId === sid && (
                                              <button className="btn btn-secondary" type="button" onClick={() => setRegradingId(null)}>
                                                Cancel
                                              </button>
                                            )}
                                          </div>
                                        </div>
                                      </div>
                                    )}
                                  </div>
                                )}
                              </li>
                            );
                          })}
                        </ul>
                        {sortedRows.length > rosterLimit && (
                          <div className="pagination-bar" style={{ justifyContent: 'center', marginTop: '12px' }}>
                            <button
                              type="button"
                              className="btn btn-secondary btn-sm"
                              onClick={() => setRosterVisibleCount((current) => ({
                                ...current,
                                [id]: rosterLimit + ROSTER_PAGE_SIZE,
                              }))}
                            >
                              Show more students ({sortedRows.length - rosterLimit} remaining)
                            </button>
                          </div>
                        )}
                        </>
                      )}
                    </section>
                  )}
                </article>
                    </section>
                  </div>
                )}
              </li>
            );
          })}
                </ol>
              )}
            </section>
          ))}
        </div>
      )}

      {assignments.length > visibleAssignmentsCount && (
        <div className="pagination-bar" style={{ justifyContent: 'center' }}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setVisibleAssignmentsCount((count) => count + ASSIGNMENTS_PAGE_SIZE)}
          >
            Show more assignments ({assignments.length - visibleAssignmentsCount} remaining)
          </button>
        </div>
      )}

      {courseId && canManage && !readOnly && (
        <QuizPanel
          courseId={courseId}
          canManage={canManage}
          isLearner={isLearner}
          mode="studio"
          focusQuizId={focusQuizId}
        />
      )}

      {courseId && (isLearner || (canManage && readOnly)) && (
        <QuizPanel
          courseId={courseId}
          canManage={canManage}
          isLearner={isLearner}
          mode="classwork"
          readOnly={readOnly}
          focusQuizId={focusQuizId}
        />
      )}
      {submissionHistory && (
        <SubmissionHistoryDialog
          studentName={submissionHistory.studentName}
          totalMarks={submissionHistory.totalMarks}
          events={submissionHistory.events}
          loading={submissionHistory.loading}
          error={submissionHistory.error}
          onRetry={() => void loadSubmissionHistory(
            submissionHistory.submissionId,
            submissionHistory.assignmentId,
            submissionHistory.studentName,
            submissionHistory.totalMarks,
          )}
          onPreviewFile={(version, fileIndex, fileName) => void openHistoryFilePreview(
              submissionHistory.submissionId,
              submissionHistory.assignmentId,
              version,
              fileIndex,
              fileName,
          )}
          onDownloadFile={(version, fileIndex, fileName) => void downloadHistoryFile(
            submissionHistory.submissionId,
            submissionHistory.assignmentId,
            version,
            fileIndex,
            fileName,
          )}
          onClose={closeSubmissionHistory}
        />
      )}
      {preview && (
        <FilePreview {...preview} onClose={() => setPreview(null)} />
      )}
    </div>
  );
};
