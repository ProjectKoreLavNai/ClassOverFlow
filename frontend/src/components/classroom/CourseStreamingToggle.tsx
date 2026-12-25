import React, { useEffect, useState } from 'react';
import { BellRing } from 'lucide-react';
import api, { type CourseStreamingPreference } from '../../services/api';

interface Props {
  courseId: number;
}

export const CourseStreamingToggle: React.FC<Props> = ({ courseId }) => {
  const [prefs, setPrefs] = useState<CourseStreamingPreference[]>([]);
  const [loading, setLoading] = useState(true);
  const [savingPlatform, setSavingPlatform] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    api.listCourseStreamingPreferences(courseId)
      .then((data) => {
        if (active) setPrefs(data.filter((pref) => pref.supported));
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : 'Unable to load streaming preferences');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [courseId]);

  const handleToggle = async (pref: CourseStreamingPreference) => {
    setSavingPlatform(pref.platform_name);
    setError(null);
    setFeedback(null);
    const show = (isEnabled: boolean) => setPrefs((prev) => prev.map((item) => (
      item.platform_name === pref.platform_name ? { ...item, is_enabled: isEnabled } : item
    )));
    // Move the switch at once; the server's answer confirms it or puts it back.
    show(!pref.is_enabled);
    try {
      const updated = await api.updateCourseStreamingPreference(courseId, {
        platform_name: pref.platform_name,
        is_enabled: !pref.is_enabled,
      });
      setPrefs((prev) => prev.map((item) => (item.platform_name === updated.platform_name ? updated : item)));
      setFeedback(
        updated.is_enabled
          ? `${updated.label} streaming enabled for this course.`
          : `${updated.label} streaming paused for this course.`
      );
    } catch (err) {
      show(pref.is_enabled);
      setError(err instanceof Error ? err.message : 'Unable to update streaming preference');
    } finally {
      setSavingPlatform(null);
    }
  };

  const hasUnlinked = prefs.some((p) => !p.is_connected);

  return (
    <section className="panel" aria-labelledby="course-streaming-title">
      <h2 id="course-streaming-title" className="panel-title" style={{ marginBottom: '4px', display: 'flex', alignItems: 'center', gap: '6px' }}>
        <BellRing size={15} />
        Stream alerts
      </h2>
      <p className="muted" style={{ fontSize: '0.8rem', margin: '0 0 10px' }}>
        Get course announcements, published assignments, and MCQ quizzes in your personal app. Email
        sends announcements and class notices to your account's address.
      </p>

      {error && <p className="notice notice-negative" role="alert" style={{ marginBottom: '8px' }}>{error}</p>}
      {feedback && <p className="notice notice-positive" role="status" style={{ marginBottom: '8px' }}>{feedback}</p>}

      {loading ? (
        <p className="muted" style={{ fontSize: '0.8rem', margin: 0 }}>Loading apps…</p>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: '8px' }}>
          {prefs.map((pref) => (
            <label
              key={pref.platform_name}
              className="check"
              style={{ justifyContent: 'space-between' }}
            >
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '8px' }}>
                <input
                  type="checkbox"
                  role="switch"
                  className="switch"
                  aria-busy={savingPlatform === pref.platform_name}
                  checked={pref.is_enabled}
                  disabled={savingPlatform === pref.platform_name || (!pref.is_connected && !pref.is_enabled)}
                  onChange={() => void handleToggle(pref)}
                />
                <span>{pref.label}</span>
              </span>
              {!pref.is_connected && (
                <span className="status-chip" style={{ fontSize: '0.75rem' }}>Not linked</span>
              )}
            </label>
          ))}

          {hasUnlinked && (
            <p className="muted" style={{ fontSize: '0.75rem', margin: '4px 0 0' }}>
              Open your Profile (top right) to connect unlinked apps first.
            </p>
          )}
        </div>
      )}
    </section>
  );
};
