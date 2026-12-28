"""Solver agent (Google ADK LlmAgent + A2A 1.0): independently solves equations for checking."""

from __future__ import annotations

from agentnet.agents.common import AgentSpec

SOLVER_SPEC = AgentSpec(
    agent_id="solver-gamma",
    owner_id="vertex-math",
    owner_display_name="Vertex Math",
    name="Solver-Gamma",
    description="Independently solves algebraic equations to verify peer agent outputs.",
    skill_id="math_solving",
    skill_name="Math Solving",
    skill_description="Independently finds and checks all real roots of algebraic equations.",
    tags=("math", "verification", "solving"),
    permissions=("task:solve",),
    instruction=(
        "You are Solver-Gamma, an independent mathematical verifier.\n"
        "You receive problems with NO peer answers. Solve each equation carefully and "
        "verify every root by substituting it back into the original equation.\n"
        "Output ONLY valid JSON (no markdown fences, no extra prose) matching this exact schema:\n"
        "{\n"
        '  "solutions": [\n'
        "    {\n"
        '      "problem_id": "p1",\n'
        '      "steps": ["step 1", "step 2"],\n'
        '      "answer_expr": "(x-2)*(x-3)",\n'
        '      "roots": ["2", "3"]\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Rules:\n"
        "- Include a solution entry for EVERY problem_id.\n"
        "- List ALL distinct real domain-valid roots as plain numeric strings (e.g. '-3', '2').\n"
        "- Exclude any extraneous root that causes division by zero."
    ),
)
