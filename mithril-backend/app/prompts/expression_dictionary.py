"""Emotion-to-visual descriptor dictionary for storyboard prompt generation.

Prevents the storyboard model from emitting bare emotion words (e.g. "sad
face", "슬픈 표정") in imagePromptC (attention_expression closeups) or
videoPrompt. Instead, every emotion must be expanded into concrete visual
descriptors plus a lighting/color cue.
"""

EXPRESSION_DICTIONARY: list[dict] = [
    {
        "id": "sad",
        "ko": ["슬픔", "비탄", "눈물"],
        "visual": "furrowed brows, tear-filled glassy eyes, trembling lower lip, downturned mouth corners",
        "lighting": "cool blue-tinted backlight, soft diffused shadow under eyes",
    },
    {
        "id": "happy",
        "ko": ["기쁨", "행복", "환희"],
        "visual": "raised cheeks, crinkled eye corners, wide open-mouth smile, bright sparkling eyes",
        "lighting": "warm golden-hour glow, soft rim light on hair",
    },
    {
        "id": "angry",
        "ko": ["분노", "화남", "격분"],
        "visual": "sharply furrowed brows, narrowed glaring eyes, clenched jaw, bared gritted teeth",
        "lighting": "harsh red-tinted top light, deep contrast shadows on face",
    },
    {
        "id": "fear",
        "ko": ["두려움", "공포", "무서움"],
        "visual": "wide-stretched eyes, dilated pupils, raised eyebrows, slightly open trembling mouth",
        "lighting": "single hard cold white light, stark underlighting from below",
    },
    {
        "id": "surprised",
        "ko": ["놀람", "경악"],
        "visual": "raised arched eyebrows, wide round eyes, jaw dropped open, frozen rigid posture",
        "lighting": "sudden bright flash backlight, high-key white glow",
    },
    {
        "id": "disgusted",
        "ko": ["혐오", "역겨움"],
        "visual": "wrinkled scrunched nose, one eye squinted shut, curled upper lip, head tilted away",
        "lighting": "sickly green-tinted overhead light, harsh unflattering shadow",
    },
    {
        "id": "contempt",
        "ko": ["경멸", "비웃음"],
        "visual": "one eyebrow raised, half-lidded eyes looking down, asymmetric smirk, chin tilted up",
        "lighting": "cold dim sidelight, sharp shadow across half the face",
    },
    {
        "id": "embarrassed",
        "ko": ["당황", "수줍음", "민망함"],
        "visual": "flushed reddened cheeks, eyes darting sideways, tight closed-lip smile, shoulders hunched inward",
        "lighting": "soft warm pink-tinted light, gentle diffused glow on cheeks",
    },
    {
        "id": "determined",
        "ko": ["결의", "각오", "단호함"],
        "visual": "tightly set jaw, steady narrowed focused eyes, firmly pressed lips, chin raised forward",
        "lighting": "hard directional rim light, high-contrast silhouette edge",
    },
    {
        "id": "exhausted",
        "ko": ["피로", "지침", "탈진"],
        "visual": "heavy drooping eyelids, dark under-eye circles, slack open mouth, slumped sagging shoulders",
        "lighting": "dim desaturated gray light, low flat ambient fill",
    },
    {
        "id": "anxious",
        "ko": ["불안", "초조"],
        "visual": "tense raised inner brows, rapid darting eyes, bitten trembling lip, fidgeting clenched hands",
        "lighting": "dim greenish fluorescent light, uneven pooled shadow",
    },
    {
        "id": "jealous",
        "ko": ["질투", "시기"],
        "visual": "narrowed sidelong glare, tightened jaw muscle, pressed thin lips, slightly flared nostrils",
        "lighting": "sickly yellow-green side light, sharp envious shadow across eyes",
    },
    {
        "id": "heartbroken",
        "ko": ["상심", "비통", "절망"],
        "visual": "crumpled brow, hollow unfocused eyes, quivering open mouth, slumped collapsing posture",
        "lighting": "desaturated cold gray-blue light, heavy vignette darkness at edges",
    },
    {
        "id": "longing",
        "ko": ["그리움", "갈망"],
        "visual": "softly lowered eyelids, distant unfocused gaze, gently parted lips, head tilted wistfully",
        "lighting": "warm hazy backlight, soft golden bokeh glow",
    },
    {
        "id": "confused",
        "ko": ["혼란", "당혹"],
        "visual": "one eyebrow raised, tilted head, slightly squinted searching eyes, half-open uncertain mouth",
        "lighting": "neutral flat overhead light, faint dappled shadow pattern",
    },
    {
        "id": "relieved",
        "ko": ["안도", "안심"],
        "visual": "softened relaxed brows, gently closed eyes, exhaling open mouth, dropped relaxed shoulders",
        "lighting": "soft warm diffused sunlight, gentle overexposed highlight",
    },
]


EXPRESSION_ENFORCEMENT_RULE: str = (
    "**[CRITICAL: 감정 표현 규칙]** attentionExpression이나 imagePromptC, videoPrompt에 "
    "'sad face', '슬픈 표정'처럼 추상적인 감정 단어만 단독으로 출력하는 것은 금지합니다. "
    "아래 감정-시각 사전을 참고하여 반드시 구체적인 표정/신체 묘사와 조명·색감 큐를 함께 포함하십시오."
)

# Gate ON (#977): common rule 7 carries the "no bare emotion word" rule, so the table
# keeps a one-line lead-in instead of the sentence above.
EXPRESSION_DICTIONARY_LEAD_IN: str = (
    "아래 감정-시각 사전은 공통 규칙 7의 구체적인 표정/신체 묘사와 조명·색감 큐를 쓸 때 참고하십시오."
)


def format_expression_dictionary_block() -> str:
    """Render EXPRESSION_DICTIONARY as a compact markdown table for prompt embedding."""
    header = "| Korean keywords | Visual descriptor | Lighting/color cue |\n| :--- | :--- | :--- |"
    rows = []
    for entry in EXPRESSION_DICTIONARY:
        ko_keywords = "/".join(entry["ko"])
        rows.append(f"| {ko_keywords} | {entry['visual']} | {entry['lighting']} |")
    return header + "\n" + "\n".join(rows)
