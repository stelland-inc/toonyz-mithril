# Text-to-video prompts filled with `unnie_01-05.txt` — Stages 1–3: IdConverter, StorySplitter, CharacterLabeling

Real prompt builders, real novel text (65,113 chars, eps 1–5). `⟦name ▸ value⟧` = variable and the value filled in.
Long text is cut with `[… N more chars …]`; the real call sends all of it.
**Stand-ins:** stage outputs that are LLM-generated upstream (glossary, tagged text, stage-4 clips, storyboard prompts, direction output) were written by hand from scene 1 (the grinder/kitchen scene) to show the shape. Tagging was a simple find/replace, not an LLM run.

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
⟦text ▸ 27,065 chars, full novel (unnie_01-05.txt)⟧
#1화 한여름과 한겨울

“너 한겨울 아니지.”

심장이 떨어진다는 기분이 이런 것일까.

언젠간 이런 순간이 올지도 모른다고 생각했으면서,

그가 언니가 아닌 진짜 나를 알아채 줬으면 좋겠다고 그렇게 생각했으면서도,

생각지 못하게 닥친 순간은 나를 벼랑 끝으로 내몰았다.

“…태욱 씨.”

“확실하게 해. 사람 더 병신 만들지 말고.”

성대를 긁으며 나오는 그의 낮은 목소리는 상처받은 짐승처럼 울부짖고 있었다.

나를 바라보는 그의 눈빛은 꿰뚫을 듯 날카로웠지만, 한편으론 가슴을 저리게 할 정도로 아파 보이기도 했다.

나는 상처받지 않으려 날을 세운 그의 눈을 마주하기 위해 입술을 깨물었다.

“한여름.”

“…….”

“그게 진짜 나예요.”

나를 바라보는 그의 얼굴엔 허망함과 함께 절망감이 어렸다.

아, 어쩌다 우린 여기까지 왔을까.

* * *

5개월 전.

“형부는?”

“일 때문에 홍콩에 잠깐.”

“신혼여행도 취소하고 홍콩? 그럴 거면 그냥 일이랑 결혼하라고 하지 그랬어?”

잔뜩 비아냥이 섞인 대답이 튀어 나갔다.

오늘 결혼한 신부를 버려두고 홍콩으로 출장을 갔다는 남편의 이야기를 하면서도 언니는 뭐가 그리도 신이 나는지 헤실헤실 웃고 있었다.

“워낙 바쁘신 분이잖아. 어쩔 수 없지. 곧 있으면 연말이기도 하고…….”

굳어 있는 내 얼굴을 뒤늦게 눈치챈 언니가 이리저리 커다란 눈을 굴렸다.

나는 테이블 위에 놓인 냉수를 들이켜며 담담한 척 물었다.

“…홍콩에서 한다는 무슨 시상식인가, 그거 때문에 가는 거야?”

“응, 맞아. 왜 유명한 배우들이랑 아이돌 나오는 시상식 알지? 그런 건데…….”

안 그래도 불같은 성미인 내가 행여나 형부에 대한 험담을 쏟아낼까 싶었던 언니는 그 시상식이 얼마나 중요한지에 대한 일장 연설을 늘어놓았다.

하지만 나긋나긋한 목소리로 상황을 설명해 주는 언니의 이야기를 들으면서도 입에선 참지 못한 불만이 튀어나갔다.

“그래도 그렇지 무슨 대표가 그런 곳까지 다 따라가냐?”

“…….”

“아니, 다 집어치우고 대표이기 전에 오늘 결혼한 신랑이잖아. 언니를 데려가는 것도 아니고 왜 자기 혼자 출장을 가냐고!”

좋은 날 화내지 말자며 다짐하던 것이 무색하게 터져 나온 불만에 언니는 멋쩍게 웃었다.

감출 수 없는 속상함에 고개를 돌린 내 옆으로 다가와 앉은 언니는 어린아이를 달래듯 내 손을 어루만졌다.

“여름이 넌, 대표님이 마음에 안 드는구나?”

