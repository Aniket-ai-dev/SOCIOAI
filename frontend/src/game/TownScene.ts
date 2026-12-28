import Phaser from "phaser";
import { agentHealthState, isQuarantinedAgent } from "../narrator";
import type { AgentProfile, BuildingStatus, LiveEvent, ScreenRect } from "../types";

interface BuildingDef {
  id: string;
  label: string;
  sublabel: string;
  tx: number;
  ty: number;
  tw: number;
  th: number;
  roofPalette: [string, string, string];
  wallType: "stone" | "oak" | "spruce" | "slate" | "plaza" | "quarantine";
  accent: string;
}

interface AgentSpriteNode {
  agent: AgentProfile;
  container: Phaser.GameObjects.Container;
  sprite: Phaser.GameObjects.Image;
  ring: Phaser.GameObjects.Rectangle;
  nameText: Phaser.GameObjects.Text;
  xpFill: Phaser.GameObjects.Rectangle;
  badgeBg: Phaser.GameObjects.Rectangle;
  badgeTxt: Phaser.GameObjects.Text;
  homeX: number;
  homeY: number;
  isMoving: boolean;
  bobPhase: number;
}

const TILE = 32;
const MAP_W = 36;
const MAP_H = 22;
const WORLD_W = MAP_W * TILE;
const WORLD_H = MAP_H * TILE;
const SLOT_DX = 74;
const SLOT_DY = 58;
const MAX_PRIMARY_SLOTS = 4;
const MAX_QUARANTINE_SLOTS = 3;

const BUILDINGS: BuildingDef[] = [
  {
    id: "hall",
    label: "TOWN HALL",
    sublabel: "ID & Registry",
    tx: 14,
    ty: 2,
    tw: 8,
    th: 3,
    roofPalette: ["#334f63", "#253b4a", "#496d85"],
    wallType: "stone",
    accent: "#e2b857",
  },
  {
    id: "plaza",
    label: "DISCOVERY PLAZA",
    sublabel: "Beta LCB Math",
    tx: 14,
    ty: 8,
    tw: 8,
    th: 4,
    roofPalette: ["#c4b79c", "#a89a7f", "#ddd2bb"],
    wallType: "plaza",
    accent: "#4aa3c7",
  },
  {
    id: "planner",
    label: "PLANNER STUDIO",
    sublabel: "Lesson Plan",
    tx: 3,
    ty: 5,
    tw: 6,
    th: 3,
    roofPalette: ["#3b6e8c", "#2b5269", "#558cae"],
    wallType: "oak",
    accent: "#8fd0f5",
  },
  {
    id: "writer",
    label: "WRITER LIBRARY",
    sublabel: "Write Lesson",
    tx: 27,
    ty: 5,
    tw: 6,
    th: 3,
    roofPalette: ["#3d6e4c", "#2d5239", "#589169"],
    wallType: "spruce",
    accent: "#b5e09e",
  },
  {
    id: "solver",
    label: "SOLVER LAB",
    sublabel: "Independent Math",
    tx: 26,
    ty: 14,
    tw: 7,
    th: 3,
    roofPalette: ["#664f78", "#4a3859", "#856a9c"],
    wallType: "slate",
    accent: "#d1b3f0",
  },
  {
    id: "verifier",
    label: "VERIFIER TOWER",
    sublabel: "SymPy Check",
    tx: 15,
    ty: 14,
    tw: 6,
    th: 4,
    roofPalette: ["#2e6f52", "#1f4e39", "#469470"],
    wallType: "stone",
    accent: "#5be39d",
  },
  {
    id: "quarantine",
    label: "QUARANTINE",
    sublabel: "Overflow & Risk",
    tx: 8,
    ty: 14,
    tw: 6,
    th: 4,
    roofPalette: ["#875e36", "#5e4124", "#a87849"],
    wallType: "quarantine",
    accent: "#f2c94c",
  },
  {
    id: "gate",
    label: "SOUTH GATE",
    sublabel: "Auth Guard",
    tx: 2,
    ty: 14,
    tw: 5,
    th: 3,
    roofPalette: ["#874636", "#633226", "#a85c49"],
    wallType: "stone",
    accent: "#f2a65a",
  },
];

const POND_RECTS = [{ x0: 10, y0: 9, x1: 12, y1: 11 }];
const OWNER_COLORS = ["#316a8c", "#357551", "#6e4f87", "#a6672d", "#3e7c7b", "#99443e"];

function ownerColorHex(ownerId: string): string {
  let h = 0;
  for (let i = 0; i < ownerId.length; i += 1) {
    h = (h * 31 + ownerId.charCodeAt(i)) >>> 0;
  }
  return OWNER_COLORS[h % OWNER_COLORS.length];
}

function roleHomeBuilding(agent: AgentProfile): string {
  if (agent.skills.includes("lesson_planning")) return "planner";
  if (agent.skills.includes("lesson_writing")) return "writer";
  if (agent.skills.includes("math_solving")) return "solver";
  return "hall";
}

function roleHatColor(agent: AgentProfile): string {
  if (agent.skills.includes("lesson_planning")) return "#53a9db";
  if (agent.skills.includes("lesson_writing")) return "#5cb874";
  if (agent.skills.includes("math_solving")) return "#a67cc9";
  return "#d4a84a";
}

function seededRand(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 0xffffffff;
  };
}

function drawPixelTex(
  scene: Phaser.Scene,
  key: string,
  w: number,
  h: number,
  draw: (ctx: CanvasRenderingContext2D) => void,
): void {
  if (scene.textures.exists(key)) return;
  const tex = scene.textures.createCanvas(key, w, h);
  if (!tex) return;
  const ctx = tex.getContext();
  ctx.imageSmoothingEnabled = false;
  draw(ctx);
  tex.refresh();
}

export class TownScene extends Phaser.Scene {
  private agentLayer!: Phaser.GameObjects.Container;
  private fxLayer!: Phaser.GameObjects.Graphics;
  private gateBars!: Phaser.GameObjects.Graphics;
  private player!: Phaser.GameObjects.Container;
  private playerSprite!: Phaser.GameObjects.Image;
  private waterTiles: Phaser.GameObjects.Image[] = [];
  private nodes = new Map<string, AgentSpriteNode>();
  private solidRects: Phaser.Geom.Rectangle[] = [];
  private buildingCoords = new Map<
    string,
    { x: number; y: number; doorY: number; w: number; h: number }
  >();
  private statusDots = new Map<string, Phaser.GameObjects.Arc>();
  private quarantineSummaryText: Phaser.GameObjects.Text | null = null;
  private hoverTooltip!: Phaser.GameObjects.Text;

