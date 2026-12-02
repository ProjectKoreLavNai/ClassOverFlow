import React, { Suspense, lazy, useCallback, useEffect, useMemo, useState } from 'react';
import { Calendar, CheckCircle2, FileText, UserPlus } from 'lucide-react';
import { getCourseTheme } from '../../utils/courseTheme';
import { useAuth } from '../../context/AuthContext';
import api, { type UpcomingTodoAssignment } from '../../services/api';
import { ListRowsSkeleton } from '../ui/Skeleton';

const JoinCourseModal = lazy(() =>
  import('../classroom/JoinCourseModal').then((m) => ({ default: m.JoinCourseModal }))
);

type TodoFilter = 'assigned' | 'missing' | 'done';

interface TodoTask {
  id: string;
  itemType: 'ASSIGNMENT' | 'QUIZ';
  courseCode: string;
  course: string;
  title: string;
  deadline: string;
  points: string;
  status: TodoFilter;
}

const TODO_PAGE_SIZE = 30;

const mapTodoTask = (task: UpcomingTodoAssignment, now: number): TodoTask => {
  const isDone = ['SUBMITTED', 'GRADED', 'TIMED_OUT'].includes(task.submission_status ?? '');
  const isPast = task.item_type === 'QUIZ'
    ? task.status === 'CLOSED' || Boolean(task.deadline && new Date(task.deadline).getTime() < now)
    : Boolean(task.deadline && new Date(task.deadline).getTime() < now);
  const status: TodoFilter = isDone ? 'done' : isPast ? 'missing' : 'assigned';
  const startTimeDate = task.start_time ? new Date(task.start_time) : null;
  const startTime = startTimeDate?.getTime() ?? null;
  const dateLabel = task.item_type === 'QUIZ'
    ? [
      startTimeDate && startTime !== null && startTime > now
        ? `Opens ${startTimeDate.toLocaleString()}`
        : null,
      task.deadline ? `Closes ${new Date(task.deadline).toLocaleString()}` : null,
      startTime === null || startTime <= now
        ? task.deadline ? null : `Available now · ${task.duration_minutes} min`
        : null,
    ].filter(Boolean).join(' · ')
    : task.deadline ? `Due ${new Date(task.deadline).toLocaleString()}` : 'No deadline';

  return {
    id: `${task.item_type.toLowerCase()}-${task.assignment_id ?? task.quiz_id}`,
    itemType: task.item_type,
    courseCode: task.course_code,
    course: task.course_name,
    title: task.title,
    deadline: dateLabel || 'No deadline',
    points: task.item_type === 'QUIZ'
      ? `${task.total_marks} marks · ${task.duration_minutes} min`
      : `${task.total_marks} points`,
    status,
  };
};

interface Props {
  onOpenCourse: (courseCode: string) => void;
}

