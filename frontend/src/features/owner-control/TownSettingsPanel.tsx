import { useState } from "react";
import { BookOpen, Link2, LogOut } from "lucide-react";
import {
  isFirebaseClientConfigured,
  linkFirebaseGoogleAccount,
  mapFirebaseAuthError,
} from "../../auth/firebaseClient";
import type { UserPreferences, UserProfile, WorkspaceSummary } from "../../types/domain";

interface TownSettingsPanelProps {
  user: UserProfile;
  workspace: WorkspaceSummary;
  preferences: UserPreferences;
  auditOk: boolean;
  auditCount: number;
  onUpdatePrefs: (patch: Partial<UserPreferences>) => Promise<void>;
  onLinkFirebaseToken?: (idToken: string) => Promise<string[]>;
  onLogoutAll?: () => Promise<void>;
}

export function TownSettingsPanel({
  user,
  workspace,
  preferences,
  auditOk,
  auditCount,
  onUpdatePrefs,
  onLinkFirebaseToken,
  onLogoutAll,
}: TownSettingsPanelProps) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const linked = user.linked_methods ?? [];
  const canLinkGoogle =
    user.identity_provider === "firebase" &&
    isFirebaseClientConfigured() &&
    Boolean(onLinkFirebaseToken) &&
    !linked.includes("google.com");

  const handleLinkGoogle = async () => {
    if (!onLinkFirebaseToken) return;
    setBusy(true);
    setMsg(null);
    setErr(null);
    try {
      const idToken = await linkFirebaseGoogleAccount();
      await onLinkFirebaseToken(idToken);
      setMsg("Google account linked safely.");
    } catch (ex) {
      setErr(mapFirebaseAuthError(ex));
    } finally {
      setBusy(false);
    }
  };

  const handleLogoutAll = async () => {
    if (!onLogoutAll) return;
    setBusy(true);
    setErr(null);
    try {
      await onLogoutAll();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3 text-xs">
      <div className="rounded-xl border border-[#e2e8f0] bg-white p-3.5">
        <h3 className="font-bold text-[#0f172a]">{workspace.name}</h3>
        <dl className="mt-2 grid grid-cols-2 gap-1 text-[11px]">
          <dt className="text-[#64748b]">Owner / User</dt>
          <dd className="font-semibold">{user.display_name}</dd>
          <dt className="text-[#64748b]">Auth Provider</dt>
          <dd className="font-mono-tech">{user.identity_provider}</dd>
          <dt className="text-[#64748b]">Linked Methods</dt>
          <dd className="font-mono-tech">{linked.length > 0 ? linked.join(", ") : "—"}</dd>
          <dt className="text-[#64748b]">Your Role</dt>
          <dd className="font-mono-tech">{workspace.role}</dd>
          <dt className="text-[#64748b]">Audit Chain</dt>
          <dd className={auditOk ? "font-bold text-[#16a34a]" : "font-bold text-[#dc2626]"}>
            {auditOk ? `INTACT (${auditCount})` : "CHECK REQUIRED"}
          </dd>
        </dl>
      </div>

      <div className="space-y-2 rounded-xl border border-[#e2e8f0] bg-[#f8fafc] p-3.5">
        <div className="font-bold text-[#0f172a]">Account Security</div>
        {canLinkGoogle && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleLinkGoogle()}
            className="flex w-full items-center justify-center gap-2 rounded-lg border border-[#cbd5e1] bg-white px-3 py-2 font-semibold text-[#0f172a] hover:bg-[#ffffff] disabled:opacity-50"
          >
            <Link2 className="h-3.5 w-3.5" /> Link Google sign-in
          </button>
        )}
        {onLogoutAll && (
          <button
            type="button"
            disabled={busy}
            onClick={() => void handleLogoutAll()}
            className="flex w-full items-center justify-center gap-2 rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 font-semibold text-[#dc2626] hover:bg-[#efcfc9] disabled:opacity-50"
          >
            <LogOut className="h-3.5 w-3.5" /> Sign out all devices
          </button>
        )}
        {msg && <p className="text-[11px] font-semibold text-[#16a34a]">{msg}</p>}
        {err && <p className="text-[11px] font-semibold text-[#dc2626]">{err}</p>}
      </div>

      <div className="space-y-2 rounded-xl border border-[#e2e8f0] bg-[#f8fafc] p-3.5">
        <div className="font-bold text-[#0f172a]">Accessibility &amp; Performance</div>
        <label className="flex items-center justify-between gap-3">
          <span>Reduced motion</span>
          <input
            type="checkbox"
            checked={preferences.reduced_motion}
            onChange={(e) => void onUpdatePrefs({ reduced_motion: e.target.checked })}
          />
        </label>
        <label className="flex items-center justify-between gap-3">
          <span>Low-performance mode</span>
          <input
            type="checkbox"
            checked={preferences.low_performance}
            onChange={(e) => void onUpdatePrefs({ low_performance: e.target.checked })}
          />
        </label>
      </div>

      <a
        href="/study/"
        className="flex items-center justify-center gap-2 rounded-xl border border-[#bfdbfe] bg-[#eff6ff] px-3 py-2.5 font-semibold text-[#1e40af] hover:bg-[#d2e3ed]"
      >
        <BookOpen className="h-4 w-4" /> Open Study Studio (/study/)
      </a>
    </div>
  );
}
