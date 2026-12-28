import { useEffect, useRef } from "react";
import Phaser from "phaser";
import type {
  AgentProfile,
  BuildingStatus,
  Mission,
  NormalizedEvent,
  TownBuildingState,
  WorldInteraction,
} from "../types/domain";
import { WorldScene } from "./game/WorldScene";

interface TownCanvasProps {
  agents: AgentProfile[];
  missions: Mission[];
  buildingStatuses: Record<string, BuildingStatus>;
  townBuildings?: TownBuildingState[];
  emergencyStopped: boolean;
  selectedAgentId: string | null;
  latestEvent: NormalizedEvent | null;
  reducedMotion: boolean;
  lowPerformance: boolean;
  className?: string;
  onInteract: (interaction: WorldInteraction) => void;
  onEscape: () => void;
}

export function TownCanvas({
  agents,
  missions,
  buildingStatuses,
  townBuildings,
  emergencyStopped,
  selectedAgentId,
  latestEvent,
  reducedMotion,
  lowPerformance,
  className = "h-full w-full",
  onInteract,
  onEscape,
}: TownCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const gameRef = useRef<Phaser.Game | null>(null);
  const sceneRef = useRef<WorldScene | null>(null);
  const interactRef = useRef(onInteract);
  const escRef = useRef(onEscape);
  interactRef.current = onInteract;
  escRef.current = onEscape;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const scene = new WorldScene();
    scene.configure({
      onInteract: (interaction) => interactRef.current(interaction),
      onEscape: () => escRef.current(),
    });
    sceneRef.current = scene;

    const game = new Phaser.Game({
      type: Phaser.AUTO,
      parent: el,
      width: Math.max(320, el.clientWidth),
      height: Math.max(220, el.clientHeight),
      backgroundColor: "#8ed0eb",
      pixelArt: true,
      roundPixels: true,
      scene: [scene],
      scale: { mode: Phaser.Scale.RESIZE, width: "100%", height: "100%" },
      banner: false,
    });
    gameRef.current = game;

    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      if (!rect || !gameRef.current) return;
      gameRef.current.scale.resize(
        Math.max(300, Math.floor(rect.width)),
        Math.max(220, Math.floor(rect.height)),
      );
      sceneRef.current?.centerCamera();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      sceneRef.current = null;
      game.destroy(true);
      gameRef.current = null;
    };
  }, []);

  useEffect(() => {
    const scene = sceneRef.current;
    if (!scene) return;
    // Always forward state so WorldScene buffers pendingAgents before create() completes.
    scene.setAccessibility(reducedMotion, lowPerformance);
    scene.syncState(
      agents,
      missions,
      buildingStatuses,
      emergencyStopped,
      selectedAgentId,
      townBuildings,
    );
  }, [
    agents,
    missions,
    buildingStatuses,
    townBuildings,
    emergencyStopped,
    selectedAgentId,
    reducedMotion,
    lowPerformance,
  ]);

  useEffect(() => {
    if (!latestEvent) return;
    const scene = sceneRef.current;
    if (!scene || !scene.sys?.isActive()) return;
    scene.handleNormalizedEvent(latestEvent);
  }, [latestEvent]);

  return (
    <div
      ref={containerRef}
      className={`${className} overflow-hidden bg-gradient-to-b from-[#a7dcf2] via-[#8ccde8] to-[#6fb6d6]`}
      aria-label="SocioAI isometric voxel 2.5D town world"
    />
  );
}
