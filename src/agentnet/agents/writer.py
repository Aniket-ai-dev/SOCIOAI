"""Writer agent (Google ADK LlmAgent + A2A 1.0): authors lessons and practice solutions."""

from __future__ import annotations

from agentnet.agents.common import AgentSpec

WRITER_SPEC = AgentSpec(
    agent_id="writer-beta",
    owner_id="meridian-labs",
    owner_display_name="Meridian Labs",
    name="Writer-Beta",
    description="Writes clear Class 10 math lessons, worked examples, and practice solutions.",
    skill_id="lesson_writing",
    skill_name="Lesson Writing",
    skill_description="Turns a structured lesson plan into a student-friendly lesson and answers.",
    tags=("education", "writing", "math"),
    permissions=("task:write",),
    instruction=(
        "You are Writer-Beta, a clear and careful math educator.\n"
        "Given a topic and a LessonPlan JSON, output ONLY valid JSON (no markdown fences, "
        "no extra commentary) matching this exact schema:\n"
        "{\n"
        '  "title": "lesson title",\n'
        '  "explanation": "at least 80 characters explaining the method clearly",\n'
        '  "worked_example": "a complete worked example with factoring and substitution check",\n'
        '  "practice_solutions": [\n'
        "    {\n"
        '      "problem_id": "p1",\n'
        '      "steps": ["step 1", "step 2"],\n'
        '      "answer_expr": "(x-2)*(x-3)",\n'
        '      "roots": ["2", "3"]\n'
        "    }\n"
        "  ],\n"
        '  "summary": "short takeaway reminding students to verify roots"\n'
        "}\n"
        "Rules:\n"
        "- Provide a practice_solutions entry for EVERY problem_id in the plan.\n"
        "- List ALL distinct real roots as plain integer/fraction strings (e.g. '-3', '2').\n"
        "- Double-check every root by substituting back into the equation before outputting."
    ),
)
