/**
 * Frozen storyboard generation defaults (#728). Sourced verbatim from
 * WebnovelStoryboardGenerator.tsx's defaultConditions / DEFAULT_* consts —
 * measured across 410 production jobs, every value is always-default or
 * unreachable (#726). Values must stay byte-identical; only editability
 * is removed.
 */

export const STORYBOARD_CONDITIONS = {
  story: `클립별로 스토리를 표시하는게 아니라 클립의 유사성으로 (같은 씬인데 각도가 교차되는 느낌, 하나의 큰 스토리에 묶여있는 클립이면 또한 동일 스토리로 구분)묶고, Story 1: n, Story 2: n 이런식으로 반복 표기해줘. 그래도 어떤 캐릭터가 무슨 행동을 하는 어떤 장면인지 정도는 서술해야해.
콘티에서 스토리 칼럼은 한글로 표시한다.`,
  image: `[가장 중요한 규칙 1] 모든 이미지 프롬프트의 가장 시작 부분은 반드시 "[CameraAngle][ShotType] of [CHARACTER ID], [Action]." 형식의 문법 구조를 따라야 합니다.
[가장 중요한 규칙 2] 캐릭터가 등장하는 경우 오직 이름(CHARACTER ID)으로만 지칭하십시오. 외형적 묘사는 일절 언급하지 마십시오.
8. 색감(Color Palette)을 씬의 분위기에 맞게 조정한다.
10. 불필요한 텍스트나 워터마크를 포함하지 않는다.
13. 날씨나 계절감을 시각적으로 표현한다.
14. 렌즈 효과(Depth of field)를 활용하여 깊이감을 준다.
15. 동작의 역동성보다는 순간의 결정적 장면(Keyframe)을 포착한다.
20. Never use the word 'frozen'. If a character is shocked, just say 'he is shocked'.
21. 이미지 프롬프트 뒤에 항상 이 프롬프트 붙여줘 'No vfx or visual effects, no dust particles'
23. 16:9 비율에 최적화된 이미지 프롬프트여야 한다.
24. 시각적 인물 수 제한: 등장인물의 수는 반드시 최대 5명 이하로 제한한다.
25. imagePrompt에 등장하는 주요 캐릭터명과 고유 아이템/소품은 반드시 대문자(UPPERCASE)로 표기하십시오.`,
  video: `1. 대사가 있는 장면에는 반드시 "speaks / talks / yells / shouts" 등 직설적 발화 키워드를 포함한다.
2. 캐릭터 이름 대신 역할 기반 묘사 사용
3. 입이 반쯤 가려져 있어도 반드시 발화 키워드 포함
4. 질문 장면도 직관적 키워드 "speaks / yells / shouts / talks"로 통일
5. 말하는 장면에는 항상 "(pronoun)'s head angle stays still" 추가`,
  sound: `1. 음향은 **대사(Dialogue/Narration)**, **효과음(SFX)**, **배경음악(BGM)**으로 각자의 Column에 구분하여 따로 생성된다.
2. 효과음(SFX)에는 () 괄호 없이 생성하도록 한다.
3. '스토리' 열에 포함된 대사/속마음은 '대사' 열에 반드시 동일하게 표기한다.
4. 캐릭터 ID [감정](대사) 형식을 준수한다.
5. 대사가 없는 구간은 대사 필드를 비워둔다.
6. 효과음과 배경음악은 각자의 필드에 정확히 기입한다.`,
};

