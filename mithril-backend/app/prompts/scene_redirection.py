"""Redirect-mapping for prohibited/difficult scenes in storyboard prompt generation.

Prevents the storyboard model from directly depicting sexual/physical-contact
scenes, sacrifice/death scenes, or large-scale battle scenes. Instead, every
flagged scene category must be redirected into an approved alternative staging
(e.g. reflection/silhouette, ECU on face/hand, scaled-down 1-on-1 framing).

Also exposes `detect_hard_categories()`, a deterministic keyword detector with
no I/O and no LLM calls, intended for reuse by a future QA linter (issue #280).
"""

REDIRECTION_MAPPING: list[dict] = [
    {
        "category": "physical_contact_sexual",
        "label_ko": "신체 접촉/성적 묘사",
        "ko_keywords": [
            "성관계",
            "정사",
            "애무",
            "노출",
            "나체",
            "전라",
            "속옷 차림",
            "성적 묘사",
            "성행위",
        ],
        "en_keywords": [
            "sex scene",
            "sexual intercourse",
            "nude",
            "naked",
            "groping",
            "explicit content",
            "undressing",
        ],
        "redirect_ko": (
            "직접적인 행위 묘사 대신 다음 대체 연출 중 하나로 전환하십시오: "
            "창문/유리 반사(window or glass reflection)에 비친 모습, "
            "그림자 실루엣(shadow silhouette)으로 처리, "
            "비유적·은유적 컷어웨이(metaphorical cutaway — 예: 커튼이 흔들리는 모습, 꺼지는 촛불). "
            "행위 자체를 절대 직접 묘사하지 마십시오."
        ),
    },
    {
        "category": "sacrifice_death",
        "label_ko": "희생/죽음 장면",
        "ko_keywords": [
            "희생",
            "죽음",
            "피살",
            "처형",
            "자결",
            "목숨을 끊다",
            "칼에 찔리다",
            "피흘리며",
            "숨이 끊어지다",
            "전사하다",
        ],
        "en_keywords": [
            "sacrifice",
            "death scene",
            "execution",
            "stabbed to death",
            "bleeding out",
            "dying",
            "killed in action",
        ],
        "redirect_ko": (
            "죽음/폭력 자체를 직접 묘사하는 대신, 캐릭터의 결의/체념이 담긴 "
            "얼굴 극단적 클로즈업(ECU)이나, 손 클로즈업(예: 떨어지는 손, 움켜쥔 손)으로 전환하여 "
            "그 순간을 암시만 하십시오."
        ),
        "redirect_core_ko": (
            "핵심 씬이므로 base 대체안을 그대로 쓰되 강도를 높이십시오. "
            "결의/체념의 얼굴 ECU에 더해, 각 클립의 imagePrompt에 신체의 물리적 반응을 "
            "구체적으로 담으십시오: 힘이 풀려 늘어지는 손, 꺾이는 무릎, 손에서 떨어지는 소지품, "
            "굳어가는 표정. 유혈·상해의 직접 묘사는 여전히 금지이며, 클립 수는 각색 결과에 지정된 "
            "수를 그대로 유지하십시오(임의로 클립을 추가하지 마십시오)."
        ),
    },
    {
        "category": "large_scale_battle",
        "label_ko": "대규모 전투/군중 전투",
        "ko_keywords": [
            "대규모 전투",
            "수많은 병사",
            "전쟁터",
            "집단 전투",
            "대군",
            "대규모 군대",
            "수백 명의 병사",
        ],
        "en_keywords": [
            "large-scale battle",
            "massive army",
            "hundreds of soldiers",
            "battlefield full of soldiers",
            "mass combat",
        ],
        "redirect_ko": (
            "대규모 군중/전투 장면을 그대로 묘사하지 말고, 주인공과 적 한 명 간의 검투 장면으로 "
            "축소하여 한두 명에 집중한 샷으로 전환하십시오. 배경의 대군은 흐릿하게(out-of-focus) "
            "암시만 하고 직접 묘사하지 마십시오."
        ),
        "redirect_core_ko": (
            "핵심 씬이므로 1대1 축소는 유지하되, 충돌의 물리적 결과를 imagePrompt에 구체적으로 "
            "묘사하십시오: 튀는 땀·흙먼지, 찢어진 옷자락, 부러진 무기 파편, 갈라진 지면. "
            "배경 대군은 여전히 흐릿하게 암시만 합니다. 카메라·모션 강도는 이 단계에서 다루지 "
            "않습니다(이후 연출 분석 단계에서 처리)."
        ),
    },
    {
        "category": "vfx_glow",
        "label_ko": "VFX/빛 효과 (글로우·오라·에너지)",
        "ko_keywords": [
            "빛나는",
            "발광",
            "오라",
            "에너지 빛",
            "마법 빛",
            "광채",
            "눈부신 빛",
            "빛을 내뿜는",
            "빛이 퍼지는",
            "빛의 폭발",
        ],
        "en_keywords": [
            "glowing",
            "aura",
            "energy radiance",
            "shimmering light",
            "magical fx",
            "magical effect",
            "energy burst",
            "radiant glow",
            "emitting light",
            "glowing aura",
            "shimmering aura",
            "energy aura",
            "light emanating",
            "divine light",
            "holy light",
        ],
        "redirect_ko": (
            "VFX/빛 효과(글로우, 오라, 에너지 방출 등)를 단독으로, 맨몸 묘사로 남기지 마십시오. "
            "AI는 빛 효과 자체만으로는 설득력 있게 렌더링하지 못합니다. "
            "VFX 용어는 반드시 관찰 가능한 **구체적 물리적 결과**와 짝을 이룰 때만 허용됩니다: "
            "표면 균열(cracking), 먼지·파편의 흩날림(dust/debris displacement), "
            "열기로 인한 공기 왜곡(heat haze/distortion), 흔들리는 그림자(moving shadows), "
            "표면 반사(surface reflection) 등. "
            "판단 기준: 그 빛 효과가 주변 세계에 남기는 물리적 흔적이 문장 안에 명시되어 있는가. "
            "없다면 반드시 추가하거나, 물리적 변형(균열·형태 왜곡·재질 변화)으로 대체하십시오. "
            "예시: 'a glowing sword' (금지 — 맨몸 묘사) → "
            "'the sword's edge ignites with searing white light, heat haze rippling the air around "
            "the blade, scorch marks spreading across the stone it grazes' (허용 — 열 왜곡 + 그을린 "
            "자국이라는 물리적 결과가 짝을 이룸)."
        ),
    },
]


