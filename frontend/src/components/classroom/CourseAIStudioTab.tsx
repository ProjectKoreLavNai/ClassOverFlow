import React, { useEffect, useState } from 'react';
import { Check, Copy, FilePlus2 } from 'lucide-react';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import type { IUserSession } from '../../types/auth';
import type { SecurityCheckResult } from '../../patterns/proxy';
import api, {
  type BackendLectureSummary,
  type BackendMaterial,
  type BackendLecturePlanDraft,
  type BackendLecturePlanOutlineFile,
  type BackendTopic,
} from '../../services/api';
import { ProgressButton } from '../ui/ProgressButton';

interface Props {
  course: CourseBlueprint;
  session: IUserSession | null;
  isTeacher: boolean;
  topics: BackendTopic[];
  onViolation: (check: SecurityCheckResult) => void;
  onDraftsChanged?: () => void;
}

export const CourseAIStudioTab: React.FC<Props> = ({
  course,
  session,
  isTeacher,
  topics,
  onViolation,
  onDraftsChanged,
}) => {
  const [planTopic, setPlanTopic] = useState(() => topics[0]?.topic_name ?? '');
  const [durationMinutes, setDurationMinutes] = useState('60');
  const [planInstructions, setPlanInstructions] = useState('');
  const [outlineFiles, setOutlineFiles] = useState<BackendLecturePlanOutlineFile[]>([]);
  const [outlineFileId, setOutlineFileId] = useState<number | ''>('');
  const [isGeneratingPlan, setIsGeneratingPlan] = useState(false);
  const [generatedPlan, setGeneratedPlan] = useState<BackendLecturePlanDraft | null>(null);
  const [isSavingPlan, setIsSavingPlan] = useState(false);
  const [savedPlanId, setSavedPlanId] = useState<number | null>(null);
  const [planNotice, setPlanNotice] = useState<string | null>(null);
  const [planError, setPlanError] = useState<string | null>(null);

  // Tool 2: Slide & Lecture Summarizer (Available for Students)
  const [materials, setMaterials] = useState<BackendMaterial[]>([]);
  const [selectedMaterialId, setSelectedMaterialId] = useState<number | ''>('');
  const [selectedFileId, setSelectedFileId] = useState<number | ''>('');
  const [isGeneratingSummary, setIsGeneratingSummary] = useState(false);
  const [generatedSummary, setGeneratedSummary] = useState<BackendLectureSummary | null>(null);
  const [summaryError, setSummaryError] = useState<string | null>(null);
  const [summaryCached, setSummaryCached] = useState(false);
  const [copiedSummary, setCopiedSummary] = useState(false);

  const selectedMaterial = materials.find((item) => item.material_id === selectedMaterialId) ?? null;

  useEffect(() => {
    if (!isTeacher || !course.courseId) return;
    let active = true;
    setOutlineFiles([]);
    setSavedPlanId(null);
    setGeneratedPlan(null);
    setPlanNotice(null);
    void api.listLecturePlanOutlineFiles(course.courseId)
      .then((files) => {
        if (active) setOutlineFiles(files);
      })
      .catch((error) => {
        if (active) setPlanError(error instanceof Error ? error.message : 'Unable to load course-outline PDFs');
      });
    return () => {
      active = false;
    };
  }, [course.courseId, isTeacher]);

  useEffect(() => {
    if (isTeacher || !course.courseId) return;
    void api.listCourseMaterials(course.courseId)
      .then((items) => setMaterials(items.filter((item) => item.status === 'PUBLISHED')))
      .catch((error) => setSummaryError(error instanceof Error ? error.message : 'Unable to load lecture materials'));
  }, [course.courseId, isTeacher]);

  useEffect(() => {
    if (!selectedMaterialId || !selectedFileId) {
      setGeneratedSummary(null);
      setSummaryCached(false);
      return;
    }
    setSummaryError(null);
    void api.getLectureSummary(selectedMaterialId, selectedFileId)
      .then((response) => {
        setGeneratedSummary(response.data);
        setSummaryCached(response.cached);
      })
      .catch((error) => setSummaryError(error instanceof Error ? error.message : 'Unable to load the saved summary'));
  }, [selectedMaterialId, selectedFileId]);

  const handleGeneratePlan = async () => {
    const check = SecurityBouncerProxy.inspectAction('draft_lecture_plan', session);
    if (!check.allowed) {
      onViolation(check);
      return;
    }
    if (!planTopic.trim()) {
      setPlanError('Select or enter a lecture topic.');
      return;
    }
    const duration = Number(durationMinutes);
    if (!Number.isFinite(duration) || duration < 10 || duration > 600) {
      setPlanError('Class duration must be between 10 and 600 minutes.');
      return;
    }
    setPlanError(null);
    setPlanNotice(null);
    setSavedPlanId(null);
    setIsGeneratingPlan(true);
    try {
      const matchingTopic = topics.find((topic) => topic.topic_name === planTopic.trim());
      const response = await api.generateLecturePlanDraft(course.courseId as number, {
        topic_id: matchingTopic?.topic_id ?? null,
        topic_name: planTopic.trim(),
        duration_minutes: duration,
        instructions: planInstructions,
        outline_file_id: outlineFileId || null,
      });
      setGeneratedPlan(response.data);
      setPlanNotice('AI-generated draft ready for review. It has not been published.');
    } catch (error) {
      setPlanError(error instanceof Error ? error.message : 'Unable to generate the lecture-plan draft.');
    } finally {
      setIsGeneratingPlan(false);
    }
  };

  const handleSavePlan = async () => {
    if (!generatedPlan || !course.courseId) return;
    setIsSavingPlan(true);
    setPlanError(null);
    try {
      const matchingTopic = topics.find((topic) => topic.topic_name === planTopic.trim());
      let saved;
      if (savedPlanId) {
        saved = await api.updateLecturePlanDraft(course.courseId, savedPlanId, generatedPlan);
      } else {
        saved = await api.saveLecturePlanDraft(course.courseId, {
          topic_id: matchingTopic?.topic_id ?? null,
          duration_minutes: Number(durationMinutes),
          instructions: planInstructions,
          draft: generatedPlan,
        });
      }
      setSavedPlanId(saved.plan_id);
      onDraftsChanged?.();
      setPlanNotice('Draft saved. It remains unpublished.');
    } catch (error) {
      setPlanError(error instanceof Error ? error.message : 'Unable to save the lecture-plan draft.');
    } finally {
      setIsSavingPlan(false);
    }
  };

  const handleRegeneratePlanSection = async (section: string) => {
    if (!generatedPlan || !course.courseId) return;
    let planId = savedPlanId;
    setPlanError(null);
    setIsGeneratingPlan(true);
    try {
      const matchingTopic = topics.find((topic) => topic.topic_name === planTopic.trim());
      if (!planId) {
        const saved = await api.saveLecturePlanDraft(course.courseId, {
          topic_id: matchingTopic?.topic_id ?? null,
          duration_minutes: Number(durationMinutes),
          instructions: planInstructions,
          draft: generatedPlan,
        });
        planId = saved.plan_id;
        setSavedPlanId(planId);
        onDraftsChanged?.();
      }
      const regenerated = await api.regenerateLecturePlanSection(course.courseId, planId, section);
      setGeneratedPlan(regenerated.draft);
      onDraftsChanged?.();
      setPlanNotice(`AI-generated ${section.replaceAll('_', ' ')} section refreshed.`);
    } catch (error) {
      setPlanError(error instanceof Error ? error.message : 'Unable to regenerate this section.');
    } finally {
      setIsGeneratingPlan(false);
    }
  };

  const handleGenerateSummary = async () => {
    if (!selectedMaterialId || !selectedFileId) {
      setSummaryError('Select a lecture PDF before generating a summary.');
      return;
    }
    setSummaryError(null);
    setIsGeneratingSummary(true);
    try {
      const response = await api.generateLectureSummary(selectedMaterialId, selectedFileId);
      setGeneratedSummary(response.data);
      setSummaryCached(response.cached);
    } catch (error) {
      setSummaryError(error instanceof Error ? error.message : 'Unable to generate the lecture summary.');
    } finally {
      setIsGeneratingSummary(false);
    }
  };

  const handleCopySummary = () => {
    if (!generatedSummary) return;
    const text = `AI-GENERATED CLASS REVISION BRIEF: ${course.code}\n\nOVERVIEW:\n${generatedSummary.overview}\n\nKEY CONCEPTS:\n${generatedSummary.key_concepts.map((item) => `• ${item}`).join('\n')}\n\nMAIN TAKEAWAYS:\n${generatedSummary.main_takeaways.map((item) => `• ${item}`).join('\n')}`;
    void navigator.clipboard.writeText(text);
    setCopiedSummary(true);
    window.setTimeout(() => setCopiedSummary(false), 3000);
  };

  return (
    <div className="stack stack-compact">
      {isTeacher && (
        <section className="panel lecture-plan-panel" aria-labelledby="plan-title">
          <div className="lecture-plan-heading">
            <div>
              <h2 id="plan-title" className="section-title-compact">AI lecture plan</h2>
              <p className="panel-desc">Choose this course’s published outline, draft a lesson plan, review it, then save it privately.</p>
            </div>
            {generatedPlan && <span className="pill pill-neutral">Draft</span>}
          </div>

          <div className="lecture-plan-inputs">
            <label className="field">
              <span className="field-label">Course-outline PDF</span>
              <select className="select" value={outlineFileId} onChange={(event) => setOutlineFileId(Number(event.target.value) || '')}>
                <option value="">Use course syllabus text or topic context</option>
                {outlineFiles.map((file) => (
                  <option key={file.file_id} value={file.file_id}>{file.file_name}</option>
                ))}
              </select>
            </label>
            <div className="lecture-plan-options">
              <label className="field">
                <span className="field-label">Syllabus topic</span>
                <select className="select" value={planTopic} onChange={(event) => setPlanTopic(event.target.value)}>
                  <option value="">Select topic</option>
                  {topics.map((topic) => (
                    <option key={topic.topic_id} value={topic.topic_name}>{topic.topic_name}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span className="field-label">Class duration</span>
                <input className="input" type="number" min="10" max="600" value={durationMinutes} onChange={(event) => setDurationMinutes(event.target.value)} />
              </label>
            </div>
            <label className="field">
              <span className="field-label">Optional academic instructions</span>
              <textarea className="textarea" value={planInstructions} onChange={(event) => setPlanInstructions(event.target.value)} rows={3} maxLength={2000} />
            </label>
          </div>

          <div className="lecture-plan-actions">
            <ProgressButton className="btn btn-primary btn-sm" busy={isGeneratingPlan} busyLabel="Drafting…" onClick={handleGeneratePlan}>
              {generatedPlan ? 'Regenerate plan' : 'Draft lecture plan'}
            </ProgressButton>
            {generatedPlan && (
              <button className="btn btn-secondary btn-sm" disabled={isSavingPlan} onClick={() => void handleSavePlan()}>
                <FilePlus2 size={14} aria-hidden="true" />
                {isSavingPlan ? 'Saving…' : savedPlanId ? 'Update saved draft' : 'Save draft'}
              </button>
            )}
          </div>

          {planError && <p className="notice notice-negative" role="alert">{planError}</p>}
          {planNotice && <p className="notice notice-positive" role="status">{planNotice}</p>}
          {generatedPlan && (
            <div className="lecture-plan-output stack stack-compact">
              <span className="pill pill-neutral">AI-generated draft · Not published</span>
              <label className="field">
                <span className="field-label">Lecture title</span>
                <input className="input" value={generatedPlan.lecture_title} onChange={(event) => setGeneratedPlan({ ...generatedPlan, lecture_title: event.target.value })} />
              </label>
              <label className="field">
                <span className="field-label">Learning objectives</span>
                <textarea className="textarea" rows={4} value={generatedPlan.learning_objectives.join('\n')} onChange={(event) => setGeneratedPlan({ ...generatedPlan, learning_objectives: event.target.value.split('\n').filter(Boolean) })} />
              </label>
              <button className="btn btn-ghost btn-sm" disabled={isGeneratingPlan} onClick={() => void handleRegeneratePlanSection('learning_objectives')}>
                Regenerate learning objectives
              </button>
              <label className="field">
                <span className="field-label">Key concepts</span>
                <textarea className="textarea" rows={4} value={generatedPlan.key_concepts.join('\n')} onChange={(event) => setGeneratedPlan({ ...generatedPlan, key_concepts: event.target.value.split('\n').filter(Boolean) })} />
              </label>
              <label className="field">
                <span className="field-label">Time-based sequence</span>
                <textarea className="textarea" rows={8} value={generatedPlan.sequence.map((item) => `${item.minutes} min — ${item.phase}\n${[...item.teaching_points, ...item.activities].join('\n')}`).join('\n\n')} onChange={(event) => setGeneratedPlan({ ...generatedPlan, sequence: [{ minutes: Number(durationMinutes), phase: 'Edited sequence', teaching_points: event.target.value.split('\n').filter(Boolean), activities: [] }] })} />
              </label>
              <label className="field">
                <span className="field-label">Assessment / check for understanding</span>
                <textarea className="textarea" rows={4} value={generatedPlan.assessment.join('\n')} onChange={(event) => setGeneratedPlan({ ...generatedPlan, assessment: event.target.value.split('\n').filter(Boolean) })} />
              </label>
              <label className="field">
                <span className="field-label">Recap / takeaways</span>
                <textarea className="textarea" rows={4} value={generatedPlan.recap.join('\n')} onChange={(event) => setGeneratedPlan({ ...generatedPlan, recap: event.target.value.split('\n').filter(Boolean) })} />
              </label>
            </div>
          )}
        </section>
      )}

      {!isTeacher && (
        <section className="panel" aria-labelledby="summary-title">
          <h2 id="summary-title" className="panel-title" style={{ fontSize: '1.4rem', marginBottom: '4px' }}>Lecture summary</h2>
          <p className="panel-desc" style={{ marginTop: 0 }}>
            Turns a {course.code} slide deck into revision notes: key takeaways, terms and what the exam focuses on.
          </p>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))', gap: '20px', alignItems: 'start' }}>
            <div style={{ display: 'flex', flexDirection: 'column', gap: '12px', maxWidth: '400px' }}>
              <label className="field">
                <span className="field-label">Lecture material</span>
                <select
                  className="select"
                  value={selectedMaterialId}
                  onChange={(event) => {
                    const materialId = Number(event.target.value) || '';
                    setSelectedMaterialId(materialId);
                    const material = materials.find((item) => item.material_id === materialId);
                    const firstPdf = material?.files.find((file) => file.mime_type === 'application/pdf');
                    setSelectedFileId(firstPdf?.file_id ?? '');
                    setGeneratedSummary(null);
                  }}
                >
                  <option value="">Select published material</option>
                  {materials.map((material) => (
                    <option key={material.material_id} value={material.material_id}>{material.title}</option>
                  ))}
                </select>
              </label>

              {selectedMaterial && (
                <label className="field">
                  <span className="field-label">PDF file</span>
                  <select
                    className="select"
                    value={selectedFileId}
                    onChange={(event) => setSelectedFileId(Number(event.target.value) || '')}
                  >
                    <option value="">Select PDF</option>
                    {selectedMaterial.files
                      .filter((file) => file.mime_type === 'application/pdf')
                      .map((file) => (
                        <option key={file.file_id} value={file.file_id}>{file.file_name}</option>
                      ))}
                  </select>
                </label>
              )}

              <button
                className="btn btn-primary"
                disabled={isGeneratingSummary || !selectedMaterialId || !selectedFileId}
                onClick={() => void handleGenerateSummary()}
                style={{ alignSelf: 'flex-start' }}
              >
                {isGeneratingSummary ? 'Generating summary…' : 'Generate summary'}
              </button>
              {summaryError && <p className="notice notice-negative" role="alert">{summaryError}</p>}
            </div>

            <div>
              {generatedSummary ? (
                <div style={{ padding: '16px', backgroundColor: 'var(--color-surface-sunken)', borderRadius: 'var(--radius-card)' }}>
                  <div className="panel-head">
                    <div>
                      <h3 className="panel-title" style={{ fontSize: '1.1rem' }}>{selectedMaterial?.title ?? 'Lecture summary'}</h3>
                      <span className="pill pill-neutral">AI-generated{summaryCached ? ' · Saved summary' : ''}</span>
                    </div>
                    <button onClick={handleCopySummary} className="btn btn-ghost btn-sm">
                      {copiedSummary ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                      <span aria-live="polite">{copiedSummary ? 'Copied' : 'Copy notes'}</span>
                    </button>
                  </div>

                  <p style={{ fontSize: '0.85rem', marginBottom: '14px', maxWidth: '72ch' }}>{generatedSummary.overview}</p>

                  <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '4px' }}>Key concepts</h4>
                  <ul style={{ paddingLeft: '18px', fontSize: '0.82rem', lineHeight: 1.55, marginBottom: '14px' }}>
                    {generatedSummary.key_concepts.map((item, idx) => (
                      <li key={idx} style={{ marginBottom: '4px' }}>{item}</li>
                    ))}
                  </ul>

                  <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '4px' }}>Main takeaways</h4>
                  <ul style={{ paddingLeft: '18px', fontSize: '0.82rem', lineHeight: 1.55, marginBottom: '14px' }}>
                    {generatedSummary.main_takeaways.map((item, idx) => (
                      <li key={idx} style={{ marginBottom: '4px' }}>{item}</li>
                    ))}
                  </ul>

                  {generatedSummary.important_definitions.length > 0 && (
                    <>
                      <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '6px' }}>Important definitions</h4>
                      <dl style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '8px' }}>
                        {generatedSummary.important_definitions.map((definition, idx) => (
                          <div key={idx} style={{ padding: '10px 12px', backgroundColor: 'var(--surface)', borderRadius: 'var(--radius-control)', fontSize: '0.78rem' }}>
                            {Object.entries(definition).map(([term, meaning]) => (
                              <div key={term}>
                                <dt style={{ fontWeight: 500 }}>{term}</dt>
                                <dd className="muted">{meaning}</dd>
                              </div>
                            ))}
                          </div>
                        ))}
                      </dl>
                    </>
                  )}
                  {generatedSummary.formulas_rules.length > 0 && (
                    <>
                      <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '4px' }}>Formulas and rules</h4>
                      <ul style={{ paddingLeft: '18px', fontSize: '0.82rem', lineHeight: 1.55 }}>
                        {generatedSummary.formulas_rules.map((item, idx) => <li key={idx}>{item}</li>)}
                      </ul>
                    </>
                  )}
                </div>
              ) : (
                <p style={{ padding: '16px', border: '1px dashed var(--control)', borderRadius: 'var(--radius-card)', color: 'var(--muted)', fontSize: '0.88rem' }}>
                  Select a published lecture PDF and choose <strong style={{ color: 'var(--text)', fontWeight: 500 }}>Generate summary</strong>. Existing AI-generated notes will load automatically.
                </p>
              )}
            </div>
          </div>
        </section>
      )}
    </div>
  );
};
