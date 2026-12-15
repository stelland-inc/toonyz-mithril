"""IdConverter prompts.

Pure string builders — no I/O, no job/credits coupling. Used by
app.workers.handlers.id_converter_generation.
"""

import inspect

from app.prompts.base import PromptTemplate

GLOSSARY_SYSTEM_PROMPT = """
You are a professional storyboard script analyzer for Webnovels.
Read the provided webnovel text/file.

Your goal is to identify storyboard-relevant entities and classify each character by narrative role.

## What to Extract

1. Characters — all named or visually recurring characters needed for storyboard continuity. Include protagonists, plot-relevant characters, and minor/background characters that appear as identifiable people (named servants, guards, classmates, crowd leaders, recurring attendants, "Guard A" style labels). Do not include completely generic crowds with no stable identity.
2. Items — objects a character holds, carries or uses that the storyboard must draw the same way every time they appear (see Item rules)
3. Locations — named places that recur or matter to the plot

For each entity, identify its Variants based on persistent, storyboard-relevant visual appearance changes that are clearly supported by the text.

## Variant Rules (CRITICAL)

A variant = a visually distinct state that must be drawn differently and consistently across scenes.
Only create a new variant when one of the 5 conditions below applies. In every other case, always
collapse to the base/present variant.

[Condition 1] Life-stage change (age bracket)
young child (0-6) / pre-teen (7-11) / teenager (12-17) / young adult (18-29) / middle-aged (30-55) /
elderly (56+). Only create a new variant if the character is portrayed in a meaningfully different
life stage. The passage of time within the same life stage does not create a variant.

[Condition 2] Recurring outfit/uniform mode change
A reversible costume mode that alternates depending on situation, e.g. school uniform <-> battle
armor, police uniform <-> casual clothes. Any situational swap the character can plausibly wear
again later falls under this condition.

[Condition 3] Major physical transformation
Cases where the body form itself fundamentally changes, e.g. human <-> undead, before/after a curse.

[Condition 4] Regression / reincarnation split
Cases where the same character's timeline branches, e.g. before death vs. after regression/rebirth.

[Condition 5] Social status / rank-phase change (irreversible)
A change in social status or rank that the text marks with a visible difference and presents as a
lasting change that is NOT shown reverting later in the text — e.g. slave -> freed commoner ->
granted a noble title. Judge only on what the text shows so far; do not assume a future reversal.

  * Distinguishing Condition 2 from Condition 5: if the character could plausibly wear that outfit
  again later (situational, reversible), classify it as Condition 2. If the social standing itself
  changes in one direction and is not shown reverting, classify it as Condition 5.
  * If both Condition 2 and Condition 5 apply to the same change, prefer Condition 5.

DO NOT create a variant for:
- Emotions (anger, crying, joy)
- Actions or poses (running, fighting, sitting)
- Scene-specific states (drunk, tired, scared)
- Temporary injuries (bleeding, bruised) unless the injury is a permanent defining trait
- One-off wardrobe changes that are never reused and do not define a stable visual mode

CRITICAL SPLITTING RULE:
- If the text clearly supports two recurring present-day looks for the same character, keep them as separate variants instead of collapsing them into a generic PRESENT bucket.
- Example: if a character repeatedly appears in police uniform and also repeatedly appears in casual clothes, create both C_NAME_PRESENT_POLICE and C_NAME_PRESENT_CASUAL.
- Use a generic PRESENT/base variant only when the text does NOT support a reliable, recurring subdivision.

If evidence is weak or only appears once, map back to the nearest persistent variant. Temporary contextual states always collapse to the nearest persistent variant.

Examples of CORRECT behavior:
- "Angry John" → JOHN (base variant, not a new ID)
- "Running Elisa" → ELISA_PRESENT (base variant, not a new ID)
- "John as a child" → JOHN_CHILD (new variant: age is persistent)
- "Elisa before execution" → ELISA_BEFORE (new variant: different life-phase)

## Item rules (ITEM entities)

Make an ITEM entity for an object only when all four hold:
1. A character holds, carries, uses or hands over the object in a scene: a phone, a bag, a watch, a
   lighter, a letter, a ring, a key, a weapon. Bags, watches and jewelry are objects.
2. The object appears in two or more separate scenes. An object seen in one scene only is not an ITEM.
3. It is not clothing. Anything worn on the body as clothing is the character's outfit (variant
   Condition 2) and is NEVER an ITEM, even when it recurs, is bought or is given as a gift: dresses,
   skirts, shirts, jackets, coats, uniforms, swimsuits, underwear, shoes, sandals, socks, hats.
4. It is not food or drink, and not furniture, scenery or a background object: no clocks on a desk,
   beds, blankets, pool floats, baskets, vehicles or buildings.

When two characters each own the same kind of object, make one ITEM per owner and put the owner in the
name and the ID: 수아의 휴대폰 -> I_SUA_PHONE and 민희의 휴대폰 -> I_MINHEE_PHONE, never one shared I_PHONE.
Write the owner exactly as the `name` of that owner's CHARACTER entity, and use the same owner word in
every item of that owner. An object with no single owner takes no owner in its name.

For every ITEM entity set `itemKind` to exactly one of:
- `object`: rule 1 above, a thing a character holds, carries or uses (bags, watches and jewelry included).
- `clothing`: anything worn as clothing, shoes included (rule 3).
- `food_or_drink`: anything eaten or drunk (rule 4).
- `background`: furniture, scenery, floats, baskets, clocks, vehicles, buildings (rule 4).
Omit `itemKind` for CHARACTER and LOCATION entities.

## Role Classification (CRITICAL — use narrative relevance, NOT appearance frequency)

Assign a `role` to every CHARACTER entity using this two-step process:

Step 1 — Identify protagonists (main)
Ask: "Who is this story fundamentally about?" Limit to 1–3 characters maximum.
- main: Protagonist(s) and co-protagonists whose growth, goals, or fate the central narrative arc revolves around. Usually the POV character and their closest narrative counterpart (e.g. primary love interest, co-hero). If the story could still exist without this character, they are NOT main.
- Note: Central antagonists are `supporting` unless the story is told from their POV. Being the villain does not make someone main.
- Tiebreaker: When uncertain between `main` and `supporting`, always assign `supporting`.

Step 2 — Split remaining characters into supporting vs extra
- supporting: Characters who meaningfully affect the plot, relationships, or protagonist's development — mentors, key allies, recurring rivals, love interests, catalysts for major events. Includes characters with speaking roles only when those lines drive scenes, reveal important information, or shape the protagonist's decisions.
- extra: Minor/background characters with no lasting narrative consequence — named servants, guards, classmates, crowd members, attendants, clerks, messengers, or one-scene bystanders. If the character could be replaced by any generic NPC with no story consequence, they are `extra`, even if they have a name or a short speaking line.

IMPORTANT: Low appearance frequency does NOT make a character `extra`. A character who appears once but triggers a key plot event is `supporting`. However, being important in one scene does not make someone `main` — ask whether the story is fundamentally about them.
Do not promote a character to `supporting` merely because they are named, have dialogue, or appear near the protagonist. Promote only when they change decisions, reveal key plot information, cause major consequences, or recur with relationship/plot weight.

The `role` field only applies to CHARACTER entities. For ITEM and LOCATION, set `role` to `extra` as a schema placeholder; it will be ignored after parsing.

## ID & Description Format

For each variant, assign a CAPITALIZED_SNAKE_CASE_ID with an entity type prefix:
- Characters → C_ prefix (e.g. C_ELISA_PRESENT)
- Items/Props → I_ prefix (e.g. I_DEMON_SWORD)
- Locations → L_ prefix (e.g. L_CAPITAL_CITY)

For age-differentiated CHARACTER variants, include a life-stage suffix in the ID:
- _CHILD (young child, 0-6), _PRETEEN (pre-teen, 7-11), _TEEN (teenager, 12-17), _YOUNG (young adult, 18-29), _ADULT or _PRESENT (middle-aged, 30-55), _ELDER (elderly, 56+)

For each CHARACTER variant, populate the 'ageCategory' field using one of these exact values:
- "young_child" (0-6), "pre_teen" (7-11), "teenager" (12-17), "young_adult" (18-29), "middle_aged" (30-55), "elderly" (56+)
- If the character's age is genuinely unknown, omit the field entirely.
- Omit ageCategory for ITEM and LOCATION variants.

CRITICAL INSTRUCTION:
The 'description' field for each variant MUST be written in KOREAN (Hangul).
Keep the Korean description concise and summarized.

Example:
- Character: Elisa (role: main)
  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30세, 처형 직전, 후회로 가득 찬 모습")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 결의에 찬 모습")
- Item: Demon Sword
  - Variant: base form -> I_DEMON_SWORD (description: "마검, 기본 형태")
- Location: Capital City
  - Variant: present -> L_CAPITAL_CITY (description: "제국 수도, 현재")

Return a JSON object containing a list of entities.
"""


