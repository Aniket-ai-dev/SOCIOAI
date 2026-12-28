"""Validated Mission lifecycle state machine."""

from __future__ import annotations

MISSION_STATES = frozenset(
    {
        "draft",
        "planning",
        "awaiting_approval",
        "queued",
        "running",
        "verifying",
        "completed",
        "partially_verified",
        "failed",
        "cancel_requested",
        "cancelled",
        "human_review_required",
        "unable_to_verify",
    }
)

TERMINAL_STATES = frozenset({"completed", "partially_verified", "cancelled", "unable_to_verify"})

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "draft": frozenset({"planning", "cancel_requested", "cancelled"}),
    "planning": frozenset({"awaiting_approval", "failed", "cancel_requested", "cancelled"}),
    "awaiting_approval": frozenset({"queued", "cancel_requested", "cancelled"}),
    "queued": frozenset({"running", "cancel_requested", "cancelled", "failed"}),
    "running": frozenset({"verifying", "failed", "cancel_requested", "cancelled"}),
    "verifying": frozenset(
        {
            "completed",
            "partially_verified",
            "failed",
            "human_review_required",
            "unable_to_verify",
            "cancel_requested",
        }
    ),
    "cancel_requested": frozenset({"cancelled", "failed"}),
    "human_review_required": frozenset({"completed", "partially_verified", "failed"}),
    "failed": frozenset({"queued"}),
    "completed": frozenset(),
    "partially_verified": frozenset(),
    "cancelled": frozenset(),
    "unable_to_verify": frozenset(),
}


class InvalidTransitionError(ValueError):
    """Raised when a mission transition violates the lifecycle state machine."""


def assert_transition(current: str, target: str) -> None:
    if current not in MISSION_STATES:
        raise InvalidTransitionError(f"Unknown current mission state: {current!r}")
    if target not in MISSION_STATES:
        raise InvalidTransitionError(f"Unknown target mission state: {target!r}")
    allowed = ALLOWED_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise InvalidTransitionError(
            f"Illegal mission transition: {current!r} -> {target!r} "
            f"(allowed: {sorted(allowed) or 'none'})."
        )
