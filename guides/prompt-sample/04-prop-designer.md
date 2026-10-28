# Text-to-video prompts filled with `unnie_01-05.txt` — Stage 7: PropDesigner

Real prompt builders, real novel text (65,113 chars, eps 1–5). `⟦name ▸ value⟧` = variable and the value filled in.
Long text is cut with `[… N more chars …]`; the real call sends all of it.
**Stand-ins:** stage outputs that are LLM-generated upstream (glossary, tagged text, stage-4 clips, storyboard prompts, direction output) were written by hand from scene 1 (the grinder/kitchen scene) to show the shape. Tagging was a simple find/replace, not an LLM run.

## Stage 7 — PropDesigner

### 7a. Detect objects

```text
[오브젝트 감지 및 디자인 시트 마스터 프롬프트]
장르/시대 배경: ⟦genre ▸ Modern romance⟧

다음 애니메이션 콘티 데이터를 분석하여, 아래 제공된 'Target Object IDs' 리스트에 있는 모든 오브젝트에 대한 상세 정보를 생성해줘.

**[필수 지시사항]**
1. **Target Object IDs 리스트에 포함된 모든 ID를 무조건 결과에 포함하십시오.**
2. **출력 필드 'name'은 반드시 해당 ID와 토씨 하나 틀리지 않고 동일해야 합니다.**
3. **문장 발췌 규칙:** 'contextPrompts'의 'text' 필드에는 해당 ID가 포함된 문장을 **원본 텍스트 그대로 토씨 하나 틀리지 않게(verbatim)** 발췌하십시오. 대문자로 표기된 ID와 문장 부호를 절대로 재해석하거나 요약하지 마십시오.
4. **참조 이미지 파일명:** 콘티 데이터의 각 클립에 'refFileName' 필드가 있으면, 해당 클립의 contextPrompts에 'refFileName'을 그대로 포함하십시오.
5. **묘사 스타일:** 'description' (영문 시각적 묘사)은 핵심 키워드와 구(phrase) 중심의 짧은 리스트 스타일로 작성하십시오.
6. **디자인 시트 형식:** "anime 2d style white background. 2d anime white product sheet of [OBJECT NAME] in Modern romance setting, [VISUAL DESCRIPTION], front view, side view, top view, high quality, character design sheet style, shading detail, no text"

결과는 반드시 JSON 배열 형태여야 합니다.

**Target Object IDs:** ⟦targetIds ▸ I_GRINDER, I_BLACK_CAR⟧

**콘티 데이터:**
⟦allClips ▸ [
  {
    "scene_index": 0,
    "clip_index": 0,
    "imagePromptB": "Eye-level Medium Shot (47°) C_HANGYEOUL_PRESENT shakes I_GRINDER in L_NEWLYWED_HOME, C_HANYEOREUM_PRESENT leaning on the island.",
    "story": "그라인더 코드가 빠져 있다"
  }
]⟧
  
```

### 7b. Detect characters