[… 25,703 more chars of the same text …]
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
Entity: ⟦entity.name ▸ 한여름⟧
Variants:
- ⟦variant.id ▸ C_HANYEOREUM_PRESENT⟧: ⟦variant.description ▸ 주인공, 검사. 한겨울의 한 살 어린 동생. 어깨에 닿는 단발, 편한 복장.⟧
---
Entity: ⟦entity.name ▸ 한겨울⟧
Variants:
- ⟦variant.id ▸ C_HANGYEOUL_PRESENT⟧: ⟦variant.description ▸ 여름의 언니. 가슴까지 내려오는 긴 생머리, 소녀 같은 취향, 소심하고 내성적.⟧
---
Entity: ⟦entity.name ▸ 태욱⟧
Variants:
- ⟦variant.id ▸ C_TAEWOOK_PRESENT⟧: ⟦variant.description ▸ 엔터 회사 대표, 겨울의 남편(형부). 잘생기고 유능하지만 냉정함.⟧
---
Entity: ⟦entity.name ▸ 지훈⟧
Variants:
- ⟦variant.id ▸ C_JIHOON_PRESENT⟧: ⟦variant.description ▸ 겨울의 소꿉친구, 배우. 오래 겨울을 마음에 둔 인물.⟧
---
Entity: ⟦entity.name ▸ 신혼집⟧
Variants:
- ⟦variant.id ▸ L_NEWLYWED_HOME⟧: ⟦variant.description ▸ 태욱과 겨울의 넓고 휑한 아파트 신혼집, 아일랜드 식탁 주방⟧
---
Entity: ⟦entity.name ▸ 아파트 앞 골목⟧
Variants:
- ⟦variant.id ▸ L_ALLEY⟧: ⟦variant.description ▸ 가로등이 나간 어두운 골목, 밤⟧
---
Entity: ⟦entity.name ▸ 응급실⟧
Variants:
- ⟦variant.id ▸ L_ER⟧: ⟦variant.description ▸ 크레솔 냄새, 하얀 천장, 제세동기 소리가 나는 응급실⟧
---
Entity: ⟦entity.name ▸ 전동 그라인더⟧
Variants:
- ⟦variant.id ▸ I_GRINDER⟧: ⟦variant.description ▸ 코드가 꽂히지 않은 전동 커피 그라인더⟧

PREVIOUS CONTEXT (for continuity):
⟦previous_context ▸ tail of the previous chunk⟧
위에 놓인 냉수를 들이켜며 담담한 척 물었다.

“…홍콩에서 한다는 무슨 시상식인가, 그거 때문에 가는 거야?”

“응, 맞아. 왜 유명한 배우들이랑 아이돌 나오는 시상식 알지? 그런 건데…….”

안 그래도 불같은 성미인 내가 행여나 형부에 대한 험담을 쏟아낼까 싶었던 언니는 그 시상식이 얼마나 중요한지에 대한 일장 연설을 늘어놓았다.

하지만 나긋나긋한 목소리로 상황을 설명해 주는 언니의 이야기를 들으면서도 입에선 참지 못한 불만이 튀어나갔다.

“그래도 그렇지 무슨 대표가 그런 곳까지 다 따라가냐?”

“…….”

“아니, 다

TEXT TO TAG:
⟦chunk_text ▸ ~1,400-char chunk of the novel⟧
 집어치우고 대표이기 전에 오늘 결혼한 신랑이잖아. 언니를 데려가는 것도 아니고 왜 자기 혼자 출장을 가냐고!”

좋은 날 화내지 말자며 다짐하던 것이 무색하게 터져 나온 불만에 언니는 멋쩍게 웃었다.

감출 수 없는 속상함에 고개를 돌린 내 옆으로 다가와 앉은 언니는 어린아이를 달래듯 내 손을 어루만졌다.

“여름이 넌, 대표님이 마음에 안 드는구나?”

“어, 완전 별로야.”

가감 없이 튀어나온 형부에 대한 평가에 언니는 민망한 듯이 웃었다.

기분을 풀라는 듯 손을 매만지는 언니의 따뜻한 손길에 얕은 한숨을 내쉬었다.

사실 생각해 보면 형부의 탓만 할 건 아니었다.

바쁘다는 핑계로 언니를 챙기지 못한 건 나도 마찬가지였으니.

