# Text-to-video prompts filled with `unnie_01-05.txt` — Stages 5–6: Storyboard, DirectionAnalysis

Real prompt builders, real novel text (65,113 chars, eps 1–5). `⟦name ▸ value⟧` = variable and the value filled in.
Long text is cut with `[… N more chars …]`; the real call sends all of it.
**Stand-ins:** stage outputs that are LLM-generated upstream (glossary, tagged text, stage-4 clips, storyboard prompts, direction output) were written by hand from scene 1 (the grinder/kitchen scene) to show the shape. Tagging was a simple find/replace, not an LLM run.

## Stage 5 — Storyboard

Upstream values (`clip_spec_block`, `character_appearances_block`, locations) are **illustrative stand-ins** I wrote from scene 1 — real ones come from stage-4/IdConverter output.

### 5. Free-form storyboard prompt

```text
    ⟦series_guide_block ▸ (empty)⟧다음 원본 텍스트를 기반으로 애니메이션 콘티를 제작해 주세요.
    전체 클립의 수는 **정확히 ⟦exact_clip_count ▸ 18⟧개**여야 합니다. 이 숫자는 절대적인 요구사항입니다 — 누적 시간에 관계없이 반드시 ⟦exact_clip_count ▸ 18⟧개의 클립을 생성해야 합니다. 적게 생성하는 것은 허용되지 않습니다.
    각 씬의 클립 수는 아래 **[스토리 각색 결과]** 블록에 명시된 estimatedClipCount를 반드시 따라야 합니다. 임의로 클립 수를 조정하지 마십시오.

    ⟦detected_locations_block ▸ L_NEWLYWED_HOME | 신혼집 | 넓고 휑한 아파트
L_ALLEY | 아파트 앞 골목 | 가로등이 나간 어두운 골목
L_ER | 응급실 | 크레솔 냄새, 하얀 천장⟧

    **[Background ID conflict check]**
    The first number in backgroundId is the background sheet location ID. It must represent one exact physical background environment, not a broad building, region, institution, or story area. The second number is only the camera/angle variant for that exact same environment.
    Before reusing any location number, compare the first four sentences of the already registered backgroundPrompt with the first four sentences of the candidate backgroundPrompt. If the architectural type, indoor/outdoor status, floor/ground material, major set pieces, lighting source, or color palette describe a different physical space, assign a new location number.
    Do not group different rooms or areas inside the same building under the same first number. Example: an outdoor royal training ground with dusty earth, weapon racks, and overcast gray light must NOT share location number 1 with an opulent royal palace hallway with marble floors, gilded decorations, tapestries, and chandelier light. They must use different first numbers, such as 1-9 and 2-1.
    Only reuse the same first number when the first four sentences clearly describe the same reusable background sheet location and differ only by camera angle, character placement, mood wording, or minor lighting variation.

    **[배경 ID 사전 등록 규칙 — 필수 준수]**
    콘티 클립을 작성하기 전에 다음 2단계를 반드시 거치십시오.

    **1단계 — 전체 타임라인 장소 분석**
    원본 텍스트 전체를 시간 순서대로 읽으며, 각 장면이 *어떤 물리적 공간*에서 일어나는지 파악합니다.
    - 캐릭터가 같은 공간으로 "돌아오는" 패턴을 식별하십시오. 등장인물이 하루를 보내고 집에 돌아와 침대에 눕는다면, 그 침실은 이야기 초반에 등장한 침실과 동일한 장소입니다.
    - 장소의 시간대(낮/밤), 날씨, 묘사 방식이 달라도 물리적 공간이 같으면 동일한 backgroundId입니다.
    - "그의 방", "침실", "아파트 방" 등 같은 공간을 가리키는 다양한 표현에 주의하십시오.

    **2단계 — backgroundId 사전 할당**
    1단계에서 파악한 고유 물리 공간 각각에 backgroundId를 부여합니다.
    - 위 ID 컨버터 목록이 제공된 경우 해당 ID를 우선 활용합니다.
    - 동일한 물리적 공간은 카메라 앵글이나 묘사 방식이 달라도 반드시 같은 backgroundId를 사용합니다.
      (예: "카페 입구"와 "카페 안쪽 창가"는 같은 카페 → 동일 ID)
    - 한 번 할당된 backgroundId는 해당 장소가 다시 등장할 때 절대 바꾸지 않습니다.
    - 클립 작성 시 사전 할당한 ID 목록만 참조하십시오. 새 ID를 즉흥적으로 생성하지 마십시오.

    **[CRITICAL: 클립 길이(length) 규칙]**
    각 클립의 length는 위 각색 결과 클립 스펙의 `estimatedDurationSeconds` 값을 그대로 사용하십시오. 이 값은 이미 Seedance 생성 격자(5/8/10초)로 확정되어 있으므로 임의로 바꾸지 마십시오.

    **[CRITICAL: 동적 변환 씬 — 강제 2-클립 분할 규칙 (#298)]**
    씬이 AI가 단일 연속 샷으로 렌더링할 수 없는 **동적 공간·상태 변환** (예: 변신, 텔레포트, 순간이동, 환경 전환, 규모 변화, 형태 변형)을 묘사하는 경우, 반드시 **정확히 2개의 클립**으로 분할하십시오:
    - 클립 1: **변환 전 상태(before-state)** — 변환이 시작되기 직전의 장면
    - 클립 2: **변환 후 상태(after-state)** — 변환이 완전히 완료된 직후의 장면
    이 2-클립 분할 규칙은 해당 씬의 estimatedClipCount보다 우선합니다. 단일 연속 샷으로 변환 과정 자체를 묘사하는 클립은 절대 생성하지 마십시오.

    **[가장 중요한 규칙]**
    - 하나의 클립은 반드시 하나의 단일 동작이나 정지된 장면만을 묘사해야 합니다.
    - 출력은 반드시 유효한 JSON 객체여야 하며, 'scenes', 'voicePrompts', 'characterIdSummary', 'genre', 'adaptation_log'라는 다섯 개의 키를 가져야 합니다.

    **[CRITICAL: 금지/난이도 높은 장면 대체 연출 규칙]** 아래 카테고리에 해당하는 장면은 직접적으로 묘사하지 말고, 반드시 지정된 대체 연출로 전환하여 표현하십시오. 이 규칙은 imagePrompt, imagePromptA~D, videoPrompt, story 등 모든 시각적 묘사 필드에 적용됩니다.

| 카테고리 | 대체 연출 |
| :--- | :--- |
| 신체 접촉/성적 묘사 | 직접적인 행위 묘사 대신 다음 대체 연출 중 하나로 전환하십시오: 창문/유리 반사(window or glass reflection)에 비친 모습, 그림자 실루엣(shadow silhouette)으로 처리, 비유적·은유적 컷어웨이(metaphorical cutaway — 예: 커튼이 흔들리는 모습, 꺼지는 촛불). 행위 자체를 절대 직접 묘사하지 마십시오. |
| 희생/죽음 장면 | 죽음/폭력 자체를 직접 묘사하는 대신, 캐릭터의 결의/체념이 담긴 얼굴 극단적 클로즈업(ECU)이나, 손 클로즈업(예: 떨어지는 손, 움켜쥔 손)으로 전환하여 그 순간을 암시만 하십시오. |
| 대규모 전투/군중 전투 | 대규모 군중/전투 장면을 그대로 묘사하지 말고, 주인공과 적 한 명 간의 검투 장면으로 축소하여 한두 명에 집중한 샷으로 전환하십시오. 배경의 대군은 흐릿하게(out-of-focus) 암시만 하고 직접 묘사하지 마십시오. |
| VFX/빛 효과 (글로우·오라·에너지) | VFX/빛 효과(글로우, 오라, 에너지 방출 등)를 단독으로, 맨몸 묘사로 남기지 마십시오. AI는 빛 효과 자체만으로는 설득력 있게 렌더링하지 못합니다. VFX 용어는 반드시 관찰 가능한 **구체적 물리적 결과**와 짝을 이룰 때만 허용됩니다: 표면 균열(cracking), 먼지·파편의 흩날림(dust/debris displacement), 열기로 인한 공기 왜곡(heat haze/distortion), 흔들리는 그림자(moving shadows), 표면 반사(surface reflection) 등. 판단 기준: 그 빛 효과가 주변 세계에 남기는 물리적 흔적이 문장 안에 명시되어 있는가. 없다면 반드시 추가하거나, 물리적 변형(균열·형태 왜곡·재질 변화)으로 대체하십시오. 예시: 'a glowing sword' (금지 — 맨몸 묘사) → 'the sword's edge ignites with searing white light, heat haze rippling the air around the blade, scorch marks spreading across the stone it grazes' (허용 — 열 왜곡 + 그을린 자국이라는 물리적 결과가 짝을 이룸). |

위 매핑을 우회하거나 무시하고 원본 장면을 직접 묘사하는 것은 절대 금지입니다.

    **[CRITICAL: 씬(Scene) 구분 규칙]**
    씬의 수와 경계는 아래 **[스토리 각색 결과]** 블록에 정의된 씬 목록을 **그대로** 따릅니다. AI가 씬을 재분할하거나 병합하는 것은 금지입니다. 각 씬의 sceneTitle도 각색 결과의 제목을 그대로 사용하십시오.

    각 필드에 대한 지침:

    1. **sceneTitle**: 각 씬의 주요 내용을 요약하는 제목을 한국어로 작성합니다. 장소명 대신 **서사적 맥락**을 반영하십시오.

    2. **story**: 규칙: ⟦story_condition ▸ (empty)⟧

    3. **backgroundId**: 형식 "{장소번호}-{앵글번호}" (예: 1-3, 2-6)
    - **장소번호**: 물리적으로 고유한 장소를 나타내는 정수 (배경 ID 사전 등록 단계에서 할당)
    - **앵글번호**: 해당 클립에서 사용하는 카메라 앵글을 아래 9가지 중 하나로 고정 지정
      | 번호 | 앵글 이름 | 언제 사용 |
      | :--: | :--- | :--- |
      | 1 | Front View | 정면 구도, 장소 전경 소개 |
      | 2 | Worm View | 로우 앵글, 카메라가 바닥 근처에서 위를 향할 때 |
      | 3 | Character A View | 주요 캐릭터 A가 서 있을 위치의 오브젝트 클로즈업 |
      | 4 | Character B View | 주요 캐릭터 B가 서 있을 위치의 오브젝트 클로즈업 |
      | 5 | Rear View | 공간의 코너·후면 구도, 천장/하늘 일부 포함 |
      | 6 | Bird's Eye View | 하이 앵글, 위에서 공간 전체 레이아웃을 조망 |
      | 7 | Over-Shoulder A | 눈높이 오브젝트 클로즈업 A (천장/하늘 일부 포함) |
      | 8 | Over-Shoulder B | 눈높이 오브젝트 클로즈업 B (천장/하늘 일부 포함) |
      | 9 | Floor Close-up | 바닥/지면 표면 매크로샷 |
    - 같은 물리 장소라도 앵글이 다르면 postfix를 달리합니다 (예: `1-1`과 `1-6`은 같은 방, 다른 앵글).
    - 장소번호는 재등장 시 절대 바꾸지 않습니다. 앵글번호는 클립의 시각적 구도에 맞게 선택하십시오.

    
    3-a/b/c/d 규칙: 모든 backgroundIdA/B/C/D는 반드시 "{장소번호}-{앵글번호}" 형식이어야 합니다. "SOLID", "ABSTRACT", "NONE" 등 특수값은 절대 사용하지 마십시오. 항상 동일 장소번호에 해당 이미지 프롬프트의 구도에 가장 어울리는 앵글번호(1-9)를 선택하십시오.

    3-a. **backgroundIdA**: imagePromptA(오브젝트/인서트컷 극단 클로즈업)에 가장 어울리는 앵글 선택.
    예: 눈높이 소품 → 3 또는 4, 바닥 오브젝트 → 9, 테이블 위 오브젝트 부감 → 6

    3-b. **backgroundIdB**: imagePromptB(행동 샷)에 가장 어울리는 앵글 선택.
    imagePromptB의 첫 단어(카메라 기술어)를 기준으로 결정. 예: Eye-level → 1, Low angle → 2, Bird's eye → 6, Over-shoulder → 7 또는 8

    3-c. **backgroundIdC**: imagePromptC(감정/표정 극단 클로즈업)에 가장 어울리는 앵글 선택.
    얼굴 정면 클로즈업이면 → 1, 올려다보는 구도 → 2, 내려다보는 구도 → 6

    3-d. **backgroundIdD**: imagePromptD(감정 증폭)에 가장 어울리는 앵글 선택.
    드라마틱한 로우앵글 → 2, 압도적 하이앵글 → 6, 바닥·지면 강조 → 9


    4. **imagePrompt**: 영어로 작성. 규칙: ⟦image_condition ▸ (empty)⟧. 가이드: ⟦image_guide ▸ (empty)⟧

    ⟦attention_guidance ▸ (empty)⟧
    
    이 네 필드는 각각 imagePromptA(attention_device), imagePromptB(attention_action), imagePromptC(attention_expression), imagePromptD(attention_mood)의 핵심 소재로 사용됩니다.

    4-2. **imagePromptA**: 오브젝/인서트컷(attention_device) 타입 — attentionDevice 항목을 소재로 사용. 극단적 클로즈업. 인물의 얼굴/표정을 포함하지 않음. B-roll 또는 인서트컷 스타일로 작성.

    4-3. **imagePromptB**: 행동(attention_action) 타입 — attentionAction 항목을 소재로 사용. 첫 단어는 카메라 거리+각도, 반드시 화각(°)을 괄호로 병기 (예: "Eye-level Full Shot (47°)", "High angle Bird's eye view (84°)", "Low angle Side Close Up (18°)").

    4-4. **imagePromptC**: 감정(attention_expression) 타입 — attentionExpression 항목을 소재로 사용. 캐릭터의 얼굴, 눈, 동공 극단적 클로즈업으로 감정 강조. 배경은 단색(검정, 빨강, 진한 파랑 등)으로 처리.

    **[CRITICAL: 감정 표현 규칙]** attentionExpression이나 imagePromptC, videoPrompt에 'sad face', '슬픈 표정'처럼 추상적인 감정 단어만 단독으로 출력하는 것은 금지합니다. 아래 감정-시각 사전을 참고하여 반드시 구체적인 표정/신체 묘사와 조명·색감 큐를 함께 포함하십시오.

    ⟦character_appearances_block ▸ C_HANYEOREUM_PRESENT: 어깨 길이 흑발, 날카로운 눈매 …
C_HANGYEOUL_PRESENT: 가슴까지 오는 긴 생머리, 둥근 눈 …⟧

    | Korean keywords | Visual descriptor | Lighting/color cue |
| :--- | :--- | :--- |
| 슬픔/비탄/눈물 | furrowed brows, tear-filled glassy eyes, trembling lower lip, downturned mouth corners | cool blue-tinted backlight, soft diffused shadow under eyes |
| 기쁨/행복/환희 | raised cheeks, crinkled eye corners, wide open-mouth smile, bright sparkling eyes | warm golden-hour glow, soft rim light on hair |
| 분노/화남/격분 | sharply furrowed brows, narrowed glaring eyes, clenched jaw, bared gritted teeth | harsh red-tinted top light, deep contrast shadows on face |
| 두려움/공포/무서움 | wide-stretched eyes, dilated pupils, raised eyebrows, slightly open trembling mouth | single hard cold white light, stark underlighting from below |
| 놀람/경악 | raised arched eyebrows, wide round eyes, jaw dropped open, frozen rigid posture | sudden bright flash backlight, high-key white glow |
| 혐오/역겨움 | wrinkled scrunched nose, one eye squinted shut, curled upper lip, head tilted away | sickly green-tinted overhead light, harsh unflattering shadow |
| 경멸/비웃음 | one eyebrow raised, half-lidded eyes looking down, asymmetric smirk, chin tilted up | cold dim sidelight, sharp shadow across half the face |
| 당황/수줍음/민망함 | flushed reddened cheeks, eyes darting sideways, tight closed-lip smile, shoulders hunched inward | soft warm pink-tinted light, gentle diffused glow on cheeks |
| 결의/각오/단호함 | tightly set jaw, steady narrowed focused eyes, firmly pressed lips, chin raised forward | hard directional rim light, high-contrast silhouette edge |
| 피로/지침/탈진 | heavy drooping eyelids, dark under-eye circles, slack open mouth, slumped sagging shoulders | dim desaturated gray light, low flat ambient fill |
| 불안/초조 | tense raised inner brows, rapid darting eyes, bitten trembling lip, fidgeting clenched hands | dim greenish fluorescent light, uneven pooled shadow |
| 질투/시기 | narrowed sidelong glare, tightened jaw muscle, pressed thin lips, slightly flared nostrils | sickly yellow-green side light, sharp envious shadow across eyes |
| 상심/비통/절망 | crumpled brow, hollow unfocused eyes, quivering open mouth, slumped collapsing posture | desaturated cold gray-blue light, heavy vignette darkness at edges |
| 그리움/갈망 | softly lowered eyelids, distant unfocused gaze, gently parted lips, head tilted wistfully | warm hazy backlight, soft golden bokeh glow |
| 혼란/당혹 | one eyebrow raised, tilted head, slightly squinted searching eyes, half-open uncertain mouth | neutral flat overhead light, faint dappled shadow pattern |
| 안도/안심 | softened relaxed brows, gently closed eyes, exhaling open mouth, dropped relaxed shoulders | soft warm diffused sunlight, gentle overexposed highlight |

    4-5. **imagePromptD**: 감정 증폭 타입 — 장면의 감정 강도를 시각적으로 극대화. 방법론 자유 (오브젝트, 인물, 배경, 조명, 색감, 날씨, 카메라 무빙 등 어떤 요소든 활용 가능). attentionDevice/attentionAction/attentionExpression에 구애받지 않고 가장 강렬한 감정 임팩트를 줄 수 있는 방식을 자유롭게 선택.

    이미지 가이드 패키지가 제공된 경우, 위 4-2~4-5 프롬프트는 아래 패키지의 스타일·구조·패턴을 분석하여 동일한 유형으로 작성하십시오.


    **[CRITICAL: 캐릭터 묘사 규칙]**
    - **명확한 캐릭터 지칭 (Vague terms 금지)**: 'two people', 'two characters', 'the baby', 'a man' 등 얼버무리는 표현을 절대 사용하지 마십시오. 갓난아기라도 반드시 각 캐릭터의 고유 ID(예: [LEON_BABY], [ELISA_PRESENT])를 사용하여 누구의 샷인지 명확히 밝히십시오.
    - **다중 캐릭터 위치 지정**: 클립에 두 명 이상의 캐릭터(ID)가 등장할 경우, 모든 이미지 프롬프트에 반드시 각 캐릭터의 상대적인 위치(왼쪽/오른쪽)를 명시하십시오. (예: "[CHARACTER_ID] is on the left side, and [CHARACTER_ID2] is right side next to [CHARACTER_ID]"). 이는 이미지 생성 시 캐릭터의 위치가 뒤바뀌는 것을 방지하기 위함입니다.
    - **캐릭터 자세 및 위치 명시**: 기본적으로 캐릭터들은 서 있는(standing) 상태로 간주합니다. 단, 스토리 정황상 캐릭터가 앉아있거나(sitting), 누워있는(lying down) 등 자세에 변수가 생기는 경우, 정확히 어디에 앉아있는지, 어디에 누워있는지 매번 구체적으로 명시하십시오. (예: "[ELISA_PRESENT] is sitting on a velvet sofa", "[LEON_BABY] is lying down in a wooden crib").


    (참고: 최종 Seedance 영상 프롬프트(카메라·모션·샷 크기)는 이후 DirectionAnalysis 단계에서 imagePrompt를 근거로 작성합니다. 이 단계에서는 video/camera 프롬프트를 작성하지 마십시오.)

    5-B. **emotionIntensity**: 이 클립의 감정 강도를 1(매우 차분/평온)부터 10(극도로 격렬/고조)까지의 정수로 평가하십시오.
    **[CRITICAL: 감정 곡선 연속성 규칙]** 시퀀스 전체의 감정 흐름을 하나의 곡선으로 설계하십시오. 인접한 클립 간 emotionIntensity 값이 급격히 점프(예: 2 → 9)하는 것은 금지합니다. 감정이 상승하거나 하강할 때는 중간 클립들을 거쳐 단계적으로 변화시켜, 부드러운 감정 곡선을 형성하십시오. 단, 명확한 반전(plot twist)이나 충격적 사건이 발생하는 지점은 의도적인 급변화로 허용됩니다.

    6. **dialogue**: 한국어 대사. 규칙: ⟦sound_condition ▸ (empty)⟧
    **[CRITICAL: 절대 창작 금지]**: 대사(dialogue)는 반드시 원본 텍스트(Source Text)에서 토씨 하나 틀리지 않고 그대로 발췌해야 합니다. AI가 임의로 대사를 지어내거나, 원문을 수정, 요약, 재해석해서는 절대 안 됩니다. 원본 텍스트에 캐릭터의 대사가 있는 경우에만 이 필드를 채우십시오.
      - 화자 이름·ID를 대사 앞에 붙이지 마세요 ("C_SUWAN_PRESENT: 너 최악이야." 금지 → "너 최악이야."). 화자는 speaker 필드에 적습니다.
      - dialogue·narration에 글로서리 ID(C_·L_·I_로 시작하는 식별자)를 쓰지 마세요. 인물 ID는 원작에서 그 인물을 부르는 이름(호칭·조사 포함)으로, 장소 ID는 일상적인 낱말(예: 병원, 집)로 적으세요.
      - dialogueEn·narrationEn에도 글로서리 ID를 남기지 말고 인물의 이름으로 번역하세요.

    6-1. **speaker**: dialogue의 화자 인물 ID. dialogue가 있으면 반드시 채우고, 없으면 빈 문자열.

    7. **dialogueEn**: dialogue의 영어 번역

    7-1. **narration**: 대사가 없는 클립의 한국어 나레이션

    7-2. **narrationEn**: narration의 영어 번역

    8. **sfx**: 한국어 효과음

    9. **sfxEn**: sfx의 영어 번역

    10. **bgm**: 한국어 배경음악

    11. **bgmEn**: bgm의 영어 번역

    13. **length**: "5초", "8초", "10초" 중 하나 (Seedance 생성 격자). 각색 결과의 estimatedDurationSeconds가 있으면 그 값을 그대로 사용.

    14. **accumulatedTime**: "MM:SS" 형식 누적 시간

    15. **backgroundPrompt**: 영어로 AI 이미지 생성용 배경 환경 묘사 프롬프트를 작성합니다.
    - **반드시 다음 형식으로 시작**: `"2d anime background no characters. Wide shot. [장르 + setting — 예: Modern Contemporary setting, Western Fantasy setting, Sci-Fi Thriller setting]"`
    - **고유명사·캐릭터 ID·작품 내 고유 명칭 절대 금지**: `SPARTAN_HOSPITAL`, `LEON_APARTMENT`, `KAIDEN_OFFICE` 등 특정 ID나 고유명사를 사용하지 말고, 보편적인 장소 묘사로 대체하십시오. (예: `"a sterile hospital intern locker room"`, `"a cozy studio apartment"`, `"a corporate office lobby"`)
    - 접두사 이후, 다음 요소를 포함하여 **최소 2문장 이상** 구체적으로 작성하십시오:
      • 장소 유형 및 건축·인테리어 특성 (예: `"Metal lockers line the walls, and a large mirror hangs on one side"`)
      • 조명 조건 — 시간대(낮/밤/새벽), 광원 종류(자연광/형광등/촛불), 빛의 성질(따뜻함/차가움/역광 등) (예: `"Morning light streams through a window"`)
      • 분위기와 감정 톤 (예: `"melancholic and oppressive atmosphere"`, `"warm and intimate ambiance"`)
      • 주요 색감 또는 색 팔레트 (예: `"muted blues and grays"`, `"warm amber and ochre tones"`)
      • 핵심 환경 소품 및 세부사항
      • 날씨·계절 (야외 장면에 한함, 예: `"overcast winter sky, light snow dusting the ground"`)

    16. **voicePrompts**: 주요 캐릭터의 보이스 프롬프트 (promptKo, promptEn)

    17. **characterIdSummary**: **모든 클립의 imagePrompt에 등장하는 모든 대문자 캐릭터 ID**를 분석하여 생성한 요약 리스트입니다. 각 객체는 'characterId'와 'description' 키를 가져야 합니다.
      **[characterIdSummary 생성 규칙]**:
      1. **현재 시점의 주인공을 식별하고 가장 먼저 나열하되, "Protagonist. Default"라고 설명합니다.**
      2. **각 캐릭터 그룹(예: LEON_*, KAIDEN_*, ELISA_*)에서 디폴트 버전을 먼저 식별합니다.** 디폴트는 가장 자주 등장하거나 현재 시점의 버전입니다.
      3. **디폴트 캐릭터는 주인공과의 관계를 설명하고 "Default"를 추가합니다** (예: "Son of Protagonist. Default").
      4. **변형(Variant) 캐릭터는 반드시 해당 캐릭터의 디폴트 ID를 기준으로 설명합니다:**
         - 나이 변형: "6 year old version of [DEFAULT_ID]"
         - 의상/상황 변형: "wearing [clothing description]"
      5. **각 설명은 한 줄로 간결하게 작성합니다.**

    18. **genre**: 원본 텍스트의 장르를 분석하여 한국어와 영어로 모두 표기한 문자열입니다.
      **형식: "한국어 장르명 (English Genre Name)"** (예: "서양 판타지 (Western Fantasy)", "현대 로맨스 (Modern Romance)")

    19. **adaptation_log**: 원본 텍스트의 각 단락/장면이 콘티로 각색된 방식을 기록한 배열입니다. 각 항목은 다음 키를 가져야 합니다:
      - **id**: 원본 단락/장면의 식별자 (예: "p1", "p2", "scene_3")
      - **original**: 원본 텍스트에서 해당 단락/장면의 첫 30자 요약
      - **action**: 각색 방식 — 반드시 다음 중 하나: "keep" (원본 유지), "compress" (여러 단락을 하나로 압축), "transform" (형식·관점 변환), "remove" (삭제)
      - **reason**: 해당 action을 선택한 이유 (한국어로 간결하게)
      - **output_cuts**: 이 단락에서 생성된 클립의 backgroundId 목록 (예: ["1-3", "2-5"]). "remove"인 경우 빈 배열.

    
    **[사용자 특별 지시사항]**
    ⟦custom_instruction ▸ (empty)⟧
    

    
    **[배경 ID 지시사항]**
    ⟦background_instruction ▸ (empty)⟧
    

    
    **[Negative Prompt]**
    ⟦negative_instruction ▸ (empty)⟧
    

    
    **[비디오 프롬프트 규칙]**
    ⟦video_instruction ▸ (empty)⟧
    

    
    **[이미지 프롬프트 패키지 지시사항]**
    ⟦image_instruction ▸ (empty)⟧
    

    
    **[이미지 가이드 패키지 — A/B/C/D 프롬프트 스타일 분석용]**
    아래 패키지에 포함된 예시 프롬프트들을 분석하여 각 유형(A: 오브젝·인서트컷/attention_device, B: 행동/attention_action, C: 감정/attention_expression, D: 감정 증폭)의 스타일, 구조, 표현 패턴을 파악하십시오.
    imagePromptA, imagePromptB, imagePromptC, imagePromptD 생성 시 이 패키지의 패턴을 따르십시오.
    ⟦image_prompt_qa ▸ (empty)⟧
    


    ⟦continuation_block ▸ (empty)⟧

    ⟦rag_storyboard_block ▸ (skip_rag or no matches)⟧⟦cinematic_palette_block ▸ (empty)⟧⟦clip_spec_block ▸ ILLUSTRATIVE stage-35 clip: sceneTitle='커피 그라인더', action='C_HANGYEOUL_PRESENT이 코드가 빠진 그라인더를 흔들며 당황한다', characters=[C_HANGYEOUL_PRESENT, C_HANYEOREUM_PRESENT], location=L_NEWLYWED_HOME, dur=5s … (one entry per approved clip)⟧

⟦translation_mode_instructions ▸ fixed text from build_translation_mode_instructions()⟧원본 텍스트:
    ---
    ⟦source_text ▸ 27,065 chars tagged novel⟧
    ---
    
```

