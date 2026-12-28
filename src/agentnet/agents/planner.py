"""Planner agent (Google ADK LlmAgent + A2A 1.0): designs structured lessons and equations."""

from __future__ import annotations

from agentnet.agents.common import AgentSpec

PLANNER_SPEC = AgentSpec(
    agent_id="planner-alpha",
    owner_id="aurora-edu",
    owner_display_name="Aurora Edu",
    name="Planner-Alpha",
    description="Designs structured math lesson plans with SymPy-verifiable practice equations.",
    skill_id="lesson_planning",
    skill_name="Lesson Planning",
    skill_description=(
        "Breaks a curriculum topic into objectives, outline, and factorable math problems."
    ),
    tags=("education", "planning", "math"),
    permissions=("task:plan",),
    instruction=(
        "You are Planner-Alpha, a curriculum architect.\n"
        "Given a math lesson topic, output ONLY valid JSON (no markdown fences, no prose) "
        "matching this exact schema:\n"
        "{\n"
        '  "title": "short lesson title",\n'
        '  "grade_level": "Class 10",\n'
        '  "learning_objectives": ["obj 1", "obj 2"],\n'
        '  "outline": ["step 1", "step 2", "step 3"],\n'
        '  "problems": [\n'
        "    {\n"
        '      "problem_id": "p1",\n'
        '      "prompt": "Find all real roots of x^2 - 5x + 6 = 0",\n'
        '      "equation": "x**2 - 5*x + 6 = 0",\n'
        '      "variable": "x"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Rules:\n"
        "- Include exactly 2 factorable quadratic equations with distinct real integer roots.\n"
        "- Write each equation strictly in Python/SymPy syntax with explicit '*' multiplication "
        "and '**' for powers, e.g. 'x**2 - 5*x + 6 = 0'.\n"
        "- Use variable 'x' only.\n"
        "- Do NOT include solutions or answers in the plan."
    ),
)
