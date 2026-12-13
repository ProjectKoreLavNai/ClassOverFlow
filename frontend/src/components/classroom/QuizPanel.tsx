import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Check,
  ChevronDown,
  Clock,
  Eye,
  EyeOff,
  Plus,
  Send,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import {
  ApiError,
  type BackendQuiz,
  type BackendQuizAttempt,
  type BackendQuizCandidate,
  type BackendQuizGeneration,
  type BackendQuizQuestion,
  type BackendQuizResultSummary,
  api,
} from '../../services/api';
import { formatDue } from '../../utils/assignmentFormat';
import { getInitials, getPersonTint } from '../../utils/courseTheme';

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

const attemptStorageKey = (quizId: number) => `classoverflow:quiz-attempt:${quizId}`;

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

const localDateToIso = (value: string) => (value ? new Date(value).toISOString() : null);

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

const formatTimer = (seconds: number) => {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${mins}:${String(secs).padStart(2, '0')}`;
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
  const handledCalendarQuizId = useRef<number | null>(null);
  const [quizDetail, setQuizDetail] = useState<BackendQuiz | null>(null);
  const [generations, setGenerations] = useState<BackendQuizGeneration[]>([]);
  const [selectedCandidates, setSelectedCandidates] = useState<BackendQuizCandidate[]>([]);
  const [results, setResults] = useState<BackendQuizResultSummary[]>([]);
  const [publishedTab, setPublishedTab] = useState<'results' | 'answer-script'>('results');
  const [teacherAttemptReview, setTeacherAttemptReview] = useState<BackendQuizAttempt | null>(null);

  // Generation controls
  const [generationTopic, setGenerationTopic] = useState('');
  const [generationCount, setGenerationCount] = useState('5');
  const [difficulty, setDifficulty] = useState('medium');
  const [instructions, setInstructions] = useState('');

  // Teacher classwork preview (student-facing MCQ without answers)
  const [previewQuizId, setPreviewQuizId] = useState<number | null>(null);
  const [previewQuestions, setPreviewQuestions] = useState<Record<number, BackendQuizQuestion[]>>({});
  const [loadingPreviewId, setLoadingPreviewId] = useState<number | null>(null);

  // Student attempt state
  const [studentQuizId, setStudentQuizId] = useState<number | null>(null);
  const [attempt, setAttempt] = useState<BackendQuizAttempt | null>(null);
  const [answers, setAnswers] = useState<Record<number, 'A' | 'B' | 'C' | 'D'>>({});
  const [answersReadyForAttempt, setAnswersReadyForAttempt] = useState<number | null>(null);
  const [clock, setClock] = useState(Date.now());

  const quizLoadSequence = useRef(0);
  const answerSaveQueue = useRef<Promise<void>>(Promise.resolve());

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
  const remainingSeconds = attempt?.expires_at
    ? Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - clock) / 1000))
    : 0;
  const answeredCount = useMemo(
    () => Object.values(answers).filter(Boolean).length,
    [answers],
  );

  const loadQuizzes = async () => {
    const requestId = ++quizLoadSequence.current;
    if (!courseId) {
      setQuizzes([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const rows = await api.listCourseQuizzes(courseId);
      if (requestId === quizLoadSequence.current) setQuizzes(rows);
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
    setStudentQuizId(null);
    setAttempt(null);
    setAnswersReadyForAttempt(null);
    setNotice(null);
    return () => {
      quizLoadSequence.current += 1;
    };
    // The course ID defines the data scope of this panel.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [courseId]);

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
        setGenerationTopic(detail.title);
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

  useEffect(() => {
    if (!attempt || attempt.status !== 'IN_PROGRESS') return;
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [attempt?.attempt_id, attempt?.status]);

  useEffect(() => {
    if (!isLearner || studentQuizId !== null) return;
    const timer = window.setInterval(() => setClock(Date.now()), 5000);
    return () => window.clearInterval(timer);
  }, [isLearner, studentQuizId]);

  useEffect(() => {
    if (readOnly || !attempt || attempt.status !== 'IN_PROGRESS' || remainingSeconds > 0) return;
    let active = true;
    let timer: number | undefined;
    const pollExpiredAttempt = async (): Promise<void> => {
      try {
        const updated = await api.getQuizAttempt(attempt.attempt_id);
        if (!active) return;
        setAttempt(updated);
        if (updated.status === 'IN_PROGRESS' && active) {
          timer = window.setTimeout(() => void pollExpiredAttempt(), 3000);
        }
      } catch (pollError) {
        if (active) setError(errorMessage(pollError));
        if (active) timer = window.setTimeout(() => void pollExpiredAttempt(), 3000);
      }
    };
    void pollExpiredAttempt();
    return () => {
      active = false;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, [attempt?.attempt_id, attempt?.status, readOnly, remainingSeconds]);

  useEffect(() => {
    if (
      !attempt ||
      readOnly ||
      attempt.status !== 'IN_PROGRESS' ||
      answersReadyForAttempt !== attempt.attempt_id ||
      busy
    ) return;
    const timer = window.setTimeout(() => {
      const payload = Object.entries(answers).map(([questionId, selectedOption]) => ({
        question_id: Number(questionId),
        selected_option: selectedOption,
      }));
      const save = answerSaveQueue.current
        .catch(() => undefined)
        .then(() => api.saveQuizAttemptAnswers(attempt.attempt_id, payload));
      answerSaveQueue.current = save.then(
        () => undefined,
        async (saveError) => {
          try {
            const updated = await api.getQuizAttempt(attempt.attempt_id);
            setAttempt(updated);
            setError(
              updated.status === 'IN_PROGRESS'
                ? errorMessage(saveError)
                : null,
            );
          } catch {
            setError(errorMessage(saveError));
          }
        },
      );
    }, 350);
    return () => window.clearTimeout(timer);
  }, [answers, answersReadyForAttempt, attempt?.attempt_id, attempt?.status, busy, readOnly]);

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
        start_time: localDateToIso(startsAt),
        end_time: localDateToIso(endsAt),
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
    if (!window.confirm(`Delete the draft quiz "${quiz.title}" and its generated questions?`)) return;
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
    if (!activeQuizId || !generationTopic.trim()) {
      setError('Enter a topic for question generation.');
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await api.generateQuizQuestions(activeQuizId, {
        topic: generationTopic.trim(),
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
      setBusy(false);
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

  const openStudentAttempt = async (quiz: BackendQuiz) => {
    if (readOnly) return;
    setBusy(true);
    setError(null);
    setStudentQuizId(quiz.quiz_id);
    setAttempt(null);
    setAnswers({});
    setAnswersReadyForAttempt(null);
    try {
      const storageKey = attemptStorageKey(quiz.quiz_id);
      const storedAttemptId = window.sessionStorage.getItem(storageKey);
      let started: BackendQuizAttempt;
      if (storedAttemptId) {
        try {
          started = await api.getQuizAttempt(Number(storedAttemptId));
        } catch (attemptError) {
          if (!(attemptError instanceof ApiError) || attemptError.status !== 404) throw attemptError;
          window.sessionStorage.removeItem(storageKey);
          started = await api.startQuizAttempt(quiz.quiz_id);
        }
      } else {
        started = await api.startQuizAttempt(quiz.quiz_id);
      }
      window.sessionStorage.setItem(attemptStorageKey(quiz.quiz_id), String(started.attempt_id));
      const savedAnswers: Record<number, 'A' | 'B' | 'C' | 'D'> = {};
      Object.entries(started.selected_answers ?? {}).forEach(([questionId, option]) => {
        if (option) savedAnswers[Number(questionId)] = option;
      });
      setAnswers(savedAnswers);
      setAttempt(started);
      setAnswersReadyForAttempt(started.attempt_id);
      setClock(Date.now());
    } catch (startError) {
      setError(errorMessage(startError));
    } finally {
      setBusy(false);
    }
  };

  const submitAnswers = async () => {
    if (readOnly || !attempt) return;
    setBusy(true);
    setError(null);
    try {
      await answerSaveQueue.current.catch(() => undefined);
      const submitted = await api.submitQuizAttempt(
        attempt.attempt_id,
        Object.entries(answers).map(([questionId, selectedOption]) => ({
          question_id: Number(questionId),
          selected_option: selectedOption,
        })),
      );
      setAttempt(submitted);
    } catch (submitError) {
      setError(errorMessage(submitError));
      try {
        const current = await api.getQuizAttempt(attempt.attempt_id);
        setAttempt(current);
        if (current.status !== 'IN_PROGRESS') setError(null);
      } catch {
        setError(errorMessage(submitError));
      }
    } finally {
      setBusy(false);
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

  const closeStudentAttempt = () => {
    setStudentQuizId(null);
    setAttempt(null);
    setAnswers({});
    setAnswersReadyForAttempt(null);
    setError(null);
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
                          {quiz.end_time && <span>Closes {formatDue(quiz.end_time)}</span>}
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

    // Learner Classwork View
    const activeStudentQuiz = publishedQuizzes.find((quiz) => quiz.quiz_id === studentQuizId) ?? null;

    return (
      <section className="quiz-section" aria-labelledby="course-quizzes-title">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <div>
            <h2 id="course-quizzes-title" className="section-title" style={{ marginBottom: 0 }}>Quizzes</h2>
            <p className="page-sub">
              {loading
                ? 'Loading quizzes…'
                : publishedQuizzes.length === 0
                  ? 'No quizzes have been published yet.'
                  : `${publishedQuizzes.length} ${publishedQuizzes.length === 1 ? 'quiz' : 'quizzes'} · timed and graded automatically`}
            </p>
          </div>
        </div>

        {error && <p className="notice notice-negative" role="alert">{error}</p>}

        {!loading && publishedQuizzes.length > 0 && (
          <ol className="assignment-list" aria-label="Quizzes">
            {publishedQuizzes.map((quiz) => {
              const start = quiz.start_time ? Date.parse(quiz.start_time) : Number.NEGATIVE_INFINITY;
              const end = quiz.end_time ? Date.parse(quiz.end_time) : Number.POSITIVE_INFINITY;
              const now = clock;
              const notStarted = now < start;
              const ended = now > end;
              const withinWindow = !notStarted && !ended;
              const hasStoredAttempt = Boolean(window.sessionStorage.getItem(attemptStorageKey(quiz.quiz_id)));
              const pill = quiz.status === 'CLOSED' || ended
                ? { label: 'Closed', tone: '' }
                : notStarted
                  ? { label: 'Scheduled', tone: 'pill-warning' }
                  : { label: 'Open', tone: 'pill-positive' };

              return (
                <li key={quiz.quiz_id}>
                  <article id={`calendar-quiz-${quiz.quiz_id}`} className="panel assignment" aria-labelledby={`student-quiz-${quiz.quiz_id}`}>
                    <header className="assignment-head">
                      <div className="assignment-head-main">
                        <div className="assignment-title-line">
                          <h3 className="assignment-title" id={`student-quiz-${quiz.quiz_id}`}>{quiz.title}</h3>
                          <span className={`pill ${pill.tone}`}>{pill.label}</span>
                        </div>
                        <p className="assignment-meta num">
                          <span>{quiz.question_count} questions</span>
                          <span>{formatMarks(quiz.total_marks)}</span>
                          <span>{quiz.duration_minutes} min</span>
                          {quiz.start_time && notStarted && <span>Opens {formatDue(quiz.start_time)}</span>}
                          {quiz.end_time && <span>Closes {formatDue(quiz.end_time)}</span>}
                        </p>
                      </div>
                      <button
                        className="btn btn-primary btn-sm"
                        type="button"
                        disabled={readOnly || busy || (quiz.status !== 'PUBLISHED' && !hasStoredAttempt) || (!withinWindow && !hasStoredAttempt)}
                        onClick={() => void openStudentAttempt(quiz)}
                        title={withinWindow ? undefined : 'Outside the available quiz window'}
                      >
                        {hasStoredAttempt ? 'Resume / score' : 'Start quiz'}
                      </button>
                    </header>
                  </article>
                </li>
              );
            })}
          </ol>
        )}

        {studentQuizId !== null && (
          <section className="panel stack" aria-labelledby="student-attempt-title">
            <div className="composer-head" style={{ marginBottom: 0 }}>
              <h3 id="student-attempt-title" className="panel-title">
                {activeStudentQuiz?.title ?? 'Quiz attempt'}
              </h3>
              <button type="button" className="btn btn-ghost btn-sm btn-icon" aria-label="Close quiz" onClick={closeStudentAttempt}>
                <X size={16} aria-hidden="true" />
              </button>
            </div>

            {!attempt && <p className="muted">Opening your quiz…</p>}

            {attempt?.status === 'IN_PROGRESS' && (
              <>
                <div className="quiz-timer-bar">
                  <span
                    className={`quiz-timer-value num${remainingSeconds <= 60 ? ' is-urgent' : ''}`}
                    aria-live="polite"
                  >
                    <Clock size={15} aria-hidden="true" />
                    <span>Time left {formatTimer(remainingSeconds)}</span>
                  </span>
                  <span className="block-note num">
                    {answeredCount} of {(attempt.questions ?? []).length} answered · saved automatically
                  </span>
                </div>

                <div className="stack">
                  {(attempt.questions ?? []).map((question, index) => (
                    <article key={question.question_id} className="quiz-q-card">
                      <div className="quiz-q-head">
                        <h4 className="quiz-q-stem">
                          {index + 1}. {question.question_text}
                        </h4>
                        <span className="pill num">{formatMarks(question.marks)}</span>
                      </div>
                      <div className="stack" style={{ gap: '8px' }}>
                        {optionEntries(question).map(([option, value]) => {
                          const chosen = answers[question.question_id] === option;
                          return (
                            <label
                              key={option}
                              className={`quiz-option-choice${chosen ? ' is-chosen' : ''}`}
                            >
                              <input
                                type="radio"
                                name={`question-${question.question_id}`}
                                value={option}
                                checked={chosen}
                                disabled={readOnly || remainingSeconds === 0 || busy}
                                onChange={() => setAnswers((current) => ({ ...current, [question.question_id]: option }))}
                              />
                              <span>
                                <span className="quiz-option-key">{option}.</span>
                                {value}
                              </span>
                            </label>
                          );
                        })}
                      </div>
                    </article>
                  ))}
                </div>

                <div className="composer-foot" style={{ marginTop: 0 }}>
                  <span className="block-note">
                    {remainingSeconds === 0
                      ? 'Time expired — finalizing your submission…'
                      : 'Review your selections before submitting.'}
                  </span>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={readOnly || busy || remainingSeconds === 0}
                    onClick={() => void submitAnswers()}
                  >
                    {busy ? 'Submitting…' : 'Submit answers'}
                  </button>
                </div>
              </>
            )}

            {attempt && attempt.status !== 'IN_PROGRESS' && (
              <div className="stack">
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' }}>
                  <p className="grade-score num">
                    {attempt.score ?? 0}
                    <span> / {attempt.total_marks}</span>
                  </p>
                  <span className={`pill ${attempt.status === 'TIMED_OUT' ? 'pill-warning' : 'pill-positive'}`}>
                    {attempt.status === 'TIMED_OUT' ? 'Time expired' : 'Submitted'}
                  </span>
                </div>
                <p className="muted" style={{ fontSize: '0.9rem' }}>
                  Your attempt has been submitted and graded automatically.
                </p>
              </div>
            )}
          </section>
        )}
      </section>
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
                <span className="field-label">Available from</span>
                <input className="input num" type="datetime-local" value={startsAt} onChange={(event) => setStartsAt(event.target.value)} />
              </label>
              <label className="field">
                <span className="field-label">Available until</span>
                <input className="input num" type="datetime-local" value={endsAt} onChange={(event) => setEndsAt(event.target.value)} />
              </label>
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
                    {quiz.end_time ? ` · Closes ${formatDue(quiz.end_time)}` : ''}
                  </div>
                </div>
                <div className="quiz-action-group">
                  <button
                    className={`btn btn-sm ${isSelected ? 'btn-primary' : 'btn-secondary'}`}
                    type="button"
                    onClick={() => {
                      setNotice(null);
                      setActiveQuizId(isSelected ? null : quiz.quiz_id);
                    }}
                  >
                    {isSelected ? 'Close' : quiz.status === 'DRAFT' ? 'Generate & review' : 'Results & key'}
                  </button>
                  {quiz.status === 'DRAFT' && (
                    <button
                      className="btn btn-ghost btn-sm btn-icon"
                      type="button"
                      disabled={busy}
                      aria-label={`Delete draft ${quiz.title}`}
                      title="Delete draft"
                      onClick={() => void deleteDraftQuiz(quiz)}
                    >
                      <Trash2 size={14} aria-hidden="true" />
                    </button>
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
                onClick={() => setActiveQuizId(null)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
          </div>

          {/* DRAFT WORKSPACE */}
          {activeQuiz.status === 'DRAFT' && !isFinalized && (
            <>
              <div className="quiz-gen-box">
                <div className="quiz-gen-grid">
                  <label className="field">
                    <span className="field-label">Topic</span>
                    <input
                      className="input"
                      value={generationTopic}
                      onChange={(event) => setGenerationTopic(event.target.value)}
                      placeholder="Topic or lecture focus"
                      maxLength={300}
                    />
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

                <div className="quiz-action-bar">
                  <div className="quiz-action-group">
                    <button
                      type="button"
                      className={`btn btn-sm ${canPublishDraft ? 'btn-secondary' : 'btn-primary'}`}
                      disabled={busy || remainingCount === 0 || !generationTopic.trim()}
                      onClick={() => void runGeneration()}
                    >
                      <Sparkles size={14} aria-hidden="true" />
                      <span>{busy ? 'Generating…' : visibleGenerations.length ? 'Generate more' : 'Generate MCQs'}</span>
                    </button>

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
                    <span>{busy && canPublishDraft ? 'Publishing…' : 'Publish to classwork'}</span>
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
              <div className="segmented" role="group" aria-label="Quiz view">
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
              </div>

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
                                {result.submitted_at ? `Submitted ${formatDue(result.submitted_at)}` : 'Attempt in progress'}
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
