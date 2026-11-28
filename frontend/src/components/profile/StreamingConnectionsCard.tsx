import React, { useEffect, useState } from 'react';
import { BellRing, CheckCircle2, Link2, Send, ShieldCheck, Trash2 } from 'lucide-react';
import api, { type StreamingPlatformStatus } from '../../services/api';

export const StreamingConnectionsCard: React.FC = () => {
  const [platforms, setPlatforms] = useState<StreamingPlatformStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [webhookInput, setWebhookInput] = useState('');
  const [whatsappInput, setWhatsappInput] = useState('');
  const [otpInput, setOtpInput] = useState('');
  const [verificationToken, setVerificationToken] = useState<string | null>(null);
  const [pendingPhone, setPendingPhone] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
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
  const whatsapp = platforms.find((p) => p.platform_name === 'WHATSAPP');
  const upcomingApps = platforms.filter((p) => p.coming_soon);
  const connectedCount = [discord, whatsapp].filter((p) => p?.is_configured).length;

  const handleSaveDiscord = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!webhookInput.trim()) return;
    setBusyAction('DISCORD_SAVE');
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
      setBusyAction(null);
    }
  };

  const handleRequestWhatsAppOtp = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = whatsappInput.trim();
    if (!cleaned) return;
    setBusyAction('WHATSAPP_OTP');
    setFeedback(null);
    try {
      const res = await api.requestWhatsAppOtp(cleaned);
      setVerificationToken(res.verification_token);
      setPendingPhone(cleaned);
      setOtpInput('');
      setFeedback({ type: 'success', message: res.detail });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not send WhatsApp verification code',
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleVerifyWhatsApp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pendingPhone || !verificationToken || !otpInput.trim()) return;
    setBusyAction('WHATSAPP_VERIFY');
    setFeedback(null);
    try {
      const updated = await api.upsertStreamingPlatform('WHATSAPP', {
        destination_id: pendingPhone,
        is_enabled: true,
        otp_code: otpInput.trim(),
        verification_token: verificationToken,
      });
      setPlatforms((prev) => prev.map((p) => (p.platform_name === 'WHATSAPP' ? updated : p)));
      setWhatsappInput('');
      setOtpInput('');
      setVerificationToken(null);
      setPendingPhone(null);
      setFeedback({ type: 'success', message: 'WhatsApp number verified and connected securely.' });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not verify WhatsApp OTP code',
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleTestPlatform = async (platformName: 'DISCORD' | 'WHATSAPP') => {
    setBusyAction(`${platformName}_TEST`);
    setFeedback(null);
    try {
      const res = await api.testStreamingPlatform(platformName);
      setFeedback({ type: 'success', message: res.detail });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Test delivery failed',
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleDisconnectPlatform = async (platformName: 'DISCORD' | 'WHATSAPP', label: string) => {
    setBusyAction(`${platformName}_DELETE`);
    setFeedback(null);
    try {
      await api.deleteStreamingPlatform(platformName);
      await loadPlatforms();
      setFeedback({ type: 'success', message: `${label} disconnected.` });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : `Unable to disconnect ${label}`,
      });
    } finally {
      setBusyAction(null);
    }
  };

  const isBusy = loading || busyAction !== null;

  return (
    <div style={{ marginBottom: '1.5rem' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: '0.65rem' }}>
        <h4 style={{ fontSize: '1.05rem', fontFamily: 'var(--font-heading)', margin: 0, display: 'flex', alignItems: 'center', gap: '0.45rem' }}>
          <BellRing size={16} color="var(--color-accent-text)" />
          Connected Streaming Apps
        </h4>
        <span style={{ fontSize: '0.74rem', fontFamily: 'var(--font-display)', color: 'var(--color-muted-foreground)' }}>
          {connectedCount > 0 ? `${connectedCount} connected` : 'Not configured'}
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
          display: 'flex',
          flexDirection: 'column',
          gap: '0.95rem',
        }}
      >
        {/* Discord */}
        <div>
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
              disabled={isBusy}
            />
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
              <button type="submit" className="btn btn-primary btn-sm" disabled={isBusy || !webhookInput.trim()}>
                <Link2 size={13} />
                {busyAction === 'DISCORD_SAVE' ? 'Saving…' : discord?.is_configured ? 'Update webhook' : 'Connect Discord'}
              </button>

              {discord?.is_configured && (
                <>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleTestPlatform('DISCORD')} disabled={isBusy}>
                    <Send size={13} />
                    {busyAction === 'DISCORD_TEST' ? 'Sending…' : 'Send test'}
                  </button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => void handleDisconnectPlatform('DISCORD', 'Discord')} disabled={isBusy}>
                    <Trash2 size={13} />
                    Disconnect
                  </button>
                </>
              )}
            </div>
          </form>
        </div>

        {/* WhatsApp */}
        <div style={{ paddingTop: '0.85rem', borderTop: '1px solid var(--color-border)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
            <strong style={{ fontSize: '0.9rem', color: 'var(--color-foreground)' }}>WhatsApp</strong>
            {whatsapp?.is_configured ? (
              <span className="status-chip chip-verified" style={{ fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
                <CheckCircle2 size={12} />
                Verified
              </span>
            ) : (
              <span className="status-chip" style={{ fontSize: '0.72rem' }}>Not connected</span>
            )}
          </div>

          <p style={{ fontSize: '0.78rem', color: 'var(--color-muted-foreground)', margin: '0 0 0.7rem' }}>
            Enter your WhatsApp phone number in international format (e.g. +8801712345678). We will send a 6-digit OTP to verify it.
          </p>

          {whatsapp?.masked_destination && (
            <div style={{ fontSize: '0.76rem', color: 'var(--color-foreground)', marginBottom: '0.65rem', fontFamily: 'monospace' }}>
              Saved: {whatsapp.masked_destination}
            </div>
          )}

          {!verificationToken ? (
            <form onSubmit={handleRequestWhatsAppOtp} style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
              <input
                className="input"
                type="tel"
                value={whatsappInput}
                onChange={(e) => setWhatsappInput(e.target.value)}
                placeholder={whatsapp?.is_configured ? 'Enter a new WhatsApp number to replace…' : '+8801712345678'}
                disabled={isBusy}
              />
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                <button type="submit" className="btn btn-primary btn-sm" disabled={isBusy || !whatsappInput.trim()}>
                  <ShieldCheck size={13} />
                  {busyAction === 'WHATSAPP_OTP' ? 'Sending code…' : whatsapp?.is_configured ? 'Verify new number' : 'Send OTP code'}
                </button>

                {whatsapp?.is_configured && (
                  <>
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleTestPlatform('WHATSAPP')} disabled={isBusy}>
                      <Send size={13} />
                      {busyAction === 'WHATSAPP_TEST' ? 'Sending…' : 'Send test'}
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm" onClick={() => void handleDisconnectPlatform('WHATSAPP', 'WhatsApp')} disabled={isBusy}>
                      <Trash2 size={13} />
                      Disconnect
                    </button>
                  </>
                )}
              </div>
            </form>
          ) : (
            <form onSubmit={handleVerifyWhatsApp} style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
              <input
                className="input"
                type="text"
                inputMode="numeric"
                maxLength={6}
                value={otpInput}
                onChange={(e) => setOtpInput(e.target.value.replace(/\D/g, '').slice(0, 6))}
                placeholder="Enter 6-digit OTP code from WhatsApp"
                disabled={isBusy}
                required
              />
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
                <button type="submit" className="btn btn-primary btn-sm" disabled={isBusy || otpInput.trim().length !== 6}>
                  <CheckCircle2 size={13} />
                  {busyAction === 'WHATSAPP_VERIFY' ? 'Verifying…' : 'Verify & connect'}
                </button>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => {
                    setVerificationToken(null);
                    setPendingPhone(null);
                    setOtpInput('');
                  }}
                  disabled={isBusy}
                >
                  Cancel
                </button>
              </div>
            </form>
          )}
        </div>

        {upcomingApps.length > 0 && (
          <div style={{ paddingTop: '0.7rem', borderTop: '1px solid var(--color-border)', display: 'flex', flexWrap: 'wrap', gap: '0.45rem', alignItems: 'center' }}>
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