  private keys!: {
    w: Phaser.Input.Keyboard.Key;
    a: Phaser.Input.Keyboard.Key;
    s: Phaser.Input.Keyboard.Key;
    d: Phaser.Input.Keyboard.Key;
    e: Phaser.Input.Keyboard.Key;
    up: Phaser.Input.Keyboard.Key;
    down: Phaser.Input.Keyboard.Key;
    left: Phaser.Input.Keyboard.Key;
    right: Phaser.Input.Keyboard.Key;
  };

  private latestAgents: AgentProfile[] = [];
  private latestStatuses: Record<string, BuildingStatus> = {};
  private selectedAgentId: string | null = null;
  private emergencyStopped = false;
  private onSelectAgent?: (agentId: string) => void;
  private onSelectBuilding?: (buildingId: string) => void;
  private walkTime = 0;

  constructor() {
    super("TownScene");
  }

  setCallbacks(
    onSelectAgent: (agentId: string) => void,
    onSelectBuilding: (buildingId: string) => void,
  ): void {
    this.onSelectAgent = onSelectAgent;
    this.onSelectBuilding = onSelectBuilding;
  }

  getBuildingScreenRect(buildingId: string): ScreenRect | null {
    const cam = this.cameras?.main;
    if (!cam) return null;
    if (buildingId === "workshop_and_verifier") {
      const p = this.getBuildingScreenRect("planner");
      const v = this.getBuildingScreenRect("verifier");
      const w = this.getBuildingScreenRect("writer");
      if (!p || !v || !w) return null;
      const minX = Math.min(p.x, v.x, w.x);
      const minY = Math.min(p.y, v.y, w.y);
      const maxX = Math.max(p.x + p.width, v.x + v.width, w.x + w.width);
      const maxY = Math.max(p.y + p.height, v.y + v.height, w.y + w.height);
      return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
    }
    const b = this.buildingCoords.get(buildingId);
    if (!b) return null;
    const z = cam.zoom;
    const sx = (b.x - b.w / 2 - cam.worldView.x) * z;
    const sy = (b.y - b.h / 2 - cam.worldView.y) * z;
    return { x: sx - 8, y: sy - 10, width: b.w * z + 16, height: b.h * z + 20 };
  }

  create(): void {
    this.generateTextures();
    this.buildWorld();
    this.fxLayer = this.add.graphics().setDepth(32);
    this.agentLayer = this.add.container(0, 0).setDepth(20);
    this.createPlayer();
    this.hoverTooltip = this.add
      .text(0, 0, "", {
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
        fontSize: "10px",
        color: "#fbf8f1",
        backgroundColor: "#1f2933",
        padding: { x: 7, y: 4 },
      })
      .setOrigin(0.5, 1)
      .setDepth(80)
      .setVisible(false);
    this.setupCameraAndInput();

    this.scale.on("resize", () => this.fitCameraBase());
    this.updateGateAndStatuses();
    this.syncAgentNodes();
  }

