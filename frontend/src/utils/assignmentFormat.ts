/**
 * Formatting and upload rules shared by the classwork screens.
 * The limits mirror app/config.py (assignment_max_upload_files, assignment_max_total_file_size_bytes,
 * submission_max_file_size_bytes) so a file the server would refuse is caught before anything is sent.
 */

export const ATTACHMENT_ACCEPT = '.pdf,.jpg,.jpeg,.png,.docx,.pptx,.zip';
export const ATTACHMENT_TYPES_LABEL = 'PDF, JPG, PNG, DOCX, PPTX or ZIP';
export const MAX_ATTACHMENT_FILES = 10;
const BYTES_PER_MEGABYTE = 1024 * 1024;
export const MAX_ATTACHMENT_FILE_MB = 50;
export const MAX_ATTACHMENT_TOTAL_MB = 200;
export const MAX_ATTACHMENT_FILE_BYTES = MAX_ATTACHMENT_FILE_MB * BYTES_PER_MEGABYTE;
export const MAX_ATTACHMENT_BYTES = MAX_ATTACHMENT_TOTAL_MB * BYTES_PER_MEGABYTE;

const ACCEPTED_EXTENSIONS = ATTACHMENT_ACCEPT.split(',');

const dueFormat = new Intl.DateTimeFormat(undefined, {
  weekday: 'short',
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
});
const relativeFormat = new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' });

export const formatDue = (value: string | null | undefined): string => {
  if (!value) return 'No due date';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'No due date' : dueFormat.format(date);
};

/** "in 5 hours", "tomorrow", "3 days ago": the distance from now in the largest unit that fits. */
export const formatRelative = (value: string | null | undefined, now: number): string => {
  if (!value) return '';
  const diff = Date.parse(value) - now;
  if (!Number.isFinite(diff)) return '';
  const minutes = Math.round(diff / 60000);
  if (Math.abs(minutes) < 60) return relativeFormat.format(minutes, 'minute');
  const hours = Math.round(diff / 3600000);
  if (Math.abs(hours) < 48) return relativeFormat.format(hours, 'hour');
  return relativeFormat.format(Math.round(diff / 86400000), 'day');
};

export const formatBytes = (bytes: number): string => (
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.ceil(bytes / 1024))} KB`
    : `${(bytes / (1024 * 1024)).toFixed(1)} MB`
);

/** The value a datetime-local input expects, in the viewer's own time zone. */
export const toDateTimeLocal = (value: string | number | null): string => {
  if (value === null || value === '') return '';
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
};

const hasAcceptedExtension = (name: string) => {
  const lower = name.toLowerCase();
  return ACCEPTED_EXTENSIONS.some((extension) => lower.endsWith(extension));
};

/**
 * Adds `incoming` to `staged` within the limits, counting files already on the server.
 * Returns the new staged list and, when anything was left out, one sentence saying why and what to do.
 */
export const stageFiles = (
  staged: File[],
  incoming: File[],
  existing: { count: number; bytes: number } = { count: 0, bytes: 0 },
): { files: File[]; error: string | null } => {
  const files = [...staged];
  let error: string | null = null;
  let bytes = existing.bytes + staged.reduce((sum, file) => sum + file.size, 0);

  for (const file of incoming) {
    if (files.some((item) => item.name === file.name && item.size === file.size)) continue;
    if (!hasAcceptedExtension(file.name)) {
      error = `${file.name} can't be attached. Use ${ATTACHMENT_TYPES_LABEL}.`;
      continue;
    }
    if (existing.count + files.length >= MAX_ATTACHMENT_FILES) {
      error = `Only ${MAX_ATTACHMENT_FILES} files can be attached. Remove one to add another.`;
      break;
    }
    if (file.size > MAX_ATTACHMENT_FILE_BYTES) {
      error = `${file.name} exceeds the ${MAX_ATTACHMENT_FILE_MB} MB per-file limit. Choose a smaller file.`;
      continue;
    }
    if (bytes + file.size > MAX_ATTACHMENT_BYTES) {
      error = `${file.name} would take the total past ${MAX_ATTACHMENT_TOTAL_MB} MB. Remove a file or compress this one.`;
      continue;
    }
    files.push(file);
    bytes += file.size;
  }
  return { files, error };
};
