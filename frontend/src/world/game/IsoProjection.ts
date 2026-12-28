export const TILE_WIDTH = 64;
export const TILE_HEIGHT = 32;

export interface TileCoord {
  tx: number;
  ty: number;
}

export interface WorldPoint {
  x: number;
  y: number;
}

/** Convert logical isometric tile coordinates (tx, ty) to 2D world pixel coordinates. */
export function tileToWorld(
  tx: number,
  ty: number,
  tileWidth = TILE_WIDTH,
  tileHeight = TILE_HEIGHT,
): WorldPoint {
  return {
    x: (tx - ty) * (tileWidth / 2),
    y: (tx + ty) * (tileHeight / 2),
  };
}

/** Exact inverse conversion from 2D world pixel coordinates back to tile coordinates. */
export function worldToTile(
  wx: number,
  wy: number,
  tileWidth = TILE_WIDTH,
  tileHeight = TILE_HEIGHT,
): TileCoord {
  const halfW = tileWidth / 2;
  const halfH = tileHeight / 2;
  return {
    tx: (wx / halfW + wy / halfH) / 2,
    ty: (wy / halfH - wx / halfW) / 2,
  };
}

/**
 * Deterministic painter's-algorithm depth value derived strictly from tile position,
 * rendering layer band, and optional object footprint offset.
 */
export const DEPTH_LAYER = {
  terrain: 0,
  decoration: 1000,
  road: 2000,
  foundation: 3000,
  building: 4000,
  prop: 5000,
  character: 6000,
  fx: 8000,
  marker: 9000,
} as const;

export function computeDepth(
  tx: number,
  ty: number,
  layer: number,
  footOffset = 0,
): number {
  return layer + (tx + ty + footOffset) * 10;
}