  private generateTextures(): void {
    for (let v = 0; v < 3; v += 1) {
      drawPixelTex(this, `grass_${v}`, 16, 16, (c) => {
        const rand = seededRand(100 + v * 73);
        const shades = ["#6ea847", "#649c3f", "#78b54f", "#5e933b"];
        c.fillStyle = "#6aa344";
        c.fillRect(0, 0, 16, 16);
        for (let y = 0; y < 16; y += 1) {
          for (let x = 0; x < 16; x += 1) {
            if (rand() > 0.64) {
              c.fillStyle = shades[Math.floor(rand() * shades.length)];
              c.fillRect(x, y, 1, 1);
            }
          }
        }
        if (v === 2) {
          c.fillStyle = "#88c959";
          c.fillRect(4, 9, 1, 2);
          c.fillRect(6, 8, 1, 3);
        }
      });
    }

    drawPixelTex(this, "cobble", 16, 16, (c) => {
      c.fillStyle = "#8e887b";
      c.fillRect(0, 0, 16, 16);
      const stones: Array<[number, number, number, number, string]> = [
        [0, 0, 7, 5, "#bab3a2"],
        [8, 0, 8, 4, "#aca493"],
        [0, 6, 5, 5, "#c4bdaa"],
        [6, 5, 6, 6, "#b2ab9b"],
        [13, 5, 3, 6, "#a19a8a"],
        [0, 12, 8, 4, "#ada696"],
        [9, 12, 7, 4, "#c0b9a8"],
      ];
      for (const [x, y, w, h, col] of stones) {
        c.fillStyle = col;
        c.fillRect(x, y, w - 1, h - 1);
        c.fillStyle = "#d9d2c3";
        c.fillRect(x, y, w - 1, 1);
      }
    });

    drawPixelTex(this, "quarantine_floor", 16, 16, (c) => {
      c.fillStyle = "#85745e";
      c.fillRect(0, 0, 16, 16);
      const rand = seededRand(88);
      for (let i = 0; i < 42; i += 1) {
        c.fillStyle = rand() > 0.5 ? "#96846c" : "#73634f";
        c.fillRect(Math.floor(rand() * 16), Math.floor(rand() * 16), 2, 1);
      }
    });

    for (let f = 0; f < 2; f += 1) {
      drawPixelTex(this, `water_${f}`, 16, 16, (c) => {
        c.fillStyle = "#3a89b8";
        c.fillRect(0, 0, 16, 16);
        c.fillStyle = "#4fa3d1";
        c.fillRect(f === 0 ? 1 : 5, 3, 5, 2);
        c.fillRect(f === 0 ? 8 : 2, 10, 6, 2);
        c.fillStyle = "#76c4eb";
        c.fillRect(f === 0 ? 2 : 7, 3, 2, 1);
      });
    }

    const wallDefs: Record<string, { base: string; alt: string; mortar: string }> = {
      stone: { base: "#cfc9bc", alt: "#beb7a8", mortar: "#7f796e" },
      oak: { base: "#b88a56", alt: "#a87b49", mortar: "#6e4d2b" },
      spruce: { base: "#8c613e", alt: "#7d5535", mortar: "#4f341f" },
      slate: { base: "#8d93a1", alt: "#7e8494", mortar: "#4b515e" },
    };
    for (const [k, p] of Object.entries(wallDefs)) {
      drawPixelTex(this, `wall_${k}`, 16, 16, (c) => {
        c.fillStyle = p.mortar;
        c.fillRect(0, 0, 16, 16);
        for (let row = 0; row < 4; row += 1) {
          const y = row * 4;
          const off = (row % 2) * 4;
          for (let bx = -4; bx < 20; bx += 8) {
            c.fillStyle = row % 2 === 0 ? p.base : p.alt;
            c.fillRect(bx + off, y, 7, 3);
            c.fillStyle = "rgba(255,255,255,0.16)";
            c.fillRect(bx + off, y, 7, 1);
          }
        }
      });
    }

    drawPixelTex(this, "tree", 32, 40, (c) => {
      c.fillStyle = "rgba(28,42,20,0.28)";
      c.fillRect(6, 32, 20, 6);
      c.fillStyle = "#5c3e26";
      c.fillRect(12, 22, 8, 13);
      c.fillStyle = "#785334";
      c.fillRect(13, 22, 3, 13);
      c.fillStyle = "#2d5c25";
      c.fillRect(4, 10, 24, 15);
      c.fillStyle = "#3c7a31";
      c.fillRect(5, 8, 22, 14);
      c.fillRect(7, 4, 18, 6);
      c.fillStyle = "#539944";
      c.fillRect(6, 8, 10, 7);
      c.fillRect(9, 4, 9, 4);
      c.fillStyle = "#70b85f";
      c.fillRect(11, 6, 2, 2);
    });

    drawPixelTex(this, "flower_red", 16, 16, (c) => {
      c.fillStyle = "#3b7530";
      c.fillRect(7, 9, 2, 5);
      c.fillStyle = "#d94136";
      c.fillRect(5, 5, 6, 4);
      c.fillStyle = "#f2c94c";
      c.fillRect(7, 6, 2, 2);
    });
    drawPixelTex(this, "flower_yellow", 16, 16, (c) => {
      c.fillStyle = "#3b7530";
      c.fillRect(7, 9, 2, 5);
      c.fillStyle = "#f5cb42";
      c.fillRect(5, 6, 6, 4);
      c.fillStyle = "#fff1a8";
      c.fillRect(6, 6, 2, 2);
    });
    drawPixelTex(this, "torch", 16, 16, (c) => {
      c.fillStyle = "#5e3e24";
      c.fillRect(7, 7, 2, 7);
      c.fillStyle = "#f2994a";
      c.fillRect(6, 4, 4, 4);
      c.fillStyle = "#fff280";
      c.fillRect(7, 3, 2, 3);
    });

    drawPixelTex(this, "player_admin", 24, 32, (c) => {
      c.fillStyle = "rgba(0,0,0,0.28)";
      c.fillRect(4, 28, 16, 3);
      c.fillStyle = "#2b4270";
      c.fillRect(7, 21, 4, 8);
      c.fillRect(13, 21, 4, 8);
      c.fillStyle = "#258ea6";
      c.fillRect(5, 12, 14, 10);
      c.fillStyle = "#e6b84c";
      c.fillRect(10, 12, 4, 10);
      c.fillStyle = "#e0b088";
      c.fillRect(2, 14, 3, 7);
      c.fillRect(19, 14, 3, 7);
      c.fillRect(6, 2, 12, 11);
      c.fillStyle = "#4d3321";
      c.fillRect(6, 2, 12, 3);
      c.fillStyle = "#e6b84c";
      c.fillRect(8, 1, 8, 2);
      c.fillStyle = "#ffffff";
      c.fillRect(8, 7, 3, 2);
      c.fillRect(13, 7, 3, 2);
      c.fillStyle = "#2b4270";
      c.fillRect(9, 7, 2, 2);
      c.fillRect(13, 7, 2, 2);
    });

    drawPixelTex(this, "bandit", 24, 30, (c) => {
      c.fillStyle = "rgba(0,0,0,0.3)";
      c.fillRect(4, 26, 16, 3);
      c.fillStyle = "#8f2d23";
      c.fillRect(6, 12, 12, 14);
      c.fillStyle = "#b83d30";
      c.fillRect(6, 2, 12, 11);
      c.fillStyle = "#1f1210";
      c.fillRect(8, 5, 3, 3);
      c.fillRect(13, 5, 3, 3);
      c.fillRect(10, 8, 4, 3);
    });
  }

  private ensureAgentTexture(agent: AgentProfile): string {
    const key = `agent_${agent.agent_id}`;
    if (this.textures.exists(key)) return key;
    const tunic = ownerColorHex(agent.owner_id);
    const hat = roleHatColor(agent);
    drawPixelTex(this, key, 24, 30, (c) => {
      c.fillStyle = "rgba(0,0,0,0.28)";
      c.fillRect(4, 27, 16, 3);
      c.fillStyle = "#3a4552";
      c.fillRect(7, 21, 4, 7);
      c.fillRect(13, 21, 4, 7);
      c.fillStyle = tunic;
      c.fillRect(5, 12, 14, 10);
      c.fillRect(2, 13, 3, 7);
      c.fillRect(19, 13, 3, 7);
      c.fillStyle = "rgba(255,255,255,0.2)";
      c.fillRect(5, 12, 14, 2);
      c.fillStyle = "#ebd0b5";
      c.fillRect(6, 3, 12, 10);
      c.fillStyle = hat;
      c.fillRect(5, 1, 14, 4);
      c.fillStyle = "#1f2933";
      c.fillRect(8, 7, 2, 2);
      c.fillRect(14, 7, 2, 2);
      c.fillStyle = "#f2eee4";
      c.fillRect(10, 14, 4, 4);
    });
    return key;
  }

