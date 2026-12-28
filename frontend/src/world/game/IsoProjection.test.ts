import { describe, expect, it } from "vitest";
import { computeDepth, DEPTH_LAYER, tileToWorld, worldToTile } from "./IsoProjection";

describe("IsoProjection", () => {
  it("converts tile coordinates to world and back accurately", () => {
    const samples = [
      [0, 0],
      [21, 9],
      [12, 17],
      [30, 17],
      [22.5, 19.25],
    ];
    for (const [tx, ty] of samples) {
      const world = tileToWorld(tx, ty);
      const back = worldToTile(world.x, world.y);
      expect(back.tx).toBeCloseTo(tx, 6);
      expect(back.ty).toBeCloseTo(ty, 6);
    }
  });

  it("orders painter depth monotonically from north to south and across layers", () => {
    expect(computeDepth(20, 18, DEPTH_LAYER.terrain)).toBeLessThan(
      computeDepth(20, 18, DEPTH_LAYER.building),
    );
    expect(computeDepth(10, 10, DEPTH_LAYER.character)).toBeLessThan(
      computeDepth(12, 12, DEPTH_LAYER.character),
    );
  });
});
