import Phaser from "phaser";
import type { BuildingStatus, TownBuildingState } from "../../types/domain";
import { computeDepth, DEPTH_LAYER, tileToWorld } from "./IsoProjection";
import { buildingCenterTile, type MapBuildingDef } from "./WorldMap";

interface BuildingNode {
  def: MapBuildingDef;
  sprite: Phaser.GameObjects.Image;
  pinBg: Phaser.GameObjects.Graphics;
  pinIcon: Phaser.GameObjects.Graphics;
  labelPill: Phaser.GameObjects.Graphics;
  label: Phaser.GameObjects.Text;
  levelBadge: Phaser.GameObjects.Text;
  levelBg: Phaser.GameObjects.Graphics;
  zone: Phaser.GameObjects.Zone;
  pinCenterX: number;
  pinCenterY: number;
}

const SKIN_TINTS: Record<string, number | null> = {
  default: null,
  timber_warm: 0xffe8c2,
  verdigris_copper: 0xd0f0e0,
  imperial_linen: 0xf7f0d6,
};

const RING_COLORS: Record<BuildingStatus, number> = {
  OK: 0x2563eb,
  WARNING: 0xd97706,
  BLOCKED: 0xdc2626,
  ACTIVE: 0x16a34a,
};

const INNER_TINTS: Record<BuildingStatus, number> = {
  OK: 0xeff6ff,
  WARNING: 0xfffbeb,
  BLOCKED: 0xfef2f2,
  ACTIVE: 0xf0fdf4,
};

function shortTitle(label: string): string {
  return label
    .toLowerCase()
    .split(" ")
    .map((w) => (w ? w[0].toUpperCase() + w.slice(1) : ""))
    .join(" ");
}

function drawGlyph(
  g: Phaser.GameObjects.Graphics,
  buildingId: string,
  cx: number,
  cy: number,
  locked: boolean,
  color: number,
): void {
  g.clear();
  if (locked) {
    g.lineStyle(2.5, color, 1);
    g.strokeCircle(cx, cy - 3, 5);
    g.fillStyle(color, 1);
    g.fillRoundedRect(cx - 7, cy - 2, 14, 10, 2);
    g.fillStyle(0xffffff, 1);
    g.fillCircle(cx, cy + 3, 1.8);
    return;
  }

  g.fillStyle(color, 1);
  g.lineStyle(2, color, 1);

  switch (buildingId) {
    case "town_hall":
      // Classical pediment + columns
      g.fillTriangle(cx - 8, cy - 3, cx + 8, cy - 3, cx, cy - 10);
      g.fillRect(cx - 7, cy - 2, 2.5, 9);
      g.fillRect(cx - 1.25, cy - 2, 2.5, 9);
      g.fillRect(cx + 4.5, cy - 2, 2.5, 9);
      g.fillRect(cx - 8.5, cy + 7, 17, 2.5);
      break;
    case "discovery_plaza":
      // Compass diamond
      g.strokeCircle(cx, cy, 8);
      g.fillTriangle(cx, cy - 6, cx + 3.5, cy, cx - 3.5, cy);
      g.fillStyle(0x94a3b8, 1);
      g.fillTriangle(cx, cy + 6, cx + 3.5, cy, cx - 3.5, cy);
      break;
    case "workshop":
      // Spark / drafting node
      g.fillRoundedRect(cx - 7, cy - 6, 14, 11, 2.5);
      g.fillStyle(0xffffff, 1);
      g.fillRect(cx - 4, cy - 3, 8, 2);
      g.fillRect(cx - 4, cy + 1, 5, 2);
      break;
    case "verification_tower":
      // Shield check
      g.beginPath();
      g.moveTo(cx, cy - 9);
      g.lineTo(cx + 7.5, cy - 5.5);
      g.lineTo(cx + 6.5, cy + 2.5);
      g.lineTo(cx, cy + 9);
      g.lineTo(cx - 6.5, cy + 2.5);
      g.lineTo(cx - 7.5, cy - 5.5);
      g.closePath();
      g.fillPath();
      g.lineStyle(2.2, 0xffffff, 1);
      g.beginPath();
      g.moveTo(cx - 3.5, cy);
      g.lineTo(cx - 1, cy + 3);
      g.lineTo(cx + 4, cy - 3);
      g.strokePath();
      break;
    case "security_gate":
      // Gate arch
      g.fillRoundedRect(cx - 8, cy - 7, 16, 15, 3);
      g.fillStyle(0xffffff, 1);
      g.fillRoundedRect(cx - 4.5, cy - 2, 9, 10, 3);
      break;
    default:
      g.fillCircle(cx, cy, 5);
  }
}