  private buildWorld(): void {
    const rand = seededRand(2026);
    this.solidRects = [];
    this.buildingCoords.clear();
    this.statusDots.clear();
    this.waterTiles = [];

    // Seamless full-bleed grass meadow far beyond every edge (kills dead green right strip!)
    this.add
      .tileSprite(WORLD_W / 2, WORLD_H / 2, WORLD_W + 3200, WORLD_H + 2400, "grass_0")
      .setTileScale(2, 2)
      .setDepth(-2);

    for (let y = 0; y < MAP_H; y += 1) {
      for (let x = 0; x < MAP_W; x += 1) {
        const v = Math.floor(rand() * 3);
        if (v !== 0) {
          this.add.image(x * TILE + 16, y * TILE + 16, `grass_${v}`).setDisplaySize(TILE, TILE);
        }
      }
    }

    const outerTrees: Array<[number, number]> = [
      [-3, 2], [-2, 8], [-4, 15], [-2, 20],
      [38, 2], [39, 9], [37, 15], [39, 20],
      [6, -2], [18, -2], [28, -2],
      [9, 23], [22, 23], [31, 23],
    ];
    for (const [tx, ty] of outerTrees) {
      this.add.image(tx * TILE + 16, ty * TILE + 10, "tree").setDisplaySize(40, 50).setDepth(2);
    }

    const roads = new Set<string>();
    const carve = (x0: number, y0: number, x1: number, y1: number) => {
      for (let y = Math.min(y0, y1); y <= Math.max(y0, y1); y += 1) {
        for (let x = Math.min(x0, x1); x <= Math.max(x0, x1); x += 1) {
          roads.add(`${x},${y}`);
        }
      }
    };
    carve(17, 5, 18, 14);
    carve(5, 9, 30, 10);
    carve(4, 9, 5, 14);
    carve(4, 17, 5, 21);
    carve(29, 9, 30, 14);
    carve(5, 19, 29, 19);

    for (const k of roads) {
      const [xs, ys] = k.split(",");
      this.add
        .image(Number(xs) * TILE + 16, Number(ys) * TILE + 16, "cobble")
        .setDisplaySize(TILE, TILE);
    }

    for (const p of POND_RECTS) {
      for (let y = p.y0; y <= p.y1; y += 1) {
        for (let x = p.x0; x <= p.x1; x += 1) {
          const wt = this.add
            .image(x * TILE + 16, y * TILE + 16, "water_0")
            .setDisplaySize(TILE, TILE);
          this.waterTiles.push(wt);
        }
      }
      this.solidRects.push(
        new Phaser.Geom.Rectangle(
          p.x0 * TILE,
          p.y0 * TILE,
          (p.x1 - p.x0 + 1) * TILE,
          (p.y1 - p.y0 + 1) * TILE,
        ),
      );
    }
    this.time.addEvent({
      delay: 650,
      loop: true,
      callback: () => {
        const frame = this.time.now % 1300 < 650 ? "water_0" : "water_1";
        for (const wt of this.waterTiles) wt.setTexture(frame);
      },
    });

    const fg = this.add.graphics().setDepth(5);
    fg.fillStyle(0x7c5634, 1);
    for (let x = 0; x < MAP_W; x += 1) {
      fg.fillRect(x * TILE, 14, TILE, 5);
      fg.fillRect(x * TILE + 12, 8, 8, 16);
      if (x < 4 || x > 5) {
        fg.fillRect(x * TILE, (MAP_H - 1) * TILE + 14, TILE, 5);
        fg.fillRect(x * TILE + 12, (MAP_H - 1) * TILE + 8, 8, 16);
      }
    }
    for (let y = 0; y < MAP_H; y += 1) {
      fg.fillRect(10, y * TILE, 6, TILE);
      fg.fillRect((MAP_W - 1) * TILE + 16, y * TILE, 6, TILE);
    }

    const flowers = [
      [1, 3], [11, 4], [24, 4], [34, 3], [24, 12], [33, 12], [11, 20], [23, 20], [2, 11],
    ];
    for (const [fx, fy] of flowers) {
      this.add
        .image(fx * TILE + 16, fy * TILE + 16, rand() > 0.5 ? "flower_red" : "flower_yellow")
        .setDisplaySize(22, 22)
        .setDepth(3);
    }

    for (const b of BUILDINGS) {
      this.drawBuilding(b);
    }

    const trees = [
      [1, 1], [10, 1], [25, 1], [33, 1], [1, 10], [34, 9], [1, 19], [34, 19],
    ];
    for (const [tx, ty] of trees) {
      this.add
        .image(tx * TILE + 16, ty * TILE + 10, "tree")
        .setDisplaySize(38, 48)
        .setDepth(ty + 6);
    }

    this.gateBars = this.add.graphics().setDepth(28);
  }

