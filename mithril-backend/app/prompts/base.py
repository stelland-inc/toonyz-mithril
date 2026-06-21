from dataclasses import dataclass
from typing import Callable, Any


@dataclass
class PromptTemplate:
    id: str
    version: str
    model: str
    _render: Callable[..., str]

    def render(self, **kwargs: Any) -> str:
        return self._render(**kwargs)
