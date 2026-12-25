import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  CalendarDays,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock3,
  FileText,
  MapPin,
  Pencil,
  Plus,
  RefreshCw,
  StickyNote,
  Trash2,
  X,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import api, { type CalendarEvent, type CalendarNote, type CalendarWeek } from '../../services/api';
import { getCourseTheme } from '../../utils/courseTheme';
import { HoldButton } from '../ui/HoldButton';
import { SkeletonHandoff } from '../ui/SkeletonHandoff';

interface Props {
  onOpenEvent: (event: CalendarEvent) => void;
}

interface NoteDraft {
  noteId: number | null;
  anchorDate: string;
  noteDate: string;
  title: string;
  body: string;
}

const REFRESH_INTERVAL_MS = 60_000;
const WEEKDAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

const dateKey = (date: Date): string => {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

const mondayOf = (date: Date): Date => {
  const monday = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 12);
  monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
  return monday;
};

const addDays = (date: Date, count: number): Date => {
  const result = new Date(date);
  result.setDate(result.getDate() + count);
  return result;
};

const localTimezone = (): string =>
  Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';

const formatTime = (timestamp: string | null): string | null =>
  timestamp
    ? new Date(timestamp).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })
    : null;

const getEventDate = (event: CalendarEvent): string | null => {
  const timestamp = event.start_at ?? event.end_at;
  return timestamp ? dateKey(new Date(timestamp)) : null;
};

const getEventTime = (event: CalendarEvent): string => {
  const start = formatTime(event.start_at);
  const end = formatTime(event.end_at);
  if (event.event_type === 'ASSIGNMENT') return start ? `Due ${start}` : 'Due today';
  if (start && end) return `${start} – ${end}`;
  if (start) return `Starts ${start}`;
  if (end) return `Ends ${end}`;
  return 'All day';
};

const eventLabel: Record<CalendarEvent['event_type'], string> = {
  ASSIGNMENT: 'Assignment deadline',
  QUIZ: 'Quiz',
  CLASS: 'Class',
};

const eventIcon: Record<CalendarEvent['event_type'], React.FC<{ size?: number }>> = {
  ASSIGNMENT: FileText,
  QUIZ: CheckCircle2,
  CLASS: CalendarDays,
};

const eventStatusLabel = (event: CalendarEvent): string => {
  const status = event.submission_status ?? event.status;
  if (!status) return 'Scheduled';
  const labels: Record<string, string> = {
    PUBLISHED: 'Published',
    CLOSED: 'Closed',
    UNSUBMITTED: 'Not submitted',
    SUBMITTED: 'Submitted',
    GRADED: 'Graded',
    IN_PROGRESS: 'In progress',
    TIMED_OUT: 'Timed out',
  };
  return labels[status] ?? status;
};

const formatWeekLabel = (start: Date): string => {
  const end = addDays(start, 6);
  const monthDay = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
  const monthYear = new Intl.DateTimeFormat(undefined, { month: 'long', year: 'numeric' });
  if (start.getMonth() === end.getMonth() && start.getFullYear() === end.getFullYear()) {
    return `${monthDay.format(start)} – ${monthDay.format(end)}, ${start.getFullYear()}`;
  }
  return `${monthDay.format(start)} – ${monthDay.format(end)} · ${monthYear.format(end)}`;
};

