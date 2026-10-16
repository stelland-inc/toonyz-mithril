"""Direction-type staging rules for the Story Adaptation prompt (#922).

Story Adaptation owns clip count and order — the Storyboard translates one spec clip into
one output clip and may not merge or split — so File B's reaction / reveal / dialogue
staging has to reach the model here, where the "listener's reaction clip" is actually
created. Pure string builder: rules come from `direction_type_rules_v1.1.json`.

Only the work's own type is injected in full. A scene can borrow another type's reaction
and reveal staging when its scenePurpose leans to it (battle/awakening -> action,
romance_tension -> emotional), so those two lean types are appended as short conditional
sections; `psychological` and `default` are never borrowed. Dialogue density, lighting and
the rest stay the work's.
"""

import json

from app.services.datasets.direction_type import (
    DIRECTION_TYPES,
    resolve_direction_type,
)
from app.services.datasets.scene_tags import HOOK_TYPE_LEAN, SCENE_PURPOSE_LEAN

# Avoid rules that decide how a scene is cut into clips; the camera/lighting ones are
# Direction Analysis's job (#923) and the rest are QA's (#924).
_CLIP_STRUCTURE_AVOID = {
    "action": ("한 클립에 여러 동작 연결 금지",),
}

_STAGING_FIELDS = ("reaction_strategy", "reveal_strategy", "dialogue_density")

# Reveal rules that only set the camera ("공개 순간 카메라는 ...") are Direction Analysis's
# job (#923); this block decides clip structure only.
_CAMERA_MARKER = "카메라"


def _lines(rules: list[str]) -> str:
    return "\n".join(f"    · {r}" for r in rules)


def _borrow_tags(direction_type: str) -> str:
    tags = [t for t, lean in {**SCENE_PURPOSE_LEAN, **HOOK_TYPE_LEAN}.items() if lean == direction_type]
    return "/".join(sorted(tags))


def _clip_structure_avoid(direction_type: str) -> list[str]:
    prefixes = _CLIP_STRUCTURE_AVOID.get(direction_type, ())
    return [r for r in DIRECTION_TYPES[direction_type]["avoid_rules"] if r.startswith(prefixes)] if prefixes else []


def _reveal_rules(direction_type: str) -> list[str]:
    return [r for r in DIRECTION_TYPES[direction_type]["reveal_strategy"] if _CAMERA_MARKER not in r]


def _work_section(direction_type: str) -> str:
    spec = DIRECTION_TYPES[direction_type]
    avoid = _clip_structure_avoid(direction_type)
    parts = [
        f"  반응 클립:\n{_lines(spec['reaction_strategy'])}",
        f"  공개 연출 (hookType reveal 씬과 scenePurpose discovery 씬에 적용):\n{_lines(_reveal_rules(direction_type))}",
        f"  대사 배분 (원작 대사는 삭제하지 말고 클립에 나눠 담으세요):\n{_lines(spec['dialogue_density'])}",
    ]
    if avoid:
        parts.append(f"  클립 구성 금지:\n{_lines(avoid)}")
    return "\n".join(parts)


def _borrowed_section(direction_type: str) -> str:
    """A borrowing scene takes the lean type's reaction/reveal staging and adds its clip
    avoid rules to the work's (PD: avoid rules are unioned); dialogue density stays the work's."""
    spec = DIRECTION_TYPES[direction_type]
    parts = [
        f"- {_borrow_tags(direction_type)} 태그가 붙은 씬은 위 반응·공개 규칙 대신 아래 규칙을 따르세요 (대사 배분은 작품 규칙 유지):",
        f"  반응 클립:\n{_lines(spec['reaction_strategy'])}",
        f"  공개 연출:\n{_lines(_reveal_rules(direction_type))}",
    ]
    avoid = _clip_structure_avoid(direction_type)
    if avoid:
        parts.append(f"  클립 구성 금지 (작품 규칙에 더해 적용):\n{_lines(avoid)}")
    return "\n".join(parts)


def build_direction_staging_block(genre_hint: str | None, adaptation_mode: str = "animation") -> str:
    """Staging rules for the work's direction type, plus the borrowable lean types.

    Always non-empty: an unmapped or missing genre resolves to `default`, like the
    stamping in `_stamp_direction_types`, so the prompt never silently skips the block.
    """
    work_type = resolve_direction_type(genre_hint)
    leans = sorted({*SCENE_PURPOSE_LEAN.values(), *HOOK_TYPE_LEAN.values()} - {work_type})
    # Only the animation prompt has the one-clip opening hook; the trailer prompt has none.
    hook_note = "" if adaptation_mode == "trailer" else " (오프닝 훅 씬의 클립 1개 제한은 그대로 유지)"
    sections = [
        f"연출 규칙 — 씬을 클립으로 나눌 때 적용{hook_note}:",
        f"- 이 작품의 연출 유형은 {work_type}입니다.",
        _work_section(work_type),
        *(_borrowed_section(t) for t in leans),
        "- 새 클립을 만드는 규칙은 '반응 클립' 항목과 공개 직후의 '반응 샷'뿐입니다. 이 둘은 clips 배열에 별도 클립으로 만드세요.",
        "- 그 밖의 규칙에 나오는 컷·샷·정지·End-State Hold와 초 단위 표기는 모두 한 클립 안의 타이밍입니다. 이를 위해 별도 클립을 만들지 말고, 클립 길이는 5·8·10초 규칙을 따르세요.",
        "- 반응 클립·대사 배분 규칙을 따르기 위해 클립을 늘리더라도 씬당 클립 상한과 클립 예산은 지키고, 원작에 없는 사건은 만들지 마세요.",
    ]
    return "\n".join(sections)


def staging_hash_extra() -> tuple[str, ...]:
    """Everything that shapes the rendered block, for the prompt content hash.

    The rule text lives in the JSON and the lean maps, neither of which is in a builder's
    source, so an edit there would otherwise ship under an unchanged version.
    """
    import inspect
    import sys

    staged = {
        t: {f: spec[f] for f in (*_STAGING_FIELDS, "avoid_rules")}
        for t, spec in sorted(DIRECTION_TYPES.items())
    }
    return (
        inspect.getsource(sys.modules[__name__]),
        json.dumps(staged, ensure_ascii=False, sort_keys=True),
        json.dumps([SCENE_PURPOSE_LEAN, HOOK_TYPE_LEAN], sort_keys=True),
    )
