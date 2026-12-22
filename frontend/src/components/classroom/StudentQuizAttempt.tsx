import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Clock, ShieldAlert } from 'lucide-react';
import {
  ApiError,
  type BackendQuiz,
  type BackendQuizAttempt,
  type BackendQuizQuestion,
  api,
} from '../../services/api';
import { formatQuizDue, QUIZ_TIME_ZONE } from '../../utils/quizTime';
import './StudentQuizAttempt.css';

interface Props {
  quizzes: BackendQuiz[];
  loading: boolean;
  readOnly: boolean;
  serverTimeOffsetMs: number;
}

const attemptStorageKey = (quizId: number) => `classoverflow:quiz-attempt:${quizId}`;

const formatMarks = (value: number) => (value === 1 ? '1 mark' : `${value} marks`);

const formatTimer = (seconds: number) => {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${mins}:${String(secs).padStart(2, '0')}`;
};

const formatStartCountdown = (seconds: number) => {
  const days = Math.floor(seconds / 86_400);
  const hours = Math.floor((seconds % 86_400) / 3_600);
  const minutes = Math.floor((seconds % 3_600) / 60);
  const remainingSeconds = seconds % 60;
  if (days > 0) {
    return `${days}d ${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(remainingSeconds).padStart(2, '0')}`;
  }
  return `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(remainingSeconds).padStart(2, '0')}`;
};

const optionEntries = (question: BackendQuizQuestion) => [
  ['A', question.option_a],
  ['B', question.option_b],
  ['C', question.option_c],
  ['D', question.option_d],
] as const;

const answerPayload = (answers: Record<number, 'A' | 'B' | 'C' | 'D'>) => (
  Object.entries(answers).map(([questionId, selectedOption]) => ({
    question_id: Number(questionId),
    selected_option: selectedOption,
  }))
);

const answersFromAttempt = (attempt: BackendQuizAttempt) => {
  const saved: Record<number, 'A' | 'B' | 'C' | 'D'> = {};
  Object.entries(attempt.selected_answers ?? {}).forEach(([questionId, option]) => {
    if (option) saved[Number(questionId)] = option;
  });
  return saved;
};

const errorMessage = (error: unknown) => (
  error instanceof Error ? error.message : 'The quiz request could not be completed.'
);

const notifyGradebookUpdated = () => {
  window.dispatchEvent(new Event('classoverflow:gradebook-updated'));
};

export const StudentQuizAttempt: React.FC<Props> = ({
  quizzes,
  loading,
  readOnly,
  serverTimeOffsetMs,
}) => {
  const [clock, setClock] = useState(() => Date.now());
  const [selectedQuiz, setSelectedQuiz] = useState<BackendQuiz | null>(null);
  const [attempt, setAttempt] = useState<BackendQuizAttempt | null>(null);
  const [answers, setAnswers] = useState<Record<number, 'A' | 'B' | 'C' | 'D'>>({});
  const [showConsent, setShowConsent] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fullscreenRootRef = useRef<HTMLElement | null>(null);
  const attemptRef = useRef<BackendQuizAttempt | null>(null);
  const answersRef = useRef<Record<number, 'A' | 'B' | 'C' | 'D'>>({});
  const fullscreenArmedRef = useRef(false);
  const fullscreenLostRef = useRef(false);
  const answerSaveQueue = useRef<Promise<void>>(Promise.resolve());
  const finalizationRef = useRef<Promise<void> | null>(null);
  const remainingSeconds = attempt?.expires_at
    ? Math.max(0, Math.ceil((Date.parse(attempt.expires_at) - (clock + serverTimeOffsetMs)) / 1000))
    : 0;
  const answeredCount = useMemo(
    () => Object.values(answers).filter(Boolean).length,
    [answers],
  );
  const currentQuiz = selectedQuiz
    ? quizzes.find((quiz) => quiz.quiz_id === selectedQuiz.quiz_id) ?? selectedQuiz
    : null;

  const updateAttempt = useCallback((next: BackendQuizAttempt | null) => {
    attemptRef.current = next;
    setAttempt(next);
  }, []);

  const updateAnswers = useCallback((next: Record<number, 'A' | 'B' | 'C' | 'D'>) => {
    answersRef.current = next;
    setAnswers(next);
  }, []);

  const finalizeAttempt = useCallback(async (attemptId: number, saveLatestAnswers: boolean) => {
    if (finalizationRef.current) return finalizationRef.current;

    const operation = (async () => {
      setBusy(true);
      setError(null);
      fullscreenArmedRef.current = false;

      if (saveLatestAnswers) {
        await answerSaveQueue.current.catch(() => undefined);
      }

      try {
        const finalized = await api.finalizeQuizAttempt(
          attemptId,
          saveLatestAnswers ? answerPayload(answersRef.current) : undefined,
        );
        updateAttempt(finalized);
        if (finalized.status === 'IN_PROGRESS') {
          setError('The attempt is still in progress. Retry submission to record the latest saved answers.');
        } else {
          notifyGradebookUpdated();
        }
      } catch (finalizeError) {
        setError(errorMessage(finalizeError));
        try {
          const current = await api.getQuizAttempt(attemptId);
          // Storing an unchanged in-progress attempt would re-trigger the expiry effect in a loop.
          if (current.status !== 'IN_PROGRESS' || !attemptRef.current) updateAttempt(current);
          if (current.status !== 'IN_PROGRESS') {
            setError(null);
            notifyGradebookUpdated();
          }
        } catch {
          setError(errorMessage(finalizeError));
        }
      }
    })().finally(() => {
      setBusy(false);
      finalizationRef.current = null;
    });

    finalizationRef.current = operation;
    return operation;
  }, [updateAttempt]);

  useEffect(() => {
    const timer = window.setInterval(() => setClock(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    const onFullscreenChange = () => {
      const fullscreenIsActive = document.fullscreenElement === fullscreenRootRef.current;
      setIsFullscreen(fullscreenIsActive);
      if (fullscreenIsActive || !fullscreenArmedRef.current) return;

      const currentAttempt = attemptRef.current;
      if (currentAttempt?.status === 'IN_PROGRESS') {
        void finalizeAttempt(currentAttempt.attempt_id, true);
      } else if (!currentAttempt) {
        fullscreenLostRef.current = true;
      } else {
        fullscreenArmedRef.current = false;
      }
    };

    document.addEventListener('fullscreenchange', onFullscreenChange);
    return () => document.removeEventListener('fullscreenchange', onFullscreenChange);
  }, [finalizeAttempt]);

  useEffect(() => {
    const currentAttempt = attempt;
    if (
      readOnly
      || !currentAttempt
      || currentAttempt.status !== 'IN_PROGRESS'
      || !isFullscreen
      || busy
    ) return;

    const timer = window.setTimeout(() => {
      const queuedSave = answerSaveQueue.current
        .catch(() => undefined)
        .then(() => api.saveQuizAttemptAnswers(
          currentAttempt.attempt_id,
          answerPayload(answersRef.current),
        ));
      answerSaveQueue.current = queuedSave;
      void queuedSave.catch((saveError) => setError(errorMessage(saveError)));
    }, 350);
    return () => window.clearTimeout(timer);
  }, [answers, attempt, busy, isFullscreen, readOnly]);

  useEffect(() => {
    if (
      !attempt
      || attempt.status !== 'IN_PROGRESS'
      || !isFullscreen
      || remainingSeconds > 0
    ) return;
    void finalizeAttempt(attempt.attempt_id, true);
  }, [attempt, isFullscreen, remainingSeconds, finalizeAttempt]);

  const openQuiz = async (quiz: BackendQuiz) => {
    setSelectedQuiz(quiz);
    setError(null);
    setShowConsent(false);
    updateAttempt(null);
    updateAnswers({});
    fullscreenLostRef.current = false;
    fullscreenArmedRef.current = false;

    const storedAttemptId = window.sessionStorage.getItem(attemptStorageKey(quiz.quiz_id));
    if (!storedAttemptId) {
      setShowConsent(true);
      return;
    }

    setBusy(true);
    try {
      const existing = await api.getQuizAttempt(Number(storedAttemptId));
      updateAttempt(existing);
      updateAnswers(answersFromAttempt(existing));
      if (existing.status === 'IN_PROGRESS') {
        const finalized = await api.finalizeQuizAttempt(existing.attempt_id);
        updateAttempt(finalized);
      }
    } catch (loadError) {
      if (loadError instanceof ApiError && loadError.status === 404) {
        window.sessionStorage.removeItem(attemptStorageKey(quiz.quiz_id));
        setShowConsent(true);
      } else {
        setError(errorMessage(loadError));
      }
    } finally {
      setBusy(false);
    }
  };

  const agreeAndStart = async () => {
    const fullscreenRoot = fullscreenRootRef.current;
    if (!fullscreenRoot || typeof fullscreenRoot.requestFullscreen !== 'function') {
      setError('This browser does not support fullscreen mode, so the quiz was not started.');
      return;
    }

    setBusy(true);
    setError(null);
    fullscreenLostRef.current = false;
    try {
      await fullscreenRoot.requestFullscreen();
      if (document.fullscreenElement !== fullscreenRoot) {
        throw new Error('Fullscreen mode could not be activated. The quiz was not started.');
      }
      fullscreenArmedRef.current = true;
      setIsFullscreen(true);
      setShowConsent(false);
      if (!currentQuiz) throw new Error('Quiz details could not be loaded.');

      const started = await api.startQuizAttempt(currentQuiz.quiz_id);
      window.sessionStorage.setItem(
        attemptStorageKey(currentQuiz.quiz_id),
        String(started.attempt_id),
      );
      updateAnswers(answersFromAttempt(started));

      if (started.existing_attempt && started.status === 'IN_PROGRESS') {
        await finalizeAttempt(started.attempt_id, false);
      } else {
        updateAttempt(started);
        if (started.status === 'IN_PROGRESS' && fullscreenLostRef.current) {
          await finalizeAttempt(started.attempt_id, true);
        }
      }
    } catch (startError) {
      fullscreenArmedRef.current = false;
      setError(errorMessage(startError));
      if (document.fullscreenElement === fullscreenRoot && document.exitFullscreen) {
        try {
          await document.exitFullscreen();
        } catch (exitError) {
          setError(`${errorMessage(startError)} ${errorMessage(exitError)}`);
        }
      }
      setIsFullscreen(document.fullscreenElement === fullscreenRoot);
      if (!attemptRef.current) setShowConsent(true);
    } finally {
      setBusy(false);
    }
  };

  const submitAnswers = async () => {
    const currentAttempt = attemptRef.current;
    if (
      readOnly
      || !currentAttempt
      || currentAttempt.status !== 'IN_PROGRESS'
      || busy
    ) return;

    setBusy(true);
    setError(null);
    try {
      await answerSaveQueue.current.catch(() => undefined);
      const submitted = await api.submitQuizAttempt(
        currentAttempt.attempt_id,
        answerPayload(answersRef.current),
      );
      updateAttempt(submitted);
      if (submitted.status !== 'IN_PROGRESS') {
        fullscreenArmedRef.current = false;
        notifyGradebookUpdated();
      }
    } catch (submitError) {
      setError(errorMessage(submitError));
      try {
        const current = await api.getQuizAttempt(currentAttempt.attempt_id);
        updateAttempt(current);
        if (current.status !== 'IN_PROGRESS') {
          fullscreenArmedRef.current = false;
          setError(null);
          notifyGradebookUpdated();
        }
      } catch {
        setError(errorMessage(submitError));
      }
    } finally {
      setBusy(false);
    }
  };

  const exitFullscreen = async () => {
    fullscreenArmedRef.current = false;
    if (!document.fullscreenElement || !document.exitFullscreen) {
      setIsFullscreen(false);
      return;
    }

    try {
      await document.exitFullscreen();
    } catch (exitError: unknown) {
      setError(errorMessage(exitError));
    } finally {
      setIsFullscreen(document.fullscreenElement === fullscreenRootRef.current);
    }
  };

  const dismissResult = () => {
    setSelectedQuiz(null);
    updateAttempt(null);
    updateAnswers({});
    setError(null);
  };

  return (
    <section className="quiz-section" aria-labelledby="course-quizzes-title">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h2 id="course-quizzes-title" className="section-title" style={{ marginBottom: 0 }}>Quizzes</h2>
          <p className="page-sub">
            {loading
              ? 'Loading quizzes…'
              : quizzes.length === 0
                ? 'No quizzes have been published yet.'
              : `${quizzes.length} ${quizzes.length === 1 ? 'quiz' : 'quizzes'} · timed and graded automatically · times shown in ${QUIZ_TIME_ZONE}`}
          </p>
        </div>
      </div>

      {error && !selectedQuiz && <p className="notice notice-negative" role="alert">{error}</p>}

      {!loading && quizzes.length > 0 && (
        <ol className="assignment-list" aria-label="Quizzes">
          {quizzes.map((quiz) => {
            const now = clock + serverTimeOffsetMs;
            const start = quiz.start_time ? Date.parse(quiz.start_time) : Number.NEGATIVE_INFINITY;
            const end = quiz.end_time ? Date.parse(quiz.end_time) : Number.POSITIVE_INFINITY;
            const notStarted = now < start;
            const ended = now >= end;
            const storedAttempt = window.sessionStorage.getItem(attemptStorageKey(quiz.quiz_id));
            const resultLabel = quiz.student_attempt_status === 'ABSENT'
              ? 'Absent'
              : quiz.student_attempt_status === 'TIMED_OUT'
                ? 'Time expired'
                : 'Submitted';
            const canStart = quiz.status === 'PUBLISHED' && !notStarted && !ended;
            const pill = quiz.status === 'CLOSED' || ended
              ? { label: 'Closed', tone: '' }
              : notStarted
                ? { label: 'Scheduled', tone: 'pill-warning' }
                : { label: 'Open', tone: 'pill-positive' };
            const countdown = quiz.status === 'PUBLISHED' && notStarted
              ? Math.max(0, Math.ceil((start - now) / 1000))
              : null;

            return (
              <li key={quiz.quiz_id}>
                <article
                  id={`calendar-quiz-${quiz.quiz_id}`}
                  className="panel assignment"
                  aria-labelledby={`student-quiz-${quiz.quiz_id}`}
                >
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
                        {quiz.start_time && notStarted && <span>Opens {formatQuizDue(quiz.start_time)}</span>}
                        {quiz.end_time && <span>Closes {formatQuizDue(quiz.end_time)}</span>}
                      </p>
                      {quiz.results_released && (
                        <p className="assignment-meta num" aria-label="Quiz result">
                          <span>{resultLabel}</span>
                          <span>{quiz.student_score ?? 0} / {quiz.total_marks} marks</span>
                        </p>
                      )}
                    </div>
                    <div className="quiz-student-actions">
                      {countdown !== null && (
                        <span className="quiz-start-countdown num" aria-live="polite">
                          Starts in {formatStartCountdown(countdown)}
                        </span>
                      )}
                      <button
                        className="btn btn-primary btn-sm"
                        type="button"
                        disabled={readOnly || busy || (!canStart && !storedAttempt)}
                        onClick={() => void openQuiz(quiz)}
                        title={notStarted ? 'The quiz opens at its scheduled time' : undefined}
                      >
                        {storedAttempt
                          ? 'View attempt result'
                          : quiz.results_released
                            ? 'Quiz ended'
                            : notStarted
                              ? 'Not open yet'
                              : 'Start quiz'}
                      </button>
                    </div>
                  </header>
                </article>
              </li>
            );
          })}
        </ol>
      )}

      {selectedQuiz && (
        <section
          ref={fullscreenRootRef}
          className="panel stack quiz-attempt-stage"
          aria-labelledby="student-attempt-title"
        >
          <div className="quiz-attempt-heading">
            <div>
              <h3 id="student-attempt-title" className="panel-title">{currentQuiz?.title ?? 'Quiz attempt'}</h3>
              <p className="block-note">
                {currentQuiz?.question_count} questions · {currentQuiz?.duration_minutes} minutes
              </p>
            </div>
            {isFullscreen && attempt?.status === 'IN_PROGRESS' && (
              <span className="quiz-fullscreen-label"><ShieldAlert size={15} aria-hidden="true" /> Fullscreen quiz</span>
            )}
          </div>

          {error && <p className="notice notice-negative" role="alert">{error}</p>}

          {!attempt && !showConsent && (
            <p className="muted">{busy ? 'Opening your quiz…' : 'The attempt has not started.'}</p>
          )}

          {showConsent && (
            <div className="modal-overlay quiz-consent-overlay">
              <div
                className="modal quiz-consent-dialog"
                role="alertdialog"
                aria-modal="true"
                aria-labelledby="quiz-consent-title"
                aria-describedby="quiz-consent-description"
              >
                <div className="quiz-consent-heading">
                  <ShieldAlert size={20} aria-hidden="true" />
                  <h2 id="quiz-consent-title" className="modal-title">Fullscreen quiz rules</h2>
                </div>
                <p id="quiz-consent-description" className="modal-desc">
                  The quiz will begin after you agree. Leaving fullscreen while the attempt is active submits your saved answers and records your score. You cannot re-enter an attempt after leaving fullscreen.
                </p>
                <p className="block-note">
                  Your answers save automatically. You may submit at any time. Your score is shown after submission.
                </p>
                <div className="modal-actions">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    disabled={busy}
                    onClick={() => {
                      setShowConsent(false);
                      setSelectedQuiz(null);
                    }}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={busy}
                    onClick={() => void agreeAndStart()}
                  >
                    {busy ? 'Starting…' : 'Agree and start'}
                  </button>
                </div>
              </div>
            </div>
          )}

          {attempt?.status === 'IN_PROGRESS' && isFullscreen && (
            <>
              <div className="quiz-timer-bar">
                <span className={`quiz-timer-value num${remainingSeconds <= 60 ? ' is-urgent' : ''}`} aria-live="polite">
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
                              onChange={() => updateAnswers({
                                ...answersRef.current,
                                [question.question_id]: option,
                              })}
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

          {attempt?.status === 'IN_PROGRESS' && !isFullscreen && !showConsent && (
            <div className="stack">
              <p className="muted">Fullscreen has ended. Your attempt cannot be reopened.</p>
              <button
                type="button"
                className="btn btn-primary"
                disabled={busy || readOnly}
                onClick={() => void finalizeAttempt(attempt.attempt_id, true)}
              >
                {busy ? 'Submitting…' : 'Retry submission'}
              </button>
            </div>
          )}

          {attempt && attempt.status !== 'IN_PROGRESS' && (
            <div className="stack">
              <div className="quiz-attempt-result">
                <p className="grade-score num">
                  {attempt.score ?? 0}
                  <span> / {attempt.total_marks}</span>
                </p>
                <span className={`pill ${attempt.status === 'TIMED_OUT' ? 'pill-warning' : 'pill-positive'}`}>
                  {attempt.status === 'TIMED_OUT' ? 'Time expired' : 'Submitted'}
                </span>
              </div>
              <p className="muted" style={{ fontSize: '0.9rem' }}>
                Your attempt has been submitted, graded and recorded.
              </p>
              <div className="composer-actions">
                {isFullscreen && (
                  <button type="button" className="btn btn-primary" onClick={() => void exitFullscreen()}>
                    Exit fullscreen
                  </button>
                )}
                {!isFullscreen && (
                  <button type="button" className="btn btn-secondary" onClick={dismissResult}>
                    Back to quizzes
                  </button>
                )}
              </div>
            </div>
          )}
        </section>
      )}
    </section>
  );
};
