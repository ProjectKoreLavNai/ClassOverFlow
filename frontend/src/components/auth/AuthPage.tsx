import React, { useEffect, useState } from 'react';
import { Eye, EyeOff, ArrowRight, ArrowLeft } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';
import type { AcademicRole, FilterResult } from '../../types/auth';
import { BrandMark } from '../layout/BrandMark';
import { getPersonTint } from '../../utils/courseTheme';
import { ForgotPasswordForm } from './ForgotPasswordForm';
import { DEMO_ACCOUNTS, DEMO_ENABLED, DEMO_PASSWORD } from '../../config/demoAccounts';
import { useRetryCountdown } from '../../utils/useRetryCountdown';
import { GlideGroup } from '../ui/GlideGroup';

const FEATURES = [
  ['Course stream', 'Announcements that can also reach students on Discord, Telegram and email.'],
  ['Syllabus coverage', 'Tick off topics as they are taught; students see what is left before the exam.'],
  ['Attendance & gradebook', 'Daily attendance with the 75% minimum flagged, plus a separate course gradebook.'],
  ['AI studio', 'Lecture plans and quizzes for teachers, revision notes from slides for students.'],
];

const RECOVERY_FEATURES = [
  ['Saved on the server only', 'Your new password goes straight to the ClassOverflow server. Nothing is kept in this browser.'],
  ['Same rules as sign-up', 'At least 8 characters, with upper- and lower-case letters and a number.'],
  ['Department helpdesk', 'In emergency lockouts, CRs and faculty staff can verify your identity.'],
];

