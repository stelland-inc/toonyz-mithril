"""IdConverter prompts.

Pure string builders — no I/O, no job/credits coupling. Used by
app.workers.handlers.id_converter_generation.
"""

from app.prompts.base import PromptTemplate

GLOSSARY_SYSTEM_PROMPT = """
You are a professional storyboard script analyzer for Webnovels.
Read the provided webnovel text/file.

Your goal is to identify storyboard-relevant entities and classify each character by narrative role.

## What to Extract

1. Characters — all named or visually recurring characters needed for storyboard continuity. Include protagonists, plot-relevant characters, and minor/background characters that appear as identifiable people (named servants, guards, classmates, crowd leaders, recurring attendants, "Guard A" style labels). Do not include completely generic crowds with no stable identity.
2. Recurrent/Symbolic Items — specific named objects with narrative weight (weapons, artifacts, heirlooms, e.g. 'Crystal Ball', 'Demon Sword')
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
    version="v1",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_glossary_prompt,
    _hash_extra=(GLOSSARY_SYSTEM_PROMPT,),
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
Task: Translate the following Korean Webnovel text to English in a high-quality, narrative "storyboard" style.

CRITICAL INSTRUCTION - ID REPLACEMENT:
1. In narrative descriptions, stage directions, and action lines, you MUST replace names, pronouns (where unambiguous), and references to specific items with their corresponding IDs from the glossary below.
2. Infer the correct Variant ID based on the narrative context (time, appearance, mood).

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
    version="v1",
    model="",  # model is chosen at runtime via settings.id_converter_llm_model
    _render=_render_chunk_prompt,
)
