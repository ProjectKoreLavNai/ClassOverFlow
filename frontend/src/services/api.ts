/**
 * ClassOverFlow Backend API Client
 * Connects the React frontend to the FastAPI backend service
 */

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || '';

export interface ApiResponse<T> {
  data: T;
  error?: string | any[];
}

export interface PaginationMeta {
  limit: number | null;
  offset: number;
  has_more: boolean;
  total?: number;
  pending_count?: number;
}

export interface PaginatedResult<T> {
  data: T[];
  meta: PaginationMeta;
}

export interface AssignmentSubmissionSummary {
  total_students: number;
  submitted: number;
  graded: number;
  unsubmitted: number;
}

export interface UpcomingTodoAssignment {
  item_type: 'ASSIGNMENT' | 'QUIZ';
  assignment_id: number | null;
  quiz_id: number | null;
  course_id: number;
  course_code: string;
  course_name: string;
  title: string;
  deadline: string | null;
  start_time: string | null;
  duration_minutes: number | null;
  total_marks: number;
  status: string;
  submission_status?: 'UNSUBMITTED' | 'SUBMITTED' | 'GRADED' | 'IN_PROGRESS' | 'TIMED_OUT' | null;
  marks_obtained?: number | null;
  submitted_at?: string | null;
}

export interface CalendarEvent {
  event_type: 'ASSIGNMENT' | 'QUIZ' | 'CLASS';
  event_id: number;
  course_id: number;
  course_code: string;
  course_name: string;
  title: string;
  start_at: string | null;
  end_at: string | null;
  status: string | null;
  submission_status: string | null;
  room: string | null;
}

export interface CourseworkTarget {
  event_type: 'ASSIGNMENT' | 'QUIZ';
  event_id: number;
}

export interface CalendarNote {
  note_id: number;
  note_date: string;
  title: string;
  body: string;
  created_at: string;
  updated_at: string;
}

export interface CalendarWeek {
  week_start: string;
  week_end: string;
  timezone: string;
  events: CalendarEvent[];
  notes: CalendarNote[];
}

export interface BackendUser {
  user_id?: number;
  email: string;
  role: string;
  username: string;
  full_name?: string;
  phone?: string | null;
  is_verified?: boolean;
}

export type AuditActionType =
  | 'ROLE_CHANGE'
  | 'ACCOUNT_VERIFICATION'
  | 'CR_STATUS_CHANGE'
  | 'MARKS_INSERT'
  | 'MARKS_UPDATE'
  | 'MARKS_DELETE'
  | 'COURSE_DELETE'
  | 'SUBMISSION_HISTORY';

export interface BackendAuditLog {
  audit_id: number;
  actor_user_id: number | null;
  actor_name: string | null;
  actor_email: string | null;
  actor_role: string | null;
  action_type: AuditActionType | string;
  target_table: string;
  target_record_id: number;
  old_values: Record<string, unknown> | null;
  new_values: Record<string, unknown> | null;
  created_at: string | null;
}

export interface AuthTokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: BackendUser;
}

export interface BackendCourse {
  course_id: number;
  course_name: string;
  course_code: string;
  description: string;
  syllabus: string;
  is_active?: boolean;
  is_hidden?: boolean;
  email_domain_restriction_enabled?: boolean;
  allowed_email_domains?: string[];
  class_code?: string;
  teacher_email?: string;
  teacher_name?: string;
  teacher_id?: number;
  created_at?: string;
  students_count?: number;
  topics_count?: number;
  completed_topics_count?: number;
  syllabus_coverage_pct?: number | null;
  is_course_cr?: boolean;
  representative_name?: string | null;
  representative_student_id?: number | null;
}

export interface BackendTopic {
  topic_id: number;
  course_id: number;
  topic_name: string;
  description?: string | null;
  sequence_no: number;
  weightage_pct: number;
  is_completed: boolean;
  completed_at?: string | null;
}

export interface BackendQuiz {
  quiz_id: number;
  course_id: number;
  title: string;
  topic_id: number | null;
  question_count: number;
  total_marks: number;
  duration_minutes: number;
  start_time: string | null;
  end_time: string | null;
  status: 'DRAFT' | 'PUBLISHED' | 'CLOSED';
  created_at?: string;
  server_now?: string;
  results_released?: boolean;
  student_attempt_status?: 'SUBMITTED' | 'TIMED_OUT' | 'ABSENT' | null;
  student_score?: number | null;
  questions?: BackendQuizQuestion[];
}

export interface BackendQuizQuestion {
  question_id: number;
  question_text: string;
  option_a: string;
  option_b: string;
  option_c: string;
  option_d: string;
  marks: number;
  correct_option?: 'A' | 'B' | 'C' | 'D';
  explanation?: string;
  selected_option?: 'A' | 'B' | 'C' | 'D' | null;
  is_correct?: boolean;
  earned_marks?: number;
}

export interface BackendQuizCandidate extends Omit<BackendQuizQuestion, 'question_id'> {
  generation_question_id: number;
  generation_id: number;
  question_fingerprint?: string;
  is_selected?: boolean;
}

export interface BackendQuizGeneration {
  generation_id: number;
  quiz_id: number;
  topic_id?: number | null;
  topic: string;
  question_count: number;
  difficulty: string;
  instructions: string;
  status: 'PENDING' | 'COMPLETED' | 'FAILED';
  failure_reason: string | null;
  created_at: string;
  completed_at: string | null;
  questions?: BackendQuizCandidate[];
}

export interface BackendQuizAttempt {
  attempt_id: number;
  quiz_id: number;
  started_at: string;
  expires_at: string;
  submitted_at: string | null;
  status: 'IN_PROGRESS' | 'SUBMITTED' | 'TIMED_OUT';
  score: number | null;
  total_marks: number;
  existing_attempt?: boolean;
  review_available?: boolean;
  questions?: BackendQuizQuestion[];
  selected_answers?: Record<string, 'A' | 'B' | 'C' | 'D' | null>;
  answers?: BackendQuizQuestion[];
}

export interface BackendQuizResultSummary {
  attempt_id: number;
  student_id: number;
  student_name: string;
  score: number | null;
  attempt_status: 'IN_PROGRESS' | 'SUBMITTED' | 'TIMED_OUT';
  started_at: string;
  submitted_at: string | null;
  expires_at: string | null;
}

export interface BackendSyllabusSummary {
  course_id: number;
  topics: BackendTopic[];
  coverage_pct: number | null;
  completed_count: number;
  total_count: number;
  completed_weightage_pct: number;
  total_weightage_pct: number;
}

export interface BackendMark {
  mark_id: number;
  student_id: number;
  assessment_name: string;
  marks_obtained: number;
  total_marks: number;
  recorded_at: string;
}

export type QuizCtPolicy = 'AVERAGE' | 'LATEST' | 'SUM_CAPPED';

export interface BackendGradebook {
  course_id: number;
  classes_held: number;
  average_attendance: number | null;
  below_minimum: Array<{
    student_id: number;
    full_name: string;
    attendance_percent: number;
  }>;
  students: Array<{
    student_id: number;
    full_name: string;
    username: string;
    attended: number;
    attendance_percent: number | null;
    marks: BackendMark[];
  }>;
  sessions: Array<{
    session_id: number;
    session_date: string;
    records: Array<{ student_id: number; status: 'PRESENT' | 'ABSENT' }>;
  }>;
}

export interface BackendAssignment {
  assignment_id: number;
  course_id?: number;
  title: string;
  description?: string | null;
  deadline: string | null;
  total_marks: number;
  status?: 'DRAFT' | 'PUBLISHED' | 'CLOSED' | 'ARCHIVED';
  /** Teachers only: null means everyone in the course. */
  student_ids?: number[] | null;
  weight?: number;
  attachments?: BackendAssignmentFile[];
  submission_summary?: AssignmentSubmissionSummary;
  submission?: {
    submission_id: number | null;
    status: 'UNSUBMITTED' | 'SUBMITTED' | 'GRADED' | null;
    submitted_at?: string | null;
    sha256_hash?: string | null;
    wax_seal_token?: string | null;
    wax_seal_signature_valid?: boolean;
    marks_obtained?: number | null;
    feedback?: string | null;
    files?: BackendAssignmentFile[];
  } | null;
}

export interface BackendAssignmentFile {
  file_id: number;
  file_name: string;
  file_size: number;
  mime_type: string;
  sha256_hash?: string | null;
}

export interface BackendSubmission {
  submission_id: number | null;
  assignment_id: number;
  student_id: number;
  full_name?: string;
  username?: string;
  status: 'UNSUBMITTED' | 'SUBMITTED' | 'GRADED';
  submitted_at?: string | null;
  sha256_hash?: string | null;
  wax_seal_token?: string | null;
  wax_seal_signature_valid?: boolean;
  legacy_override_available?: boolean;
  files?: BackendAssignmentFile[];
  file_id?: number | null;
  file_name?: string | null;
  file_size?: number | null;
  marks_obtained?: number | null;
  feedback?: string | null;
}

