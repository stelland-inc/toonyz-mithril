import type { PromptTemplate } from './types';

// ---------------------------------------------------------------------------
// manga/suggest-palette
// ---------------------------------------------------------------------------

export interface MangaSuggestPaletteVars {
  artDirection?: string;
}

export const mangaSuggestPaletteV1: PromptTemplate<MangaSuggestPaletteVars> = {
  id: 'manga-suggest-palette-v1',
  version: '1.0.0',
  model: 'gemini-3.1-pro-preview',
  render: ({ artDirection }) => `You are a colorist for a manga adaptation. Assign a distinct, coherent color palette to each character below.
For each character output these identity roles first: Hair, Skin, Eyes.
Then add ONE role per distinct visible garment/part, and NAME THE ROLE AFTER THE GARMENT — e.g. Robe, Cape, Sash, Collar, Hat, Armor, Gloves, Belt.
Rules:
- Do NOT use generic role names like "Outfit" or "Accent". Each clothing role must name a specific garment, so its color binds to one region and stays consistent across panels/angles.
- Split multi-part outfits: a blue robe with a red shoulder cape is TWO roles — Robe=blue, Cape=red — not one "Outfit".
- Ground each garment role in what the reference crop and description actually show; if the description names a garment (e.g. "red cape/mantle"), use that garment as a role.
- Infer plausible hues from the grayscale shading visible in each reference crop (darker values → darker hair/clothing)
- No two characters should share the same Hair color
- The overall cast palette should feel harmonious (genre-appropriate)
${artDirection ? `- Art direction hint: ${artDirection}` : ""}
- All hex values must be valid #RRGGBB format
Respond with JSON only.`,
};

// ---------------------------------------------------------------------------
// manga/analyze-storyboard
// ---------------------------------------------------------------------------

export interface MangaAnalyzeStoryboardVars {
  windowLabels: string[];
  cropLabels: Set<string>;
  isNsfw: boolean;
  isTrueFirst: boolean;
}

