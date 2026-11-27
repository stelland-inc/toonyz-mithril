"""Sandbox worker entry point:
`taskiq worker sandbox.broker:broker app.workers.tasks`. Guard first, then the prod
broker. The object is the same `app.workers.broker.broker` the tasks register on."""

from sandbox.guard import enforce

enforce()

from app.workers.broker import broker  # noqa: E402
from sandbox.step4 import announce  # noqa: E402

announce()

__all__ = ["broker"]
