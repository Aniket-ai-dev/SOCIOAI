import type Phaser from "phaser";
import { TILE_HEIGHT, TILE_WIDTH } from "./IsoProjection";
import type { MapBuildingDef } from "./WorldMap";

function createCanvasTex(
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

function drawIsoDiamond(
  ctx: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  hw: number,
  hh: number,
  fill: string,
): void {
  ctx.beginPath();
  ctx.moveTo(cx, cy - hh);
  ctx.lineTo(cx + hw, cy);
  ctx.lineTo(cx, cy + hh);
  ctx.lineTo(cx - hw, cy);
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
}

function drawIsoTileBlock(
  ctx: CanvasRenderingContext2D,
  w: number,
  h: number,
  top: string,
  topAlt: string,
  leftSide: string,
  rightSide: string,
  slabHeight = 10,
): void {
  const hw = w / 2;
  const hh = TILE_HEIGHT / 2;
  const cy = hh + 2;

  // Left slab face
  ctx.beginPath();
  ctx.moveTo(0, cy);
  ctx.lineTo(hw, cy + hh);
  ctx.lineTo(hw, cy + hh + slabHeight);
  ctx.lineTo(0, cy + slabHeight);
  ctx.closePath();
  ctx.fillStyle = leftSide;
  ctx.fill();

  // Right slab face (cool shadow)
  ctx.beginPath();
  ctx.moveTo(w, cy);
  ctx.lineTo(hw, cy + hh);
  ctx.lineTo(hw, cy + hh + slabHeight);
  ctx.lineTo(w, cy + slabHeight);
  ctx.closePath();
  ctx.fillStyle = rightSide;
  ctx.fill();

  // Top isometric diamond
  drawIsoDiamond(ctx, hw, cy, hw, hh, top);

  // Subtle crisp voxel speckling
  ctx.fillStyle = topAlt;
  ctx.fillRect(Math.round(hw - 10), Math.round(cy - 3), 4, 2);
  ctx.fillRect(Math.round(hw + 6), Math.round(cy + 2), 3, 2);
  ctx.fillRect(Math.round(hw - 2), Math.round(cy + 6), 4, 2);
  void h;
}

/** Generate the cohesive voxel-inspired pixel-art asset library (zero mixed styles). */
export function ensureWorldAssets(scene: Phaser.Scene, buildings: MapBuildingDef[]): void {
  const tileCanvasH = TILE_HEIGHT + 14;
  createCanvasTex(scene, "iso_grass_0", TILE_WIDTH, tileCanvasH, (c) =>
    drawIsoTileBlock(c, TILE_WIDTH, tileCanvasH, "#7bc756", "#8fd669", "#549137", "#3f7028", 10),
  );
  createCanvasTex(scene, "iso_grass_1", TILE_WIDTH, tileCanvasH, (c) =>
    drawIsoTileBlock(c, TILE_WIDTH, tileCanvasH, "#70ba4c", "#83cc5e", "#4e8733", "#3b6925", 10),
  );
  createCanvasTex(scene, "iso_dirt", TILE_WIDTH, tileCanvasH, (c) =>
    drawIsoTileBlock(c, TILE_WIDTH, tileCanvasH, "#c4a374", "#d6b687", "#94744c", "#785c3a", 10),
  );
  createCanvasTex(scene, "iso_stone", TILE_WIDTH, tileCanvasH, (c) =>
    drawIsoTileBlock(c, TILE_WIDTH, tileCanvasH, "#e7e4db", "#f4f2ec", "#b5b0a2", "#969184", 10),
  );
  createCanvasTex(scene, "iso_road", TILE_WIDTH, tileCanvasH, (c) => {
    drawIsoTileBlock(c, TILE_WIDTH, tileCanvasH, "#ded9cc", "#ede9de", "#ada697", "#8f887a", 10);
    // Cobble highlight stones
    c.fillStyle = "#c9c2b2";
    c.fillRect(26, 13, 8, 4);
    c.fillRect(34, 18, 7, 3);
    c.fillRect(20, 19, 6, 3);
  });
  createCanvasTex(scene, "iso_water", TILE_WIDTH, tileCanvasH, (c) => {
    drawIsoTileBlock(c, TILE_WIDTH, tileCanvasH, "#38a3dc", "#7cd4ff", "#297fb0", "#20658c", 8);
    c.fillStyle = "#b0e7ff";
    c.fillRect(20, 14, 10, 2);
    c.fillRect(34, 20, 8, 2);
  });

  // Voxel oak tree
  createCanvasTex(scene, "iso_tree_0", 48, 66, (c) => {
    c.fillStyle = "rgba(22,36,16,0.28)";
    c.beginPath();
    c.ellipse(24, 57, 16, 7, 0, 0, Math.PI * 2);
    c.fill();
    // Trunk
    c.fillStyle = "#6e4c2e";
    c.fillRect(19, 36, 5, 22);
    c.fillStyle = "#543820";
    c.fillRect(24, 36, 5, 22);
    // Foliage voxel cubes
    c.fillStyle = "#2d5e24";
    c.fillRect(8, 20, 32, 18);
    c.fillStyle = "#3f7f32";
    c.fillRect(10, 12, 28, 20);
    c.fillStyle = "#569e45";
    c.fillRect(14, 6, 20, 14);
    c.fillStyle = "#76c062";
    c.fillRect(16, 8, 8, 5);
  });

  createCanvasTex(scene, "iso_tree_1", 48, 66, (c) => {
    c.fillStyle = "rgba(22,36,16,0.28)";
    c.beginPath();
    c.ellipse(24, 57, 14, 6, 0, 0, Math.PI * 2);
    c.fill();
    c.fillStyle = "#5c3f26";
    c.fillRect(20, 38, 4, 20);
    c.fillStyle = "#452e1b";
    c.fillRect(24, 38, 4, 20);
    // Tiered spruce silhouette
    c.fillStyle = "#245435";
    c.fillRect(8, 30, 32, 10);
    c.fillStyle = "#2f6b44";
    c.fillRect(12, 20, 24, 12);
    c.fillStyle = "#3f8759";
    c.fillRect(16, 10, 16, 12);
    c.fillStyle = "#5fa879";
    c.fillRect(19, 4, 10, 8);
  });

  // Stone lantern
  createCanvasTex(scene, "iso_lamp", 18, 34, (c) => {
    c.fillStyle = "rgba(20,30,15,0.25)";
    c.fillRect(4, 29, 10, 4);
    c.fillStyle = "#7a756b";
    c.fillRect(7, 14, 4, 17);
    c.fillStyle = "#5c574e";
    c.fillRect(9, 14, 2, 17);
    c.fillStyle = "#ffdfa0";
    c.fillRect(6, 7, 6, 7);
    c.fillStyle = "#fff6cf";
    c.fillRect(7, 8, 4, 4);
    c.fillStyle = "#4a453d";
    c.fillRect(4, 4, 10, 3);
  });

  // Extruded isometric voxel landmark sprites
  for (const b of buildings) {
    createBuildingSprite(scene, b);
  }

  // Citizen character sprite generator helper called per agent dynamically
  createCharacterTexture(scene, "char_nova", "#38b2ac", "#e5b85c", "#f6e05e");
}

function createBuildingSprite(scene: Phaser.Scene, b: MapBuildingDef): void {
  const key = `bldg_${b.id}`;
  const w = 220;
  const h = 190;
  createCanvasTex(scene, key, w, h, (c) => {
    const cx = w / 2;
    const baseY = 148;
    const spanX = 68 + b.footW * 5;
    const spanY = 34 + b.footH * 3;
    const wallH = b.id === "discovery_plaza" ? 12 : 20 + b.heightUnits * 11;

    // Ground drop shadow
    drawIsoDiamond(c, cx, baseY + 6, spanX + 10, spanY + 5, "rgba(20,34,18,0.26)");

    if (b.id === "discovery_plaza") {
      // Raised marble plaza dais + crystal fountain
      drawIsoDiamond(c, cx, baseY - 2, spanX, spanY, "#dfd8c8");
      drawIsoDiamond(c, cx, baseY - 6, spanX - 10, spanY - 5, "#efe9da");
      // Basin walls
      drawIsoDiamond(c, cx, baseY - 12, 34, 17, "#9e988a");
      drawIsoDiamond(c, cx, baseY - 15, 28, 14, "#3b92c7");
      drawIsoDiamond(c, cx, baseY - 15, 18, 9, "#7ad0f5");
      // Central crystal pillar
      c.fillStyle = "#c9c3b6";
      c.fillRect(cx - 6, baseY - 40, 12, 26);
      c.fillStyle = "#7ad0f5";
      c.fillRect(cx - 5, baseY - 48, 10, 10);
      c.fillStyle = "#e6f9ff";
      c.fillRect(cx - 3, baseY - 46, 4, 4);
      return;
    }

    // Left wall face
    c.beginPath();
    c.moveTo(cx - spanX, baseY);
    c.lineTo(cx, baseY + spanY);
    c.lineTo(cx, baseY + spanY - wallH);
    c.lineTo(cx - spanX, baseY - wallH);
    c.closePath();
    c.fillStyle = b.wallLeft;
    c.fill();

    // Right wall face (shaded)
    c.beginPath();
    c.moveTo(cx + spanX, baseY);
    c.lineTo(cx, baseY + spanY);
    c.lineTo(cx, baseY + spanY - wallH);
    c.lineTo(cx + spanX, baseY - wallH);
    c.closePath();
    c.fillStyle = b.wallRight;
    c.fill();

    // Doorway on right-front facade
    c.fillStyle = "#4d331f";
    c.fillRect(cx + 12, baseY + 6, 16, 22);
    c.fillStyle = "#755031";
    c.fillRect(cx + 14, baseY + 8, 12, 18);
    c.fillStyle = "#e5b85c";
    c.fillRect(cx + 22, baseY + 17, 2, 2);

    // Accent windows
    for (const wx of [cx - spanX + 26, cx - spanX + 52]) {
      c.fillStyle = "#33424f";
      c.fillRect(wx, baseY - wallH + 22, 16, 16);
      c.fillStyle = b.accent;
      c.fillRect(wx + 2, baseY - wallH + 24, 12, 12);
      c.fillStyle = "rgba(255,255,255,0.45)";
      c.fillRect(wx + 3, baseY - wallH + 25, 4, 4);
    }

    // Roof cap (warm left light, deep right edge)
    const roofY = baseY - wallH;
    c.beginPath();
    c.moveTo(cx - spanX - 6, roofY);
    c.lineTo(cx, roofY + spanY + 3);
    c.lineTo(cx, roofY + spanY - 8);
    c.lineTo(cx - spanX - 6, roofY - 11);
    c.closePath();
    c.fillStyle = b.roofColor;
    c.fill();

    c.beginPath();
    c.moveTo(cx + spanX + 6, roofY);
    c.lineTo(cx, roofY + spanY + 3);
    c.lineTo(cx, roofY + spanY - 8);
    c.lineTo(cx + spanX + 6, roofY - 11);
    c.closePath();
    c.fillStyle = b.roofDark;
    c.fill();

    drawIsoDiamond(c, cx, roofY - 11, spanX + 6, spanY + 3, b.roofLight);
    drawIsoDiamond(c, cx, roofY - 14, spanX - 10, spanY - 6, b.roofColor);

    // Role silhouette crest
    if (b.id === "verification_tower") {
      c.fillStyle = "#24543d";
      c.fillRect(cx - 10, roofY - 38, 20, 22);
      c.fillStyle = "#61e09f";
      c.fillRect(cx - 6, roofY - 34, 12, 10);
    } else if (b.id === "town_hall") {
      c.fillStyle = "#1f323d";
      c.fillRect(cx - 12, roofY - 34, 24, 18);
      c.fillStyle = "#e5b85c";
      c.fillRect(cx - 6, roofY - 28, 12, 8);
    } else if (b.id === "security_gate") {
      c.fillStyle = "#692c21";
      c.fillRect(cx - 26, roofY - 28, 10, 14);
      c.fillRect(cx + 16, roofY - 28, 10, 14);
      c.fillStyle = "#f2a65a";
      c.fillRect(cx - 24, roofY - 25, 6, 4);
      c.fillRect(cx + 18, roofY - 25, 6, 4);
    } else if (b.id === "workshop") {
      c.fillStyle = "#b59163";
      c.fillRect(cx + 18, roofY - 34, 12, 20);
      c.fillStyle = "#d9d2c5";
      c.fillRect(cx + 16, roofY - 37, 16, 4);
    }
  });
}

export function createCharacterTexture(
  scene: Phaser.Scene,
  key: string,
  tunicColor: string,
  hatColor: string,
  badgeColor: string,
): string {
  createCanvasTex(scene, key, 28, 38, (c) => {
    c.fillStyle = "rgba(0,0,0,0.28)";
    c.beginPath();
    c.ellipse(14, 34, 9, 4, 0, 0, Math.PI * 2);
    c.fill();
    // Legs
    c.fillStyle = "#334155";
    c.fillRect(8, 25, 5, 9);
    c.fillRect(15, 25, 5, 9);
    // Body / Tunic
    c.fillStyle = tunicColor;
    c.fillRect(6, 14, 16, 12);
    c.fillRect(3, 15, 3, 8);
    c.fillRect(22, 15, 3, 8);
    c.fillStyle = "rgba(255,255,255,0.22)";
    c.fillRect(6, 14, 16, 2);
    // Chest badge
    c.fillStyle = badgeColor;
    c.fillRect(12, 17, 4, 4);
    // Head
    c.fillStyle = "#edd0b4";
    c.fillRect(7, 4, 14, 11);
    // Hair/hat
    c.fillStyle = hatColor;
    c.fillRect(6, 1, 16, 5);
    // Eyes
    c.fillStyle = "#1f2933";
    c.fillRect(10, 9, 2, 2);
    c.fillRect(16, 9, 2, 2);
  });
  return key;
}
