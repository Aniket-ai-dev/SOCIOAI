"""Vercel Python Function entrypoint exporting the FastAPI application."""

from agentnet.dashboard.app import app

__all__ = ["app"]