export interface BackendSubmissionHistoryEvent {
  version: number;
  event_type: 'SUBMITTED' | 'GRADED';
  event_at: string | null;
  submitted_at?: string | null;
  marks_obtained?: number | null;
  feedback?: string | null;
  is_current: boolean;
  files: Array<{
    file_index: number;
    file_name: string;
    file_size: number;
    mime_type: string;
  }>;
}

export interface BackendSignedFileUrl {
  url: string;
  expires_in: number;
}

export interface BackendCourseMember {
  student_id: number;
  full_name: string;
  username: string;
  email: string;
  enrolled_at: string | null;
  is_course_cr?: boolean;
}

export interface BackendAnnouncement {
  announcement_id: number;
  course_id: number;
  material_id?: number | null;
  material_title?: string | null;
  material_files?: BackendMaterialFile[];
  attachments?: BackendAnnouncementAttachment[];
  title: string | null;
  content: string;
  author_email?: string;
  author_name?: string;
  author_role?: 'TEACHER' | 'CR' | string;
  created_at?: string;
  comments?: BackendComment[];
}

export interface BackendAnnouncementAttachment extends BackendAssignmentFile {
  uploaded_at?: string;
}

export type BackendMaterialType =
  | 'LECTURE_SLIDES'
  | 'BOOKS'
  | 'COURSE_OUTLINE'
  | 'RESOURCES';

export interface BackendMaterialFile {
  file_id: number;
  file_name: string;
  file_size: number;
  mime_type: string;
  uploaded_at?: string;
}

export interface BackendMaterial {
  material_id: number;
  course_id: number;
  topic_id: number | null;
  topic_name?: string | null;
  posted_by: number;
  title: string;
  description?: string | null;
  material_type: BackendMaterialType;
  external_url?: string | null;
  status: 'DRAFT' | 'PUBLISHED';
  published_at?: string | null;
  created_at?: string;
  edited_at?: string;
  author_email?: string;
  files: BackendMaterialFile[];
}

export interface BackendLectureSummary {
  overview: string;
  key_concepts: string[];
  important_definitions: Array<{ term?: string; definition?: string }>;
  formulas_rules: string[];
  key_examples: string[];
  main_takeaways: string[];
}

export interface BackendLectureSummaryResponse {
  data: BackendLectureSummary | null;
  ai_generated: boolean;
  cached: boolean;
}

export interface BackendLecturePlanSequenceItem {
  minutes: number;
  phase: string;
  teaching_points: string[];
  activities: string[];
}

export interface BackendLecturePlanDraft {
  lecture_title: string;
  course_context: string;
  topic_context: string;
  learning_objectives: string[];
  prerequisites: string[];
  key_concepts: string[];
  sequence: BackendLecturePlanSequenceItem[];
  teaching_points: string[];
  activities: string[];
  assessment: string[];
  recap: string[];
  homework: string[];
}

export interface BackendLecturePlanDraftResponse {
  plan_id: number;
  course_id: number;
  topic_id: number | null;
  plan_status: 'DRAFT';
  created_at: string;
  draft: BackendLecturePlanDraft;
  duration_minutes: number;
  ai_generated: boolean;
  published: boolean;
}

export interface BackendLecturePlanOutlineFile {
  file_id: number;
  course_id: number;
  material_id: number;
  file_name: string;
  file_size: number;
  uploaded_at?: string;
  mime_type: string;
  material_type: 'COURSE_OUTLINE' | 'LECTURE_SLIDES';
}

export interface BackendComment {
  comment_id: number;
  announcement_id: number;
  user_id: number;
  comment_text: string;
  author_name: string;
  author_email?: string;
  author_role: string;
  created_at?: string;
}

export interface CRBroadcastResponse {
  course_id: number;
  course_code: string;
  notice_type: 'DEADLINE_ALERT' | 'SCHEDULE_UPDATE';
  announcement_id?: number | null;
  queued_targets: number;
  platforms: string[];
  detail: string;
}

export interface BackendPollOption {
  index: number;
  label: string;
  votes: number;
  percentage: number;
}

export interface BackendPoll {
  poll_id: number;
  course_id: number;
  course_code: string;
  course_name: string;
  created_by: number;
  created_by_name: string;
  question: string;
  options: BackendPollOption[];
  status: 'OPEN' | 'CLOSED';
  is_open: boolean;
  total_votes: number;
  my_vote: number | null;
  closes_at: string | null;
  created_at: string | null;
}

export class ApiError extends Error {
  public status: number;
  public details: any;
  /** Seconds the server asked us to wait (HTTP 429 Retry-After), when it sent one. */
  public retryAfter: number | null;

  constructor(message: string, status: number, details?: any, retryAfter: number | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.details = details;
    this.retryAfter = retryAfter;
  }
}

/** True when the server refused the request because of its rate limit. */
export const isRateLimited = (err: unknown): err is ApiError =>
  err instanceof ApiError && err.status === 429;

const parseRetryAfter = (value: string | null): number | null => {
  if (!value) return null;
  const seconds = Number(value);
  if (Number.isFinite(seconds)) return Math.max(1, Math.ceil(seconds));
  const date = Date.parse(value);
  return Number.isNaN(date) ? null : Math.max(1, Math.ceil((date - Date.now()) / 1000));
};

/**
 * Turns FastAPI/Pydantic 422 errors into readable text. Validation rules live in the
 * backend only, so this is how the user learns what to fix.
 *   {loc: ['body','password'], msg: 'String should have at least 8 characters'}
 *     -> 'Password: String should have at least 8 characters'
 *   {loc: ['body'], msg: 'Value error, Passwords do not match'} -> 'Passwords do not match'
 */
const formatValidationErrors = (errors: Array<{ loc?: unknown[]; msg?: string }>): string => {
  const messages = errors.map((error) => {
    const msg = String(error.msg ?? '');
    if (msg.startsWith('Value error, ')) return msg.slice('Value error, '.length);
    const field = [...(error.loc ?? [])]
      .reverse()
      .find((part): part is string => typeof part === 'string' && part !== 'body');
    if (!field) return msg;
    const label = field.replace(/_/g, ' ');
    return `${label.charAt(0).toUpperCase()}${label.slice(1)}: ${msg}`;
  });
  return [...new Set(messages)].join('. ');
};

/*
 * Token storage (security gap: "Safe browser session and credential storage").
 * Tokens are held in memory and mirrored to sessionStorage only, so they are
 * never written to localStorage and disappear when the tab is closed.
 * Stopgap until the backend issues Secure, HttpOnly, SameSite cookies.
 */
const ACCESS_KEY = 'classoverflow_access_token';
const REFRESH_KEY = 'classoverflow_refresh_token';
const LEGACY_LOCAL_KEYS = [
  ACCESS_KEY,
  REFRESH_KEY,
  'classoverflow_users_v6',
  'classoverflow_active_session_v5',
];

const readSession = (key: string): string | null => {
  try {
    return sessionStorage.getItem(key);
  } catch {
    return null;
  }
};

const writeSession = (key: string, value: string | null) => {
  try {
    if (value) sessionStorage.setItem(key, value);
    else sessionStorage.removeItem(key);
  } catch {
    // Storage disabled: the in-memory copy still works for this tab.
  }
};

const DEFAULT_GET_CACHE_TTL_MS = 25_000;

interface CacheEntry {
  data: unknown;
  expiresAt: number;
}

/** Reports the share of an upload that has been sent, from 0 to 1. */
export type UploadProgress = (sent: number) => void;

/** `fetch` cannot report upload progress, so uploads that show it go through XMLHttpRequest. */
const sendWithProgress = (
  url: string,
  method: string,
  headers: Headers,
  body: XMLHttpRequestBodyInit | null,
  onProgress: UploadProgress,
): Promise<Response> => new Promise((resolve, reject) => {
  const xhr = new XMLHttpRequest();
  xhr.open(method, url);
  headers.forEach((value, name) => xhr.setRequestHeader(name, value));
  xhr.responseType = 'text';
  xhr.upload.onprogress = (event) => {
    if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
  };
  xhr.onload = () => {
    const responseHeaders = new Headers();
    // Read only when it matters: browsers log a warning if CORS does not expose it.
    const retryAfter = xhr.status === 429 ? xhr.getResponseHeader('Retry-After') : null;
    if (retryAfter) responseHeaders.set('Retry-After', retryAfter);
    // A Response with one of these statuses may not carry a body.
    const isBodyless = [204, 205, 304].includes(xhr.status);
    resolve(new Response(isBodyless ? null : xhr.responseText, {
      status: xhr.status,
      statusText: xhr.statusText,
      headers: responseHeaders,
    }));
  };
  xhr.onerror = () => reject(new TypeError('Network connection to backend failed'));
  xhr.onabort = () => reject(new TypeError('Upload was cancelled'));
  xhr.send(body);
});

class ApiClient {
  private token: string | null = null;
  private refreshToken: string | null = null;
  private renewal: Promise<boolean> | null = null;
  /** The token replaced by the last renewal; a sign-in or sign-out clears it. */
  private renewedToken: string | null = null;
  private getCache = new Map<string, CacheEntry>();
  private inFlightGets = new Map<string, Promise<unknown>>();
  private logoutPromise: Promise<void> | null = null;

