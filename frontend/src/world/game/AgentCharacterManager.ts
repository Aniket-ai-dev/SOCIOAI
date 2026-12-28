import Phaser from "phaser";
import type {
  AgentProfile,
  CharacterState,
  Mission,
  TownBuildingState,
} from "../../types/domain";
import { computeDepth, DEPTH_LAYER, tileToWorld, type TileCoord } from "./IsoProjection";
import { findPath } from "./PathfindingManager";
import { createCharacterTexture } from "./WorldAssetLoader";
import type { WorldMapData } from "./WorldMap";

interface CitizenNode {
  agent: AgentProfile;
  state: CharacterState;
  tile: TileCoord;
  homeTile: TileCoord;
  container: Phaser.GameObjects.Container;
  sprite: Phaser.GameObjects.Image;
  ring: Phaser.GameObjects.Arc;
  barFill: Phaser.GameObjects.Rectangle;
  badgeText: Phaser.GameObjects.Text;
  bobPhase: number;
  moving: boolean;
}

const OWNER_PALETTE = ["#2f6c8f", "#2f6b4f", "#6a4f85", "#9c632b", "#317a78", "#9e4138"];

function hashColor(id: string): string {
  let h = 0;
  for (let i = 0; i < id.length; i += 1) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return OWNER_PALETTE[h % OWNER_PALETTE.length];
}

function roleHat(agent: AgentProfile): string {
  if (agent.skills.includes("lesson_planning")) return "#58aee0";
  if (agent.skills.includes("lesson_writing")) return "#5eb876";
  if (agent.skills.includes("math_solving")) return "#a67cc9";
  return "#d4a84a";
}

/** Pure derivation from backend agent & active mission state — never fakes activity. */
export function deriveCharacterState(
  agent: AgentProfile,
  activeMissions: Mission[],
  emergencyStopped: boolean,
): CharacterState {
  if (agent.status === "revoked") return "revoked";
  if (agent.status === "paused" || emergencyStopped) return "paused";
  if (!agent.verified_identity) return "quarantined";
  if (agent.reputation.verified_failures > 0 && agent.reputation.mean < 0.45) {
    return "failed";
  }
  // Truthful state: only mark ADK education agents working/thinking during education missions.
  const activeEducation = activeMissions.filter(
    (m) =>
      m.task_type === "education" &&
      (m.status === "running" || m.status === "verifying"),
  );
  if (
    activeEducation.length > 0 &&
    ["planner-alpha", "writer-beta", "solver-gamma"].includes(agent.agent_id)
  ) {
    return activeEducation.some((m) => m.status === "verifying") ? "thinking" : "working";
  }
  if (agent.reputation.verified_passes > 0 && agent.reputation.mean >= 0.58) {
    return "verified_success";
  }
  return "idle";
}

function homeTileForAgent(agent: AgentProfile, idx: number): TileCoord {
  // Spread citizens cleanly in isometric screen space so badges never overlap.
  if (agent.agent_id === "planner-alpha") return { tx: 14, ty: 22 };
  if (agent.agent_id === "writer-beta") return { tx: 18, ty: 19 };
  if (agent.agent_id === "solver-gamma") return { tx: 28, ty: 20 };
  return { tx: 20 + (idx % 5), ty: 23 + Math.floor(idx / 5) };
}

const STATE_RING_COLOR: Record<CharacterState, number> = {
  idle: 0x38d185,
  walking: 0x4fc3f7,
  working: 0x4fc3f7,
  thinking: 0xf2c94c,
  verified_success: 0x38d185,
  failed: 0xe05246,
  paused: 0x9aa5b1,
  quarantined: 0xc48a1d,
  revoked: 0xa63d2f,
};

export class AgentCharacterManager {
  private nodes = new Map<string, CitizenNode>();
  private novaContainer: Phaser.GameObjects.Container | null = null;
  private novaPhase = 0;

  constructor(
    private readonly scene: Phaser.Scene,
    private readonly map: WorldMapData,
    private readonly onSelectAgent: (agentId: string) => void,
  ) {}

