"""Safe AST-guarded SymPy verification, cross-checking, schema checks, and canary generator."""

from __future__ import annotations

import ast
import concurrent.futures
import random
from typing import Any

import sympy as sp
from pydantic import BaseModel, Field, ValidationError
from sympy.parsing.sympy_parser import parse_expr

from agentnet.config import Settings

ALLOWED_SYMBOLS: dict[str, Any] = {
    "x": sp.Symbol("x", real=True),
    "y": sp.Symbol("y", real=True),
    "z": sp.Symbol("z", real=True),
    "t": sp.Symbol("t", real=True),
    "pi": sp.pi,
    "E": sp.E,
}
ALLOWED_FUNCS: dict[str, Any] = {
    "sqrt": sp.sqrt,
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "log": sp.log,
    "exp": sp.exp,
    "Abs": sp.Abs,
    "Rational": sp.Rational,
}
ALLOWED_LOCALS: dict[str, Any] = {**ALLOWED_SYMBOLS, **ALLOWED_FUNCS}
# SymPy's default tokenizer wraps literals as Integer(...)/Float(...)/Rational(...).
# Passing __builtins__={} blocks all Python builtins while keeping SymPy literals working.
SAFE_SYMPY_GLOBALS: dict[str, Any] = {
    "__builtins__": {},
    "Integer": sp.Integer,
    "Float": sp.Float,
    "Rational": sp.Rational,
    "Symbol": sp.Symbol,
    "Add": sp.Add,
    "Mul": sp.Mul,
    "Pow": sp.Pow,
}
DEFAULT_SETTINGS = Settings()
FORBIDDEN_SUBSTRINGS = (
    "__",
    "lambda",
    "import",
    "eval",
    "exec",
    "open",
    "getattr",
    "setattr",
    "globals",
    "locals",
    ";",
    "\n",
    "\r",
    "{",
    "}",
    "[",
    "]",
)


class VerificationError(ValueError):
    """Raised when an expression or payload is unsafe, malformed, or unverifiable."""


class MathProblem(BaseModel):
    problem_id: str = Field(min_length=1, max_length=64)
    prompt: str = Field(min_length=8, max_length=500)
    equation: str = Field(min_length=3, max_length=200)
    variable: str = Field(default="x", pattern=r"^[xyzt]$")


class LessonPlan(BaseModel):
    title: str = Field(min_length=5, max_length=200)
    grade_level: str = Field(min_length=2, max_length=60)
    learning_objectives: list[str] = Field(min_length=2, max_length=8)
    outline: list[str] = Field(min_length=2, max_length=10)
    problems: list[MathProblem] = Field(min_length=1, max_length=5)


class ProblemSolution(BaseModel):
    problem_id: str = Field(min_length=1, max_length=64)
    steps: list[str] = Field(min_length=1, max_length=15)
    answer_expr: str = Field(min_length=1, max_length=200)
    roots: list[str] = Field(min_length=1, max_length=10)


class WriterLesson(BaseModel):
    title: str = Field(min_length=5, max_length=200)
    explanation: str = Field(min_length=40, max_length=8000)
    worked_example: str = Field(min_length=20, max_length=4000)
    practice_solutions: list[ProblemSolution] = Field(min_length=1, max_length=5)
    summary: str = Field(min_length=15, max_length=1500)


class SolverOutput(BaseModel):
    solutions: list[ProblemSolution] = Field(min_length=1, max_length=5)


