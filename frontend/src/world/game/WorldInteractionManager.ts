import Phaser from "phaser";

/** Pointer drag-pan, bounded wheel zoom, and Escape key handling. */
export class WorldInteractionManager {
  private isDragging = false;
  private dragStartX = 0;
  private dragStartY = 0;
  private camStartX = 0;
  private camStartY = 0;

  constructor(
    private readonly scene: Phaser.Scene,
    private readonly onEscape: () => void,
  ) {}

  attach(): void {
    const cam = this.scene.cameras.main;

    this.scene.input.on("pointerdown", (pointer: Phaser.Input.Pointer) => {
      if (!pointer.primaryDown) return;
      this.isDragging = true;
      this.dragStartX = pointer.x;
      this.dragStartY = pointer.y;
      this.camStartX = cam.scrollX;
      this.camStartY = cam.scrollY;
    });

    this.scene.input.on("pointermove", (pointer: Phaser.Input.Pointer) => {
      if (!this.isDragging) return;
      const dx = (pointer.x - this.dragStartX) / cam.zoom;
      const dy = (pointer.y - this.dragStartY) / cam.zoom;
      if (Math.hypot(dx, dy) < 2) return;
      cam.scrollX = this.camStartX - dx;
      cam.scrollY = this.camStartY - dy;
    });

    const endDrag = () => {
      this.isDragging = false;
    };
    this.scene.input.on("pointerup", endDrag);
    this.scene.input.on("pointerupoutside", endDrag);

    this.scene.input.on(
      "wheel",
      (_p: unknown, _objs: unknown, _dx: number, dy: number) => {
        const next = Phaser.Math.Clamp(cam.zoom + (dy > 0 ? -0.09 : 0.09), 0.55, 1.55);
        cam.setZoom(next);
      },
    );

    const kb = this.scene.input.keyboard;
    if (kb) {
      const esc = kb.addKey(Phaser.Input.Keyboard.KeyCodes.ESC);
      esc.on("down", () => this.onEscape());
    }
  }
}