  spawnNovaGuide(): void {
    const pos = tileToWorld(23, 15);
    const sprite = this.scene.add.image(0, 0, "char_nova").setDisplaySize(28, 38);
    const tag = this.scene.add
      .text(0, -32, "NOVA · Guide", {
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
        fontSize: "9px",
        fontStyle: "bold",
        color: "#1f2933",
        backgroundColor: "#f6e05e",
        padding: { x: 5, y: 1.5 },
      })
      .setOrigin(0.5);
    this.novaContainer = this.scene.add
      .container(pos.x, pos.y, [sprite, tag])
      .setDepth(computeDepth(23, 15, DEPTH_LAYER.character));
  }

  sync(
    agents: AgentProfile[],
    activeMissions: Mission[],
    emergencyStopped: boolean,
    selectedAgentId: string | null,
    townBuildings?: TownBuildingState[],
  ): void {
    // Map assigned agents to their persisted building doorway tiles (authoritative backend data).
    const assignedHome = new Map<string, TileCoord>();
    for (const b of townBuildings ?? []) {
      b.assigned_agents.forEach((ag, slotIdx) => {
        assignedHome.set(ag.agent_id, {
          tx: Math.min(42, b.tx + 1 + (slotIdx % Math.max(1, b.foot_w - 1))),
          ty: Math.min(31, b.ty + b.foot_h + (slotIdx >= 3 ? 1 : 0)),
        });
      });
    }
    // Keep starter slice clean: show core citizens + up to 6 active others
    const sorted = [...agents].sort((a, b) => {
      const aCore = ["planner-alpha", "writer-beta", "solver-gamma"].includes(a.agent_id) ? 0 : 1;
      const bCore = ["planner-alpha", "writer-beta", "solver-gamma"].includes(b.agent_id) ? 0 : 1;
      return aCore - bCore || b.reputation.lcb - a.reputation.lcb;
    });
    const visible = sorted.slice(0, 8);
    const keepIds = new Set(visible.map((a) => a.agent_id));

    for (const [id, node] of this.nodes.entries()) {
      if (!keepIds.has(id)) {
        node.container.destroy();
        this.nodes.delete(id);
      }
    }

    visible.forEach((agent, idx) => {
      const state = deriveCharacterState(agent, activeMissions, emergencyStopped);
      const home = assignedHome.get(agent.agent_id) ?? homeTileForAgent(agent, idx);
      const ringCol =
        agent.agent_id === selectedAgentId ? 0xf2c94c : STATE_RING_COLOR[state];
      const texKey = createCharacterTexture(
        this.scene,
        `iso_agent_${agent.agent_id}`,
        hashColor(agent.owner_id),
        roleHat(agent),
        agent.verified_identity ? "#61e09f" : "#e05246",
      );
      const badgeSymbol =
        state === "working"
          ? "⚙"
          : state === "thinking"
            ? "?"
            : state === "paused" || state === "revoked"
              ? "🔒"
              : state === "failed" || state === "quarantined"
                ? "!"
                : "✓";

      let node = this.nodes.get(agent.agent_id);
      if (!node) {
        const pos = tileToWorld(home.tx, home.ty);
        const ring = this.scene.add
          .circle(0, 2, 13, ringCol, 0.2)
          .setStrokeStyle(2, ringCol);
        const sprite = this.scene.add.image(0, -14, texKey).setDisplaySize(26, 36);
        const barBg = this.scene.add.rectangle(0, -37, 30, 5, 0x1f2933, 0.9);
        const barFill = this.scene.add
          .rectangle(
            -14,
            -37,
            Math.max(2, Math.round(28 * agent.reputation.mean)),
            3,
            agent.reputation.mean >= 0.45 ? 0x45d17d : 0xe05246,
            1,
          )
          .setOrigin(0, 0.5);
        const nameTxt = this.scene.add
          .text(0, -45, agent.name.slice(0, 14), {
            fontFamily: "Inter, Segoe UI, sans-serif",
            fontSize: "9px",
            fontStyle: "bold",
            color: "#fbf8f1",
            backgroundColor: "rgba(31,41,51,0.88)",
            padding: { x: 4, y: 1.5 },
          })
          .setOrigin(0.5, 1);
        const badgeText = this.scene.add
          .text(14, -24, badgeSymbol, {
            fontSize: "9px",
            fontStyle: "bold",
            color: "#fbf8f1",
            backgroundColor:
              state === "failed" || state === "revoked" ? "#a63d2f" : "#2f6b4f",
            padding: { x: 2.5, y: 1 },
          })
          .setOrigin(0.5);

        const container = this.scene.add
          .container(pos.x, pos.y, [ring, sprite, barBg, barFill, nameTxt, badgeText])
          .setSize(40, 54)
          .setInteractive({ useHandCursor: true })
          .setDepth(computeDepth(home.tx, home.ty, DEPTH_LAYER.character));
        container.on("pointerdown", () => this.onSelectAgent(agent.agent_id));
        node = {
          agent,
          state,
          tile: { ...home },
          homeTile: { ...home },
          container,
          sprite,
          ring,
          barFill,
          badgeText,
          bobPhase: idx * 0.7,
          moving: false,
        };
        this.nodes.set(agent.agent_id, node);
      } else {
        node.agent = agent;
        node.state = state;
        node.ring.setStrokeStyle(agent.agent_id === selectedAgentId ? 3 : 2, ringCol);
        node.barFill
          .setSize(Math.max(2, Math.round(28 * agent.reputation.mean)), 3)
          .setFillStyle(agent.reputation.mean >= 0.45 ? 0x45d17d : 0xe05246, 1);
        node.badgeText.setText(badgeSymbol);
        node.container.setAlpha(state === "revoked" ? 0.55 : state === "paused" ? 0.75 : 1);
      }
    });
  }

