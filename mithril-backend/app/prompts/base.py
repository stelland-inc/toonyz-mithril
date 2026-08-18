import hashlib
import inspect
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Callable


@dataclass
class PromptTemplate:
    id: str
    version: str
    model: str
    _render: Callable[..., str]
    # Source text of module-level constants the render function pulls in.
    # inspect.getsource(self._render) only covers the function body — a
    # constant referenced by name (e.g. STORY_MASTER_SYSTEM_PROMPT) can change
    # without the body's source text changing at all. Pass those constants'
    # values here so content_hash actually reflects the rendered prompt.
    _hash_extra: tuple[str, ...] = field(default=())

    def render(self, **kwargs: Any) -> str:
        return self._render(**kwargs)

    @cached_property
    def content_hash(self) -> str:
        payload = inspect.getsource(self._render) + "".join(self._hash_extra)
        return hashlib.sha256(payload.encode()).hexdigest()[:12]