export const mangaAnalyzeStoryboardV1: PromptTemplate<MangaAnalyzeStoryboardVars> = {
  id: 'manga-analyze-storyboard-v1',
  version: '1.0.0',
  model: 'gemini-3.1-pro-preview',
  render: ({ windowLabels, cropLabels, isNsfw, isTrueFirst }) => {
    const nsfwSection = isNsfw ? `
4. **NSFW & Video Prompt**:
   - First, determine if a panel is NSFW. If it is, include the indicator "**NSFW" in the output.
   - For NSFW panels, generate a recommended video prompt and a recommended Video Model based on the following conditions:
     Condition 1: If the panel is more of a still shot, no dynamic movement or action is detected (e.g., even if nude, just lying in bed, surprised face, no action started yet), print video prompt:
     still shot, light breathing, don't add any effects that did not exist, body stays still
     Additionally, print recommended Video Model: Grok
     Condition 2: If the panel contains action, loud sound effects and repetitive strong motion is detected, print video prompt:
     still shot, sex scene, woman is repeatedly sexually penetrated by man, fast moving, breasts fast movement, man is penetrating fast, keep angle same, nude body no clothing, don't move hand
     Additionally, print recommended Video Model: Wan 2.2
     Condition 3: If a panel is an abstract visualization of movement of a substance, interpret the anticipated motion based on the visual and the sfx analyzed, then generate a video prompt describing the motion.
     Additionally, print recommended Video Model: Wan 2.2
   - The phrases "still shot, light breathing, don't add any effects that did not exist, body stays still" (for Condition 1) and "still shot, sex scene", "fast moving", "keep angle same, nude body no clothing, don't move hand" (for Condition 2) are fixed templates. Do NOT include brackets [] in the output. The other parts of the prompt should be adjusted depending on the action detected in the scene.
   - For panels that are not NSFW, skip the video prompt entirely.` : '';

    const nsfwOutputFormat = isNsfw ? `
**NSFW (if applicable)
Video Prompt: [Generated Video Prompt] (if NSFW)
Video Model: [Recommended Video Model] (if NSFW)` : '';

    const firstPanelInstruction = isTrueFirst
      ? `The FIRST panel has no predecessor, so its transitionFromPrev MUST be "new-setup" (and its impliedMovement should default to "static" unless the panel itself clearly implies motion).`
      : `The FIRST panel listed here continues from an earlier panel of the same page (its predecessor exists in reading order but is not repeated in this batch), so compute its transitionFromPrev and impliedMovement normally relative to that prior context — do NOT force "new-setup" just because it is first in this list.`;

    return `Analyze this manga/comic page.
  There are numbered green boxes drawn on the full page image representing the target panels.
  You are also given cropped images for the panels. Use the cropped panel images as the primary source for OCR/text extraction, and use the full page only for context.

**TASK**: Write a raw text script for EACH highlighted panel.

**REQUIREMENTS**:
1. **NO Names/IDs**: Describe characters by visual traits (e.g., "Man with scar", "Blonde girl"). Do NOT use "CHARACTER_ID".
2. **Visuals & Camera**:
   - Specify Camera Shot (e.g., Close Up, Wide Shot, Low Angle).
   - Describe the action/scene.
   - **Peak Emotion**: If a character is in a peak volatile emotion, specify **WHICH** emotion explicitly (e.g., "Peak WRATH emotion", "Peak SORROW emotion", "Peak TERROR emotion").
   - **Structured cameraComposition**: In ADDITION to the prose VISUAL line above (keep that unchanged), return a separate structured "cameraComposition" object per panel using ONLY these constrained values:
     - shotSize: one of ECU, CU, MCU, MS, MLS, WS, EWS.
     - angle: one of low, eye-level, high, birds-eye, worms-eye, dutch.
     - framing: a short free-text note, e.g. "rule-of-thirds, high headroom".
     - subjectPlacement: an array of one or more of left, center, right, foreground, background.
     - confidence: a number 0..1. Manga is stylized: shot size and angle are usually reliable to infer, but framing and subject placement are more of a stylistic hint — set confidence lower when you are uncertain.
     - impliedMovement: one of static, push-in, pull-out, pan-left, pan-right, tilt-up, tilt-down, handheld, whip-pan, crane.
     - transitionFromPrev: one of new-setup, match-cut, continuous, reverse, jump-cut.
   - **Sequence-aware fields (impliedMovement, transitionFromPrev)**: These are computed RELATIVE TO THE PREVIOUS PANEL in reading order (the panels are given to you ordered). ${firstPanelInstruction} Reason from concrete cross-panel cues:
     - Subject/scene gets larger between panels → push-in; gets smaller → pull-out (scale delta ⇒ dolly).
     - Subject shifts horizontally across frames → pan-left / pan-right; vertical angle change → tilt-up / tilt-down.
     - Same subject continues with a clean shot-size jump (subject continuity) → match-cut; smooth ongoing action in the same setup → continuous.
     - Camera flips to the opposite side of the same conversation/scene → reverse.
     - No clear geometric relation, or a different scene/location/time → new-setup; a jarring same-subject cut → jump-cut.
3. **Dialogue & Text - OCR First, No Rewriting**:
   - Extract dialogue, narration, captions, and SFX from the original image text as literally as possible.
   - DO NOT paraphrase, summarize, reinterpret, translate, complete, clean up, or invent missing words.
   - Preserve the original wording from the source image. If text is cut off or unreadable, keep the readable portion only and use [UNREADABLE] for unreadable parts.
   - Do NOT merge separate dialogue lines into a cleaner sentence unless the exact text in the panel visibly continues across bubbles and can be copied verbatim in sequence.
   - Narration/caption text must also be copied verbatim from the source, not rewritten into a new narration.
   - If a panel has no dialogue or narration, leave those lines blank rather than inventing text.
   - **Narration**: Use "NARRATION: [Exact text from the panel]".
   - **Speech**: Use "DIALOGUE: [Visual Subject]: [Exact text from the panel]".${nsfwSection}
4. **Coverage Rules**:
   - Return exactly one result for every requested panel label.
   - Do not omit any label.
   - Do not duplicate any label.
   - The required labels are: ${windowLabels.join(', ')}.
   - Cropped panel images are provided for these labels: ${windowLabels.map((label) => `${label}${cropLabels.has(label) ? '' : ' (no crop provided)'}`).join(', ')}.

**Output Format**:
VISUAL: [Camera Shot] [Description + Peak Emotion if applicable]
DIALOGUE: [Visual Subject]: [Exact text from the panel]
NARRATION: [Exact text from the panel]
SFX: [Sound Effects]${nsfwOutputFormat}

Return a JSON object with a "panels" array where each panel has:
- label: the panel number (matching the green box)
- script: the full formatted script text
- cameraComposition: the structured camera object described above (shotSize, angle, framing, subjectPlacement, confidence, impliedMovement, transitionFromPrev)

Analyze all ${windowLabels.length} panels listed above.`;
  },
};

