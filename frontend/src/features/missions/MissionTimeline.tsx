import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Play,
  RotateCcw,
  Square,
  XCircle,
} from "lucide-react";
import { socioApi } from "../../services/api";
import type { Mission, MissionArtifact, MissionStage } from "../../types/domain";

interface MissionTimelineProps {
  workspaceId: string;
  missions: Mission[];
  busyId: string | null;
  onApproveAndLaunch: (missionId: string) => Promise<void>;
  onLaunchQueued: (missionId: string) => Promise<void>;
  onReject: (missionId: string) => Promise<void>;
  onCancel: (missionId: string) => Promise<void>;
  onRetry: (missionId: string) => Promise<void>;
}

const STATUS_STYLE: Record<string, string> = {
  completed: "bg-[#f0fdf4] text-[#16a34a]",
  partially_verified: "bg-[#fffbeb] text-[#92400e]",
  awaiting_approval: "bg-[#eff6ff] text-[#2563eb]",
  queued: "bg-[#eff6ff] text-[#2563eb]",
  running: "bg-[#eff6ff] text-[#2563eb]",
  verifying: "bg-[#eff6ff] text-[#2563eb]",
  failed: "bg-[#fef2f2] text-[#dc2626]",
  cancelled: "bg-[#f1f5f9] text-[#64748b]",
  cancel_requested: "bg-[#fffbeb] text-[#92400e]",
  human_review_required: "bg-[#fffbeb] text-[#92400e]",
  unable_to_verify: "bg-[#f1f5f9] text-[#64748b]",
};