  private drawBuilding(b: BuildingDef): void {
    const px = b.tx * TILE;
    const py = b.ty * TILE;
    const pw = b.tw * TILE;
    const ph = b.th * TILE;
    const cx = px + pw / 2;
    const cy = py + ph / 2;
    this.buildingCoords.set(b.id, { x: cx, y: cy, doorY: py + ph + 24, w: pw, h: ph });

    const clickZone = this.add
      .zone(cx, cy, pw, ph)
      .setInteractive({ useHandCursor: true })
      .setDepth(18);
    clickZone.on("pointerdown", () => this.onSelectBuilding?.(b.id));

    if (b.wallType === "plaza") {
      for (let y = b.ty; y < b.ty + b.th; y += 1) {
        for (let x = b.tx; x < b.tx + b.tw; x += 1) {
          this.add.image(x * TILE + 16, y * TILE + 16, "cobble").setDisplaySize(TILE, TILE);
        }
      }
      const g = this.add.graphics().setDepth(6);
      g.fillStyle(0x6e6a63, 1).fillRect(cx - 38, cy - 22, 76, 44);
      g.fillStyle(0xbdb6a6, 1).fillRect(cx - 34, cy - 18, 68, 36);
      g.fillStyle(0x3a89b8, 1).fillRect(cx - 28, cy - 12, 56, 24);
      g.fillStyle(0x7ad0f5, 1).fillRect(cx - 10, cy - 6, 20, 12);
      for (const [lx, ly] of [
        [px + 12, py + 12],
        [px + pw - 12, py + 12],
        [px + 12, py + ph - 12],
        [px + pw - 12, py + ph - 12],
      ]) {
        this.add.image(lx, ly, "torch").setDisplaySize(20, 20).setDepth(12);
      }
    } else if (b.wallType === "quarantine") {
      for (let y = b.ty; y < b.ty + b.th; y += 1) {
        for (let x = b.tx; x < b.tx + b.tw; x += 1) {
          this.add
            .image(x * TILE + 16, y * TILE + 16, "quarantine_floor")
            .setDisplaySize(TILE, TILE);
        }
      }
      const g = this.add.graphics().setDepth(7);
      g.lineStyle(4, 0x6e4e2e, 1);
      g.strokeRect(px + 2, py + 2, pw - 4, ph - 4);
      g.lineStyle(2, 0xf2c94c, 0.7);
      g.strokeRect(px + 7, py + 7, pw - 14, ph - 14);
      this.quarantineSummaryText = this.add
        .text(cx, py + ph - 18, "Quarantine · 0 blocked — Click", {
          fontFamily: "Inter, Segoe UI, sans-serif",
          fontSize: "9.5px",
          fontStyle: "bold",
          color: "#fbf8f1",
          backgroundColor: "#5e3f23",
          padding: { x: 7, y: 3 },
        })
        .setOrigin(0.5)
        .setDepth(27)
        .setInteractive({ useHandCursor: true });
      this.quarantineSummaryText.on("pointerdown", () => this.onSelectBuilding?.("quarantine"));
    } else {
      const sg = this.add.graphics().setDepth(4);
      sg.fillStyle(0x1e2c16, 0.28).fillRect(px + 8, py + 10, pw, ph);
      for (let y = b.ty + 1; y < b.ty + b.th; y += 1) {
        for (let x = b.tx; x < b.tx + b.tw; x += 1) {
          this.add
            .image(x * TILE + 16, y * TILE + 16, `wall_${b.wallType}`)
            .setDisplaySize(TILE, TILE)
            .setDepth(6);
        }
      }
      const rg = this.add.graphics().setDepth(8);
      rg.fillStyle(Phaser.Display.Color.HexStringToColor(b.roofPalette[1]).color, 1);
      rg.fillRect(px - 4, py, pw + 8, 42);
      rg.fillStyle(Phaser.Display.Color.HexStringToColor(b.roofPalette[0]).color, 1);
      rg.fillRect(px - 2, py + 3, pw + 4, 34);
      rg.fillStyle(Phaser.Display.Color.HexStringToColor(b.roofPalette[2]).color, 1);
      rg.fillRect(px + 4, py + 6, pw - 8, 11);

      const dg = this.add.graphics().setDepth(9);
      dg.fillStyle(0x52361f, 1).fillRect(cx - 12, py + ph - 30, 24, 30);
      dg.fillStyle(0x704b2b, 1).fillRect(cx - 9, py + ph - 27, 18, 25);
      dg.fillStyle(0xe6b84c, 1).fillRect(cx + 4, py + ph - 14, 3, 3);
      for (const wx of [px + 18, px + pw - 42]) {
        dg.fillStyle(0x3a4954, 1).fillRect(wx, py + ph - 34, 24, 20);
        dg.fillStyle(Phaser.Display.Color.HexStringToColor(b.accent).color, 0.92).fillRect(
          wx + 3,
          py + ph - 31,
          18,
          14,
        );
        dg.fillStyle(0xffffff, 0.35).fillRect(wx + 5, py + ph - 29, 6, 5);
      }
      if (b.id === "verifier") {
        dg.fillStyle(0x2a8559, 1).fillRect(cx - 10, py - 12, 20, 14);
        dg.fillStyle(0x70ffba, 1).fillRect(cx - 6, py - 8, 12, 6);
      }
      this.add.image(cx - 24, py + ph - 12, "torch").setDisplaySize(20, 20).setDepth(12);
      this.add.image(cx + 24, py + ph - 12, "torch").setDisplaySize(20, 20).setDepth(12);
      this.solidRects.push(new Phaser.Geom.Rectangle(px, py + 8, pw, ph - 12));
    }

    const signY = b.wallType === "plaza" || b.wallType === "quarantine" ? py - 12 : py + 14;
    const signText = this.add
      .text(cx, signY, b.label, {
        fontFamily: "Inter, Segoe UI, sans-serif",
        fontSize: "11px",
        fontStyle: "bold",
        color: "#fbf8f1",
        backgroundColor: "#1f2933",
        padding: { x: 8, y: 3 },
      })
      .setOrigin(0.5)
      .setDepth(26)
      .setInteractive({ useHandCursor: true });
    signText.on("pointerdown", () => this.onSelectBuilding?.(b.id));

    const dot = this.add
      .circle(signText.x - signText.width / 2 - 9, signY, 5, 0x38d185, 1)
      .setStrokeStyle(1.5, 0x1f2933)
      .setDepth(27);
    this.statusDots.set(b.id, dot);

    if (b.id !== "quarantine") {
      this.add
        .text(cx, signY + 18, b.sublabel, {
          fontFamily: "JetBrains Mono, ui-monospace, monospace",
          fontSize: "9px",
          color: "#fbf8f1",
          backgroundColor: "rgba(31,41,51,0.78)",
          padding: { x: 5, y: 1.5 },
        })
        .setOrigin(0.5)
        .setDepth(25);
    }
  }

  private createPlayer(): void {
    this.playerSprite = this.add.image(0, 0, "player_admin").setDisplaySize(28, 36);
    const label = this.add
      .text(0, -24, "YOU", {
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
        fontSize: "9px",
        fontStyle: "bold",
        color: "#1f2933",
        backgroundColor: "#f2c94c",
        padding: { x: 4, y: 1 },
      })
      .setOrigin(0.5);
    this.player = this.add
      .container(18 * TILE, 12.6 * TILE, [this.playerSprite, label])
      .setDepth(24);
  }