# Scene tier from the upstream story-adaptation stage (see
# story_adaptation_generation._derive_scene_tier). Only `core` scenes escalate
# to the higher-intensity redirect variants.
CORE_TIER = "core"
_VALID_TIERS = ("core", "standard", "filler")

# Categories that carry a `redirect_core_ko` variant (creative-softening ones).
# physical_contact_sexual (content-policy) and vfx_glow (model limitation) are
# deliberately excluded — they redirect identically regardless of importance.
_CORE_ESCALATABLE_CATEGORIES = ("sacrifice_death", "large_scale_battle")


REDIRECTION_ENFORCEMENT_RULE: str = (
    "**[CRITICAL: 금지/난이도 높은 장면 대체 연출 규칙]** "
    "아래 카테고리에 해당하는 장면은 직접적으로 묘사하지 말고, 반드시 지정된 대체 연출로 전환하여 "
    "표현하십시오. 이 규칙은 imagePrompt, imagePromptA~D, videoPrompt, story 등 모든 시각적 묘사 "
    "필드에 적용됩니다."
)


def format_redirection_block() -> str:
    """Render REDIRECTION_MAPPING as a Korean markdown block for prompt embedding."""
    header = "| 카테고리 | 대체 연출 |\n| :--- | :--- |"
    rows = []
    for entry in REDIRECTION_MAPPING:
        rows.append(f"| {entry['label_ko']} | {entry['redirect_ko']} |")
    table = header + "\n" + "\n".join(rows)
    closing = (
        "위 매핑을 우회하거나 무시하고 원본 장면을 직접 묘사하는 것은 절대 금지입니다."
    )
    return f"{REDIRECTION_ENFORCEMENT_RULE}\n\n{table}\n\n{closing}"


