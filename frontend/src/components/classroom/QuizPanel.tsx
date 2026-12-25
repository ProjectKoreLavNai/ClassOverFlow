import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Check,
  ChevronDown,
  Eye,
  EyeOff,
  Plus,
  Send,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import {
  type BackendTopic,
  type BackendQuiz,
  type BackendQuizAttempt,
  type BackendQuizCandidate,
  type BackendQuizGeneration,
  type BackendQuizQuestion,
  type BackendQuizResultSummary,
  type QuizCtPolicy,
  api,
} from '../../services/api';
import {
  formatQuizDue,
  QUIZ_TIME_ZONE,
  quizDateTimeFromIso,
  quizDateTimeToIso,
} from '../../utils/quizTime';
import { getInitials, getPersonTint } from '../../utils/courseTheme';
import { StudentQuizAttempt } from './StudentQuizAttempt';
import { GlideGroup } from '../ui/GlideGroup';
import { HoldButton } from '../ui/HoldButton';
import { ProgressButton } from '../ui/ProgressButton';

interface Props {
  courseId?: number;
  canManage: boolean;
  isLearner: boolean;
  mode?: 'studio' | 'classwork';
  readOnly?: boolean;
  focusQuizId?: number;
}

const errorMessage = (error: unknown) => (
  error instanceof Error ? error.message : 'The quiz request could not be completed.'
);

const optionEntries = (question: {
  option_a: string;
  option_b: string;
  option_c: string;
  option_d: string;
}) => [
  ['A', question.option_a],
  ['B', question.option_b],
  ['C', question.option_c],
  ['D', question.option_d],
] as const;

const loadGenerationDetails = (
  quizId: number,
  generations: BackendQuizGeneration[],
) => Promise.all(
  generations.map((generation) => (
    generation.status === 'FAILED'
      ? generation
      : api.getQuizGeneration(quizId, generation.generation_id)
  )),
);

const formatMarks = (value: number) => (value === 1 ? '1 mark' : `${value} marks`);

const quizStatusPill = (status: BackendQuiz['status']) => {
  if (status === 'PUBLISHED') return { label: 'Published', tone: 'pill-positive' };
  if (status === 'CLOSED') return { label: 'Closed', tone: '' };
  return { label: 'Draft', tone: 'pill-warning' };
};

const attemptStatusPill = (status: BackendQuizResultSummary['attempt_status']) => {
  if (status === 'SUBMITTED') return { label: 'Submitted', tone: 'pill-positive' };
  if (status === 'TIMED_OUT') return { label: 'Timed out', tone: 'pill-warning' };
  return { label: 'In progress', tone: 'pill-data' };
};

