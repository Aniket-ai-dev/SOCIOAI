import { useEffect, useState, type FormEvent } from "react";
import { ShieldCheck, Store } from "lucide-react";
import { socioApi } from "../../services/api";
import type { AgentProfile, MarketplaceOverview, ResourceType } from "../../types/domain";

interface MarketplacePanelProps {
  workspaceId: string;
  agents: AgentProfile[];
  canManage: boolean;
}

export function MarketplacePanel({ workspaceId, agents, canManage }: MarketplacePanelProps) {
  const [data, setData] = useState<MarketplaceOverview | null>(null);
  const [agentId, setAgentId] = useState(agents[0]?.agent_id ?? "");
  const [title, setTitle] = useState("");
  const [desc, setDesc] = useState("");
  const [price, setPrice] = useState("25");
  const [resource, setResource] = useState<ResourceType>("compute_units");
  const [visibility, setVisibility] = useState<"workspace" | "network_public">("network_public");
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    const ov = await socioApi.marketplaceOverview(workspaceId);
    setData(ov);
  };

  useEffect(() => {
    setError(null);
    void load().catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [workspaceId]);

  const handlePublish = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await socioApi.createListing(workspaceId, {
        agent_id: agentId || agents[0]?.agent_id || "",
        title: title.trim(),
        description: desc.trim(),
        capability_tags: ["verified"],
        resource_type: resource,
        price_units: Number(price),
        visibility,
      });
      setTitle("");
      setDesc("");
      await load();
    } catch (ex) {
      setError(ex instanceof Error ? ex.message : String(ex));
    }
  };

  return (
    <div className="space-y-3 text-xs">
      {error && (
        <div role="alert" className="rounded-lg border border-[#fecaca] bg-[#fef2f2] px-3 py-2 text-[11px] text-[#dc2626]">
          {error}
        </div>
      )}

      {data && (
        <div className="rounded-xl border border-[#bfdbfe] bg-[#eff6ff] p-2.5 text-[10.5px] text-[#1e40af]">
          <ShieldCheck className="mr-1 inline h-3.5 w-3.5" />
          {data.reputation_independence_note}
        </div>
      )}

      {canManage && (
        <form onSubmit={handlePublish} className="space-y-2 rounded-xl border border-[#e2e8f0] bg-white p-3">
          <div className="flex items-center gap-1.5 font-bold text-[#0f172a]">
            <Store className="h-3.5 w-3.5 text-[#2563eb]" /> Publish Service Listing
          </div>
          <div className="grid grid-cols-2 gap-2">
            <select
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="rounded-lg border border-[#e2e8f0] px-2 py-1.5 text-xs"
            >
              {agents.map((a) => (
                <option key={a.agent_id} value={a.agent_id}>
                  {a.name}
                </option>
              ))}
            </select>
            <select
              value={visibility}
              onChange={(e) => setVisibility(e.target.value as "workspace" | "network_public")}
              className="rounded-lg border border-[#e2e8f0] px-2 py-1.5 text-xs"
            >
              <option value="network_public">Public listing</option>
              <option value="workspace">Workspace only</option>
            </select>
          </div>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
            placeholder="Listing title (e.g. Verified Math Checking)"
            className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs"
          />
          <textarea
            value={desc}
            onChange={(e) => setDesc(e.target.value)}
            required
            rows={2}
            placeholder="Deliverable scope and verification rules"
            className="w-full rounded-lg border border-[#e2e8f0] px-2.5 py-1.5 text-xs"
          />
          <div className="grid grid-cols-2 gap-2">
            <select
              value={resource}
              onChange={(e) => setResource(e.target.value as ResourceType)}
              className="rounded-lg border border-[#e2e8f0] px-2 py-1.5 text-xs"
            >
              <option value="compute_units">compute_units</option>
              <option value="materials">materials</option>
              <option value="research_credits">research_credits</option>
              <option value="energy_units">energy_units</option>
            </select>
            <input
              type="number"
              min={0}
              value={price}
              onChange={(e) => setPrice(e.target.value)}
              className="rounded-lg border border-[#e2e8f0] px-2 py-1.5 text-xs"
            />
          </div>
          <button
            type="submit"
            className="w-full rounded-lg bg-[#2563eb] px-3 py-1.5 font-bold text-[#ffffff] hover:bg-[#1d4ed8]"
          >
            Publish Listing
          </button>
        </form>
      )}

      {data && (
        <>
          <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
            <div className="mb-1.5 font-bold text-[#0f172a]">
              Listings ({data.listings.length})
            </div>
            {data.listings.length === 0 ? (
              <p className="text-[11px] text-[#64748b]">No active listings yet.</p>
            ) : (
              <div className="space-y-1.5">
                {data.listings.map((l) => (
                  <div key={l.listing_id} className="rounded-lg border border-[#f1f5f9] p-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[#0f172a]">{l.title}</span>
                      <span className="font-mono-tech text-[10px] font-bold text-[#16a34a]">
                        {l.price_units} {l.resource_type}
                      </span>
                    </div>
                    <div className="text-[10px] text-[#64748b]">
                      {l.agent_name ?? l.agent_id} · {l.visibility} · {l.status}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="rounded-xl border border-[#e2e8f0] bg-white p-3">
            <div className="mb-1.5 font-bold text-[#0f172a]">
              Offers ({data.offers.length}) &amp; Agreements ({data.agreements.length})
            </div>
            {data.agreements.length === 0 && data.offers.length === 0 ? (
              <p className="text-[11px] text-[#64748b]">No offers or escrow agreements yet.</p>
            ) : (
              <div className="space-y-1.5">
                {data.offers.map((o) => (
                  <div key={o.offer_id} className="rounded bg-[#f8fafc] p-2 text-[10.5px]">
                    <div className="flex items-center justify-between gap-2">
                      <strong className="font-mono-tech">{o.offer_id}</strong>
                      <span className="font-bold">{o.status}</span>
                    </div>
                    <div>
                      {o.offered_units} {o.offered_resource_type} · {o.scope_summary}
                    </div>
                    {canManage && o.status === "pending" && o.provider_workspace_id === workspaceId && (
                      <div className="mt-1.5 flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => void socioApi.decideOffer(workspaceId, o.offer_id, "accept").then(load).catch((ex) => setError(String(ex)))}
                          className="rounded bg-[#16a34a] px-2 py-0.5 text-[10px] font-bold text-white"
                        >
                          Accept &amp; Escrow
                        </button>
                        <button
                          type="button"
                          onClick={() => void socioApi.decideOffer(workspaceId, o.offer_id, "reject").then(load).catch((ex) => setError(String(ex)))}
                          className="rounded border border-[#e2e8f0] bg-white px-2 py-0.5 text-[10px]"
                        >
                          Reject
                        </button>
                      </div>
                    )}
                  </div>
                ))}
                {data.agreements.map((agr) => (
                  <div key={agr.agreement_id} className="rounded border border-[#e2e8f0] p-2 text-[10.5px]">
                    <div className="flex items-center justify-between">
                      <strong className="font-mono-tech">{agr.agreement_id}</strong>
                      <span className="rounded-full bg-[#eff6ff] px-2 py-0.5 text-[9.5px] font-bold text-[#1e40af]">
                        {agr.status}
                      </span>
                    </div>
                    <div className="mt-0.5 font-mono-tech text-[9.5px] break-all text-[#64748b]">
                      terms_hash: {agr.terms_hash.slice(0, 20)}… · {agr.amount_units}{" "}
                      {agr.resource_type}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
