import React, { useEffect, useState } from 'react';
import { BellRing, CheckCircle2, Link2, Send, Trash2 } from 'lucide-react';
import api, { type StreamingPlatformStatus } from '../../services/api';

export const StreamingConnectionsCard: React.FC = () => {
  const [platforms, setPlatforms] = useState<StreamingPlatformStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [webhookInput, setWebhookInput] = useState('');
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'error' | 'success'; message: string } | null>(null);

  const loadPlatforms = async () => {
    setLoading(true);
    try {
      const data = await api.listStreamingPlatforms();
      setPlatforms(data);
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Unable to load connected apps',
      });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadPlatforms();
  }, []);

  const discord = platforms.find((p) => p.platform_name === 'DISCORD');
  const upcomingApps = platforms.filter((p) => p.coming_soon);

  const handleSaveDiscord = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!webhookInput.trim()) return;
    setSaving(true);
    setFeedback(null);
    try {
      const updated = await api.upsertStreamingPlatform('DISCORD', {
        destination_id: webhookInput.trim(),
        is_enabled: true,
      });
      setPlatforms((prev) => prev.map((p) => (p.platform_name === 'DISCORD' ? updated : p)));
      setWebhookInput('');
      setFeedback({ type: 'success', message: 'Discord webhook saved securely.' });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not save Discord webhook',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleTestDiscord = async () => {
    setTesting(true);
    setFeedback(null);
    try {
      const res = await api.testStreamingPlatform('DISCORD');
      setFeedback({ type: 'success', message: res.detail });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Test delivery failed',
      });
    } finally {
      setTesting(false);
    }
  };

  const handleDisconnectDiscord = async () => {
    setSaving(true);
    setFeedback(null);
    try {
      await api.deleteStreamingPlatform('DISCORD');
      await loadPlatforms();
      setFeedback({ type: 'success', message: 'Discord disconnected.' });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Unable to disconnect Discord',
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div style={{ marginBottom: '1.5rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: '0.65rem' }}>
        <h4 style={{ fontSize: '1.05rem', fontFamily: 'var(--font-heading)', margin: 0, display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
          <BellRing size={16} color="var(--color-accent-text)" />
          Connected Streaming Apps
        </h4>
        <span style={{ fontSize: '0.74rem', fontFamily: 'var(--font-display)', color: 'var(--color-muted-foreground)' }}>
          {discord?.is_configured ? 'Discord connected' : 'Not configured'}
        </span>
      </div>

      {feedback && (
        <p className={`notice ${feedback.type === 'error' ? 'notice-negative' : 'notice-positive'}`} style={{ marginBottom: '0.75rem' }} role={feedback.type === 'error' ? 'alert' : 'status'}>
          {feedback.message}
        </p>
      )}

      <div
        style={{
          backgroundColor: 'var(--color-surface-sunken)',
          border: '1px solid var(--color-border)',
          borderRadius: '8px',
          padding: '0.95rem',
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
          <strong style={{ fontSize: '0.9rem', color: 'var(--color-foreground)' }}>Discord</strong>
          {discord?.is_configured ? (
            <span className="status-chip chip-verified" style={{ fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
              <CheckCircle2 size={12} />
              Connected
            </span>
          ) : (
            <span className="status-chip" style={{ fontSize: '0.72rem' }}>Not connected</span>
          )}
        </div>

        <p style={{ fontSize: '0.78rem', color: 'var(--color-muted-foreground)', margin: '0 0 0.7rem' }}>
          Paste a Discord Webhook URL from your server (Channel Settings → Integrations → Webhooks → Copy Webhook URL).
          Then enable Discord inside any enrolled course.
        </p>

        {discord?.masked_destination && (
          <div style={{ fontSize: '0.76rem', color: 'var(--color-foreground)', marginBottom: '0.65rem', fontFamily: 'monospace', wordBreak: 'break-all' }}>
            Saved: {discord.masked_destination}
          </div>
        )}

        <form onSubmit={handleSaveDiscord} style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
          <input
            className="input"
            type="url"
            value={webhookInput}
            onChange={(e) => setWebhookInput(e.target.value)}
            placeholder={discord?.is_configured ? 'Paste a new Discord Webhook URL to replace…' : 'https://discord.com/api/webhooks/...'}
            disabled={loading || saving}
          />
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
            <button type="submit" className="btn btn-primary btn-sm" disabled={loading || saving || !webhookInput.trim()}>
              <Link2 size={13} />
              {saving ? 'Saving…' : discord?.is_configured ? 'Update webhook' : 'Connect Discord'}
            </button>

            {discord?.is_configured && (
              <>
                <button type="button" className="btn btn-secondary btn-sm" onClick={handleTestDiscord} disabled={testing || saving}>
                  <Send size={13} />
                  {testing ? 'Sending…' : 'Send test'}
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={handleDisconnectDiscord} disabled={saving}>
                  <Trash2 size={13} />
                  Disconnect
                </button>
              </>
            )}
          </div>
        </form>

        {upcomingApps.length > 0 && (
          <div style={{ marginTop: '0.85rem', paddingTop: '0.7rem', borderTop: '1px solid var(--color-border)', display: 'flex', flexWrap: 'wrap', gap: '0.45rem', alignItems: 'center' }}>
            <span style={{ fontSize: '0.74rem', color: 'var(--color-muted-foreground)' }}>Coming soon:</span>
            {upcomingApps.map((app) => (
              <span key={app.platform_name} className="status-chip" style={{ fontSize: '0.7rem', opacity: 0.75 }}>
                {app.label}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};