  constructor() {
    // Wipe credentials that older builds left in localStorage.
    try {
      LEGACY_LOCAL_KEYS.forEach((key) => localStorage.removeItem(key));
    } catch {
      // ignore
    }
    this.token = readSession(ACCESS_KEY);
    this.refreshToken = readSession(REFRESH_KEY);
  }

  public invalidateCache(prefix?: string): void {
    if (!prefix) {
      this.getCache.clear();
      return;
    }
    for (const key of this.getCache.keys()) {
      if (key.includes(prefix)) {
        this.getCache.delete(key);
      }
    }
  }

  public setTokens(accessToken: string | null, refreshToken: string | null = null) {
    if (accessToken) {
      this.logoutPromise = null;
    }
    this.token = accessToken;
    writeSession(ACCESS_KEY, accessToken);
    this.getCache.clear();
    this.inFlightGets.clear();
    this.renewedToken = null;

    if (refreshToken) {
      this.refreshToken = refreshToken;
      writeSession(REFRESH_KEY, refreshToken);
    } else if (refreshToken === null && accessToken === null) {
      this.refreshToken = null;
      writeSession(REFRESH_KEY, null);
    }
  }

  public getToken(): string | null {
    return this.token;
  }

  public getRefreshToken(): string | null {
    return this.refreshToken;
  }

