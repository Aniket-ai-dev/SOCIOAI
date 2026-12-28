"""Honest non-math adapters that refuse unsafe host execution or fake verification."""

from __future__ import annotations

from typing import Any

from agentnet.missions.planner import build_mission_plan, classify_mission


class HonestLimitedAdapter:
    """Explicitly reports unsupported verification rather than fabricating success."""

    supported_fully = False

    def __init__(self, task_type: str, verification_profile: str) -> None:
        self.task_type = task_type
        self.verification_profile = verification_profile

    async def plan(self, mission: dict[str, Any]) -> dict[str, Any]:
        profile = classify_mission(
            str(mission["description"]),
            override_type=self.task_type,  # type: ignore[arg-type]
            override_risk=str(mission.get("risk_level") or "high"),
        )
        return build_mission_plan(str(mission["title"]), str(mission["description"]), profile)

    async def execute(
        self, mission: dict[str, Any], agents: list[dict[str, Any]]
    ) -> dict[str, Any]:
        del agents
        profile = classify_mission(
            str(mission["description"]),
            override_type=self.task_type,  # type: ignore[arg-type]
        )
        return {
            "executed": False,
            "task_type": self.task_type,
            "notice": profile.planner_note,
            "limitations": list(profile.limitations),
        }

    async def verify(
        self, mission: dict[str, Any], outputs: list[dict[str, Any]]
    ) -> dict[str, Any]:
        del mission, outputs
        status = "human_review_required" if self.task_type == "writing" else "unable_to_verify"
        profile = classify_mission("", override_type=self.task_type)  # type: ignore[arg-type]
        return {
            "status": status,
            "verifier_version": "policy-gate-1.0",
            "checks_performed": ["capability_policy_check"],
            "reasons": list(profile.limitations),
            "limitations": list(profile.limitations),
        }

    async def summarize(
        self, mission: dict[str, Any], verification: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "title": mission["title"],
            "verification_status": verification["status"],
            "summary": "; ".join(
                verification.get("reasons") or ["Manual review or sandbox needed."]
            ),
        }