export class BuildingManager {
  private nodes = new Map<string, BuildingNode>();
  private gateBars: Phaser.GameObjects.Graphics | null = null;

  constructor(
    private readonly scene: Phaser.Scene,
    private readonly onSelect: (buildingId: string) => void,
  ) {}

  placeBuildings(buildings: MapBuildingDef[]): void {
    for (const def of buildings) {
      const center = buildingCenterTile(def);
      const pos = tileToWorld(center.tx, center.ty);
      const footDepth = computeDepth(
        def.tx + def.footW - 1,
        def.ty + def.footH - 1,
        def.id === "discovery_plaza" ? DEPTH_LAYER.foundation : DEPTH_LAYER.building,
      );

      const sprite = this.scene.add
        .image(pos.x, pos.y + 10, `bldg_${def.id}`)
        .setOrigin(0.5, 0.78)
        .setDepth(footDepth);

      const zone = this.scene.add
        .zone(pos.x, pos.y - (def.id === "discovery_plaza" ? 4 : 26), 160, 118)
        .setInteractive({ useHandCursor: true })
        .setDepth(footDepth + 2);
      zone.on("pointerdown", () => this.onSelect(def.id));
      zone.on("pointerover", () => sprite.setTint(0xfffbe8));
      zone.on("pointerout", () => sprite.clearTint());

      const pinCenterX = pos.x;
      const pinCenterY =
        pos.y -
        (def.id === "discovery_plaza"
          ? 64
          : def.id === "security_gate"
            ? 106 + def.heightUnits * 11
            : 96 + def.heightUnits * 11);

      const pinDepth = DEPTH_LAYER.marker + center.tx + center.ty;

      // Elevated circular pin badge inspired by sunlit adventure maps
      const pinBg = this.scene.add.graphics().setDepth(pinDepth);
      const pinIcon = this.scene.add.graphics().setDepth(pinDepth + 1);
      const labelPill = this.scene.add.graphics().setDepth(pinDepth);

      const pinHit = this.scene.add
        .circle(pinCenterX, pinCenterY, 24, 0xffffff, 0.001)
        .setInteractive({ useHandCursor: true })
        .setDepth(pinDepth + 3);
      pinHit.on("pointerdown", () => this.onSelect(def.id));

      const label = this.scene.add
        .text(pinCenterX, pinCenterY + 30, shortTitle(def.label), {
          fontFamily: "Inter, Segoe UI, system-ui, sans-serif",
          fontSize: "10.5px",
          fontStyle: "bold",
          color: "#0f172a",
        })
        .setOrigin(0.5)
        .setDepth(pinDepth + 2)
        .setInteractive({ useHandCursor: true });
      label.on("pointerdown", () => this.onSelect(def.id));

      const levelBg = this.scene.add.graphics().setDepth(pinDepth + 2);
      const levelBadge = this.scene.add
        .text(pinCenterX + 19, pinCenterY - 17, "Lv.1", {
          fontFamily: "JetBrains Mono, ui-monospace, monospace",
          fontSize: "8.5px",
          fontStyle: "bold",
          color: "#ffffff",
        })
        .setOrigin(0.5)
        .setDepth(pinDepth + 3);

      const node: BuildingNode = {
        def,
        sprite,
        pinBg,
        pinIcon,
        labelPill,
        label,
        levelBadge,
        levelBg,
        zone,
        pinCenterX,
        pinCenterY,
      };
      this.paintNodeBadge(node, def.status, false, 1, false);
      this.nodes.set(def.id, node);
    }

    this.gateBars = this.scene.add.graphics().setDepth(DEPTH_LAYER.fx);
  }

