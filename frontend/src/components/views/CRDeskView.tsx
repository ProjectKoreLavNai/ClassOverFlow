import React, { useCallback, useEffect, useState } from 'react';
import { BarChart3, Plus, Send, X } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import api, { type BackendCourse, type BackendPoll } from '../../services/api';
import { PollCard } from '../classroom/PollCard';
import { ProgressButton } from '../ui/ProgressButton';

type NoticeType = 'DEADLINE_ALERT' | 'SCHEDULE_UPDATE';

export const CRDeskView: React.FC = () => {
  const { session, setViolation } = useAuth();
  const [courses, setCourses] = useState<BackendCourse[]>([]);
  const [loadingCourses, setLoadingCourses] = useState(true);
  const [coursesError, setCoursesError] = useState<string | null>(null);

  // Part 1: Notice Broadcast state
  const [selectedCourseId, setSelectedCourseId] = useState<string>('');
  const [noticeType, setNoticeType] = useState<NoticeType>('DEADLINE_ALERT');
  const [noticeTitle, setNoticeTitle] = useState('');
  const [broadcastMsg, setBroadcastMsg] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'positive' | 'negative' | 'neutral'; text: string } | null>(null);

  // Part 3: Live CR Polls state
  const [polls, setPolls] = useState<BackendPoll[]>([]);
  const [loadingPolls, setLoadingPolls] = useState(true);
  const [pollsError, setPollsError] = useState<string | null>(null);
  const [isPollComposerOpen, setIsPollComposerOpen] = useState(false);
  const [pollCourseId, setPollCourseId] = useState<string>('');
  const [pollQuestion, setPollQuestion] = useState('');
  const [pollOptions, setPollOptions] = useState<string[]>(['Yes', 'No']);
  const [pollClosesAt, setPollClosesAt] = useState('');
  const [isCreatingPoll, setIsCreatingPoll] = useState(false);
  const [pollFeedback, setPollFeedback] = useState<{ tone: 'positive' | 'negative'; text: string } | null>(null);
  const [pollEmailTargetId, setPollEmailTargetId] = useState<number | null>(null);
  const [pollEmailMessage, setPollEmailMessage] = useState('');
  const [sendingResultsFor, setSendingResultsFor] = useState<number | null>(null);

  const loadPolls = useCallback(async (bypassCache = false) => {
    setLoadingPolls(true);
    try {
      const rows = await api.listMyPolls(bypassCache);
      setPolls(rows);
      setPollsError(null);
    } catch (error) {
      setPollsError(error instanceof Error ? error.message : 'Unable to load class polls');
    } finally {
      setLoadingPolls(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    api.listCourses()
      .then((rows) => {
        if (!active) return;
        const appointedCourses = rows.filter((course) => course.is_course_cr);
        setCourses(appointedCourses);
        const defaultId = appointedCourses[0] ? String(appointedCourses[0].course_id) : '';
        setSelectedCourseId((current) => (
          current && appointedCourses.some((course) => String(course.course_id) === current) ? current : defaultId
        ));
        setPollCourseId((current) => (
          current && appointedCourses.some((course) => String(course.course_id) === current) ? current : defaultId
        ));
        setCoursesError(null);
      })
      .catch((error: unknown) => {
        if (!active) return;
        setCoursesError(error instanceof Error ? error.message : 'Unable to load your enrolled courses');
      })
      .finally(() => {
        if (active) setLoadingCourses(false);
      });

    void loadPolls(false);
    return () => {
      active = false;
    };
  }, [loadPolls]);

  const handleBroadcast = async (event: React.FormEvent) => {
    event.preventDefault();
    const check = SecurityBouncerProxy.inspectAction('broadcast_deadline', session);
    if (!check.allowed) {
      setViolation(check);
      return;
    }

    const courseId = Number(selectedCourseId);
    if (!Number.isFinite(courseId) || courseId <= 0) {
      setFeedback({ tone: 'negative', text: 'Select an enrolled course to broadcast to.' });
      return;
    }
    if (!broadcastMsg.trim()) {
      setFeedback({ tone: 'negative', text: 'Enter a notice message before broadcasting.' });
      return;
    }

    setIsSending(true);
    setFeedback(null);
    try {
      const result = await api.broadcastCRNotice(courseId, {
        title: noticeTitle.trim() || (noticeType === 'DEADLINE_ALERT' ? 'Deadline reminder' : 'Schedule update'),
        message: broadcastMsg.trim(),
        notice_type: noticeType,
      });
      setNoticeTitle('');
      setBroadcastMsg('');
      setFeedback({
        tone: 'positive',
        text: result.detail,
      });
    } catch (error) {
      setFeedback({
        tone: 'negative',
        text: error instanceof Error ? error.message : 'Unable to send broadcast.',
      });
    } finally {
      setIsSending(false);
    }
  };

  const resetPollForm = () => {
    setPollQuestion('');
    setPollOptions(['Yes', 'No']);
    setPollClosesAt('');
  };

  const handleCreatePoll = async (event: React.FormEvent) => {
    event.preventDefault();
    const courseId = Number(pollCourseId);
    const cleanedOptions = pollOptions.map((opt) => opt.trim()).filter(Boolean);

    if (!Number.isFinite(courseId) || courseId <= 0) {
      setPollFeedback({ tone: 'negative', text: 'Select an enrolled course for this poll.' });
      return;
    }
    if (!pollQuestion.trim()) {
      setPollFeedback({ tone: 'negative', text: 'Enter a poll question or proposal.' });
      return;
    }
    if (cleanedOptions.length < 2) {
      setPollFeedback({ tone: 'negative', text: 'Provide at least two distinct options.' });
      return;
    }
    if (new Set(cleanedOptions.map((o) => o.toLowerCase())).size !== cleanedOptions.length) {
      setPollFeedback({ tone: 'negative', text: 'Poll options must be distinct.' });
      return;
    }
    if (pollClosesAt && Date.parse(pollClosesAt) <= Date.now()) {
      setPollFeedback({ tone: 'negative', text: 'Closing time must be in the future.' });
      return;
    }

    setIsCreatingPoll(true);
    setPollFeedback(null);
    try {
      const created = await api.createCoursePoll(courseId, {
        question: pollQuestion.trim(),
        options: cleanedOptions,
        closes_at: pollClosesAt ? new Date(pollClosesAt).toISOString() : null,
      });
      setPolls((current) => [created, ...current]);
      resetPollForm();
      setIsPollComposerOpen(false);
      setPollFeedback({
        tone: 'positive',
        text: `Poll published in the ${created.course_code} course Stream. Students can vote there once from their account.`,
      });
    } catch (error) {
      setPollFeedback({
        tone: 'negative',
        text: error instanceof Error ? error.message : 'Unable to create poll.',
      });
    } finally {
      setIsCreatingPoll(false);
    }
  };

  const handlePollUpdated = (updated: BackendPoll) => {
    setPolls((current) => current.map((item) => (item.poll_id === updated.poll_id ? updated : item)));
  };

  const handleSendResultsToTeacher = (poll: BackendPoll) => {
    setPollEmailTargetId(poll.poll_id);
    setPollEmailMessage('');
    setPollFeedback(null);
  };

  const handleSendPollResults = async (
    event: React.FormEvent,
    poll: BackendPoll,
  ) => {
    event.preventDefault();
    setSendingResultsFor(poll.poll_id);
    setPollFeedback(null);
    try {
      await api.sendPollResultsEmail(poll.poll_id, { message: pollEmailMessage.trim() });
      setPollEmailTargetId(null);
      setPollEmailMessage('');
      setPollFeedback({
        tone: 'positive',
        text: `Results for ${poll.course_code} were emailed to the course teacher.`,
      });
    } catch (error) {
      setPollFeedback({
        tone: 'negative',
        text: error instanceof Error ? error.message : 'Unable to email poll results.',
      });
    } finally {
      setSendingResultsFor(null);
    }
  };

  const currentUserId = session?.id ? Number(session.id.replace(/^usr_/, '')) : null;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">CR desk</h1>
          <p className="page-sub">
            {session?.name || 'Class representative'}{session?.roll ? `, roll ${session.roll}` : ''} · Student notices and course polls
          </p>
        </div>
      </div>

      <div className="split split-3-2">

        {/* Part 1: Live CR Notice Broadcast to Discord & Telegram */}
        <section className="panel" aria-labelledby="broadcast-title">
          <h2 id="broadcast-title" className="panel-title" style={{ marginBottom: '4px' }}>Notice broadcast</h2>
          <p className="panel-desc" style={{ marginTop: 0 }}>
            Posts a notice to the selected course Stream and streams it to enrolled students who have enabled stream alerts.
          </p>

          {coursesError && (
            <p className="notice notice-negative" role="alert" style={{ marginBottom: '12px' }}>
              {coursesError}
            </p>
          )}

          {!loadingCourses && courses.length === 0 && !coursesError ? (
            <p className="muted" style={{ fontSize: '0.9rem' }}>
              You do not have a CR appointment yet. Ask a course teacher to appoint you from the course People tab.
            </p>
          ) : (
            <form onSubmit={(event) => void handleBroadcast(event)} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div className="split">
                <label className="field">
                  <span className="field-label">Course</span>
                  <select
                    className="select input"
                    name="broadcast-course"
                    value={selectedCourseId}
                    onChange={(event) => setSelectedCourseId(event.target.value)}
                    disabled={loadingCourses || isSending || courses.length === 0}
                    required
                  >
                    {loadingCourses ? (
                      <option value="">Loading courses…</option>
                    ) : (
                      courses.map((course) => (
                        <option key={course.course_id} value={String(course.course_id)}>
                          {course.course_code}: {course.course_name}
                        </option>
                      ))
                    )}
                  </select>
                </label>

                <label className="field">
                  <span className="field-label">Notice type</span>
                  <select
                    className="select input"
                    name="broadcast-type"
                    value={noticeType}
                    onChange={(event) => setNoticeType(event.target.value as NoticeType)}
                    disabled={isSending}
                  >
                    <option value="DEADLINE_ALERT">Deadline reminder</option>
                    <option value="SCHEDULE_UPDATE">Schedule update</option>
                  </select>
                </label>
              </div>

              <label className="field">
                <span className="field-label">Title <span className="field-optional">(optional)</span></span>
                <input
                  className="input"
                  type="text"
                  name="broadcast-title"
                  autoComplete="off"
                  maxLength={200}
                  value={noticeTitle}
                  onChange={(event) => setNoticeTitle(event.target.value)}
                  placeholder={noticeType === 'DEADLINE_ALERT' ? 'e.g. Lab 3 submission in 24 hours' : 'e.g. Thursday class moved to Room 402'}
                  disabled={isSending}
                />
              </label>

              <label className="field">
                <span className="field-label">Message</span>
                <textarea
                  className="textarea"
                  name="broadcast-message"
                  value={broadcastMsg}
                  onChange={(event) => setBroadcastMsg(event.target.value)}
                  placeholder="Write the notice to post to the course Stream and send to classmates with stream alerts on…"
                  rows={4}
                  maxLength={2000}
                  disabled={isSending}
                  required
                />
              </label>

              <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                <ProgressButton
                  type="submit"
                  className="btn btn-primary"
                  busy={isSending}
                  busyLabel="Broadcasting…"
                  disabled={loadingCourses || !selectedCourseId || !broadcastMsg.trim()}
                >
                  <Send size={15} aria-hidden="true" />
                  <span>Post to Stream &amp; Broadcast</span>
                </ProgressButton>
              </div>

              <div aria-live="polite">
                {feedback && (
                  <p
                    className={
                      feedback.tone === 'negative'
                        ? 'notice notice-negative'
                        : feedback.tone === 'positive'
                          ? 'notice notice-positive'
                          : 'notice'
                    }
                    role={feedback.tone === 'negative' ? 'alert' : 'status'}
                  >
                    {feedback.text}
                  </p>
                )}
              </div>
            </form>
          )}
        </section>

        {/* Polls are published in the selected course's Stream. */}
        <section className="panel" aria-labelledby="poll-title" style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
          <div className="quiz-header">
            <div>
              <h2 id="poll-title" className="panel-title" style={{ marginBottom: '2px', display: 'flex', alignItems: 'center', gap: '6px' }}>
                <BarChart3 size={17} aria-hidden="true" />
                Class polls
              </h2>
              <p className="panel-note">
                Published in the selected course Stream · one vote per student account · alerts follow student preferences
              </p>
            </div>
            {!isPollComposerOpen && courses.length > 0 && (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                onClick={() => {
                  setIsPollComposerOpen(true);
                  setPollFeedback(null);
                }}
              >
                <Plus size={14} aria-hidden="true" />
                <span>New poll</span>
              </button>
            )}
          </div>

          {pollFeedback && (
            <p
              className={pollFeedback.tone === 'negative' ? 'notice notice-negative' : 'notice notice-positive'}
              role={pollFeedback.tone === 'negative' ? 'alert' : 'status'}
            >
              {pollFeedback.text}
            </p>
          )}
          {pollsError && <p className="notice notice-negative" role="alert">{pollsError}</p>}

          {isPollComposerOpen && (
            <form className="quiz-gen-box" onSubmit={(event) => void handleCreatePoll(event)}>
              <div className="composer-head" style={{ marginBottom: 0 }}>
                <h3 className="panel-title" style={{ fontSize: '1rem' }}>Create poll</h3>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm btn-icon"
                  aria-label="Close poll composer"
                  onClick={() => {
                    resetPollForm();
                    setIsPollComposerOpen(false);
                  }}
                >
                  <X size={15} aria-hidden="true" />
                </button>
              </div>

              <label className="field">
                <span className="field-label">Course</span>
                <select
                  className="select input"
                  value={pollCourseId}
                  onChange={(event) => setPollCourseId(event.target.value)}
                  disabled={isCreatingPoll}
                  required
                >
                  {courses.map((course) => (
                    <option key={course.course_id} value={String(course.course_id)}>
                      {course.course_code}: {course.course_name}
                    </option>
                  ))}
                </select>
              </label>

              <label className="field">
                <span className="field-label">Question / proposal</span>
                <input
                  className="input"
                  type="text"
                  maxLength={300}
                  value={pollQuestion}
                  onChange={(event) => setPollQuestion(event.target.value)}
                  placeholder="e.g. Move Thursday lab to 2:00 PM?"
                  disabled={isCreatingPoll}
                  required
                />
              </label>

              <div className="stack" style={{ gap: '8px' }}>
                <span className="field-label">Options (2–4)</span>
                {pollOptions.map((opt, idx) => (
                  <div key={idx} style={{ display: 'flex', gap: '6px', alignItems: 'center' }}>
                    <input
                      className="input"
                      type="text"
                      maxLength={120}
                      value={opt}
                      onChange={(event) => setPollOptions((current) => current.map((val, i) => (i === idx ? event.target.value : val)))}
                      placeholder={`Option ${idx + 1}`}
                      disabled={isCreatingPoll}
                      required
                    />
                    {pollOptions.length > 2 && (
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm btn-icon"
                        aria-label={`Remove option ${idx + 1}`}
                        disabled={isCreatingPoll}
                        onClick={() => setPollOptions((current) => current.filter((_, i) => i !== idx))}
                      >
                        <X size={14} aria-hidden="true" />
                      </button>
                    )}
                  </div>
                ))}
                {pollOptions.length < 4 && (
                  <button
                    type="button"
                    className="link-button"
                    style={{ alignSelf: 'flex-start', fontSize: '0.8rem', fontFamily: 'var(--font-display)' }}
                    disabled={isCreatingPoll}
                    onClick={() => setPollOptions((current) => [...current, ''])}
                  >
                    + Add option
                  </button>
                )}
              </div>

              <label className="field">
                <span className="field-label">Closes at <span className="field-optional">(optional)</span></span>
                <input
                  className="input num"
                  type="datetime-local"
                  value={pollClosesAt}
                  onChange={(event) => setPollClosesAt(event.target.value)}
                  disabled={isCreatingPoll}
                />
              </label>

              <div className="composer-foot" style={{ marginTop: 0 }}>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  disabled={isCreatingPoll}
                  onClick={() => {
                    resetPollForm();
                    setIsPollComposerOpen(false);
                  }}
                >
                  Discard
                </button>
                <button type="submit" className="btn btn-primary btn-sm" disabled={isCreatingPoll}>
                  <Send size={13} aria-hidden="true" />
                  <span>{isCreatingPoll ? 'Publishing…' : 'Publish to Course Stream'}</span>
                </button>
              </div>
            </form>
          )}

          {loadingPolls ? (
            <p className="muted" style={{ fontSize: '0.86rem' }}>Loading polls…</p>
          ) : polls.length === 0 ? (
            <p className="muted" style={{ fontSize: '0.88rem' }}>
              No class polls yet.{' '}
              {courses.length > 0 && !isPollComposerOpen && (
                <button type="button" className="link-button" onClick={() => setIsPollComposerOpen(true)}>
                  Create the first poll
                </button>
              )}
            </p>
          ) : (
            <div className="stack" style={{ gap: '10px' }}>
              {polls.map((poll) => (
                <div key={poll.poll_id} className="stack" style={{ gap: '8px' }}>
                  <PollCard
                    poll={poll}
                    canVote={false}
                    showCourseTag
                    isCreator={currentUserId !== null && poll.created_by === currentUserId}
                    onUpdated={handlePollUpdated}
                    onSendResultsToTeacher={
                      currentUserId !== null && poll.created_by === currentUserId
                        ? handleSendResultsToTeacher
                        : undefined
                    }
                  />
                  {pollEmailTargetId === poll.poll_id && (
                    <form
                      className="quiz-gen-box"
                      onSubmit={(event) => void handleSendPollResults(event, poll)}
                    >
                      <h3 className="panel-title" style={{ fontSize: '1rem' }}>Send results to course teacher</h3>
                      <p className="panel-note">The email includes the poll question, vote totals, and percentages.</p>
                      <label className="field">
                        <span className="field-label">Additional message <span className="field-optional">(optional)</span></span>
                        <textarea
                          className="textarea"
                          value={pollEmailMessage}
                          onChange={(event) => setPollEmailMessage(event.target.value)}
                          maxLength={2000}
                          rows={4}
                          disabled={sendingResultsFor === poll.poll_id}
                        />
                      </label>
                      <div className="composer-foot" style={{ marginTop: 0 }}>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          disabled={sendingResultsFor === poll.poll_id}
                          onClick={() => setPollEmailTargetId(null)}
                        >
                          Cancel
                        </button>
                        <button
                          type="submit"
                          className="btn btn-primary btn-sm"
                          disabled={sendingResultsFor === poll.poll_id}
                        >
                          <Send size={13} aria-hidden="true" />
                          <span>{sendingResultsFor === poll.poll_id ? 'Sending…' : 'Send email'}</span>
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

      </div>
    </div>
  );
};