export function MissionTimeline({
  workspaceId,
  missions,
  busyId,
  onApproveAndLaunch,
  onLaunchQueued,
  onReject,
  onCancel,
  onRetry,
}: MissionTimelineProps) {
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [stagesMap, setStagesMap] = useState<Record<string, MissionStage[]>>({});
  const [artifactsMap, setArtifactsMap] = useState<Record<string, MissionArtifact[]>>({});
  const [detailErr, setDetailErr] = useState<string | null>(null);

  const toggleDetails = async (missionId: string) => {
    if (expandedId === missionId) {
      setExpandedId(null);
      return;
    }
    setExpandedId(missionId);
    setDetailErr(null);
    try {
      const [st, art] = await Promise.all([
        socioApi.missionStages(workspaceId, missionId),
        socioApi.missionArtifacts(workspaceId, missionId),
      ]);
      setStagesMap((prev) => ({ ...prev, [missionId]: st }));
      setArtifactsMap((prev) => ({ ...prev, [missionId]: art }));
    } catch (ex) {
      setDetailErr(ex instanceof Error ? ex.message : String(ex));
    }
  };

  if (missions.length === 0) {
    return (
      <p className="rounded-xl border border-dashed border-[#e2e8f0] p-5 text-center text-xs text-[#64748b]">
        No missions yet. Click <strong>Ask your network</strong> to create and run your first
        verified mission.
      </p>
    );
  }

  return (
    <div className="space-y-3 text-xs">
      {missions.map((m) => {
        const isBusy = busyId === m.mission_id;
        const badgeClass = STATUS_STYLE[m.status] ?? "bg-[#f1f5f9] text-[#334155]";
        const ver = m.result?.verification;
        const isExpanded = expandedId === m.mission_id;
        const stages = stagesMap[m.mission_id] ?? [];
        const artifacts = artifactsMap[m.mission_id] ?? [];

        return (
          <article
            key={m.mission_id}
            className="space-y-2.5 rounded-xl border border-[#e2e8f0] bg-white p-3.5 shadow-sm"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <h3 className="truncate font-bold text-[#0f172a]">{m.title}</h3>
                <div className="font-mono-tech text-[10px] text-[#64748b]">
                  {m.mission_id} · {m.task_type} · {m.verification_profile}
                </div>
              </div>
              <span
                className={`shrink-0 rounded-full px-2 py-0.5 font-mono-tech text-[10px] font-bold ${badgeClass}`}
              >
                {m.status}
              </span>
            </div>

            <p className="text-[11.5px] leading-relaxed text-[#334155]">{m.description}</p>

            {/* Plan preview & approval */}
            {m.status === "awaiting_approval" && m.plan && (
              <div className="space-y-2 rounded-lg border border-[#bfdbfe] bg-[#f4f8fb] p-3">
                <div className="font-bold text-[#2563eb]">Plan Preview (Approval Required)</div>
                <ol className="list-decimal space-y-1 pl-4 text-[11px] text-[#334155]">
                  {m.plan.stages.map((st) => (
                    <li key={st.order}>
                      <strong>{st.name}</strong>: {st.description}
                    </li>
                  ))}
                </ol>
                {m.plan.limitations.length > 0 && (
                  <div className="flex items-start gap-1.5 rounded bg-[#fffbeb] p-2 text-[10.5px] text-[#92400e]">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <span>{m.plan.limitations.join(" ")}</span>
                  </div>
                )}
                <div className="flex flex-wrap gap-2 pt-1">
                  <button
                    disabled={isBusy}
                    onClick={() => void onApproveAndLaunch(m.mission_id)}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#16a34a] px-3 py-1.5 text-[11px] font-bold text-[#ffffff] hover:bg-[#15803d] disabled:opacity-50"
                  >
                    <Play className="h-3 w-3" /> {isBusy ? "Running..." : "Approve & Launch"}
                  </button>
                  <button
                    disabled={isBusy}
                    onClick={() => void onReject(m.mission_id)}
                    className="rounded-lg border border-[#e2e8f0] bg-white px-3 py-1.5 text-[11px] font-semibold text-[#64748b] hover:bg-[#f8fafc]"
                  >
                    Reject
                  </button>
                </div>
              </div>
            )}

            {/* Verification result */}
            {ver && (
              <div
                className={`rounded-lg border p-2.5 text-[11px] ${
                  ver.status === "passed"
                    ? "border-[#b8d4c5] bg-[#f0fdf4] text-[#1f3b2e]"
                    : ver.status === "failed"
                      ? "border-[#fecaca] bg-[#fef2f2] text-[#8f2d23]"
                      : "border-[#fde68a] bg-[#fffbeb] text-[#92400e]"
                }`}
              >
                <div className="flex items-center gap-1.5 font-bold">
                  {ver.status === "passed" ? (
                    <CheckCircle2 className="h-3.5 w-3.5" />
                  ) : ver.status === "failed" ? (
                    <XCircle className="h-3.5 w-3.5" />
                  ) : (
                    <AlertTriangle className="h-3.5 w-3.5" />
                  )}
                  Verification: {ver.status} ({ver.verifier_version})
                </div>
                {m.result?.summary?.summary && (
                  <p className="mt-1">{m.result.summary.summary}</p>
                )}
                {ver.limitations.length > 0 && (
                  <p className="mt-1 text-[10px] opacity-85">
                    Limitations: {ver.limitations.join(" ")}
                  </p>
                )}
              </div>
            )}

            {m.error_text && !ver && (
              <p className="rounded bg-[#f7ecea] p-2 font-mono-tech text-[10px] text-[#dc2626]">
                {m.error_text}
              </p>
            )}

            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              {m.status === "queued" && (
                <button
                  disabled={isBusy}
                  onClick={() => void onLaunchQueued(m.mission_id)}
                  className="inline-flex items-center gap-1 rounded bg-[#16a34a] px-2.5 py-1 text-[10.5px] font-bold text-[#ffffff] hover:bg-[#15803d] disabled:opacity-50"
                >
                  <Play className="h-2.5 w-2.5" /> {isBusy ? "Running..." : "Launch"}
                </button>
              )}
              {["queued", "running", "awaiting_approval"].includes(m.status) && (
                <button
                  disabled={isBusy}
                  onClick={() => void onCancel(m.mission_id)}
                  className="inline-flex items-center gap-1 rounded border border-[#dc2626] bg-[#fef2f2] px-2 py-1 text-[10.5px] font-bold text-[#dc2626]"
                >
                  <Square className="h-2.5 w-2.5" /> Cancel
                </button>
              )}
              {m.status === "failed" && (
                <button
                  disabled={isBusy}
                  onClick={() => void onRetry(m.mission_id)}
                  className="inline-flex items-center gap-1 rounded border border-[#2563eb] bg-[#eff6ff] px-2 py-1 text-[10.5px] font-bold text-[#2563eb]"
                >
                  <RotateCcw className="h-2.5 w-2.5" /> Retry
                </button>
              )}
              <button
                type="button"
                onClick={() => void toggleDetails(m.mission_id)}
                className="ml-auto inline-flex items-center gap-1 rounded border border-[#e2e8f0] bg-[#f8fafc] px-2 py-1 text-[10.5px] font-semibold text-[#334155]"
              >
                {isExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                Stages &amp; Artifacts
              </button>
            </div>

            {isExpanded && (
              <div className="space-y-2 border-t border-[#e7dfd0] pt-2.5 text-[10.5px]">
                {detailErr && <p className="text-[#dc2626]">{detailErr}</p>}
                {stages.length > 0 && (
                  <div>
                    <div className="mb-1 font-bold text-[#0f172a]">Stages</div>
                    <ul className="space-y-1">
                      {stages.map((st) => (
                        <li
                          key={st.stage_id}
                          className="flex items-center justify-between rounded bg-[#f8fafc] px-2 py-1 font-mono-tech"
                        >
                          <span>
                            {st.stage_order}. {st.stage_name}
                            {st.agent_id ? ` (${st.agent_id})` : ""}
                          </span>
                          <span className="font-bold">{st.stage_status}</span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {artifacts.length > 0 && (
                  <div>
                    <div className="mb-1 font-bold text-[#0f172a]">Artifacts</div>
                    {artifacts.map((art) => (
                      <div
                        key={art.artifact_id}
                        className="space-y-1 rounded border border-[#e2e8f0] bg-[#faf7f0] p-2"
                      >
                        <div className="font-semibold text-[#0f172a]">{art.title}</div>
                        <div className="truncate font-mono-tech text-[9.5px] text-[#64748b]">
                          {art.storage_backend} · sha256: {art.content_hash.slice(0, 16)}…
                        </div>
                        {art.content && (
                          <pre className="campus-scroll max-h-32 overflow-auto whitespace-pre-wrap rounded bg-white p-1.5 font-mono-tech text-[9px] text-[#334155]">
                            {art.content.slice(0, 1200)}
                          </pre>
                        )}
                      </div>
                    ))}
                  </div>
                )}
                {stages.length === 0 && artifacts.length === 0 && !detailErr && (
                  <p className="text-[#64748b]">No stage or artifact records persisted yet.</p>
                )}
              </div>
            )}
          </article>
        );
      })}
    </div>
  );
}
