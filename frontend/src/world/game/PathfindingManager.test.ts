import { describe, expect, it } from "vitest";
import { findPath } from "./PathfindingManager";
import { createStarterWorldMap } from "./WorldMap";

describe("PathfindingManager", () => {
  it("finds walkable path avoiding buildings and water", () => {
    const map = createStarterWorldMap();
    const path = findPath(map, { tx: 18, ty: 19 }, { tx: 29, ty: 19 });
    expect(path.length).toBeGreaterThan(2);
    for (const step of path) {
      expect(map.walkable[step.ty][step.tx]).toBe(true);
    }
  });

  it("returns empty path for blocked building interior target", () => {
    const map = createStarterWorldMap();
    const path = findPath(map, { tx: 22, ty: 15 }, { tx: 22, ty: 10 });
    expect(path).toEqual([]);
  });
});