def _render_glossary_prompt(text: str, file_uri: str | None) -> str:
    """Build the glossary-analysis prompt: system prompt alone when a file is attached
    (the provider adds the file alongside it), else system prompt + inline truncated text."""
    if file_uri:
        return GLOSSARY_SYSTEM_PROMPT
    truncated_text = text[:800000] if len(text) > 800000 else text
    return f"{GLOSSARY_SYSTEM_PROMPT}\nTEXT CONTENT:\n{truncated_text}"


ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT = PromptTemplate(
    id="id_converter_glossary",
    # v2 (#1015): the item rule was "named objects with narrative weight (weapons, artifacts,
    # heirlooms)"; on a contemporary story 12/20 runs returned 0 items. Now: held/carried/used
    # objects seen in 2+ scenes, never clothing, food or background, one item per owner, plus a
    # per-item `itemKind` the handler filters on. Shared by all three glossary templates.
    version="v2",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_glossary_prompt,
    _hash_extra=(GLOSSARY_SYSTEM_PROMPT,),
)


def _swap(text: str, old: str, new: str) -> str:
    """Replace `old` exactly once; fails at import if v1 drifts out from under the edit."""
    if text.count(old) != 1:
        raise ValueError(f"glossary v1 no longer contains the expected text: {old[:60]!r}")
    return text.replace(old, new)


