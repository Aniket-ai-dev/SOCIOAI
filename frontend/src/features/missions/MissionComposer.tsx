import { useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, Sparkles } from "lucide-react";
import type { TaskCategory } from "../../types/domain";

interface MissionComposerProps {
  busy: boolean;
  geminiConfigured: boolean;
  onSubmit: (input: {
    title: string;
    description: string;
    task_type?: TaskCategory;
    risk_level: "low" | "high";
  }) => Promise<void>;
}

const CATEGORIES: Array<{ value: TaskCategory | ""; label: string; badge: string }> = [
  { value: "", label: "Auto-detect category", badge: "Auto" },
  { value: "mathematics", label: "Mathematics equation (SymPy verified)", badge: "Verified" },
  { value: "education", label: "Class 10 math lesson (3-agent ADK + SymPy)", badge: "Verified" },
  { value: "writing", label: "Writing (human review required)", badge: "Limited" },
  { value: "research", label: "Research (citations unverified)", badge: "Limited" },
  { value: "data_analysis", label: "Data analysis (no sandbox yet)", badge: "Limited" },
  { value: "coding", label: "Coding (host execution blocked)", badge: "Blocked" },
];

export function MissionComposer({
  busy,
  geminiConfigured,
  onSubmit,
}: MissionComposerProps) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState(
    "Solve x**2 - 5*x + 6 = 0 and verify all real roots",
  );
  const [category, setCategory] = useState<TaskCategory | "">("");
  const [risk, setRisk] = useState<"low" | "high">("high");
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (description.trim().length < 5) {
      setError("Please describe your mission (at least 5 characters).");
      return;
    }
    setError(null);
    try {
      await onSubmit({
        title: title.trim(),
        description: description.trim(),
        task_type: category || undefined,
        risk_level: risk,
      });
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-3.5 text-xs">
      <div className="rounded-xl border border-[#b8d4c5] bg-[#f0fdf4] p-3 text-[#1f3b2e]">
        <div className="flex items-center gap-1.5 font-bold">
          <Sparkles className="h-3.5 w-3.5" /> Plan before execution
        </div>
        <p className="mt-1 leading-relaxed">
          SocioAI creates an inspectable plan first. Nothing runs until you review verification
          capabilities and click Approve &amp; Launch.
        </p>
      </div>

      <label className="block space-y-1 font-semibold text-[#0f172a]">
        <span>Mission title (optional)</span>
        <input
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="e.g. Verify quadratic roots"
          className="w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
        />
      </label>

      <label className="block space-y-1 font-semibold text-[#0f172a]">
        <span>What should your AI civilization accomplish?</span>
        <textarea
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          rows={4}
          required
          className="w-full rounded-lg border border-[#e2e8f0] bg-white px-3 py-2 text-xs leading-relaxed focus:border-[#2563eb] focus:outline-none"
        />
      </label>

      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
        <label className="block space-y-1 font-semibold text-[#0f172a]">
          <span>Task category</span>
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value as TaskCategory | "")}
            className="w-full rounded-lg border border-[#e2e8f0] bg-white px-2.5 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
          >
            {CATEGORIES.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </label>

        <label className="block space-y-1 font-semibold text-[#0f172a]">
          <span>Risk profile</span>
          <select
            value={risk}
            onChange={(e) => setRisk(e.target.value as "low" | "high")}
            className="w-full rounded-lg border border-[#e2e8f0] bg-white px-2.5 py-2 text-xs focus:border-[#2563eb] focus:outline-none"
          >
            <option value="high">High (Exploit highest Beta LCB)</option>
            <option value="low">Low (Allow bounded exploration)</option>
          </select>
        </label>
      </div>

      <div className="flex items-start gap-2 rounded-lg bg-[#f8fafc] p-2.5 text-[11px] text-[#486581]">
        {geminiConfigured ? (
          <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#16a34a]" />
        ) : (
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#9c6a1c]" />
        )}
        <span>
          {geminiConfigured
            ? "Both deterministic SymPy math missions and live 3-agent Gemini/ADK lessons are available."
            : "Deterministic SymPy math missions work offline right now. Configure GEMINI_API_KEY + GEMINI_MODEL to run live 3-agent ADK lessons."}
        </span>
      </div>

      {error && (
        <p className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[#dc2626]">
          {error}
        </p>
      )}

      <button
        type="submit"
        disabled={busy}
        className="w-full rounded-xl bg-[#2563eb] px-4 py-2.5 text-xs font-bold text-[#ffffff] hover:bg-[#1d4ed8] disabled:opacity-50"
      >
        {busy ? "Creating plan..." : "Create Mission & Preview Plan"}
      </button>
    </form>
  );
}
