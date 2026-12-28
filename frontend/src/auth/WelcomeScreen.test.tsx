import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { WelcomeScreen } from "./WelcomeScreen";

vi.mock("./firebaseClient", () => ({
  isFirebaseClientConfigured: () => true,
  clearFirebaseClientSession: vi.fn().mockResolvedValue(undefined),
  mapFirebaseAuthError: (e: unknown) => (e instanceof Error ? e.message : "Auth error"),
  registerWithFirebaseEmail: vi.fn(),
  reloadFirebaseAndGetToken: vi.fn(),
  resendFirebaseVerificationEmail: vi.fn(),
  sendFirebasePasswordReset: vi.fn().mockResolvedValue(undefined),
  signInWithFirebaseEmail: vi.fn(),
  signInWithFirebaseGoogle: vi.fn(),
}));

vi.mock("../app/providers/AuthProvider", () => ({
  useAuth: () => ({
    providers: {
      app_env: "staging",
      auth_mode: "firebase",
      firebase_configured: true,
      firebase_project_id: "socioai-test",
      require_email_verified: true,
      dev_auth_enabled: false,
    },
    exchangeFirebaseToken: vi.fn(),
    devLogin: vi.fn(),
  }),
}));

describe("WelcomeScreen (Firebase Authentication)", () => {
  it("renders Google, email/password sign-in, forgot password, and Study Studio link", () => {
    render(<WelcomeScreen />);
    expect(screen.getByRole("button", { name: /continue with google/i })).toBeTruthy();
    expect(screen.getByLabelText(/email address/i)).toBeTruthy();
    expect(screen.getByLabelText(/password/i)).toBeTruthy();
    expect(screen.getByRole("button", { name: /^sign in$/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: /forgot password/i })).toBeTruthy();
    expect(screen.getByRole("link", { name: /study studio/i }).getAttribute("href")).toBe(
      "/study/",
    );
  });

  it("switches cleanly between Sign in, Create account, and Reset password", async () => {
    render(<WelcomeScreen />);
    fireEvent.click(screen.getByRole("tab", { name: /create account/i }));
    expect(screen.getByLabelText(/display name/i)).toBeTruthy();
    expect(screen.getByRole("button", { name: /create account/i })).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: /sign in/i }));
    fireEvent.click(screen.getByRole("button", { name: /forgot password/i }));
    const emailInput = screen.getByLabelText(/account email address/i);
    fireEvent.change(emailInput, { target: { value: "owner@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: /send reset link/i }));
    expect(
      await screen.findByText(/if an account exists for that email, a password reset link/i),
    ).toBeTruthy();
  });
});