export const StudentTodoView: React.FC<Props> = ({ onOpenCourse }) => {
  const { session } = useAuth();
  const [isJoinOpen, setIsJoinOpen] = useState(false);
  const [filter, setFilter] = useState<TodoFilter>('assigned');
  const [tasks, setTasks] = useState<TodoTask[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const loadTasks = useCallback(async (offset = 0, append = false, bypassCache = false) => {
    if (append) setIsLoadingMore(true);
    else setIsLoading(true);

    try {
      // Single unified backend query across all enrolled courses instead of N+1 calls.
      const page = await api.listMyUpcomingAssignments({
        limit: TODO_PAGE_SIZE,
        offset,
        bypassCache,
      });
      const now = Date.now();
      const loaded = page.data.map((item) => mapTodoTask(item, now));
      setTasks((current) => (append ? [...current, ...loaded] : loaded));
      setHasMore(Boolean(page.meta.has_more));
      setLoadError(null);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : 'Unable to load coursework');
    } finally {
      setIsLoading(false);
      setIsLoadingMore(false);
    }
  }, []);

  useEffect(() => {
    if (session?.role === 'student' || session?.role === 'cr') {
      void loadTasks(0, false, false);
    } else {
      setIsLoading(false);
    }
  }, [session?.id, session?.role, loadTasks]);

  const counts = useMemo(() => ({
    assigned: tasks.filter((t) => t.status === 'assigned').length,
    missing: tasks.filter((t) => t.status === 'missing').length,
    done: tasks.filter((t) => t.status === 'done').length,
  }), [tasks]);

  const visible = useMemo(() => tasks.filter((t) => t.status === filter), [tasks, filter]);
  const emptyText: Record<TodoFilter, string> = {
    assigned: 'Nothing assigned right now.',
    missing: 'Nothing missing. Everything due so far has been handed in.',
    done: 'Work you hand in shows up here once it has been turned in or graded.',
  };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="page-title">To-do</h1>
          <p className="page-sub">Coursework, quizzes and lab submissions from every course you're in</p>
        </div>

        <button className="btn btn-secondary" onClick={() => setIsJoinOpen(true)}>
          <UserPlus size={16} aria-hidden="true" />
          <span>Join course</span>
        </button>
      </div>

      <div className="segmented" role="group" aria-label="Filter coursework" style={{ marginBottom: '16px' }}>
        {([
          ['assigned', 'Assigned'],
          ['missing', 'Missing'],
          ['done', 'Done'],
        ] as Array<[TodoFilter, string]>).map(([id, label]) => (
          <button key={id} type="button" aria-pressed={filter === id} onClick={() => setFilter(id)}>
            {label} <span className="num muted">{counts[id]}</span>
          </button>
        ))}
      </div>

      {isLoading && tasks.length === 0 ? (
        <ListRowsSkeleton rows={5} />
      ) : visible.length === 0 ? (
        <p className="panel muted">{loadError || emptyText[filter]}</p>
      ) : (
        <>
          <ul className="todo-list">
            {visible.map((task) => (
              <li key={task.id} className="todo-card perf-card">
                <span className="todo-icon" aria-hidden="true">
                  <FileText size={20} strokeWidth={1.75} />
                </span>

                <div className="todo-main">
                  <span className="todo-course" style={{ color: getCourseTheme({ code: task.courseCode }).textAccent }}>
                    {task.courseCode}: {task.course}
                  </span>
                  <h2 className="todo-title">{task.title}</h2>
                  <span className="todo-meta">
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                      <Calendar size={14} aria-hidden="true" />
                      {task.deadline}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span>{task.points}</span>
                  </span>
                </div>

                {task.itemType === 'QUIZ' ? (
                  <button className="btn btn-secondary" onClick={() => onOpenCourse(task.courseCode)}>
                    <CheckCircle2 size={16} aria-hidden="true" />
                    <span>Open course</span>
                  </button>
                ) : (
                  <button
                    className="btn btn-secondary"
                    onClick={() => alert(`Opening submission workspace for ${task.title}`)}
                  >
                    <CheckCircle2 size={16} aria-hidden="true" />
                    <span>{task.status === 'done' ? 'View work' : 'Submit work'}</span>
                  </button>
                )}
              </li>
            ))}
          </ul>

          {hasMore && (
            <div className="pagination-bar" style={{ justifyContent: 'center', marginTop: '16px' }}>
              <button
                type="button"
                className="btn btn-secondary"
                disabled={isLoadingMore}
                onClick={() => void loadTasks(tasks.length, true, false)}
              >
                {isLoadingMore ? 'Loading more coursework…' : 'Load more coursework'}
              </button>
            </div>
          )}
        </>
      )}

      {isJoinOpen && (
        <Suspense fallback={null}>
          <JoinCourseModal
            isOpen={isJoinOpen}
            onClose={() => setIsJoinOpen(false)}
            onJoined={(course) => {
              void loadTasks(0, false, true);
              alert(`Successfully enrolled in ${course.code}: ${course.title}!`);
            }}
          />
        </Suspense>
      )}
    </div>
  );
};