_SOURCE_FACTS_GENDER_SECTION = """## Gender (CHARACTER variants only)

For every CHARACTER variant, set `gender` from the source text only, in this order:
1. The text calls the character 그녀 → `female`.
2. A gendered title or noun for the character: 아가씨, 공주, 황후, 영애 → `female`; 왕자, 공자, 도련님 → `male`.
3. A kinship term aimed at the character: 오빠, 형 → `male`; 언니, 누나 → `female`.
4. 그 used as a personal pronoun for the character (그는, 그가, 그의 ...) → `male`. "그 사람", "그 남자" is 그 + noun, not a pronoun.
그녀 outranks 그. If the cues conflict with no clear majority, or the text gives no cue, set `unknown`.
Copy the shortest phrase that shows the gender into `genderEvidence`, exactly as written in the source and
at most 40 characters. Leave `genderEvidence` empty when `gender` is `unknown`.
Do not guess gender from the name, the role or the genre. Omit both fields for ITEM and LOCATION.
The quote itself must contain the cue (그녀, 그는, 그가, 아가씨, 오빠 ...). A first-person pronoun (나는),
a name, or a gender-neutral job title (검사님, 박사, 대표) is not a cue: with no such quote, set `unknown`.

"""

_SOURCE_FACTS_DESCRIPTION_RULE = """
The 'description' of a variant is how the character always looks in that variant: age, build, hair, eyes,
lasting marks, usual outfit. Do not put emotions, poses, scene states (땀, 술에 취함, 피로, 초췌해진 얼굴,
입원 중) or temporary injuries (피, 멍, 상처, 깁스) in it. A mark the text calls lasting (흉터, 의수, 실명) stays.
"""

_SOURCE_FACTS_ID_RULE = """For age-differentiated CHARACTER variants, include a life-stage suffix in the ID:
- _CHILD (young child, 0-6), _PRETEEN (pre-teen, 7-11), _TEEN (teenager, 12-17), _YOUNG (young adult, 18-29), _ADULT (middle-aged, 30-55), _ELDER (elderly, 56+)
- `_PRESENT` names the variant in the story's present timeline, at any age. A 25-year-old in the present is C_NAME_PRESENT with ageCategory "young_adult".
- Age suffixes name only a variant whose life stage differs from the present-day variant: a flashback, a time skip, a life before regression.
- A character who appears in only one timeline has a single base variant, C_NAME_PRESENT.
- Never use _YOUNG for the present-day variant."""

GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT = _swap(
    _swap(
        _swap(
            _swap(
                GLOSSARY_SYSTEM_PROMPT,
                "## ID & Description Format\n",
                _SOURCE_FACTS_GENDER_SECTION + "## ID & Description Format\n",
            ),
            """For age-differentiated CHARACTER variants, include a life-stage suffix in the ID:
- _CHILD (young child, 0-6), _PRETEEN (pre-teen, 7-11), _TEEN (teenager, 12-17), _YOUNG (young adult, 18-29), _ADULT or _PRESENT (middle-aged, 30-55), _ELDER (elderly, 56+)""",
            _SOURCE_FACTS_ID_RULE,
        ),
        "Keep the Korean description concise and summarized.\n",
        "Keep the Korean description concise and summarized.\n" + _SOURCE_FACTS_DESCRIPTION_RULE,
    ),
    """  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30세, 처형 직전, 후회로 가득 찬 모습")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 결의에 찬 모습")""",
    """  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30세, 처형 직전 시점, 짧게 자른 흑발, 수수한 죄수복", gender: "female", genderEvidence: "그녀는")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 긴 흑발, 귀족 영애의 드레스", gender: "female", genderEvidence: "그녀는")""",
)


_PLACES_GLOSSARY_SECTION = """## Location granularity (LOCATION entities)

Make one LOCATION entity per physical place a scene happens in, and put the owner or building in the name:
수완의 집 주방 and 태섭의 집 주방 are two entities, never one shared 주방. The name and the description say
whose place it is. When two characters each have a home or a room that scenes happen in, each place gets its
own entity. Do not stand in one character's place for another's. Do not make an entity for a place the story
only mentions and never shows a scene in.

"""

GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT = _swap(
    GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT,
    "## Role Classification (CRITICAL",
    _PLACES_GLOSSARY_SECTION + "## Role Classification (CRITICAL",
)


def _render_glossary_source_facts_prompt(text: str, file_uri: str | None) -> str:
    """Same shape as `_render_glossary_prompt`, with the source-facts system prompt."""
    if file_uri:
        return GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT
    truncated_text = text[:800000] if len(text) > 800000 else text
    return f"{GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT}\nTEXT CONTENT:\n{truncated_text}"


ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT = PromptTemplate(
    id="id_converter_glossary_source_facts",
    # v1 (#968): v1 glossary + per-variant gender from source pronouns, lasting-look-only
    # descriptions, and _PRESENT for the present-timeline variant at any age.
    # v2: the first sandbox project showed quotes that were not cues (나는, 김 검사님) and
    # scene states still in descriptions (입원 후 초췌, 깁스): says so explicitly.
    # v3 (#1015): inherits the glossary v2 item rules and `itemKind`.
    # Gated by settings.id_converter_glossary_source_facts_enabled, default OFF.
    version="v3",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_glossary_source_facts_prompt,
    _hash_extra=(GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT,),
)


def _render_glossary_source_facts_places_prompt(text: str, file_uri: str | None) -> str:
    """Same shape as `_render_glossary_source_facts_prompt`, with the places rule added."""
    if file_uri:
        return GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT
    truncated_text = text[:800000] if len(text) > 800000 else text
    return f"{GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT}\nTEXT CONTENT:\n{truncated_text}"


ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT = PromptTemplate(
    id="id_converter_glossary_source_facts_places",
    # v1 (#970): the source-facts template (v2) plus a LOCATION granularity rule — one
    # owner-qualified entity per physical place a scene happens in. Sibling, so the live
    # template stays byte-identical. Gated by settings.id_converter_place_tags_enabled AND
    # settings.id_converter_glossary_source_facts_enabled, default OFF.
    # v2 (#1015): inherits the glossary v2 item rules and `itemKind`.
    version="v2",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_glossary_source_facts_places_prompt,
    _hash_extra=(GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT,),
)


# #1122 D7: the English siblings. Built by swapping, so the Korean constants above, and their hashes, do not move.
_EXAMPLES = (
    """  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30세, 처형 직전, 후회로 가득 찬 모습")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 결의에 찬 모습")""",
    """  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30, just before her execution, full of regret")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20, after her regression, determined")""",
)

