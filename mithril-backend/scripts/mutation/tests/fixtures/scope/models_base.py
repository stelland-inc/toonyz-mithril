"""A fixture for the diff-scope tests: pydantic-style models, a nested function, compound statements. Never run."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, field_validator

LIMIT = 3
NAMES = ("a", "b")

if TYPE_CHECKING:
    def typed(x: int) -> int:
        return x + 1


class Job(BaseModel):
    """A job."""

    status: str = Field(default="queued", max_length=10)
    retries: int = 0
    tags: list = Field(default_factory=list, min_length=0)
    if LIMIT > 2:
        extra: int = 1
    counter = 0
    counter += 1

    @field_validator("status")
    @classmethod
    def check(cls, v: str, *, strict: bool = True) -> str:
        if strict and v == "":
            raise ValueError("empty")
        return v

    def run(self) -> int:
        return self.retries + 1

    class Config:
        frozen = True
        limit = LIMIT - 1


class Other(Job, extra="forbid"):
    level: int = 2

    def bump(self) -> int:
        return self.level * 2 + 1


def helper(a: int, b: int = 2) -> int:
    def inner() -> int:
        return a - 1

    return a + b + inner()
