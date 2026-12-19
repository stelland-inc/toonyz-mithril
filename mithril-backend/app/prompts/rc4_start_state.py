"""What directing (03) and its editor are told of how a shot starts (demo 2026-12-19, shot 2-1; ``app.core.rc4_start_state``).

Appended last, with ``rc4_shot_agreement_enabled`` and the place plan on; off, every template is as it was, byte for byte.
"""

from __future__ import annotations

from app.prompts.base import PromptTemplate

VERSION = "start-v1"

RC4_START_STATE_RULES = "\n".join((
    "## 첫 화면은 일이 일어나기 직전이다",
    "- 이 샷의 acting이 인물을 바꾸면(깨어난다, 잠든다, 일어선다, 앉는다, 손에 쥔다) entry_state에는 바뀌기 직전의 모습을 쓴다. "
    "바뀐 모습은 acting과 exit_state에만 쓴다.",
    "- 깨어나는 샷은 눈을 감고 있는 모습으로, 일어서는 샷은 앉거나 누워 있는 모습으로 시작한다. 이미 깨어 있거나 서 있는 모습으로 "
    "시작하면 그 변화는 보이지 않는다.",
    "- 앞 샷에서 이미 일어난 일은 다시 일어나게 하지 않는다. 그때는 acting에서 그 변화를 뺀다.",
))

_CACHE: dict[tuple[str, str], PromptTemplate] = {}


def with_start(base: PromptTemplate) -> PromptTemplate:
    key = (base.id, base.version)
    if key not in _CACHE:
        _CACHE[key] = PromptTemplate(
            id=f"{base.id}_start", version=f"{base.version}.{VERSION}", model=base.model,
            _render=lambda: base.render() + "\n\n" + RC4_START_STATE_RULES, _hash_extra=(base.content_hash, RC4_START_STATE_RULES))
    return _CACHE[key]
