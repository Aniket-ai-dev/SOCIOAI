import type { WorldInteraction } from "../types/domain";

export type WorldInteractionListener = (interaction: WorldInteraction) => void;

export const BUILDING_INTERACTIONS: Record<string, WorldInteraction> = {
  town_hall: { type: "OPEN_TOWN_HALL" },
  discovery_plaza: { type: "OPEN_DISCOVERY" },
  workshop: { type: "OPEN_MISSION_COMPOSER" },
  verification_tower: { type: "OPEN_VERIFICATION" },
  security_gate: { type: "OPEN_SECURITY" },
};