  /**
   * Swaps an expired access token for a new one. Requests that fail together share one
   * renewal, because the backend accepts each refresh token only once.
   */
  private renewSession(expiredToken: string): Promise<boolean> {
    // Retry only under the same sign-in, never as whoever signed in since.
    if (this.token !== expiredToken) return Promise.resolve(this.renewedToken === expiredToken);
    if (this.renewal) return this.renewal;
    const refreshToken = this.refreshToken;
    if (!refreshToken) return Promise.resolve(false);
    this.renewal = (async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: refreshToken }),
        });
        if (!response.ok) return false;
        const { data } = await response.json();
        if (this.token !== expiredToken) return false;
        this.setTokens(data.access_token, data.refresh_token);
        this.renewedToken = expiredToken;
        return true;
      } catch {
        return false;
      } finally {
        this.renewal = null;
      }
    })();
    return this.renewal;
  }

  public async request<T>(
    endpoint: string,
    options: RequestInit & { cacheTtlMs?: number; bypassCache?: boolean; onUploadProgress?: UploadProgress } = {}
  ): Promise<T> {
    const { cacheTtlMs, bypassCache, onUploadProgress, ...fetchOptions } = options;
    const method = (fetchOptions.method || 'GET').toUpperCase();
    const isCacheableGet =
      method === 'GET'
      && !bypassCache
      && !endpoint.startsWith('/health')
      && !endpoint.startsWith('/api/v1/auth/');

    const cacheKey = `${this.token || 'anon'}::${endpoint}`;

    if (isCacheableGet) {
      const cached = this.getCache.get(cacheKey);
      if (cached && cached.expiresAt > Date.now()) {
        return cached.data as T;
      }
      const inFlight = this.inFlightGets.get(cacheKey);
      if (inFlight) {
        return inFlight as Promise<T>;
      }
    }

    const canRenew = !endpoint.startsWith('/api/v1/auth/') || endpoint === '/api/v1/auth/me';

    const execute = async (isRetry = false): Promise<T> => {
      const url = `${API_BASE_URL}${endpoint}`;
      const headers = new Headers(fetchOptions.headers || {});

      if (!headers.has('Content-Type') && !(fetchOptions.body instanceof FormData)) {
        headers.set('Content-Type', 'application/json');
      }

      const currentToken = this.getToken();
      if (currentToken && !headers.has('Authorization')) {
        headers.set('Authorization', `Bearer ${currentToken}`);
      }

      try {
        const response = onUploadProgress
          ? await sendWithProgress(url, method, headers, fetchOptions.body as XMLHttpRequestBodyInit, onUploadProgress)
          : await fetch(url, {
            ...fetchOptions,
            headers,
          });

        if (response.status === 401 && currentToken && canRenew && !isRetry) {
          if (await this.renewSession(currentToken)) return execute(true);
        }

        if (response.status === 204) {
          if (method !== 'GET') {
            this.invalidateForMutation(endpoint);
          }
          return {} as T;
        }

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          if (response.status === 429) {
            const retryAfter = parseRetryAfter(response.headers.get('Retry-After'));
            throw new ApiError(
              retryAfter
                ? `Too many attempts. Try again in ${retryAfter}s.`
                : 'Too many attempts. Wait a moment and try again.',
              429,
              data,
              retryAfter
            );
          }
          const detail = Array.isArray(data.detail) ? formatValidationErrors(data.detail) : data.detail;
          const errorMessage =
            detail ||
            (Array.isArray(data.error) ? formatValidationErrors(data.error) : data.error) ||
            response.statusText ||
            'API Request Failed';
          throw new ApiError(errorMessage, response.status, data);
        }

        if (isCacheableGet) {
          const ttl = cacheTtlMs ?? DEFAULT_GET_CACHE_TTL_MS;
          if (ttl > 0) {
            this.getCache.set(cacheKey, { data, expiresAt: Date.now() + ttl });
          }
        } else if (method !== 'GET') {
          this.invalidateForMutation(endpoint);
        }

        return data as T;
      } catch (err: any) {
        if (err instanceof ApiError) {
          throw err;
        }
        throw new ApiError(err.message || 'Network connection to backend failed', 0, err);
      }
    };

    if (isCacheableGet) {
      const promise = execute().finally(() => {
        this.inFlightGets.delete(cacheKey);
      });
      this.inFlightGets.set(cacheKey, promise);
      return promise;
    }

    return execute();
  }

  private invalidateForMutation(endpoint: string): void {
    if (endpoint.includes('/announcements') || endpoint.includes('/comments')) {
      this.invalidateCache('/announcements');
      this.invalidateCache('/comments');
      return;
    }
    if (endpoint.includes('/materials')) {
      this.invalidateCache('/materials');
      return;
    }
    if (endpoint.includes('/attendance') || endpoint.includes('/gradebook') || endpoint.includes('/marks')) {
      this.invalidateCache('/gradebook');
      this.invalidateCache('/marks-distribution');
      return;
    }
    if (endpoint.includes('/assignments') || endpoint.includes('/submissions')) {
      this.invalidateCache('/assignments');
      this.invalidateCache('/submissions');
      this.invalidateCache('/upcoming');
      this.invalidateCache('/gradebook');
      return;
    }
    if (endpoint.includes('/streaming')) {
      this.invalidateCache('/streaming');
      return;
    }
    if (endpoint.includes('/polls')) {
      this.invalidateCache('/polls');
      return;
    }
    if (endpoint.includes('/users')) {
      this.invalidateCache('/api/v1/users');
      return;
    }
    if (endpoint.includes('/courses')) {
      this.invalidateCache('/api/v1/courses');
      this.invalidateCache('/api/v1/assignments/upcoming');
      return;
    }
    this.getCache.clear();
  }

  private async requestBlob(endpoint: string, isRetry = false): Promise<Blob> {
    const headers = new Headers();
    const currentToken = this.getToken();
    if (currentToken) {
      headers.set('Authorization', `Bearer ${currentToken}`);
    }
    const response = await fetch(`${API_BASE_URL}${endpoint}`, { headers });
    if (response.status === 401 && currentToken && !isRetry) {
      if (await this.renewSession(currentToken)) return this.requestBlob(endpoint, true);
    }
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      const detail = data.detail || data.error || response.statusText || 'Unable to download file';
      throw new ApiError(detail, response.status, data);
    }
    return response.blob();
  }

  // --- Health Checks ---
  public async checkHealth(): Promise<{ status: string }> {
    return this.request<{ status: string }>('/health/live');
  }

  // --- Authentication ---
  public async login(payload: { email: string; password: string }): Promise<AuthTokenResponse> {
    const res = await this.request<{ data: AuthTokenResponse }>('/api/v1/auth/login', {
      method: 'POST',
      body: JSON.stringify({
        email: payload.email,
        password: payload.password,
      }),
    });
    this.setTokens(res.data.access_token, res.data.refresh_token);
    return res.data;
  }

  public async register(payload: {
    fullName: string;
    email: string;
    password: string;
    phone?: string;
    role: string;
    username: string;
  }): Promise<BackendUser> {
    const res = await this.request<{ data: BackendUser }>('/api/v1/auth/register', {
      method: 'POST',
      body: JSON.stringify({
        full_name: payload.fullName,
        username: payload.username,
        email: payload.email,
        password: payload.password,
        role: payload.role.toLowerCase(),
        phone: payload.phone || null,
      }),
    });
    return res.data;
  }

  public async sendEmailVerification(email: string): Promise<{ message: string }> {
    const res = await this.request<{ data: { message: string } }>(
      '/api/v1/auth/email-verification/send',
      {
        method: 'POST',
        body: JSON.stringify({ email: email.trim().toLowerCase() }),
      }
    );
    return res.data;
  }

  public async verifyRegistrationEmail(email: string, otp: string): Promise<{ message: string }> {
    const res = await this.request<{ data: { message: string } }>(
      '/api/v1/auth/email-verification/verify',
      {
        method: 'POST',
        body: JSON.stringify({ email: email.trim().toLowerCase(), otp }),
      }
    );
    return res.data;
  }

  public async logout(): Promise<void> {
    if (this.logoutPromise) {
      return this.logoutPromise;
    }

    const accessToken = this.token;
    const refreshToken = this.getRefreshToken();

    // Clear local tokens synchronously so no further authenticated requests can be
    // sent and a subsequent sign-in cannot be overwritten when this completes.
    this.setTokens(null, null);

    if (!refreshToken || !accessToken) {
      return;
    }

    const run = this.request('/api/v1/auth/logout', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${accessToken}`,
      },
      body: JSON.stringify({ refresh_token: refreshToken }),
    })
      .then(() => undefined)
      .catch((e) => {
        console.warn('Backend logout encountered error, clearing tokens locally:', e);
      })
      .finally(() => {
        if (this.logoutPromise === run) {
          this.logoutPromise = null;
        }
      });

    this.logoutPromise = run;
    return run;
  }

  public async getProfile(): Promise<BackendUser> {
    const res = await this.request<{ data: BackendUser }>('/api/v1/auth/me');
    return res.data;
  }

  public async verifyResetEmail(email: string): Promise<{ message: string }> {
    const res = await this.request<{ data: { message: string } }>(
      '/api/v1/auth/forgot-password/verify',
      {
        method: 'POST',
        body: JSON.stringify({ email: email.trim().toLowerCase() }),
      }
    );
    return res.data;
  }

  public async resetPassword(payload: {
    email: string;
    otp: string;
    new_password: string;
    confirm_password: string;
  }): Promise<{ email: string; message: string }> {
    const res = await this.request<{ data: { email: string; message: string } }>(
      '/api/v1/auth/forgot-password/reset',
      {
        method: 'POST',
        body: JSON.stringify({
          email: payload.email.trim().toLowerCase(),
          otp: payload.otp,
          new_password: payload.new_password,
          confirm_password: payload.confirm_password,
        }),
      }
    );
    return res.data;
  }

  public async updateProfile(payload: Partial<BackendUser>): Promise<BackendUser> {
    const res = await this.request<{ data: BackendUser }>('/api/v1/users/me', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async listUsers(role?: string, search?: string, offset = 0, limit = 100): Promise<BackendUser[]> {
    const res = await this.listUsersPage({ role, search, offset, limit });
    return res.data;
  }

  public async listUsersPage(options: {
    role?: string;
    search?: string;
    limit?: number;
    offset?: number;
    bypassCache?: boolean;
  } = {}): Promise<PaginatedResult<BackendUser>> {
    const params = new URLSearchParams();
    if (options.role) params.set('role', options.role);
    if (options.search?.trim()) params.set('search', options.search.trim());
    params.set('limit', String(options.limit ?? 20));
    params.set('offset', String(options.offset ?? 0));
    const query = params.toString() ? `?${params.toString()}` : '';
    const res = await this.request<{ data: BackendUser[]; meta?: PaginationMeta }>(
      `/api/v1/users${query}`,
      { bypassCache: options.bypassCache }
    );
    const limit = options.limit ?? 20;
    const offset = options.offset ?? 0;
    return {
      data: res.data,
      meta: res.meta ?? {
        limit,
        offset,
        has_more: res.data.length >= limit,
        total: offset + res.data.length,
        pending_count: res.data.filter((u) => !u.is_verified).length,
      },
    };
  }

  public async listAllAdminUsers(): Promise<BackendUser[]> {
    const users: BackendUser[] = [];
    for (let offset = 0; ; offset += 100) {
      const page = await this.listUsers(undefined, undefined, offset);
      users.push(...page);
      if (page.length < 100) return users;
    }
  }

  public async updateAdminUser(
    userId: number,
    payload: { is_verified: boolean }
  ): Promise<BackendUser> {
    const res = await this.request<{ data: BackendUser }>(`/api/v1/users/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async deleteAdminUser(userId: number): Promise<void> {
    await this.request(`/api/v1/users/${userId}`, { method: 'DELETE' });
  }

  // --- Admin Audit Logs ---
  public async listAuditLogsPage(options: {
    actionType?: string;
    targetTable?: string;
    search?: string;
    dateFrom?: string;
    dateTo?: string;
    includeSubmissionHistory?: boolean;
    limit?: number;
    offset?: number;
    bypassCache?: boolean;
  } = {}): Promise<PaginatedResult<BackendAuditLog>> {
    const params = new URLSearchParams();
    if (options.actionType) params.set('action_type', options.actionType);
    if (options.targetTable) params.set('target_table', options.targetTable);
    if (options.search?.trim()) params.set('search', options.search.trim());
    if (options.dateFrom) params.set('date_from', options.dateFrom);
    if (options.dateTo) params.set('date_to', options.dateTo);
    if (options.includeSubmissionHistory) params.set('include_submission_history', 'true');
    const limit = options.limit ?? 25;
    const offset = options.offset ?? 0;
    params.set('limit', String(limit));
    params.set('offset', String(offset));
    const res = await this.request<{ data: BackendAuditLog[]; meta?: PaginationMeta }>(
      `/api/v1/admin/audit-logs?${params.toString()}`,
      { bypassCache: options.bypassCache }
    );
    return {
      data: res.data,
      meta: res.meta ?? {
        limit,
        offset,
        has_more: res.data.length >= limit,
        total: offset + res.data.length,
      },
    };
  }

  // --- Courses ---
  public async listCourses(bypassCache = false): Promise<BackendCourse[]> {
    const res = await this.request<{ data: BackendCourse[] }>('/api/v1/courses', { bypassCache });
    return res.data;
  }

  public async getCourse(courseId: number): Promise<BackendCourse> {
    const res = await this.request<{ data: BackendCourse }>(`/api/v1/courses/${courseId}`);
    return res.data;
  }

  public async generateCourseClassCode(courseId: number): Promise<{ class_code: string }> {
    const res = await this.request<{ data: { class_code: string } }>(
      `/api/v1/courses/${courseId}/class-code`,
      { method: 'POST' }
    );
    return res.data;
  }

  public async createCourse(payload: {
    course_name: string;
    course_code: string;
    description: string;
    syllabus: string;
    teacher_id?: number;
  }): Promise<BackendCourse> {
    const res = await this.request<{ data: BackendCourse }>('/api/v1/courses', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async updateCourse(courseId: number, payload: Partial<BackendCourse>): Promise<BackendCourse> {
    const res = await this.request<{ data: BackendCourse }>(`/api/v1/courses/${courseId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async deleteCourse(courseId: number): Promise<void> {
    await this.request(`/api/v1/courses/${courseId}`, {
      method: 'DELETE',
    });
  }

  public async archiveCourse(courseId: number): Promise<BackendCourse> {
    const res = await this.request<{ data: BackendCourse }>(`/api/v1/courses/${courseId}/archive`, {
      method: 'POST',
    });
    return res.data;
  }

  public async unarchiveCourse(courseId: number): Promise<BackendCourse> {
    const res = await this.request<{ data: BackendCourse }>(`/api/v1/courses/${courseId}/unarchive`, {
      method: 'POST',
    });
    return res.data;
  }

  public async hideCourse(courseId: number): Promise<BackendCourse> {
    const res = await this.request<{ data: BackendCourse }>(`/api/v1/courses/${courseId}/hide`, {
      method: 'POST',
    });
    return res.data;
  }

  public async unhideCourse(courseId: number): Promise<BackendCourse> {
    const res = await this.request<{ data: BackendCourse }>(`/api/v1/courses/${courseId}/unhide`, {
      method: 'POST',
    });
    return res.data;
  }

  public async leaveCourse(courseId: number): Promise<void> {
    await this.request(`/api/v1/courses/${courseId}/membership`, {
      method: 'DELETE',
    });
  }

  public async listCourseUpcoming(courseId: number): Promise<BackendAssignment[]> {
    const res = await this.request<{ data: BackendAssignment[] }>(
      `/api/v1/courses/${courseId}/upcoming`
    );
    return res.data;
  }

  public async listCourseAssignments(courseId: number, bypassCache = false): Promise<BackendAssignment[]> {
    const res = await this.request<{ data: BackendAssignment[] }>(
      `/api/v1/courses/${courseId}/assignments`,
      { bypassCache }
    );
    return res.data;
  }

  public async listCourseMaterials(courseId: number, bypassCache = false): Promise<BackendMaterial[]> {
    const res = await this.request<{ data: BackendMaterial[] }>(
      `/api/v1/courses/${courseId}/materials`,
      { bypassCache }
    );
    return res.data;
  }

  public async createMaterial(
    courseId: number,
    payload: {
      title: string;
      description?: string | null;
      topic_id?: number | null;
      material_type: BackendMaterialType;
      external_url?: string | null;
    }
  ): Promise<BackendMaterial> {
    const res = await this.request<{ data: BackendMaterial }>(
      `/api/v1/courses/${courseId}/materials`,
      { method: 'POST', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async updateMaterial(
    materialId: number,
    payload: {
      title?: string;
      description?: string | null;
      topic_id?: number | null;
      material_type?: BackendMaterialType;
      external_url?: string | null;
    }
  ): Promise<BackendMaterial> {
    const res = await this.request<{ data: BackendMaterial }>(
      `/api/v1/materials/${materialId}`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async publishMaterial(materialId: number): Promise<BackendMaterial> {
    const res = await this.request<{ data: BackendMaterial }>(
      `/api/v1/materials/${materialId}/publish`,
      { method: 'POST' }
    );
    return res.data;
  }

  public async discardMaterial(materialId: number): Promise<void> {
    await this.request(`/api/v1/materials/${materialId}`, { method: 'DELETE' });
  }

  public async uploadMaterialFiles(
    materialId: number,
    files: File[],
    onUploadProgress?: UploadProgress
  ): Promise<BackendMaterialFile[]> {
    const form = new FormData();
    files.forEach((file) => form.append('files', file));
    const res = await this.request<{ data: BackendMaterialFile[] }>(
      `/api/v1/materials/${materialId}/files`,
      { method: 'POST', body: form, onUploadProgress }
    );
    return res.data;
  }

  public async deleteMaterialFile(materialId: number, fileId: number): Promise<void> {
    await this.request(`/api/v1/materials/${materialId}/files/${fileId}`, {
      method: 'DELETE',
    });
  }

  public async getMaterialFileUrl(
    materialId: number,
    fileId: number,
    download = false,
  ): Promise<BackendSignedFileUrl> {
    const query = download ? '?download=true' : '';
    const res = await this.request<{ data: BackendSignedFileUrl }>(
      `/api/v1/materials/${materialId}/files/${fileId}/url${query}`,
      { bypassCache: true }
    );
    return res.data;
  }

  public async downloadMaterialFile(materialId: number, fileId: number): Promise<Blob> {
    return this.requestBlob(`/api/v1/materials/${materialId}/files/${fileId}/download`);
  }

  public async getLectureSummary(
    materialId: number,
    fileId: number,
  ): Promise<BackendLectureSummaryResponse> {
    return this.request<BackendLectureSummaryResponse>(
      `/api/v1/materials/${materialId}/files/${fileId}/summary`
    );
  }

  public async generateLectureSummary(
    materialId: number,
    fileId: number,
  ): Promise<BackendLectureSummaryResponse> {
    return this.request<BackendLectureSummaryResponse>(
      `/api/v1/materials/${materialId}/files/${fileId}/summary`,
      { method: 'POST' }
    );
  }

  public async listLecturePlanOutlineFiles(
    courseId: number,
  ): Promise<BackendLecturePlanOutlineFile[]> {
    const res = await this.request<{ data: BackendLecturePlanOutlineFile[] }>(
      `/api/v1/courses/${courseId}/lecture-plan-drafts/outline-files`,
      { bypassCache: true }
    );
    return res.data;
  }

  public async generateLecturePlanDraft(
    courseId: number,
    payload: {
      topic_id?: number | null;
      topic_name?: string | null;
      duration_minutes: number;
      instructions?: string;
      outline_file_id?: number | null;
    },
  ): Promise<{ data: BackendLecturePlanDraft; ai_generated: boolean; published: boolean; duration_minutes: number }> {
    return this.request(
      `/api/v1/courses/${courseId}/lecture-plan-drafts/generate`,
      { method: 'POST', body: JSON.stringify(payload) }
    );
  }

  public async saveLecturePlanDraft(
    courseId: number,
    payload: {
      topic_id?: number | null;
      duration_minutes: number;
      instructions?: string;
      draft: BackendLecturePlanDraft;
    },
  ): Promise<BackendLecturePlanDraftResponse> {
    const res = await this.request<{ data: BackendLecturePlanDraftResponse }>(
      `/api/v1/courses/${courseId}/lecture-plan-drafts`,
      { method: 'POST', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async listLecturePlanDrafts(
    courseId: number,
  ): Promise<BackendLecturePlanDraftResponse[]> {
    const res = await this.request<{ data: BackendLecturePlanDraftResponse[] }>(
      `/api/v1/courses/${courseId}/lecture-plan-drafts`,
      { bypassCache: true }
    );
    return res.data;
  }

  public async updateLecturePlanDraft(
    courseId: number,
    planId: number,
    draft: BackendLecturePlanDraft,
  ): Promise<BackendLecturePlanDraftResponse> {
    const res = await this.request<{ data: BackendLecturePlanDraftResponse }>(
      `/api/v1/courses/${courseId}/lecture-plan-drafts/${planId}`,
      { method: 'PATCH', body: JSON.stringify({ draft }) }
    );
    return res.data;
  }

  public async regenerateLecturePlanSection(
    courseId: number,
    planId: number,
    section: string,
  ): Promise<BackendLecturePlanDraftResponse> {
    const res = await this.request<{ data: BackendLecturePlanDraftResponse }>(
      `/api/v1/courses/${courseId}/lecture-plan-drafts/${planId}/regenerate`,
      { method: 'POST', body: JSON.stringify({ section }) }
    );
    return res.data;
  }

  public async listCourseAssignmentsPage(
    courseId: number,
    options: { limit?: number; offset?: number; bypassCache?: boolean } = {}
  ): Promise<PaginatedResult<BackendAssignment>> {
    const params = new URLSearchParams();
    if (options.limit !== undefined) params.set('limit', String(options.limit));
    if (options.offset) params.set('offset', String(options.offset));
    const query = params.toString() ? `?${params.toString()}` : '';
    const res = await this.request<{ data: BackendAssignment[]; meta?: PaginationMeta }>(
      `/api/v1/courses/${courseId}/assignments${query}`,
      { bypassCache: options.bypassCache }
    );
    return {
      data: res.data,
      meta: res.meta ?? { limit: options.limit ?? null, offset: options.offset ?? 0, has_more: false },
    };
  }

  public async listMyUpcomingAssignments(options: {
    limit?: number;
    offset?: number;
    bypassCache?: boolean;
  } = {}): Promise<PaginatedResult<UpcomingTodoAssignment>> {
    const params = new URLSearchParams();
    params.set('limit', String(options.limit ?? 30));
    params.set('offset', String(options.offset ?? 0));
    const res = await this.request<{ data: UpcomingTodoAssignment[]; meta?: PaginationMeta }>(
      `/api/v1/assignments/upcoming?${params.toString()}`,
      { bypassCache: options.bypassCache }
    );
    return {
      data: res.data,
      meta: res.meta ?? { limit: options.limit ?? 30, offset: options.offset ?? 0, has_more: false },
    };
  }

  public async getCalendarWeek(
    weekStart: string,
    timezone: string,
    options: { bypassCache?: boolean; signal?: AbortSignal } = {}
  ): Promise<CalendarWeek> {
    const params = new URLSearchParams({ week_start: weekStart, timezone });
    const response = await this.request<{ data: CalendarWeek }>(
      `/api/v1/calendar/week?${params.toString()}`,
      { ...options, cacheTtlMs: 0 }
    );
    return response.data;
  }

  public async createCalendarNote(payload: {
    note_date: string;
    title: string;
    body: string;
  }): Promise<CalendarNote> {
    const response = await this.request<{ data: CalendarNote }>(
      '/api/v1/calendar/notes',
      { method: 'POST', body: JSON.stringify(payload) }
    );
    return response.data;
  }

  public async updateCalendarNote(
    noteId: number,
    payload: Partial<Pick<CalendarNote, 'note_date' | 'title' | 'body'>>
  ): Promise<CalendarNote> {
    const response = await this.request<{ data: CalendarNote }>(
      `/api/v1/calendar/notes/${noteId}`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    );
    return response.data;
  }

  public async deleteCalendarNote(noteId: number): Promise<void> {
    await this.request<void>(`/api/v1/calendar/notes/${noteId}`, { method: 'DELETE' });
  }

  public async createAssignment(
    courseId: number,
    payload: {
      title: string;
      description?: string | null;
      deadline: string | null;
      total_marks: number;
      status?: 'DRAFT' | 'PUBLISHED';
      student_ids?: number[] | null;
    }
  ): Promise<BackendAssignment> {
    const res = await this.request<{ data: BackendAssignment }>(
      `/api/v1/courses/${courseId}/assignments`,
      { method: 'POST', body: JSON.stringify({ ...payload, course_id: courseId }) }
    );
    return res.data;
  }

  public async updateAssignment(
    assignmentId: number,
    payload: {
      title?: string;
      description?: string | null;
      deadline?: string | null;
      total_marks?: number;
      status?: 'DRAFT' | 'PUBLISHED' | 'CLOSED' | 'ARCHIVED';
      student_ids?: number[] | null;
    }
  ): Promise<BackendAssignment> {
    const res = await this.request<{ data: BackendAssignment }>(
      `/api/v1/assignments/${assignmentId}`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async saveAssignmentWeights(
    courseId: number,
    items: Array<{ assignment_id: number; weight: number }>
  ): Promise<void> {
    await this.request(
      `/api/v1/courses/${courseId}/assignment-weights`,
      { method: 'PUT', body: JSON.stringify({ items }) }
    );
  }

  /** null means every student, or every category plus the total. */
  public async sendResultEmails(
    courseId: number,
    payload: { student_ids: number[] | null; assessment_names: string[] | null }
  ): Promise<{ sent: number; skipped: number }> {
    const res = await this.request<{ data: { sent: number; skipped: number } }>(
      `/api/v1/courses/${courseId}/result-emails`,
      { method: 'POST', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async deleteAssignment(assignmentId: number): Promise<void> {
    await this.request<void>(`/api/v1/assignments/${assignmentId}`, { method: 'DELETE' });
  }

  public async uploadAssignmentSubmission(
    assignmentId: number,
    files: File[],
    onUploadProgress?: UploadProgress
  ): Promise<Record<string, unknown>> {
    const form = new FormData();
    files.forEach((file) => form.append('files', file));
    const res = await this.request<{ data: Record<string, unknown> }>(
      `/api/v1/assignments/${assignmentId}/submissions`,
      { method: 'POST', body: form, onUploadProgress }
    );
    return res.data;
  }

  public async uploadAssignmentAttachments(
    assignmentId: number,
    files: File[],
    onUploadProgress?: UploadProgress
  ): Promise<BackendAssignmentFile[]> {
    const form = new FormData();
    files.forEach((file) => form.append('files', file));
    const res = await this.request<{ data: BackendAssignmentFile[] }>(
      `/api/v1/assignments/${assignmentId}/attachments`,
      { method: 'POST', body: form, onUploadProgress }
    );
    return res.data;
  }

  public async downloadAssignmentAttachment(assignmentId: number, fileId: number): Promise<Blob> {
    return this.requestBlob(`/api/v1/assignments/${assignmentId}/attachments/${fileId}`);
  }

  public async updateSubmission(
    submissionId: number,
    payload: {
      action?: 'submit' | 'unsubmit';
      marks_obtained?: number;
      feedback?: string;
      legacy_override?: boolean;
      legacy_override_reason?: string;
    }
  ): Promise<BackendSubmission> {
    const res = await this.request<{ data: BackendSubmission }>(
      `/api/v1/submissions/${submissionId}`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async listAssignmentSubmissions(assignmentId: number): Promise<BackendSubmission[]> {
    const res = await this.request<{ data: BackendSubmission[] }>(
      `/api/v1/assignments/${assignmentId}/submissions`
    );
    return res.data;
  }

  public async getSubmissionHistory(submissionId: number): Promise<BackendSubmissionHistoryEvent[]> {
    const res = await this.request<{ data: BackendSubmissionHistoryEvent[] }>(
      `/api/v1/submissions/${submissionId}/history`,
      { bypassCache: true },
    );
    return res.data;
  }

  public async getSubmissionHistoryFileUrl(
    submissionId: number,
    version: number,
    fileIndex: number,
    download = false,
  ): Promise<BackendSignedFileUrl> {
    const query = download ? '?download=true' : '';
    const res = await this.request<{ data: BackendSignedFileUrl }>(
      `/api/v1/submissions/${submissionId}/history/${version}/files/${fileIndex}${query}`,
      { bypassCache: true },
    );
    return res.data;
  }

  public async downloadSubmission(submissionId: number): Promise<Blob> {
    return this.requestBlob(`/api/v1/submissions/${submissionId}/file`);
  }

  public async downloadSubmissionFile(submissionId: number, fileId: number): Promise<Blob> {
    return this.requestBlob(`/api/v1/submissions/${submissionId}/files/${fileId}`);
  }

  public async deleteSubmissionFile(submissionId: number, fileId: number): Promise<void> {
    await this.request(`/api/v1/submissions/${submissionId}/files/${fileId}`, {
      method: 'DELETE',
    });
  }

  public async joinCourse(classCode: string): Promise<{ course_id: number; role: string }> {
    const res = await this.request<{ data: { course_id: number; role: string } }>('/api/v1/courses/join', {
      method: 'POST',
      body: JSON.stringify({ class_code: classCode }),
    });
    return res.data;
  }

  public async listCourseMembers(courseId: number, bypassCache = false): Promise<BackendCourseMember[]> {
    const res = await this.request<{ data: BackendCourseMember[] }>(
      `/api/v1/courses/${courseId}/members`,
      { bypassCache }
    );
    return res.data;
  }

  public async setCourseRepresentative(courseId: number, studentId: number | null): Promise<{
    course_id: number; student_id: number; full_name: string; email: string; assigned_at?: string;
  } | null> {
    const res = await this.request<{ data: {
      course_id: number; student_id: number; full_name: string; email: string; assigned_at?: string;
    } | null }>(`/api/v1/courses/${courseId}/representative`, {
      method: 'PUT',
      body: JSON.stringify({ student_id: studentId }),
    });
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('classoverflow:course-representative-updated'));
    }
    return res.data;
  }

  public async getGradebook(courseId: number, bypassCache = false): Promise<BackendGradebook> {
    const res = await this.request<{ data: BackendGradebook }>(
      `/api/v1/courses/${courseId}/gradebook`,
      { bypassCache }
    );
    return res.data;
  }

  public async saveAttendance(
    courseId: number,
    payload: {
      session_date: string;
      records: Array<{ student_id: number; status: 'PRESENT' | 'ABSENT' }>;
    }
  ): Promise<{ session_id: number }> {
    const res = await this.request<{ data: { session_id: number } }>(
      `/api/v1/courses/${courseId}/attendance`,
      { method: 'PUT', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async saveGradebook(
    courseId: number,
    payload: {
      session_date?: string;
      attendance?: Array<{ student_id: number; status: 'PRESENT' | 'ABSENT' }>;
      marks: Array<{
        mark_id?: number;
        student_id: number;
        assessment_name: string;
        marks_obtained: number;
        total_marks: number;
      }>;
      delete_mark_ids: number[];
    }
  ): Promise<{ attendance: { session_id: number } | null; marks_saved: number; marks_deleted: number }> {
    const res = await this.request<{
      data: { attendance: { session_id: number } | null; marks_saved: number; marks_deleted: number };
    }>(`/api/v1/courses/${courseId}/gradebook`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async createMark(
    courseId: number,
    payload: { student_id: number; assessment_name: string; marks_obtained: number; total_marks: number }
  ): Promise<{ mark: BackendMark }> {
    const res = await this.request<{ data: { mark: BackendMark } }>(
      `/api/v1/courses/${courseId}/marks`,
      { method: 'POST', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async updateMark(
    courseId: number,
    markId: number,
    payload: { marks_obtained: number; total_marks: number }
  ): Promise<{ mark: BackendMark }> {
    const res = await this.request<{ data: { mark: BackendMark } }>(
      `/api/v1/courses/${courseId}/marks/${markId}`,
      { method: 'PATCH', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async deleteMark(courseId: number, markId: number): Promise<{ deleted: boolean }> {
    const res = await this.request<{ data: { deleted: boolean } }>(
      `/api/v1/courses/${courseId}/marks/${markId}`,
      { method: 'DELETE' }
    );
    return res.data;
  }

  public async getMarksDistribution(
    courseId: number
  ): Promise<Array<{ name: string; total_marks: number }>> {
    const res = await this.request<{ data: Array<{ name: string; total_marks: number }> }>(
      `/api/v1/courses/${courseId}/marks-distribution`
    );
    return res.data;
  }

  public async saveMarksDistribution(
    courseId: number,
    items: Array<{ name: string; total_marks: number }>
  ): Promise<Array<{ name: string; total_marks: number }>> {
    const res = await this.request<{ data: Array<{ name: string; total_marks: number }> }>(
      `/api/v1/courses/${courseId}/marks-distribution`,
      {
        method: 'PUT',
        body: JSON.stringify({ items }),
      }
    );
    return res.data;
  }

  public async getQuizCtPolicy(courseId: number): Promise<QuizCtPolicy> {
    const res = await this.request<{ data: { policy: QuizCtPolicy } }>(
      `/api/v1/courses/${courseId}/quiz-ct-policy`,
      { bypassCache: true }
    );
    return res.data.policy;
  }

  public async saveQuizCtPolicy(
    courseId: number,
    policy: QuizCtPolicy
  ): Promise<QuizCtPolicy> {
    const res = await this.request<{ data: { policy: QuizCtPolicy } }>(
      `/api/v1/courses/${courseId}/quiz-ct-policy`,
      { method: 'PUT', body: JSON.stringify({ policy }) }
    );
    return res.data.policy;
  }


  // --- Announcements ---
  public async listAnnouncements(courseId: number): Promise<BackendAnnouncement[]> {
    const res = await this.request<{ data: BackendAnnouncement[] }>(`/api/v1/courses/${courseId}/announcements`);
    return res.data;
  }

  public async listAnnouncementsPage(
    courseId: number,
    options: { limit?: number; offset?: number; includeComments?: boolean; bypassCache?: boolean } = {}
  ): Promise<PaginatedResult<BackendAnnouncement>> {
    const params = new URLSearchParams();
    if (options.limit !== undefined) params.set('limit', String(options.limit));
    if (options.offset) params.set('offset', String(options.offset));
    if (options.includeComments) params.set('include_comments', 'true');
    const query = params.toString() ? `?${params.toString()}` : '';
    const res = await this.request<{ data: BackendAnnouncement[]; meta?: PaginationMeta }>(
      `/api/v1/courses/${courseId}/announcements${query}`,
      { bypassCache: options.bypassCache }
    );
    return {
      data: res.data,
      meta: res.meta ?? { limit: options.limit ?? null, offset: options.offset ?? 0, has_more: false },
    };
  }

  public async createAnnouncement(
    courseId: number,
    payload: { title?: string | null; content: string }
  ): Promise<BackendAnnouncement> {
    const res = await this.request<{ data: BackendAnnouncement }>(`/api/v1/courses/${courseId}/announcements`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async updateAnnouncement(
    announcementId: number,
    payload: { title?: string | null; content?: string }
  ): Promise<BackendAnnouncement> {
    const res = await this.request<{ data: BackendAnnouncement }>(`/api/v1/announcements/${announcementId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async deleteAnnouncement(announcementId: number): Promise<void> {
    await this.request(`/api/v1/announcements/${announcementId}`, {
      method: 'DELETE',
    });
  }

  public async uploadAnnouncementAttachments(
    announcementId: number,
    files: File[],
    onUploadProgress?: UploadProgress
  ): Promise<BackendAnnouncementAttachment[]> {
    const form = new FormData();
    files.forEach((file) => form.append('files', file));
    const res = await this.request<{ data: BackendAnnouncementAttachment[] }>(
      `/api/v1/announcements/${announcementId}/attachments`,
      { method: 'POST', body: form, onUploadProgress }
    );
    return res.data;
  }

  public async deleteAnnouncementAttachment(announcementId: number, fileId: number): Promise<void> {
    await this.request(`/api/v1/announcements/${announcementId}/attachments/${fileId}`, {
      method: 'DELETE',
    });
  }

  public async getAnnouncementAttachmentUrl(
    announcementId: number,
    fileId: number,
    download = false
  ): Promise<BackendSignedFileUrl> {
    const params = new URLSearchParams();
    if (download) params.set('download', 'true');
    const query = params.toString() ? `?${params.toString()}` : '';
    const res = await this.request<{ data: BackendSignedFileUrl }>(
      `/api/v1/announcements/${announcementId}/attachments/${fileId}/url${query}`
    );
    return res.data;
  }

  // --- Comments ---
  public async listComments(announcementId: number): Promise<BackendComment[]> {
    const res = await this.request<{ data: BackendComment[] }>(`/api/v1/announcements/${announcementId}/comments`);
    return res.data;
  }

  public async createComment(announcementId: number, commentText: string): Promise<BackendComment> {
    const res = await this.request<{ data: BackendComment }>(`/api/v1/announcements/${announcementId}/comments`, {
      method: 'POST',
      body: JSON.stringify({ comment_text: commentText }),
    });
    return res.data;
  }

  public async updateComment(
    announcementId: number,
    commentId: number,
    commentText: string
  ): Promise<BackendComment> {
    const res = await this.request<{ data: BackendComment }>(
      `/api/v1/announcements/${announcementId}/comments/${commentId}`,
      {
        method: 'PATCH',
        body: JSON.stringify({ comment_text: commentText }),
      }
    );
    return res.data;
  }

  public async deleteComment(announcementId: number, commentId: number): Promise<void> {
    await this.request(`/api/v1/announcements/${announcementId}/comments/${commentId}`, {
      method: 'DELETE',
    });
  }

  // --- External Streaming ---
  public async listStreamingPlatforms(): Promise<StreamingPlatformStatus[]> {
    const res = await this.request<{ data: StreamingPlatformStatus[] }>('/api/v1/streaming/platforms');
    return res.data;
  }

  public async upsertStreamingPlatform(
    platformName: string,
    payload: { destination_id?: string; is_enabled: boolean }
  ): Promise<StreamingPlatformStatus> {
    const res = await this.request<{ data: StreamingPlatformStatus }>(`/api/v1/streaming/platforms/${platformName}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async deleteStreamingPlatform(platformName: string): Promise<void> {
    await this.request(`/api/v1/streaming/platforms/${platformName}`, {
      method: 'DELETE',
    });
  }

  public async testStreamingPlatform(platformName: string): Promise<{ platform_name: string; delivered: boolean; detail: string }> {
    const res = await this.request<{ data: { platform_name: string; delivered: boolean; detail: string } }>(
      `/api/v1/streaming/platforms/${platformName}/test`,
      { method: 'POST' }
    );
    return res.data;
  }

  public async getDiscordInviteUrl(): Promise<string> {
    const res = await this.request<{ data: { invite_url: string } }>('/api/v1/streaming/platforms/DISCORD/invite');
    return res.data.invite_url;
  }

  public async createDiscordLink(target: { user_id: string } | { channel: string }): Promise<DiscordLinkResponse> {
    const res = await this.request<{ data: DiscordLinkResponse }>('/api/v1/streaming/platforms/DISCORD/link', {
      method: 'POST',
      body: JSON.stringify(target),
    });
    return res.data;
  }

  public async verifyDiscordLink(verificationToken: string, code: string): Promise<StreamingPlatformStatus> {
    const res = await this.request<{ data: StreamingPlatformStatus }>('/api/v1/streaming/platforms/DISCORD/verify', {
      method: 'POST',
      body: JSON.stringify({ verification_token: verificationToken, code }),
    });
    return res.data;
  }

  public async createTelegramLink(): Promise<TelegramLinkResponse> {
    const res = await this.request<{ data: TelegramLinkResponse }>('/api/v1/streaming/platforms/TELEGRAM/link', {
      method: 'POST',
    });
    return res.data;
  }

  public async verifyTelegramLink(verificationToken: string): Promise<StreamingPlatformStatus> {
    const res = await this.request<{ data: StreamingPlatformStatus }>('/api/v1/streaming/platforms/TELEGRAM/verify', {
      method: 'POST',
      body: JSON.stringify({ verification_token: verificationToken }),
    });
    return res.data;
  }

  public async createWhatsAppLink(): Promise<WhatsAppLinkResponse> {
    const res = await this.request<{ data: WhatsAppLinkResponse }>('/api/v1/streaming/platforms/WHATSAPP/link', {
      method: 'POST',
    });
    return res.data;
  }

  public async verifyWhatsAppLink(verificationToken: string): Promise<StreamingPlatformStatus> {
    const res = await this.request<{ data: StreamingPlatformStatus }>('/api/v1/streaming/platforms/WHATSAPP/verify', {
      method: 'POST',
      body: JSON.stringify({ verification_token: verificationToken }),
    });
    return res.data;
  }

  public async listCourseStreamingPreferences(courseId: number): Promise<CourseStreamingPreference[]> {
    const res = await this.request<{ data: CourseStreamingPreference[] }>(`/api/v1/courses/${courseId}/streaming-preferences`);
    return res.data;
  }

  public async updateCourseStreamingPreference(
    courseId: number,
    payload: { platform_name: string; is_enabled: boolean }
  ): Promise<CourseStreamingPreference> {
    const res = await this.request<{ data: CourseStreamingPreference }>(`/api/v1/courses/${courseId}/streaming-preferences`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  private notifyAnnouncementsUpdated(courseId: number): void {
    if (typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent('classoverflow:announcements-updated', { detail: { courseId } })
      );
    }
  }

  public async broadcastCRNotice(
    courseId: number,
    payload: {
      title: string;
      message: string;
      notice_type: 'DEADLINE_ALERT' | 'SCHEDULE_UPDATE';
    }
  ): Promise<CRBroadcastResponse> {
    const res = await this.request<{ data: CRBroadcastResponse }>(
      `/api/v1/courses/${courseId}/cr-broadcast`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    );
    this.notifyAnnouncementsUpdated(courseId);
    return res.data;
  }

  // --- CR Polls ---
  private notifyPollsUpdated(): void {
    if (typeof window !== 'undefined') {
      window.dispatchEvent(new CustomEvent('classoverflow:polls-updated'));
    }
  }

  public async createCoursePoll(
    courseId: number,
    payload: {
      question: string;
      options: string[];
      closes_at?: string | null;
    }
  ): Promise<BackendPoll> {
    const res = await this.request<{ data: BackendPoll }>(`/api/v1/courses/${courseId}/polls`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    this.notifyPollsUpdated();
    return res.data;
  }

  public async listCoursePolls(courseId: number, bypassCache = false): Promise<BackendPoll[]> {
    const res = await this.request<{ data: BackendPoll[] }>(
      `/api/v1/courses/${courseId}/polls`,
      { bypassCache }
    );
    return res.data;
  }

  public async listMyPolls(bypassCache = false): Promise<BackendPoll[]> {
    const res = await this.request<{ data: BackendPoll[] }>(
      '/api/v1/polls/my',
      { bypassCache }
    );
    return res.data;
  }

  public async votePoll(pollId: number, optionIndex: number): Promise<BackendPoll> {
    const res = await this.request<{ data: BackendPoll }>(`/api/v1/polls/${pollId}/vote`, {
      method: 'POST',
      body: JSON.stringify({ option_index: optionIndex }),
    });
    this.notifyPollsUpdated();
    return res.data;
  }

  public async closePoll(pollId: number): Promise<BackendPoll> {
    const res = await this.request<{ data: BackendPoll }>(`/api/v1/polls/${pollId}/close`, {
      method: 'POST',
    });
    this.notifyPollsUpdated();
    return res.data;
  }

  public async sendPollResultsEmail(
    pollId: number,
    payload: { message?: string }
  ): Promise<void> {
    await this.request<{ data: { sent: boolean } }>(`/api/v1/polls/${pollId}/send-results`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  // --- MCQ Quizzes ---
  public async listCourseQuizzes(courseId: number): Promise<BackendQuiz[]> {
    const res = await this.request<{ data: BackendQuiz[] }>(
      `/api/v1/courses/${courseId}/quizzes`,
      { bypassCache: true }
    );
    return res.data;
  }

  public async createQuiz(
    courseId: number,
    payload: {
      title: string;
      topic_id?: number | null;
      question_count: number;
      total_marks: number;
      duration_minutes: number;
      start_time?: string | null;
      end_time?: string | null;
    }
  ): Promise<BackendQuiz> {
    const res = await this.request<{ data: BackendQuiz }>(`/api/v1/courses/${courseId}/quizzes`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async getQuiz(quizId: number): Promise<BackendQuiz> {
    const res = await this.request<{ data: BackendQuiz }>(`/api/v1/quizzes/${quizId}`);
    return res.data;
  }

  public async deleteDraftQuiz(quizId: number): Promise<{ quiz_id: number; deleted: boolean }> {
    const res = await this.request<{ data: { quiz_id: number; deleted: boolean } }>(
      `/api/v1/quizzes/${quizId}`,
      { method: 'DELETE' }
    );
    return res.data;
  }

  public async listQuizGenerations(quizId: number): Promise<BackendQuizGeneration[]> {
    const res = await this.request<{ data: BackendQuizGeneration[] }>(
      `/api/v1/quizzes/${quizId}/generations`
    );
    return res.data;
  }

  public async getQuizGeneration(quizId: number, generationId: number): Promise<BackendQuizGeneration> {
    const res = await this.request<{ data: BackendQuizGeneration }>(
      `/api/v1/quizzes/${quizId}/generations/${generationId}`
    );
    return res.data;
  }

  public async generateQuizQuestions(
    quizId: number,
    payload: { topic_id: number; question_count: number; difficulty: string; instructions: string }
  ): Promise<BackendQuizGeneration> {
    const res = await this.request<{ data: BackendQuizGeneration }>(
      `/api/v1/quizzes/${quizId}/generations`,
      { method: 'POST', body: JSON.stringify(payload) }
    );
    return res.data;
  }

  public async getSelectedQuizQuestions(quizId: number): Promise<BackendQuizCandidate[]> {
    const res = await this.request<{ data: BackendQuizCandidate[] }>(
      `/api/v1/quizzes/${quizId}/selections`
    );
    return res.data;
  }

  public async selectQuizQuestions(
    quizId: number,
    generationQuestionIds: number[]
  ): Promise<BackendQuizCandidate[]> {
    const res = await this.request<{ data: BackendQuizCandidate[] }>(
      `/api/v1/quizzes/${quizId}/selections`,
      {
        method: 'POST',
        body: JSON.stringify({ generation_question_ids: generationQuestionIds }),
      }
    );
    return res.data;
  }

  public async deselectQuizQuestion(quizId: number, questionId: number): Promise<BackendQuizCandidate[]> {
    const res = await this.request<{ data: BackendQuizCandidate[] }>(
      `/api/v1/quizzes/${quizId}/selections/${questionId}`,
      { method: 'DELETE' }
    );
    return res.data;
  }

  public async finalizeQuizQuestions(quizId: number): Promise<{ quiz_id: number; finalized: boolean; question_ids: number[] }> {
    const res = await this.request<{ data: { quiz_id: number; finalized: boolean; question_ids: number[] } }>(
      `/api/v1/quizzes/${quizId}/finalize`,
      { method: 'POST', body: JSON.stringify({}) }
    );
    return res.data;
  }

  public async publishQuiz(quizId: number): Promise<{ quiz_id: number; status: string }> {
    const res = await this.request<{ data: { quiz_id: number; status: string } }>(
      `/api/v1/quizzes/${quizId}/publish`,
      { method: 'POST' }
    );
    return res.data;
  }

  public async closeQuiz(quizId: number): Promise<{ quiz_id: number; status: string }> {
    const res = await this.request<{ data: { quiz_id: number; status: string } }>(
      `/api/v1/quizzes/${quizId}/close`,
      { method: 'POST' }
    );
    return res.data;
  }

  public async updateQuizTiming(
    quizId: number,
    payload: {
      duration_minutes: number;
      start_time: string | null;
      end_time: string | null;
    }
  ): Promise<Pick<BackendQuiz, 'quiz_id' | 'duration_minutes' | 'start_time' | 'end_time'>> {
    const res = await this.request<{
      data: Pick<BackendQuiz, 'quiz_id' | 'duration_minutes' | 'start_time' | 'end_time'>;
    }>(`/api/v1/quizzes/${quizId}/timing`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async listQuizResults(courseId: number, quizId: number): Promise<BackendQuizResultSummary[]> {
    const res = await this.request<{ data: BackendQuizResultSummary[] }>(
      `/api/v1/courses/${courseId}/quizzes/${quizId}/results`
    );
    return res.data;
  }

  public async startQuizAttempt(quizId: number): Promise<BackendQuizAttempt> {
    const res = await this.request<{ data: BackendQuizAttempt }>(
      `/api/v1/quizzes/${quizId}/attempts`,
      { method: 'POST' }
    );
    return res.data;
  }

  public async getQuizAttempt(attemptId: number): Promise<BackendQuizAttempt> {
    const res = await this.request<{ data: BackendQuizAttempt }>(
      `/api/v1/quizzes/attempts/${attemptId}`
    );
    return res.data;
  }

  public async saveQuizAttemptAnswers(
    attemptId: number,
    answers: Array<{ question_id: number; selected_option: 'A' | 'B' | 'C' | 'D' }>
  ): Promise<void> {
    await this.request<{ data: { saved: boolean } }>(
      `/api/v1/quizzes/attempts/${attemptId}/answers`,
      { method: 'PUT', body: JSON.stringify({ answers }) }
    );
  }

  public async submitQuizAttempt(
    attemptId: number,
    answers: Array<{ question_id: number; selected_option: 'A' | 'B' | 'C' | 'D' }>
  ): Promise<BackendQuizAttempt> {
    const res = await this.request<{ data: BackendQuizAttempt }>(
      `/api/v1/quizzes/attempts/${attemptId}/submit`,
      { method: 'POST', body: JSON.stringify({ answers }) }
    );
    return res.data;
  }

  public async finalizeQuizAttempt(
    attemptId: number,
    answers?: Array<{ question_id: number; selected_option: 'A' | 'B' | 'C' | 'D' }>
  ): Promise<BackendQuizAttempt> {
    const res = await this.request<{ data: BackendQuizAttempt }>(
      `/api/v1/quizzes/attempts/${attemptId}/finalize`,
      {
        method: 'POST',
        ...(answers ? { body: JSON.stringify({ answers }) } : {}),
      }
    );
    return res.data;
  }

  // Syllabus Topics
  public async listTopics(
    courseId: number,
    bypassCache = false
  ): Promise<BackendSyllabusSummary> {
    const res = await this.request<{ data: BackendSyllabusSummary }>(
      `/api/v1/courses/${courseId}/topics`,
      { bypassCache }
    );
    return res.data;
  }

  public async createTopic(
    courseId: number,
    payload: { topic_name: string; description?: string; weightage_pct: number }
  ): Promise<BackendTopic> {
    const res = await this.request<{ data: BackendTopic }>(`/api/v1/courses/${courseId}/topics`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return res.data;
  }

  public async updateTopic(
    courseId: number,
    topicId: number,
    payload: { is_completed?: boolean; topic_name?: string; description?: string | null; weightage_pct?: number }
  ): Promise<BackendTopic> {
    const res = await this.request<{ data: BackendTopic }>(`/api/v1/courses/${courseId}/topics/${topicId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    return res.data;
  }
}

export interface StreamingPlatformStatus {
  platform_name: 'DISCORD' | 'TELEGRAM' | 'WHATSAPP' | 'EMAIL';
  label: string;
  supported: boolean;
  is_configured: boolean;
  is_enabled: boolean;
  masked_destination?: string | null;
  updated_at?: string | null;
}

export interface CourseStreamingPreference {
  platform_name: 'DISCORD' | 'TELEGRAM' | 'WHATSAPP' | 'EMAIL';
  label: string;
  supported: boolean;
  is_connected: boolean;
  is_enabled: boolean;
}

export interface DiscordLinkResponse {
  platform_name: 'DISCORD';
  verification_token: string;
  expires_in_seconds: number;
  detail: string;
}

export interface TelegramLinkResponse {
  platform_name: 'TELEGRAM';
  bot_username: string;
  deep_link_url: string;
  link_code: string;
  verification_token: string;
  expires_in_seconds: number;
  detail: string;
}

export interface WhatsAppLinkResponse {
  platform_name: 'WHATSAPP';
  deep_link_url: string;
  verification_token: string;
  expires_in_seconds: number;
  detail: string;
}

export const api = new ApiClient();
export default api;
