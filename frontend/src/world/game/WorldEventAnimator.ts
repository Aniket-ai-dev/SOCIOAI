import Phaser from "phaser";
import type { NormalizedEvent } from "../../types/domain";
import type { AgentCharacterManager } from "./AgentCharacterManager";
import type { BuildingManager } from "./BuildingManager";
import { DEPTH_LAYER } from "./IsoProjection";

/** Translates real normalized backend events into truthful world visual feedback. */
export class WorldEventAnimator {
  private fxGraphics: Phaser.GameObjects.Graphics;

  constructor(
    private readonly scene: Phaser.Scene,
    private readonly buildings: BuildingManager,
    private readonly characters: AgentCharacterManager,
  ) {
    this.fxGraphics = scene.add.graphics().setDepth(DEPTH_LAYER.fx);
  }

  private burst(x: number, y: number, color: number, reducedMotion: boolean, count = 10): void {
    if (reducedMotion) return;
    for (let i = 0; i < count; i += 1) {
      const p = this.scene.add
        .rectangle(x, y, 5, 5, color, 1)
        .setDepth(DEPTH_LAYER.fx + 5);
      const ang = (Math.PI * 2 * i) / count;
      const dist = 22 + (i % 3) * 10;
      this.scene.tweens.add({
        targets: p,
        x: x + Math.cos(ang) * dist,
        y: y + Math.sin(ang) * dist - 14,
        alpha: 0,
        duration: 580,
        ease: "Cubic.easeOut",
        onComplete: () => p.destroy(),
      });
    }
  }

  private flashLabel(x: number, y: number, text: string, bg: string): void {
    const label = this.scene.add
      .text(x, y - 48, text, {
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
        fontSize: "10px",
        fontStyle: "bold",
        color: "#fbf8f1",
        backgroundColor: bg,
        padding: { x: 7, y: 3 },
      })
      .setOrigin(0.5)
      .setDepth(DEPTH_LAYER.marker + 500);
    this.scene.tweens.add({
      targets: label,
      y: y - 76,
      alpha: 0,
      duration: 2100,
      onComplete: () => label.destroy(),
    });
  }

  play(evt: NormalizedEvent, reducedMotion: boolean): void {
    switch (evt.type) {
      case "discovery.decision": {
        const plaza = this.buildings.getWorldCenter("discovery_plaza");
        const selected = typeof evt.data.selected_agent_id === "string"
          ? evt.data.selected_agent_id
          : null;
        if (plaza && selected) {
          const agentPos = this.characters.getAgentWorldPosition(selected);
          if (agentPos && !reducedMotion) {
            this.fxGraphics.clear();
            this.fxGraphics.lineStyle(3, 0x45d17d, 0.9);
            this.fxGraphics.lineBetween(plaza.x, plaza.y - 12, agentPos.x, agentPos.y - 12);
            this.scene.time.delayedCall(1200, () => this.fxGraphics.clear());
          }
          this.characters.walkAgentToTile(selected, { tx: 22, ty: 19 }, reducedMotion);
        }
        break;
      }
      case "mission.stage.started":
      case "task.stage": {
        const ws = this.buildings.getWorldCenter("workshop");
        if (ws) {
          this.burst(ws.x, ws.y - 24, 0x4fc3f7, reducedMotion, 8);
          this.flashLabel(ws.x, ws.y, String(evt.data.stage ?? "WORKING").toUpperCase(), "#2f4858");
        }
        break;
      }
      case "verification.completed":
      case "task.verified": {
        const tower = this.buildings.getWorldCenter("verification_tower");
        const status = String(evt.data.verification_status ?? evt.data.overall_outcome ?? "");
        const passed = status === "passed" || status === "pass";
        if (tower) {
          this.burst(tower.x, tower.y - 44, passed ? 0x61e09f : 0xe05246, reducedMotion, 14);
          this.flashLabel(
            tower.x,
            tower.y - 28,
            passed ? "VERIFIED" : status.toUpperCase() || "CHECK DONE",
            passed ? "#2f6b4f" : "#a63d2f",
          );
        }
        break;
      }
      case "mission.completed": {
        const ws = this.buildings.getWorldCenter("workshop");
        if (ws) {
          this.burst(ws.x, ws.y - 30, 0x61e09f, reducedMotion, 12);
          this.flashLabel(ws.x, ws.y - 20, "MISSION VERIFIED", "#2f6b4f");
        }
        break;
      }
      case "mission.failed": {
        const ws = this.buildings.getWorldCenter("workshop");
        if (ws) {
          this.burst(ws.x, ws.y - 26, 0xe05246, reducedMotion, 10);
          this.flashLabel(ws.x, ws.y - 16, "MISSION FAILED", "#a63d2f");
        }
        break;
      }
      case "security.rejected": {
        const gate = this.buildings.getWorldCenter("security_gate");
        if (gate) {
          this.burst(gate.x, gate.y - 20, 0xe05246, reducedMotion, 12);
          this.flashLabel(gate.x, gate.y - 16, "BLOCKED AT GATE", "#a63d2f");
        }
        break;
      }
      case "control.emergency_stop": {
        const gate = this.buildings.getWorldCenter("security_gate");
        if (gate) this.flashLabel(gate.x, gate.y - 18, "EMERGENCY STOP", "#a63d2f");
        break;
      }
      default:
        break;
    }
  }
}