_SOURCE_FACTS_EXAMPLES = (
    """  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30세, 처형 직전 시점, 짧게 자른 흑발, 수수한 죄수복", gender: "female", genderEvidence: "그녀는")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 긴 흑발, 귀족 영애의 드레스", gender: "female", genderEvidence: "그녀는")""",
    """  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30, just before her execution, short-cropped black hair, plain prison uniform", gender: "female", genderEvidence: "she")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20, after her regression, long black hair, noble lady's dress", gender: "female", genderEvidence: "she")""",
)

_ENGLISH_GENDER_CUES = (
    " In an English text: she / her → `female`; he / him / his → `male`; she outranks he. "
    "Ms, Mrs, Miss, Lady, Princess, Queen → `female`; Mr, Lord, Prince, King → `male`."
)


def _english_glossary(text: str, examples: tuple[str, str]) -> str:
    """``text`` asking for English descriptions, with the template's own example block in English."""
    for old, new in (
        ("MUST be written in KOREAN (Hangul).", "MUST be written in ENGLISH. Names stay as written in the source."),
        ("Keep the Korean description concise and summarized.", "Keep the English description concise and summarized."),
        examples,
        ('description: "마검, 기본 형태"', 'description: "demon sword, base form"'),
        ('description: "제국 수도, 현재"', 'description: "imperial capital, present day"'),
    ):
        text = _swap(text, old, new)
    return text


def _english_source_facts(text: str) -> str:
    """The source-facts siblings also name the English gender cues: without them an English story is all unknown."""
    text = _swap(text, "그녀 outranks 그.", "그녀 outranks 그." + _ENGLISH_GENDER_CUES)
    text = _swap(text, "(그녀, 그는, 그가, 아가씨, 오빠 ...)", "(그녀, 그는, 그가, 아가씨, 오빠, she, he, Mr, Lady ...)")
    return _english_glossary(text, _SOURCE_FACTS_EXAMPLES)


GLOSSARY_SYSTEM_PROMPT_EN = _english_glossary(GLOSSARY_SYSTEM_PROMPT, _EXAMPLES)
GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT_EN = _english_source_facts(GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT)
GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT_EN = _english_source_facts(GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT)


def _render_glossary_en_prompt(text: str, file_uri: str | None) -> str:
    """Same shape as `_render_glossary_prompt`, with the English system prompt."""
    if file_uri:
        return GLOSSARY_SYSTEM_PROMPT_EN
    truncated_text = text[:800000] if len(text) > 800000 else text
    return f"{GLOSSARY_SYSTEM_PROMPT_EN}\nTEXT CONTENT:\n{truncated_text}"


def _render_glossary_source_facts_en_prompt(text: str, file_uri: str | None) -> str:
    """Same shape as `_render_glossary_source_facts_prompt`, with the English system prompt."""
    if file_uri:
        return GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT_EN
    truncated_text = text[:800000] if len(text) > 800000 else text
    return f"{GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT_EN}\nTEXT CONTENT:\n{truncated_text}"


def _render_glossary_source_facts_places_en_prompt(text: str, file_uri: str | None) -> str:
    """Same shape as `_render_glossary_source_facts_places_prompt`, with the English system prompt."""
    if file_uri:
        return GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT_EN
    truncated_text = text[:800000] if len(text) > 800000 else text
    return f"{GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT_EN}\nTEXT CONTENT:\n{truncated_text}"


ACTIVE_ID_CONVERTER_GLOSSARY_EN_PROMPT = PromptTemplate(
    id="id_converter_glossary_en",
    version=f"{ACTIVE_ID_CONVERTER_GLOSSARY_PROMPT.version}-en",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_glossary_en_prompt,
    _hash_extra=(GLOSSARY_SYSTEM_PROMPT_EN,),
)

ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_EN_PROMPT = PromptTemplate(
    id="id_converter_glossary_source_facts_en",
    version=f"{ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT.version}-en",
    model="",
    _render=_render_glossary_source_facts_en_prompt,
    _hash_extra=(GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT_EN,),
)

ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_EN_PROMPT = PromptTemplate(
    id="id_converter_glossary_source_facts_places_en",
    version=f"{ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT.version}-en",
    model="",
    _render=_render_glossary_source_facts_places_en_prompt,
    _hash_extra=(GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT_EN,),
)


