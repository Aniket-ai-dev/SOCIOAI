"""Mathematics adapter using existing AST-guarded SymPy solver & verification."""

from __future__ import annotations

from typing import Any

import sympy as sp

from agentnet.missions.planner import EQUATION_RE, build_mission_plan, classify_mission
from agentnet.verification import (
    ALLOWED_SYMBOLS,
    VerificationError,
    check_root_set_for_equation,
    safe_parse_expr,
)


class MathematicsTaskAdapter:
    """Solves and verifies explicit algebraic equations with zero eval()."""

    task_type = "mathematics"
    verification_profile = "sympy_deterministic"
    supported_fully = True

    async def plan(self, mission: dict[str, Any]) -> dict[str, Any]:
        profile = classify_mission(
            str(mission["description"]),
            override_type="mathematics",
            override_risk=str(mission.get("risk_level") or "high"),
        )
        return build_mission_plan(str(mission["title"]), str(mission["description"]), profile)

    async def execute(
        self, mission: dict[str, Any], agents: list[dict[str, Any]]
    ) -> dict[str, Any]:
        del agents
        text = str(mission["description"])
        match = EQUATION_RE.search(text)
        if not match:
            return {
                "equation": None,
                "error": "No explicit equation (with '=') found in mission description.",
            }
        equation = match.group(1).strip().replace("^", "**")
        var_name = next((v for v in ("x", "y", "z", "t") if v in equation), "x")
        var = ALLOWED_SYMBOLS[var_name]
        try:
            lhs_s, rhs_s = equation.split("=", 1)
            lhs = safe_parse_expr(lhs_s)
            rhs = safe_parse_expr(rhs_s)
            sol = sp.solveset(lhs - rhs, var, domain=sp.S.Reals)
            if not isinstance(sol, sp.FiniteSet):
                return {
                    "equation": equation,
                    "variable": var_name,
                    "roots": None,
                    "raw_solution": str(sol),
                }
            roots = sorted(str(sp.simplify(r)) for r in sol)
            return {
                "equation": equation,
                "variable": var_name,
                "roots": roots,
                "raw_solution": str(sol),
            }
        except VerificationError as exc:
            return {"equation": equation, "error": str(exc)}

    async def verify(
        self, mission: dict[str, Any], outputs: list[dict[str, Any]]
    ) -> dict[str, Any]:
        del mission
        out = outputs[0] if outputs else {}
        eq = out.get("equation")
        if out.get("error"):
            return {
                "status": "unable_to_verify" if eq is None else "failed",
                "verifier_version": "sympy-ast-1.0",
                "checks_performed": ["ast_allowlist"],
                "reasons": [str(out["error"])],
                "limitations": ["Provide an explicit equation such as x**2 - 5*x + 6 = 0."],
            }
        roots = out.get("roots")
        if roots is None:
            return {
                "status": "unable_to_verify",
                "verifier_version": "sympy-ast-1.0",
                "checks_performed": ["ast_allowlist", "sympy_solveset"],
                "reasons": [f"Solution set is not finite real: {out.get('raw_solution')}"],
                "limitations": ["Only finite real solution sets are automatically verified."],
            }
        try:
            chk = check_root_set_for_equation(str(eq), list(roots), str(out.get("variable", "x")))
        except VerificationError as exc:
            return {
                "status": "failed",
                "verifier_version": "sympy-ast-1.0",
                "checks_performed": ["ast_allowlist", "sympy_root_set"],
                "reasons": [str(exc)],
                "limitations": [],
            }
        return {
            "status": "passed" if chk["ok"] else "failed",
            "verifier_version": "sympy-ast-1.0",
            "checks_performed": ["ast_allowlist", "domain_singularity", "sympy_root_set"],
            "reasons": [] if chk["ok"] else [chk["reason"]],
            "details": chk,
            "limitations": ["Scoped to real equations in x/y/z/t with bounded exponents."],
        }

    async def summarize(
        self, mission: dict[str, Any], verification: dict[str, Any]
    ) -> dict[str, Any]:
        details = verification.get("details") or {}
        return {
            "title": mission["title"],
            "verification_status": verification["status"],
            "summary": (
                f"Verified real roots: {details.get('expected', [])}"
                if verification["status"] == "passed"
                else "; ".join(verification.get("reasons") or ["Unable to verify."])
            ),
        }
