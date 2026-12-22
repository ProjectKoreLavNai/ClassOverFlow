import React, { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import api, { type BackendAssignment } from '../../services/api';
import type { MarksDistributionItem } from '../../utils/marksDistribution';

interface Props {
  courseId: number;
  assignments: BackendAssignment[];
  distribution: MarksDistributionItem[];
  onClose: () => void;
  onSaved: () => void;
}

export const AssignmentWeightsModal: React.FC<Props> = ({
  courseId,
  assignments,
  distribution,
  onClose,
  onSaved,
}) => {
  const [weights, setWeights] = useState<Record<number, string>>(() => Object.fromEntries(
    assignments.map((item) => [item.assignment_id, String(item.weight ?? 1)])
  ));
  const [error, setError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  // Same rule as assignment_mark_category() in migration 036.
  const categories = distribution.filter((item) => item.name.trim().toLowerCase().startsWith('assignment'));

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setIsSaving(true);
    try {
      await api.saveAssignmentWeights(courseId, assignments.map((item) => ({
        assignment_id: item.assignment_id,
        weight: Number(weights[item.assignment_id]),
      })));
      onSaved();
      onClose();
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : 'Unable to save the weights. Try again.');
      setIsSaving(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="assignment-weights-title"
        onClick={(event) => event.stopPropagation()}
        style={{ maxWidth: '580px', width: '92%' }}
      >
        <button type="button" onClick={onClose} className="btn btn-ghost btn-sm btn-icon modal-close" aria-label="Close">
          <X size={18} aria-hidden="true" />
        </button>
        <h2 id="assignment-weights-title" className="modal-title">Assignment weights</h2>
        <p className="modal-desc">
          An assignment with weight 2 counts twice as much as one with weight 1. Weight 0 leaves it out.
        </p>

        {error && <p className="notice notice-negative" role="alert" style={{ marginBottom: '14px' }}>{error}</p>}
        <p className={`notice ${categories.length === 1 ? '' : 'notice-negative'}`} style={{ marginBottom: '14px' }}>
          {categories.length === 1
            ? `Graded work fills the “${categories[0].name}” column, out of ${categories[0].total_marks}. Marks typed there by hand are replaced when an assignment is graded or a weight changes.`
            : `Assignment marks are not going into the gradebook: the marks distribution needs exactly one category that starts with “Assignment”, and it has ${categories.length || 'none'}.`}
        </p>

        {assignments.length === 0 ? (
          <p className="block-empty">Nothing assigned yet.</p>
        ) : (
          <form onSubmit={(event) => void handleSubmit(event)}>
            <ul className="rows rows-compact" style={{ maxHeight: '320px', overflowY: 'auto', paddingRight: '4px' }}>
              {assignments.map((item) => (
                <li className="row" key={item.assignment_id}>
                  <span style={{ minWidth: 0 }}>
                    <span className="row-title truncate">{item.title}</span>
                    <span className="row-meta">
                      {item.total_marks} points{item.status === 'DRAFT' && ' · Draft'}
                    </span>
                  </span>
                  <input
                    className="input num"
                    style={{ width: '100px', flexShrink: 0 }}
                    type="number"
                    inputMode="decimal"
                    min="0"
                    max="9999.99"
                    step="0.01"
                    required
                    value={weights[item.assignment_id]}
                    onChange={(event) => setWeights((current) => ({ ...current, [item.assignment_id]: event.target.value }))}
                    aria-label={`Weight for ${item.title}`}
                  />
                </li>
              ))}
            </ul>
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary btn-sm" onClick={onClose} disabled={isSaving}>Cancel</button>
              <button type="submit" className="btn btn-primary btn-sm" disabled={isSaving}>
                {isSaving ? 'Saving…' : 'Save weights'}
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
};
