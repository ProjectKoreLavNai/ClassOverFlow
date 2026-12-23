import React, { useEffect, useState } from 'react';
import { BellRing, CheckCircle2, ExternalLink, Link2, Send, Trash2 } from 'lucide-react';
import api, { type StreamingPlatformStatus, type TelegramLinkResponse, type WhatsAppLinkResponse } from '../../services/api';

export const StreamingConnectionsCard: React.FC = () => {
  const [platforms, setPlatforms] = useState<StreamingPlatformStatus[]>([]);
  const [loading, setLoading] = useState(true);
  const [webhookInput, setWebhookInput] = useState('');
  const [telegramLink, setTelegramLink] = useState<TelegramLinkResponse | null>(null);
  const [whatsappLink, setWhatsAppLink] = useState<WhatsAppLinkResponse | null>(null);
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
  const telegram = platforms.find((p) => p.platform_name === 'TELEGRAM');
  const whatsapp = platforms.find((p) => p.platform_name === 'WHATSAPP');
  const upcomingApps = platforms.filter((p) => p.coming_soon);
  const connectedCount = [discord, telegram, whatsapp].filter((p) => p?.is_configured).length;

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

  const handleStartTelegramLink = async () => {
    setBusyAction('TELEGRAM_LINK');
    setFeedback(null);
    try {
      const data = await api.createTelegramLink();
      setTelegramLink(data);
      setFeedback({ type: 'success', message: data.detail });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not generate Telegram link',
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleVerifyTelegram = async () => {
    if (!telegramLink) return;
    setBusyAction('TELEGRAM_VERIFY');
    setFeedback(null);
    try {
      const updated = await api.verifyTelegramLink(telegramLink.verification_token);
      setPlatforms((prev) => prev.map((p) => (p.platform_name === 'TELEGRAM' ? updated : p)));
      setTelegramLink(null);
      setFeedback({ type: 'success', message: 'Telegram connected! Check your Telegram bot chat for confirmation.' });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not verify Telegram link',
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleStartWhatsAppLink = async () => {
    setBusyAction('WHATSAPP_LINK');
    setFeedback(null);
    try {
      const data = await api.createWhatsAppLink();
      setWhatsAppLink(data);
      setFeedback({ type: 'success', message: data.detail });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not generate WhatsApp link',
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleVerifyWhatsApp = async () => {
    if (!whatsappLink) return;
    setBusyAction('WHATSAPP_VERIFY');
    setFeedback(null);
    try {
      const updated = await api.verifyWhatsAppLink(whatsappLink.verification_token);
      setPlatforms((prev) => prev.map((p) => (p.platform_name === 'WHATSAPP' ? updated : p)));
      setWhatsAppLink(null);
      setFeedback({ type: 'success', message: 'WhatsApp connected. Use Send test to check delivery.' });
    } catch (err) {
      setFeedback({
        type: 'error',
        message: err instanceof Error ? err.message : 'Could not verify WhatsApp link',
      });
    } finally {
      setBusyAction(null);
    }
  };

  const handleTestPlatform = async (platformName: 'DISCORD' | 'TELEGRAM' | 'WHATSAPP') => {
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

  const handleDisconnectPlatform = async (platformName: 'DISCORD' | 'TELEGRAM' | 'WHATSAPP', label: string) => {
    setBusyAction(`${platformName}_DELETE`);
    setFeedback(null);
    try {
      await api.deleteStreamingPlatform(platformName);
      if (platformName === 'TELEGRAM') setTelegramLink(null);
      if (platformName === 'WHATSAPP') setWhatsAppLink(null);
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

        {/* Telegram */}
        <div style={{ paddingTop: '0.85rem', borderTop: '1px solid var(--color-border)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
            <strong style={{ fontSize: '0.9rem', color: 'var(--color-foreground)' }}>Telegram</strong>
            {telegram?.is_configured ? (
              <span className="status-chip chip-verified" style={{ fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
                <CheckCircle2 size={12} />
                Connected
              </span>
            ) : (
              <span className="status-chip" style={{ fontSize: '0.72rem' }}>Not connected</span>
            )}
          </div>

          <p style={{ fontSize: '0.78rem', color: 'var(--color-muted-foreground)', margin: '0 0 0.7rem' }}>
            Link your personal Telegram account in 2 clicks: open the ClassOverFlow bot, tap <strong>Start</strong>, then click <strong>Verify connection</strong>.
          </p>

          {telegram?.masked_destination && (
            <div style={{ fontSize: '0.76rem', color: 'var(--color-foreground)', marginBottom: '0.65rem', fontFamily: 'monospace' }}>
              Saved Chat ID: {telegram.masked_destination}
            </div>
          )}

          {!telegramLink ? (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleStartTelegramLink()} disabled={isBusy}>
                <Link2 size={13} />
                {busyAction === 'TELEGRAM_LINK' ? 'Preparing link…' : telegram?.is_configured ? 'Relink Telegram' : 'Connect Telegram'}
              </button>

              {telegram?.is_configured && (
                <>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleTestPlatform('TELEGRAM')} disabled={isBusy}>
                    <Send size={13} />
                    {busyAction === 'TELEGRAM_TEST' ? 'Sending…' : 'Send test'}
                  </button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => void handleDisconnectPlatform('TELEGRAM', 'Telegram')} disabled={isBusy}>
                    <Trash2 size={13} />
                    Disconnect
                  </button>
                </>
              )}
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', alignItems: 'center' }}>
                <a
                  href={telegramLink.deep_link_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn btn-secondary btn-sm"
                >
                  <ExternalLink size={13} />
                  1. Open @{telegramLink.bot_username}
                </a>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleVerifyTelegram()} disabled={isBusy}>
                  <CheckCircle2 size={13} />
                  {busyAction === 'TELEGRAM_VERIFY' ? 'Verifying…' : '2. Verify connection'}
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setTelegramLink(null)} disabled={isBusy}>
                  Cancel
                </button>
              </div>
              <span style={{ fontSize: '0.74rem', color: 'var(--color-muted-foreground)' }}>
                After tapping <strong>Start</strong> in Telegram, return here and click <strong>Verify connection</strong>.
              </span>
            </div>
          )}
        </div>

        {/* WhatsApp */}
        {whatsapp?.supported && <div style={{ paddingTop: '0.85rem', borderTop: '1px solid var(--color-border)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
            <strong style={{ fontSize: '0.9rem', color: 'var(--color-foreground)' }}>WhatsApp</strong>
            {whatsapp?.is_configured ? (
              <span className="status-chip chip-verified" style={{ fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
                <CheckCircle2 size={12} />
                Connected
              </span>
            ) : (
              <span className="status-chip" style={{ fontSize: '0.72rem' }}>Not connected</span>
            )}
          </div>

          <p style={{ fontSize: '0.78rem', color: 'var(--color-muted-foreground)', margin: '0 0 0.7rem' }}>
            Open WhatsApp, send the prepared message from your own number, then click <strong>Verify connection</strong>.
          </p>

          {whatsapp?.masked_destination && (
            <div style={{ fontSize: '0.76rem', color: 'var(--color-foreground)', marginBottom: '0.65rem', fontFamily: 'monospace' }}>
              Saved number: {whatsapp.masked_destination}
            </div>
          )}

          {!whatsappLink ? (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem' }}>
              <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleStartWhatsAppLink()} disabled={isBusy}>
                <Link2 size={13} />
                {busyAction === 'WHATSAPP_LINK' ? 'Preparing link…' : whatsapp?.is_configured ? 'Relink WhatsApp' : 'Connect WhatsApp'}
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
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.55rem' }}>
              <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.5rem', alignItems: 'center' }}>
                <a
                  href={whatsappLink.deep_link_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn btn-secondary btn-sm"
                >
                  <ExternalLink size={13} />
                  1. Open WhatsApp
                </a>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleVerifyWhatsApp()} disabled={isBusy}>
                  <CheckCircle2 size={13} />
                  {busyAction === 'WHATSAPP_VERIFY' ? 'Verifying…' : '2. Verify connection'}
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setWhatsAppLink(null)} disabled={isBusy}>
                  Cancel
                </button>
              </div>
              <span style={{ fontSize: '0.74rem', color: 'var(--color-muted-foreground)' }}>
                After sending the message in WhatsApp, return here and click <strong>Verify connection</strong>.
              </span>
            </div>
          )}
        </div>}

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
