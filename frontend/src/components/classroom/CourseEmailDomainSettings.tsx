import React, { useEffect, useState } from 'react';
import api from '../../services/api';

interface Props {
  courseId: number;
}

export const CourseEmailDomainSettings: React.FC<Props> = ({ courseId }) => {
  const [enabled, setEnabled] = useState(false);
  const [domainsText, setDomainsText] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [message, setMessage] = useState<{ error: boolean; text: string } | null>(null);

  useEffect(() => {
    let active = true;
    api.getCourse(courseId)
      .then((course) => {
        if (!active) return;
        setEnabled(course.email_domain_restriction_enabled ?? false);
        setDomainsText((course.allowed_email_domains ?? []).join(', '));
        setHasLoaded(true);
      })
      .catch((error: unknown) => {
        if (active) {
          setMessage({
            error: true,
            text: error instanceof Error ? error.message : 'Unable to load course email restrictions.',
          });
        }
      })
      .finally(() => {
        if (active) setIsLoading(false);
      });
    return () => { active = false; };
  }, [courseId]);

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setIsSaving(true);
    setMessage(null);
    const domains = domainsText.split(',').map((domain) => domain.trim()).filter(Boolean);
    try {
      await api.updateCourse(courseId, {
        email_domain_restriction_enabled: enabled,
        allowed_email_domains: domains,
      });
      setDomainsText(domains.join(', '));
      setMessage({ error: false, text: 'Course email restriction saved.' });
    } catch (error) {
      setMessage({
        error: true,
        text: error instanceof Error ? error.message : 'Unable to save course email restrictions.',
      });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <section className="panel" aria-labelledby="course-email-domain-title">
      <div className="panel-head">
        <div>
          <h2 id="course-email-domain-title" className="panel-title">Enrollment email domains</h2>
          <p className="panel-note">Students must verify an exact matching email domain to join.</p>
        </div>
      </div>
      {message && (
        <p className={`notice ${message.error ? 'notice-negative' : 'notice-positive'}`} role={message.error ? 'alert' : 'status'}>
          {message.text}
        </p>
      )}
      {!hasLoaded ? (
        <p className="muted">{isLoading ? 'Loading course settings…' : 'Course settings could not be loaded.'}</p>
      ) : (
        <form onSubmit={save} style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
          <label style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) => setEnabled(event.target.checked)}
            />
            <span>Restrict enrollment by verified email domain</span>
          </label>
          <label className="field">
            <span className="field-label">Allowed domains (comma-separated, up to 10)</span>
            <input
              className="input"
              type="text"
              value={domainsText}
              onChange={(event) => setDomainsText(event.target.value)}
              placeholder="university.edu, department.edu"
              maxLength={2600}
              disabled={isSaving}
            />
          </label>
          <button type="submit" className="btn btn-secondary btn-sm" disabled={isSaving}>
            {isSaving ? 'Saving…' : 'Save enrollment restriction'}
          </button>
        </form>
      )}
    </section>
  );
};