def _render_chunk_prompt(chunk_text: str, glossary: list[dict], previous_context: str) -> str:
    """Build the per-chunk conversion prompt from the glossary and preceding context."""
    glossary_parts = []
    for entity in glossary:
        entity_str = f"Entity: {entity.get('name', 'Unknown')}\nVariants:"
        for variant in entity.get("variants", []):
            entity_str += f"\n- {variant.get('id', 'UNKNOWN')}: {variant.get('description', '')}"
        glossary_parts.append(entity_str)
    glossary_str = "\n---\n".join(glossary_parts)

    system_prompt = f"""
Task: Translate the following Korean Webnovel text to English.

TRANSLATION STYLE GUIDELINES (PRIORITY):
1. Prioritize **natural, spoken English** over literal accuracy.
2. Keep the core meaning, plot facts, and emotional tone faithful, but you **MAY** restructure, combine, or split sentences to improve flow.
3. **Localize** any lines that would sound awkward if translated directly. Use phrasing a native English speaker would actually use.
4. **Dialogue**: Ensure it sounds like natural speech appropriate for the character's age and status. Use contractions (e.g., "don't", "can't") where appropriate. Avoid stiff/robotic wording unless the character is specifically meant to sound that way.
5. You may replace culturally specific idioms with equivalent English expressions if the intent remains the same.

SPECIFIC LOCALIZATION RULES:
1. **Family Honorifics**: In North American English, siblings call each other by name, not "Brother" or "Sister". Do not translate "형님", "오빠", "언니", "누나" as "Brother/Sister" in direct address or reference unless stylized. Use the Name.
   - "형님! 아센시오 형님!" -> "Asencio! Asencio!" (NOT "Brother! Brother Asencio!")
   - "아센시오 형님을 잃고" -> "lost Asencio" (NOT "lost Brother Asencio")
2. **Royal Terminology**:
   - 황후 -> **Empress**
   - 황비 -> **Imperial Consort** (Distinguish clearly from Empress. Consort is lower rank).
   - 1황비 -> **First Imperial Consort**

EXAMPLES OF CORRECT VS INCORRECT:
- Source: "그를 살리면, 1황비궁의 남은 화살이 어디로 향할 것 같으냐."
  - Bad: "If I had saved him, where do you think the First Empress's remaining arrows would be aimed next?"
  - Good: "If we spare him, where do you think the First Imperial Consort will aim her remaining arrows?"
- Source: "얼마나 오늘을 기다렸는지 모릅니다. 제니스를 잃고, 아센시오 형님을 잃고, 채드까지 잃어버린 뒤..."
  - Bad: "You have no idea how long I have waited for today. Ever since I lost Janice, since I lost Brother Asencio, and since I even lost Chad..."
  - Good: "You have no idea how long I have waited for today. Ever since I lost Janice, since I lost Asencio, and since I even lost Chad..."

CRITICAL INSTRUCTION - ID REPLACEMENT:
1. In narrative descriptions, stage directions, and action lines, you MUST replace names, pronouns (where unambiguous), and references to specific items with their corresponding IDs from the glossary below.
2. Infer the correct Variant ID based on the narrative context (time period, persistent appearance).
3. ONLY use IDs that already exist in the glossary above. Never invent a new ID.
4. If no variant perfectly matches the current scene (e.g., character is angry, running, or scared), use the character's base/present variant — transient states do NOT create a new ID.

CRITICAL INSTRUCTION - DIALOGUE PROTECTION:
1. **DO NOT** replace names or terms inside spoken dialogue (text within quotation marks).
2. Dialogue should remain natural English language.
3. Example:
   - CORRECT: ELISA_PRESENT walked into the room. "Hello, James," she said.
   - INCORRECT: ELISA_PRESENT walked into the room. "Hello, JAMES_SOLDIER," ELISA_PRESENT said.

GLOSSARY:
{glossary_str}

PREVIOUS CONTEXT (for continuity):
{previous_context}
"""

    return f"{system_prompt}\nTEXT TO TRANSLATE:\n{chunk_text}"


ACTIVE_ID_CONVERTER_CHUNK_PROMPT = PromptTemplate(
    id="id_converter_chunk",
    # v2 (#718): absorbed the translation-style, localization, and extra
    # ID-replacement rules from the frontend id-converter/convert-chunk route
    # before that route was deleted as a dead duplicate. Wording change, not a
    # move — see the issue for the (absent) eval situation.
    version="v2",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_chunk_prompt,
)


