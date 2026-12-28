"""Deterministic mission classifier and honest capability/verification profile planner."""

from __future__ import annotations

import re
from dataclasses import dataclass

from agentnet.missions.models import TaskCategory

EQUATION_RE = re.compile(r"([xyzt0-9+\-*/^().\s]+=\s*[xyzt0-9+\-*/^().\s]+)")


@dataclass(frozen=True)
class TaskProfile:
    task_type: TaskCategory
    risk_level: str
    verification_profile: str
    supported_fully: bool
    required_skills: tuple[str, ...]
    limitations: tuple[str, ...]
    planner_note: str


_PROFILES: dict[str, TaskProfile] = {
    "education": TaskProfile(
        task_type="education",
        risk_level="high",
        verification_profile="sympy_lesson_crosscheck",
        supported_fully=True,
        required_skills=("lesson_planning", "lesson_writing", "math_solving"),
        limitations=(
            "Deterministic SymPy checks verify exact algebraic roots and domain singularities; "
            "nuanced natural-language pedagogy is not formally proven.",
        ),
        planner_note=(
            "Executes via existing 3-agent ADK/A2A 1.0 pipeline (Planner -> Writer -> Solver)."
        ),
    ),
    "mathematics": TaskProfile(
        task_type="mathematics",
        risk_level="high",
        verification_profile="sympy_deterministic",
        supported_fully=True,
        required_skills=("math_solving",),
        limitations=(
            "AST-guarded SymPy supports finite real solution sets over x/y/z/t "
            "with bounded exponents.",
        ),
        planner_note="Direct symbolic check via safe_parse_expr & check_root_set_for_equation.",
    ),
    "writing": TaskProfile(
        task_type="writing",
        risk_level="low",
        verification_profile="human_review",
        supported_fully=False,
        required_skills=("lesson_writing",),
        limitations=(
            "Subjective writing quality cannot be deterministically verified; "
            "outputs stop in human_review_required.",
        ),
        planner_note="Drafting adapter deferred to Phase 4 expansion.",
    ),
    "research": TaskProfile(
        task_type="research",
        risk_level="high",
        verification_profile="citation_unverified",
        supported_fully=False,
        required_skills=("lesson_planning",),
        limitations=(
            "Automated citation retrieval verifier is not connected yet. "
            "LLM-generated citations are never treated as proof.",
        ),
        planner_note="Research verification adapter scheduled for Phase 4.",
    ),
    "coding": TaskProfile(
        task_type="coding",
        risk_level="high",
        verification_profile="sandbox_unavailable",
        supported_fully=False,
        required_skills=("math_solving",),
        limitations=(
            "Arbitrary generated code is NEVER executed on the API host. "
            "Coding missions remain unable_to_verify until an isolated sandbox is attached.",
        ),
        planner_note="Blocked from unsafe host execution by security policy.",
    ),
    "data_analysis": TaskProfile(
        task_type="data_analysis",
        risk_level="high",
        verification_profile="structural_only",
        supported_fully=False,
        required_skills=("math_solving",),
        limitations=(
            "No isolated analytics execution sandbox is configured yet; "
            "cannot run arbitrary data scripts.",
        ),
        planner_note="Data analysis adapter scheduled for Phase 4.",
    ),
    "general": TaskProfile(
        task_type="general",
        risk_level="low",
        verification_profile="unable_to_verify",
        supported_fully=False,
        required_skills=("lesson_planning",),
        limitations=(
            "General tasks lack a specialized deterministic verifier. "
            "Specify a Class 10 math lesson or equation for full SymPy verification.",
        ),
        planner_note="Classified as general; no automated verifier claimed.",
    ),
}


def classify_mission(
    description: str,
    *,
    override_type: TaskCategory | None = None,
    override_risk: str | None = None,
) -> TaskProfile:
    """Classify a mission conservatively and attach truthful verification expectations."""
    if override_type is not None:
        base = _PROFILES[override_type]
    else:
        low = description.lower()
        if any(
            k in low for k in ("lesson", "class 10", "worksheet", "quadratic", "teach", "factor")
        ):
            base = _PROFILES["education"]
        elif EQUATION_RE.search(description) or any(
            k in low for k in ("solve ", "roots of", "equation", "algebra")
        ):
            base = _PROFILES["mathematics"]
        elif any(k in low for k in ("python", "code", "function", "script", "debug", "refactor")):
            base = _PROFILES["coding"]
        elif any(k in low for k in ("research", "citation", "literature", "paper", "source")):
            base = _PROFILES["research"]
        elif any(k in low for k in ("dataset", "csv", "regression", "dataframe", "analytics")):
            base = _PROFILES["data_analysis"]
        elif any(k in low for k in ("essay", "blog", "article", "write ", "email", "story")):
            base = _PROFILES["writing"]
        else:
            base = _PROFILES["general"]

    if override_risk in ("low", "high"):
        return TaskProfile(
            task_type=base.task_type,
            risk_level=override_risk,
            verification_profile=base.verification_profile,
            supported_fully=base.supported_fully,
            required_skills=base.required_skills,
            limitations=base.limitations,
            planner_note=base.planner_note,
        )
    return base


def build_mission_plan(title: str, description: str, profile: TaskProfile) -> dict:
    """Construct a structured, inspectable mission plan without private chain-of-thought."""
    if profile.task_type == "education":
        stages = [
            {
                "order": 1,
                "name": "plan",
                "required_skill": "lesson_planning",
                "description": "Draft objectives, outline, and factorable equations (no answers).",
            },
            {
                "order": 2,
                "name": "write",
                "required_skill": "lesson_writing",
                "description": "Author explanation, worked example, and practice solutions.",
            },
            {
                "order": 3,
                "name": "solve",
                "required_skill": "math_solving",
                "description": "Independently solve raw equations (Writer answers hidden).",
            },
            {
                "order": 4,
                "name": "verify",
                "required_skill": "sympy_verifier",
                "description": "AST-guarded SymPy root-set & domain check + signed receipts.",
            },
        ]
    elif profile.task_type == "mathematics":
        stages = [
            {
                "order": 1,
                "name": "parse_equation",
                "required_skill": "sympy_verifier",
                "description": "Validate equation strictly via AST allowlist (no eval).",
            },
            {
                "order": 2,
                "name": "solve",
                "required_skill": "math_solving",
                "description": "Compute real domain-valid solution set via SymPy.",
            },
            {
                "order": 3,
                "name": "verify",
                "required_skill": "sympy_verifier",
                "description": "Verify substitution residual == 0 and no domain singularities.",
            },
        ]
    else:
        stages = [
            {
                "order": 1,
                "name": "policy_check",
                "required_skill": "policy_gate",
                "description": "Evaluate capability support and safety boundaries honestly.",
            }
        ]

    return {
        "title": title,
        "description": description,
        "task_type": profile.task_type,
        "risk_level": profile.risk_level,
        "verification_profile": profile.verification_profile,
        "supported_fully": profile.supported_fully,
        "required_skills": list(profile.required_skills),
        "limitations": list(profile.limitations),
        "planner_note": profile.planner_note,
        "stages": stages,
        "approval_required": True,
    }
