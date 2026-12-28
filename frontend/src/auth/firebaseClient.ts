import type { Auth, User } from "firebase/auth";

export interface FirebaseClientConfig {
  apiKey: string;
  authDomain: string;
  projectId: string;
  appId: string;
}

export function getFirebaseClientConfig(): FirebaseClientConfig | null {
  const apiKey = (import.meta.env.VITE_FIREBASE_API_KEY ?? "").trim();
  const authDomain = (import.meta.env.VITE_FIREBASE_AUTH_DOMAIN ?? "").trim();
  const projectId = (import.meta.env.VITE_FIREBASE_PROJECT_ID ?? "").trim();
  const appId = (import.meta.env.VITE_FIREBASE_APP_ID ?? "").trim();
  if (!apiKey || !authDomain || !projectId || !appId) {
    return null;
  }
  return { apiKey, authDomain, projectId, appId };
}

export function isFirebaseClientConfigured(): boolean {
  return getFirebaseClientConfig() !== null;
}

let cachedAuthPromise: Promise<Auth> | null = null;

async function getFirebaseAuth(): Promise<Auth> {
  if (cachedAuthPromise) return cachedAuthPromise;
  cachedAuthPromise = (async () => {
    const cfg = getFirebaseClientConfig();
    if (!cfg) {
      throw new Error(
        "Firebase client configuration is incomplete. Check VITE_FIREBASE_* environment variables.",
      );
    }
    const [{ getApp, getApps, initializeApp }, authMod] = await Promise.all([
      import("firebase/app"),
      import("firebase/auth"),
    ]);
    const app = getApps().length > 0 ? getApp() : initializeApp(cfg);
    const auth = authMod.getAuth(app);
    // Keep any transient Firebase token strictly in session memory/tab, never long-lived localStorage.
    await authMod.setPersistence(auth, authMod.browserSessionPersistence);
    return auth;
  })();
  try {
    return await cachedAuthPromise;
  } catch (err) {
    cachedAuthPromise = null;
    throw err;
  }
}

export interface FirebaseSignInOutcome {
  idToken: string;
  email: string | null;
  emailVerified: boolean;
  displayName: string | null;
}

function toOutcome(user: User, idToken: string): FirebaseSignInOutcome {
  return {
    idToken,
    email: user.email,
    emailVerified: user.emailVerified,
    displayName: user.displayName,
  };
}

export async function signInWithFirebaseGoogle(): Promise<FirebaseSignInOutcome> {
  const auth = await getFirebaseAuth();
  const { GoogleAuthProvider, signInWithPopup } = await import("firebase/auth");
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  const cred = await signInWithPopup(auth, provider);
  const idToken = await cred.user.getIdToken(true);
  return toOutcome(cred.user, idToken);
}

export async function signInWithFirebaseEmail(
  email: string,
  password: string,
): Promise<FirebaseSignInOutcome> {
  const auth = await getFirebaseAuth();
  const { signInWithEmailAndPassword } = await import("firebase/auth");
  const cred = await signInWithEmailAndPassword(auth, email.trim(), password);
  const idToken = await cred.user.getIdToken(true);
  return toOutcome(cred.user, idToken);
}

export async function registerWithFirebaseEmail(
  displayName: string,
  email: string,
  password: string,
): Promise<FirebaseSignInOutcome> {
  const auth = await getFirebaseAuth();
  const { createUserWithEmailAndPassword, sendEmailVerification, updateProfile } = await import(
    "firebase/auth"
  );
  const cred = await createUserWithEmailAndPassword(auth, email.trim(), password);
  const cleanName = displayName.trim();
  if (cleanName) {
    await updateProfile(cred.user, { displayName: cleanName });
  }
  await sendEmailVerification(cred.user);
  const idToken = await cred.user.getIdToken(true);
  return toOutcome(cred.user, idToken);
}

export async function resendFirebaseVerificationEmail(): Promise<void> {
  const auth = await getFirebaseAuth();
  const { sendEmailVerification } = await import("firebase/auth");
  if (!auth.currentUser) {
    throw new Error("Please sign in again to resend your verification email.");
  }
  await sendEmailVerification(auth.currentUser);
}

export async function reloadFirebaseAndGetToken(): Promise<FirebaseSignInOutcome> {
  const auth = await getFirebaseAuth();
  if (!auth.currentUser) {
    throw new Error("Your verification session expired. Please sign in again.");
  }
  await auth.currentUser.reload();
  const idToken = await auth.currentUser.getIdToken(true);
  return toOutcome(auth.currentUser, idToken);
}

export async function sendFirebasePasswordReset(email: string): Promise<void> {
  const auth = await getFirebaseAuth();
  const { sendPasswordResetEmail } = await import("firebase/auth");
  await sendPasswordResetEmail(auth, email.trim());
}

export async function linkFirebaseGoogleAccount(): Promise<string> {
  const auth = await getFirebaseAuth();
  const { GoogleAuthProvider, linkWithPopup, signInWithPopup } = await import("firebase/auth");
  const provider = new GoogleAuthProvider();
  provider.setCustomParameters({ prompt: "select_account" });
  const existingUser = auth.currentUser;
  if (existingUser) {
    const linked = await linkWithPopup(existingUser, provider);
    return linked.user.getIdToken(true);
  }
  const signedIn = await signInWithPopup(auth, provider);
  return signedIn.user.getIdToken(true);
}

export async function clearFirebaseClientSession(): Promise<void> {
  if (!isFirebaseClientConfigured()) return;
  try {
    const auth = await getFirebaseAuth();
    const { signOut } = await import("firebase/auth");
    if (auth.currentUser) {
      await signOut(auth);
    }
  } catch {
    // Best-effort client cleanup; server-side cookie revocation is authoritative.
  }
}

export function mapFirebaseAuthError(err: unknown): string {
  const code =
    typeof err === "object" && err !== null && "code" in err
      ? String((err as { code?: unknown }).code ?? "")
      : "";
  switch (code) {
    case "auth/invalid-credential":
    case "auth/wrong-password":
    case "auth/user-not-found":
      return "Incorrect email or password.";
    case "auth/invalid-email":
      return "Please enter a valid email address.";
    case "auth/email-already-in-use":
      return "An account with this email already exists. Try signing in or resetting your password.";
    case "auth/weak-password":
      return "Password is too weak. Use at least 8 characters with letters and numbers.";
    case "auth/account-exists-with-different-credential":
      return "An account already exists with this email using another sign-in method. Sign in with that method first, then link accounts in Town Settings.";
    case "auth/credential-already-in-use":
    case "auth/provider-already-linked":
      return "This Google account is already linked.";
    case "auth/too-many-requests":
      return "Too many attempts right now. Please wait a moment and try again.";
    case "auth/popup-closed-by-user":
    case "auth/cancelled-popup-request":
      return "Sign-in window was closed before finishing.";
    case "auth/popup-blocked":
      return "Your browser blocked the sign-in popup. Allow popups for this site and try again.";
    case "auth/user-disabled":
      return "This account has been disabled.";
    case "auth/network-request-failed":
      return "Network error while contacting authentication service. Please check your connection.";
    default:
      if (err instanceof Error && err.message) {
        return err.message;
      }
      return "Authentication failed. Please try again.";
  }
}