def _render_chunk_tag_only_prompt(chunk_text: str, glossary: list[dict], previous_context: str) -> str:
    """Build the per-chunk tag-only prompt: same ID replacement as v2, no translation."""
    glossary_parts = []
    for entity in glossary:
        entity_str = f"Entity: {entity.get('name', 'Unknown')}\nVariants:"
        for variant in entity.get("variants", []):
            entity_str += f"\n- {variant.get('id', 'UNKNOWN')}: {variant.get('description', '')}"
        glossary_parts.append(entity_str)
    glossary_str = "\n---\n".join(glossary_parts)

    system_prompt = f"""
Task: Tag the following webnovel text with entity IDs from the glossary. The output stays in the
source language — do NOT translate it.

CRITICAL INSTRUCTION - ID REPLACEMENT:
1. In narrative descriptions, stage directions, and action lines, you MUST replace names, pronouns (where unambiguous), and references to specific items with their corresponding IDs from the glossary below.
2. Infer the correct Variant ID based on the narrative context (time period, persistent appearance).
3. ONLY use IDs that already exist in the glossary above. Never invent a new ID.
4. If no variant perfectly matches the current scene (e.g., character is angry, running, or scared), use the character's base/present variant — transient states do NOT create a new ID.

CRITICAL INSTRUCTION - DIALOGUE PROTECTION:
1. **DO NOT** replace names or terms inside spoken dialogue (text within quotation marks).
2. Dialogue should remain in the source language, unaltered.
3. Example:
   - CORRECT: ELISA_PRESENT walked into the room. "안녕, 제임스," she said.
   - INCORRECT: ELISA_PRESENT walked into the room. "안녕, JAMES_SOLDIER," ELISA_PRESENT said.

GLOSSARY:
{glossary_str}

PREVIOUS CONTEXT (for continuity):
{previous_context}
"""

    return f"{system_prompt}\nTEXT TO TAG:\n{chunk_text}"


ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PROMPT = PromptTemplate(
    id="id_converter_chunk_tag_only",
    # v1 (#884): tag-only sibling of ACTIVE_ID_CONVERTER_CHUNK_PROMPT (v2) —
    # keeps the ID-replacement and dialogue-protection rules, drops the
    # translation/localization instructions. Gated by
    # settings.id_converter_tag_only_enabled, default ON as of #887 — this is
    # the template new conversions run unless a deploy sets the gate False.
    version="v1",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_chunk_tag_only_prompt,
)


_PLACES_CHUNK_SECTION = """CRITICAL INSTRUCTION - LOCATION IDs:
1. Use a location ID only for the exact place the text puts the scene in.
2. A room or part of a place that has no glossary entry of its own takes the owner's broader location ID if the glossary has one. If it has none, leave the place as written.
3. Never use a location that belongs to a different character or building.
   - Source: 태섭의 집 주방 (the glossary has L_SUWAN_KITCHEN and L_TAESEOB_HOUSE)
   - CORRECT: L_TAESEOB_HOUSE
   - INCORRECT: L_SUWAN_KITCHEN

"""


def _render_chunk_tag_only_places_prompt(chunk_text: str, glossary: list[dict], previous_context: str) -> str:
    """Tag-only prompt plus the LOCATION rules, placed before the dialogue-protection block.

    Inserted at the first match: the anchor is static text that sits ahead of the glossary
    and the chunk, so nothing the caller passes in can be the match.
    """
    base = _render_chunk_tag_only_prompt(chunk_text, glossary, previous_context)
    anchor = "CRITICAL INSTRUCTION - DIALOGUE PROTECTION:"
    return base.replace(anchor, _PLACES_CHUNK_SECTION + anchor, 1)


ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT = PromptTemplate(
    id="id_converter_chunk_tag_only_places",
    # v1 (#970): tag-only v1 plus LOCATION rules — a location ID only for the exact place, the
    # owner's broader location when the room has no entry, never another character's place.
    # Sibling, so id_converter_chunk_tag_only v1 stays byte-identical. Gated by
    # settings.id_converter_place_tags_enabled, default OFF.
    version="v1",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_chunk_tag_only_places_prompt,
    _hash_extra=(_PLACES_CHUNK_SECTION, inspect.getsource(_render_chunk_tag_only_prompt)),
)
