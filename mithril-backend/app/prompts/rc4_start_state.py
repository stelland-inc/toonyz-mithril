"""What directing (03) and its editor are told of how a shot starts (demo 2026-12-19, shot 2-1; ``app.core.rc4_start_state``).

Appended last, with ``rc4_shot_agreement_enabled`` and the place plan on; off, every template is as it was, byte for byte.
"""

from __future__ import annotations

from app.prompts.base import PromptTemplate

VERSION = "start-v2"

RC4_START_STATE_RULES = "\n".join((
    "## 첫 화면은 일이 일어나기 직전이다",
    "- 이 샷의 acting이 인물을 바꾸면(깨어난다, 잠든다, 일어선다, 앉는다, 손에 쥔다) entry_state에는 바뀌기 직전의 모습을 쓴다. "
    "바뀐 모습은 acting과 exit_state에만 쓴다.",
    "- 깨어나는 샷은 눈을 감고 있는 모습으로, 일어서는 샷은 앉거나 누워 있는 모습으로 시작한다. 이미 깨어 있거나 서 있는 모습으로 "
    "시작하면 그 변화는 보이지 않는다.",
    "- 앞 샷에서 이미 일어난 일은 다시 일어나게 하지 않는다. 그때는 acting에서 그 변화를 뺀다.",
    "",
    "## 대본이 말하지 않은 것은 실제처럼 채운다",
    "- 대본에 적힌 사건, 순서, 대사는 그대로 둔다. 적혀 있지 않은 자세, 손, 물건이 놓인 자리는 실제 사람이 그 순간에 할 법한 대로 쓴다. "
    "처음 보는 사람이 '왜 저러고 있지?'라고 묻게 되면 고친다.",
    "- 자거나 정신을 잃은 사람의 몸은 힘이 빠져 있고, 물건을 들고 있지 않다. 물건은 손이 닿는 곳에 놓여 있고, 깨어난 뒤에 집는다. "
    "꿈 때문에 손을 뻗거나 몸을 움직이면 빈손이고, 찡그린 눈썹이나 벌어진 입처럼 그 까닭이 얼굴에 보인다.",
    "- 원인이 먼저, 반응이 나중이다. 소리가 나고, 듣고, 움직인다. 부딪히고, 멈추고, 본다.",
    "- 물건은 쓰는 사람이 쓰는 방향으로 놓이거나 들려 있고, 양손으로 할 일을 한 손으로 하지 않는다.",
))

_CACHE: dict[tuple[str, str], PromptTemplate] = {}


def with_start(base: PromptTemplate) -> PromptTemplate:
    key = (base.id, base.version)
    if key not in _CACHE:
        _CACHE[key] = PromptTemplate(
            id=f"{base.id}_start", version=f"{base.version}.{VERSION}", model=base.model,
            _render=lambda: base.render() + "\n\n" + RC4_START_STATE_RULES, _hash_extra=(base.content_hash, RC4_START_STATE_RULES))
    return _CACHE[key]