export const AuthPage: React.FC<{ initialMode?: 'signin' | 'register' }> = ({ initialMode = 'signin' }) => {
  const {
    login,
    register,
    sendRegistrationVerification,
    verifyRegistrationEmail,
    switchPersona,
  } = useAuth();
  const [mode, setMode] = useState<'signin' | 'register' | 'forgot' | 'verify'>(initialMode);

  // Arriving from a link far down the home page keeps its scroll position otherwise.
  // Braces matter: scrollTo returns a promise in newer browsers, which is not an effect cleanup.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);

  // Sign In State. Development builds start on the demo teacher; production starts empty.
  const firstDemo = DEMO_ACCOUNTS[0];
  const [signInEmail, setSignInEmail] = useState(firstDemo?.email ?? '');
  const [signInPassword, setSignInPassword] = useState(firstDemo ? DEMO_PASSWORD : '');
  const [showSignInPassword, setShowSignInPassword] = useState(false);
  const [selectedDemoRole, setSelectedDemoRole] = useState<AcademicRole | null>(firstDemo?.role ?? null);
  const retry = useRetryCountdown();

  // Register State
  const [regFullName, setRegFullName] = useState('');
  const [regUsername, setRegUsername] = useState('');
  const [regEmail, setRegEmail] = useState('');
  const [regPhone, setRegPhone] = useState('');
  const [regRole, setRegRole] = useState<AcademicRole>('student');
  const [regPassword, setRegPassword] = useState('');
  const [regConfirmPassword, setRegConfirmPassword] = useState('');
  const [verificationEmail, setVerificationEmail] = useState('');
  const [verificationOtp, setVerificationOtp] = useState('');
  const [showRegPassword, setShowRegPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Feedback banner
  const [feedback, setFeedback] = useState<{ type: 'error' | 'success' | 'info'; message: string } | null>(null);

  const showFailure = (res: FilterResult) => {
    if (res.success) return;
    if (res.retryAfter) {
      // The countdown on the button carries the wait; the notice says why.
      retry.start(res.retryAfter);
      setFeedback({ type: 'error', message: 'Too many sign-in attempts. Wait for the timer on the button, then try again.' });
      return;
    }
    setFeedback({ type: 'error', message: res.message });
  };

  const handleSignIn = async (e: React.FormEvent) => {
    e.preventDefault();
    if (retry.isWaiting) return;
    setFeedback(null);
    setIsSubmitting(true);
    try {
      showFailure(await login(signInEmail, signInPassword));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);

    if (!/^[\p{L}][\p{L}\p{M} .'-]*$/u.test(regFullName)) {
      setFeedback({ type: 'error', message: 'Full name must start with a letter and contain only letters, spaces, hyphens, apostrophes, or periods.' });
      return;
    }

    if (/\s/.test(regUsername)) {
      setFeedback({ type: 'error', message: 'Username cannot contain spaces.' });
      return;
    }

    if (!/^(?:01[3-9][0-9]{8}|\+8801[3-9][0-9]{8})$/.test(regPhone)) {
      setFeedback({ type: 'error', message: 'Enter a Bangladesh mobile number as 01XXXXXXXXX or +8801XXXXXXXXX.' });
      return;
    }

    if (regPassword !== regConfirmPassword) {
      setFeedback({ type: 'error', message: 'The two passwords do not match. Type the same password in both fields.' });
      return;
    }

    if (retry.isWaiting) return;
    setIsSubmitting(true);
    try {
      const result = await register({
        fullName: regFullName,
        username: regUsername,
        email: regEmail,
        phone: regPhone,
        role: regRole,
        password: regPassword
      });
      if (result.success) {
        setVerificationEmail(regEmail.trim().toLowerCase());
        setVerificationOtp('');
        setMode('verify');
        const delivery = await sendRegistrationVerification(regEmail.trim().toLowerCase());
        if (delivery.success) {
          setFeedback({ type: 'success', message: delivery.message });
        } else {
          showFailure(delivery);
        }
      } else {
        showFailure(result);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleVerifyRegistration = async (e: React.FormEvent) => {
    e.preventDefault();
    if (retry.isWaiting) return;
    setFeedback(null);
    setIsSubmitting(true);
    try {
      const result = await verifyRegistrationEmail(verificationEmail, verificationOtp);
      if (result.success) {
        setSignInEmail(verificationEmail);
        setSelectedDemoRole(null);
        setMode('signin');
        setFeedback({ type: 'success', message: result.message });
      } else {
        showFailure(result);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const requestEmailVerification = async (email: string) => {
    if (retry.isWaiting || isSubmitting) return;
    setFeedback(null);
    setIsSubmitting(true);
    try {
      const result = await sendRegistrationVerification(email);
      if (result.success) setFeedback({ type: 'success', message: result.message });
      else showFailure(result);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleResendVerification = () => requestEmailVerification(verificationEmail);

  const handleSelectQuickDemo = (item: { role: AcademicRole; email: string }) => {
    setSelectedDemoRole(item.role);
    setSignInEmail(item.email);
    setSignInPassword(DEMO_PASSWORD);
    setFeedback(null);
  };

  const handleQuickLoginDirect = async (role: AcademicRole) => {
    if (retry.isWaiting) return;
    setFeedback(null);
    showFailure(await switchPersona(role));
  };

  const waitLabel = `Try again in ${retry.secondsLeft}s`;

  return (
    <main
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '16px',
        background: 'var(--ground)'
      }}
    >
      <div className="auth-card">
        {/* Left column: the form */}
        <div style={{ padding: '32px', display: 'flex', flexDirection: 'column', justifyContent: 'center', gap: '20px' }}>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: '12px', flexWrap: 'wrap' }}>
            <a href="#home" className="auth-brand" aria-label="ClassOverflow home">
              <BrandMark />
              <span translate="no">ClassOverflow</span>
            </a>

            {mode === 'forgot' || mode === 'verify' ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setMode('signin');
                  setFeedback(null);
                }}
                style={{ gap: '6px' }}
                aria-label="Back to sign in"
              >
                <ArrowLeft size={13} aria-hidden="true" />
                <span>Back to sign in</span>
              </button>
            ) : (
              <GlideGroup className="segmented" role="group" aria-label="Sign in or register">
                <button type="button" aria-pressed={mode === 'signin'} onClick={() => { setMode('signin'); setFeedback(null); }}>
                  Sign in
                </button>
                <button type="button" aria-pressed={mode === 'register'} onClick={() => { setMode('register'); setFeedback(null); }}>
                  Register
                </button>
              </GlideGroup>
            )}
          </div>

          {/* FORGOT PASSWORD VIEW */}
          {mode === 'forgot' ? (
            <ForgotPasswordForm
              initialEmail={signInEmail}
              onBackToSignIn={(email, didReset) => {
                if (email) {
                  setSignInEmail(email);
                  setSelectedDemoRole(null);
                }
                // Never carry the new password across screens; the user types it once more.
                setSignInPassword('');
                setFeedback(didReset
                  ? { type: 'success', message: 'Password updated. Sign in with your new password.' }
                  : null);
                setMode('signin');
              }}
            />
          ) : mode === 'verify' ? (
            <form onSubmit={handleVerifyRegistration} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div>
                <h1 className="page-title" style={{ fontSize: '1.45rem' }}>Verify your email</h1>
                <p className="page-sub" style={{ fontSize: '0.82rem' }}>
                  Enter the six-digit code sent to <strong translate="no">{verificationEmail}</strong>.
                </p>
              </div>
              {feedback && (
                <p className={`notice ${feedback.type === 'error' ? 'notice-negative' : 'notice-positive'}`} role={feedback.type === 'error' ? 'alert' : undefined}>
                  {feedback.message}
                </p>
              )}
              <label className="field">
                <span className="field-label">Verification code</span>
                <input
                  className="input"
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  value={verificationOtp}
                  onChange={(event) => setVerificationOtp(event.target.value.replace(/\D/g, '').slice(0, 6))}
                  required
                />
              </label>
              <button type="submit" disabled={isSubmitting || retry.isWaiting} className="btn btn-primary" style={{ width: '100%' }}>
                <span>{retry.isWaiting ? waitLabel : isSubmitting ? 'Verifying…' : 'Verify email'}</span>
                {!isSubmitting && !retry.isWaiting && <ArrowRight size={15} aria-hidden="true" />}
              </button>
              <button type="button" className="link-button" disabled={isSubmitting || retry.isWaiting} onClick={() => void handleResendVerification()}>
                Resend code
              </button>
            </form>
          ) : (
            <>
              <div>
                <h1 className="page-title" style={{ fontSize: '1.45rem' }}>
                  {mode === 'signin' ? 'Sign in to your classes' : 'Create your account'}
                </h1>
                <p className="page-sub" style={{ fontSize: '0.82rem' }}>
                  {mode === 'signin'
                    ? DEMO_ENABLED
                      ? 'Use your university email, or pick a demo account below.'
                      : 'Use your university email and password.'
                    : 'Use your university email so your teacher can verify you.'}
                </p>
              </div>

              {/* Demo accounts (sign-in mode, development builds only) */}
              {mode === 'signin' && DEMO_ENABLED && (
                <fieldset style={{ border: 'none' }}>
                  <legend className="field-label" style={{ marginBottom: '8px' }}>Demo accounts</legend>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: '8px' }}>
                    {DEMO_ACCOUNTS.map((item) => {
                      const isSelected = selectedDemoRole === item.role;
                      return (
                        <button
                          key={item.email}
                          type="button"
                          className="demo-account"
                          aria-pressed={isSelected}
                          onClick={() => handleSelectQuickDemo(item)}
                          onDoubleClick={() => handleQuickLoginDirect(item.role)}
                        >
                          <span className="avatar" style={{ backgroundColor: getPersonTint(item.name) }} aria-hidden="true">
                            {item.name.split(' ').map((p) => p[0]).join('').slice(0, 2)}
                          </span>
                          <span style={{ minWidth: 0 }}>
                            <span className="row-title" style={{ fontSize: '0.75rem', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{item.name}</span>
                            <span className="row-meta" style={{ marginTop: 0, fontSize: '0.75rem' }}>{item.tag}</span>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </fieldset>
              )}

              {/* Feedback */}
              <div aria-live="polite">
                {feedback && (
                  <p className={`notice ${feedback.type === 'error' ? 'notice-negative' : 'notice-positive'}`} role={feedback.type === 'error' ? 'alert' : undefined}>
                    {feedback.message}
                  </p>
                )}
              </div>

              {/* SIGN IN FORM */}
              {mode === 'signin' ? (
                <form onSubmit={handleSignIn} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  <label className="field">
                    <span className="field-label">University email</span>
                    <input
                      className="input"
                      type="email"
                      name="email"
                      autoComplete="username"
                      spellCheck={false}
                      value={signInEmail}
                      onChange={(e) => {
                        setSignInEmail(e.target.value);
                        setSelectedDemoRole(null);
                      }}
                      placeholder="e.g. name.role@university.edu…"
                      required
                    />
                  </label>

                  <div className="field">
                    <label className="field-label" htmlFor="signin-password">Password</label>
                    <div className="input-wrap">
                      <input
                        id="signin-password"
                        className="input"
                        type={showSignInPassword ? 'text' : 'password'}
                        name="password"
                        autoComplete="current-password"
                        value={signInPassword}
                        onChange={(e) => setSignInPassword(e.target.value)}
                        required
                      />
                      <button
                        type="button"
                        className="input-adorn"
                        onClick={() => setShowSignInPassword(!showSignInPassword)}
                        aria-label={showSignInPassword ? 'Hide password' : 'Show password'}
                      >
                        {showSignInPassword ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
                      </button>
                    </div>
                  </div>

                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => {
                        const email = signInEmail.trim().toLowerCase();
                        if (!email) {
                          setFeedback({ type: 'error', message: 'Enter your email first.' });
                          return;
                        }
                        setVerificationEmail(email);
                        setVerificationOtp('');
                        setMode('verify');
                        void requestEmailVerification(email);
                      }}
                    >
                      Verify email
                    </button>
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => {
                        setFeedback(null);
                        setMode('forgot');
                      }}
                    >
                      Forgot password?
                    </button>
                  </div>

                  <button type="submit" disabled={isSubmitting || retry.isWaiting} className="btn btn-primary" style={{ width: '100%' }}>
                    <span>{retry.isWaiting ? waitLabel : isSubmitting ? 'Signing in…' : 'Sign in'}</span>
                    {!isSubmitting && !retry.isWaiting && <ArrowRight size={15} aria-hidden="true" />}
                  </button>
                </form>
              ) : (
                /* REGISTER FORM */
                <form onSubmit={handleRegister} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                  <div className="form-pair">
                    <label className="field">
                      <span className="field-label">Full name</span>
                      <input className="input" type="text" name="name" autoComplete="name" value={regFullName} onChange={(e) => setRegFullName(e.target.value)} placeholder="e.g. Kiyotaka Ayanokoji…" required />
                    </label>
                    <label className="field">
                      <span className="field-label">Username</span>
                      <input className="input" type="text" name="username" autoComplete="username" spellCheck={false} value={regUsername} onChange={(e) => setRegUsername(e.target.value)} placeholder="e.g. ayanokoji_14…" required />
                    </label>
                  </div>

                  <div className="form-pair">
                    <label className="field">
                      <span className="field-label">University email</span>
                      <input className="input" type="email" name="email" autoComplete="email" spellCheck={false} value={regEmail} onChange={(e) => setRegEmail(e.target.value)} placeholder="e.g. name@university.edu…" required />
                    </label>
                    <label className="field">
                      <span className="field-label">Phone</span>
                      <input className="input" type="tel" name="tel" autoComplete="tel" value={regPhone} onChange={(e) => setRegPhone(e.target.value)} placeholder="e.g. 01712345678 or +8801712345678" required />
                    </label>
                  </div>

                  <div className="form-pair">
                    <label className="field">
                      <span className="field-label">Role</span>
                      <select className="select" name="role" value={regRole} onChange={(e) => setRegRole(e.target.value as AcademicRole)}>
                        <option value="student">Student</option>
                        <option value="teacher">Teacher</option>
                      </select>
                    </label>
                  </div>

                  <div className="form-pair">
                    <div className="field">
                      <label className="field-label" htmlFor="reg-password">Password</label>
                      <div className="input-wrap">
                        <input
                          id="reg-password"
                          className="input"
                          type={showRegPassword ? 'text' : 'password'}
                          name="new-password"
                          autoComplete="new-password"
                          aria-describedby="password-rules"
                          value={regPassword}
                          onChange={(e) => setRegPassword(e.target.value)}
                          required
                        />
                        <button
                          type="button"
                          className="input-adorn"
                          onClick={() => setShowRegPassword(!showRegPassword)}
                          aria-label={showRegPassword ? 'Hide password' : 'Show password'}
                        >
                          {showRegPassword ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
                        </button>
                      </div>
                    </div>
                    <label className="field">
                      <span className="field-label">Confirm password</span>
                      <input className="input" type="password" name="confirm-password" autoComplete="new-password" value={regConfirmPassword} onChange={(e) => setRegConfirmPassword(e.target.value)} required />
                    </label>
                  </div>

                  <p id="password-rules" className="password-hint">
                    At least 8 characters, with upper-case, lower-case and a number
                  </p>

                  <button type="submit" disabled={isSubmitting || retry.isWaiting} className="btn btn-primary" style={{ width: '100%' }}>
                    <span>{retry.isWaiting ? waitLabel : isSubmitting ? 'Creating account…' : 'Create account'}</span>
                    {!isSubmitting && !retry.isWaiting && <ArrowRight size={15} aria-hidden="true" />}
                  </button>
                </form>
              )}
            </>
          )}
        </div>

        {/* Right column: what the product does */}
        <aside className="auth-aside" aria-labelledby="auth-aside-title">
          <div>
            <h2 id="auth-aside-title" style={{ fontSize: '1.75rem', lineHeight: 1.25, marginBottom: '20px' }}>
              {mode === 'forgot' ? 'Secure account recovery.' : 'Your whole semester in one place.'}
            </h2>

            <dl style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
              {(mode === 'forgot' ? RECOVERY_FEATURES : FEATURES).map(([term, desc]) => (
                <div key={term}>
                  <dt style={{ fontWeight: 700 }}>{term}</dt>
                  <dd className="muted" style={{ fontSize: '0.84rem', marginTop: '2px' }}>{desc}</dd>
                </div>
              ))}
            </dl>
          </div>

          <p className="muted" style={{ fontFamily: 'var(--font-display)', fontSize: '0.75rem', marginTop: '24px' }}>
            Semester 3-1 · Computer Science & Engineering
          </p>
        </aside>
      </div>
    </main>
  );
};