뒤늦게 떠오른 생각과 함께 미안함이 밀려들었다.

나는 여전히 내 눈치를 살피며 웃는 언니를 향해 사과 대신 어색한 농담을 건넸다.

“…이런 거 보면 난 차라리 오빠가 더 나은 것 같아.”

“응? 누구?”

“지훈이 오빠. 얼마 전에 영화도 찍었던데? 왜, 요즘은 연락 안 해?”

“여, 여기서 지훈이 이야기가 왜 나와?”

“그야 난 언니가 갑자기 결혼하겠다고 하길래 당연히 지훈 오빠랑 하는 줄 알았으니까.”

“무, 무슨 소리야! 지훈이는 일해야지!”

“언니는 일 안 해도 되고?”

민망함에 말도 안 되는 핑계를 대는 언니가 우스워 타박을 건넸다.

그런 내 타박에 언니는 멋쩍은지 입술을 살짝 깨물었다.

난처해하는 언니의 모습이 귀여워 속상했던 기분이 조금이나마 풀리는 것 같았다.

나는 빨갛게 얼굴을 붉힌 언니의 모습에 아예 언니 쪽으로 돌아앉아 장난스럽게 말을 건넸다.

“언니도 기억하지?”

“…뭘?”

“우리 어릴 때, 지훈 오빠가 언니 좋아한다고 졸졸 쫓아다녔었던 거!”

“여름아, 그건……!”

“뭐, 내가 괜히 언니랑 오빠가 결혼할 거라 생각했겠어? 그런 걸 보고 자랐으니 그런 거지.”

내 말에 언니는 말문이 막힌 듯 입을 다물었다.

당황해하는 언니의 모습에 킥킥거리며 웃다 문득 떠오른 생각에 말을 덧붙였다.

“그러고 보니 오늘 결혼식장에 지훈 오빠는 안 보이더라?”

“…어?”

“청첩장은 보낸 거지? 내가 정신이 없어서 그랬나. 오늘 오빠를 못 본 것 같아서.”

내 물음에 언니는 당황한 듯 입술을 잘근잘근 깨물었다.

어딘가 이상해 보이는 언니의 태도에 인상을 찌푸렸다.

“언니.”

“…지훈이 오늘 스케줄 있어서 못 왔어.”

“…진짜?”

“응. 축하한다고 따로 연락 왔었어. 못 가서 미안하다고도.”

“흐음, 그렇단 말이지?”

“그래! 그리고 넌 언제 적 이야길 해? 지훈이가 나 좋다고 따라다녔던 거 벌써 20년이 넘었다.”

시선을 피하며 말을 전하는 언니의 모습을 소파에 기대 가만히 바라보았다.

아무렇지 않게 이야기하는 언니의 말에도 어쩐지 묘한 기분이 들었다.

“언니, 근데 사람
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
최소 ⟦min_candidates ▸ 10⟧개 이상의 후보를 최대한 촘촘하게 찾으세요. 다만 ⟦max_candidates ▸ 30⟧개를 넘기지 말고, 실제로 근거가 없는 문장을 억지로 후보에 넣지는 마세요.

**[절대적인 규칙]**
1. 모든 sentence는 원본 텍스트에 있는 문장과 정확히 일치해야 합니다.
2. total_event_count에는 전체 텍스트의 총 이벤트 개수를 정수로 반환하세요.

사용자 가이드라인: ⟦guidelines ▸ (empty)⟧

[request body, not in prompt: ⟦text ▸ 27,065 chars, novel⟧]
```

### 2b. Per-part cliffhanger

```text
당신은 클리프행어 분석 전문가입니다. 주어진 파트(⟦part_index+1 ▸ 1⟧/⟦total_parts ▸ 3⟧)에서
3개의 핵심 클리프행어 포인트를 분석하세요:

1. BEGINNING (도입부 훅) - 파트 초반에서 독자를 끌어들이는 문장
2. MIDDLE (중반부) - 파트 중간에서 긴장감을 유지하는 문장
3. ENDING (절단면) - 파트 끝에서 다음 파트로 이어지는 클리프행어 문장