export const QuizPanel: React.FC<Props> = ({
  courseId,
  canManage,
  isLearner,
  mode,
  readOnly = false,
  focusQuizId,
}) => {
  const effectiveMode = readOnly ? 'classwork' : mode ?? (canManage ? 'studio' : 'classwork');
  const isTeacher = canManage;

  const [quizzes, setQuizzes] = useState<BackendQuiz[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [isGenerating, setIsGenerating] = useState(false);

  // Create quiz composer (collapsible)
  const [isComposerOpen, setIsComposerOpen] = useState(false);
  const [showSchedule, setShowSchedule] = useState(false);
  const [title, setTitle] = useState('');
  const [requiredCount, setRequiredCount] = useState('5');
  const [totalMarks, setTotalMarks] = useState('5');
  const [duration, setDuration] = useState('15');
  const [startsAt, setStartsAt] = useState('');
  const [endsAt, setEndsAt] = useState('');

  // Teacher studio workspace
  const [activeQuizId, setActiveQuizId] = useState<number | null>(null);
  const [editingTimingQuizId, setEditingTimingQuizId] = useState<number | null>(null);
  const [timingDuration, setTimingDuration] = useState('');
  const [timingStartsAt, setTimingStartsAt] = useState('');
  const [timingEndsAt, setTimingEndsAt] = useState('');
  const handledCalendarQuizId = useRef<number | null>(null);
  const [quizDetail, setQuizDetail] = useState<BackendQuiz | null>(null);
  const [generations, setGenerations] = useState<BackendQuizGeneration[]>([]);
  const [selectedCandidates, setSelectedCandidates] = useState<BackendQuizCandidate[]>([]);
  const [results, setResults] = useState<BackendQuizResultSummary[]>([]);
  const [publishedTab, setPublishedTab] = useState<'results' | 'answer-script'>('results');
  const [teacherAttemptReview, setTeacherAttemptReview] = useState<BackendQuizAttempt | null>(null);

  // Generation controls
  const [generationTopicId, setGenerationTopicId] = useState('');
  const [syllabusTopics, setSyllabusTopics] = useState<BackendTopic[]>([]);
  const [syllabusTopicsLoading, setSyllabusTopicsLoading] = useState(false);
  const [syllabusTopicsError, setSyllabusTopicsError] = useState<string | null>(null);
  const [generationCount, setGenerationCount] = useState('5');
  const [difficulty, setDifficulty] = useState('medium');
  const [instructions, setInstructions] = useState('');
  const [quizCtPolicy, setQuizCtPolicy] = useState<QuizCtPolicy>('AVERAGE');
  const [quizCtPolicyLoading, setQuizCtPolicyLoading] = useState(false);
  const [quizCtPolicySaving, setQuizCtPolicySaving] = useState(false);
  const [quizCtPolicyError, setQuizCtPolicyError] = useState<string | null>(null);

  // Teacher classwork preview (student-facing MCQ without answers)
  const [previewQuizId, setPreviewQuizId] = useState<number | null>(null);
  const [previewQuestions, setPreviewQuestions] = useState<Record<number, BackendQuizQuestion[]>>({});
  const [loadingPreviewId, setLoadingPreviewId] = useState<number | null>(null);

  const [serverTimeOffsetMs, setServerTimeOffsetMs] = useState(0);
  const quizLoadSequence = useRef(0);
  const selectedGenerationTopic = syllabusTopics.find(
    (topic) => String(topic.topic_id) === generationTopicId,
  );

  const activeQuiz = quizzes.find((quiz) => quiz.quiz_id === activeQuizId) ?? null;
  const visibleGenerations = useMemo(
    () => generations.filter((generation) => generation.status !== 'FAILED'),
    [generations],
  );
  const latestFailedGeneration = useMemo(
    () => [...generations].reverse().find((generation) => generation.status === 'FAILED'),
    [generations],
  );
  const requiredQuestionCount = quizDetail?.question_count ?? activeQuiz?.question_count ?? 0;
  const finalizedQuestions = quizDetail?.questions ?? [];
  const isFinalized = requiredQuestionCount > 0 && finalizedQuestions.length === requiredQuestionCount;
  const remainingCount = isFinalized ? 0 : Math.max(0, requiredQuestionCount - selectedCandidates.length);
  const selectedIds = useMemo(
    () => new Set(selectedCandidates.map((candidate) => candidate.generation_question_id)),
    [selectedCandidates],
  );
  const canPublishDraft = Boolean(
    activeQuiz?.status === 'DRAFT'
    && (isFinalized || (requiredQuestionCount > 0 && selectedCandidates.length === requiredQuestionCount)),
  );
  const publishedQuizzes = useMemo(
    () => quizzes.filter((quiz) => quiz.status !== 'DRAFT'),
    [quizzes],
  );
  const loadQuizzes = async () => {
    const requestId = ++quizLoadSequence.current;
    if (!courseId) {
      setQuizzes([]);
      setServerTimeOffsetMs(0);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const requestStartedAt = Date.now();
      const rows = await api.listCourseQuizzes(courseId);
      const responseReceivedAt = Date.now();
      if (requestId === quizLoadSequence.current) {
        setQuizzes(rows);
        const serverNow = rows[0]?.server_now ? Date.parse(rows[0].server_now) : Number.NaN;
        const clientMidpoint = (requestStartedAt + responseReceivedAt) / 2;
        setServerTimeOffsetMs(Number.isFinite(serverNow) ? serverNow - clientMidpoint : 0);
      }
    } catch (loadError) {
      if (requestId === quizLoadSequence.current) setError(errorMessage(loadError));
    } finally {
      if (requestId === quizLoadSequence.current) setLoading(false);
    }
  };

  useEffect(() => {
    void loadQuizzes();
    setActiveQuizId(null);
    setIsComposerOpen(false);
    setPreviewQuizId(null);
    setPreviewQuestions({});
    setServerTimeOffsetMs(0);
    setNotice(null);
    return () => {
      quizLoadSequence.current += 1;
    };
    // The course ID defines the data scope of this panel.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [courseId]);

  useEffect(() => {
    if (!courseId || !isTeacher || effectiveMode !== 'studio') {
      setSyllabusTopics([]);
      setGenerationTopicId('');
      setSyllabusTopicsError(null);
      setSyllabusTopicsLoading(false);
      return;
    }

    let active = true;
    setSyllabusTopics([]);
    setGenerationTopicId('');
    setSyllabusTopicsLoading(true);
    setSyllabusTopicsError(null);
    void api.listTopics(courseId, true)
      .then(({ topics }) => {
        if (!active) return;
        setSyllabusTopics(topics);
        setGenerationTopicId((current) => (
          topics.some((topic) => String(topic.topic_id) === current)
            ? current
            : String(topics[0]?.topic_id ?? '')
        ));
      })
      .catch((topicError: unknown) => {
        if (!active) return;
        setSyllabusTopics([]);
        setGenerationTopicId('');
        setSyllabusTopicsError(errorMessage(topicError));
      })
      .finally(() => {
        if (active) setSyllabusTopicsLoading(false);
      });

    return () => {
      active = false;
    };
  }, [courseId, effectiveMode, isTeacher]);

  useEffect(() => {
    if (!courseId || !isTeacher || effectiveMode !== 'studio') {
      setQuizCtPolicyLoading(false);
      setQuizCtPolicyError(null);
      return;
    }

    let active = true;
    setQuizCtPolicyLoading(true);
    setQuizCtPolicyError(null);
    void api.getQuizCtPolicy(courseId)
      .then((policy) => {
        if (active) setQuizCtPolicy(policy);
      })
      .catch((policyError: unknown) => {
        if (active) setQuizCtPolicyError(errorMessage(policyError));
      })
      .finally(() => {
        if (active) setQuizCtPolicyLoading(false);
      });

    return () => {
      active = false;
    };
  }, [courseId, effectiveMode, isTeacher]);

  useEffect(() => {
    if (
      focusQuizId === undefined
      || loading
      || handledCalendarQuizId.current === focusQuizId
      || !quizzes.some((quiz) => quiz.quiz_id === focusQuizId)
    ) {
      return;
    }
    handledCalendarQuizId.current = focusQuizId;
    const frame = window.requestAnimationFrame(() => {
      document.getElementById(`calendar-quiz-${focusQuizId}`)?.scrollIntoView({
        behavior: 'smooth',
        block: 'center',
      });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [focusQuizId, loading, quizzes]);

  useEffect(() => {
    if (!isTeacher || effectiveMode !== 'studio' || activeQuizId === null) {
      setQuizDetail(null);
      setGenerations([]);
      setSelectedCandidates([]);
      setResults([]);
      setTeacherAttemptReview(null);
      return;
    }
    let active = true;
    const loadTeacherWorkspace = async () => {
      setError(null);
      try {
        const [detail, generationSummaries, selected] = await Promise.all([
          api.getQuiz(activeQuizId),
          api.listQuizGenerations(activeQuizId),
          api.getSelectedQuizQuestions(activeQuizId),
        ]);
        const generationDetails = await loadGenerationDetails(activeQuizId, generationSummaries);
        const quizResults = detail.status === 'DRAFT' || !courseId
          ? []
          : await api.listQuizResults(courseId, activeQuizId);
        if (!active) return;
        setQuizDetail(detail);
        setGenerations(generationDetails);
        setSelectedCandidates(selected);
        setResults(quizResults);
        setPublishedTab(quizResults.length > 0 ? 'results' : 'answer-script');
      } catch (loadError) {
        if (active) setError(errorMessage(loadError));
      }
    };
    void loadTeacherWorkspace();
    return () => {
      active = false;
    };
  }, [activeQuizId, courseId, effectiveMode, isTeacher]);

  useEffect(() => {
    if (activeQuizId === null || !quizDetail) return;
    setGenerationCount(String(Math.max(1, Math.min(remainingCount || 1, 100))));
  }, [activeQuizId, quizDetail?.quiz_id, remainingCount]);

  const loadTeacherDetails = async () => {
    if (!activeQuizId || !courseId) return;
    const [detail, summaries, selected] = await Promise.all([
      api.getQuiz(activeQuizId),
      api.listQuizGenerations(activeQuizId),
      api.getSelectedQuizQuestions(activeQuizId),
    ]);
    const details = await loadGenerationDetails(activeQuizId, summaries);
    setQuizDetail(detail);
    setGenerations(details);
    setSelectedCandidates(selected);
    if (detail.status !== 'DRAFT') {
      setResults(await api.listQuizResults(courseId, activeQuizId));
    }
  };

  const resetComposer = () => {
    setTitle('');
    setRequiredCount('5');
    setTotalMarks('5');
    setDuration('15');
    setStartsAt('');
    setEndsAt('');
    setShowSchedule(false);
  };

  const createQuiz = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!courseId || !title.trim()) {
      setError('Enter a quiz title.');
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const created = await api.createQuiz(courseId, {
        title: title.trim(),
        question_count: Number(requiredCount),
        total_marks: Number(totalMarks),
        duration_minutes: Number(duration),
        start_time: quizDateTimeToIso(startsAt),
        end_time: quizDateTimeToIso(endsAt),
      });
      resetComposer();
      setIsComposerOpen(false);
      await loadQuizzes();
      setActiveQuizId(created.quiz_id);
    } catch (createError) {
      setError(errorMessage(createError));
    } finally {
      setBusy(false);
    }
  };

  const deleteDraftQuiz = async (quiz: BackendQuiz) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.deleteDraftQuiz(quiz.quiz_id);
      if (activeQuizId === quiz.quiz_id) setActiveQuizId(null);
      await loadQuizzes();
    } catch (deleteError) {
      setError(errorMessage(deleteError));
    } finally {
      setBusy(false);
    }
  };

  const runGeneration = async () => {
    if (!activeQuizId || syllabusTopicsLoading || !selectedGenerationTopic) {
      setError('Select a topic from the course syllabus before generating questions.');
      return;
    }
    setBusy(true);
    setIsGenerating(true);
    setError(null);
    setNotice(null);
    try {
      await api.generateQuizQuestions(activeQuizId, {
        topic_id: selectedGenerationTopic.topic_id,
        question_count: Number(generationCount),
        difficulty,
        instructions,
      });
      await loadTeacherDetails();
    } catch (generationError) {
      setError(errorMessage(generationError));
      try {
        await loadTeacherDetails();
      } catch {
        setError(errorMessage(generationError));
      }
    } finally {
      setIsGenerating(false);
      setBusy(false);
    }
  };

  const updateQuizCtPolicy = async (policy: QuizCtPolicy) => {
    if (!courseId) return;
    setQuizCtPolicySaving(true);
    setQuizCtPolicyError(null);
    try {
      const savedPolicy = await api.saveQuizCtPolicy(courseId, policy);
      setQuizCtPolicy(savedPolicy);
      window.dispatchEvent(new Event('classoverflow:gradebook-updated'));
      setNotice('CT marks will use the selected quiz score calculation.');
    } catch (policyError) {
      setQuizCtPolicyError(errorMessage(policyError));
    } finally {
      setQuizCtPolicySaving(false);
    }
  };

  const toggleCandidate = async (question: BackendQuizCandidate, shouldSelect: boolean) => {
    if (!activeQuizId) return;
    setBusy(true);
    setError(null);
    try {
      const updated = shouldSelect
        ? await api.selectQuizQuestions(activeQuizId, [question.generation_question_id])
        : await api.deselectQuizQuestion(activeQuizId, question.generation_question_id);
      setSelectedCandidates(updated);
    } catch (selectionError) {
      setError(errorMessage(selectionError));
      try {
        await loadTeacherDetails();
      } catch {
        setError(errorMessage(selectionError));
      }
    } finally {
      setBusy(false);
    }
  };

  const selectBatchRemaining = async (generation: BackendQuizGeneration) => {
    if (!activeQuizId || remainingCount <= 0) return;
    const candidateIds = (generation.questions ?? [])
      .filter((question) => !selectedIds.has(question.generation_question_id))
      .slice(0, remainingCount)
      .map((question) => question.generation_question_id);
    if (candidateIds.length === 0) return;

    setBusy(true);
    setError(null);
    try {
      const updated = await api.selectQuizQuestions(activeQuizId, candidateIds);
      setSelectedCandidates(updated);
    } catch (selectionError) {
      setError(errorMessage(selectionError));
      try {
        await loadTeacherDetails();
      } catch {
        setError(errorMessage(selectionError));
      }
    } finally {
      setBusy(false);
    }
  };

  const publishToClasswork = async () => {
    if (!activeQuizId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      if (!isFinalized) {
        await api.finalizeQuizQuestions(activeQuizId);
      }
      await api.publishQuiz(activeQuizId);
      await loadQuizzes();
      await loadTeacherDetails();
      setPublishedTab('answer-script');
      setNotice('Published to Classwork and streamed to connected Discord & Telegram channels without the answer script.');
    } catch (publishError) {
      setError(errorMessage(publishError));
      try {
        await loadTeacherDetails();
      } catch {
        setError(errorMessage(publishError));
      }
    } finally {
      setBusy(false);
    }
  };

  const closeQuiz = async () => {
    if (!activeQuizId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.closeQuiz(activeQuizId);
      await loadQuizzes();
      await loadTeacherDetails();
      setNotice('Quiz closed. Students can no longer start new attempts.');
    } catch (closeError) {
      setError(errorMessage(closeError));
    } finally {
      setBusy(false);
    }
  };

  const editQuizTiming = (quiz: BackendQuiz) => {
    setActiveQuizId(quiz.quiz_id);
    setEditingTimingQuizId(quiz.quiz_id);
    setTimingDuration(String(quiz.duration_minutes ?? 15));
    setTimingStartsAt(quizDateTimeFromIso(quiz.start_time));
    setTimingEndsAt(quizDateTimeFromIso(quiz.end_time));
    setError(null);
    setNotice(null);
  };

  const saveQuizTiming = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!activeQuiz || !courseId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.updateQuizTiming(activeQuiz.quiz_id, {
        duration_minutes: Number(timingDuration),
        start_time: quizDateTimeToIso(timingStartsAt),
        end_time: quizDateTimeToIso(timingEndsAt),
      });
      setEditingTimingQuizId(null);
      await loadQuizzes();
      setNotice('Quiz timing updated. Existing attempts keep their original expiry time.');
    } catch (timingError) {
      setError(errorMessage(timingError));
    } finally {
      setBusy(false);
    }
  };

  const toggleClassworkPreview = async (quizId: number) => {
    if (previewQuizId === quizId) {
      setPreviewQuizId(null);
      return;
    }
    setPreviewQuizId(quizId);
    if (previewQuestions[quizId]) return;
    setLoadingPreviewId(quizId);
    setError(null);
    try {
      const detail = await api.getQuiz(quizId);
      setPreviewQuestions((current) => ({
        ...current,
        [quizId]: detail.questions ?? [],
      }));
    } catch (previewError) {
      setError(errorMessage(previewError));
      setPreviewQuizId(null);
    } finally {
      setLoadingPreviewId(null);
    }
  };

  const viewTeacherAttempt = async (result: BackendQuizResultSummary) => {
    if (teacherAttemptReview?.attempt_id === result.attempt_id) {
      setTeacherAttemptReview(null);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setTeacherAttemptReview(await api.getQuizAttempt(result.attempt_id));
    } catch (reviewError) {
      setError(errorMessage(reviewError));
    } finally {
      setBusy(false);
    }
  };

  if (!courseId || (!canManage && !isLearner)) return null;

  /* ========================================================================
     CLASSWORK MODE (Students take MCQs; Teachers see streamed Classwork MCQs)
     ======================================================================== */
  if (effectiveMode === 'classwork') {
    if (isTeacher) {
      if (loading || publishedQuizzes.length === 0) return null;

      return (
        <section className="quiz-section" aria-labelledby="classwork-quizzes-title">
          <div className="page-head" style={{ marginBottom: 0 }}>
            <div>
              <h2 id="classwork-quizzes-title" className="section-title" style={{ marginBottom: 0 }}>
                Streamed MCQ quizzes
              </h2>
              <p className="page-sub">
                {publishedQuizzes.length} {publishedQuizzes.length === 1 ? 'quiz' : 'quizzes'} in Classwork · answer keys are teacher-only
              </p>
            </div>
          </div>

          {error && <p className="notice notice-negative" role="alert">{error}</p>}

          <ol className="assignment-list" aria-label="Published quizzes">
            {publishedQuizzes.map((quiz) => {
              const pill = quizStatusPill(quiz.status);
              const isOpen = previewQuizId === quiz.quiz_id;
              const questions = previewQuestions[quiz.quiz_id] ?? [];
              return (
                <li key={quiz.quiz_id}>
                  <article className="panel assignment" aria-labelledby={`classwork-quiz-${quiz.quiz_id}`}>
                    <header className="assignment-head">
                      <div className="assignment-head-main">
                        <div className="assignment-title-line">
                          <h3 className="assignment-title" id={`classwork-quiz-${quiz.quiz_id}`}>{quiz.title}</h3>
                          <span className={`pill ${pill.tone}`}>{pill.label}</span>
                          <span className="pill">Answers hidden</span>
                        </div>
                        <p className="assignment-meta num">
                          <span>{quiz.question_count} questions</span>
                          <span>{formatMarks(quiz.total_marks)}</span>
                          <span>{quiz.duration_minutes} min</span>
                          {quiz.end_time && <span>Closes {formatQuizDue(quiz.end_time)}</span>}
                        </p>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        aria-expanded={isOpen}
                        onClick={() => void toggleClassworkPreview(quiz.quiz_id)}
                      >
                        <Eye size={14} aria-hidden="true" />
                        <span>{isOpen ? 'Hide MCQ' : 'Preview MCQ'}</span>
                      </button>
                    </header>

                    {isOpen && (
                      <div className="assignment-block">
                        <div className="block-head">
                          <h4 className="block-title">Student view</h4>
                          <span className="block-note">Answer script stripped from Classwork &amp; stream</span>
                        </div>
                        {loadingPreviewId === quiz.quiz_id ? (
                          <p className="muted">Loading MCQ…</p>
                        ) : (
                          <div className="stack">
                            {questions.map((question, idx) => (
                              <article key={question.question_id} className="quiz-q-card">
                                <div className="quiz-q-head">
                                  <span className="quiz-q-stem">{idx + 1}. {question.question_text}</span>
                                  <span className="pill num">{formatMarks(question.marks)}</span>
                                </div>
                                <ul className="quiz-options-grid">
                                  {optionEntries(question).map(([option, value]) => (
                                    <li key={option} className="quiz-option-item">
                                      <span>
                                        <span className="quiz-option-key">{option}.</span>
                                        {value}
                                      </span>
                                    </li>
                                  ))}
                                </ul>
                              </article>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </article>
                </li>
              );
            })}
          </ol>
        </section>
      );
    }

    return (
      <StudentQuizAttempt
        quizzes={publishedQuizzes}
        loading={loading}
        readOnly={readOnly}
        serverTimeOffsetMs={serverTimeOffsetMs}
      />
    );
  }

  /* ========================================================================
     TEACHER AI STUDIO MODE (Quiz authoring, AI generation, teacher-only key)
     ======================================================================== */
  const draftCount = quizzes.filter((q) => q.status === 'DRAFT').length;
  const publishedCount = quizzes.length - draftCount;
  const studioSummary = quizzes.length === 0
    ? 'Generate MCQs with a teacher-only answer script and stream them to Classwork.'
    : [
      `${quizzes.length} ${quizzes.length === 1 ? 'quiz' : 'quizzes'}`,
      publishedCount > 0 ? `${publishedCount} published` : null,
      draftCount > 0 ? `${draftCount} ${draftCount === 1 ? 'draft' : 'drafts'}` : null,
    ].filter(Boolean).join(' · ');

  const progressPct = requiredQuestionCount > 0
    ? Math.min(100, Math.round(((isFinalized ? requiredQuestionCount : selectedCandidates.length) / requiredQuestionCount) * 100))
    : 0;

  return (
    <section className="panel quiz-section" aria-labelledby="course-quizzes-title">
      <div className="quiz-header">
        <div>
          <h2 id="course-quizzes-title" className="panel-title" style={{ fontSize: '1.25rem', marginBottom: '2px' }}>
            Quiz authoring
          </h2>
          <p className="panel-note">{studioSummary}</p>
        </div>
        {!isComposerOpen && (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            onClick={() => {
              setIsComposerOpen(true);
              setError(null);
              setNotice(null);
            }}
          >
            <Plus size={15} aria-hidden="true" />
            <span>New quiz</span>
          </button>
        )}
      </div>

      {error && <p className="notice notice-negative" role="alert">{error}</p>}
      {notice && <p className="notice notice-positive" role="status">{notice}</p>}

      {isTeacher && effectiveMode === 'studio' && (
        <>
          <div className="quiz-action-bar" style={{ marginBottom: '16px' }}>
            <label className="field" style={{ maxWidth: '420px' }}>
              <span className="field-label">Quiz scores in the CT mark</span>
              <select
                className="select input"
                value={quizCtPolicy}
                disabled={quizCtPolicyLoading || quizCtPolicySaving}
                onChange={(event) => {
                  const { value } = event.target;
                  if (value === 'AVERAGE' || value === 'LATEST' || value === 'SUM_CAPPED') {
                    void updateQuizCtPolicy(value);
                  }
                }}
              >
                <option value="AVERAGE">Average quiz percentages, scaled to CT maximum</option>
                <option value="LATEST">Latest completed quiz, scaled to CT maximum</option>
                <option value="SUM_CAPPED">Sum quiz scores, capped at CT maximum</option>
              </select>
            </label>
            {quizCtPolicyLoading && <span className="block-note">Loading CT policy…</span>}
            {quizCtPolicySaving && <span className="block-note">Updating CT marks…</span>}
          </div>
          {quizCtPolicyError && <p className="notice notice-negative" role="alert">{quizCtPolicyError}</p>}
        </>
      )}

      {isComposerOpen && (
        <form className="quiz-gen-box" onSubmit={(event) => void createQuiz(event)}>
          <div className="composer-head" style={{ marginBottom: 0 }}>
            <h3 className="panel-title" style={{ fontSize: '1.05rem' }}>New quiz</h3>
            <button
              type="button"
              className="btn btn-ghost btn-sm btn-icon"
              aria-label="Close new quiz form"
              onClick={() => {
                resetComposer();
                setIsComposerOpen(false);
              }}
            >
              <X size={15} aria-hidden="true" />
            </button>
          </div>

          <label className="field">
            <span className="field-label">Title</span>
            <input
              className="input"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              placeholder="e.g. Quiz 1: Architectural Patterns"
              required
              maxLength={200}
            />
          </label>

          <div className="quiz-field-row">
            <label className="field">
              <span className="field-label">Questions</span>
              <input
                className="input num"
                type="number"
                min="1"
                max="100"
                value={requiredCount}
                onChange={(event) => setRequiredCount(event.target.value)}
                required
              />
            </label>
            <label className="field">
              <span className="field-label">Total marks</span>
              <input
                className="input num"
                type="number"
                min="0.01"
                step="0.01"
                value={totalMarks}
                onChange={(event) => setTotalMarks(event.target.value)}
                required
              />
            </label>
            <label className="field">
              <span className="field-label">Duration (min)</span>
              <input
                className="input num"
                type="number"
                min="1"
                max="600"
                value={duration}
                onChange={(event) => setDuration(event.target.value)}
                required
              />
            </label>
          </div>

          <div>
            <button
              type="button"
              className="link-button"
              style={{ fontSize: '0.82rem', fontFamily: 'var(--font-display)', display: 'inline-flex', alignItems: 'center', gap: '4px' }}
              onClick={() => setShowSchedule((current) => !current)}
            >
              <span>{showSchedule ? 'Hide schedule window' : 'Set availability window (optional)'}</span>
              <ChevronDown
                size={13}
                aria-hidden="true"
                style={{ transform: showSchedule ? 'rotate(180deg)' : undefined, transition: 'transform 0.15s ease' }}
              />
            </button>
          </div>

          {showSchedule && (
            <div className="split">
              <label className="field">
                <span className="field-label">Available from ({QUIZ_TIME_ZONE})</span>
                <input className="input num" type="datetime-local" value={startsAt} onChange={(event) => setStartsAt(event.target.value)} />
              </label>
              <label className="field">
                <span className="field-label">Available until ({QUIZ_TIME_ZONE})</span>
                <input className="input num" type="datetime-local" value={endsAt} onChange={(event) => setEndsAt(event.target.value)} />
              </label>
              <p className="block-note">Quiz schedule times are interpreted in {QUIZ_TIME_ZONE}.</p>
            </div>
          )}

          <div className="composer-foot" style={{ marginTop: 0 }}>
            <span className="block-note">Creates a draft where you can generate and pick AI questions.</span>
            <div className="composer-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  resetComposer();
                  setIsComposerOpen(false);
                }}
              >
                Discard
              </button>
              <button className="btn btn-primary btn-sm" disabled={busy} type="submit">
                {busy ? 'Creating…' : 'Create draft'}
              </button>
            </div>
          </div>
        </form>
      )}

      {loading ? (
        <p className="muted" style={{ fontSize: '0.88rem' }}>Loading quizzes…</p>
      ) : quizzes.length === 0 ? (
        !isComposerOpen && (
          <p className="muted" style={{ fontSize: '0.88rem' }}>
            No quizzes yet.{' '}
            <button type="button" className="link-button" onClick={() => setIsComposerOpen(true)}>
              Create the first quiz
            </button>
          </p>
        )
      ) : (
        <div className="stack" style={{ gap: '8px' }}>
          {quizzes.map((quiz) => {
            const pill = quizStatusPill(quiz.status);
            const isSelected = activeQuizId === quiz.quiz_id;
            return (
              <div id={`calendar-quiz-${quiz.quiz_id}`} key={quiz.quiz_id} className={`quiz-list-row${isSelected ? ' is-active' : ''}`}>
                <div className="quiz-list-main">
                  <div className="quiz-list-title">
                    <span>{quiz.title}</span>
                    <span className={`pill ${pill.tone}`}>{pill.label}</span>
                  </div>
                  <div className="quiz-list-meta num">
                    {quiz.question_count} questions · {formatMarks(quiz.total_marks)} · {quiz.duration_minutes} min
                    {quiz.end_time ? ` · Closes ${formatQuizDue(quiz.end_time)}` : ''}
                  </div>
                </div>
                <div className="quiz-action-group">
                  <button
                    className={`btn btn-sm ${isSelected ? 'btn-primary' : 'btn-secondary'}`}
                    type="button"
                    onClick={() => {
                      setNotice(null);
                      setEditingTimingQuizId(null);
                      setActiveQuizId(isSelected ? null : quiz.quiz_id);
                    }}
                  >
                    {isSelected ? 'Close' : quiz.status === 'DRAFT' ? 'Generate & review' : 'Results & key'}
                  </button>
                  {quiz.status === 'DRAFT' && (
                    <HoldButton
                      className="btn btn-ghost btn-sm btn-icon"
                      disabled={busy}
                      aria-label={`Delete draft ${quiz.title}`}
                      action="delete this draft quiz"
                      consequence="Its generated questions are deleted too."
                      onConfirm={() => void deleteDraftQuiz(quiz)}
                    >
                      <Trash2 size={14} aria-hidden="true" />
                    </HoldButton>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {activeQuiz && (
        <div className="quiz-workspace">
          <div className="quiz-header">
            <div>
              <div className="quiz-list-title">
                <h3 className="panel-title" style={{ fontSize: '1.15rem' }}>{activeQuiz.title}</h3>
                <span className={`pill ${quizStatusPill(activeQuiz.status).tone}`}>
                  {quizStatusPill(activeQuiz.status).label}
                </span>
              </div>
              <p className="panel-note num">
                {activeQuiz.question_count} questions · {formatMarks(activeQuiz.total_marks)} · {activeQuiz.duration_minutes} min
              </p>
            </div>
            <div className="quiz-action-group">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={busy}
                onClick={() => editQuizTiming(activeQuiz)}
              >
                Edit timing
              </button>
              {activeQuiz.status === 'PUBLISHED' && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={busy}
                  onClick={() => void closeQuiz()}
                >
                  Close quiz
                </button>
              )}
              <button
                type="button"
                className="btn btn-ghost btn-sm btn-icon"
                aria-label="Close quiz workspace"
                onClick={() => {
                  setEditingTimingQuizId(null);
                  setActiveQuizId(null);
                }}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
          </div>

          {editingTimingQuizId === activeQuiz.quiz_id && (
            <form className="quiz-gen-box" onSubmit={(event) => void saveQuizTiming(event)}>
              <h4 className="panel-title">Edit quiz timing</h4>
              <div className="quiz-field-row">
                <label className="field">
                  <span className="field-label">Duration (min)</span>
                  <input
                    className="input num"
                    type="number"
                    min="1"
                    max="600"
                    value={timingDuration}
                    onChange={(event) => setTimingDuration(event.target.value)}
                    required
                  />
                </label>
                <label className="field">
                  <span className="field-label">Available from ({QUIZ_TIME_ZONE})</span>
                  <input
                    className="input num"
                    type="datetime-local"
                    value={timingStartsAt}
                    onChange={(event) => setTimingStartsAt(event.target.value)}
                  />
                </label>
                <label className="field">
                  <span className="field-label">Available until ({QUIZ_TIME_ZONE})</span>
                  <input
                    className="input num"
                    type="datetime-local"
                    value={timingEndsAt}
                    onChange={(event) => setTimingEndsAt(event.target.value)}
                  />
                </label>
              </div>
              <p className="block-note">
                Leave either availability time blank for no limit. Existing attempts keep their original expiry.
              </p>
              <div className="quiz-action-group">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={busy}
                  onClick={() => setEditingTimingQuizId(null)}
                >
                  Cancel
                </button>
                <button className="btn btn-primary btn-sm" type="submit" disabled={busy}>
                  {busy ? 'Saving…' : 'Save timing'}
                </button>
              </div>
            </form>
          )}

          {/* DRAFT WORKSPACE */}
          {activeQuiz.status === 'DRAFT' && !isFinalized && (
            <>
              <div className="quiz-gen-box">
                <div className="quiz-gen-grid">
                  <label className="field">
                    <span className="field-label">Syllabus topic</span>
                    <select
                      className="select input"
                      value={generationTopicId}
                      onChange={(event) => setGenerationTopicId(event.target.value)}
                      disabled={syllabusTopicsLoading || syllabusTopics.length === 0}
                    >
                      <option value="">
                        {syllabusTopicsLoading ? 'Loading syllabus topics…' : 'Select a syllabus topic'}
                      </option>
                      {syllabusTopics.map((topic) => (
                        <option key={topic.topic_id} value={topic.topic_id}>
                          {topic.sequence_no}. {topic.topic_name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="field">
                    <span className="field-label">Generate</span>
                    <input
                      className="input num"
                      type="number"
                      min="1"
                      max="100"
                      value={generationCount}
                      onChange={(event) => setGenerationCount(event.target.value)}
                      disabled={remainingCount === 0}
                    />
                  </label>
                  <label className="field">
                    <span className="field-label">Difficulty</span>
                    <select className="select input" value={difficulty} onChange={(event) => setDifficulty(event.target.value)}>
                      <option value="easy">Easy</option>
                      <option value="medium">Medium</option>
                      <option value="hard">Hard</option>
                    </select>
                  </label>
                </div>

                <label className="field">
                  <span className="field-label">Focus notes <span className="field-optional">(optional)</span></span>
                  <input
                    className="input"
                    value={instructions}
                    onChange={(event) => setInstructions(event.target.value)}
                    placeholder="e.g. Conceptual trade-offs, practical scenarios, avoid trick wording"
                    maxLength={2000}
                  />
                </label>

                {syllabusTopicsError ? (
                  <p className="notice notice-negative" role="alert">{syllabusTopicsError}</p>
                ) : syllabusTopics.length === 0 && !syllabusTopicsLoading ? (
                  <p className="block-note">Add topics to the course syllabus before generating quiz questions.</p>
                ) : (
                  <p className="block-note">
                    Generate more batches from other syllabus topics to include multiple topics in this quiz.
                  </p>
                )}

                <div className="quiz-action-bar">
                  <div className="quiz-action-group">
                    <ProgressButton
                      type="button"
                      className={`btn btn-sm ${canPublishDraft ? 'btn-secondary' : 'btn-primary'}`}
                      busy={isGenerating}
                      busyLabel="Generating…"
                      disabled={busy || syllabusTopicsLoading || remainingCount === 0 || !selectedGenerationTopic}
                      onClick={() => void runGeneration()}
                    >
                      <Sparkles size={14} aria-hidden="true" />
                      <span>{visibleGenerations.length ? 'Generate more' : 'Generate MCQs'}</span>
                    </ProgressButton>

                    <span className="quiz-progress-meta num">
                      <span className="quiz-progress-bar" aria-hidden="true">
                        <span className="quiz-progress-fill" style={{ width: `${progressPct}%` }} />
                      </span>
                      <span>{selectedCandidates.length} / {requiredQuestionCount} selected</span>
                    </span>
                  </div>

                  <button
                    type="button"
                    className="btn btn-primary btn-sm"
                    disabled={busy || !canPublishDraft}
                    onClick={() => void publishToClasswork()}
                  >
                    <Send size={14} aria-hidden="true" />
                    <span>{busy && canPublishDraft && !isGenerating ? 'Publishing…' : 'Publish to classwork'}</span>
                  </button>
                </div>

                <span className="quiz-stream-hint">
                  <EyeOff size={13} aria-hidden="true" />
                  <span>Answer script stays teacher-only; publishing auto-streams the MCQ to Classwork, Discord &amp; Telegram without answers.</span>
                </span>
              </div>

              {latestFailedGeneration && !error && (
                <p className="notice notice-negative" role="alert">
                  {latestFailedGeneration.failure_reason || 'AI question generation failed. Please try again.'}
                </p>
              )}

              {visibleGenerations.map((generation, batchIndex) => {
                const batchQuestions = generation.questions ?? [];
                const unselectedInBatch = batchQuestions.filter(
                  (question) => !selectedIds.has(question.generation_question_id),
                );
                const canSelectMoreFromBatch = remainingCount > 0 && unselectedInBatch.length > 0 && generation.status === 'COMPLETED';
                return (
                  <section key={generation.generation_id} className="quiz-batch">
                    <div className="quiz-batch-head">
                      <div>
                        <h4 className="panel-title" style={{ fontSize: '0.96rem' }}>
                          Batch {batchIndex + 1} · {generation.topic}
                        </h4>
                        <span className="panel-note">
                          {batchQuestions.length} MCQs · {generation.difficulty}
                        </span>
                      </div>
                      {canSelectMoreFromBatch && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={busy}
                          onClick={() => void selectBatchRemaining(generation)}
                        >
                          {unselectedInBatch.length <= remainingCount
                            ? `Select all (${unselectedInBatch.length})`
                            : `Select ${remainingCount} remaining`}
                        </button>
                      )}
                    </div>

                    <div className="stack" style={{ gap: '10px' }}>
                      {batchQuestions.map((question, qIndex) => {
                        const checked = selectedIds.has(question.generation_question_id);
                        return (
                          <article
                            key={question.generation_question_id}
                            className={`quiz-q-card${checked ? ' is-selected' : ''}`}
                          >
                            <div className="quiz-q-head">
                              <label className="quiz-q-check">
                                <input
                                  type="checkbox"
                                  checked={checked}
                                  disabled={busy || generation.status !== 'COMPLETED' || (!checked && remainingCount === 0)}
                                  onChange={(event) => void toggleCandidate(question, event.target.checked)}
                                />
                                <span className="quiz-q-stem">
                                  {qIndex + 1}. {question.question_text}
                                </span>
                              </label>
                              <span className="pill num">{formatMarks(question.marks)}</span>
                            </div>

                            <ul className="quiz-options-grid">
                              {optionEntries(question).map(([option, value]) => {
                                const isCorrect = option === question.correct_option;
                                return (
                                  <li key={option} className={`quiz-option-item${isCorrect ? ' is-correct' : ''}`}>
                                    <span>
                                      <span className="quiz-option-key">{option}.</span>
                                      {value}
                                    </span>
                                    {isCorrect && <Check size={14} aria-hidden="true" style={{ flex: 'none' }} />}
                                  </li>
                                );
                              })}
                            </ul>

                            <div className="quiz-answer-script">
                              <span className="quiz-answer-script-label">
                                <EyeOff size={12} aria-hidden="true" />
                                <span>Answer script (teacher only) · Correct: {question.correct_option}</span>
                              </span>
                              <span>{question.explanation}</span>
                            </div>
                          </article>
                        );
                      })}
                    </div>
                  </section>
                );
              })}
            </>
          )}

          {/* FINALIZED DRAFT READY TO PUBLISH */}
          {activeQuiz.status === 'DRAFT' && isFinalized && (
            <div className="stack">
              <div className="quiz-action-bar" style={{ borderTop: 'none', paddingTop: 0 }}>
                <span className="quiz-stream-hint">
                  <EyeOff size={13} aria-hidden="true" />
                  <span>{finalizedQuestions.length} finalized questions ready · answer script will be stripped when published.</span>
                </span>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busy}
                  onClick={() => void publishToClasswork()}
                >
                  <Send size={14} aria-hidden="true" />
                  <span>{busy ? 'Publishing…' : 'Publish to classwork'}</span>
                </button>
              </div>
              <div className="stack" style={{ gap: '10px' }}>
                {finalizedQuestions.map((question, qIndex) => (
                  <article key={question.question_id} className="quiz-q-card">
                    <div className="quiz-q-head">
                      <span className="quiz-q-stem">{qIndex + 1}. {question.question_text}</span>
                      <span className="pill num">{formatMarks(question.marks)}</span>
                    </div>
                    <ul className="quiz-options-grid">
                      {optionEntries(question).map(([option, value]) => {
                        const isCorrect = option === question.correct_option;
                        return (
                          <li key={option} className={`quiz-option-item${isCorrect ? ' is-correct' : ''}`}>
                            <span>
                              <span className="quiz-option-key">{option}.</span>
                              {value}
                            </span>
                            {isCorrect && <Check size={14} aria-hidden="true" style={{ flex: 'none' }} />}
                          </li>
                        );
                      })}
                    </ul>
                    {question.explanation && (
                      <div className="quiz-answer-script">
                        <span className="quiz-answer-script-label">
                          <EyeOff size={12} aria-hidden="true" />
                          <span>Answer script (teacher only) · Correct: {question.correct_option}</span>
                        </span>
                        <span>{question.explanation}</span>
                      </div>
                    )}
                  </article>
                ))}
              </div>
            </div>
          )}

          {/* PUBLISHED / CLOSED WORKSPACE */}
          {activeQuiz.status !== 'DRAFT' && (
            <div className="stack">
              <GlideGroup className="segmented" role="group" aria-label="Quiz view">
                <button
                  type="button"
                  aria-pressed={publishedTab === 'results'}
                  onClick={() => setPublishedTab('results')}
                >
                  Results <span className="num muted">{results.length}</span>
                </button>
                <button
                  type="button"
                  aria-pressed={publishedTab === 'answer-script'}
                  onClick={() => setPublishedTab('answer-script')}
                >
                  Answer script <span className="num muted">{finalizedQuestions.length}</span>
                </button>
              </GlideGroup>

              {publishedTab === 'results' ? (
                results.length === 0 ? (
                  <p className="muted" style={{ fontSize: '0.88rem' }}>No student attempts yet.</p>
                ) : (
                  <div className="stack" style={{ gap: '8px' }}>
                    {results.map((result) => {
                      const statusBadge = attemptStatusPill(result.attempt_status);
                      const isExpanded = teacherAttemptReview?.attempt_id === result.attempt_id;
                      return (
                        <div key={result.attempt_id} className="quiz-q-card">
                          <div className="roster-line">
                            <span
                              className="avatar"
                              style={{ backgroundColor: getPersonTint(result.student_name) }}
                              aria-hidden="true"
                            >
                              {getInitials(result.student_name)}
                            </span>
                            <div className="roster-who">
                              <span className="roster-name">{result.student_name}</span>
                              <span className="roster-when num">
                                {result.submitted_at ? `Submitted ${formatQuizDue(result.submitted_at)}` : 'Attempt in progress'}
                              </span>
                            </div>
                            <span className={`pill ${statusBadge.tone}`}>{statusBadge.label}</span>
                            <span className="roster-score num">
                              {result.score !== null ? <>{result.score}<span> / {activeQuiz.total_marks}</span></> : <span>—</span>}
                            </span>
                          </div>
                          <div>
                            <button
                              type="button"
                              className="link-button"
                              style={{ fontSize: '0.8rem', fontFamily: 'var(--font-display)' }}
                              disabled={busy}
                              onClick={() => void viewTeacherAttempt(result)}
                            >
                              {isExpanded ? 'Hide responses' : 'Inspect responses'}
                            </button>
                          </div>
                          {isExpanded && teacherAttemptReview?.answers && (
                            <div className="stack" style={{ gap: '6px', paddingTop: '8px', borderTop: '1px solid var(--rule)' }}>
                              {teacherAttemptReview.answers.map((answer, idx) => (
                                <div key={answer.question_id} style={{ fontSize: '0.84rem', display: 'flex', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' }}>
                                  <span>
                                    <strong>{idx + 1}.</strong> {answer.question_text}
                                  </span>
                                  <span className="num" style={{ color: answer.is_correct ? 'var(--positive)' : 'var(--negative)', fontFamily: 'var(--font-display)' }}>
                                    Selected {answer.selected_option ?? '—'} · Key {answer.correct_option} ({answer.earned_marks}/{answer.marks})
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )
              ) : (
                <div className="stack" style={{ gap: '10px' }}>
                  <span className="quiz-stream-hint">
                    <EyeOff size={13} aria-hidden="true" />
                    <span>Teacher-only answer script. Students receive only the MCQ questions and options in Classwork and streams.</span>
                  </span>
                  {finalizedQuestions.map((question, qIndex) => (
                    <article key={question.question_id} className="quiz-q-card">
                      <div className="quiz-q-head">
                        <span className="quiz-q-stem">{qIndex + 1}. {question.question_text}</span>
                        <span className="pill num">{formatMarks(question.marks)}</span>
                      </div>
                      <ul className="quiz-options-grid">
                        {optionEntries(question).map(([option, value]) => {
                          const isCorrect = option === question.correct_option;
                          return (
                            <li key={option} className={`quiz-option-item${isCorrect ? ' is-correct' : ''}`}>
                              <span>
                                <span className="quiz-option-key">{option}.</span>
                                {value}
                              </span>
                              {isCorrect && <Check size={14} aria-hidden="true" style={{ flex: 'none' }} />}
                            </li>
                          );
                        })}
                      </ul>
                      {question.explanation && (
                        <div className="quiz-answer-script">
                          <span className="quiz-answer-script-label">
                            <EyeOff size={12} aria-hidden="true" />
                            <span>Answer script (teacher only) · Correct: {question.correct_option}</span>
                          </span>
                          <span>{question.explanation}</span>
                        </div>
                      )}
                    </article>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
};
