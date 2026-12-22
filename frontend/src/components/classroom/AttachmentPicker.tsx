import React, { useId, useState } from 'react';
import { Eye, FileText, Paperclip, X } from 'lucide-react';
import type { BackendAssignmentFile } from '../../services/api';
import {
  ATTACHMENT_ACCEPT,
  ATTACHMENT_TYPES_LABEL,
  MAX_ATTACHMENT_FILE_MB,
  MAX_ATTACHMENT_FILES,
  MAX_ATTACHMENT_TOTAL_MB,
  formatBytes,
  stageFiles,
} from '../../utils/assignmentFormat';

interface Props {
  /** Files chosen here and not yet uploaded. */
  files: File[];
  onChange: (files: File[]) => void;
  /** Files already on the assignment; they count against the limits and are listed read-only. */
  existing?: BackendAssignmentFile[];
  onPreview?: (file: File) => void;
  onPreviewExisting?: (file: BackendAssignmentFile) => void;
  onRemoveExisting?: (file: BackendAssignmentFile) => void;
  disabled?: boolean;
  label?: string;
  /** Marks the input so tests and scripts can find it. */
  inputTestId?: string;
}

/**
 * Stages instruction files for an assignment. Nothing is uploaded here: the form that owns the picker
 * uploads the staged files after it saves, so the teacher can still remove a file before publishing.
 */
export const AttachmentPicker: React.FC<Props> = ({
  files,
  onChange,
  existing = [],
  onPreview,
  onPreviewExisting,
  onRemoveExisting,
  disabled = false,
  label = 'Attachments',
  inputTestId,
}) => {
  const id = useId();
  const hintId = `${id}-hint`;
  const errorId = `${id}-error`;
  const [error, setError] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const existingBytes = existing.reduce((sum, file) => sum + file.file_size, 0);
  const usedCount = existing.length + files.length;
  const usedBytes = existingBytes + files.reduce((sum, file) => sum + file.size, 0);
  const isFull = usedCount >= MAX_ATTACHMENT_FILES;

  const add = (incoming: File[]) => {
    if (!incoming.length) return;
    const result = stageFiles(files, incoming, { count: existing.length, bytes: existingBytes });
    setError(result.error);
    onChange(result.files);
  };

  const remove = (index: number) => {
    setError(null);
    onChange(files.filter((_, position) => position !== index));
  };

  return (
    <div className="attach">
      <div className="attach-head">
        <span className="field-label" id={`${id}-label`}>{label}</span>
        <span className="attach-usage num" aria-live="polite">
          {usedCount} of {MAX_ATTACHMENT_FILES} files · {formatBytes(usedBytes)} of {MAX_ATTACHMENT_TOTAL_MB}&nbsp;MB
        </span>
      </div>

      {(existing.length > 0 || files.length > 0) && (
        <ul className="file-rows" aria-labelledby={`${id}-label`}>
          {existing.map((file) => (
            <li className="file-row" key={`existing-${file.file_id}`}>
              <FileText size={16} aria-hidden="true" className="file-row-icon" />
              <span className="file-row-name truncate">{file.file_name}</span>
              <span className="file-row-meta num">{formatBytes(file.file_size)}</span>
              {onPreviewExisting && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm btn-icon"
                  aria-label={`Preview ${file.file_name}`}
                  onClick={() => onPreviewExisting(file)}
                >
                  <Eye size={16} aria-hidden="true" />
                </button>
              )}
              {onRemoveExisting ? (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm btn-icon"
                  aria-label={`Remove ${file.file_name}`}
                  disabled={disabled}
                  onClick={() => onRemoveExisting(file)}
                >
                  <X size={16} aria-hidden="true" />
                </button>
              ) : (
                <span className="file-row-note">Attached</span>
              )}
            </li>
          ))}
          {files.map((file, index) => (
            <li className="file-row file-row-staged" key={`${file.name}-${file.size}-${file.lastModified}`}>
              <FileText size={16} aria-hidden="true" className="file-row-icon" />
              <span className="file-row-name truncate">{file.name}</span>
              <span className="file-row-meta num">{formatBytes(file.size)}</span>
              {onPreview && (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm btn-icon"
                  aria-label={`Preview ${file.name}`}
                  onClick={() => onPreview(file)}
                >
                  <Eye size={16} aria-hidden="true" />
                </button>
              )}
              <button
                type="button"
                className="btn btn-ghost btn-sm btn-icon"
                aria-label={`Remove ${file.name}`}
                disabled={disabled}
                onClick={() => remove(index)}
              >
                <X size={16} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}

      <label
        className="attach-drop"
        data-dragging={isDragging || undefined}
        data-disabled={disabled || isFull || undefined}
        onDragOver={(event) => {
          if (disabled || isFull) return;
          event.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setIsDragging(false);
          if (!disabled && !isFull) add(Array.from(event.dataTransfer.files));
        }}
      >
        <Paperclip size={16} aria-hidden="true" />
        <span className="attach-drop-action">{isFull ? 'File limit reached' : 'Attach files'}</span>
        {!isFull && <span className="attach-drop-hint">or drop them here</span>}
        <input
          className="visually-hidden"
          type="file"
          multiple
          accept={ATTACHMENT_ACCEPT}
          disabled={disabled || isFull}
          aria-describedby={error ? `${hintId} ${errorId}` : hintId}
          data-create-attachments={inputTestId}
          onChange={(event) => {
            add(Array.from(event.target.files ?? []));
            event.target.value = '';
          }}
        />
      </label>
      <span className="field-hint" id={hintId}>
        {ATTACHMENT_TYPES_LABEL}, up to {MAX_ATTACHMENT_FILE_MB}&nbsp;MB per file, {MAX_ATTACHMENT_FILES} files, and {MAX_ATTACHMENT_TOTAL_MB}&nbsp;MB total.
      </span>
      {error && <span className="field-error" id={errorId} role="alert">{error}</span>}
    </div>
  );
};
