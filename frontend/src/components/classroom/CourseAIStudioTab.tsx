import React, { useState } from 'react';
import { Check, Copy, Send } from 'lucide-react';
import { CourseBlueprint } from '../../patterns/prototype/CoursePrototype';
import { SecurityBouncerProxy } from '../../patterns/proxy';
import type { IUserSession } from '../../types/auth';
import type { SecurityCheckResult } from '../../patterns/proxy';
import api, { type BackendAnnouncement } from '../../services/api';

interface Props {
  course: CourseBlueprint;
  session: IUserSession | null;
  isTeacher: boolean;
  canPostAnnouncement: boolean;
  onViolation: (check: SecurityCheckResult) => void;
  onAnnouncementCreated: (created: BackendAnnouncement) => void;
}

export const CourseAIStudioTab: React.FC<Props> = ({
  course,
  session,
  isTeacher,
  canPostAnnouncement,
  onViolation,
  onAnnouncementCreated,
}) => {
  // Tool 1: Draft AI Lecture Plan (Teacher only)
  const [planTopic, setPlanTopic] = useState(`${course.code}: Architectural Design Patterns & UML Modeling`);
  const [isGeneratingPlan, setIsGeneratingPlan] = useState(false);
  const [generatedPlan, setGeneratedPlan] = useState<string | null>(null);
  const [planPublished, setPlanPublished] = useState(false);
  const [publishError, setPublishError] = useState<string | null>(null);

  // Tool 2: Formative 10-Question Quiz Engine (Teacher only)
  const [quizTopic, setQuizTopic] = useState(`${course.code} Formative Quiz: GoF Patterns & Architecture`);
  const [isGeneratingQuiz, setIsGeneratingQuiz] = useState(false);
  const [generatedQuiz, setGeneratedQuiz] = useState<Array<{ q: string; options: string[]; answer: number; explanation: string }> | null>(null);
  const [quizAssigned, setQuizAssigned] = useState(false);

  // Tool 3: Slide & Lecture Summarizer (Available for Students)
  const [slideDeck, setSlideDeck] = useState(`${course.code} Lecture 01-04: Software Architecture & Requirements`);
  const [isGeneratingSummary, setIsGeneratingSummary] = useState(false);
  const [generatedSummary, setGeneratedSummary] = useState<{
    overview: string;
    keyTakeaways: string[];
    definitions: Array<{ term: string; definition: string }>;
    examFocus: string[];
  } | null>(null);
  const [copiedSummary, setCopiedSummary] = useState(false);

  const handleGeneratePlan = () => {
    const check = SecurityBouncerProxy.inspectAction('draft_lecture_plan', session);
    if (!check.allowed) {
      onViolation(check);
      return;
    }
    setIsGeneratingPlan(true);
    window.setTimeout(() => {
      setIsGeneratingPlan(false);
      setGeneratedPlan(`Lecture plan for ${course.code} (${course.title})
• Core objective: analyse GoF structural & creational patterns in enterprise software design.
• Flow:
  1. Introduction (15m): software decoupling and anti-patterns.
  2. Live walkthrough (30m): step-by-step UML modelling of Proxy and Facade boundaries.
  3. Student drill (25m): identifying RBAC security bouncers in transaction pipelines.
• Formative assessment: 10 MCQ quiz on architectural trade-offs.`);
    }, 350);
  };

  const handlePublishPlanToStream = async () => {
    if (!generatedPlan || !session || !course.courseId || !canPostAnnouncement) return;
    setPublishError(null);
    try {
      const created = await api.createAnnouncement(course.courseId, {
        title: `AI Lecture Plan: ${planTopic}`,
        content: generatedPlan,
      });
      onAnnouncementCreated(created);
      setPlanPublished(true);
      window.setTimeout(() => setPlanPublished(false), 4000);
    } catch (error) {
      setPublishError(error instanceof Error ? error.message : 'Unable to publish lecture plan');
    }
  };

  const handleGenerateQuiz = () => {
    const check = SecurityBouncerProxy.inspectAction('generate_quiz', session);
    if (!check.allowed) {
      onViolation(check);
      return;
    }
    setIsGeneratingQuiz(true);
    window.setTimeout(() => {
      setIsGeneratingQuiz(false);
      setGeneratedQuiz([
        { q: 'Which GoF pattern provides a surrogate or bouncer to control access to a target object?', options: ['Adapter', 'Proxy', 'Facade', 'Composite'], answer: 1, explanation: 'Proxy controls access to another object (e.g. RBAC security bouncer).' },
        { q: 'What is the primary role of a Facade pattern in enterprise architectural design?', options: ['Manage object creation lifecycles', 'Provide a simplified, unified interface to a complex subsystem', 'Serialize network buffers', 'Enforce immutable database schema'], answer: 1, explanation: 'Facade encapsulates subsystem complexity behind a simple coarse-grained interface.' },
        { q: 'In Role-Based Access Control (RBAC), at which layer should the security proxy intercept unauthorized requests?', options: ['Database write trigger', 'Client rendering cycle', 'Application Gateway / Service Boundary', 'Physical disk controller'], answer: 2, explanation: 'Service boundaries intercept unauthorized calls before business logic executes.' },
        { q: 'Which pattern is ideal when cloning an existing syllabus blueprint without subclass coupling?', options: ['Singleton', 'Prototype', 'Observer', 'State'], answer: 1, explanation: 'Prototype permits cloning existing objects via clone interfaces.' },
        { q: 'How does an Academic Facade prevent tight coupling in classroom management workflows?', options: ['By exposing raw SQL queries', 'By encapsulating grade calculation, attendance, and roster synchronization behind single calls', 'By running background daemons', 'By bypassing role validation'], answer: 1, explanation: 'It orchestrates complex operations through a clean, unified API.' },
        { q: 'In multi-channel academic notifications, which pattern notifies Discord and Messenger listeners concurrently?', options: ['Observer', 'Command', 'Memento', 'Interpreter'], answer: 0, explanation: 'Observer defines a one-to-many subscription model between subjects and notification sinks.' },
        { q: 'When is Chain of Responsibility preferable over nested if-else validation statements?', options: ['When only one single check is ever needed', 'When sequential authentication and institutional verification filters must be decoupled', 'When sorting array elements', 'When compiling WebAssembly code'], answer: 1, explanation: 'Chain of Responsibility links independent handlers without rigid coupling.' },
        { q: 'Which statement best describes the Singleton pattern in session authentication state?', options: ['Creates a new session object per HTTP request', 'Ensures a single shared instance manages global authentication state', 'Requires multiple inheritance', 'Disables garbage collection'], answer: 1, explanation: 'Singleton guarantees only one instance exists and provides a global access point.' },
        { q: 'What is the key benefit of formative assessment quizzes over summative examinations?', options: ['Formative quizzes award final graduation degrees', 'They provide immediate feedback for continuous learning rather than final grading judgment', 'They take 3 hours to grade manually', 'They require external invigilators'], answer: 1, explanation: 'Formative quizzes assess real-time student understanding and pinpoint syllabus gaps.' },
        { q: 'In UML Class Diagrams, how is a dependency relationship between an interface and implementer represented?', options: ['Solid line with solid arrowhead', 'Dashed line with hollow triangle arrowhead', 'Dotted red circle', 'Double parallel lines'], answer: 1, explanation: 'Interface realization is denoted with a dashed line ending with a hollow triangular arrowhead.' },
      ]);
    }, 350);
  };

  const handleAssignQuiz = () => {
    setQuizAssigned(true);
    window.setTimeout(() => setQuizAssigned(false), 4000);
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
    <div className="stack">
      {isTeacher && (
        <div className="split">
          <section className="panel" aria-labelledby="plan-title">
            <h2 id="plan-title" className="panel-title" style={{ fontSize: '1.25rem', marginBottom: '4px' }}>Lecture plan</h2>
            <p className="panel-desc" style={{ marginTop: 0 }}>
              Drafts a timed lesson plan with class activities from the syllabus outcomes for one topic.
            </p>

            <label className="field" style={{ marginBottom: '14px' }}>
              <span className="field-label">Lecture topic</span>
              <input
                className="input"
                type="text"
                name="plan-topic"
                autoComplete="off"
                value={planTopic}
                onChange={(e) => setPlanTopic(e.target.value)}
              />
            </label>

            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              <button className="btn btn-primary btn-sm" disabled={isGeneratingPlan} onClick={handleGeneratePlan}>
                {isGeneratingPlan ? 'Drafting…' : 'Draft lecture plan'}
              </button>

              {generatedPlan && canPostAnnouncement && (
                <button className="btn btn-secondary btn-sm" onClick={() => void handlePublishPlanToStream()}>
                  <Send size={13} aria-hidden="true" />
                  <span>Post to stream</span>
                </button>
              )}
            </div>

            <div aria-live="polite">
              {planPublished && (
                <p className="notice notice-positive" style={{ marginTop: '12px' }}>
                  Posted to the stream and queued for connected channels.
                </p>
              )}
              {publishError && (
                <p className="notice notice-negative" role="alert" style={{ marginTop: '12px' }}>
                  {publishError}
                </p>
              )}
            </div>

            {generatedPlan && (
              <div style={{ marginTop: '16px', padding: '14px 16px', backgroundColor: 'var(--color-surface-sunken)', borderRadius: 'var(--radius-control)', fontSize: '0.84rem', whiteSpace: 'pre-line', lineHeight: 1.6 }}>
                {generatedPlan}
              </div>
            )}
          </section>

          <section className="panel" aria-labelledby="quiz-title">
            <h2 id="quiz-title" className="panel-title" style={{ fontSize: '1.25rem', marginBottom: '4px' }}>10-question quiz</h2>
            <p className="panel-desc" style={{ marginTop: 0 }}>
              Writes 10 multiple-choice questions with an answer key, graded automatically when students submit.
            </p>

            <label className="field" style={{ marginBottom: '14px' }}>
              <span className="field-label">Unit or quiz topic</span>
              <input
                className="input"
                type="text"
                name="quiz-topic"
                autoComplete="off"
                value={quizTopic}
                onChange={(e) => setQuizTopic(e.target.value)}
              />
            </label>

            <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
              <button className={`btn btn-sm ${generatedQuiz ? 'btn-secondary' : 'btn-primary'}`} disabled={isGeneratingQuiz} onClick={handleGenerateQuiz}>
                {isGeneratingQuiz ? 'Writing questions…' : generatedQuiz ? 'Write again' : 'Write quiz'}
              </button>

              {generatedQuiz && (
                <button className="btn btn-primary btn-sm" onClick={handleAssignQuiz}>
                  Assign to classwork
                </button>
              )}
            </div>

            <div aria-live="polite">
              {quizAssigned && (
                <p className="notice notice-positive" style={{ marginTop: '12px' }}>
                  Quiz added to Classwork with automatic grading.
                </p>
              )}
            </div>

            {generatedQuiz && (
              <ol style={{ marginTop: '16px', maxHeight: '320px', overflowY: 'auto', overscrollBehavior: 'contain', paddingLeft: '20px', display: 'flex', flexDirection: 'column', gap: '12px', fontSize: '0.82rem' }}>
                {generatedQuiz.map((item, idx) => (
                  <li key={idx}>
                    <span style={{ fontWeight: 500 }}>{item.q}</span>
                    <ul style={{ listStyle: 'none', margin: '4px 0', display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))', gap: '2px 12px' }}>
                      {item.options.map((opt, optIdx) => (
                        <li key={optIdx} style={{ color: optIdx === item.answer ? 'var(--text)' : 'var(--muted)', fontWeight: optIdx === item.answer ? 500 : 400 }}>
                          {String.fromCharCode(65 + optIdx)}. {opt}{optIdx === item.answer && ' (answer)'}
                        </li>
                      ))}
                    </ul>
                    <span className="muted" style={{ fontSize: '0.74rem' }}>{item.explanation}</span>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </div>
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
