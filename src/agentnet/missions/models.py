"""Pydantic v2 request/response models for SocioAI Missions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TaskCategory = Literal[
    "education",
    "mathematics",
    "research",
    "coding",
    "data_analysis",
    "writing",
    "general",
]


class CreateMissionRequest(BaseModel):
    title: str = Field(default="", max_length=140)
    description: str = Field(min_length=5, max_length=2000)
    task_type: TaskCategory | None = None
    risk_level: Literal["low", "high"] | None = None
    execution_mode: Literal["standard", "strict_verified"] = "standard"


class ApproveMissionRequest(BaseModel):
    decision: Literal["approved", "rejected"] = "approved"
    note: str = Field(default="", max_length=500)


class CancelMissionRequest(BaseModel):
    reason: str = Field(default="Cancelled by workspace user", max_length=300)
