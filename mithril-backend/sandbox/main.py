"""Sandbox API entry point: `uvicorn sandbox.main:app`. Guard first, then the prod app."""

from sandbox.guard import enforce

enforce()

from app.main import app  # noqa: E402

__all__ = ["app"]
