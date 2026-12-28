import type { TileCoord } from "./IsoProjection";
import type { WorldMapData } from "./WorldMap";

interface Node {
  tx: number;
  ty: number;
  g: number;
  f: number;
}

const DIRS = [
  [1, 0],
  [-1, 0],
  [0, 1],
  [0, -1],
] as const;

function key(tx: number, ty: number): string {
  return `${tx},${ty}`;
}

/** Deterministic A* pathfinding over walkable isometric tiles (prefers road tiles). */
export function findPath(
  map: WorldMapData,
  start: TileCoord,
  goal: TileCoord,
  maxSteps = 400,
): TileCoord[] {
  const sx = Math.round(start.tx);
  const sy = Math.round(start.ty);
  const gx = Math.round(goal.tx);
  const gy = Math.round(goal.ty);
  if (sx === gx && sy === gy) return [{ tx: gx, ty: gy }];
  if (
    gx < 0 ||
    gy < 0 ||
    gx >= map.width ||
    gy >= map.height ||
    !map.walkable[gy][gx]
  ) {
    return [];
  }

  const open: Node[] = [
    { tx: sx, ty: sy, g: 0, f: Math.abs(gx - sx) + Math.abs(gy - sy) },
  ];
  const gScore = new Map<string, number>([[key(sx, sy), 0]]);
  const cameFrom = new Map<string, string>();
  const closed = new Set<string>();

  let visited = 0;
  while (open.length > 0 && visited < maxSteps) {
    visited += 1;
    open.sort((a, b) => a.f - b.f);
    const cur = open.shift()!;
    const ck = key(cur.tx, cur.ty);
    if (cur.tx === gx && cur.ty === gy) {
      const path: TileCoord[] = [];
      let trace: string | undefined = ck;
      while (trace) {
        const [x, y] = trace.split(",").map(Number);
        path.unshift({ tx: x, ty: y });
        trace = cameFrom.get(trace);
      }
      return path;
    }
    closed.add(ck);

    for (const [dx, dy] of DIRS) {
      const nx = cur.tx + dx;
      const ny = cur.ty + dy;
      if (nx < 0 || ny < 0 || nx >= map.width || ny >= map.height) continue;
      if (!map.walkable[ny][nx]) continue;
      const nk = key(nx, ny);
      if (closed.has(nk)) continue;

      const tile = map.terrain[ny][nx];
      const stepCost = tile === "road" || tile === "stone" ? 0.75 : 1.0;
      const tentative = cur.g + stepCost;
      if (tentative < (gScore.get(nk) ?? Number.POSITIVE_INFINITY)) {
        cameFrom.set(nk, ck);
        gScore.set(nk, tentative);
        const h = Math.abs(gx - nx) + Math.abs(gy - ny);
        open.push({ tx: nx, ty: ny, g: tentative, f: tentative + h });
      }
    }
  }
  return [];
}