```text
[캐릭터 감지 및 디자인 시트 마스터 프롬프트]
장르/시대 배경: ⟦genre ▸ Modern romance⟧

다음 애니메이션 콘티 데이터를 분석하여, 아래 제공된 'Target Character IDs' 리스트에 있는 모든 캐릭터에 대한 상세 정보를 생성해줘.

**[캐릭터 ID 설명 참조 - 반드시 준수]**
아래는 스토리보드 생성 단계에서 확정된 캐릭터 ID별 설명입니다. 'role' 필드를 결정할 때 반드시 이 설명을 기반으로 하십시오. AI가 임의로 관계를 추측하지 마십시오.
- **C_HANGYEOUL_PRESENT**: ⟦characterDescriptions[C_HANGYEOUL_PRESENT] ▸ 여름의 언니. 긴 생머리, 소심하고 내성적.⟧
- **C_HANYEOREUM_PRESENT**: ⟦characterDescriptions[C_HANYEOREUM_PRESENT] ▸ 검사인 동생. 어깨 길이 머리, 편한 복장.⟧

**[필수 지시사항]**
1. **Target Character IDs 리스트에 포함된 모든 ID를 무조건 결과에 포함하십시오.**
2. **출력 필드 'name'은 반드시 해당 ID와 동일해야 합니다.**
3. **문장 발췌 규칙:** 'contextPrompts'의 'text' 필드에는 해당 ID가 포함된 문장을 **원본 텍스트 그대로 토씨 하나 틀리지 않게(verbatim)** 발췌하십시오.
4. **참조 이미지 파일명:** 콘티 데이터의 각 클립에 'refFileName' 필드가 있으면, 해당 클립의 contextPrompts에 'refFileName'을 그대로 포함하십시오.
5. **묘사 스타일:** 'description' (영문 시각적 묘사)은 핵심 키워드와 구(phrase) 중심의 짧은 리스트 스타일로 작성하십시오.
6. **캐릭터 디자인 시트 형식 (중요):**
   "2d anime white background character sheet, [VISUAL DESCRIPTION] of [CHARACTER NAME] in Modern romance setting, 1 full body close up, 1 full body back view, 1 face close up 3/4 view, hand close up (for hand design), high quality, character design sheet style, shading detail, no text"
7. **외형 묘사 규칙 (영구적인 외형만):** 'description', 'characterSheetPrompt', 'variantVisuals'에는 그 캐릭터가 늘 그렇게 보이는 모습(나이, 체형, 머리, 눈, 지속되는 흔적, 평소 복장)만 쓰십시오. 감정, 자세, 장면 속 일시적 상태(땀, 눈물, 술에 취함, 피로), 일시적 부상(피, 멍, 상처)은 쓰지 마십시오. 원문이 지속되는 특징으로 서술한 흔적(흉터, 의수, 실명)은 그대로 둡니다.

**[Easy Mode 데이터 추출 - 필수]**
나중에 'Easy Mode' 템플릿을 생성하기 위해 다음 정보를 추출하십시오. **원문(클립 스토리/이미지 프롬프트/캐릭터 설명)에 명시된 경우 그대로 추출하고, 명시되지 않은 경우 위의 '주인공 기준 속성'과 반대로 정의하십시오 (단, gender는 제외 - 아래 gender 규칙을 따르십시오).**
- **role**: 주인공과의 관계. **위에 제공된 '캐릭터 ID 설명 참조'가 있다면 반드시 해당 설명에서 관계를 추출하십시오.** 예를 들어 설명에 "Protagonist's son"이 있으면 role은 "Son"이어야 합니다. 설명이 없는 경우에만 콘티에서 추론하십시오. 영어로 작성.
- **age**: 추정 나이 (숫자 문자열로, 예: "25", "30").
- **gender**: 성별. 위 '원문 확정 사실'에 있으면 그대로 사용하십시오 (Male 또는 Female). 없으면 빈 문자열("")로 두고 추측하지 마십시오.
- **hairColor**: 머리 색상 (1-2 영단어, 예: "Silver", "Dark brown"). 미정의 시 주인공과 반대 색계열.
- **hairStyle**: 머리 스타일 (1-3 영단어, 예: "Long straight", "Short spiky"). 미정의 시 주인공과 반대 스타일.
- **eyeColor**: 눈 색상 (1-2 영단어). 미정의 시 주인공과 반대 색계열.
- **dominantOutfitColor**: 복장의 대표 색상 (1-2 영단어, 예: "Navy blue", "Crimson red"). 미정의 시 주인공과 반대 색계열.
- **expression**: 이 캐릭터의 대표 표정 (1-3 영단어, 예: "Gentle smile", "Cold stare", "Fierce glare"). 미정의 시 주인공과 반대 표정.
- **personality**: 성격 묘사 (최대 4단어 영어, 예: "Smart and calm", "Brave and loyal"). 미정의 시 주인공과 반대 성격.

**[변형(Variant) 캐릭터 감지]**
- **isVariant**: 이 캐릭터가 **이 감지 목록(Target Character IDs) 안에 실제로 존재하는 다른 캐릭터**의 변형인지 여부를 판단하십시오 (과거/미래 자신, 흑화, 변신 상태 등). **그 기준(base) 캐릭터가 이 목록에 없다면 isVariant는 반드시 false입니다.** 현재/본모습/기본 상태의 캐릭터는 그 자체가 기준(base)이며, 다른 시간대 버전이 존재한다는 이유만으로 변형으로 판단하지 마십시오. Boolean 값.
- **variantDetails**: 변형이라면 어떤 버전인가? (예: "Future version", "Dark mode", "Transformed state"). 일반이면 null.
- **variantVisuals**: 변형에 따른 외모 변경점 묘사 (영어, 예: "Longer hair, darker outfit, scar on face"). 일반이면 null.

결과는 반드시 JSON 배열 형태여야 합니다.

**Target Character IDs:** ⟦targetIds ▸ C_HANGYEOUL_PRESENT, C_HANYEOREUM_PRESENT⟧

**콘티 데이터:**
[
  {
    "scene_index": 0,
    "clip_index": 0,
    "imagePromptB": "Eye-level Medium Shot (47°) C_HANGYEOUL_PRESENT shakes I_GRINDER in L_NEWLYWED_HOME, C_HANYEOREUM_PRESENT leaning on the island.",
    "story": "그라인더 코드가 빠져 있다"
  }
]
  
```

