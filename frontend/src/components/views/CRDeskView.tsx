import React, { useEffect, useState } from 'react';
import { Send } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import api, { type BackendCourse } from '../../services/api';

// Sample reschedule poll; the share is computed from the votes.
const POLL = { proposal: 'Move the CSE-3102 lab to Thursday, 2:00 PM', yes: 48, no: 4 };

type NoticeType = 'DEADLINE_ALERT' | 'SCHEDULE_UPDATE';

export const CRDeskView: React.FC = () => {
  const { session, setViolation } = useAuth();
  const [courses, setCourses] = useState<BackendCourse[]>([]);
  const [loadingCourses, setLoadingCourses] = useState(true);
  const [coursesError, setCoursesError] = useState<string | null>(null);
  const [selectedCourseId, setSelectedCourseId] = useState<string>('');
  const [noticeType, setNoticeType] = useState<NoticeType>('DEADLINE_ALERT');
  const [noticeTitle, setNoticeTitle] = useState('');
  const [broadcastMsg, setBroadcastMsg] = useState('');
  const [isSending, setIsSending] = useState(false);
  const [feedback, setFeedback] = useState<{ tone: 'positive' | 'negative' | 'neutral'; text: string } | null>(null);

  useEffect(() => {
    let active = true;
    api.listCourses()
      .then((rows) => {
        if (!active) return;
        setCourses(rows);
        setSelectedCourseId((current) => (
          current && rows.some((course) => String(course.course_id) === current)
            ? current
            : rows[0] ? String(rows[0].course_id) : ''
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
    return () => {
      active = false;
    };
  }, []);

  const handleBroadcast = async (event: React.FormEvent) => {
    event.preventDefault();
    // Pattern 3: Proxy Check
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
        tone: result.queued_targets > 0 ? 'positive' : 'neutral',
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

  const votes = POLL.yes + POLL.no;
  const yesShare = votes > 0 ? (POLL.yes / votes) * 100 : 0;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">CR desk</h1>
          <p className="page-sub">
            {session?.name || 'Class representative'}{session?.roll ? `, roll ${session.roll}` : ''} · Discord &amp; Telegram notice broadcasts and class coordination
          </p>
        </div>
      </div>

      <div className="split split-3-2">

        {/* Part 1: Live CR Notice Broadcast to Discord & Telegram */}
        <section className="panel" aria-labelledby="broadcast-title">
          <h2 id="broadcast-title" className="panel-title" style={{ marginBottom: '4px' }}>Notice broadcast</h2>
          <p className="panel-desc" style={{ marginTop: 0 }}>
            Streams a notice to enrolled students who have enabled Discord or Telegram alerts for the selected course.
          </p>

          {coursesError && (
            <p className="notice notice-negative" role="alert" style={{ marginBottom: '12px' }}>
              {coursesError}
            </p>
          )}

          {!loadingCourses && courses.length === 0 && !coursesError ? (
            <p className="muted" style={{ fontSize: '0.9rem' }}>
              Join a course with its class code first to broadcast notices to classmates.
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
                  placeholder="Write the notice to stream to your classmates' Discord and Telegram alerts…"
                  rows={4}
                  maxLength={2000}
                  disabled={isSending}
                  required
                />
              </label>

              <div style={{ display: 'flex', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                <button
                  type="submit"
                  className="btn btn-primary"
                  disabled={loadingCourses || isSending || !selectedCourseId || !broadcastMsg.trim()}
                >
                  <Send size={15} aria-hidden="true" />
                  <span>{isSending ? 'Broadcasting…' : 'Broadcast to Discord & Telegram'}</span>
                </button>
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

        {/* Schedule Reschedule Coordination (Parts 2 & 3 — kept as preview) */}
        <section className="panel" aria-labelledby="poll-title" style={{ display: 'flex', flexDirection: 'column' }}>
          <h2 id="poll-title" className="panel-title" style={{ marginBottom: '4px' }}>Reschedule poll</h2>
          <p className="panel-desc" style={{ marginTop: 0 }}>
            Makeup classes and slot changes the class has voted on.
          </p>

          <div style={{ padding: '14px 16px', backgroundColor: 'var(--color-surface-sunken)', borderRadius: 'var(--radius-control)' }}>
            <span className="row-title">{POLL.proposal}</span>
            <div className="bar" style={{ marginTop: '12px', backgroundColor: '#dcdcda' }} role="img" aria-label={`${POLL.yes} yes, ${POLL.no} no`}>
              <div className="bar-fill" style={{ width: `${yesShare}%`, backgroundColor: 'var(--text)' }} />
            </div>
            <div className="bar-ends num">
              <span>{POLL.yes} yes</span>
              <span>{POLL.no} no</span>
            </div>
            <p className="row-meta" style={{ marginTop: '8px' }}>Quorum reached · {votes} votes</p>
          </div>
          <div style={{ minHeight: '16px', flex: 'none' }} />

          <button
            className="btn btn-secondary btn-sm"
            style={{ marginTop: 'auto', alignSelf: 'flex-start' }}
            onClick={() => alert('Schedule proposal forwarded to Course Chair Gojo Satoru')}
          >
            Send request to teacher
          </button>
        </section>

      </div>
    </div>
  );
};
