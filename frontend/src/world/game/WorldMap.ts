import type { BuildingStatus } from "../../types/domain";

export type TerrainKind = "grass" | "dirt" | "stone" | "water" | "road";

export interface MapBuildingDef {
  id: string;
  label: string;
  subtitle: string;
  tx: number;
  ty: number;
  footW: number;
  footH: number;
  heightUnits: number;
  roofColor: string;
  roofLight: string;
  roofDark: string;
  wallLeft: string;
  wallRight: string;
  accent: string;
  status: BuildingStatus;
}

export interface WorldMapData {
  width: number;
  height: number;
  terrain: TerrainKind[][];
  walkable: boolean[][];
  buildings: MapBuildingDef[];
  trees: Array<{ tx: number; ty: number; variant: 0 | 1 }>;
  lamps: Array<{ tx: number; ty: number }>;
  flowers: Array<{ tx: number; ty: number; color: "red" | "gold" }>;
}

export const MAP_WIDTH = 48;
export const MAP_HEIGHT = 36;

export const STARTER_BUILDINGS: MapBuildingDef[] = [
  {
    id: "town_hall",
    label: "TOWN HALL",
    subtitle: "Identity & Workspace",
    tx: 21,
    ty: 9,
    footW: 5,
    footH: 4,
    heightUnits: 4,
    roofColor: "#2f4858",
    roofLight: "#44657a",
    roofDark: "#1f323d",
    wallLeft: "#dfd8c8",
    wallRight: "#c7beab",
    accent: "#e5b85c",
    status: "OK",
  },
  {
    id: "discovery_plaza",
    label: "DISCOVERY PLAZA",
    subtitle: "Beta LCB Selection",
    tx: 21,
    ty: 17,
    footW: 5,
    footH: 5,
    heightUnits: 1,
    roofColor: "#d3cbb8",
    roofLight: "#e3dccb",
    roofDark: "#b5ac98",
    wallLeft: "#bfb7a4",
    wallRight: "#a69e8c",
    accent: "#4aa8d6",
    status: "OK",
  },
  {
    id: "workshop",
    label: "WORKSHOP",
    subtitle: "Mission Board & ADK Team",
    tx: 12,
    ty: 17,
    footW: 5,
    footH: 4,
    heightUnits: 3,
    roofColor: "#3a6b8c",
    roofLight: "#5389ad",
    roofDark: "#274a61",
    wallLeft: "#d4b082",
    wallRight: "#b59163",
    accent: "#8cd1f5",
    status: "OK",
  },
  {
    id: "verification_tower",
    label: "VERIFICATION TOWER",
    subtitle: "SymPy & Receipts",
    tx: 30,
    ty: 17,
    footW: 4,
    footH: 4,
    heightUnits: 6,
    roofColor: "#2f6b4f",
    roofLight: "#47916f",
    roofDark: "#1f4a36",
    wallLeft: "#d6d1c6",
    wallRight: "#bab3a6",
    accent: "#61e09f",
    status: "OK",
  },
  {
    id: "security_gate",
    label: "SECURITY GATE",
    subtitle: "Auth & Isolated Lab",
    tx: 21,
    ty: 26,
    footW: 5,
    footH: 3,
    heightUnits: 3,
    roofColor: "#8f3f31",
    roofLight: "#b35544",
    roofDark: "#692c21",
    wallLeft: "#c9c3b6",
    wallRight: "#ada699",
    accent: "#f2a65a",
    status: "OK",
  },
];

function paintRect(
  grid: TerrainKind[][],
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  kind: TerrainKind,
): void {
  for (let y = Math.max(0, y0); y <= Math.min(MAP_HEIGHT - 1, y1); y += 1) {
    for (let x = Math.max(0, x0); x <= Math.min(MAP_WIDTH - 1, x1); x += 1) {
      grid[y][x] = kind;
    }
  }
}