  private setupCameraAndInput(): void {
    this.cameras.main.removeBounds();
    this.fitCameraBase();
    const kb = this.input.keyboard;
    if (kb) {
      this.keys = {
        w: kb.addKey(Phaser.Input.Keyboard.KeyCodes.W),
        a: kb.addKey(Phaser.Input.Keyboard.KeyCodes.A),
        s: kb.addKey(Phaser.Input.Keyboard.KeyCodes.S),
        d: kb.addKey(Phaser.Input.Keyboard.KeyCodes.D),
        e: kb.addKey(Phaser.Input.Keyboard.KeyCodes.E),
        up: kb.addKey(Phaser.Input.Keyboard.KeyCodes.UP),
        down: kb.addKey(Phaser.Input.Keyboard.KeyCodes.DOWN),
        left: kb.addKey(Phaser.Input.Keyboard.KeyCodes.LEFT),
        right: kb.addKey(Phaser.Input.Keyboard.KeyCodes.RIGHT),
      };
    }
    this.input.on("wheel", (_p: unknown, _objs: unknown, _dx: number, dy: number) => {
      const next = Phaser.Math.Clamp(this.cameras.main.zoom + (dy > 0 ? -0.1 : 0.1), 0.72, 1.75);
      this.cameras.main.setZoom(next);
    });
  }

  refitCamera(): void {
    if (!this.cameras?.main) return;
    this.fitCameraBase();
  }

  private fitCameraBase(): void {
    const zx = (this.scale.width - 36) / WORLD_W;
    const zy = (this.scale.height - 138) / WORLD_H;
    const baseZoom = Phaser.Math.Clamp(Math.min(zx, zy), 0.72, 1.32);
    this.cameras.main.setZoom(baseZoom);
    this.cameras.main.centerOn(WORLD_W / 2, WORLD_H / 2 - 4);
  }

  update(_time: number, delta: number): void {
    if (!this.player || !this.keys) return;
    const activeTag = document.activeElement?.tagName;
    if (activeTag === "INPUT" || activeTag === "TEXTAREA") return;

    const dt = delta / 1000;
    const speed = 165;
    let vx = 0;
    let vy = 0;
    if (this.keys.a.isDown || this.keys.left.isDown) vx -= 1;
    if (this.keys.d.isDown || this.keys.right.isDown) vx += 1;
    if (this.keys.w.isDown || this.keys.up.isDown) vy -= 1;
    if (this.keys.s.isDown || this.keys.down.isDown) vy += 1;

    if (vx !== 0 || vy !== 0) {
      const len = Math.hypot(vx, vy);
      const nextX = Phaser.Math.Clamp(this.player.x + (vx / len) * speed * dt, 34, WORLD_W - 34);
      const nextY = Phaser.Math.Clamp(this.player.y + (vy / len) * speed * dt, 40, WORLD_H - 34);
      if (!this.hitsSolid(nextX, this.player.y)) this.player.x = nextX;
      if (!this.hitsSolid(this.player.x, nextY)) this.player.y = nextY;
      this.walkTime += dt * 14;
      this.playerSprite.setY(Math.sin(this.walkTime) * 2.5);
      this.playerSprite.setFlipX(vx < 0);
    } else {
      this.playerSprite.setY(0);
    }

    if (Phaser.Input.Keyboard.JustDown(this.keys.e)) {
      this.inspectNearest();
    }
    for (const node of this.nodes.values()) {
      node.bobPhase += dt * (node.isMoving ? 14 : 2.1);
      node.sprite.setY(Math.sin(node.bobPhase) * (node.isMoving ? 2.5 : 0.8));
    }
  }

  private hitsSolid(x: number, y: number): boolean {
    const pBox = new Phaser.Geom.Rectangle(x - 10, y - 4, 20, 14);
    return this.solidRects.some((r) => Phaser.Geom.Intersects.RectangleToRectangle(pBox, r));
  }

  private inspectNearest(): void {
    let bestId: string | null = null;
    let bestDist = 90;
    for (const [id, node] of this.nodes.entries()) {
      const d = Phaser.Math.Distance.Between(
        this.player.x,
        this.player.y,
        node.container.x,
        node.container.y,
      );
      if (d < bestDist) {
        bestDist = d;
        bestId = id;
      }
    }
    if (bestId) {
      this.onSelectAgent?.(bestId);
      return;
    }
    for (const b of BUILDINGS) {
      const pos = this.buildingCoords.get(b.id);
      if (pos && Phaser.Math.Distance.Between(this.player.x, this.player.y, pos.x, pos.doorY) < 100) {
        this.onSelectBuilding?.(b.id);
        return;
      }
    }
  }

  syncState(
    agents: AgentProfile[],
    buildingStatuses: Record<string, BuildingStatus>,
    emergencyStopped: boolean,
    selectedId: string | null,
  ): void {
    this.latestAgents = agents;
    this.latestStatuses = buildingStatuses;
    this.emergencyStopped = emergencyStopped;
    this.selectedAgentId = selectedId;
    if (!this.agentLayer) return;
    this.updateGateAndStatuses();
    this.syncAgentNodes();
  }

  private updateGateAndStatuses(): void {
    this.gateBars.clear();
    if (this.emergencyStopped) {
      this.gateBars.fillStyle(0xa63d2f, 0.92);
      for (let x = 4 * TILE + 2; x < 6 * TILE; x += 10) {
        this.gateBars.fillRect(x, 17 * TILE - 10, 4, 38);
      }
      this.gateBars.fillRect(4 * TILE, 17 * TILE + 2, 2 * TILE, 4);
      this.gateBars.fillRect(4 * TILE, 17 * TILE + 15, 2 * TILE, 4);
    }
    for (const [id, dot] of this.statusDots.entries()) {
      const st: BuildingStatus = this.emergencyStopped
        ? "BLOCKED"
        : (this.latestStatuses[id] ?? "OK");
      const col = st === "BLOCKED" ? 0xe05246 : st === "WARNING" ? 0xf2c94c : 0x38d185;
      dot.setFillStyle(col, 1);
    }
  }

  private computeSlotPos(buildingId: string, idx: number, total: number): { x: number; y: number } {
    const b = this.buildingCoords.get(buildingId)!;
    if (buildingId === "quarantine") {
      const count = Math.max(1, Math.min(MAX_QUARANTINE_SLOTS, total));
      return { x: b.x + (idx - (count - 1) / 2) * 58, y: b.y - 4 };
    }
    const cols = Math.max(1, Math.min(2, total));
    const col = idx % cols;
    const row = Math.floor(idx / cols);
    return {
      x: Phaser.Math.Clamp(b.x + (col - (cols - 1) / 2) * SLOT_DX, 46, WORLD_W - 46),
      y: Phaser.Math.Clamp(b.doorY + 12 + row * SLOT_DY, 48, WORLD_H - 46),
    };
  }

