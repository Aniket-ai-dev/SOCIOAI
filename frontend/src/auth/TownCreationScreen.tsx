import { useState, type FormEvent } from "react";
import { Building2 } from "lucide-react";
import { useAuth } from "../app/providers/AuthProvider";
import { useWorkspace } from "../app/providers/WorkspaceProvider";

export function TownCreationScreen({ onCreated }: { onCreated: () => void }) {
  const { user, logout } = useAuth();
  const { createWorkspace } = useWorkspace();
  const [townName, setTownName] = useState("My AI Civilization");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!townName.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      await createWorkspace(townName.trim());
      onCreated();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : String(ex));
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-[#e3f0f4] px-4 py-10">
      <form
        onSubmit={handleSubmit}
        className="w-full max-w-md space-y-5 rounded-[28px] border border-white/80 bg-white p-7 shadow-[0_18px_60px_rgba(15,23,42,0.08)]"
      >
        <div className="flex items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-[#2563eb] text-white shadow-sm">
            <Building2 className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-extrabold text-[#0f172a]">Found your first town</h1>
            <p className="text-xs text-[#64748b]">
              Signed in as {user?.display_name ?? "Owner"}
            </p>
          </div>
        </div>

        <label className="block space-y-1.5 text-xs font-semibold text-[#0f172a]">
          <span>Civilization / Workspace Name</span>
          <input
            value={townName}
            onChange={(e) => setTownName(e.target.value)}
            minLength={2}
            maxLength={80}
            required
            className="w-full rounded-2xl border border-[#e2e8f0] bg-[#f8fafc] px-3.5 py-2.5 text-sm focus:border-[#2563eb] focus:bg-white focus:outline-none"
          />
        </label>

        <p className="rounded-2xl bg-[#eff6ff] p-3.5 text-xs leading-relaxed text-[#1e40af]">
          Your workspace starts with <strong>usable</strong> access to the 3 verified core agents
          (Planner-Alpha, Writer-Beta, Solver-Gamma). Private missions, approvals, and artifacts
          remain strictly isolated to your workspace.
        </p>

        {err && (
          <p className="rounded-xl border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-xs text-[#991b1b]">
            {err}
          </p>
        )}

        <div className="flex items-center justify-between pt-1">
          <button
            type="button"
            onClick={() => void logout()}
            className="text-xs font-semibold text-[#64748b] underline hover:text-[#0f172a]"
          >
            Sign out
          </button>
          <button
            type="submit"
            disabled={busy}
            className="rounded-full bg-[#2563eb] px-5 py-2.5 text-xs font-bold text-white shadow-sm hover:bg-[#1d4ed8] disabled:opacity-50"
          >
            {busy ? "Creating..." : "Enter Isometric World"}
          </button>
        </div>
      </form>
    </main>
  );
}