export const CalendarView: React.FC<Props> = ({ onOpenEvent }) => {
  const { session } = useAuth();
  const [weekStart, setWeekStart] = useState(() => mondayOf(new Date()));
  const [todayKey] = useState(() => dateKey(new Date()));
  const [week, setWeek] = useState<CalendarWeek | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [noteError, setNoteError] = useState<string | null>(null);
  const [isSavingNote, setIsSavingNote] = useState(false);
  const [draft, setDraft] = useState<NoteDraft | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const weekStartKey = useMemo(() => dateKey(weekStart), [weekStart]);
  const [timezone] = useState(() => localTimezone());
  const weekDays = useMemo(
    () => Array.from({ length: 7 }, (_, index) => {
      const date = addDays(weekStart, index);
      return { date, key: dateKey(date), label: WEEKDAY_NAMES[index] };
    }),
    [weekStart]
  );
  const isStudent = session?.role === 'student';

  const loadWeek = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await api.getCalendarWeek(weekStartKey, timezone, {
        bypassCache: true,
        signal,
      });
      if (!signal?.aborted) {
        setWeek(result);
        setLoadError(null);
      }
    } catch (error) {
      if (!signal?.aborted) {
        setLoadError(error instanceof Error ? error.message : 'Unable to load your calendar.');
      }
    } finally {
      if (!signal?.aborted) {
        setIsLoading(false);
        setIsRefreshing(false);
      }
    }
  }, [timezone, weekStartKey]);

  useEffect(() => {
    const controller = new AbortController();
    const refreshIfVisible = () => {
      if (document.visibilityState === 'visible') void loadWeek(controller.signal);
    };
    void Promise.resolve().then(() => loadWeek(controller.signal));
    const intervalId = window.setInterval(refreshIfVisible, REFRESH_INTERVAL_MS);
    document.addEventListener('visibilitychange', refreshIfVisible);
    return () => {
      controller.abort();
      window.clearInterval(intervalId);
      document.removeEventListener('visibilitychange', refreshIfVisible);
    };
  }, [loadWeek, session?.id]);

  const eventsByDay = useMemo(() => {
    const grouped = new Map<string, CalendarEvent[]>();
    for (const event of week?.events ?? []) {
      const key = getEventDate(event);
      if (!key) continue;
      grouped.set(key, [...(grouped.get(key) ?? []), event]);
    }
    return grouped;
  }, [week]);

  const notesByDay = useMemo(() => {
    const grouped = new Map<string, CalendarNote[]>();
    for (const note of week?.notes ?? []) {
      grouped.set(note.note_date, [...(grouped.get(note.note_date) ?? []), note]);
    }
    return grouped;
  }, [week]);

  const openNewNote = (noteDate: string) => {
    setNoteError(null);
    setDraft({ noteId: null, anchorDate: noteDate, noteDate, title: '', body: '' });
  };

  const openEditNote = (note: CalendarNote) => {
    setNoteError(null);
    setDraft({
      noteId: note.note_id,
      anchorDate: note.note_date,
      noteDate: note.note_date,
      title: note.title,
      body: note.body,
    });
  };

  const saveNote = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!draft) return;
    setIsSavingNote(true);
    setNoteError(null);
    try {
      const payload = {
        note_date: draft.noteDate,
        title: draft.title.trim(),
        body: draft.body.trim(),
      };
      if (draft.noteId === null) await api.createCalendarNote(payload);
      else await api.updateCalendarNote(draft.noteId, payload);
      setDraft(null);
      setIsRefreshing(true);
      await loadWeek();
    } catch (error) {
      setNoteError(error instanceof Error ? error.message : 'Unable to save this note.');
    } finally {
      setIsSavingNote(false);
    }
  };

  const deleteNote = async (noteId: number) => {
    setNoteError(null);
    try {
      await api.deleteCalendarNote(noteId);
      if (draft?.noteId === noteId) setDraft(null);
      setIsRefreshing(true);
      await loadWeek();
    } catch (error) {
      setNoteError(error instanceof Error ? error.message : 'Unable to delete this note.');
    }
  };

  const changeWeek = (offset: number) => {
    setDraft(null);
    setNoteError(null);
    setWeek(null);
    setIsLoading(true);
    setWeekStart((current) => addDays(current, offset * 7));
  };

  const goToToday = () => {
    setDraft(null);
    setWeek(null);
    setIsLoading(true);
    setWeekStart(mondayOf(new Date()));
  };

  return (
    <div className="page calendar-page">
      <header className="page-head calendar-page-head">
        <div>
          <h1 className="page-title">Calendar</h1>
          <p className="page-sub">Weekly classes, quizzes, assignment deadlines, and your personal notes.</p>
        </div>
        <div className="calendar-week-controls" aria-label="Calendar week controls">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => changeWeek(-1)}
            aria-label="Previous week"
          >
            <ChevronLeft size={16} aria-hidden="true" />
            <span>Previous</span>
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={goToToday}>
            Today
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => changeWeek(1)}
            aria-label="Next week"
          >
            <span>Next</span>
            <ChevronRight size={16} aria-hidden="true" />
          </button>
        </div>
      </header>

      <section className="calendar-week-panel panel" aria-label={`Week of ${weekStartKey}`}>
        <div className="calendar-week-heading">
          <div>
            <h2 className="panel-title">{formatWeekLabel(weekStart)}</h2>
            <p className="muted calendar-week-meta">
              {week?.events.length ?? 0} scheduled item{week?.events.length === 1 ? '' : 's'}
              {isStudent ? ' · Notes are private to you' : ''}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm calendar-refresh"
            onClick={() => {
              setIsRefreshing(true);
              void loadWeek();
            }}
            disabled={isRefreshing || isLoading}
            aria-label="Refresh calendar"
          >
            <RefreshCw size={15} aria-hidden="true" />
            <span>{isRefreshing ? 'Refreshing…' : 'Refresh'}</span>
          </button>
        </div>

        {loadError && (
          <div className="calendar-error" role="alert">
            <span>{loadError}</span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setIsLoading(true);
                void loadWeek();
              }}
            >
              Try again
            </button>
          </div>
        )}

        {noteError && <p className="calendar-error-text" role="alert">{noteError}</p>}

        <SkeletonHandoff
          loading={isLoading && !week}
          skeleton={(
            <div className="calendar-loading" aria-busy="true" aria-label="Loading calendar">
              {weekDays.map((day) => (
                <div className="calendar-day-skeleton" key={day.key}>
                  <span className="skeleton skeleton-text" />
                  <span className="skeleton skeleton-text" />
                </div>
              ))}
            </div>
          )}
        >
          <div className="calendar-week-grid">
            {weekDays.map(({ date, key, label }) => {
              const dayEvents = eventsByDay.get(key) ?? [];
              const dayNotes = notesByDay.get(key) ?? [];
              const isToday = key === todayKey;
              return (
                <section className={`calendar-day${isToday ? ' is-today' : ''}`} key={key} aria-label={`${label} ${key}`}>
                  <header className="calendar-day-head">
                    <div>
                      <p className="calendar-day-name">{label}</p>
                      <p className="calendar-day-date">{new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(date)}</p>
                    </div>
                    {isStudent && (
                      <button
                        type="button"
                        className="calendar-add-note"
                        onClick={() => openNewNote(key)}
                        aria-label={`Add personal note for ${label}`}
                      >
                        <Plus size={15} aria-hidden="true" />
                        <span>Note</span>
                      </button>
                    )}
                  </header>

                  <div className="calendar-day-items">
                    {dayEvents.map((item) => {
                      const Icon = eventIcon[item.event_type];
                      const theme = getCourseTheme({ code: item.course_code });
                      return (
                        <article className={`calendar-event calendar-event-${item.event_type.toLowerCase()}`} key={`${item.event_type}-${item.event_id}`}>
                          <span className="calendar-event-icon" aria-hidden="true">
                            <Icon size={16} />
                          </span>
                          <button
                            type="button"
                            className="calendar-event-open"
                            onClick={() => onOpenEvent(item)}
                            aria-label={`Open ${eventLabel[item.event_type]}: ${item.title}`}
                          >
                            <span className="calendar-event-main">
                              <span className="calendar-event-topline">
                                <span className="calendar-event-type">{eventLabel[item.event_type]}</span>
                                <span className="calendar-event-status">{eventStatusLabel(item)}</span>
                              </span>
                              <strong className="calendar-event-title">{item.title}</strong>
                              <span className="calendar-event-course" style={{ color: theme.textAccent }}>
                                {item.course_code} · {item.course_name}
                              </span>
                              <span className="calendar-event-meta">
                                <Clock3 size={13} aria-hidden="true" />
                                <span>{getEventTime(item)}</span>
                              </span>
                              {item.room && (
                                <span className="calendar-event-meta">
                                  <MapPin size={13} aria-hidden="true" />
                                  <span>{item.room}</span>
                                </span>
                              )}
                            </span>
                          </button>
                        </article>
                      );
                    })}

                    {dayNotes.map((note) => (
                      <article className="calendar-note" key={note.note_id}>
                        <span className="calendar-note-icon" aria-hidden="true">
                          <StickyNote size={15} />
                        </span>
                        <div className="calendar-note-main">
                          <h3 className="calendar-note-title">{note.title}</h3>
                          <p className="calendar-note-body">{note.body}</p>
                        </div>
                        <div className="calendar-note-actions">
                          <button
                            type="button"
                            className="calendar-icon-button"
                            onClick={() => openEditNote(note)}
                            aria-label={`Edit note: ${note.title}`}
                          >
                            <Pencil size={14} aria-hidden="true" />
                          </button>
                          <HoldButton
                            className="calendar-icon-button is-danger"
                            action="delete this note"
                            onConfirm={() => void deleteNote(note.note_id)}
                            aria-label={`Delete note: ${note.title}`}
                          >
                            <Trash2 size={14} aria-hidden="true" />
                          </HoldButton>
                        </div>
                      </article>
                    ))}

                    {draft?.anchorDate === key && (
                      <form className="calendar-note-form" onSubmit={(event) => void saveNote(event)}>
                        <div className="calendar-note-form-head">
                          <strong>{draft.noteId === null ? 'New personal note' : 'Edit personal note'}</strong>
                          <button
                            type="button"
                            className="calendar-icon-button"
                            onClick={() => setDraft(null)}
                            aria-label="Close note editor"
                          >
                            <X size={15} aria-hidden="true" />
                          </button>
                        </div>
                        <label className="calendar-form-field">
                          <span>Date</span>
                          <input
                            className="input"
                            type="date"
                            value={draft.noteDate}
                            onChange={(event) => setDraft((current) => current ? { ...current, noteDate: event.target.value } : current)}
                            required
                          />
                        </label>
                        <label className="calendar-form-field">
                          <span>Title</span>
                          <input
                            className="input"
                            value={draft.title}
                            maxLength={120}
                            onChange={(event) => setDraft((current) => current ? { ...current, title: event.target.value } : current)}
                            required
                          />
                        </label>
                        <label className="calendar-form-field">
                          <span>Note</span>
                          <textarea
                            className="input calendar-note-textarea"
                            value={draft.body}
                            maxLength={5000}
                            rows={3}
                            onChange={(event) => setDraft((current) => current ? { ...current, body: event.target.value } : current)}
                            required
                          />
                        </label>
                        <button type="submit" className="btn btn-primary btn-sm" disabled={isSavingNote}>
                          {isSavingNote ? 'Saving…' : 'Save note'}
                        </button>
                      </form>
                    )}

                    {dayEvents.length === 0 && dayNotes.length === 0 && draft?.anchorDate !== key && (
                      <p className="calendar-day-empty">Nothing scheduled</p>
                    )}
                  </div>
                </section>
              );
            })}
          </div>
        </SkeletonHandoff>
        <p className="calendar-refresh-note">Updates automatically every minute while this page is open.</p>
      </section>
    </div>
  );
};
