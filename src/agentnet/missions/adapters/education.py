"""Education adapter wrapping the existing 3-agent ADK/A2A 1.0 + SymPy lesson engine."""

from __future__ import annotations

from typing import Any

from agentnet.missions.planner import build_mission_plan, classify_mission
from agentnet.tasks import AgentInvoker, TaskEngine


class EducationTaskAdapter:
    """Delegates directly to existing `TaskEngine.run_lesson_task` without rewriting it."""

    task_type = "education"
    verification_profile = "sympy_lesson_crosscheck"
    supported_fully = True

    def __init__(self, engine: TaskEngine, invoker: AgentInvoker | None = None) -> None:
        self.engine = engine
        self.invoker = invoker

    async def plan(self, mission: dict[str, Any]) -> dict[str, Any]:
        profile = classify_mission(
            str(mission["description"]),
            override_type="education",
            override_risk=str(mission.get("risk_level") or "high"),
        )
        return build_mission_plan(str(mission["title"]), str(mission["description"]), profile)

    async def execute(
        self, mission: dict[str, Any], agents: list[dict[str, Any]]
    ) -> dict[str, Any]:
        del agents
        if self.invoker is None:
            raise RuntimeError(
                "Gemini/A2A invoker is not configured (set GEMINI_API_KEY and GEMINI_MODEL)."
            )
        task_record = await self.engine.run_lesson_task(
            str(mission["description"]),
            self.invoker,
            risk=str(mission.get("risk_level") or "high"),
            workspace_id=str(mission["workspace_id"]) if mission.get("workspace_id") else None,
            mission_id=str(mission["mission_id"]) if mission.get("mission_id") else None,
        )
        return {"task": task_record}

    async def verify(
        self, mission: dict[str, Any], outputs: list[dict[str, Any]]
    ) -> dict[str, Any]:
        del mission
        task_record = (outputs[0] if outputs else {}).get("task") or {}
        status = str(task_record.get("status") or "failed")
        ver = (task_record.get("result") or {}).get("verification") or {}
        overall = str(ver.get("overall_outcome") or ("pass" if status == "completed" else "failed"))
        if status == "cancelled":
            ver_status = "cancelled"
        elif status == "completed" and overall == "pass":
            ver_status = "passed"
        else:
            ver_status = "failed"
        return {
            "status": ver_status,
            "verifier_version": "sympy-ast-1.0",
            "checks_performed": [
                "schema_validation",
                "sympy_root_set",
                "domain_singularity",
                "writer_solver_crosscheck",
            ],
            "reasons": ver.get("reasons")
            or (
                []
                if ver_status == "passed"
                else [task_record.get("error_text") or "Verification failed."]
            ),
            "details": ver,
            "limitations": [
                "SymPy verifies exact mathematical roots and domain safety; "
                "nuanced prose pedagogy is not formally proven."
            ],
        }

    async def summarize(
        self, mission: dict[str, Any], verification: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "title": mission["title"],
            "verification_status": verification["status"],
            "summary": (
                "Verified Class 10 lesson completed across Planner, Writer, and independent Solver."
                if verification["status"] == "passed"
                else (
                    "Mission did not pass verification: "
                    f"{'; '.join(verification.get('reasons') or [])}"
                )
            ),
        }
