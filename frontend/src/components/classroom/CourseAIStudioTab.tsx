import React, { useEffect, useState } from 'react';
import { Check, Copy, FilePlus2 } from 'lucide-react';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import type { IUserSession } from '../../types/auth';
import type { SecurityCheckResult } from '../../patterns/proxy';
import api, { type BackendTopic } from '../../services/api';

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
  const [slideDeck, setSlideDeck] = useState(`${course.code} Lecture 01-04: Software Architecture & Requirements`);
  const [isGeneratingSummary, setIsGeneratingSummary] = useState(false);
  const [generatedSummary, setGeneratedSummary] = useState<{
    overview: string;
    keyTakeaways: string[];
    definitions: Array<{ term: string; definition: string }>;
    examFocus: string[];
  } | null>(null);
  const [copiedSummary, setCopiedSummary] = useState(false);

  const syllabusOutline = topics
    .map((topic) => `${topic.topic_name}${topic.description ? `: ${topic.description}` : ''}`)
    .join('\n');

  useEffect(() => {
    if (!outlineEdited && syllabusOutline) setCourseOutline(syllabusOutline);
  }, [outlineEdited, syllabusOutline]);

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

  const handleGenerateSummary = () => {
    setIsGeneratingSummary(true);
    window.setTimeout(() => {
      setIsGeneratingSummary(false);
      setGeneratedSummary({
        overview: `Revision brief for ${course.code} from the slide deck "${slideDeck}", focused on the exam's learning objectives and structural design principles.`,
        keyTakeaways: [
          'Creational vs Structural Patterns: Factory and Prototype manage object creation; Proxy and Facade manage architectural composition and security.',
          'RBAC Security Proxy: Protects critical course assets (grades, quizzes, lecture plans) from unauthorized execution (HTTP 403 Forbidden).',
          'Academic Facade: Consolidates syllabus coverage, student roster, and automated attendance registers into a unified interface.',
          'Exam Weightage: 70% of midterm questions test UML diagrams, GoF structural patterns, and architectural trade-offs.',
        ],
        definitions: [
          { term: 'Proxy Pattern', definition: 'A structural pattern that provides a surrogate or placeholder to control and authenticate access to another resource.' },
          { term: 'Facade Pattern', definition: 'A pattern that provides a simplified, higher-level interface to a complex library or subsystem.' },
          { term: 'Prototype Pattern', definition: 'A pattern that allows cloning existing course objects without coupling code to their specific classes.' },
        ],
        examFocus: [
          'Be prepared to diagram Proxy vs Facade interactions using standard UML notation.',
          'Explain why separating Teacher, Student, CR, and Admin personas using the Factory Method pattern prevents privilege escalation.',
        ],
      });
    }, 350);
  };

  const handleCopySummary = () => {
    if (!generatedSummary) return;
    const text = `CLASS REVISION BRIEF: ${course.code} - ${slideDeck}\n\nOVERVIEW:\n${generatedSummary.overview}\n\nKEY TAKEAWAYS:\n${generatedSummary.keyTakeaways.map((k) => `• ${k}`).join('\n')}\n\nEXAM FOCUS:\n${generatedSummary.examFocus.map((f) => `• ${f}`).join('\n')}`;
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
                <span className="field-label">Slide deck</span>
                <select className="select" value={slideDeck} onChange={(e) => setSlideDeck(e.target.value)}>
                  <option value={`${course.code} Lecture 01-04: Software Architecture & Requirements`}>
                    {course.code} Lecture 01-04: Software Architecture &amp; Requirements
                  </option>
                  <option value={`${course.code} Lecture 05-08: GoF Creational & Structural Patterns`}>
                    {course.code} Lecture 05-08: GoF Creational &amp; Structural Patterns
                  </option>
                  <option value={`${course.code} Lecture 09-12: Behavioral Patterns & State Machines`}>
                    {course.code} Lecture 09-12: Behavioral Patterns &amp; State Machines
                  </option>
                  <option value={`${course.code} Lecture 13-15: Database Transactions & ACID Boundaries`}>
                    {course.code} Lecture 13-15: Database Transactions &amp; ACID Boundaries
                  </option>
                </select>
              </label>

              <button className="btn btn-primary" disabled={isGeneratingSummary} onClick={handleGenerateSummary} style={{ alignSelf: 'flex-start' }}>
                {isGeneratingSummary ? 'Summarising…' : 'Summarise deck'}
              </button>
            </div>

            <div>
              {generatedSummary ? (
                <div style={{ padding: '16px', backgroundColor: 'var(--color-surface-sunken)', borderRadius: 'var(--radius-card)' }}>
                  <div className="panel-head">
                    <h3 className="panel-title" style={{ fontSize: '1.1rem' }}>{slideDeck}</h3>
                    <button onClick={handleCopySummary} className="btn btn-ghost btn-sm">
                      {copiedSummary ? <Check size={14} aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
                      <span aria-live="polite">{copiedSummary ? 'Copied' : 'Copy notes'}</span>
                    </button>
                  </div>

                  <p style={{ fontSize: '0.85rem', marginBottom: '14px', maxWidth: '72ch' }}>{generatedSummary.overview}</p>

                  <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '4px' }}>Key takeaways</h4>
                  <ul style={{ paddingLeft: '18px', fontSize: '0.82rem', lineHeight: 1.55, marginBottom: '14px' }}>
                    {generatedSummary.keyTakeaways.map((item, idx) => (
                      <li key={idx} style={{ marginBottom: '4px' }}>{item}</li>
                    ))}
                  </ul>

                  <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '4px' }}>For the exam</h4>
                  <ul style={{ paddingLeft: '18px', fontSize: '0.82rem', lineHeight: 1.55, marginBottom: '14px' }}>
                    {generatedSummary.examFocus.map((f, idx) => (
                      <li key={idx} style={{ marginBottom: '4px' }}>{f}</li>
                    ))}
                  </ul>

                  <h4 style={{ fontFamily: 'var(--font-display)', fontSize: '0.82rem', marginBottom: '6px' }}>Terms</h4>
                  <dl style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))', gap: '8px' }}>
                    {generatedSummary.definitions.map((d, idx) => (
                      <div key={idx} style={{ padding: '10px 12px', backgroundColor: 'var(--surface)', borderRadius: 'var(--radius-control)', fontSize: '0.78rem' }}>
                        <dt style={{ fontWeight: 500 }}>{d.term}</dt>
                        <dd className="muted">{d.definition}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              ) : (
                <p style={{ padding: '16px', border: '1px dashed var(--control)', borderRadius: 'var(--radius-card)', color: 'var(--muted)', fontSize: '0.88rem' }}>
                  Pick a deck and choose <strong style={{ color: 'var(--text)', fontWeight: 500 }}>Summarise deck</strong>. Your notes appear here.
                </p>
              )}
            </div>
          </div>
        </section>
      )}
    </div>
  );
};