  walkAgentToTile(agentId: string, goal: TileCoord, reducedMotion: boolean): void {
    const node = this.nodes.get(agentId);
    if (!node || node.moving) return;
    if (reducedMotion) {
      const target = tileToWorld(goal.tx, goal.ty);
      node.tile = { ...goal };
      node.container.setPosition(target.x, target.y);
      node.container.setDepth(computeDepth(goal.tx, goal.ty, DEPTH_LAYER.character));
      return;
    }
    const path = findPath(this.map, node.tile, goal);
    if (path.length <= 1) return;
    node.moving = true;
    const stepNext = (index: number) => {
      if (index >= path.length) {
        node.moving = false;
        return;
      }
      const next = path[index];
      const pt = tileToWorld(next.tx, next.ty);
      node.tile = { ...next };
      this.scene.tweens.add({
        targets: node.container,
        x: pt.x,
        y: pt.y,
        duration: 190,
        ease: "Linear",
        onUpdate: () => {
          node.container.setDepth(computeDepth(next.tx, next.ty, DEPTH_LAYER.character));
        },
        onComplete: () => stepNext(index + 1),
      });
    };
    stepNext(1);
  }

  getAgentWorldPosition(agentId: string): { x: number; y: number } | null {
    const node = this.nodes.get(agentId);
    return node ? { x: node.container.x, y: node.container.y } : null;
  }

  tick(dtSeconds: number, reducedMotion: boolean): void {
    if (reducedMotion) return;
    if (this.novaContainer) {
      this.novaPhase += dtSeconds * 2.2;
      this.novaContainer.y =
        tileToWorld(23, 15).y + Math.sin(this.novaPhase) * 2;
    }
    for (const node of this.nodes.values()) {
      if (node.state === "paused" || node.state === "revoked") continue;
      const speed = node.state === "working" || node.moving ? 10 : 2.1;
      const amp = node.state === "working" || node.moving ? 2.6 : 0.9;
      node.bobPhase += dtSeconds * speed;
      node.sprite.setY(-14 + Math.sin(node.bobPhase) * amp);
    }
  }
}