  private syncAgentNodes(): void {
    const primaryBuckets = new Map<string, AgentProfile[]>();
    const quarantined: AgentProfile[] = [];
    const coreRank = (a: AgentProfile) =>
      a.agent_id === "planner-alpha" || a.agent_id === "writer-beta" || a.agent_id === "solver-gamma"
        ? 0
        : 1;
    const sorted = [...this.latestAgents].sort(
      (a, b) =>
        coreRank(a) - coreRank(b) ||
        b.reputation.lcb - a.reputation.lcb ||
        a.agent_id.localeCompare(b.agent_id),
    );

    for (const agent of sorted) {
      if (isQuarantinedAgent(agent)) {
        quarantined.push(agent);
        continue;
      }
      const homeId = roleHomeBuilding(agent);
      const list = primaryBuckets.get(homeId) ?? [];
      if (list.length < MAX_PRIMARY_SLOTS) {
        list.push(agent);
        primaryBuckets.set(homeId, list);
      } else {
        quarantined.push(agent);
      }
    }

    if (this.quarantineSummaryText) {
      this.quarantineSummaryText.setText(
        quarantined.length > 0
          ? `Quarantine · ${quarantined.length} blocked — Click`
          : "Quarantine · 0 blocked",
      );
      const qDot = this.statusDots.get("quarantine");
      if (qDot && !this.emergencyStopped) {
        qDot.setFillStyle(quarantined.length > 0 ? 0xf2c94c : 0x38d185, 1);
      }
    }

    const placed: Array<{ agent: AgentProfile; x: number; y: number; inQuarantine: boolean }> = [];
    for (const [bId, list] of primaryBuckets.entries()) {
      list.forEach((agent, idx) => {
        const pos = this.computeSlotPos(bId, idx, list.length);
        placed.push({ agent, x: pos.x, y: pos.y, inQuarantine: false });
      });
    }
    quarantined.slice(0, MAX_QUARANTINE_SLOTS).forEach((agent, idx) => {
      const pos = this.computeSlotPos(
        "quarantine",
        idx,
        Math.min(MAX_QUARANTINE_SLOTS, quarantined.length),
      );
      placed.push({ agent, x: pos.x, y: pos.y, inQuarantine: true });
    });

    const visibleIds = new Set(placed.map((p) => p.agent.agent_id));
    for (const [id, node] of this.nodes.entries()) {
      if (!visibleIds.has(id)) {
        node.container.destroy();
        this.nodes.delete(id);
      }
    }

    for (const { agent, x, y, inQuarantine } of placed) {
      const texKey = this.ensureAgentTexture(agent);
      const rep = agent.reputation.mean;
      const health = agentHealthState(agent);
      const barCol = rep >= 0.48 ? 0x45d17d : 0xe05246;
      const badgeSymbol = health === "verified" ? "✓" : health === "locked" ? "🔒" : "!";
      const badgeFill = health === "verified" ? 0x2f6b4f : health === "locked" ? 0xa63d2f : 0xc48a1d;
      const selCol = agent.agent_id === this.selectedAgentId ? 0xf2c94c : badgeFill;
      const ownerDotCol = Phaser.Display.Color.HexStringToColor(ownerColorHex(agent.owner_id)).color;

      let node = this.nodes.get(agent.agent_id);
      if (!node) {
        const ring = this.add.rectangle(0, 12, 26, 9, selCol, 0.25).setStrokeStyle(2, selCol);
        const sprite = this.add.image(0, 0, texKey).setDisplaySize(26, 32);
        const xpBg = this.add.rectangle(0, -19, 32, 5, 0x1f2933, 0.9);
        const xpFill = this.add
          .rectangle(-15, -19, Math.max(2, Math.round(30 * rep)), 3, barCol, 1)
          .setOrigin(0, 0.5);
        const ownerDot = this.add
          .circle(-21, -19, 3.5, ownerDotCol, 1)
          .setStrokeStyle(1, 0xfbf8f1);
        const badgeBg = this.add
          .rectangle(13, -10, 12, 12, badgeFill, 1)
          .setStrokeStyle(1, 0xfbf8f1);
        const badgeTxt = this.add
          .text(13, -10, badgeSymbol, { fontSize: "7.5px", fontStyle: "bold", color: "#fbf8f1" })
          .setOrigin(0.5);
        const nameText = this.add
          .text(0, -29, agent.name.slice(0, 13), {
            fontFamily: "Inter, Segoe UI, sans-serif",
            fontSize: "9px",
            fontStyle: "bold",
            color: "#fbf8f1",
            backgroundColor: "rgba(31,41,51,0.9)",
            padding: { x: 4, y: 1.5 },
          })
          .setOrigin(0.5, 1)
          .setVisible(!inQuarantine);

        const container = this.add.container(x, y, [
          ring,
          sprite,
          xpBg,
          xpFill,
          ownerDot,
          badgeBg,
          badgeTxt,
          nameText,
        ]);
        container.setSize(40, 44).setInteractive({ useHandCursor: true });
        container.on("pointerdown", () =>
          inQuarantine
            ? this.onSelectBuilding?.("quarantine")
            : this.onSelectAgent?.(agent.agent_id),
        );
        container.on("pointerover", () => {
          const cur = this.nodes.get(agent.agent_id)?.agent ?? agent;
          this.hoverTooltip
            .setText(
              `${cur.name}\nowner: ${cur.owner_id} · trust: ${cur.reputation.mean.toFixed(2)} (${cur.status})`,
            )
            .setPosition(container.x, container.y - (inQuarantine ? 28 : 48))
            .setVisible(true);
        });
        container.on("pointerout", () => this.hoverTooltip.setVisible(false));
        this.agentLayer.add(container);

        node = {
          agent,
          container,
          sprite,
          ring,
          nameText,
          xpFill,
          badgeBg,
          badgeTxt,
          homeX: x,
          homeY: y,
          isMoving: false,
          bobPhase: placed.length * 0.6,
        };
        this.nodes.set(agent.agent_id, node);
      } else {
        node.agent = agent;
        node.homeX = x;
        node.homeY = y;
        node.nameText.setVisible(!inQuarantine);
        node.ring.setStrokeStyle(agent.agent_id === this.selectedAgentId ? 3 : 2, selCol);
        node.xpFill.setSize(Math.max(2, Math.round(30 * rep)), 3).setFillStyle(barCol, 1);
        node.badgeBg.setFillStyle(badgeFill, 1);
        node.badgeTxt.setText(badgeSymbol);
        node.container.setAlpha(agent.status === "revoked" ? 0.6 : this.emergencyStopped ? 0.72 : 1);
        if (!node.isMoving) {
          this.tweens.add({ targets: node.container, x, y, duration: 280, ease: "Quad.easeOut" });
        }
      }
    }
  }