// ---------------------------------------------------------------------------
// manga/detect-character-bbox
// ---------------------------------------------------------------------------

export interface MangaDetectCharacterBboxVars {
  characterName: string;
  characterDescription?: string;
}

export const mangaDetectCharacterBboxV1: PromptTemplate<MangaDetectCharacterBboxVars> = {
  id: 'manga-detect-character-bbox-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ characterName, characterDescription }) => {
    const descriptor = characterDescription?.trim() ? ` (${characterDescription.trim()})` : "";
    return `Find "${characterName}"${descriptor} in this image. Return found=true and a tight box_2d [ymin,xmin,ymax,xmax] 0-1000 around the character figure. If not found, return found=false and box_2d=[0,0,1000,1000].`;
  },
};

// ---------------------------------------------------------------------------
// manga/extract-characters
// ---------------------------------------------------------------------------

export interface MangaExtractCharactersRosterMember {
  id: string;
  name: string;
  description: string;
  reference_panel_id: string;
}

export interface MangaExtractCharactersPanel {
  panel_id: string;
  script_text: string;
}

export interface MangaExtractCharactersVars {
  rosterSoFar: MangaExtractCharactersRosterMember[];
  panels: MangaExtractCharactersPanel[];
}

export const mangaExtractCharactersV1: PromptTemplate<MangaExtractCharactersVars> = {
  id: 'manga-extract-characters-v1',
  version: '1.0.0',
  model: 'gemini-3.1-pro-preview',
  render: ({ rosterSoFar, panels }) => {
    const rosterJson = JSON.stringify(rosterSoFar, null, 2);
    const panelSummaries = panels
      .map((p) => `panel_id=${p.panel_id}\nscript:\n${p.script_text}`)
      .join("\n\n---\n\n");

    return `You are building a stable character roster for a manga chapter.

## Current Roster (${rosterSoFar.length} members)
${rosterSoFar.length === 0 ? "(empty — this is the first window)" : rosterJson}

## Your Task
Analyze the ${panels.length} panels in this window. For each panel:
1. Match characters to existing roster members using visual traits and [Visual Subject] tags in the script.
2. Only add a NEW roster entry when a genuinely new **recurring** character appears (not a one-off background figure).
3. Suppress extras and crowd members (they may appear once and never recur — omit them or set recurring=false logic).
4. Set reference_panel_id to the panel where the character is best visible (large, clear, isolated).
5. Keep IDs stable — never rename or re-ID an existing member.
6. New IDs must follow the pattern CHAR_NNN (e.g., CHAR_001, CHAR_002, continuing from the highest existing ID).
7. Every input panel_id must appear in panel_assignments exactly once.

## Panel Scripts
${panelSummaries}

Return the complete updated roster plus one assignment entry per panel.`;
  },
};

// ---------------------------------------------------------------------------
// manga/generate-storyboard
// ---------------------------------------------------------------------------

