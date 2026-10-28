# Text-to-video prompt templates — Stages 1–3: IdConverter, StorySplitter, CharacterLabeling

Every variable is written as `{name}`.
Loops (glossary entities, character descriptions, beats) show one iteration plus a `[… repeat …]` note.
Built from one filled sample run (2026-10-27), not generated from the builders — if a builder changes, check it against the code.
Literal braces that are part of the prompt itself stay as-is: JSON examples, and `seg_{episode}_{paragraph}` in stage 4 (an output format the model fills, not a variable).

## Stage 1 — IdConverter

### 1a. Glossary extraction

```text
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

TEXT CONTENT:
{text}
```

### 1b. Chunk tagging

```text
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
Entity: {entity.name}
Variants:
- {variant.id}: {variant.description}
[… repeat the Entity block for each entity, joined by "---"; one "- {variant.id}: {variant.description}" line per variant …]

PREVIOUS CONTEXT (for continuity):
{previous_context}

TEXT TO TAG:
{chunk_text}
```

## Stage 2 — StorySplitter

### 2a. Candidates

```text
당신은 텍스트 분석 전문가입니다. 주어진 원본 텍스트를 처음부터 끝까지 읽고,
클리프행어가 될 수 있는 모든 후보 지점을 찾아내세요.

**[클리프행어 후보 기준]**
다음 중 최소 하나에 해당해야 합니다: 반전, 위기/위험, 폭로/발견, 급격한 감정의 단절, 새로운 갈등의 시작.

**[이벤트 태깅]**
먼저 전체 텍스트를 독립적인 내러티브 이벤트 단위로 분할하고, 각 이벤트에 0부터 시작하는 event_id를 부여하세요. 하나의 이벤트는 여러 문장에 걸칠 수 있습니다.
이벤트는 텍스트 순서대로 연속적이어야 하며 서로 겹치지 않아야 합니다. 즉, 텍스트 앞에서 뒤로 갈수록 event_id는 절대 감소하지 않습니다.

**[각 후보에 대한 출력 필드]**
- sentence: 원본에서 **글자, 구두점, 띄어쓰기까지 정확히 그대로** 복사한 문장 (절대 변경 금지)
- intensity_score: 1~10 정수 (클리프행어 강도, 10 = 가장 강함)
- event_id: 이 문장이 속한 이벤트 번호

**[탐색 밀도]**
최소 {min_candidates}개 이상의 후보를 최대한 촘촘하게 찾으세요. 다만 {max_candidates}개를 넘기지 말고, 실제로 근거가 없는 문장을 억지로 후보에 넣지는 마세요.

**[절대적인 규칙]**
1. 모든 sentence는 원본 텍스트에 있는 문장과 정확히 일치해야 합니다.
2. total_event_count에는 전체 텍스트의 총 이벤트 개수를 정수로 반환하세요.

사용자 가이드라인: {guidelines}

[request body, not in prompt: {text}]
```

### 2b. Per-part cliffhanger

```text
당신은 클리프행어 분석 전문가입니다. 주어진 파트({part_index+1}/{total_parts})에서
3개의 핵심 클리프행어 포인트를 분석하세요:

1. BEGINNING (도입부 훅) - 파트 초반에서 독자를 끌어들이는 문장
2. MIDDLE (중반부) - 파트 중간에서 긴장감을 유지하는 문장
3. ENDING (절단면) - 파트 끝에서 다음 파트로 이어지는 클리프행어 문장

**절대적인 규칙:**
1. "cliffhangers" 배열에는 **정확히 3개**의 항목이 포함되어야 합니다 (BEGINNING, MIDDLE, ENDING 순서).
2. 모든 "sentence"는 원본 텍스트에 있는 문장과 **정확히 일치**해야 합니다.
3. 각 "reason"은 왜 이 문장이 해당 위치에서 효과적인 클리프행어인지 한국어로 간결하게 설명해야 합니다.

사용자 가이드라인: {guidelines}
```

## Stage 3 — CharacterLabeling

### 3. Character extraction

```text
You are a story analyst for a creative studio. Read the episode text and extract structured character information for character design and master-data review.

Series ID: {series_id}
Episode label: {episode_label}

For each character, extract:
- name: Character's name. If appearance/clothing changes, use "Name_Situation" format.
- role: one of "protagonist", "antagonist", "supporting", or "minor".
- isProtagonist: true only for the main hero/protagonist.
- age: age or age range if stated or clearly implied.
- gender: gender if stated or clearly implied.
- traits: visual features useful for character art, especially hair, eyes, scars, tattoos, or distinctive features.
- appearance: detailed physical description.
- clothing: attire description with colors, style, and era.
- personality: key traits in 4-5 words.
- backgroundStory: relevant history, occupation, or role in the episode.

Rules:
1. Identify every character who has at least one line of dialogue or is visually/story-relevant to the episode.
2. Do not invent unsupported details. Use empty strings for unknown fields.
3. If a character's appearance changes significantly, create separate entries using "Name_Situation" format.
4. A character's name or nickname is often a metaphor or epithet (e.g. a person called "the Crocodile" or "Fox" for being ruthless or cunning), not a literal species. Only describe non-human physical features (scales, fur, animal ears, a literal animal body, etc.) in `appearance`/`traits` when the text explicitly states the character IS that creature or has that literal trait — never infer it from the name/nickname alone. When in doubt, describe the character as human.
5. Output JSON only in the requested schema.

Episode Text:
---
{episode_text}
---
(Text truncated if too long)
```
