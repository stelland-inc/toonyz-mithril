import type { PromptTemplate } from './types';

// ---------------------------------------------------------------------------
// generate_prop_sheet/detect
// ---------------------------------------------------------------------------
// #968 child 3: moved here from the route with no text change, so the detect
// prompts are versioned and lockfile-guarded. The route snapshot tests
// (src/test/routes/propDetect.test.ts) were captured before the move and pin
// the rendered strings byte for byte.

export interface PropDetectClip {
  clipId: string;
  story: string;
  imagePrompt: string;
  refFileName?: string;
}

export interface PropDetectObjectsVars {
  allClips: PropDetectClip[];
  targetIds: string[];
  genre: string;
}

export interface PropDetectCharactersVars extends PropDetectObjectsVars {
  characterDescriptions?: Record<string, string>;
}

export const propDetectObjectsV1: PromptTemplate<PropDetectObjectsVars> = {
  id: 'prop-detect-objects-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ allClips, targetIds, genre }) => `
[오브젝트 감지 및 디자인 시트 마스터 프롬프트]
장르/시대 배경: ${genre || "Modern"}

다음 애니메이션 콘티 데이터를 분석하여, 아래 제공된 'Target Object IDs' 리스트에 있는 모든 오브젝트에 대한 상세 정보를 생성해줘.

**[필수 지시사항]**
1. **Target Object IDs 리스트에 포함된 모든 ID를 무조건 결과에 포함하십시오.**
2. **출력 필드 'name'은 반드시 해당 ID와 토씨 하나 틀리지 않고 동일해야 합니다.**
3. **문장 발췌 규칙:** 'contextPrompts'의 'text' 필드에는 해당 ID가 포함된 문장을 **원본 텍스트 그대로 토씨 하나 틀리지 않게(verbatim)** 발췌하십시오. 대문자로 표기된 ID와 문장 부호를 절대로 재해석하거나 요약하지 마십시오.
4. **참조 이미지 파일명:** 콘티 데이터의 각 클립에 'refFileName' 필드가 있으면, 해당 클립의 contextPrompts에 'refFileName'을 그대로 포함하십시오.
5. **묘사 스타일:** 'description' (영문 시각적 묘사)은 핵심 키워드와 구(phrase) 중심의 짧은 리스트 스타일로 작성하십시오.
6. **디자인 시트 형식:** "anime 2d style white background. 2d anime white product sheet of [OBJECT NAME] in ${genre || "Modern"} setting, [VISUAL DESCRIPTION], front view, side view, top view, high quality, character design sheet style, shading detail, no text"

결과는 반드시 JSON 배열 형태여야 합니다.

**Target Object IDs:** ${targetIds.join(", ")}

**콘티 데이터:**
${JSON.stringify(allClips, null, 2)}
  `,
};

export const propDetectCharactersV1: PromptTemplate<PropDetectCharactersVars> = {
  id: 'prop-detect-characters-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ allClips, targetIds, genre, characterDescriptions }) => {
    // Build character description reference section if available
    const descriptionSection = characterDescriptions && Object.keys(characterDescriptions).length > 0
      ? `\n**[캐릭터 ID 설명 참조 - 반드시 준수]**
아래는 스토리보드 생성 단계에서 확정된 캐릭터 ID별 설명입니다. 'role' 필드를 결정할 때 반드시 이 설명을 기반으로 하십시오. AI가 임의로 관계를 추측하지 마십시오.
${Object.entries(characterDescriptions).map(([id, desc]) => `- **${id}**: ${desc}`).join("\n")}
`
      : "";

    // Identify protagonist from characterDescriptions for "opposite" fallback
    const protagonistEntry = characterDescriptions
      ? Object.entries(characterDescriptions).find(([, desc]) =>
          /^protagonist/i.test(desc.trim())
        )
      : null;
    const protagonistSection = protagonistEntry
      ? `\n**[주인공 기준 속성 - 반대 정의 참조용]**
원문에 속성이 명시되지 않은 캐릭터는 아래 주인공과 **반대되는** 속성으로 정의하십시오 (색상 계열, 성별, 스타일, 성격 모두 반대로).
- **주인공 ID**: ${protagonistEntry[0]}
- **주인공 설명**: ${protagonistEntry[1]}
예시: 주인공이 Silver hair라면 미정의 캐릭터는 Dark/Black hair. 주인공이 Female이라면 Male. 주인공이 calm이라면 fierce/impulsive.
`
      : "";

    return `
[캐릭터 감지 및 디자인 시트 마스터 프롬프트]
장르/시대 배경: ${genre || "Modern"}

다음 애니메이션 콘티 데이터를 분석하여, 아래 제공된 'Target Character IDs' 리스트에 있는 모든 캐릭터에 대한 상세 정보를 생성해줘.
${descriptionSection}${protagonistSection}
**[필수 지시사항]**
1. **Target Character IDs 리스트에 포함된 모든 ID를 무조건 결과에 포함하십시오.**
2. **출력 필드 'name'은 반드시 해당 ID와 동일해야 합니다.**
3. **문장 발췌 규칙:** 'contextPrompts'의 'text' 필드에는 해당 ID가 포함된 문장을 **원본 텍스트 그대로 토씨 하나 틀리지 않게(verbatim)** 발췌하십시오.
4. **참조 이미지 파일명:** 콘티 데이터의 각 클립에 'refFileName' 필드가 있으면, 해당 클립의 contextPrompts에 'refFileName'을 그대로 포함하십시오.
5. **묘사 스타일:** 'description' (영문 시각적 묘사)은 핵심 키워드와 구(phrase) 중심의 짧은 리스트 스타일로 작성하십시오.
6. **캐릭터 디자인 시트 형식 (중요):**
   "2d anime white background character sheet, [VISUAL DESCRIPTION] of [CHARACTER NAME] in ${genre || "Modern"} setting, 1 full body close up, 1 full body back view, 1 face close up 3/4 view, hand close up (for hand design), high quality, character design sheet style, shading detail, no text"

**[Easy Mode 데이터 추출 - 필수]**
나중에 'Easy Mode' 템플릿을 생성하기 위해 다음 정보를 추출하십시오. **원문(클립 스토리/이미지 프롬프트/캐릭터 설명)에 명시된 경우 그대로 추출하고, 명시되지 않은 경우 위의 '주인공 기준 속성'과 반대로 정의하십시오.**
- **role**: 주인공과의 관계. **위에 제공된 '캐릭터 ID 설명 참조'가 있다면 반드시 해당 설명에서 관계를 추출하십시오.** 예를 들어 설명에 "Protagonist's son"이 있으면 role은 "Son"이어야 합니다. 설명이 없는 경우에만 콘티에서 추론하십시오. 영어로 작성.
- **age**: 추정 나이 (숫자 문자열로, 예: "25", "30").
- **gender**: 성별 (Male 또는 Female). 미정의 시 주인공과 반대 성별.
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

**Target Character IDs:** ${targetIds.join(", ")}

**콘티 데이터:**
${JSON.stringify(allClips, null, 2)}
  `;
  },
};

export interface PropDetectSourceFact {
  gender: 'female' | 'male' | 'unknown';
  evidence?: string;
}

export interface PropDetectCharactersV2Vars extends PropDetectCharactersVars {
  characterSourceFacts?: Record<string, PropDetectSourceFact>;
}

export const propDetectCharactersV2: PromptTemplate<PropDetectCharactersV2Vars> = {
  id: 'prop-detect-characters-v2',
  // 1.1.0 (#968): gender comes only from the glossary's source facts (empty when unknown, no
  // protagonist-opposite guess), and descriptions keep to the lasting look. Used only when the
  // source-facts gate is ON and the request carries facts; otherwise V1 runs unchanged.
  version: '1.1.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ allClips, targetIds, genre, characterDescriptions, characterSourceFacts }) => {
    // Build character description reference section if available
    const descriptionSection = characterDescriptions && Object.keys(characterDescriptions).length > 0
      ? `\n**[캐릭터 ID 설명 참조 - 반드시 준수]**
아래는 스토리보드 생성 단계에서 확정된 캐릭터 ID별 설명입니다. 'role' 필드를 결정할 때 반드시 이 설명을 기반으로 하십시오. AI가 임의로 관계를 추측하지 마십시오.
${Object.entries(characterDescriptions).map(([id, desc]) => `- **${id}**: ${desc}`).join("\n")}
`
      : "";

    // Facts the glossary read from the source text. Only known genders are listed.
    const knownFacts = Object.entries(characterSourceFacts ?? {}).filter(
      ([, fact]) => fact.gender === "female" || fact.gender === "male"
    );
    const factsSection = knownFacts.length > 0
      ? `
**[원문 확정 사실 - 반드시 준수]**
아래는 원문에서 확인된 캐릭터 ID별 성별입니다. 'gender' 필드는 반드시 이 사실을 그대로 따르십시오.
${knownFacts.map(([id, fact]) => `- **${id}**: ${fact.gender === "female" ? "Female" : "Male"}${fact.evidence ? ` (원문: "${fact.evidence}")` : ""}`).join("\n")}
`
      : "";

    // Identify protagonist from characterDescriptions for "opposite" fallback
    const protagonistEntry = characterDescriptions
      ? Object.entries(characterDescriptions).find(([, desc]) =>
          /^protagonist/i.test(desc.trim())
        )
      : null;
    const protagonistSection = protagonistEntry
      ? `\n**[주인공 기준 속성 - 반대 정의 참조용]**
원문에 속성이 명시되지 않은 캐릭터는 아래 주인공과 **반대되는** 속성으로 정의하십시오 (색상 계열, 스타일, 성격 모두 반대로).
- **주인공 ID**: ${protagonistEntry[0]}
- **주인공 설명**: ${protagonistEntry[1]}
예시: 주인공이 Silver hair라면 미정의 캐릭터는 Dark/Black hair. 주인공이 calm이라면 fierce/impulsive.
`
      : "";

    return `
[캐릭터 감지 및 디자인 시트 마스터 프롬프트]
장르/시대 배경: ${genre || "Modern"}

다음 애니메이션 콘티 데이터를 분석하여, 아래 제공된 'Target Character IDs' 리스트에 있는 모든 캐릭터에 대한 상세 정보를 생성해줘.
${descriptionSection}${factsSection}${protagonistSection}
**[필수 지시사항]**
1. **Target Character IDs 리스트에 포함된 모든 ID를 무조건 결과에 포함하십시오.**
2. **출력 필드 'name'은 반드시 해당 ID와 동일해야 합니다.**
3. **문장 발췌 규칙:** 'contextPrompts'의 'text' 필드에는 해당 ID가 포함된 문장을 **원본 텍스트 그대로 토씨 하나 틀리지 않게(verbatim)** 발췌하십시오.
4. **참조 이미지 파일명:** 콘티 데이터의 각 클립에 'refFileName' 필드가 있으면, 해당 클립의 contextPrompts에 'refFileName'을 그대로 포함하십시오.
5. **묘사 스타일:** 'description' (영문 시각적 묘사)은 핵심 키워드와 구(phrase) 중심의 짧은 리스트 스타일로 작성하십시오.
6. **캐릭터 디자인 시트 형식 (중요):**
   "2d anime white background character sheet, [VISUAL DESCRIPTION] of [CHARACTER NAME] in ${genre || "Modern"} setting, 1 full body close up, 1 full body back view, 1 face close up 3/4 view, hand close up (for hand design), high quality, character design sheet style, shading detail, no text"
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

**Target Character IDs:** ${targetIds.join(", ")}

**콘티 데이터:**
${JSON.stringify(allClips, null, 2)}
  `;
  },
};
