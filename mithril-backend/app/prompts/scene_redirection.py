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
            "VFX/빛 효과(글로우, 오라, 에너지 방출 등)를 직접 묘사하지 마십시오. "
            "AI는 설득력 있는 빛 효과를 렌더링할 수 없습니다. "
            "대신, 그 효과가 오브젝트/캐릭터에 미치는 **물리적 변형**만 묘사하십시오: "
            "표면에 생기는 균열(hairline cracks spreading across the surface), "
            "형태 변형/왜곡(edges warping, shape deforming), "
            "재질 변화(surface material shifting, texture changing). "
            "예시: 'a glowing sword' → "
            "'a sword whose surface is fracturing with hairline cracks, edges warping.' "
            "VFX 용어(glow, aura, radiance, shimmer, energy)는 최종 프롬프트에 절대 남기지 마십시오."
        ),
    },
]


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