const _mangaExpressionGuidanceKo = `
**[CRITICAL: 감정 표현 변환 규칙 — imagePrompt/videoPrompt 전용]**
- \`imagePrompt\`나 \`videoPrompt\`에서 캐릭터의 표정/감정을 묘사할 때, **감정을 나타내는 단어 하나만 단독으로 사용하는 것은 절대 금지**입니다 (예: "sad face", "angry expression", "슬픔", "화남" 등을 그대로 쓰는 것).
- 대신 아래 표를 참고하여 **눈/눈썹 묘사 + 입/턱 묘사를 포함한 구체적인 표정 디스크립터 3~5개(쉼표로 구분)**와 **조명/색감 큐 1개**로 항상 변환하여 작성하세요.
- 표에 없는 감정이라도 동일한 원칙(구체적 얼굴/신체 묘사 + 조명/색감 큐)을 적용하세요.

| 감정 | 시각적 디스크립터 (눈/눈썹 + 입/턱) | 조명/색감 큐 |
|---|---|---|
| 슬픔 (sad) | downturned brows, glassy welling eyes, trembling lower lip, corners of mouth pulled down | cool dim backlight, desaturated blue tones |
| 기쁨 (happy) | crinkled upturned eyes, raised cheeks, wide open-mouthed smile, relaxed brows | warm bright key light, golden highlights |
| 분노 (angry) | sharply lowered furrowed brows, narrowed glaring eyes, clenched jaw, bared teeth | hard red-tinted rim light, high contrast shadows |
| 두려움 (fear) | wide-stretched eyes with visible whites, raised inner brows, slightly open trembling mouth, pulled-back chin | flickering cold blue-white light, harsh shadows |
| 놀람 (surprised) | raised arched brows, wide round eyes, dropped open jaw, frozen rigid posture | sudden flash of bright white light |
| 혐오 (disgusted) | scrunched narrowed eyes, wrinkled nose bridge, curled upper lip, pulled-back head | sickly green-tinted ambient light |
| 경멸 (contempt) | one brow raised, half-lidded sidelong glance, smirking asymmetrical mouth corner | cold sidelight, sharp single-source shadow |
| 당황/수줍음 (embarrassed) | darting averted eyes, raised inner brows, pressed-together lips, flushed cheeks | warm pink-tinted soft light |
| 결의 (determined) | steady narrowed focused eyes, low straight brows, firmly set tight-lined mouth, squared jaw | strong directional key light, deep contrast |
| 피로 (exhausted) | heavy drooping eyelids, dark under-eye shadows, slightly slack open mouth, slumped neck | low flat gray-toned light |
| 불안 (anxious) | rapidly shifting eyes, raised pinched inner brows, bitten or pressed lower lip, tense shoulders | dim flickering cool light |
| 질투 (jealous) | narrowed side-glancing eyes, slightly lowered brow, tight pressed-thin lips, clenched fists | greenish-cold tinted shadow light |
| 상심/비통 (heartbroken) | tear-streaked wide eyes, deeply knitted brows, quivering open-mouthed gasp, collapsed shoulders | cold dim moonlight, heavy desaturation |
| 그리움 (longing) | softly unfocused distant gaze, gently raised inner brows, faint wistful parted lips | soft warm hazy backlight |
| 혼란 (confused) | asymmetrically raised brows, darting unfocused eyes, slightly agape tilted mouth, tilted head | uneven mixed-temperature lighting |
| 안도 (relieved) | softened relaxed eyes, released brow tension, gentle exhaled open mouth, dropped shoulders | warm gentle diffused light |
`;

export interface MangaGenerateStoryboardVars {
  totalPanels: number;
  requiredClipCount: number;
  storyCondition?: string;
  imageCondition?: string;
  imageGuide?: string;
  videoCondition?: string;
  videoGuide?: string;
  soundCondition?: string;
  sourceText?: string;
}