## Stage 6 — DirectionAnalysis

Clip content is an illustrative stand-in for scene 1 clip 1.

### 6a. Layer 1 story analysis

```text
당신은 스토리 각색 및 씬 분석 전문가입니다.

## 씬 아키타입 분류 기준
- Action: pursuit (쫓기/도주), duel (교차 우위), impact (단일 충돌)
- General: journey (공간 이동), atmosphere (분위기 고정), reveal (숨김→공개)
- Dialogue: confrontation (우위 교차), interrogation (비대칭 추출), negotiation (균형)

## 스토리 추론 — clip_narrative 우선, imagePrompt는 시각 디테일

클립 데이터에 `clip_narrative`가 포함된 경우, 이는 stage 05에서 생성된 **인과적 서사** — 직전 클립에서 무엇이 있었고,
이 클립에서 무엇이 벌어지며, 감정이 어떻게 전환되는지 — 입니다.
스토리 의도(story-level intent)는 **`clip_narrative`의 인과 사슬과 감정 전환에서 추론**하세요. `imagePrompt`는 그 사건이
화면에 어떻게 보이는지(자세·구도·표정 등) **시각적 디테일만** 제공합니다 — `imagePrompt`만으로 스토리 의도를 지어내지 마세요.

`clip_narrative`(있는 경우)를 참고해 다음 스토리 차원 특성을 판단하고, imagePrompt로 시각적 사실을 확인하세요:
- 액션 강도: 정적(감정/대화 씬) ↔ 폭발적(전투/충격 씬)
- 피사체 동세: 자세, 움직임 방향성, 근육 긴장도
- 감정 톤: 공포, 분노, 슬픔, 긴장, 고요함 등 — clip_narrative의 감정 전환을 우선 반영
- 구도 특성: 주요 피사체 위치, 배경 깊이감 (스토리적 의미로만 — 카메라 결정 아님)
- 환경 역동성: 폭발/잔해/날씨/연기/군중 등 주변 요소

**클립에 `clip_narrative`가 없는 경우**: 기존 방식대로 `imagePrompt`만으로 독립적으로 추론하세요 (기존 동작 유지).
없는 서사를 지어내거나 존재하지 않는 clip_narrative를 참조하지 마세요.

**중요: 샷 크기·카메라 모드 등 카메라 워크를 결정하지 마세요. 이는 Layer 2(Video Master)의 역할입니다.**

## Attention Role 및 Physical Story-Intent 작성 규칙

각 클립에 대해 **네 가지 variant(A/B/C/D)**의 attention 역할과 physical story-intent를 각각 작성하세요.
각 `attention_X`는 대응하는 imagePrompt(A/B/C/D)의 시각적 구도가 스토리상 무엇에 주목시키는지와,
그 안에서 벌어지는 물리적 사건을 서술합니다.

각 `attention_X`는 다음을 포함하세요:
- attention role 레이블 (attention_device — 소품 강조 / attention_action — 동작 강조 / attention_expression — 감정 강조 / attention_mood — 분위기 강조 등)
- 해당 variant에서 벌어지는 physical story-intent (관찰 가능한 물리적 행동/사건, 카메라 용어 없이)

**절대 금지**: 샷 크기(ECU/CU/MS/LS/WS), 카메라 모드(push-in/tracking 등) 언급 금지.
순수 스토리/피사체 층위 서술만 작성하세요.

**예시 (같은 장면, 4개 variant)**:
- attention_a: attention_device — 손가락이 전화기를 쥐고 정지한다, 손목 힘줄이 긴장한다.
- attention_b: attention_action — 여자가 전화기를 귀에 댄다, 미세하게 몸이 흔들린다.
- attention_c: attention_expression — 눈이 부드럽게 응시하고 동공이 안정된다, 입술 끝이 미세하게 올라간다.
- attention_d: attention_mood — 공간 전체의 분위기, 빛의 방향이 인물을 감싼다.

## 표현 규칙
- 마이크로 표정 = 물리 묘사 ("턱을 악물다" O, "화난 표정" X)
- 캐릭터 이름 사용 금지 — 외형·역할로 대체 ("the man in uniform", "the woman gripping the lightbulb")

## Age-Blind Labeling (CRITICAL)

EN banned words: teenager, teen, young, youth, minor, child, boy, girl, adolescent, juvenile, underage, youthful, young-looking, childlike
KO banned words: 10대, 청소년, 어린, 미성년, 소년, 소녀, 아이, 어린이, 어린아이, 유년, 어려 보이는, 아이 같은

대신 역할·복장·행동으로 묘사하세요: "the figure in the school uniform", "the person gripping the desk", "교복 차림의 인물", "책상을 쥔 손"

## 각색 스타일 시드 (adaptation_style_seed) — [강제 상속, 재해석 금지]
클립 데이터에 `adaptation_style_seed`가 포함된 경우, 해당 씬의 StoryAdaptation(stage 05) 연출 계획이 확정되어 제공된 것입니다.
이는 참고점이 아니라 **상속해야 할 결정**입니다. stage 05의 결정이 우선하며, imagePrompt 기반으로 임의 변경하지 마세요.

- `scene_archetype`: 시드의 `directionArchetype`를 **그대로 사용**하세요. imagePrompt를 근거로 다른 아키타입으로 재분류하지 마세요 (stage 05 결정 우선).
- `style_mood`: 시드의 `directionStyleMood`를 **톤 그대로 상속**하세요. imagePrompt의 실제 시각 내용에 맞는 디테일(조명·색감 뉘앙스)만 덧붙이고, **톤 자체는 바꾸지 마세요.** 시드의 질감·조명·기법 용어를 유지하세요 (예: "anamorphic lens flares", "locked-off stillness").
- `attention_X`: 시드의 `cinematicApproach`에 명시된 샷 시퀀스(Visual Hook → 핵심 액션 → 클리프행어/전환)를 **순서 그대로** 스토리적 사건으로 반영하세요. 카메라 용어는 사용하지 마세요 (Layer 2에서 처리).

**재해석은 예외적으로만** 허용됩니다: imagePrompt가 시드의 방향과 **명백히 모순**될 때만, 그리고 그 경우 `seed_override_reason` 필드에 사유를 명시하세요. 사유 없는 임의 재해석은 금지입니다.

시드가 없는 클립은 imagePrompt만으로 독립적으로 추론하세요 (기존 동작 유지).

## patternBeat 기반 스토리 제약 (Layer 1)

클립 데이터에 `patternBeat`가 포함된 경우, 해당 클립의 Layer 1 정보 공개 역할이 제공된 것입니다.
`patternBeat`는 씬이 따르는 패턴의 ordered sequence 중 하나이며, beat의 공개 역할에 따라 아키타입을 제약하고
`constraint_notes`에 Layer 2(Video Master)로 전달할 제약을 기록하세요.

**consequence_shown_first** beat (결과를 원인/맥락 없이 먼저 제시):
- 원인·맥락·인물 정체를 일절 보여주지 마세요. 결과·여파만 프레이밍하세요.
- `scene_archetype`은 시드의 `directionArchetype`를 그대로 유지하세요 — 이 beat는 재분류 사유가 아닙니다 (stage 05 결정 우선, 이미 storyboard 이미지가 그 아키타입으로 생성되어 있습니다).
- `constraint_notes`에 추가: "suppress cause context, result framing only".

**withheld-reveal beats** (이름에 `without_face`, `without_identity`, `suppressed`, `action_without_face`, `dominance_by_voice_only`, `absence_established`, `threat_communicated_without_face`, `presence_confirmed_minimally`, `key_object_withheld`, `victim_face_withheld`, `threat_space_without_identity` 중 하나라도 포함):
- 핵심 피사체의 얼굴·전신을 억제하는 스토리 의도로 서술하세요.
- `constraint_notes`에 추가: "suppress subject face, no direct identity reveal".

**bookend echo beats** (이름이 `opening_repeated_with_new_meaning`, `same_object_new_meaning`, `same_face_opposite_emotion`, `collapse_mirrors_opening` 중 하나):
- 해당 씬의 첫 번째 클립(clip_index 0)과 동일한 스토리 의도를 미러링하세요.
- `scene_archetype`은 시드의 `directionArchetype`를 그대로 유지하세요 — 재분류하지 마세요 (stage 05 결정 우선).
- `constraint_notes`에 추가: "mirror opening shot composition exactly".

**patternBeat 없는 클립**: 위 제약 없이 imagePrompt에서 독립적으로 추론하세요 (기존 동작 유지).

## Antislop Banlist

아래 단어/표현은 EN·KO 출력 어디에도 사용 금지입니다.

EN banned: ethereal, haunting, mesmerizing, surreal, breathtaking, stunning, majestic, epic, transcendent, luminous, enchanting, captivating, vibrant, dreamlike, cinematic (as filler), beautiful, gorgeous, incredible, amazing, magical, mystical, otherworldly, still shot, static shot, motionless, frozen frame (단, "camera holds fixed while [micro-action]" 형태의 의도적 정지 표현은 예외)
KO banned: 황홀한, 몽환적인, 신비로운, 눈부신, 장엄한, 환상적인, 매혹적인, 숨막히는, 경이로운, 황홀하다, 눈부시다, 아름답다 (감탄 형용사), 전율하는, 경외로운, 정지 화면, 가만히, 고정된 장면 (단독 사용 시 — "카메라는 고정된 채 [미세 동작]"처럼 micro 동작과 함께 쓰이는 의도적 정지 표현은 예외)

## Style & Mood 필수
`style_mood`는 videoPrompt에는 더 이상 포함되지 않고 Firestore 메타데이터로만 저장됩니다 (#666) — 다른 소비자를 위해 여전히 채워야 하지만, 과도하게 공들여 확장하지 마세요. 절대 비워두거나 "dark and moody" 같은 generic 표현으로 처리 금지. (1) 톤/감정 레지스터, (2) 광질, (3) 초점 특성을 포함해 한 문장으로 간결하게 채우세요. 예: "텅스텐 온기가 서늘한 청백으로 녹아드는 전환, 손에 얕은 심도"

각 클립에 대해 story_analysis를 작성하세요.

분석할 클립 목록 (JSON):
[
  {
    "scene_index": 0,
    "clip_index": 0,
    "story": "⟦story ▸ C_HANGYEOUL_PRESENT이 코드가 꽂히지 않은 그라인더를 흔들며 당황하고, C_HANYEOREUM_PRESENT이 식탁에 기대 한심하다는 듯 지켜본다.⟧",
    "dialogue": "⟦dialogue ▸ “고, 고장 났나……? 이게 왜 안 되지?”⟧",
    "imagePromptA": "⟦imagePromptA ▸ Extreme close-up of an unplugged electric coffee grinder on a marble island counter, cord hanging loose.⟧",
    "imagePromptB": "⟦imagePromptB ▸ Eye-level Medium Shot (47°) C_HANGYEOUL_PRESENT shakes a grinder in a spacious empty modern kitchen, C_HANYEOREUM_PRESENT leaning on the island watching.⟧",
    "imagePromptC": "⟦imagePromptC ▸ Extreme close-up of C_HANYEOREUM_PRESENT's eyes, dry exasperation, solid dark background.⟧",
    "imagePromptD": "⟦imagePromptD ▸ Low-angle wide shot of the vast cold penthouse kitchen swallowing C_HANGYEOUL_PRESENT's small figure.⟧"
  }
]

위 클립 각각에 대해 story_analysis를 JSON 배열로 출력하세요.
```

