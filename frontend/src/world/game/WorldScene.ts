import Phaser from "phaser";
import type {
  AgentProfile,
  BuildingStatus,
  Mission,
  NormalizedEvent,
  TownBuildingState,
  WorldInteraction,
} from "../../types/domain";
import { BUILDING_INTERACTIONS } from "../WorldEventBridge";
import { AgentCharacterManager } from "./AgentCharacterManager";
import { BuildingManager } from "./BuildingManager";
import { computeDepth, DEPTH_LAYER, tileToWorld } from "./IsoProjection";
import { ensureWorldAssets } from "./WorldAssetLoader";
import { WorldEventAnimator } from "./WorldEventAnimator";
import { WorldInteractionManager } from "./WorldInteractionManager";
import { createStarterWorldMap, type WorldMapData } from "./WorldMap";

export class WorldScene extends Phaser.Scene {
  private mapData!: WorldMapData;
  private buildingManager!: BuildingManager;
  private characterManager!: AgentCharacterManager;
  private eventAnimator!: WorldEventAnimator;
  private onInteract?: (interaction: WorldInteraction) => void;
  private onEscape?: () => void;

  private reducedMotion = false;
  private lowPerformance = false;
  private tabHidden = false;
  private pendingAgents: AgentProfile[] = [];
  private pendingMissions: Mission[] = [];
  private pendingStatuses: Record<string, BuildingStatus> = {};
  private pendingStopped = false;
  private pendingSelectedAgent: string | null = null;
  private pendingTownBuildings: TownBuildingState[] = [];
  private onVisChange?: () => void;

  constructor() {
    super("SocioAIWorldScene");
  }

  configure(opts: {
    onInteract: (interaction: WorldInteraction) => void;
    onEscape: () => void;
  }): void {
    this.onInteract = opts.onInteract;
    this.onEscape = opts.onEscape;
  }

  create(): void {
    this.mapData = createStarterWorldMap();
    ensureWorldAssets(this, this.mapData.buildings);
    this.renderTerrain();

    this.buildingManager = new BuildingManager(this, (buildingId) => {
      const action = BUILDING_INTERACTIONS[buildingId];
      if (action) this.onInteract?.(action);
    });
    this.buildingManager.placeBuildings(this.mapData.buildings);

    this.characterManager = new AgentCharacterManager(this, this.mapData, (agentId) => {
      this.onInteract?.({ type: "OPEN_AGENT", agentId });
    });
    this.characterManager.spawnNovaGuide();

    this.eventAnimator = new WorldEventAnimator(
      this,
      this.buildingManager,
      this.characterManager,
    );

    const interactions = new WorldInteractionManager(this, () => this.onEscape?.());
    interactions.attach();

    this.centerCamera();
    this.scale.on("resize", () => this.centerCamera());

    this.onVisChange = () => {
      this.tabHidden = document.hidden;
    };
    document.addEventListener("visibilitychange", this.onVisChange);

    this.events.once(Phaser.Scenes.Events.SHUTDOWN, () => {
      if (this.onVisChange) {
        document.removeEventListener("visibilitychange", this.onVisChange);
      }
    });

    this.syncState(
      this.pendingAgents,
      this.pendingMissions,
      this.pendingStatuses,
      this.pendingStopped,
      this.pendingSelectedAgent,
      this.pendingTownBuildings,
    );
  }

  private renderTerrain(): void {
    const { width, height, terrain, trees, lamps } = this.mapData;
    for (let ty = 6; ty < height - 4; ty += 1) {
      for (let tx = 6; tx < width - 6; tx += 1) {
        const kind = terrain[ty][tx];
        const pos = tileToWorld(tx, ty);
        let tex = "iso_grass_0";
        let layer: number = DEPTH_LAYER.terrain;
        if (kind === "grass") tex = (tx + ty) % 2 === 0 ? "iso_grass_0" : "iso_grass_1";
        else if (kind === "dirt") tex = "iso_dirt";
        else if (kind === "stone") {
          tex = "iso_stone";
          layer = DEPTH_LAYER.road;
        } else if (kind === "road") {
          tex = "iso_road";
          layer = DEPTH_LAYER.road;
        } else if (kind === "water") {
          tex = "iso_water";
        }
        this.add
          .image(pos.x, pos.y, tex)
          .setOrigin(0.5, 0.5)
          .setDepth(computeDepth(tx, ty, layer));
      }
    }

    for (const tree of trees) {
      const pos = tileToWorld(tree.tx, tree.ty);
      this.add
        .image(pos.x, pos.y + 4, `iso_tree_${tree.variant}`)
        .setOrigin(0.5, 0.88)
        .setDepth(computeDepth(tree.tx, tree.ty, DEPTH_LAYER.prop));
    }

    for (const lamp of lamps) {
      const pos = tileToWorld(lamp.tx, lamp.ty);
      this.add
        .image(pos.x, pos.y + 2, "iso_lamp")
        .setOrigin(0.5, 0.88)
        .setDepth(computeDepth(lamp.tx, lamp.ty, DEPTH_LAYER.prop));
    }
  }

  centerCamera(): void {
    const cam = this.cameras?.main;
    if (!cam) return;
    const center = tileToWorld(23, 19);
    const zx = this.scale.width / 1540;
    const zy = this.scale.height / 860;
    const baseZoom = Math.min(zx, zy) * 1.12;
    cam.setZoom(Phaser.Math.Clamp(baseZoom, 0.36, 1.08));
    cam.centerOn(center.x, center.y - 10);
  }

  setAccessibility(reducedMotion: boolean, lowPerformance: boolean): void {
    this.reducedMotion = reducedMotion;
    this.lowPerformance = lowPerformance;
  }

  syncState(
    agents: AgentProfile[],
    missions: Mission[],
    statuses: Record<string, BuildingStatus>,
    emergencyStopped: boolean,
    selectedAgentId: string | null,
    townBuildings?: TownBuildingState[],
  ): void {
    this.pendingAgents = agents;
    this.pendingMissions = missions;
    this.pendingStatuses = statuses;
    this.pendingStopped = emergencyStopped;
    this.pendingSelectedAgent = selectedAgentId;
    this.pendingTownBuildings = townBuildings ?? [];
    if (!this.buildingManager || !this.characterManager) return;
    this.buildingManager.updateStatuses(statuses, emergencyStopped, townBuildings);
    this.characterManager.sync(
      agents,
      missions,
      emergencyStopped,
      selectedAgentId,
      townBuildings,
    );
  }

  handleNormalizedEvent(evt: NormalizedEvent): void {
    if (!this.eventAnimator) return;
    this.eventAnimator.play(evt, this.reducedMotion || this.lowPerformance);
  }

  update(_time: number, delta: number): void {
    if (this.tabHidden || this.lowPerformance) return;
    this.characterManager?.tick(Math.min(delta, 100) / 1000, this.reducedMotion);
  }
}
