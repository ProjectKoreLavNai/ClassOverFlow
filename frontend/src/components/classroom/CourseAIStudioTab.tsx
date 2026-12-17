import React, { useEffect, useState } from 'react';
import { Check, Copy, FilePlus2 } from 'lucide-react';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import type { IUserSession } from '../../types/auth';
import type { SecurityCheckResult } from '../../patterns/proxy';
import api, {
  type BackendLectureSummary,
  type BackendMaterial,
  type BackendTopic,
} from '../../services/api';

interface Props {
  course: CourseBlueprint;
  session: IUserSession | null;
  isTeacher: boolean;
  topics: BackendTopic[];
  onTopicCreated: (topic: BackendTopic) => void;
  onViolation: (check: SecurityCheckResult) => void;
}

export const CourseAIStudioTab: React.FC<Props> = ({
  course,
  session,
  isTeacher,
  topics,
  onTopicCreated,
  onViolation,
}) => {
  const [planTopic, setPlanTopic] = useState(`${course.code}: Lecture plan`);
  const [courseOutline, setCourseOutline] = useState(() => topics
    .map((topic) => `${topic.topic_name}${topic.description ? `: ${topic.description}` : ''}`)
    .join('\n'));
  const [outlineEdited, setOutlineEdited] = useState(false);
  const [weightagePct, setWeightagePct] = useState('10');
  const [isGeneratingPlan, setIsGeneratingPlan] = useState(false);
  const [generatedPlan, setGeneratedPlan] = useState<string | null>(null);
  const [isAddingToSyllabus, setIsAddingToSyllabus] = useState(false);
  const [planAdded, setPlanAdded] = useState(false);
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

  const syllabusOutline = topics
    .map((topic) => `${topic.topic_name}${topic.description ? `: ${topic.description}` : ''}`)
    .join('\n');
  const selectedMaterial = materials.find((item) => item.material_id === selectedMaterialId) ?? null;

  useEffect(() => {
    if (!outlineEdited && syllabusOutline) setCourseOutline(syllabusOutline);
  }, [outlineEdited, syllabusOutline]);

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

  const handleGeneratePlan = () => {
    if (!courseOutline.trim()) {
      setPlanError('Add a course outline before drafting the lecture plan.');
      return;
    }
    const check = SecurityBouncerProxy.inspectAction('draft_lecture_plan', session);
    if (!check.allowed) {
      onViolation(check);
      return;
    }
    setPlanError(null);
    setPlanNotice(null);
    setPlanAdded(false);
    setOutlineEdited(true);
    setIsGeneratingPlan(true);
    window.setTimeout(() => {
      setIsGeneratingPlan(false);
      const outlinePoints = courseOutline.split('\n').map((line) => line.trim()).filter(Boolean);
      setGeneratedPlan([
        `Lecture plan: ${planTopic.trim() || course.title}`,
        '',
        'Course outline',
        ...outlinePoints.map((line) => `• ${line}`),
        '',
        'Learning goals',
        ...outlinePoints.slice(0, 3).map((line) => `• Explain and apply ${line.replace(/^[•\-\s]+/, '')}.`),
        '',
        'Lesson flow',
        '• Opening review and learning goals (10 min)',
        '• Guided explanation with examples (25 min)',
        '• Student practice and discussion (20 min)',
        '• Recap and a short check for understanding (10 min)',
      ].join('\n'));
    }, 350);
  };

  const handleAddPlanToSyllabus = async () => {
    const parsedWeight = Number(weightagePct);
    if (!generatedPlan || !course.courseId) return;
    if (!planTopic.trim()) {
      setPlanError('Add a topic name before saving this plan to the syllabus.');
      return;
    }
    if (!Number.isFinite(parsedWeight) || parsedWeight < 0 || parsedWeight > 100) {
      setPlanError('Weight must be between 0 and 100.');
      return;
    }
    setIsAddingToSyllabus(true);
    setPlanError(null);
    setPlanNotice(null);
    try {
      const created = await api.createTopic(course.courseId, {
        topic_name: planTopic.trim(),
        description: generatedPlan.trim(),
        weightage_pct: parsedWeight,
      });
      onTopicCreated(created);
      setPlanAdded(true);
      setPlanNotice(`“${created.topic_name}” was added to the syllabus.`);
    } catch (error) {
      setPlanError(error instanceof Error ? error.message : 'Unable to add this plan to the syllabus.');
    } finally {
      setIsAddingToSyllabus(false);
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
              <p className="panel-desc">Add or edit the course outline, draft a lesson plan, then save it as a syllabus topic.</p>
            </div>
            {generatedPlan && <span className="pill pill-neutral">Draft</span>}
          </div>

          <div className="lecture-plan-inputs">
            <label className="field">
              <span className="field-label">Course outline</span>
              <textarea
                className="textarea"
                value={courseOutline}
                onChange={(event) => {
                  setCourseOutline(event.target.value);
                  setOutlineEdited(true);
                  setPlanAdded(false);
                }}
                placeholder="Paste the course outline or learning outcomes…"
                rows={5}
              />
            </label>
            <div className="lecture-plan-options">
              <label className="field">
                <span className="field-label">Syllabus topic name</span>
                <input className="input" type="text" value={planTopic} onChange={(event) => {
                  setPlanTopic(event.target.value);
                  setPlanAdded(false);
                }} maxLength={200} />
              </label>
              <label className="field">
                <span className="field-label">Weight</span>
                <span className="input-suffixed">
                  <input className="input num" type="number" min="0" max="100" step="0.1" value={weightagePct} onChange={(event) => {
                    setWeightagePct(event.target.value);
                    setPlanAdded(false);
                  }} />
                  <span className="input-suffix" aria-hidden="true">%</span>
                </span>
              </label>
            </div>
          </div>

          <div className="lecture-plan-actions">
            <button className="btn btn-primary btn-sm" disabled={isGeneratingPlan} onClick={handleGeneratePlan}>
              {isGeneratingPlan ? 'Drafting…' : generatedPlan ? 'Regenerate plan' : 'Draft lecture plan'}
            </button>
            {generatedPlan && (
              <button className="btn btn-secondary btn-sm" disabled={isAddingToSyllabus || planAdded} onClick={() => void handleAddPlanToSyllabus()}>
                <FilePlus2 size={14} aria-hidden="true" />
                {isAddingToSyllabus ? 'Adding…' : planAdded ? 'Added to syllabus' : 'Add to syllabus'}
              </button>
            )}
          </div>

          {planError && <p className="notice notice-negative" role="alert">{planError}</p>}
          {planNotice && <p className="notice notice-positive" role="status">{planNotice}</p>}
          {generatedPlan && (
            <label className="field lecture-plan-output">
              <span className="field-label">Review and edit the lecture plan</span>
              <textarea className="textarea" value={generatedPlan} onChange={(event) => {
                setGeneratedPlan(event.target.value);
                setPlanAdded(false);
              }} rows={12} />
            </label>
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