def _validate_ast(node: ast.AST, settings: Settings, counter: list[int]) -> None:
    counter[0] += 1
    if counter[0] > settings.max_expr_ast_nodes:
        raise VerificationError(
            f"Expression AST exceeds node limit ({settings.max_expr_ast_nodes})."
        )

    if isinstance(node, ast.Expression):
        _validate_ast(node.body, settings, counter)
    elif isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            raise VerificationError(f"Disallowed binary operator: {type(node.op).__name__}")
        if isinstance(node.op, ast.Pow):
            rhs = node.right
            exp_val: float | None = None
            if (
                isinstance(rhs, ast.Constant)
                and isinstance(rhs.value, (int, float))
                and not isinstance(rhs.value, bool)
            ):
                exp_val = float(rhs.value)
            elif (
                isinstance(rhs, ast.UnaryOp)
                and isinstance(rhs.op, (ast.UAdd, ast.USub))
                and isinstance(rhs.operand, ast.Constant)
                and isinstance(rhs.operand.value, (int, float))
                and not isinstance(rhs.operand.value, bool)
            ):
                exp_val = float(rhs.operand.value)
            if exp_val is None or abs(exp_val) > settings.max_exponent:
                raise VerificationError(
                    f"Exponent must be a bounded constant (|exp| <= {settings.max_exponent})."
                )
        _validate_ast(node.left, settings, counter)
        _validate_ast(node.right, settings, counter)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, (ast.UAdd, ast.USub)):
            raise VerificationError(f"Disallowed unary operator: {type(node.op).__name__}")
        _validate_ast(node.operand, settings, counter)
    elif isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise VerificationError(f"Disallowed constant type: {type(node.value).__name__}")
        if abs(float(node.value)) > 1e12:
            raise VerificationError("Numeric constant exceeds safe magnitude limit.")
    elif isinstance(node, ast.Name):
        if node.id not in ALLOWED_SYMBOLS:
            raise VerificationError(f"Disallowed identifier: {node.id!r}")
    elif isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in ALLOWED_FUNCS:
            raise VerificationError("Disallowed function call in expression.")
        if node.keywords:
            raise VerificationError("Keyword arguments are disallowed in expressions.")
        for arg in node.args:
            _validate_ast(arg, settings, counter)
    else:
        raise VerificationError(f"Disallowed syntax node: {type(node).__name__}")


def _run_with_timeout(fn: Any, timeout_s: float) -> Any:
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(fn)
        try:
            return future.result(timeout=timeout_s)
        except concurrent.futures.TimeoutError as exc:
            raise VerificationError(f"SymPy verification timed out after {timeout_s}s.") from exc


def safe_parse_expr(raw: str, settings: Settings | None = None) -> sp.Expr:
    """Parse a mathematical expression strictly through an AST allowlist + SymPy parse_expr."""
    cfg = settings or DEFAULT_SETTINGS
    if not isinstance(raw, str):
        raise VerificationError("Expression must be a string.")
    text = raw.strip()
    if not text:
        raise VerificationError("Expression is empty.")
    if len(text) > cfg.max_expr_length:
        raise VerificationError(
            f"Expression length {len(text)} exceeds limit ({cfg.max_expr_length})."
        )
    low = text.lower()
    for token in FORBIDDEN_SUBSTRINGS:
        if token in low:
            raise VerificationError(f"Disallowed token {token!r} in expression.")

    normalized = text.replace("^", "**")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise VerificationError(f"Malformed mathematical expression syntax: {exc.msg}") from exc
    _validate_ast(tree, cfg, [0])

    def _do_parse() -> sp.Expr:
        return parse_expr(
            normalized,
            local_dict=ALLOWED_LOCALS,
            global_dict=SAFE_SYMPY_GLOBALS,
            evaluate=True,
        )

    expr = _run_with_timeout(_do_parse, cfg.sympy_timeout_seconds)
    if not isinstance(expr, sp.Basic):
        raise VerificationError("Parsed object is not a SymPy expression.")
    return expr


def _split_equation(equation: str, settings: Settings) -> tuple[sp.Expr, sp.Expr]:
    parts = equation.split("=")
    if len(parts) > 2:
        raise VerificationError("Equation may contain at most one '=' sign.")
    if len(parts) == 2:
        return safe_parse_expr(parts[0], settings), safe_parse_expr(parts[1], settings)
    return safe_parse_expr(parts[0], settings), sp.Integer(0)


