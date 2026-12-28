import { useState, type FormEvent } from "react";
import { BookOpen, KeyRound, MailCheck, ShieldCheck } from "lucide-react";
import { useAuth } from "../app/providers/AuthProvider";
import { ApiError } from "../services/api";
import {
  clearFirebaseClientSession,
  isFirebaseClientConfigured,
  mapFirebaseAuthError,
  registerWithFirebaseEmail,
  reloadFirebaseAndGetToken,
  resendFirebaseVerificationEmail,
  sendFirebasePasswordReset,
  signInWithFirebaseEmail,
  signInWithFirebaseGoogle,
} from "./firebaseClient";

type AuthMode = "signin" | "register" | "verify" | "reset";

export function WelcomeScreen() {
  const { providers, exchangeFirebaseToken, devLogin } = useAuth();
  const [mode, setMode] = useState<AuthMode>("signin");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [devName, setDevName] = useState("Local Owner");
  const [devEmail, setDevEmail] = useState("owner@local.socioai");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const firebaseReady = Boolean(providers?.firebase_configured && isFirebaseClientConfigured());

  const resetMessages = () => {
    setErr(null);
    setNotice(null);
  };

  const handleExchange = async (idToken: string, fallbackEmail?: string | null) => {
    try {
      await exchangeFirebaseToken(idToken);
    } catch (ex) {
      if (ex instanceof ApiError && ex.code === "email_not_verified") {
        if (fallbackEmail) setEmail(fallbackEmail);
        setMode("verify");
        setNotice("Check your inbox and click the verification link before entering SocioAI.");
        return;
      }
      throw ex;
    }
  };

  const handleGoogleSignIn = async () => {
    resetMessages();
    setBusy(true);
    try {
      const outcome = await signInWithFirebaseGoogle();
      await handleExchange(outcome.idToken, outcome.email);
    } catch (ex) {
      setErr(mapFirebaseAuthError(ex));
    } finally {
      setBusy(false);
    }
  };

  const handleSignInSubmit = async (e: FormEvent) => {
    e.preventDefault();
    resetMessages();
    setBusy(true);
    try {
      const outcome = await signInWithFirebaseEmail(email, password);
      setPassword("");
      await handleExchange(outcome.idToken, outcome.email);
    } catch (ex) {
      setErr(mapFirebaseAuthError(ex));
    } finally {
      setBusy(false);
    }
  };

  const handleRegisterSubmit = async (e: FormEvent) => {
    e.preventDefault();
    resetMessages();
    if (password.length < 8) {
      setErr("Password must be at least 8 characters.");
      return;
    }
    setBusy(true);
    try {
      const outcome = await registerWithFirebaseEmail(displayName, email, password);
      setPassword("");
      await handleExchange(outcome.idToken, outcome.email);
    } catch (ex) {
      setErr(mapFirebaseAuthError(ex));
    } finally {
      setBusy(false);
    }
  };

  const handleVerifyCheck = async () => {
    resetMessages();
    setBusy(true);
    try {
      const outcome = await reloadFirebaseAndGetToken();
      if (!outcome.emailVerified) {
        setErr("Email is not verified yet. Open the link in your inbox, then click again.");
        return;
      }
      await handleExchange(outcome.idToken, outcome.email);
    } catch (ex) {
      setErr(mapFirebaseAuthError(ex));
    } finally {
      setBusy(false);
    }
  };

  const handleResendVerification = async () => {
    resetMessages();
    setBusy(true);
    try {
      await resendFirebaseVerificationEmail();
      setNotice("Verification email sent. Check your inbox and spam folder.");
    } catch (ex) {
      setErr(mapFirebaseAuthError(ex));
    } finally {
      setBusy(false);
    }
  };

  const handleResetSubmit = async (e: FormEvent) => {
    e.preventDefault();
    resetMessages();
    setBusy(true);
    try {
      await sendFirebasePasswordReset(email);
      setNotice("If an account exists for that email, a password reset link has been sent.");
    } catch (ex) {
      // Avoid enumerating whether an email exists on common lookup failures.
      const code =
        typeof ex === "object" && ex !== null && "code" in ex
          ? String((ex as { code?: unknown }).code ?? "")
          : "";
      if (code === "auth/user-not-found") {
        setNotice("If an account exists for that email, a password reset link has been sent.");
      } else {
        setErr(mapFirebaseAuthError(ex));
      }
    } finally {
      setBusy(false);
    }
  };

  const handleDevSubmit = async (e: FormEvent) => {
    e.preventDefault();
    resetMessages();
    setBusy(true);
    try {
      await devLogin(devName.trim() || "Local Owner", devEmail.trim() || "owner@local.socioai");
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-[#e3f0f4] px-4 py-10 text-[#0f172a]">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-[28px] border border-white/80 bg-white shadow-[0_18px_60px_rgba(15,23,42,0.08)] md:grid-cols-5">
        <section className="flex flex-col justify-between bg-gradient-to-br from-[#2563eb] via-[#1d4ed8] to-[#1e3a8a] p-8 text-white md:col-span-3">
          <div>
            <div className="inline-flex items-center gap-2 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold">
              <ShieldCheck className="h-4 w-4 text-[#86efac]" /> SocioAI · The Living Network
            </div>
            <h1 className="mt-5 text-3xl font-extrabold tracking-tight sm:text-4xl">
              Govern an AI-agent civilization you can actually see.
            </h1>
            <p className="mt-3 max-w-lg text-sm leading-relaxed text-[#dbeafe]">
              Create a workspace represented as an isometric town. Launch natural-language
              missions executed by real Ed25519-verified Google ADK & A2A 1.0 agents, inspect
              SymPy verification proofs, and keep authority in human hands.
            </p>
          </div>
          <div className="mt-8 flex flex-wrap gap-2.5 text-xs text-[#eff6ff]">
            <span className="rounded-full border border-white/25 bg-white/12 px-3 py-1.5 font-medium">
              Ed25519 + JWS Identity
            </span>
            <span className="rounded-full border border-white/25 bg-white/12 px-3 py-1.5 font-medium">
              Beta LCB Discovery
            </span>
            <span className="rounded-full border border-white/25 bg-white/12 px-3 py-1.5 font-medium">
              Isolated Security Sandbox
            </span>
          </div>
        </section>

        <section className="flex flex-col justify-center gap-4 bg-white p-8 md:col-span-2">
          <div>
            <h2 className="text-lg font-extrabold text-[#0f172a]">
              {mode === "register"
                ? "Create your account"
                : mode === "verify"
                  ? "Verify your email"
                  : mode === "reset"
                    ? "Reset password"
                    : "Enter SocioAI"}
            </h2>
            <p className="mt-1 text-xs text-[#64748b]">
              Human accounts stay strictly separate from agent cryptographic keys.
            </p>
          </div>

          {firebaseReady ? (
            <>
              {(mode === "signin" || mode === "register") && (
                <div
                  role="tablist"
                  aria-label="Authentication options"
                  className="grid grid-cols-2 rounded-lg border border-[#e2e8f0] bg-[#f8fafc] p-0.5 text-xs font-semibold"
                >
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === "signin"}
                    onClick={() => {
                      resetMessages();
                      setMode("signin");
                    }}
                    className={`rounded-md py-1.5 transition ${
                      mode === "signin"
                        ? "bg-white text-[#0f172a] shadow-sm"
                        : "text-[#64748b] hover:text-[#0f172a]"
                    }`}
                  >
                    Sign in
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={mode === "register"}
                    onClick={() => {
                      resetMessages();
                      setMode("register");
                    }}
                    className={`rounded-md py-1.5 transition ${
                      mode === "register"
                        ? "bg-white text-[#0f172a] shadow-sm"
                        : "text-[#64748b] hover:text-[#0f172a]"
                    }`}
                  >
                    Create account
                  </button>
                </div>
              )}

              {mode === "signin" && (
                <div className="space-y-3">
                  <button
                    type="button"
                    onClick={() => void handleGoogleSignIn()}
                    disabled={busy}
                    className="flex w-full items-center justify-center gap-2 rounded-xl border border-[#cbd5e1] bg-white px-4 py-2.5 text-sm font-semibold text-[#0f172a] hover:bg-[#f8fafc] disabled:opacity-50"
                  >
                    <ShieldCheck className="h-4 w-4 text-[#2563eb]" /> Continue with Google
                  </button>
                  <div className="flex items-center gap-2 text-[11px] text-[#6d7a86]">
                    <span className="h-px flex-1 bg-[#e2e8f0]" />
                    <span>or email</span>
                    <span className="h-px flex-1 bg-[#e2e8f0]" />
                  </div>
                  <form onSubmit={handleSignInSubmit} className="space-y-2.5">
                    <div>
                      <label htmlFor="auth-email" className="block text-[11px] font-semibold">
                        Email address
                      </label>
                      <input
                        id="auth-email"
                        type="email"
                        autoComplete="email"
                        value={email}
                        onChange={(e) => setEmail(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
                        required
                      />
                    </div>
                    <div>
                      <label htmlFor="auth-password" className="block text-[11px] font-semibold">
                        Password
                      </label>
                      <input
                        id="auth-password"
                        type="password"
                        autoComplete="current-password"
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        className="mt-1 w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
                        required
                      />
                    </div>
                    <button
                      type="submit"
                      disabled={busy}
                      className="w-full rounded-xl bg-[#2563eb] px-4 py-2.5 text-sm font-semibold text-[#ffffff] hover:bg-[#1d4ed8] disabled:opacity-50"
                    >
                      {busy ? "Signing in..." : "Sign in"}
                    </button>
                  </form>
                  <button
                    type="button"
                    onClick={() => {
                      resetMessages();
                      setMode("reset");
                    }}
                    className="inline-flex items-center gap-1 text-xs font-semibold text-[#2563eb] underline hover:text-[#0f172a]"
                  >
                    <KeyRound className="h-3.5 w-3.5" /> Forgot password?
                  </button>
                </div>
              )}

              {mode === "register" && (
                <form onSubmit={handleRegisterSubmit} className="space-y-2.5">
                  <div>
                    <label htmlFor="reg-name" className="block text-[11px] font-semibold">
                      Display name
                    </label>
                    <input
                      id="reg-name"
                      type="text"
                      autoComplete="name"
                      value={displayName}
                      onChange={(e) => setDisplayName(e.target.value)}
                      minLength={2}
                      maxLength={60}
                      className="mt-1 w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
                      required
                    />
                  </div>
                  <div>
                    <label htmlFor="reg-email" className="block text-[11px] font-semibold">
                      Email address
                    </label>
                    <input
                      id="reg-email"
                      type="email"
                      autoComplete="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
                      required
                    />
                  </div>
                  <div>
                    <label htmlFor="reg-password" className="block text-[11px] font-semibold">
                      Password
                    </label>
                    <input
                      id="reg-password"
                      type="password"
                      autoComplete="new-password"
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      minLength={8}
                      aria-describedby="reg-pw-hint"
                      className="mt-1 w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
                      required
                    />
                    <p id="reg-pw-hint" className="mt-1 text-[10px] text-[#64748b]">
                      At least 8 characters. A verification email will be sent before entry.
                    </p>
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="w-full rounded-xl bg-[#16a34a] px-4 py-2.5 text-sm font-semibold text-[#ffffff] hover:bg-[#15803d] disabled:opacity-50"
                  >
                    {busy ? "Creating account..." : "Create account"}
                  </button>
                </form>
              )}

              {mode === "verify" && (
                <div className="space-y-3 rounded-xl border border-[#bfdbfe] bg-[#eff6ff] p-3.5 text-xs text-[#1e40af]">
                  <div className="flex items-center gap-2 font-bold">
                    <MailCheck className="h-4 w-4" /> Verification required
                  </div>
                  <p className="leading-relaxed">
                    We sent a verification link to{" "}
                    <span className="font-semibold">{email || "your email address"}</span>. Click
                    the link in your inbox (check spam if needed), then continue below.
                  </p>
                  <button
                    type="button"
                    onClick={() => void handleVerifyCheck()}
                    disabled={busy}
                    className="w-full rounded-lg bg-[#2563eb] px-3 py-2 font-semibold text-[#ffffff] hover:bg-[#1d4ed8] disabled:opacity-50"
                  >
                    {busy ? "Checking..." : "I have verified — continue"}
                  </button>
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <button
                      type="button"
                      onClick={() => void handleResendVerification()}
                      disabled={busy}
                      className="font-semibold underline hover:text-[#102a43]"
                    >
                      Resend email
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        void clearFirebaseClientSession();
                        resetMessages();
                        setMode("signin");
                      }}
                      className="font-semibold underline hover:text-[#102a43]"
                    >
                      Back to sign in
                    </button>
                  </div>
                </div>
              )}

              {mode === "reset" && (
                <form onSubmit={handleResetSubmit} className="space-y-2.5">
                  <div>
                    <label htmlFor="reset-email" className="block text-[11px] font-semibold">
                      Account email address
                    </label>
                    <input
                      id="reset-email"
                      type="email"
                      autoComplete="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      className="mt-1 w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
                      required
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={busy}
                    className="w-full rounded-xl bg-[#2563eb] px-4 py-2.5 text-sm font-semibold text-[#ffffff] hover:bg-[#1d4ed8] disabled:opacity-50"
                  >
                    {busy ? "Sending..." : "Send reset link"}
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      resetMessages();
                      setMode("signin");
                    }}
                    className="text-xs font-semibold text-[#2563eb] underline hover:text-[#0f172a]"
                  >
                    Back to sign in
                  </button>
                </form>
              )}
            </>
          ) : (
            <div className="rounded-xl border border-[#fde68a] bg-[#fffbeb] p-3 text-xs text-[#92400e]">
              <div className="font-bold">Firebase Authentication not yet configured</div>
              <p className="mt-1 leading-relaxed">
                Configure backend <code className="font-mono-tech">FIREBASE_PROJECT_ID</code> /{" "}
                <code className="font-mono-tech">FIREBASE_SERVICE_ACCOUNT_JSON</code> and frontend{" "}
                <code className="font-mono-tech">VITE_FIREBASE_*</code> variables to enable sign-in.
              </p>
            </div>
          )}

          {providers?.dev_auth_enabled && (
            <form
              onSubmit={handleDevSubmit}
              className="space-y-2.5 rounded-2xl border border-[#e2e8f0] bg-[#f8fafc] p-3.5"
            >
              <div className="text-[11px] font-bold uppercase tracking-wide text-[#475569]">
                Local Development Sign-In Only
              </div>
              <input
                value={devName}
                onChange={(e) => setDevName(e.target.value)}
                placeholder="Display name"
                aria-label="Development display name"
                className="w-full rounded-xl border border-[#e2e8f0] bg-white px-3 py-1.5 text-xs focus:border-[#2563eb] focus:outline-none"
                required
              />
              <input
                type="email"
                value={devEmail}
                onChange={(e) => setDevEmail(e.target.value)}
                placeholder="Email"
                aria-label="Development email"
                className="w-full rounded-xl border border-[#e2e8f0] bg-white px-3 py-1.5 text-xs focus:border-[#2563eb] focus:outline-none"
                required
              />
              <button
                type="submit"
                disabled={busy}
                className="w-full rounded-full bg-[#2563eb] px-3 py-2 text-xs font-bold text-white hover:bg-[#1d4ed8] disabled:opacity-50"
              >
                {busy ? "Signing in..." : "Start Local Session"}
              </button>
            </form>
          )}

          {notice && (
            <p
              role="status"
              aria-live="polite"
              className="rounded-lg border border-[#bbf7d0] bg-[#f0fdf4] px-3 py-2 text-xs text-[#166534]"
            >
              {notice}
            </p>
          )}

          {err && (
            <p
              role="alert"
              aria-live="assertive"
              className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-xs text-[#dc2626]"
            >
              {err}
            </p>
          )}

          <div className="border-t border-[#e2e8f0] pt-3">
            <a
              href="/study/"
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#2563eb] underline hover:text-[#0f172a]"
            >
              <BookOpen className="h-3.5 w-3.5" /> Open preserved Study Studio (/study/)
            </a>
          </div>
        </section>
      </div>
    </main>
  );
}
