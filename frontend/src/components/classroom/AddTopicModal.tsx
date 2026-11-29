import React, { useState } from 'react';
import { X } from 'lucide-react';
import api, { type BackendTopic } from '../../services/api';

interface Props {
  courseId: number;
  isOpen: boolean;
  onClose: () => void;
  onCreated: (topic: BackendTopic) => void;
}

export const AddTopicModal: React.FC<Props> = ({ courseId, isOpen, onClose, onCreated }) => {
  const [topicName, setTopicName] = useState('');
  const [description, setDescription] = useState('');
  const [weightagePct, setWeightagePct] = useState('10');
  const [error, setError] = useState<string | null>(null);
  const [isSaving, setIsSaving] = useState(false);

  if (!isOpen) return null;

  const handleClose = () => {
    if (isSaving) return;
    setError(null);
    onClose();
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = topicName.trim();
    const parsedWeight = Number(weightagePct);

    if (!trimmedName) {
      setError('Topic name is required.');
      return;
    }
    if (!Number.isFinite(parsedWeight) || parsedWeight < 0 || parsedWeight > 100) {
      setError('Weighted percentage must be between 0 and 100.');
      return;
    }

    setIsSaving(true);
    setError(null);
    try {
      const created = await api.createTopic(courseId, {
        topic_name: trimmedName,
        description: description.trim() || undefined,
        weightage_pct: parsedWeight,
      });
      setTopicName('');
      setDescription('');
      setWeightagePct('10');
      onCreated(created);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to save topic');
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="modal-overlay" onClick={handleClose}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="add-topic-title"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          onClick={handleClose}
          className="btn btn-ghost btn-sm btn-icon modal-close"
          aria-label="Close"
        >
          <X size={18} aria-hidden="true" />
        </button>

        <h2 id="add-topic-title" className="modal-title">Add topic</h2>
        <p className="modal-desc">
          Add a syllabus topic with its description and weighted percentage. New topics start as uncovered.
        </p>

        {error && (
          <p className="notice notice-negative" role="alert" style={{ marginBottom: '16px' }}>
            {error}
          </p>
        )}

        <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
          <label className="field">
            <span className="field-label">Topic name</span>
            <input
              className="input"
              type="text"
              name="topic-name"
              value={topicName}
              onChange={(e) => setTopicName(e.target.value)}
              placeholder="e.g. Composite & Iterator Patterns…"
              maxLength={200}
              required
              autoFocus
            />
          </label>

          <label className="field">
            <span className="field-label">Description</span>
            <textarea
              className="textarea"
              name="topic-description"
              rows={3}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Key subtopics, learning objectives, or reading scope…"
              maxLength={2000}
            />
          </label>

          <label className="field">
            <span className="field-label">Weighted percentage (%)</span>
            <input
              className="input"
              type="number"
              name="topic-weightage"
              min={0}
              max={100}
              step="0.5"
              value={weightagePct}
              onChange={(e) => setWeightagePct(e.target.value)}
              required
            />
          </label>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '8px', marginTop: '4px' }}>
            <button type="button" className="btn btn-secondary" onClick={handleClose} disabled={isSaving}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={isSaving}>
              {isSaving ? 'Saving…' : 'Save topic'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