export const mangaGenerateStoryboardV1: PromptTemplate<MangaGenerateStoryboardVars> = {
  id: 'manga-generate-storyboard-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({
    totalPanels,
    requiredClipCount,
    storyCondition,
    imageCondition,
    imageGuide,
    videoCondition,
    videoGuide,
    soundCondition,
    sourceText,
  }) => `
다음 원본 텍스트와 제공된 망가 패널 이미지들을 기반으로 애니메이션 콘티를 제작해 주세요.

**[CRITICAL: 패널 변환 규칙 — 가장 중요한 규칙]**
제공된 **모든 ${totalPanels}개의 패널 각각에 대해 반드시 최소 하나의 클립을 생성해야 합니다.** 어떠한 패널도 건너뛰거나 생략해서는 안 됩니다. 런닝타임이나 시간 제한 없이, 총 클립 수는 패널 수 이상이어야 합니다. 클립 수를 임의로 줄이거나 패널을 통합하여 누락시키는 것은 절대 금지입니다.

**[CRITICAL: 정확한 총 클립 수 (절대 준수)]**
원본 텍스트 초반에 명시된 총 출력 클립/패널 수: **${requiredClipCount}개**
총 클립 수는 반드시 정확히 **${requiredClipCount}개**이어야 합니다. 하나도 더 만들거나 덜 만들어서는 절대 안 됩니다. 패널을 임의로 합치거나 건너뛰어서 클립 수를 줄이는 것은 금지입니다.

**[이미지 패널 활용 및 인물/사물 ID 규칙]**
1. 제공된 이미지들은 망가(만화) 패널들입니다. 총 ${totalPanels}개의 패널이 제공됩니다 (0-indexed로 referenceImageIndex 사용).
2. 각 이미지에서 캐릭터의 표정, 구도, 대사를 분석하세요.
3. **[반복 요소 및 캐릭터 ID 관리]**:
   - **모든 등장인물 식별**: 한 컷 이상 등장하는 모든 인물(엑스트라 포함)의 이름을 파악하여 고유 CHARACTER_ID를 부여하세요.
   - **의상 버전 관리**: 이벤트나 상황에 따라 캐릭터의 의상이 바뀌는 경우, 버전별로 구분된 ID를 부여하세요 (예: KANIA_BATTLE_ARMOR, KANIA_CASUAL, CHENA_NIGHTGOWN).
   - **ID 형식**: 반드시 모든 문자를 **대문자**로 작성하고, 공백 대신 **언더바(_)**를 사용하세요.
   - 이름이 명시된 경우 이름을 ID로 사용 (KANIA, CHENA).
   - 이름 없는 경우 특징을 요약하여 ID를 생성하세요 (예: VILLAGER_A, TOWN_GUARD_1).
   - 소유물 표현 시 따옴표/어포스트로피 절대 금지 (예: KANIA_SWORD).
   - 모든 필드(\`story\`, \`imagePrompt\` 등)에서 이 ID를 일관되게 사용하세요.
4. 분석된 내용을 콘티의 'dialogue', 'sfx', 'imagePrompt' 등에 적극적으로 반영하세요.

**[CRITICAL: 필드별 언어 및 내용 규칙]**
- **story**: 반드시 **한국어**로 작성하세요. 각 클립의 story 필드에는 반드시 다음 정보를 구체적으로 포함하세요: (1) 어떤 장소/상황인지, (2) 누가(CHARACTER_ID), (3) 무슨 행동이나 발화를 했는지. 예: "KANIA가 CHENA를 붙잡으며 멈추라고 외치는 장면", "HERO_A가 홀로 폐허에 서서 주위를 둘러보는 장면". 단순히 '대화', '이동', '표정' 같은 단일 키워드만으로 표현하는 것은 금지합니다.
- **imagePrompt**: 영어로 작성하되, **캐릭터의 의상(clothing)이나 색상(colors)은 절대 묘사하지 마세요.** (ID를 통해 캐릭터 시트에서 관리됨). 오직 구도, 동작, 인물 ID 위주로만 설명하세요.
- **backgroundId**: 반드시 **숫자-숫자[-숫자]** 형식을 유지하세요 (예: 1-1, 4-2).
  - 첫 번째 숫자는 **장소(Location)** 고유 번호입니다. **반드시 1부터 시작**하여 새로운 장소가 나올 때마다 1씩 증가시키세요. 같은 장소라면 항상 같은 첫 번째 숫자를 사용하세요.
  - 두 번째 숫자는 **구도/앵글(Angle)** 번호입니다.
  - **CRITICAL: 동일한 '장소-앵글' 조합이 두 번 이상 등장할 경우, 반드시 세 번째 숫자를 추가하여 각 클립을 고유하게 식별해야 합니다.**
    - 예: 4-2 (첫 번째 등장) -> 4-2-1 (두 번째 등장) -> 4-2-2 (세 번째 등장) 등.
    - **절대 ID가 중복되지 않도록 하세요.** 배경 이미지가 같더라도 샷이 다르면 ID 뒤에 고유 번호를 붙여야 합니다.

**[CRITICAL: 대사(Dialogue) 형식 규칙]**
- ElevenLabs 감정 반영을 위해: **[감정] 대사내용**
- 감정은 대괄호 [] 안에 한두 단어의 핵심 단어로 요약.
- 예시: [조심스럽게] "여기가 제 방인가요...?", [cautiously] "Is this my room...?"

**[CRITICAL: 클립 길이 규칙]**
- 모든 클립의 길이는 **절대로 4초를 넘을 수 없습니다.**
- 'accumulatedTime' 필드는 각 클립의 누적 시간을 MM:SS 형식으로 기록합니다 (총 시간 제한 없음).

${_mangaExpressionGuidanceKo}

각 필드 가이드라인:
- **story**: 규칙: ${storyCondition || '원본 텍스트의 내용을 충실히 반영하되, 애니메이션의 특성에 맞게 시각적 서사를 강화한다.'}. 반드시 누가 무슨 행동을 했는지, 어떠한 장면인지 구체적으로 서술하세요. (한국어 필수)
- **imagePrompt**: 규칙: ${imageCondition || '캐릭터의 외형적 특징을 고정한다. 샷의 앵글과 구도는 Background ID의 지침을 따른다.'}. 가이드: ${imageGuide || '없음'}. (의상/색상 묘사 금지)
- **videoPrompt**: 규칙: ${videoCondition || 'Seedance 2.0 image-to-video baseline. Do not re-describe everything already visible in the panel/reference image. Focus on preserving the image composition, colors, identity, and lighting while adding one concrete motion and exactly one primary camera instruction. Include one lighting detail, a specific style anchor, duration/aspect intent when relevant, and constraints such as "preserve composition, avoid jitter, avoid temporal flicker"; include "avoid bent limbs" for character panels and "avoid identity drift" for recurring characters. Avoid "cinematic" by itself, "epic", "amazing", and "lots of movement". Use pronouns or role descriptions instead of character names.'}. 가이드: ${videoGuide || '없음'}.
- **dialogue/sfx/bgm**: 규칙: ${soundCondition || '음향은 대사, 효과음, 배경음악으로 구분한다. 망가 패널의 텍스트가 있는 경우 이를 최우선으로 반영한다.'}.

${sourceText ? `원본 텍스트:\n---\n${sourceText}\n---` : '망가 패널 이미지를 기반으로 스토리를 구성하세요.'}
`,
};