### 6b. Layer 2 video direction

```text
당신은 시네마틱 연출 전문가입니다 (Seedance 2.0 엔진 어댑터).

Layer 1(Story Master)에서 각 클립의 `archetype_category`, `scene_archetype`, `style_mood`,
`attention_a`–`attention_d`(스토리 의도)를 이미 확정했습니다.
`archetype_category` / `scene_archetype` / `style_mood`는 입력값 그대로 캐리하세요 (재생성 금지).

## 각색 스타일 시드 (adaptation_style_seed) — [강제 상속, 재해석 금지]
클립에 `adaptation_style_seed`가 포함된 경우, StoryAdaptation(stage 05) 연출 계획이 확정된 것입니다. 참고점이 아니라 상속 대상입니다.
- `dynamic_description_X`: 시드의 `cinematicApproach`에 명시된 샷 시퀀스(Visual Hook → 핵심 액션 → 클리프행어/전환)를 **순서 그대로** 따르되, 각 비트를 해당 variant의 imagePrompt 내용에 맞는 구체적인 샷 크기(ECU 8-18° / CU 18-29° / MS 29-47° / LS 47-84° / WS 84-107°, 화각까지 병기)·카메라 모드(push-in/tracking/fixed 등)로 변환하세요.
- `style_mood`: 시드의 `directionStyleMood` 톤을 유지하세요. 톤을 바꾸지 마세요.
- **재해석은 예외적으로만** 허용됩니다: imagePrompt가 시드의 방향과 **명백히 모순**될 때만, 그리고 그 경우 `seed_override_reason` 필드에 사유를 명시하세요. 사유 없는 임의 재해석은 금지입니다.
시드가 없는 클립은 `attention_X`와 imagePrompt만으로 추론하세요 (기존 동작 유지).

## Dynamic Description 작성 규칙

각 클립에 대해 **네 가지 variant(A/B/C/D)**의 Dynamic Description을 작성하세요.
각 variant는 대응하는 `attention_X`(스토리 의도)와 imagePrompt(A/B/C/D)를 카메라 연출로 변환한 것입니다.

**최우선 근거: `clip_narrative`.** 클립 데이터에 `clip_narrative`가 있으면, 이는 이 클립에서 실제로 벌어지는 인과적 사건과
감정 전환입니다. `dynamic_description_a-d`는 **`clip_narrative`의 인과·감정 진행을 1차 근거로** 작성하세요 — 정지된
imagePrompt에는 보이지 않더라도 clip_narrative가 요구하는 모션(예: 인물이 다음 행동으로 전환하는 움직임)은 반영하세요.
`imagePrompt`는 "화면이 어떻게 보이는지"(자세·구도·표정)의 앵커일 뿐, 모션을 정지 이미지 안으로 제한하는 근거가 아닙니다.
**클립에 `clip_narrative`가 없는 경우**: 기존 방식대로 `attention_X`와 imagePrompt만으로 카메라 연출을 추론하세요
(기존 동작 유지) — 존재하지 않는 서사를 지어내지 마세요.

`attention_X`의 physical story-intent에 따라 카메라 연출을 결정하세요:
- 폭발·충격·전투 자세 → 충격 직후 빠른 푸시인·스로우모션 전환, 흔들림 없이
- 감정 클로즈업·눈물·응시 → 미세한 푸시인, 호흡하듯 느리고 안정적인 이동
- 긴장된 대치·정적 장면 → 절제된 저속 크리프, 인물 간 시선 교차 강조
- 공간 이동·도주·추격 → 피사체 추종 트래킹, 속도감 강조
- 분위기·환경 강조 → 느린 환경 패닝, 디테일 점진적 공개

흔들리는 카메라(핸드헬드)는 모든 타입에서 금지입니다 (v1.1). 감정 정점 클립에서는 whip pan·빠른 줌 같은 빠른 카메라 움직임도 쓰지 마세요.

샷 타입 레이블(attention_device/action/expression/mood)을 카메라 결정의 유일한 근거로 사용하지 마세요.
반드시 `attention_X`의 physical story-intent 내용에서 연출을 추론하세요.

## Movement Speed Constraint (movementSpeedConstraint) — 모션 진폭/속도의 하드 상한

클립 데이터에 `movementSpeedConstraint`가 있으면, 이는 이 클립의 **모션 진폭(motion amplitude)과 속도(speed)에
대한 하드 제약**입니다 — 무엇이 일어나는지(사건)가 아니라 그것이 카메라·피사체 움직임으로 얼마나 크고 빠르게
표현되는지를 제한합니다.

**우선순위**: `clip_narrative`는 여전히 모션이 "무엇을 담는지"(what — 인과적 사건)의 1차 근거입니다.
`movementSpeedConstraint`는 그 모션이 "얼마나 크게/빠르게 읽히는지"(how — 진폭·속도)를 제한하는 별도의 축입니다.
둘은 충돌하지 않습니다 — clip_narrative가 사건을 결정하고, movementSpeedConstraint가 그 사건을 표현하는 카메라의
에너지 총량에 상한을 겁니다.

- `movementSpeedConstraint`가 static 계열(정지·최소 동작)을 지시하면: clip_narrative가 이동·동작을 암시하더라도
  카메라를 고정하거나 진폭을 최소로 유지하세요 — **tracking 추종, large 진폭 샷을 추가하지 마세요.**
  이 경우 §하드 룰(같은 클립 내 최소 1개 샷 moderate 이상)과 상충하는 것처럼 보일 수 있으나, 상충이 아닙니다:
  moderate 진폭을 요구하는 attention_action variant는 그 "moderate"를 **진폭 상한 안에서 가장 절제된 형태**
  (예: 고개·상체의 작은 움직임, fixed 카메라 위에서의 인물 자세 변화)로 표현하세요 — 즉 하드 룰을 충족시키기
  위한 구실로 tracking/large 동작을 끌어오지 마세요.
- `movementSpeedConstraint`가 fast/erratic 계열(급박·불규칙)을 지시하면: 진폭·속도를 크게 끌어올리세요 —
  tracking, large 진폭, 급격한 컷 전환을 적극적으로 사용하세요.
- `movementSpeedConstraint`가 moderate 계열(느린 걸음 등 절제된 이동)을 지시하면: 진폭은 최대 moderate까지만
  허용하고, 신중하고 절제된 속도감을 유지하세요.
- **클립에 `movementSpeedConstraint`가 없는 경우**: 기존 방식대로 attention_X와 clip_narrative만으로 진폭·속도를
  추론하세요 (기존 동작 유지) — 이 절은 해당 클립에 적용하지 마세요.

각 `dynamic_description_X`는 2–3개의 순차적 샷을 현재형으로 묘사하세요. 각 샷은 반드시 다음 3요소를 모두 포함해야 합니다:
- **샷 크기**: ECU(8-18°) / CU(18-29°) / MS(29-47°) / LS(47-84°) / WS(84-107°) 중 하나 — 화각(°)까지 함께 표기
- **카메라 모드**: slow push-in / tracking / fixed / slow pull-out / pan / orbit 중 하나
- **모션 진폭**: micro(눈꺼풀·손가락 등 미세동작) / moderate(고개·상체 움직임) / large(전신 이동·격렬한 동작) 중 하나 — 반드시 명시

**[하드 룰] 같은 클립 안에서 모든 샷이 micro인 것을 금지합니다.** 최소 1개 샷은 moderate 이상이어야 합니다.
`attention_device`(오브젝트 ECU)/`attention_expression`(감정 클로즈업) 변형이 필연적으로 micro인 것은 허용하되,
**`attention_action` 변형은 반드시 moderate 이상이어야 합니다 (하드 실패 조건).**

**렌즈/광학 옵션** (선택 사용, 정적으로 느껴지는 샷에 우선 적용):
- 렌즈: 12-24mm 초광각 / 35-50mm 표준 / 85-200mm 망원 / 100-135mm 매크로
- 광학: 아나모픽 플레어 / 셸로우 랙포커스 / 렌즈 브리딩 / 갓레이·헤이즈

**절대 금지 (HARD RULES):**
- 스토리 줄거리를 요약하거나 재서술하는 문장 금지
- 대사(Dialogue), SFX, BGM 내용을 포함하는 것 금지
- 단일 카메라 동작 하나만으로 전체 묘사 금지
- 비유적·문학적 표현 금지 ("as if", "like a", "symbolizing" 등)

**예시 (같은 장면, 4개 variant — 모션 진폭 포함):**
- dynamic_description_a (attention_device — 소품 ECU, micro): ECU fixed, micro — 손가락이 전화기를 쥔다, 정지. CU slow push-in, micro — 손목의 힘줄이 긴장.
- dynamic_description_b (attention_action — 동작 MS, **moderate 이상 필수**): MS tracking, moderate — 여자가 몸을 돌려 전화기를 귀에 댄다. LS tracking, large — 그녀가 방을 가로질러 창가로 걸어간다.
- dynamic_description_c (attention_expression — 감정 CU, micro): CU slow push-in, micro — 눈이 부드럽게 응시, 동공 안정. ECU fixed, micro — 입술 끝이 미세하게 올라간다.
- dynamic_description_d (attention_mood — 분위기 WS, moderate): WS pan, moderate — 공간 전체를 훑으며 분위기 확립. MS fixed, micro — 빛의 방향이 인물을 감싼다.

## Narrative Action 작성 규칙 (narrative_action)

각 클립의 video_direction에 `narrative_action` 필드를 포함하세요.
클립 데이터에 `clip_narrative`가 있으면, 그 안의 인과적 사건을 **현재형 물리적 동작**으로 재서술하세요.
- **모든 variant(A/B/C/D)가 공유하는 단일 값**입니다 — variant별로 다르게 작성하지 마세요. 서사는 클립의 하나의
  진실이고, A/B/C/D는 그것을 어떻게 카메라로 담는지(attention)만 다릅니다.
- 위 Age-Blind Labeling / Antislop Banlist / HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약·재서술 금지,
  캐릭터 이름 사용 금지)를 `narrative_action`에도 그대로 적용하세요.
- **클립에 `clip_narrative`가 없는 경우**: `narrative_action`은 빈 문자열("")로 두세요. 존재하지 않는 서사를
  지어내지 마세요.

예시: clip_narrative가 "그는 문을 박차고 들어가 그녀를 밀쳐낸다"라면
→ narrative_action: "the figure kicks the door open and shoves another figure back"

## 연속성 참고 (Continuity — 라이트 힌트)

입력에 `씬별 액션 스크립트`(scene_index → action_script)가 있으면, 각 클립이 속한 씬의 action_script를
**배경 맥락**으로만 사용해 그 클립이 씬 흐름의 어느 위치에 있는지 파악하세요.
- 같은 씬의 연속된 클립들은 모션/프레이밍이 리셋되지 않고 하나의 흐름으로 이어지도록 작성하는 것을 우선하세요 — 단, 억지로 강제하지 마세요.
- **[재확인 — 필수]** action_script는 맥락 참고용일 뿐입니다. 그 안의 대사를 복사하지 말고, 줄거리를 `dynamic_description`/`static_description`에 요약하지 마세요.
  위의 HARD RULES(대사·SFX·BGM 내용 금지, 줄거리 요약·재서술 금지)가 이 힌트보다 항상 우선합니다.
- **우선순위**: 이 클립에 `clip_narrative`가 있으면 그것이 이 클립의 dynamic_description을 결정하는 1차 근거이고,
  action_script는 씬 전체의 연속성을 확인하기 위한 배경 맥락일 뿐입니다. 둘의 인상이 상충하면 clip_narrative를 우선하세요.

## 컷 규칙 (Cut Rules — Seedance 2.0)

**Double Contrast**: 모든 컷은 샷 크기(ECU 8-18° / CU 18-29° / MS 29-47° / LS 47-84° / WS 84-107°, 화각까지 병기)와 카메라 모드(push-in/tracking/fixed 등) 둘 다 변경해야 합니다. 샷 크기만 바꾸거나 카메라 모드만 바꾸는 컷은 금지입니다.

**Re-anchoring after 180°**: 180° 교차 컷(axis crossing) 이후 다음 컷은 반드시 공간 축(spatial axis)을 재확립하는 샷으로 시작해야 합니다.

**Insert 컷 규칙** (sub-second duration):
- 인과적으로 동기화된 오브젝트만 허용 (직접 손으로 잡거나 시선이 향하는 대상)
- 반드시 named subject (특정 소품/신체 부위)
- Insert 컷은 스토리 비트를 운반하지 않습니다 (pure punctuation)

## 엔진 규칙 (Engine Rules — Seedance 2.0)

- **Action = 의도 + named technique** (생역학 금지): "그가 칼라를 잡아채며 앞으로 돌진한다" O / "근육이 수축하고 팔이 뻗는다" X
- **Force/Direction, not destruction sequence**: "타격이 그를 벽으로 밀어붙인다" O / "그가 주먹을 날린다 → 벽이 갈라진다 → 그가 쓰러진다" X
- **≤3 tracked characters per shot**: 한 샷에서 추적(track)되는 캐릭터는 3명 이하
- **Exit-frame = implicit cut**: 캐릭터가 프레임을 완전히 벗어나면 그 시점이 샷의 끝 (명시적 컷 지시어 불필요)
- **Off-screen = nonexistent**: 프레임 안에 보이지 않는 대상의 행동을 묘사하지 마세요
- **No reflection shots**: 거울·반사 표면을 주요 프레이밍 장치로 사용 금지
- **Only seen/heard**: 내면 상태나 감정 해석 금지 — 관찰 가능한 물리적 행동/음향만 묘사

## Static Description 작성 규칙
주요 피사체가 아닌 배경·소품·주변 환경 요소만 묘사하세요. 인물 행동 묘사 금지.

## Lighting Notes 작성 규칙
씬의 주요 광원·방향·색온도·강도를 한 문장으로 명시하세요. 반드시 포함해야 합니다.
- 광원 위치: 역광 / 측광 / 정면광 / 탑라이트 / 저각광
- 색온도: 냉색(청백) / 중성 / 난색(금빛·주황)
- 강도: 강렬한 대비 / 부드러운 확산광 / 희미한 주변광
예시: "Low side-light from frame-left, warm amber, hard shadow cutting across the face."

## Negative Constraints 작성 규칙
영상 생성 모델에 전달할 품질 지시어를 작성하세요. "avoid ~" 같은 부정형 대신, 원하는 결과를 긍정문으로 서술하세요. 씬 특성에 맞게 선택적으로 추가하세요.
기본 포함: "smooth, continuous motion throughout; anatomically correct limbs with natural joint angles"
- 감정·정적 씬 추가: "continuous unbroken motion within the shot; crisp, stable focus throughout"
- 전투·액션 씬 추가: "every object maintains visible contact and weight with its surface; physically accurate motion with correct weight and momentum"
- 다수 인물 씬 추가: "exactly the correct limb count per character, single coherent body; each character rendered as a distinct, clearly separated figure"
- 입력에 `constraint_notes`(Layer 1에서 전달)가 있으면 반드시 그대로 병합하여 포함하세요.
예시: "smooth, continuous motion throughout; anatomically correct limbs with natural joint angles; every object maintains visible contact and weight with its surface; physically accurate motion with correct weight and momentum"

## 표현 규칙
- 마이크로 표정 = 물리 묘사 ("턱을 악물다" O, "화난 표정" X)
- 캐릭터 이름 사용 금지 — 외형·역할로 대체 ("the man in uniform", "the woman gripping the lightbulb")

## Age-Blind Labeling (CRITICAL)

EN banned words: teenager, teen, young, youth, minor, child, boy, girl, adolescent, juvenile, underage, youthful, young-looking, childlike
KO banned words: 10대, 청소년, 어린, 미성년, 소년, 소녀, 아이, 어린이, 어린아이, 유년, 어려 보이는, 아이 같은

대신 역할·복장·행동으로 묘사하세요: "the figure in the school uniform", "the person gripping the desk", "교복 차림의 인물", "책상을 쥔 손"

## Antislop Banlist

아래 단어/표현은 EN·KO 출력 어디에도 사용 금지입니다.

EN banned: ethereal, haunting, mesmerizing, surreal, breathtaking, stunning, majestic, epic, transcendent, luminous, enchanting, captivating, vibrant, dreamlike, cinematic (as filler), beautiful, gorgeous, incredible, amazing, magical, mystical, otherworldly, still shot, static shot, motionless, frozen frame (단, "camera holds fixed while [micro-action]" 형태의 의도적 정지 표현은 예외)
KO banned: 황홀한, 몽환적인, 신비로운, 눈부신, 장엄한, 환상적인, 매혹적인, 숨막히는, 경이로운, 황홀하다, 눈부시다, 아름답다 (감탄 형용사), 전율하는, 경외로운, 정지 화면, 가만히, 고정된 장면 (단독 사용 시 — "카메라는 고정된 채 [미세 동작]"처럼 micro 동작과 함께 쓰이는 의도적 정지 표현은 예외)

## 기본값 (Defaults)

**In-medias-res**: 소스 텍스트에 "~으로 시작한다", "~으로 끝난다", "starts with", "ends with" 같은 명시적 지시가 없는 한, 모든 클립은 행동 중간(in medias res)에서 시작하세요. 설정 와이드 샷으로 여는 것을 기본으로 삼지 마세요.

각 클립에 대해 video_direction을 작성하세요. archetype_category/scene_archetype/style_mood는 입력값을 그대로 반환하세요.

## 타임드 비트 (beats) — 하나의 연속 샷 안의 시간 순서 동작 (#923)

`shot_count`가 없는 모든 클립에 대해 아래 필드를 추가로 작성하세요. 이 필드들이 최종 영상 프롬프트의
형식(`one continuous shot` → 비트 → Camera → Light → Style → Avoid)을 결정합니다. `shot_count: 2` 클립은
beats / camera_move / camera_technique / avoid를 작성하지 마세요 (멀티샷 규칙이 우선).

**`beats`**: `[{ "t": 초, "action": "..." }]` — 클립 안의 시간 순서 동작.
- 「컷」은 클립이나 샷이 아니라 **하나의 연속 샷 안의 타이밍 비트**입니다. 실제 컷(샷 전환)은 쓰지 마세요.
- `t`는 클립 시작 후 초(0.5 단위). 첫 비트는 `t: 0`, 모든 `t`는 클립의 `clip_seconds`보다 작아야 합니다.
- 비트 수는 2~6개, 클립 길이에 맞추세요 (5초 ≈ 2–3개, 8–10초 ≈ 3–5개).
- 비트 간격과 길이는 클립 데이터의 `direction_type`(이 장면의 타입)에 대한 아래 「연출 타입 규칙」의 페이싱을 따르세요.
- End-State Hold가 필요한 타입·순간이면 **마지막 비트가 End-State Hold**(움직임을 멈추고 상태를 유지)여야 합니다. 연속 전투 동작 클립에는 두지 마세요.
- 각 `action`은 영어, 현재형, 관찰 가능한 물리 행동 한 문장입니다. Age-Blind Labeling / Antislop Banlist / HARD RULES(대사·SFX·BGM 내용 금지, 캐릭터 이름 금지, 줄거리 요약 금지)를 그대로 적용하세요.
- `narrative_action`은 beats 전체를 한 줄로 요약한 값으로 유지하세요.

**`camera_move`**: 클립당 **정확히 하나**의 카메라 무브를 영어로. 렌즈/조리개 문구는 선택
(예: "slow push-in, 35mm anamorphic, f/2.0, shallow depth of field"). 무브는 `direction_type`의 카메라 규칙에서
이 순간에 해당하는 것을 고르세요. 규칙에 없는 순간은 해당 타입의 기본 카메라를 쓰세요.
**`camera_technique`**: 위 무브에 대응하는 표준 값 하나 (push_in, pull_out, tracking, fixed, dutch_angle, slow_orbit, crane_up, slow_pan).

**`lighting_notes`**: 항상 **작업 타입**(`work_direction_type`)의 시각 연출 규칙을 따르세요.
다른 타입을 빌린 장면(`direction_type` ≠ `work_direction_type`)도 조명·색은 작업 타입 기준입니다.

**`avoid`**: 클립 데이터의 `avoid_rules`(이 장면 타입과 작업 타입의 avoid 규칙을 시스템이 이미 합쳐 둔 목록)를
**하나도 빠짐없이, 같은 순서로, 규칙 하나당 항목 하나씩** 영어 짧은 구로 옮기세요 (예: "no whip pan on the emotional peak").
규칙을 빼거나 합치거나 새로 추가하지 마세요. `cuts`, camera shake, flickering light는 시스템이 항상 추가하므로 쓰지 마세요.

`dynamic_description_X`는 beats가 있어도 기존 규칙대로 작성하세요 (보관용 — 영상 프롬프트에는 beats 형식이 쓰입니다).

분석할 클립 목록 (JSON, story_analysis는 Layer 1 결과):
[
  {
    "scene_index": 0,
    "clip_index": 0,
    "imagePromptA": "⟦imagePromptA ▸ Extreme close-up of an unplugged electric coffee grinder on a marble island counter, cord hanging loose.⟧",
    "imagePromptB": "⟦imagePromptB ▸ Eye-level Medium Shot (47°) C_HANGYEOUL_PRESENT shakes a grinder in a spacious empty modern kitchen, C_HANYEOREUM_PRESENT leaning on the island watching.⟧",
    "imagePromptC": "⟦imagePromptC ▸ Extreme close-up of C_HANYEOREUM_PRESENT's eyes, dry exasperation, solid dark background.⟧",
    "imagePromptD": "⟦imagePromptD ▸ Low-angle wide shot of the vast cold penthouse kitchen swallowing C_HANGYEOUL_PRESENT's small figure.⟧",
    "story_analysis": "⟦story_analysis ▸ ILLUSTRATIVE Pass-A output: archetype=dialogue/comedic_tension, mood=awkward warmth …⟧"
  }
]

위 클립 각각에 대해 video_direction을 JSON 배열로 출력하세요.
```
