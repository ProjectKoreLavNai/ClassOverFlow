import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Check } from 'lucide-react';
import {
  ApiError,
  type BackendQuiz,
  type BackendQuizAttempt,
  type BackendQuizCandidate,
  type BackendQuizGeneration,
  type BackendQuizResultSummary,
  api,
} from '../../services/api';

interface Props {
  courseId?: number;
  canManage: boolean;
  isLearner: boolean;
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

export const QuizPanel: React.FC<Props> = ({ courseId, canManage, isLearner }) => {
  const [quizzes, setQuizzes] = useState<BackendQuiz[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [title, setTitle] = useState('');
  const [requiredCount, setRequiredCount] = useState('10');
  const [totalMarks, setTotalMarks] = useState('10');
  const [duration, setDuration] = useState('30');
  const [startsAt, setStartsAt] = useState('');
  const [endsAt, setEndsAt] = useState('');

  const [activeQuizId, setActiveQuizId] = useState<number | null>(null);
  const [quizDetail, setQuizDetail] = useState<BackendQuiz | null>(null);
  const [generations, setGenerations] = useState<BackendQuizGeneration[]>([]);
  const [selectedCandidates, setSelectedCandidates] = useState<BackendQuizCandidate[]>([]);
  const [results, setResults] = useState<BackendQuizResultSummary[]>([]);
  const [teacherAttemptReview, setTeacherAttemptReview] = useState<BackendQuizAttempt | null>(null);

  const [generationTopic, setGenerationTopic] = useState('');
  const [generationCount, setGenerationCount] = useState('10');
  const [difficulty, setDifficulty] = useState('medium');
  const [instructions, setInstructions] = useState('');

  const [studentQuizId, setStudentQuizId] = useState<number | null>(null);
  const [attempt, setAttempt] = useState<BackendQuizAttempt | null>(null);
  const [answers, setAnswers] = useState<Record<number, 'A' | 'B' | 'C' | 'D'>>({});
  const [answersReadyForAttempt, setAnswersReadyForAttempt] = useState<number | null>(null);
  const [clock, setClock] = useState(Date.now());
  const quizLoadSequence = useRef(0);
  const answerSaveQueue = useRef<Promise<void>>(Promise.resolve());

  const isTeacher = canManage;
  const activeQuiz = quizzes.find((quiz) => quiz.quiz_id === activeQuizId) ?? null;
  const latestFailedGeneration = generations.find((generation) => generation.status === 'FAILED');
  const requiredQuestionCount = quizDetail?.question_count ?? activeQuiz?.question_count ?? 0;
  const remainingCount = Math.max(0, requiredQuestionCount - selectedCandidates.length);
  const selectedIds = useMemo(
    () => new Set(selectedCandidates.map((candidate) => candidate.generation_question_id)),
    [selectedCandidates],
  );
  const remainingSeconds = attempt?.expires_at
    ? Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - clock) / 1000))
    : 0;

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
    setStudentQuizId(null);
    setAttempt(null);
    setAnswersReadyForAttempt(null);
    return () => {
      quizLoadSequence.current += 1;
    };
    // The course ID defines the data scope of this panel.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [courseId]);

  useEffect(() => {
    if (!isTeacher || activeQuizId === null) {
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
        setGenerationTopic((current) => current || detail.title);
      } catch (loadError) {
        if (active) setError(errorMessage(loadError));
      }
    };
    void loadTeacherWorkspace();
    return () => {
      active = false;
    };
  }, [activeQuizId, courseId, isTeacher]);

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
    if (!attempt || attempt.status !== 'IN_PROGRESS' || remainingSeconds > 0) return;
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
  }, [attempt?.attempt_id, attempt?.status, remainingSeconds]);

  useEffect(() => {
    if (
      !attempt ||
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
  }, [answers, answersReadyForAttempt, attempt?.attempt_id, attempt?.status, busy]);

  const createQuiz = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!courseId || !title.trim()) {
      setError('Enter a quiz title.');
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const created = await api.createQuiz(courseId, {
        title: title.trim(),
        question_count: Number(requiredCount),
        total_marks: Number(totalMarks),
        duration_minutes: Number(duration),
        start_time: localDateToIso(startsAt),
        end_time: localDateToIso(endsAt),
      });
      setTitle('');
      setGenerationTopic('');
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

  const finalizeQuiz = async () => {
    if (!activeQuizId) return;
    setBusy(true);
    setError(null);
    try {
      await api.finalizeQuizQuestions(activeQuizId);
      await loadTeacherDetails();
    } catch (finalizeError) {
      setError(errorMessage(finalizeError));
    } finally {
      setBusy(false);
    }
  };

  const publishQuiz = async () => {
    if (!activeQuizId) return;
    setBusy(true);
    setError(null);
    try {
      await api.publishQuiz(activeQuizId);
      await loadQuizzes();
      await loadTeacherDetails();
    } catch (publishError) {
      setError(errorMessage(publishError));
    } finally {
      setBusy(false);
    }
  };

  const closeQuiz = async () => {
    if (!activeQuizId) return;
    setBusy(true);
    setError(null);
    try {
      await api.closeQuiz(activeQuizId);
      await loadQuizzes();
      await loadTeacherDetails();
    } catch (closeError) {
      setError(errorMessage(closeError));
    } finally {
      setBusy(false);
    }
  };

  const openStudentAttempt = async (quiz: BackendQuiz) => {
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
    if (!attempt) return;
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

  return (
    <section className="panel" aria-labelledby="course-quizzes-title">
      <div className="panel-head">
        <div>
          <h2 id="course-quizzes-title" className="panel-title">MCQ quizzes</h2>
          <p className="panel-note">
            {isTeacher
              ? 'Create a draft, review distinct AI generations, then select and publish questions.'
              : 'Published quizzes are timed on the server and graded automatically.'}
          </p>
        </div>
        {isTeacher && <span className="badge">Teacher</span>}
      </div>

      {error && <p className="notice notice-negative" role="alert">{error}</p>}

      {isTeacher && (
        <form className="stack" onSubmit={createQuiz}>
          <h3 className="panel-title" style={{ fontSize: '1rem' }}>Create quiz</h3>
          <label className="field">
            <span className="field-label">Title</span>
            <input className="input" value={title} onChange={(event) => setTitle(event.target.value)} required maxLength={200} />
          </label>
          <div className="split">
            <label className="field">
              <span className="field-label">Question count</span>
              <input className="input" type="number" min="1" max="100" value={requiredCount} onChange={(event) => setRequiredCount(event.target.value)} required />
            </label>
            <label className="field">
              <span className="field-label">Total marks</span>
              <input className="input" type="number" min="0.01" step="0.01" value={totalMarks} onChange={(event) => setTotalMarks(event.target.value)} required />
            </label>
            <label className="field">
              <span className="field-label">Duration (minutes)</span>
              <input className="input" type="number" min="1" max="600" value={duration} onChange={(event) => setDuration(event.target.value)} required />
            </label>
          </div>
          <div className="split">
            <label className="field">
              <span className="field-label">Available from (optional)</span>
              <input className="input" type="datetime-local" value={startsAt} onChange={(event) => setStartsAt(event.target.value)} />
            </label>
            <label className="field">
              <span className="field-label">Available until (optional)</span>
              <input className="input" type="datetime-local" value={endsAt} onChange={(event) => setEndsAt(event.target.value)} />
            </label>
          </div>
          <button className="btn btn-primary btn-sm" disabled={busy} type="submit">
            Create draft quiz
          </button>
        </form>
      )}

      {loading ? (
        <p className="muted">Loading quizzes…</p>
      ) : quizzes.length === 0 ? (
        <p className="muted">{isTeacher ? 'No quizzes in this course yet.' : 'No published quizzes are available.'}</p>
      ) : (
        <div className="stack" style={{ marginTop: '1rem' }}>
          {quizzes.map((quiz) => {
            const start = quiz.start_time ? Date.parse(quiz.start_time) : Number.NEGATIVE_INFINITY;
            const end = quiz.end_time ? Date.parse(quiz.end_time) : Number.POSITIVE_INFINITY;
            const withinWindow = Date.now() >= start && Date.now() <= end;
            return (
              <div key={quiz.quiz_id} className="panel" style={{ padding: '0.85rem 1rem' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem', flexWrap: 'wrap' }}>
                  <div>
                    <strong>{quiz.title}</strong>
                    <div className="muted" style={{ fontSize: '0.82rem' }}>
                      {quiz.question_count} questions · {quiz.total_marks} marks · {quiz.duration_minutes} min · {quiz.status}
                    </div>
                  </div>
                  {isTeacher ? (
                    <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                      <button className="btn btn-secondary btn-sm" type="button" onClick={() => setActiveQuizId(quiz.quiz_id)}>
                        Review / manage
                      </button>
                      {quiz.status === 'DRAFT' && (
                        <button
                          className="btn btn-secondary btn-sm"
                          type="button"
                          disabled={busy}
                          onClick={() => void deleteDraftQuiz(quiz)}
                        >
                          Delete draft
                        </button>
                      )}
                    </div>
                  ) : (
                    <button
                      className="btn btn-primary btn-sm"
                      type="button"
                      disabled={busy || (quiz.status !== 'PUBLISHED' && !window.sessionStorage.getItem(attemptStorageKey(quiz.quiz_id))) || (!withinWindow && !window.sessionStorage.getItem(attemptStorageKey(quiz.quiz_id)))}
                      onClick={() => void openStudentAttempt(quiz)}
                      title={withinWindow ? undefined : 'The quiz is outside its available time window'}
                    >
                      {window.sessionStorage.getItem(attemptStorageKey(quiz.quiz_id)) ? 'Resume / view result' : 'Start quiz'}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {isTeacher && activeQuiz && (
        <div className="stack" style={{ marginTop: '1rem', borderTop: '1px solid var(--color-border)', paddingTop: '1rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem' }}>
            <div>
              <h3 className="panel-title" style={{ fontSize: '1.1rem', marginBottom: 0 }}>{activeQuiz.title}</h3>
              <p className="panel-note">{activeQuiz.status} · select {requiredQuestionCount} questions across any completed generations</p>
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setActiveQuizId(null)}>Close</button>
          </div>

          {activeQuiz.status === 'DRAFT' && (
            <>
              <div className="split">
                <label className="field">
                  <span className="field-label">Generation topic</span>
                  <input className="input" value={generationTopic} onChange={(event) => setGenerationTopic(event.target.value)} maxLength={300} />
                </label>
                <label className="field">
                  <span className="field-label">Questions to generate</span>
                  <input className="input" type="number" min="1" max="100" value={generationCount} onChange={(event) => setGenerationCount(event.target.value)} disabled={remainingCount === 0} />
                </label>
                <label className="field">
                  <span className="field-label">Difficulty</span>
                  <select className="input" value={difficulty} onChange={(event) => setDifficulty(event.target.value)}>
                    <option value="easy">Easy</option>
                    <option value="medium">Medium</option>
                    <option value="hard">Hard</option>
                  </select>
                </label>
              </div>
              <label className="field">
                <span className="field-label">Instructions (do not include student records or credentials)</span>
                <textarea className="input" value={instructions} onChange={(event) => setInstructions(event.target.value)} maxLength={2000} rows={2} />
              </label>
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={busy || remainingCount === 0 || !generationTopic.trim()}
                  onClick={() => void runGeneration()}
                >
                  {busy ? 'Generating…' : generations.length ? 'Try again' : 'Generate MCQs'}
                </button>
                <span className="muted">{selectedCandidates.length}/{requiredQuestionCount} selected</span>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={busy || selectedCandidates.length !== requiredQuestionCount}
                  onClick={() => void finalizeQuiz()}
                >
                  Finalize selected questions
                </button>
              </div>
              {generations.map((generation) => (
                generation.status !== 'FAILED' && (
                <section key={generation.generation_id} className="panel" style={{ padding: '0.9rem' }}>
                  <h4 className="panel-title" style={{ fontSize: '0.95rem' }}>
                    Generation {generation.generation_id} · {generation.status}
                  </h4>
                  {(generation.questions ?? []).map((question) => (
                    <article key={question.generation_question_id} style={{ borderTop: '1px solid var(--color-border)', padding: '0.75rem 0' }}>
                      <label style={{ display: 'flex', gap: '0.65rem', alignItems: 'flex-start' }}>
                        <input
                          type="checkbox"
                          checked={selectedIds.has(question.generation_question_id)}
                          disabled={busy || generation.status !== 'COMPLETED'}
                          onChange={(event) => void toggleCandidate(question, event.target.checked)}
                        />
                        <span>
                          <strong>{question.question_text}</strong>
                          <span className="muted"> · {question.marks} marks</span>
                        </span>
                      </label>
                      <ol type="A" style={{ margin: '0.45rem 0 0 2rem' }}>
                        {optionEntries(question).map(([option, value]) => (
                          <li key={option} style={{ color: option === question.correct_option ? 'var(--color-success)' : undefined }}>
                            {value}{option === question.correct_option ? ' · Correct' : ''}
                          </li>
                        ))}
                      </ol>
                      <p className="muted" style={{ margin: '0.4rem 0 0 2rem' }}>{question.explanation}</p>
                    </article>
                  ))}
                </section>
                )
              ))}
              {latestFailedGeneration && !error && (
                <p className="notice notice-negative" role="alert">
                  {latestFailedGeneration.failure_reason || 'AI question generation failed. Please try again.'}
                </p>
              )}
            </>
          )}

          {quizDetail?.questions?.length === requiredQuestionCount && activeQuiz.status === 'DRAFT' && (
            <button type="button" className="btn btn-primary" disabled={busy} onClick={() => void publishQuiz()}>
              Publish quiz
            </button>
          )}

          {activeQuiz.status !== 'DRAFT' && (
            <section className="stack">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '0.75rem', flexWrap: 'wrap' }}>
                <h4 className="panel-title" style={{ fontSize: '1rem', marginBottom: 0 }}>Student results</h4>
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
              </div>
              {results.length === 0 ? (
                <p className="muted">No student attempts yet.</p>
              ) : results.map((result) => (
                <button
                  type="button"
                  className="btn btn-secondary"
                  key={result.attempt_id}
                  disabled={busy}
                  onClick={() => void viewTeacherAttempt(result)}
                  style={{ textAlign: 'left' }}
                >
                  {result.student_name} · {result.score ?? 'In progress'} / {activeQuiz.total_marks} · {result.attempt_status}
                </button>
              ))}
              {teacherAttemptReview?.answers && (
                <div className="panel" style={{ padding: '0.9rem' }}>
                  <strong>Attempt #{teacherAttemptReview.attempt_id} · {teacherAttemptReview.score}/{teacherAttemptReview.total_marks}</strong>
                  {teacherAttemptReview.answers.map((answer) => (
                    <p key={answer.question_id} className="muted">
                      {answer.question_text} · selected {answer.selected_option ?? 'unanswered'} · correct {answer.correct_option} · {answer.earned_marks}/{answer.marks}
                    </p>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      )}

      {!isTeacher && studentQuizId !== null && (
        <section className="stack" style={{ marginTop: '1rem', borderTop: '1px solid var(--color-border)', paddingTop: '1rem' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem' }}>
            <div>
              <h3 className="panel-title" style={{ fontSize: '1.1rem' }}>
                {quizzes.find((quiz) => quiz.quiz_id === studentQuizId)?.title ?? 'Quiz attempt'}
              </h3>
              {attempt?.status === 'IN_PROGRESS' && <strong aria-live="polite">Time remaining: {Math.floor(remainingSeconds / 60)}:{String(remainingSeconds % 60).padStart(2, '0')}</strong>}
              {attempt?.status === 'IN_PROGRESS' && <p className="muted">Your answer choices are saved automatically.</p>}
            </div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={closeStudentAttempt}>Close</button>
          </div>
          {!attempt && <p className="muted">Opening your attempt…</p>}
          {attempt?.status === 'IN_PROGRESS' && (
            <>
              {(attempt.questions ?? []).map((question, index) => (
                <article key={question.question_id} className="panel" style={{ padding: '0.9rem' }}>
                  <h4 className="panel-title" style={{ fontSize: '0.98rem' }}>
                    {index + 1}. {question.question_text} <span className="muted">({question.marks} marks)</span>
                  </h4>
                  {optionEntries(question).map(([option, value]) => (
                    <label key={option} style={{ display: 'flex', gap: '0.55rem', margin: '0.55rem 0' }}>
                      <input
                        type="radio"
                        name={`question-${question.question_id}`}
                        value={option}
                        checked={answers[question.question_id] === option}
                        disabled={remainingSeconds === 0 || busy}
                        onChange={() => setAnswers((current) => ({ ...current, [question.question_id]: option }))}
                      />
                      <span>{option}. {value}</span>
                    </label>
                  ))}
                </article>
              ))}
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || remainingSeconds === 0}
                onClick={() => void submitAnswers()}
              >
                {busy ? 'Submitting…' : 'Submit answers'}
              </button>
              {remainingSeconds === 0 && <p className="muted">The server is finalizing the expired attempt. Answers can no longer be submitted.</p>}
            </>
          )}
          {attempt && attempt.status !== 'IN_PROGRESS' && (
            <div className="panel" style={{ padding: '1rem' }}>
              <h4 className="panel-title">Score: {attempt.score ?? 0} / {attempt.total_marks}</h4>
              <p className="muted">{attempt.status === 'TIMED_OUT' ? 'Time expired; the server submitted the attempt.' : 'Attempt submitted.'}</p>
              {attempt.review_available === false ? (
                <p className="muted">Correct answers and explanations will be released after the quiz closes and active attempts finish.</p>
              ) : (attempt.answers ?? []).map((answer) => (
                <article key={answer.question_id} style={{ borderTop: '1px solid var(--color-border)', padding: '0.75rem 0' }}>
                  <strong>{answer.question_text}</strong>
                  <p>{answer.is_correct ? 'Correct' : 'Incorrect'} · Marks: {answer.earned_marks}/{answer.marks}</p>
                  <ol type="A" style={{ margin: '0.5rem 0 0 1.5rem' }}>
                    {optionEntries(answer).map(([option, value]) => {
                      const isCorrect = option === answer.correct_option;
                      const isSelected = option === answer.selected_option;
                      return (
                        <li
                          key={option}
                          style={{
                            color: isCorrect ? 'var(--color-success)' : undefined,
                            fontWeight: isCorrect ? 600 : undefined,
                          }}
                        >
                          {value}
                          {isCorrect && (
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.2rem', marginLeft: '0.4rem' }}>
                              <Check size={15} aria-hidden="true" />
                              Correct answer
                            </span>
                          )}
                          {isSelected ? ' · Your answer' : ''}
                        </li>
                      );
                    })}
                  </ol>
                  <p className="muted">Explanation: {answer.explanation}</p>
                </article>
              ))}
            </div>
          )}
        </section>
      )}
    </section>
  );
};
