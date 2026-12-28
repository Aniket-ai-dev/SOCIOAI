import { useEffect, useImperativeHandle, useRef, forwardRef } from "react";
import Phaser from "phaser";
import { TownScene } from "../game/TownScene";
import type { AgentProfile, BuildingStatus, LiveEvent, ScreenRect } from "../types";

export interface TownCanvasHandle {
  getBuildingRect: (buildingId: string) => ScreenRect | null;
}

interface TownCanvasProps {
  agents: AgentProfile[];
  buildingStatuses: Record<string, BuildingStatus>;
  emergencyStopped: boolean;
  selectedAgentId: string | null;
  latestEvent: LiveEvent | null;
  onSelectAgent: (agentId: string) => void;
  onSelectBuilding: (buildingId: string) => void;
}

export const TownCanvas = forwardRef<TownCanvasHandle, TownCanvasProps>(function TownCanvas(
  {
    agents,
    buildingStatuses,
    emergencyStopped,
    selectedAgentId,
    latestEvent,
    onSelectAgent,
    onSelectBuilding,
  },
  ref,
) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const gameRef = useRef<Phaser.Game | null>(null);
  const sceneRef = useRef<TownScene | null>(null);
  const onSelectAgentRef = useRef(onSelectAgent);
  const onSelectBuildingRef = useRef(onSelectBuilding);
  onSelectAgentRef.current = onSelectAgent;
  onSelectBuildingRef.current = onSelectBuilding;

  useImperativeHandle(ref, () => ({
    getBuildingRect: (id: string) => sceneRef.current?.getBuildingScreenRect(id) ?? null,
  }));

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const scene = new TownScene();
    scene.setCallbacks(
      (id) => onSelectAgentRef.current(id),
      (bid) => onSelectBuildingRef.current(bid),
    );
    sceneRef.current = scene;

    const game = new Phaser.Game({
      type: Phaser.AUTO,
      parent: el,
      width: Math.max(480, el.clientWidth),
      height: Math.max(360, el.clientHeight),
      backgroundColor: "#6aa344",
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
        Math.max(360, Math.floor(rect.width)),
        Math.max(280, Math.floor(rect.height)),
      );
      sceneRef.current?.refitCamera();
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
    if (!scene || !scene.sys?.isActive()) return;
    scene.syncState(agents, buildingStatuses, emergencyStopped, selectedAgentId);
  }, [agents, buildingStatuses, emergencyStopped, selectedAgentId]);

  useEffect(() => {
    if (!latestEvent) return;
    const scene = sceneRef.current;
    if (!scene || !scene.sys?.isActive()) return;
    scene.handleEvent(latestEvent);
  }, [latestEvent]);

  return (
    <div
      ref={containerRef}
      className="h-screen w-screen overflow-hidden bg-[#6aa344]"
      aria-label="Agent Town interactive pixel village"
    />
  );
});
