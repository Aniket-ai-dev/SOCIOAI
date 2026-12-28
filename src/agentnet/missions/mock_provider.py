"""Explicit deterministic mock agent provider for zero-Gemini offline verification.

Never calls Gemini or any external network. Always clearly labeled
`provider_mode = 'deterministic_mock'` so mock outputs can never masquerade as live LLM runs.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from agentnet.tasks import AgentCallResult

PROVIDER_MODE = "deterministic_mock"


def make_mock_invoker(mode: str = "valid"):
    """Build an async AgentInvoker returning deterministic ADK/A2A-shaped lesson payloads.

    Modes:
      - 'valid': produces an accurate Class 10 quadratic lesson & independent solve.
      - 'wrong_answer': solver returns wrong roots to prove verifier catches falsehoods.
      - 'malformed': planner returns invalid JSON schema to prove malformed output handling.
      - 'timeout': delays past call timeout to test deadline/retry recovery.
    """

    async def _invoke(
        stage: str,
        agent_row: dict[str, Any],
        payload: dict[str, Any],
        task_id: str,
        deadline_mono: float,
    ) -> AgentCallResult:
        del agent_row, task_id, deadline_mono
        if mode == "timeout":
            await asyncio.sleep(5.0)
            return AgentCallResult(payload=None, raw_text="", tokens_used=0)

        if stage == "plan":
            if mode == "malformed":
                raw = '{"invalid": true}'
                return AgentCallResult(payload=raw, raw_text=raw, tokens_used=0)
            plan = {
                "title": f"Mock Lesson: {str(payload.get('topic', 'Quadratic Equations'))[:60]}",
                "grade_level": "Class 10",
                "learning_objectives": [
                    "Factor simple quadratic equations accurately.",
                    "Verify roots by substitution back into the equation.",
                ],
                "outline": [
                    "Review standard form ax^2 + bx + c = 0.",
                    "Worked factoring example.",
                    "Independent practice problem check.",
                ],
                "problems": [
                    {
                        "problem_id": "p1",
                        "prompt": "Find all real roots of x**2 - 5*x + 6 = 0 by factoring.",
                        "equation": "x**2 - 5*x + 6 = 0",
                        "variable": "x",
                    }
                ],
            }
            raw = json.dumps(plan, separators=(",", ":"))
            return AgentCallResult(payload=plan, raw_text=raw, tokens_used=0)

        if stage == "write":
            lesson = {
                "title": "Factoring Quadratic Equations (Deterministic Mock)",
                "explanation": (
                    "To solve a quadratic equation by factoring, rewrite it in standard form "
                    "ax^2 + bx + c = 0, split the middle term into two factors whose product "
                    "equals a*c and sum equals b, then apply the zero-product property to find "
                    "each real root and check by substitution."
                ),
                "worked_example": (
                    "For x**2 - 5*x + 6 = 0, integers -2 and -3 multiply to 6 and add to -5, "
                    "giving (x - 2)(x - 3) = 0, so x = 2 or x = 3."
                ),
                "practice_solutions": [
                    {
                        "problem_id": "p1",
                        "steps": [
                            "Split -5*x into -2*x and -3*x.",
                            "Factor as (x - 2)(x - 3) = 0.",
                            "Solve each linear factor: x = 2, x = 3.",
                        ],
                        "answer_expr": "(x - 2)*(x - 3)",
                        "roots": ["2", "3"],
                    }
                ],
                "summary": (
                    "Factoring reduces quadratics to linear equations verified by substitution."
                ),
            }
            raw = json.dumps(lesson, separators=(",", ":"))
            return AgentCallResult(payload=lesson, raw_text=raw, tokens_used=0)

        if stage == "solve":
            roots = ["99", "-99"] if mode == "wrong_answer" else ["2", "3"]
            solved = {
                "solutions": [
                    {
                        "problem_id": "p1",
                        "steps": ["Independent SymPy-checkable solve via factoring."],
                        "answer_expr": (
                            "(x - 2)*(x - 3)" if mode != "wrong_answer" else "(x - 99)*(x + 99)"
                        ),
                        "roots": roots,
                    }
                ]
            }
            raw = json.dumps(solved, separators=(",", ":"))
            return AgentCallResult(payload=solved, raw_text=raw, tokens_used=0)

        raise RuntimeError(f"Unsupported mock stage: {stage!r}")

    return _invoke