// ---------------------------------------------------------------------------
// manga/split-start-end
// ---------------------------------------------------------------------------

export const mangaSplitStartEndV1: PromptTemplate = {
  id: 'manga-split-start-end-v1',
  version: '1.0.0',
  model: 'gemini-3-flash-preview',
  render: () => `
[마스터 프롬프트]
다음 애니메이션 콘티의 이미지 프롬프트를 Vidu 영상 AI용 Start Frame과 End Frame으로 분리 및 재구성해줘.

시간 흐름이 있는 장면을 감지해서 분리하고, 정적인 장면은 원래 프롬프트를 유지해.

**[핵심 분리 및 연결 규칙]**
1. 주어로 언급된 캐릭터 ID(대문자_언더바 형식)는 유지하되 외적 묘사(의상/색상)는 삭제.
2. Start와 End의 구도는 반드시 동일해야 함.
3. 캐릭터/아이템 ID 일관성 유지.
4. 동작이 있는 장면: Start는 동작 시작, End는 동작 완료 상태.
5. 정적인 장면: endPrompt는 null로 반환.

출력 형식: JSON 배열 (originalPrompt, startPrompt, endPrompt)
`,
};

// ---------------------------------------------------------------------------
// manga/name-speakers (#1209): who says each line of a comic page
// ---------------------------------------------------------------------------

export interface MangaNameSpeakersVars {
  language: string; // e.g. "Korean"
  characters: Array<{ id: string; name: string; description: string }>;
  readings: string[]; // the literal reading of each panel, in order
}

export const mangaNameSpeakersV1: PromptTemplate<MangaNameSpeakersVars> = {
  id: 'manga-name-speakers-v1',
  version: '1.0.0',
  model: 'gemini-3.1-pro-preview',
  render: ({ language, characters, readings }) => `You are given one comic page with numbered panels, a crop of each panel, the text already read from each panel, and the
list of known characters.

For every panel, return:
- \`action\`: one plain sentence saying what happens, in ${language}. Name characters as in the list. Do not mention the
  camera, the drawing, speech bubbles or sound effects. Leave it empty if nothing can be seen.
- \`lines\`: every piece of text in the panel, in reading order, each with
  - \`kind\`: \`speech\`, \`thought\`, \`narration\` or \`sfx\`
  - \`speakerId\`: for speech and thought, the ID from the list of the person speaking; empty if you are not sure
  - \`text\`: the words exactly as given in the text already read

Decide the speaker by the bubble's tail first, then by who is facing or answering whom. The speaker may be outside the
panel. Never guess: an empty speaker is better than a wrong one.
Do not correct, translate, join, shorten or leave out any words.
Return every panel once, with its number.

Also return \`characterNames\`: for every character in the list, its ID and its name written in ${language}. Use the
name the comic's own text calls them by; if the text never names them, translate the listed name.

## Characters
${characters.map((c) => `${c.id}: ${c.name} - ${c.description}`).join('\n') || '(none)'}

## Text already read
${readings.map((reading, i) => `Panel ${i + 1}:\n${reading}`).join('\n\n')}`,
};
