import React, { useEffect, useState } from 'react';
import { ChevronDown, FileText } from 'lucide-react';
import api, { type BackendLecturePlanDraftResponse } from '../../services/api';

interface Props {
  courseId?: number;
  refreshKey?: number;
}

const renderList = (title: string, items: string[]) => items.length > 0 && (
  <section className="saved-lecture-draft-section">
    <h4>{title}</h4>
    <ul>{items.map((item, index) => <li key={`${title}-${index}`}>{item}</li>)}</ul>
  </section>
);

export const SavedLectureDraftsPanel: React.FC<Props> = ({ courseId, refreshKey = 0 }) => {
  const [drafts, setDrafts] = useState<BackendLecturePlanDraftResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedDraftId, setExpandedDraftId] = useState<number | null>(null);

  useEffect(() => {
    if (!courseId) {
      setLoading(false);
      setDrafts([]);
      return;
    }

    let active = true;
    setLoading(true);
    setError(null);
    void api.listLecturePlanDrafts(courseId)
      .then((items) => {
        if (active) setDrafts(items);
      })
      .catch((requestError: unknown) => {
        if (active) {
          setError(requestError instanceof Error ? requestError.message : 'Unable to load saved lecture drafts');
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [courseId, refreshKey]);

  return (
    <section className="materials-panel" aria-labelledby="saved-lecture-drafts-title">
      <div className="page-head page-head-compact classwork-head">
        <div>
          <h2 id="saved-lecture-drafts-title" className="section-title-compact">Saved lecture drafts</h2>
          <p className="page-sub">
            {loading ? 'Loading saved drafts…' : `${drafts.length} ${drafts.length === 1 ? 'draft' : 'drafts'}`}
          </p>
        </div>
      </div>

      {error && <p className="notice notice-negative" role="alert">{error}</p>}
      {loading ? (
        <p className="block-empty">Loading saved lecture drafts…</p>
      ) : drafts.length === 0 ? (
        <section className="panel classwork-empty" aria-label="Saved lecture drafts">
          <p>No lecture-plan drafts have been saved for this course yet.</p>
        </section>
      ) : (
        <div className="material-groups">
          <section className="panel material-group" aria-label="Saved lecture drafts">
            <ul className="material-group-items">
              {drafts.map((saved) => {
                const expanded = expandedDraftId === saved.plan_id;
                const createdDate = saved.created_at
                  ? new Date(saved.created_at).toLocaleDateString()
                  : 'Date unavailable';
                return (
                  <li className="material-group-row" key={saved.plan_id}>
                    <button
                      type="button"
                      className="material-preview"
                      aria-expanded={expanded}
                      aria-controls={`saved-lecture-draft-${saved.plan_id}`}
                      onClick={() => setExpandedDraftId(expanded ? null : saved.plan_id)}
                    >
                      <span className="material-preview-mark" aria-hidden="true">
                        <FileText size={19} />
                      </span>
                      <span className="material-preview-copy">
                        <strong>{saved.draft.lecture_title || 'Untitled lecture plan'}</strong>
                        <span className="material-preview-excerpt">
                          AI-generated draft · {saved.draft.topic_context || saved.draft.course_context || 'Course lecture'} · Saved {createdDate}
                        </span>
                      </span>
                      <ChevronDown size={18} aria-hidden="true" data-open={expanded || undefined} />
                    </button>
                    {expanded && (
                      <div
                        id={`saved-lecture-draft-${saved.plan_id}`}
                        className="saved-lecture-draft-detail"
                      >
                        <span className="pill pill-neutral">AI-generated draft · Not published</span>
                        <p><strong>Duration:</strong> {saved.duration_minutes} minutes</p>
                        {saved.draft.course_context && (
                          <p><strong>Course context:</strong> {saved.draft.course_context}</p>
                        )}
                        {saved.draft.topic_context && (
                          <p><strong>Topic context:</strong> {saved.draft.topic_context}</p>
                        )}
                        {renderList('Learning objectives', saved.draft.learning_objectives)}
                        {renderList('Prerequisites', saved.draft.prerequisites)}
                        {renderList('Key concepts', saved.draft.key_concepts)}
                        {saved.draft.sequence.length > 0 && (
                          <section className="saved-lecture-draft-section">
                            <h4>Time-based lecture sequence</h4>
                            <ol>
                              {saved.draft.sequence.map((item, index) => (
                                <li key={`${item.phase}-${index}`}>
                                  <strong>{item.phase} ({item.minutes} min)</strong>
                                  {renderList('Teaching points', item.teaching_points)}
                                  {renderList('Activities', item.activities)}
                                </li>
                              ))}
                            </ol>
                          </section>
                        )}
                        {renderList('Teaching points', saved.draft.teaching_points)}
                        {renderList('Examples and activities', saved.draft.activities)}
                        {renderList('Assessment / check for understanding', saved.draft.assessment)}
                        {renderList('Recap / key takeaways', saved.draft.recap)}
                        {renderList('Follow-up / homework', saved.draft.homework)}
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        </div>
      )}
    </section>
  );
};
