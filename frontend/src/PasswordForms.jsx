import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { dismissLinkError, finishRecovery, supabase } from "./auth";
import "./PasswordForms.css";

const connectionError = "Could not connect. Check your connection and try again.";
const rateLimit = "Too many requests. Please wait before trying again. Email limits may take longer to clear.";

function limited(error) {
  return error?.status === 429 || error?.code?.endsWith("_rate_limit");
}

function useAction() {
  const running = useRef(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  async function run(label, request) {
    if (running.current) return;
    running.current = true;
    setBusy(label);
    setError("");
    try {
      await request();
    } catch {
      setError(connectionError);
    } finally {
      running.current = false;
      setBusy("");
    }
  }
  return { busy, error, setError, run };
}

// A timestamp keeps the cooldown working after switching forms or reloading.
function useCooldown(key) {
  const [until, setUntil] = useState(() => {
    try {
      return Number(sessionStorage.getItem(key)) || 0;
    } catch {
      return 0;
    }
  });
  const [now, setNow] = useState(Date.now);
  const seconds = Math.max(0, Math.ceil((until - now) / 1000));
  useEffect(() => {
    if (until <= now) return;
    const timer = window.setTimeout(() => setNow(Date.now()), 1000);
    return () => window.clearTimeout(timer);
  }, [until, now]);

  function start() {
    const time = Date.now();
    setNow(time);
    setUntil(time + 60000);
    try {
      sessionStorage.setItem(key, String(time + 60000));
    } catch {
      // Keep the in-memory timer when storage is unavailable.
    }
  }
  return [seconds, start];
}

export function AuthCard({ title, copy, children }) {
  return (
    <main className="auth-shell">
      <section className="auth-card">
        <div className="brand-mark">L<span>×</span></div>
        <p className="eyebrow">LEXRAG</p>
        <h1>{title}</h1>
        <p className="auth-copy">{copy}</p>
        {children}
      </section>
    </main>
  );
}

export function RequestReset({ email = "", onBack, backLabel = "Back to Login" }) {
  const [sent, setSent] = useState(false);
  const [seconds, start] = useCooldown("lexrag-reset-resend");
  const { busy, error, setError, run } = useAction();

  function submit(event) {
    event.preventDefault();
    if (seconds) return;
    const address = event.currentTarget.elements.email.value.trim();
    run("Sending…", async () => {
      setSent(false);
      const { error } = await supabase.auth.resetPasswordForEmail(address, {
        redirectTo: window.location.origin,
      });
      if (limited(error)) {
        start();
        setError(rateLimit);
      } else if (error && !["user_not_found", "email_address_not_authorized"].includes(error.code)) {
        setError(error.status === 0 ? connectionError : "Could not request a reset link. Please try again later.");
      } else {
        start();
        setSent(true);
      }
    });
  }

  return (
    <form className="password-form" onSubmit={submit} aria-busy={!!busy}>
      <label>
        Registered email address
        <input name="email" type="email" defaultValue={email} autoComplete="email" required disabled={!!busy} />
      </label>
      {sent && (
        <p className="form-notice" role="status">
          If an account exists for that email, you’ll receive a reset link. Check your inbox and spam folder.
        </p>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="primary-button" disabled={!!busy || seconds > 0}>
        {busy || (seconds ? `Resend in ${seconds}s` : "Send Reset Link")}
      </button>
      <button className="switch-button" type="button" onClick={onBack} disabled={!!busy}>
        {backLabel}
      </button>
    </form>
  );
}

function PasswordField({ label, error, hint, autoComplete = "new-password", ...props }) {
  const id = useId();
  const [visible, setVisible] = useState(false);
  return (
    <div className="password-field">
      <label htmlFor={id}>{label}</label>
      <div className="password-input">
        <input
          {...props}
          id={id}
          required
          type={visible ? "text" : "password"}
          autoComplete={autoComplete}
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={!!error}
          aria-describedby={error || hint ? `${id}-hint` : undefined}
        />
        <button
          type="button"
          className="password-visibility"
          aria-label={`${visible ? "Hide" : "Show"} ${label}`}
          onClick={() => setVisible(!visible)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
            <circle cx="12" cy="12" r="3" />
            {visible && <path d="M3 3l18 18" />}
          </svg>
        </button>
      </div>
      {(error || hint) && (
        <p id={`${id}-hint`} className={error ? "form-error" : "password-hint"} aria-live="polite">
          {error || hint}
        </p>
      )}
    </div>
  );
}

function PasswordStrength({ password }) {
  const length = Array.from(password).length;
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((re) => re.test(password)).length;
  const score = length < 8 ? 1 : length >= 14 && classes >= 3 ? 4 : length >= 12 || classes >= 3 ? 3 : 2;
  return (
    <div className="password-strength" data-score={score} aria-live="polite">
      <span aria-hidden="true"><i style={{ width: `${score * 25}%` }} /></span>
      {["", "Too short", "Weak", "Fair", "Strong"][score]}
    </div>
  );
}

function PasswordForm({ user, onSaved, onClose }) {
  const reset = !onClose;
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [requireCode, setRequireCode] = useState(false);
  const [requireCurrent, setRequireCurrent] = useState(false);
  const [codeSent, setCodeSent] = useState(false);
  const [requestLink, setRequestLink] = useState(false);
  const [seconds, start] = useCooldown("lexrag-verify-resend");
  const { busy, error, setError, run } = useAction();
  const tooShort = Array.from(password).length < 8;
  const mismatch = password !== confirm;

  function sendCode() {
    if (seconds) return;
    run("Sending code…", async () => {
      setCodeSent(false);
      const { error } = await supabase.auth.reauthenticate();
      if (!error || limited(error)) start();
      if (error) setError(limited(error) ? rateLimit : "Could not send a verification code. Try again or request a reset link.");
      else setCodeSent(true);
    });
  }

  function submit(event) {
    event.preventDefault();
    setSubmitted(true);
    const fields = event.currentTarget.elements;
    if (tooShort || mismatch) {
      (tooShort ? fields.password : fields.confirm).focus();
      return;
    }
    const nonce = fields.nonce?.value.trim();
    const current = fields.current?.value;
    if (requireCode && !nonce) return setError("Enter your verification code.");
    if (requireCurrent && !current) return setError("Enter your current password or request a reset link.");

    run(reset ? "Resetting…" : "Saving…", async () => {
      // Another tab may have switched accounts while this form was open.
      const { data, error: sessionError } = await supabase.auth.getSession();
      if (sessionError || data.session?.user.id !== user.id) {
        setError("Your session changed or expired. Sign in again or request a new reset link.");
        return;
      }
      const { error } = await supabase.auth.updateUser({
        password,
        ...(requireCode && { nonce }),
        ...(requireCurrent && { current_password: current }),
      });
      if (!error) {
        setPassword("");
        setConfirm("");
        await onSaved();
      } else if (limited(error)) {
        setError(rateLimit);
      } else if (["reauthentication_needed", "reauth_nonce_missing", "reauthentication_not_valid"].includes(error.code)) {
        setRequireCode(true);
        setError(requireCode ? "Invalid or expired code. Request a new code." : "Verify your identity to save this password.");
      } else if (["current_password_required", "current_password_mismatch"].includes(error.code) || /current password/i.test(error.message)) {
        setRequireCurrent(true);
        setError(requireCurrent ? "Check your current password or request a reset link." : "Supabase requires your current password for this change.");
      } else if (error.code === "weak_password" || error.name === "AuthWeakPasswordError") {
        setError(error.message || "Choose a stronger password.");
      } else if (error.code === "same_password") {
        setError("Choose a password different from your previous one.");
      } else if (error.code === "insufficient_aal") {
        setError("Additional multi-factor verification is required. Complete verification before trying again.");
      } else if (error.status === 401 || error.name === "AuthSessionMissingError" || /session|bad_jwt|otp_expired/.test(error.code)) {
        setError("Your session has expired. Request a new reset link.");
      } else {
        setError(error.status === 0 ? connectionError : "Could not update the password. Try again or request a new reset link.");
      }
    });
  }

  if (requestLink) {
    return <RequestReset email={user.email} backLabel="Back" onBack={() => setRequestLink(false)} />;
  }

  return (
    <form className="password-form" onSubmit={submit} noValidate aria-busy={!!busy}>
      <PasswordField
        name="password"
        label="New Password"
        value={password}
        minLength={8}
        disabled={!!busy}
        onChange={(e) => { setPassword(e.target.value); setError(""); }}
        hint="Use at least 8 characters."
        error={(submitted || password) && tooShort ? "Enter at least 8 characters." : ""}
      />
      {password && <PasswordStrength password={password} />}
      <PasswordField
        name="confirm"
        label="Confirm New Password"
        value={confirm}
        disabled={!!busy}
        onChange={(e) => { setConfirm(e.target.value); setError(""); }}
        error={(submitted || confirm) && mismatch ? "Passwords do not match." : ""}
      />
      {requireCurrent && (
        <PasswordField name="current" label="Current Password" autoComplete="current-password" disabled={!!busy} />
      )}
      {requireCode && (
        <>
          <label>
            Verification code
            <input name="nonce" autoComplete="one-time-code" inputMode="numeric" required disabled={!!busy} />
          </label>
          <button className="switch-button" type="button" disabled={!!busy || seconds > 0} onClick={sendCode}>
            {seconds ? `Resend code in ${seconds}s` : "Send verification code"}
          </button>
          {codeSent && <p role="status" className="form-notice">Enter the code sent to your account, then submit again.</p>}
        </>
      )}
      {error && <p className="form-error" role="alert">{error}</p>}
      <div className="password-actions">
        {onClose && <button type="button" disabled={!!busy} onClick={onClose}>Cancel</button>}
        <button className="primary-button" disabled={!!busy}>
          {busy || (reset ? "Reset Password" : "Save Password")}
        </button>
      </div>
      {(reset || error || requireCode || requireCurrent) && (
        <button
          className="switch-button" type="button" disabled={!!busy}
          onClick={() => { setPassword(""); setConfirm(""); setSubmitted(false); setRequestLink(true); }}
        >
          Request a new reset link
        </button>
      )}
    </form>
  );
}

export function ChangePassword({ user, onClose, onSaved }) {
  const dialog = useRef(null);
  useLayoutEffect(() => {
    const modal = dialog.current;
    modal.showModal();
    return () => modal.close();
  }, []);

  return (
    <dialog
      className="auth-card password-dialog"
      ref={dialog}
      aria-labelledby="change-password-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!event.currentTarget.querySelector('[aria-busy="true"]')) onClose();
      }}
    >
      <p className="eyebrow">ACCOUNT SECURITY</p>
      <h2 id="change-password-title">Change Password</h2>
      <p className="auth-copy">{user.email}</p>
      <PasswordForm user={user} onClose={onClose} onSaved={onSaved} />
    </dialog>
  );
}

export function RecoveryScreen({ screen, user, notice }) {
  if (screen === "updated") {
    return (
      <AuthCard title="Password updated" copy={notice || "Returning to login…"}>
        {notice && <button className="primary-button" onClick={() => finishRecovery(user.id)}>Retry sign out</button>}
      </AuthCard>
    );
  }
  if (screen === "reset" && user) {
    return (
      <AuthCard title="Reset Password" copy={`Choose a new password for ${user.email || "your account"}.`}>
        <PasswordForm user={user} onSaved={() => finishRecovery(user.id)} />
      </AuthCard>
    );
  }
  let title = "Reset link unavailable";
  let copy = "This link is invalid, expired or already used. Request a new link below.";
  if (screen === "offline") {
    title = "Could not verify link";
    copy = "Check your connection, then request a new reset link.";
  } else if (screen === "sign-in-error") {
    title = "Sign-in unsuccessful";
    copy = "We couldn’t complete sign-in. Try again or request a password reset link.";
  }
  return (
    <AuthCard title={title} copy={copy}>
      <RequestReset onBack={dismissLinkError} backLabel={user ? "Back to LexRAG" : "Back to Login"} />
    </AuthCard>
  );
}
