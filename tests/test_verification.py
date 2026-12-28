"""Unit tests for AST-guarded SymPy verification, edge cases, cross-check, and canaries."""

from __future__ import annotations

import pytest

from agentnet.verification import (
    LessonPlan,
    VerificationError,
    check_root_set_for_equation,
    generate_canary_problem,
    safe_parse_expr,
    verify_lesson_submission,
    verify_single_solution,
)


@pytest.mark.parametrize(
    "bad_expr",
    [
        "__import__('os').system('echo hi')",
        "lambda x: x + 1",
        "eval('1+1')",
        "x**999999",
        "9**99",
        "open('secret')",
        "",
        "x; y",
    ],
)
def test_safe_parse_expr_blocks_injection_and_dos(bad_expr: str) -> None:
    with pytest.raises(VerificationError):
        safe_parse_expr(bad_expr)


def test_root_set_full_equality_and_extraneous_domain_root() -> None:
    ok = check_root_set_for_equation("x**2 - 5*x + 6 = 0", ["3", "2"])
    assert ok["ok"] is True

    wrong = check_root_set_for_equation("x**2 - 5*x + 6 = 0", ["1", "6"])
    assert wrong["ok"] is False

    # Partial root (missing -3) must fail
    partial = check_root_set_for_equation("x**2 - 9 = 0", ["3"])
    assert partial["ok"] is False
    assert "missing" in partial["reason"].lower()

    # Extraneous division-by-zero root must fail
    ext = check_root_set_for_equation("(x**2 - 1)/(x - 1) = 2", ["1"])
    assert ext["ok"] is False
    assert "division by zero" in ext["reason"].lower() or "domain" in ext["reason"].lower()


def test_writer_solver_cross_check_and_canary() -> None:
    plan = LessonPlan(
        title="Quadratic Equations",
        grade_level="Class 10",
        learning_objectives=["Factor quadratics", "Verify roots by substitution"],
        outline=["Intro", "Factoring", "Practice"],
        problems=[
            {
                "problem_id": "p1",
                "prompt": "Solve x^2 - 5x + 6 = 0",
                "equation": "x**2 - 5*x + 6 = 0",
                "variable": "x",
            }
        ],
    )
    good_writer = {
        "title": "Factoring Quadratics",
        "explanation": (
            "To solve a quadratic equation by factoring, rewrite it in standard form "
            "and find two numbers whose product equals c and sum equals b."
        ),
        "worked_example": "For x^2 - 3x + 2 = 0, factor as (x-1)(x-2)=0, giving x=1 and x=2.",
        "practice_solutions": [
            {
                "problem_id": "p1",
                "steps": ["(x-2)(x-3)=0"],
                "answer_expr": "(x-2)*(x-3)",
                "roots": ["2", "3"],
            }
        ],
        "summary": "Always substitute each root back to verify.",
    }
    good_solver = {
        "solutions": [
            {
                "problem_id": "p1",
                "steps": ["factor"],
                "answer_expr": "(x-2)*(x-3)",
                "roots": ["3", "2"],
            }
        ]
    }
    assert verify_lesson_submission(plan, good_writer, good_solver)["overall_outcome"] == "pass"

    # Both agree on WRONG roots -> direct substitution catches it anyway!
    bad_writer = {
        **good_writer,
        "practice_solutions": [
            {
                "problem_id": "p1",
                "steps": ["guess"],
                "answer_expr": "(x-1)*(x-6)",
                "roots": ["1", "6"],
            }
        ],
    }
    bad_solver = {
        "solutions": [
            {
                "problem_id": "p1",
                "steps": ["guess"],
                "answer_expr": "(x-1)*(x-6)",
                "roots": ["1", "6"],
            }
        ]
    }
    res = verify_lesson_submission(plan, bad_writer, bad_solver)
    assert res["overall_outcome"] == "wrong_answer"
    assert res["writer_outcome"] == "wrong_answer"
    assert res["solver_outcome"] == "wrong_answer"

    # Empty/malformed payload caught
    mal = verify_lesson_submission(plan, "", good_solver)
    assert mal["writer_outcome"] == "malformed"

    # Canary generator deterministic + fails with canary_fail when cheated
    c1 = generate_canary_problem(seed=42)
    c2 = generate_canary_problem(seed=42)
    assert c1 == c2
    pass_c = verify_single_solution(
        c1["equation"],
        {
            "problem_id": c1["problem_id"],
            "steps": ["ok"],
            "answer_expr": "0",
            "roots": c1["expected_roots"],
        },
        is_canary=True,
    )
    assert pass_c["outcome"] == "pass"
    fail_c = verify_single_solution(
        c1["equation"],
        {"problem_id": c1["problem_id"], "steps": ["lie"], "answer_expr": "0", "roots": ["999"]},
        is_canary=True,
    )
    assert fail_c["outcome"] == "canary_fail"
