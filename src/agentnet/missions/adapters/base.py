"""TaskAdapter interface matching the SocioAI Master Specification."""

from __future__ import annotations

from typing import Any, Protocol


class TaskAdapter(Protocol):
    task_type: str
    verification_profile: str
    supported_fully: bool

    async def plan(self, mission: dict[str, Any]) -> dict[str, Any]: ...

    async def execute(
        self, mission: dict[str, Any], agents: list[dict[str, Any]]
    ) -> dict[str, Any]: ...

    async def verify(
        self, mission: dict[str, Any], outputs: list[dict[str, Any]]
    ) -> dict[str, Any]: ...

    async def summarize(
        self, mission: dict[str, Any], verification: dict[str, Any]
    ) -> dict[str, Any]: ...
