import React, { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import api from '../../services/api';
import type { MarksDistributionItem } from '../../utils/marksDistribution';
import { AssignToField } from './AssignToField';
import { ProgressButton } from '../ui/ProgressButton';

interface Props {
  courseId: number;
  studentCount: number;
  distribution: MarksDistributionItem[];
  hasUnsavedMarks: boolean;
  onClose: () => void;
  onSent: (message: string) => void;
}

const students = (count: number) => `${count} student${count === 1 ? '' : 's'}`;

export const EmailResultsModal: React.FC<Props> = ({
  courseId,
  studentCount,
  distribution,
  hasUnsavedMarks,
  onClose,
  onSent,
}) => {
  const [studentIds, setStudentIds] = useState<number[] | null>([]);
  /** null means all marks and the total. */
  const [categories, setCategories] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isSending, setIsSending] = useState(false);

  useEffect(() => {
    // Closing mid-send would hide a failure and invite a second send.
    if (isSending) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose, isSending]);

  const recipientCount = studentIds === null ? studentCount : studentIds.length;

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setIsSending(true);
    try {
      const { sent, skipped } = await api.sendResultEmails(courseId, {
        student_ids: studentIds,
        assessment_names: categories,
      });
      const skippedText = skipped > 0 ? ` Skipped ${students(skipped)} with no marks yet.` : '';
      onSent(sent > 0 ? `Results emailed to ${students(sent)}.${skippedText}` : `No emails sent.${skippedText}`);
      onClose();
    } catch (sendError) {
      setError(sendError instanceof Error ? sendError.message : 'Unable to send the results. Try again.');
      setIsSending(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={isSending ? undefined : onClose}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="email-results-title"
        onClick={(event) => event.stopPropagation()}
        style={{ maxWidth: '580px', width: '92%' }}
      >
        <button type="button" onClick={onClose} disabled={isSending} className="btn btn-ghost btn-sm btn-icon modal-close" aria-label="Close">
          <X size={18} aria-hidden="true" />
        </button>
        <h2 id="email-results-title" className="modal-title">Email results</h2>
        <p className="modal-desc">
          Each student gets a separate email with only their own marks, sent to their registered address.
        </p>

        {error && <p className="notice notice-negative" role="alert" style={{ marginBottom: '14px' }}>{error}</p>}
        {hasUnsavedMarks && (
          <p className="notice notice-negative" style={{ marginBottom: '14px' }}>
            You have unsaved marks in the gradebook. Only saved marks are emailed.
          </p>
        )}

        <form onSubmit={(event) => void handleSubmit(event)}>
          <AssignToField
            courseId={courseId}
            label="Send to"
            value={studentIds}
            onChange={setStudentIds}
            disabled={isSending}
          />
          <fieldset className="field" style={{ border: 0, padding: 0, margin: '14px 0 0' }} disabled={isSending}>
            <legend className="field-label" style={{ padding: 0, marginBottom: '6px' }}>Marks to send</legend>
            <label className="check">
              <input
                type="checkbox"
                checked={categories === null}
                onChange={(event) => setCategories(event.target.checked ? null : [])}
              />
              <span>All marks and the total</span>
            </label>
            {distribution.map(({ name }) => (
              <label className="check" key={name}>
                <input
                  type="checkbox"
                  checked={categories === null || categories.includes(name)}
                  onChange={(event) => {
                    const current = categories ?? distribution.map((item) => item.name);
                    setCategories(event.target.checked ? [...current, name] : current.filter((item) => item !== name));
                  }}
                />
                <span>{name}</span>
              </label>
            ))}
          </fieldset>
          <div className="modal-actions">
            <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSending}>Cancel</button>
            <ProgressButton
              type="submit"
              className="btn btn-primary btn-sm"
              busy={isSending}
              busyLabel="Sending…"
              disabled={recipientCount === 0 || categories?.length === 0}
            >
              Send to {students(recipientCount)}
            </ProgressButton>
          </div>
        </form>
      </div>
    </div>
  );
};