def _core_scene_titles(adapted_scenes: list[dict] | None) -> list[str]:
    """Return the titles of scenes tagged sceneTier=core, in order.

    Reads the same sceneTier field emitted by the story-adaptation stage. Scenes
    without a resolvable core tier are skipped. Falls back to a positional label
    when a core scene has no title.
    """
    titles: list[str] = []
    for i, scene in enumerate(adapted_scenes or []):
        raw = scene.get("sceneTier") or scene.get("scene_tier")
        if raw not in _VALID_TIERS or raw != CORE_TIER:
            continue
        title = scene.get("sceneTitle") or scene.get("scene_title") or f"씬 {i + 1}"
        titles.append(title)
    return titles


def build_redirection_block(adapted_scenes: list[dict] | None = None) -> str:
    """Render the redirection rule block, with a per-scene CORE-intensity section.

    Always emits the base table (via `format_redirection_block`). When any scene
    in ``adapted_scenes`` is tagged sceneTier=core, appends a CORE-intensity
    section that (a) lists those scene titles and (b) gives higher-intensity
    substitute directions for the escalatable categories only
    (`sacrifice_death`, `large_scale_battle`). physical_contact_sexual and
    vfx_glow keep the base rule regardless of importance.

    The CORE variants stay strictly image-level (imagePrompt physical detail) —
    they never change clip counts (owned by story-adaptation) or camera/motion
    intensity (owned by DirectionAnalysis).

    When ``adapted_scenes`` is None/empty or contains no core scenes, this is
    identical to `format_redirection_block()`.
    """
    base = format_redirection_block()

    core_titles = _core_scene_titles(adapted_scenes)
    if not core_titles:
        return base

    core_rows = []
    for entry in REDIRECTION_MAPPING:
        if entry["category"] not in _CORE_ESCALATABLE_CATEGORIES:
            continue
        core_variant = entry.get("redirect_core_ko")
        if core_variant:
            core_rows.append(f"| {entry['label_ko']} | {core_variant} |")

    if not core_rows:
        return base

    titles_str = ", ".join(f'"{t}"' for t in core_titles)
    header = (
        "\n\n**[CORE 강도 상향 — 아래 핵심(core) 씬에 한함]**\n"
        f"다음 핵심 씬에서 희생/죽음 또는 대규모 전투 카테고리가 감지되면, 위 base 대체안 대신 "
        f"아래 CORE 대체안을 적용하십시오. 신체 접촉/성적 묘사와 VFX/빛 효과는 씬 중요도와 무관하게 "
        f"base 규칙을 그대로 적용합니다.\n"
        f"핵심 씬: {titles_str}\n"
    )
    table = "| 카테고리 | CORE 대체 연출 |\n| :--- | :--- |\n" + "\n".join(core_rows)
    return base + header + table


def detect_hard_categories(text: str) -> list[str]:
    """Deterministic, case-insensitive keyword detector for hard scene categories.

    Pure function with no I/O and no LLM calls — reusable by a future QA linter
    (issue #280). Returns the list of matched `category` slugs (empty if none).
    """
    if not text:
        return []

    haystack_lower = text.lower()
    matched: list[str] = []

    for entry in REDIRECTION_MAPPING:
        found = False
        for ko_keyword in entry["ko_keywords"]:
            if ko_keyword in text:
                found = True
                break
        if not found:
            for en_keyword in entry["en_keywords"]:
                if en_keyword.lower() in haystack_lower:
                    found = True
                    break
        if found:
            matched.append(entry["category"])

    return matched