  private spawnPixelBurst(x: number, y: number, color: number, count = 10): void {
    for (let i = 0; i < count; i += 1) {
      const p = this.add.rectangle(x, y, 5, 5, color, 1).setDepth(50);
      const ang = (Math.PI * 2 * i) / count + Math.random() * 0.4;
      const dist = 24 + Math.random() * 28;
      this.tweens.add({
        targets: p,
        x: x + Math.cos(ang) * dist,
        y: y + Math.sin(ang) * dist - 10,
        alpha: 0,
        scale: 0.4,
        duration: 620,
        ease: "Cubic.easeOut",
        onComplete: () => p.destroy(),
      });
    }
  }

  private showToast(x: number, y: number, label: string, bg: string): void {
    const t = this.add
      .text(x, y - 34, label, {
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
        fontSize: "9.5px",
        fontStyle: "bold",
        color: "#fbf8f1",
        backgroundColor: bg,
        padding: { x: 6, y: 2 },
      })
      .setOrigin(0.5)
      .setDepth(65);
    this.tweens.add({
      targets: t,
      y: y - 62,
      alpha: 0,
      duration: 2100,
      ease: "Cubic.easeOut",
      onComplete: () => t.destroy(),
    });
  }

  private moveAgentTo(agentId: string, buildingId: string, label: string, colorHex: string): void {
    const node = this.nodes.get(agentId);
    const dest = this.buildingCoords.get(buildingId);
    if (!node || !dest) return;
    node.isMoving = true;
    this.tweens.add({
      targets: node.container,
      x: dest.x,
      y: dest.doorY - 8,
      duration: 640,
      ease: "Linear",
      onComplete: () => {
        this.showToast(dest.x, dest.y, label, colorHex);
        this.spawnPixelBurst(dest.x, dest.y, Phaser.Display.Color.HexStringToColor(colorHex).color, 8);
        this.time.delayedCall(750, () => {
          this.tweens.add({
            targets: node.container,
            x: node.homeX,
            y: node.homeY,
            duration: 640,
            ease: "Linear",
            onComplete: () => {
              node.isMoving = false;
            },
          });
        });
      },
    });
  }

  private animateBlockedBandit(label: string): void {
    const gate = this.buildingCoords.get("gate");
    if (!gate) return;
    const bot = this.add.image(4.6 * TILE, WORLD_H - 8, "bandit").setDisplaySize(26, 32).setDepth(35);
    this.tweens.add({
      targets: bot,
      y: gate.doorY + 6,
      duration: 420,
      ease: "Linear",
      onComplete: () => {
        this.spawnPixelBurst(gate.x, gate.doorY, 0xe05246, 12);
        this.showToast(gate.x, gate.y, label, "#a63d2f");
        this.tweens.add({
          targets: bot,
          y: WORLD_H + 18,
          alpha: 0,
          duration: 500,
          delay: 350,
          onComplete: () => bot.destroy(),
        });
      },
    });
  }

  handleEvent(evt: LiveEvent): void {
    if (!this.agentLayer) return;
    const d = evt.data;
    switch (evt.event_type) {
      case "discovery.decision": {
        const sid = typeof d.selected_agent_id === "string" ? d.selected_agent_id : null;
        const plaza = this.buildingCoords.get("plaza");
        if (plaza && sid) {
          const node = this.nodes.get(sid);
          if (node) {
            this.fxLayer.lineStyle(3, d.mode === "explore" ? 0xf2c94c : 0x45d17d, 0.9);
            this.fxLayer.lineBetween(plaza.x, plaza.y, node.container.x, node.container.y);
            this.time.delayedCall(1200, () => this.fxLayer.clear());
          }
        }
        break;
      }
      case "task.stage": {
        const stage = String(d.stage ?? "");
        const aid = typeof d.agent_id === "string" ? d.agent_id : "";
        if (stage === "verify") {
          const v = this.buildingCoords.get("verifier");
          if (v) this.spawnPixelBurst(v.x, v.y - 10, 0x5be39d, 10);
        } else if (aid) {
          this.moveAgentTo(aid, "plaza", stage.toUpperCase(), "#2f4858");
        }
        break;
      }
      case "task.verified": {
        const pass = String(d.overall_outcome ?? "") === "pass";
        const v = this.buildingCoords.get("verifier");
        if (v) this.spawnPixelBurst(v.x, v.y - 12, pass ? 0x5be39d : 0xe05246, 16);
        break;
      }
      case "reputation.updated": {
        const aid = typeof d.agent_id === "string" ? d.agent_id : "";
        const db = Number(d.delta_beta ?? 0);
        const node = this.nodes.get(aid);
        if (node) {
          this.spawnPixelBurst(
            node.container.x,
            node.container.y - 10,
            db > 0 ? 0xe05246 : 0x5be39d,
            8,
          );
        }
        break;
      }
      case "agent.registered":
      case "owner.approved": {
        const h = this.buildingCoords.get("hall");
        if (h) this.spawnPixelBurst(h.x, h.y, 0xf2c94c, 10);
        break;
      }
      case "security.rejected": {
        const short = String(d.event_type ?? "blocked").replace(/^(auth|register|review)\./, "");
        this.animateBlockedBandit(`BLOCKED: ${short}`);
        break;
      }
      case "control.emergency_stop":
        this.emergencyStopped = true;
        this.updateGateAndStatuses();
        break;
      case "control.resumed":
        this.emergencyStopped = false;
        this.updateGateAndStatuses();
        break;
      default:
        break;
    }
  }
}
