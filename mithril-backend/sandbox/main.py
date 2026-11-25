"""Sandbox API entry point: `uvicorn sandbox.main:app`. Guard first, then the prod app."""

from sandbox.guard import enforce

enforce()

from app.main import app  # noqa: E402
from sandbox.step4 import announce  # noqa: E402

announce()

__all__ = ["app"]