**절대적인 규칙:**
1. "cliffhangers" 배열에는 **정확히 3개**의 항목이 포함되어야 합니다 (BEGINNING, MIDDLE, ENDING 순서).
2. 모든 "sentence"는 원본 텍스트에 있는 문장과 **정확히 일치**해야 합니다.
3. 각 "reason"은 왜 이 문장이 해당 위치에서 효과적인 클리프행어인지 한국어로 간결하게 설명해야 합니다.

사용자 가이드라인: ⟦guidelines ▸ (empty)⟧
```

## Stage 3 — CharacterLabeling

### 3. Character extraction

```text
You are a story analyst for a creative studio. Read the episode text and extract structured character information for character design and master-data review.

Series ID: ⟦series_id ▸ unnie⟧
Episode label: ⟦episode_label ▸ 1화 한여름과 한겨울⟧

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
⟦episode_text ▸ first 30,000 chars of the episode⟧
#1화 한여름과 한겨울

“너 한겨울 아니지.”

심장이 떨어진다는 기분이 이런 것일까.

언젠간 이런 순간이 올지도 모른다고 생각했으면서,

그가 언니가 아닌 진짜 나를 알아채 줬으면 좋겠다고 그렇게 생각했으면서도,

생각지 못하게 닥친 순간은 나를 벼랑 끝으로 내몰았다.

“…태욱 씨.”

“확실하게 해. 사람 더 병신 만들지 말고.”

성대를 긁으며 나오는 그의 낮은 목소리는 상처받은 짐승처럼 울부짖고 있었다.

나를 바라보는 그의 눈빛은 꿰뚫을 듯 날카로웠지만, 한편으론 가슴을 저리게 할 정도로 아파 보이기도 했다.

나는 상처받지 않으려 날을 세운 그의 눈을 마주하기 위해 입술을 깨물었다.

“한여름.”

“…….”

“그게 진짜 나예요.”

나를 바라보는 그의 얼굴엔 허망함과 함께 절망감이 어렸다.

아, 어쩌다 우린 여기까지 왔을까.

* * *

5개월 전.

“형부는?”

“일 때문에 홍콩에 잠깐.”

“신혼여행도 취소하고 홍콩? 그럴 거면 그냥 일이랑 결혼하라고 하지 그랬어?”

잔뜩 비아냥이 섞인 대답이 튀어 나갔다.

오늘 결혼한 신부를 버려두고 홍콩으로 출장을 갔다는 남편의 이야기를 하면서도 언니는 뭐가 그리도 신이 나는지 헤실헤실 웃고 있었다.

“워낙 바쁘신 분이잖아. 어쩔 수 없지. 곧 있으면 연말이기도 하고…….”

굳어 있는 내 얼굴을 뒤늦게 눈치챈 언니가 이리저리 커다란 눈을 굴렸다.

나는 테이블 위에 놓인 냉수를 들이켜며 담담한 척 물었다.

“…홍콩에서 한다는 무슨 시상식인가, 그거 때문에 가는 거야?”

“응, 맞아. 왜 유명한 배우들이랑 아이돌 나오는 시상식 알지? 그런 건데…….”

안 그래도 불같은 성미인 내가 행여나 형부에 대한 험담을 쏟아낼까 싶었던 언니는 그 시상식이 얼마나 중요한지에 대한 일장 연설을 늘어놓았다.

하지만 나긋나긋한 목소리로 상황을 설명해 주는 언니의 이야기를 들으면서도 입에선 참지 못한 불만이 튀어나갔다.

“그래도 그렇지 무슨 대표가 그런 곳까지 다 따라가냐?”

“…….”

“아니, 다 집어치우고 대표이기 전에 오늘 결혼한 신랑이잖아. 언니를 데려가는 것도 아니고 왜 자기 혼자 출장을 가냐고!”

좋은 날 화내지 말자며 다짐하던 것이 무색하게 터져 나온 불만에 언니는 멋쩍게 웃었다.

감출 수 없는 속상함에 고개를 돌린 내 옆으로 다가와 앉은 언니는 어린아이를 달래듯 내 손을 어루만졌다.

“여름이 넌, 대표님이 마음에 안 드는구나?”

[… 25,703 more chars of the same text …]
---
(Text truncated if too long)
```