export function createStarterWorldMap(): WorldMapData {
  const terrain: TerrainKind[][] = Array.from({ length: MAP_HEIGHT }, () =>
    Array.from({ length: MAP_WIDTH }, () => "grass" as TerrainKind),
  );
  const walkable: boolean[][] = Array.from({ length: MAP_HEIGHT }, () =>
    Array.from({ length: MAP_WIDTH }, () => true),
  );

  // Subtle decorative moat/pond flanks (gives depth without blocking roads)
  paintRect(terrain, 13, 10, 17, 13, "water");
  paintRect(terrain, 29, 10, 32, 13, "water");
  paintRect(terrain, 15, 25, 18, 27, "dirt");
  paintRect(terrain, 28, 24, 31, 27, "dirt");

  // Main cobblestone isometric boulevard radiating from Discovery Plaza
  paintRect(terrain, 22, 13, 24, 29, "road"); // N-S spine
  paintRect(terrain, 14, 18, 32, 20, "road"); // E-W cross street
  paintRect(terrain, 20, 16, 26, 22, "stone"); // Discovery Plaza stone pad

  // Outer grassy margin impassable inside pond & solid building footprints
  for (let y = 0; y < MAP_HEIGHT; y += 1) {
    for (let x = 0; x < MAP_WIDTH; x += 1) {
      if (terrain[y][x] === "water") walkable[y][x] = false;
      if (x < 4 || x > MAP_WIDTH - 5 || y < 4 || y > MAP_HEIGHT - 4) {
        walkable[y][x] = false;
      }
    }
  }

  for (const b of STARTER_BUILDINGS) {
    if (b.id === "discovery_plaza") continue; // walkable plaza around fountain
    for (let dy = 0; dy < b.footH; dy += 1) {
      for (let dx = 0; dx < b.footW; dx += 1) {
        walkable[b.ty + dy][b.tx + dx] = false;
      }
    }
  }
  // Fountain center inside Discovery Plaza is blocked
  walkable[19][23] = false;

  const trees: WorldMapData["trees"] = [
    { tx: 9, ty: 8, variant: 0 },
    { tx: 10, ty: 14, variant: 1 },
    { tx: 18, ty: 8, variant: 0 },
    { tx: 27, ty: 8, variant: 1 },
    { tx: 35, ty: 12, variant: 0 },
    { tx: 36, ty: 20, variant: 1 },
    { tx: 33, ty: 25, variant: 0 },
    { tx: 10, ty: 24, variant: 0 },
    { tx: 14, ty: 29, variant: 1 },
    { tx: 28, ty: 29, variant: 0 },
    { tx: 19, ty: 29, variant: 1 },
    { tx: 35, ty: 16, variant: 0 },
    { tx: 9, ty: 19, variant: 1 },
    { tx: 20, ty: 6, variant: 0 },
    { tx: 26, ty: 6, variant: 1 },
  ];

  const lamps: WorldMapData["lamps"] = [
    { tx: 21, ty: 15 },
    { tx: 25, ty: 15 },
    { tx: 21, ty: 23 },
    { tx: 25, ty: 23 },
    { tx: 18, ty: 19 },
    { tx: 28, ty: 19 },
  ];

  const flowers: WorldMapData["flowers"] = [
    { tx: 19, ty: 12, color: "gold" },
    { tx: 27, ty: 13, color: "red" },
    { tx: 16, ty: 23, color: "gold" },
    { tx: 29, ty: 23, color: "red" },
    { tx: 12, ty: 15, color: "red" },
    { tx: 31, ty: 15, color: "gold" },
  ];

  return {
    width: MAP_WIDTH,
    height: MAP_HEIGHT,
    terrain,
    walkable,
    buildings: STARTER_BUILDINGS,
    trees,
    lamps,
    flowers,
  };
}

export function buildingCenterTile(b: MapBuildingDef): { tx: number; ty: number } {
  return { tx: b.tx + b.footW / 2, ty: b.ty + b.footH / 2 };
}

export function buildingDoorTile(b: MapBuildingDef): { tx: number; ty: number } {
  return { tx: Math.round(b.tx + b.footW / 2 - 0.5), ty: b.ty + b.footH };
}