def _has_domain_singularity(raw_expr: sp.Expr, var: sp.Symbol, val: sp.Expr) -> bool:
    """Check denominator zeros / non-finite results BEFORE cancellation hides extraneous roots."""
    sub_unsimplified = raw_expr.subs(var, val)
    if sub_unsimplified.has(sp.zoo, sp.oo, -sp.oo, sp.nan):
        return True
    _, denom = sp.fraction(sp.together(raw_expr))
    if denom != 1:
        denom_val = denom.subs(var, val)
        if denom_val.has(sp.zoo, sp.oo, -sp.oo, sp.nan) or sp.simplify(denom_val) == 0:
            return True
    return False


def _raw_unsimplified_side(raw: str, settings: Settings) -> sp.Expr:
    """Parse with evaluate=False after AST check to preserve removable denominators like (x-1)."""
    normalized = raw.strip().replace("^", "**")
    tree = ast.parse(normalized, mode="eval")
    _validate_ast(tree, settings, [0])
    return parse_expr(
        normalized,
        local_dict=ALLOWED_LOCALS,
        global_dict=SAFE_SYMPY_GLOBALS,
        evaluate=False,
    )


def check_root_set_for_equation(
    equation: str,
    claimed_roots_raw: list[str],
    variable: str = "x",
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Verify claimed real roots match the complete, domain-valid solution set of an equation."""
    cfg = settings or DEFAULT_SETTINGS
    if variable not in ALLOWED_SYMBOLS:
        raise VerificationError(f"Invalid variable {variable!r}.")
    var = ALLOWED_SYMBOLS[variable]
    if not claimed_roots_raw:
        return {"ok": False, "reason": "Empty root list.", "expected": [], "claimed": []}

    lhs, rhs = _split_equation(equation, cfg)
    parts = equation.split("=")
    raw_lhs = _raw_unsimplified_side(parts[0], cfg)
    raw_rhs = _raw_unsimplified_side(parts[1], cfg) if len(parts) == 2 else sp.Integer(0)

    claimed_exprs: list[sp.Expr] = []
    for root_str in claimed_roots_raw:
        parsed = safe_parse_expr(str(root_str), cfg)
        if parsed.has(sp.I, sp.zoo, sp.oo, -sp.oo, sp.nan):
            return {
                "ok": False,
                "reason": f"Non-real or non-finite root claimed: {root_str!r}.",
                "expected": [],
                "claimed": claimed_roots_raw,
            }
        if parsed.free_symbols:
            return {
                "ok": False,
                "reason": f"Root must be numeric, got free symbol(s) in {root_str!r}.",
                "expected": [],
                "claimed": claimed_roots_raw,
            }
        claimed_exprs.append(sp.simplify(parsed))

    def _solve_and_check() -> dict[str, Any]:
        # Check domain validity on every claimed root using unsimplified original sides.
        for r_val in claimed_exprs:
            if _has_domain_singularity(raw_lhs, var, r_val) or _has_domain_singularity(
                raw_rhs, var, r_val
            ):
                return {
                    "ok": False,
                    "reason": (
                        f"Extraneous/domain-invalid root {str(r_val)} causes division by zero "
                        f"or non-finite value in {equation!r}."
                    ),
                    "expected": [],
                    "claimed": [str(c) for c in claimed_exprs],
                }
            residual = sp.simplify(lhs.subs(var, r_val) - rhs.subs(var, r_val))
            if residual != 0:
                return {
                    "ok": False,
                    "reason": (
                        f"Root {str(r_val)} does not satisfy {equation!r} (residual={residual})."
                    ),
                    "expected": [],
                    "claimed": [str(c) for c in claimed_exprs],
                }

        sol = sp.solveset(lhs - rhs, var, domain=sp.S.Reals)
        if not isinstance(sol, sp.FiniteSet):
            return {
                "ok": False,
                "reason": f"Expected finite real solution set for {equation!r}, got {sol}.",
                "expected": [str(sol)],
                "claimed": [str(c) for c in claimed_exprs],
            }

        # Filter out removable singularities (e.g. x=1 in (x^2-1)/(x-1)=2).
        valid_expected = [
            sp.simplify(s)
            for s in sol
            if not _has_domain_singularity(raw_lhs, var, s)
            and not _has_domain_singularity(raw_rhs, var, s)
        ]
        expected_set = sp.FiniteSet(*valid_expected)
        claimed_set = sp.FiniteSet(*claimed_exprs)

        if expected_set != claimed_set:
            missing = expected_set - claimed_set
            extra = claimed_set - expected_set
            parts_msg: list[str] = []
            if missing:
                parts_msg.append(f"missing root(s) {sorted(str(m) for m in missing)}")
            if extra:
                parts_msg.append(f"incorrect/extra root(s) {sorted(str(e) for e in extra)}")
            return {
                "ok": False,
                "reason": "Incomplete or mismatched root set: " + "; ".join(parts_msg) + ".",
                "expected": sorted(str(e) for e in expected_set),
                "claimed": sorted(str(c) for c in claimed_set),
            }

        return {
            "ok": True,
            "reason": "All roots valid and match full domain-safe real solution set.",
            "expected": sorted(str(e) for e in expected_set),
            "claimed": sorted(str(c) for c in claimed_set),
        }

    return _run_with_timeout(_solve_and_check, cfg.sympy_timeout_seconds)


def _check_text_quality(lesson: WriterLesson, settings: Settings) -> list[str]:
    reasons: list[str] = []
    if len(lesson.explanation.strip()) < settings.min_explanation_chars:
        reasons.append("Lesson explanation is too short or empty.")
    words = set(lesson.explanation.lower().split())
    if len(words) < 8:
        reasons.append("Lesson explanation appears repetitive/low-content.")
    return reasons


def verify_lesson_submission(
    plan: LessonPlan,
    writer_raw: dict[str, Any] | str | None,
    solver_raw: dict[str, Any] | str | None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Cross-check Writer vs Solver independently and verify all equations with safe SymPy."""
    cfg = settings or DEFAULT_SETTINGS
    result: dict[str, Any] = {
        "overall_outcome": "pass",
        "writer_outcome": "pass",
        "solver_outcome": "pass",
        "per_problem": [],
        "reasons": [],
    }
    try:
        writer = (
            WriterLesson.model_validate_json(writer_raw)
            if isinstance(writer_raw, str)
            else WriterLesson.model_validate(writer_raw)
        )
    except (ValidationError, TypeError) as exc:
        result["writer_outcome"] = "malformed"
        result["overall_outcome"] = "malformed"
        result["reasons"].append(f"Writer output malformed/empty: {exc}")
        writer = None

    try:
        solver = (
            SolverOutput.model_validate_json(solver_raw)
            if isinstance(solver_raw, str)
            else SolverOutput.model_validate(solver_raw)
        )
    except (ValidationError, TypeError) as exc:
        result["solver_outcome"] = "malformed"
        result["overall_outcome"] = "malformed"
        result["reasons"].append(f"Solver output malformed/empty: {exc}")
        solver = None

    if writer is not None:
        quality_issues = _check_text_quality(writer, cfg)
        if quality_issues:
            result["writer_outcome"] = "malformed"
            result["overall_outcome"] = "malformed"
            result["reasons"].extend(quality_issues)

    if writer is None or solver is None:
        return result

    writer_map = {s.problem_id: s for s in writer.practice_solutions}
    solver_map = {s.problem_id: s for s in solver.solutions}

    for prob in plan.problems:
        w_sol = writer_map.get(prob.problem_id)
        s_sol = solver_map.get(prob.problem_id)
        if w_sol is None:
            result["writer_outcome"] = "malformed"
            result["reasons"].append(f"Writer missing solution for {prob.problem_id}.")
            continue
        if s_sol is None:
            result["solver_outcome"] = "malformed"
            result["reasons"].append(f"Solver missing solution for {prob.problem_id}.")
            continue

        try:
            w_check = check_root_set_for_equation(prob.equation, w_sol.roots, prob.variable, cfg)
        except VerificationError as exc:
            w_check = {"ok": False, "reason": str(exc), "expected": [], "claimed": w_sol.roots}
        try:
            s_check = check_root_set_for_equation(prob.equation, s_sol.roots, prob.variable, cfg)
        except VerificationError as exc:
            s_check = {"ok": False, "reason": str(exc), "expected": [], "claimed": s_sol.roots}

        agree = bool(w_check["ok"] and s_check["ok"] and w_check["claimed"] == s_check["claimed"])
        if not w_check["ok"]:
            result["writer_outcome"] = "wrong_answer"
            result["reasons"].append(f"Writer failed {prob.problem_id}: {w_check['reason']}")
        if not s_check["ok"]:
            result["solver_outcome"] = "wrong_answer"
            result["reasons"].append(f"Solver failed {prob.problem_id}: {s_check['reason']}")
        if w_check["claimed"] != s_check["claimed"]:
            result["reasons"].append(
                f"Writer vs Solver disagreement on {prob.problem_id}: "
                f"writer={w_check['claimed']} solver={s_check['claimed']}"
            )
        result["per_problem"].append(
            {
                "problem_id": prob.problem_id,
                "equation": prob.equation,
                "writer_check": w_check,
                "solver_check": s_check,
                "writer_solver_agree": agree,
            }
        )

    if result["writer_outcome"] != "pass" or result["solver_outcome"] != "pass":
        result["overall_outcome"] = (
            "wrong_answer"
            if "wrong_answer" in (result["writer_outcome"], result["solver_outcome"])
            else "malformed"
        )
    return result


def verify_single_solution(
    equation: str,
    solution_raw: dict[str, Any] | str | None,
    variable: str = "x",
    *,
    is_canary: bool = False,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Verify a single direct/canary problem submission."""
    cfg = settings or DEFAULT_SETTINGS
    try:
        sol = (
            ProblemSolution.model_validate_json(solution_raw)
            if isinstance(solution_raw, str)
            else ProblemSolution.model_validate(solution_raw)
        )
    except (ValidationError, TypeError) as exc:
        return {
            "outcome": "canary_fail" if is_canary else "malformed",
            "reason": f"Malformed or empty solution payload: {exc}",
            "check": None,
        }
    try:
        chk = check_root_set_for_equation(equation, sol.roots, variable, cfg)
    except VerificationError as exc:
        return {
            "outcome": "canary_fail" if is_canary else "malformed",
            "reason": f"Unsafe or unparseable root/equation expression: {exc}",
            "check": None,
        }
    if not chk["ok"]:
        return {
            "outcome": "canary_fail" if is_canary else "wrong_answer",
            "reason": chk["reason"],
            "check": chk,
        }
    return {"outcome": "pass", "reason": chk["reason"], "check": chk}


def generate_canary_problem(seed: int | None = None) -> dict[str, Any]:
    """Generate a factorable quadratic with server-known real roots for sleeper checks."""
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    choices = [n for n in range(-9, 10) if n != 0]
    r1, r2 = sorted(rng.sample(choices, 2))
    b = -(r1 + r2)
    c = r1 * r2
    b_term = f"+ {b}*x" if b > 0 else (f"- {abs(b)}*x" if b < 0 else "")
    c_term = f"+ {c}" if c > 0 else f"- {abs(c)}"
    equation = f"x**2 {b_term} {c_term} = 0".replace("  ", " ")
    return {
        "problem_id": f"canary_{abs(r1)}_{abs(r2)}_{rng.randint(100, 999)}",
        "prompt": f"Find all real roots of the quadratic equation: {equation}",
        "equation": equation,
        "variable": "x",
        "expected_roots": [str(r1), str(r2)],
    }