### 7c. Object sheet

```text
anime 2d style white background. ⟦styleKeyword ▸ 2d anime⟧ white product sheet of ⟦prop.name ▸ I_GRINDER⟧ in ⟦genre ▸ Modern romance⟧ setting, ⟦prop.description ▸ unplugged black electric coffee grinder, steel hopper, loose cord⟧, front view, side view, top view, high quality, character design sheet style, shading detail, no text. Style: 2d anime. No vfx or visual effects, no dust particles
```

### 7d. Character identity sheet

```text
The first image is the page to draw on: one clean, unbroken neutral mid-grey page. Everything you draw sits directly on it, and it stays unbroken mid-grey behind every panel. 2d anime character reference panels for "⟦name ▸ C_HANGYEOUL_PRESENT⟧", drawn on one continuous unbroken mid-grey page. Every panel floats directly on that shared mid-grey page, separated from its neighbours by empty grey space alone. Light every panel with soft directional light, no hard shadows and no blown highlights. No studio, no equipment, no visible walls. No rim light. Face shape, hairstyle, hair color, eye color, and outfit come only from the character description below. Any other image is a generic pose and proportion guide — use it for posing and framing only, and do not copy its face, clothing, or colors. Style reference images inform art style only: line weight, coloring method, shading, and color palette. Never take the face shape, hairstyle, eye color, outfit, or body proportions of any character shown in them. Drawing the character from a style reference is a failure. Row one, a turnaround of the same character in one consistent outfit and proportions, each framed from the neck down with the head cropped out and both hands empty: front, left side, right side, back, and a solid black silhouette. The left-side view faces left and the right-side view faces right, facing opposite directions. Row two, five face close-ups: neutral, smile, surprise, angry, sad. Row three, five face close-ups showing mouth shapes A, E, I, O, U. Row four, four full-body motion poses with both hands empty — walking, running, sitting, jumping — followed by the same standing pose full body under three lighting conditions: daylight, backlit, night, identical pose, on the same mid-grey page as every other panel, with only the light on the character changing. Label every panel in English only. In the top-right corner, print the words DO NOT CHANGE followed by: ⟦lockedAttrs ▸ default: hair color, eye color, and core costume design (ornaments, patterns, signature colors)⟧. Keep hair, eye color, facial features, outfit, and proportions identical across every panel. ⟦description ▸ Female, late 20s, chest-length straight black hair, round gentle eyes, beige cardigan.⟧ ⟦genre ▸ Modern romance⟧.
```

### 7e. Display name

```text
Give a short display name for this item/prop, based on its description below.

Rules:
- Respond with ONLY the name. No quotes, no punctuation around it, no explanation.
- 10 characters or fewer (count characters, not words — this includes Korean/Japanese/Chinese text, where 10 characters is enough for a short phrase).
- Write the name in Korean.
- Prefer a proper-noun-style name over a generic label when the description implies one (e.g. a person's name, or an evocative item name), but a short descriptive label is fine if no name is implied.

Description:
⟦description ▸ unplugged black electric coffee grinder, steel hopper, loose cord⟧
```