  private paintNodeBadge(
    node: BuildingNode,
    status: BuildingStatus,
    locked: boolean,
    level: number,
    upgrading: boolean,
  ): void {
    const cx = node.pinCenterX;
    const cy = node.pinCenterY;
    const ring = locked ? 0x64748b : RING_COLORS[status];
    const inner = locked ? 0xf1f5f9 : INNER_TINTS[status];

    node.pinBg.clear();
    // Soft ambient shadow
    node.pinBg.fillStyle(0x0f172a, 0.16);
    node.pinBg.fillCircle(cx, cy + 4, 23);
    // Crisp white outer medallion
    node.pinBg.fillStyle(0xffffff, 0.98);
    node.pinBg.fillCircle(cx, cy, 22);
    // Colored status ring
    node.pinBg.lineStyle(3.5, ring, 1);
    node.pinBg.strokeCircle(cx, cy, 19);
    // Inner soft tint
    node.pinBg.fillStyle(inner, 1);
    node.pinBg.fillCircle(cx, cy, 16);

    drawGlyph(node.pinIcon, node.def.id, cx, cy, locked, ring);

    // White rounded pill behind label
    const pw = Math.max(66, node.label.width + 16);
    const ph = 18;
    node.labelPill.clear();
    node.labelPill.fillStyle(0x0f172a, 0.12);
    node.labelPill.fillRoundedRect(cx - pw / 2, node.label.y - ph / 2 + 2, pw, ph, 9);
    node.labelPill.fillStyle(0xffffff, 0.96);
    node.labelPill.fillRoundedRect(cx - pw / 2, node.label.y - ph / 2, pw, ph, 9);
    node.labelPill.lineStyle(1, 0xe2e8f0, 1);
    node.labelPill.strokeRoundedRect(cx - pw / 2, node.label.y - ph / 2, pw, ph, 9);

    // Compact level chip on top-right edge of circle
    node.levelBadge.setText(upgrading ? `L${level}↑` : `L${level}`);
    const lw = Math.max(24, node.levelBadge.width + 8);
    const lh = 13;
    node.levelBg.clear();
    node.levelBg.fillStyle(locked ? 0x64748b : ring, 1);
    node.levelBg.fillRoundedRect(
      node.levelBadge.x - lw / 2,
      node.levelBadge.y - lh / 2,
      lw,
      lh,
      6.5,
    );
  }

  updateStatuses(
    statusMap: Record<string, BuildingStatus>,
    emergencyStopped: boolean,
    townBuildings?: TownBuildingState[],
  ): void {
    const byKey = new Map((townBuildings ?? []).map((b) => [b.building_key, b]));
    for (const [id, node] of this.nodes.entries()) {
      const state = byKey.get(id);
      const locked =
        emergencyStopped ||
        state?.construction_state === "paused" ||
        state?.construction_state === "locked";
      const effective: BuildingStatus = emergencyStopped
        ? "BLOCKED"
        : state?.construction_state === "paused" || state?.construction_state === "locked"
          ? "WARNING"
          : (statusMap[id] ?? "OK");

      this.paintNodeBadge(
        node,
        effective,
        locked && id !== "town_hall" && id !== "security_gate"
          ? true
          : emergencyStopped && id === "security_gate",
        state?.level ?? 1,
        state?.construction_state === "upgrading",
      );

      if (state) {
        const tint = SKIN_TINTS[state.cosmetic_skin] ?? null;
        if (tint !== null) node.sprite.setTint(tint);
        else node.sprite.clearTint();
      }
    }

    if (this.gateBars) {
      this.gateBars.clear();
      const gate = this.nodes.get("security_gate");
      if (gate && emergencyStopped) {
        const c = buildingCenterTile(gate.def);
        const p = tileToWorld(c.tx, c.ty);
        this.gateBars.fillStyle(0xdc2626, 0.92);
        for (let dx = -28; dx <= 28; dx += 10) {
          this.gateBars.fillRect(p.x + dx, p.y - 26, 4, 42);
        }
        this.gateBars.fillRect(p.x - 32, p.y - 16, 68, 4);
        this.gateBars.fillRect(p.x - 32, p.y - 2, 68, 4);
      }
    }
  }

  getScreenRect(
    buildingId: string,
  ): { x: number; y: number; width: number; height: number } | null {
    const node = this.nodes.get(buildingId);
    const cam = this.scene.cameras?.main;
    if (!node || !cam) return null;
    const z = cam.zoom;
    const b = node.sprite.getBounds();
    return {
      x: (b.x - cam.worldView.x) * z,
      y: (b.y - cam.worldView.y) * z,
      width: b.width * z,
      height: b.height * z,
    };
  }

  getWorldCenter(buildingId: string): { x: number; y: number } | null {
    const node = this.nodes.get(buildingId);
    if (!node) return null;
    const c = buildingCenterTile(node.def);
    return tileToWorld(c.tx, c.ty);
  }
}