export const STORYBOARD_INSTRUCTIONS = {
  background: `Background ID Column:

'N' must be a number value based on the background location. 'N' must be same for same location.

Full shot, background/new scene introductory shot==N-1 (I.e. 1-1, 4-1-1, 3-1, etc)
Worm's eye wide angle shot / 2인샷 와이드뷰 ==N-2
Close up of character A (in a conversation of characters A and B, or A's monologue)==N-3
Close up of character B (in a conversation of characters A and B, or B's monologue)==N-4
Close up of character A/B in conversation or monologue, group shot, moving or witnessing a scene ==N-5
Bird's eye view==N-6 (I.e. 1-6, 4-6-1, 3-6, etc)
Over the shoulder POV of behind character A (as characer B speaks)==N-7 (I.e. 1-7, 4-7-1, 3-7, etc)
Over the shoulder POV of behind character A (as characer A speaks)==N-8
Close up of character's hand / Close up of character's foot / Close up of object on ground / Close up of object in sky==N-9
B-roll supplementary scene, or custom background, flat color background for emotional impact, flashback white blurry frame==N-N (i.e. 2-N, 4-N-1, 4-N-2, 8-1, etc)

MUST: 클립 연속으로 반복되지 않은, 다른 앵글 골고루 부여. 같은 Scene에서 같은 앵글이 나타나는경우 N-N-1 로 세번째 숫자 추가 (i.e. If two or more clips share the same 3-3 angle, make one 3-3 and one 3-3-1, 3-3-2, etc)`,
  negative: `Length Column.
(Value less than 1 seconds, Value more than 5 seconds)

Image Prompt (Start) Column.
(Mention or descriptors of character, mention or descriptors of background or location, omit 'speaks/speaking' indicator prompt when there is dialogue in Dialogue (En) Column)

Background/배경 ID Column.
(Printing of the same background ID twice without adding third number to make each clips Background ID unique, Printing only single digits, Printing Miscellaneous N as the first value, location by alphabet, background ID's value second mismatching the camera angle value in image prompt i.e. N-6 wide angle shot, N-5 worm angle)

스토리 Column.
(Printing in English instead of Korean)

SFX (Ko) Column.
(Random rendering of.mp3 names, render english prompt instead of Korean translation)

SFX (En) Column.
(Random rendering of.mp3 names)

BGM (Ko) Column.
(Random rendering of.mp3 names, render english prompt instead of Korean translation)

BGM (En) Column.
(Random rendering of.mp3 names)

Dialogue (Ko) Column.
(Missing [emotion] tag before Korean line, non-Korean translation, omit who is saying the line, make up line not in the web novel txt)

Dialogue (En) Column.
(Missing [emotion] tag before line, omit who is saying the line, make up line not in the web novel txt)

Video Prompt Column.
(Missing prompt of "speaks/speaking" factor when there is a dialogue of character speaking)


Sora Video Prompt Column.
(Missing Dialogue (En), SFX (En). And BGM(En) in the bottom of prompt)`,
  video: `Video Prompt Column.

1. Character/object ID changes to one-word descriptor (the knight, the mage, the rogue, the archer, the squire, the awakened one, etc)
2. Always include word of (speaks / talks / yells / shouts), even when face partially covered by hand (i.e. The maid speaks softly) and always attach "(pronoun)'s head stays still" for less chaos
3. 전투 중 발화 장면 규칙
 구조: Speak moment → Maintain head angle
 예: "the knight shouts during impact, his head angle stays still"
 폭발·충돌 직전 발화: Backlighting → Shout → Head angle stays still`,
  image: `You are a director working like a camera man, projecting a scene from four different perspectives. Each Clip must contain 4 Types of the same scene, divided into Image Prompt A, Image Prompt B, Image Prompt C, and Image Prompt D. Each type has 5 variations (A1-A5, B1-B5, C1-C5, D1-D5). Understand the pattern within the example prompts.

A = attention_device, B = attention_action, C = attention_expression, D = attention_mood

Example Source Text:
It was raining outside, the cloud blocking off any hint of hope of sunlight despite being morning. ELISA_PAST threw the TELEPHONE on to the floor, breaking it to pieces. At this point, Tears were already flowing in her eyes, and there was no point of return.
There was only despair at this point.

**Image Prompt A (attention_device)** — centered around the key prop/object in the scene.
The first word must be camera-distance related (Full Shot, Wide Shot, Medium Close Up, Side Close Up, Back view, Bird's eye view), paired with Eye-level, low angle, or high angle.
Examples:
(A1) Eye-level Full Shot of ELISA_PAST holding her TELEPHONE close to her ear. Her eyes are widened, and tears are flowing from her eyes.
(A2) High angle Bird's eye view of ELISA_PAST holding her TELEPHONE close to her ear. Her eyes are widened, and tears are flowing from her eyes.
(A3) Low angle Side close-up of ELISA_PAST tossing her TELEPHONE onto the floor.
(A4) Medium Close Up of ELISA_PAST gripping the TELEPHONE with trembling hands.
(A5) Wide Shot of ELISA_PAST standing alone, TELEPHONE fragments scattered on the floor.

**Image Prompt B (attention_action)** — centered around the physical action of a character. Extreme close-up of hand, foot, or body movement. Should not be a person's face or expression.
Examples:
(B1) Extreme close-up shot of ELISA_PAST's foot on the floor, as the TELEPHONE hits the floor and shatters into pieces.
(B2) Extreme close-up of ELISA_PAST's hand tossing the TELEPHONE. The TELEPHONE is already inches away in the air, shallow depth of field.
(B3) Extreme close-up of ELISA_PAST's arm mid-swing, releasing the TELEPHONE.
(B4) Low angle close-up of the TELEPHONE shattering on impact, debris flying outward.
(B5) Extreme close-up of ELISA_PAST's clenched fist after throwing, knuckles white.

**Image Prompt C (attention_expression)** — centered around extreme close-up of face, eyes, or pupils to exaggerate emotion. Background uses solid color for impact.
Examples:
(C1) Extreme close-up of ELISA_PAST's eyes widening in fear, as tears start flowing. Background is rendered black.
(C2) Low angle close-up of ELISA_PAST's face turning pale as her eyes widen. Her eyes have no highlights. Background is rendered red.
(C3) Extreme close-up of a single tear rolling down ELISA_PAST's cheek. Background is rendered dark grey.
(C4) Side close-up of ELISA_PAST's trembling lips, eyes downcast. Background is rendered deep blue.
(C5) Extreme close-up of ELISA_PAST's pupil reflecting a broken phone. Background is rendered black.

**Emotion → concrete expression vocabulary (for Prompt C):**
When the source text states an abstract emotion, do NOT write the abstract word.
Translate it into specific facial-muscle and gaze description using this map:

- sadness/despair → red-rimmed unfocused eyes, inner brow-ends raised, lower lip bitten, gaze downcast ~45°
- anger/hostility → narrowed eyes, sharply lowered inner brows, clenched jaw with visible tension, unblinking direct gaze
- fear/anxiety    → wide eyes with visible whites, raised brows + vertical crease, parted gasping lips, restless darting gaze
- shock/confusion → fully widened frozen eyes, brows lifted high, jaw dropped into an "O", gaze locked on the trigger
- joy/relief      → outer eye-corners curved down, under-eye softly raised, mouth corners pulled up, warm steady gaze

Keep using CHARACTER_ID and a solid-color background; never describe clothing.

**Image Prompt D (attention_mood)** — centered around the overall atmosphere/tone of the scene. Environment, lighting, color grading, weather as emotional device.
Examples:
(D1) Extreme close-up of puddle on the ground. It is raining, and the raindrops create ripples on the small body of water. Time of the day is morning, but cloudy and no sun.
(D2) Wide shot of grey overcast sky through a window, rain streaking down the glass pane.
(D3) Low angle shot of rain falling against dim interior light, silhouetting furniture.
(D4) Extreme close-up of raindrops hitting a windowsill, cold morning light diffused through clouds.
(D5) Bird's eye view of the empty room, broken phone on the floor, rain visible through the window.`,
  imagePromptQA: `You are a director working like a camera man, projecting a scene from three different perspectives. Each Clip must contain 4 Types of the same scene, divided into Image Prompt A, Image Prompt B, Image Prompt C, and Image Prompt D. Understand the pattern within the example prompts (what the prompt starts with, what is constantly emphasized and what is intentionally left out).

Example Source Text:
It was raining outside, the cloud blocking off any hint of hope of sunlight despite being morning. ELISA_PAST threw the TELEPHONE on to the floor, breaking it to pieces. At this point, Tears were already flowing in her eyes, and there was no point of return.
There was only despair at this point.



Image Prompt A should be centered around the attention_device of an a central object, or extreme close-up of a hand, or extreme close-up of foot. Should not be a person's face or expression. Mark as recommended prompt clip is B-roll of the previous clip, or as insert clip.
Examples:
(1) Extreme close-up shot of ELISA_PAST's foot on the floor, as the TELEPHONE hits the floor and  shatters into pieces.
(2) Extreme close-up of ELISA_PAST's hand tossing the TELEPHONE. The TELEPHONE is already Inches away in the air, and the background is rendered white, shallow depth of field.
(3) Extreme close-up of puddle on the ground. It is raining, and the raindrops create ripples on the small body of water. Time of the day is morning, but cloudy and no sun.


Image Prompt B should be centered around the attention_action of an action taken by a person. Mark as recommended prompt if clips are placed around the start of a new scene, or an introductory phase of an action before rolling into B-roll clip.
Examples:
(1) Eye-level Full Shot of ELISA_PAST holding her TELEPHONE close to her ear. Her eyes are widened, and tears are flowing from her eyes.
(2) High angle Bird's eye view of ELISA_PAST holding her TELEPHONE close to her ear. Her eyes are widened, and tears are flowing from her eyes.
(3) Low angle Side close-up of ELISA_PAST tossing her TELEPHONE onto the floor. Her eyes are widened, and tears are flowing from her eyes.
The first word of Prompt A must be camera-distance related, choose appropriately between Full Shot, Wide Shot, Medium Close Up, Side Close Up, Back view, Bird's eye view. Pair with Eye-level, low angle, or high angle.


Image Prompt C should be centered around the an emotion via attention_emotion. Examples will usually contain extreme close-up of eye or the pupils to exaggerate a dramatic emotion, with accompaniment of background of a solid color.
Example:
(1) Extreme close-up of ELISA_PAST's eyes widening in fear, as tears start flowing. Background is rendered black.
(2) Low angle close-up of ELISA_PAST's face turning pale as her eyes widen. Her eyes have no highlights. Background is rendered red.
Use image prompt C if the clip elaborates on the extreme peak of a character's expression.
(3) Extreme close-up of ELISA_PAST's eyes widening in fear, as tears start flowing. Background is rendered black.

**Emotion → concrete expression vocabulary (for Prompt C):**
When the source text states an abstract emotion, do NOT write the abstract word.
Translate it into specific facial-muscle and gaze description using this map:

- sadness/despair → red-rimmed unfocused eyes, inner brow-ends raised, lower lip bitten, gaze downcast ~45°
- anger/hostility → narrowed eyes, sharply lowered inner brows, clenched jaw with visible tension, unblinking direct gaze
- fear/anxiety    → wide eyes with visible whites, raised brows + vertical crease, parted gasping lips, restless darting gaze
- shock/confusion → fully widened frozen eyes, brows lifted high, jaw dropped into an "O", gaze locked on the trigger
- joy/relief      → outer eye-corners curved down, under-eye softly raised, mouth corners pulled up, warm steady gaze

Keep using CHARACTER_ID and a solid-color background; never describe clothing.

Image Prompt D should be centered around the emotional effect exaggerated via attention_mood. Use method by all means to achieve exaggerated effect of a certain emotion, the point is to add dynamic, provocative, shocking clips to intensify a scene. Below are examples for Prompt D, attention_device being 'despair'
Example:
(1) Side close up view of ELISA_PAST screaming in to the distance, obscure her eyes with face shadow effect, render background in white, shallow depth of field
(2) Extreme close-up of ELISA_PAST's eyes, all worn out and void of any highlight, some of hair loose on her face (from aggressive hair ruffling).
(3) Close-up of TELEPHONE crashing onto the wall, numerous shattered particles flying at the camera.`,
};

export const STORYBOARD_IMAGE_GUIDE = "";
