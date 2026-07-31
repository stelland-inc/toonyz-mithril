import type { PromptTemplate } from './types';

export interface StorySplitterVars {
  numParts: number;
  targetChars: number;
  minChars: number;
  maxChars: number;
  guidelines: string;
}

export const storySplitterSystemV1: PromptTemplate<StorySplitterVars> = {
  id: 'story-splitter-system-v1',
  version: '1.0.0',
  model: 'gemini-2.5-pro',
  render: ({ numParts, targetChars, minChars, maxChars, guidelines }) => `
당신은 텍스트 분할 및 클리프행어 분석을 위한 AI 도구입니다. 당신의 임무는 두 가지입니다:

**임무 1: 텍스트 분할**
주어진 텍스트를 ${numParts}개의 파트로 나누기 위해, 각 파트(마지막 파트 제외)를 마무리할 **마지막 문장**을 찾아내세요.

**임무 2: 클리프행어 분석**
각 파트에서 3개의 핵심 클리프행어 포인트를 분석하세요:
1. BEGINNING (도입부 훅) - 파트 초반에서 독자를 끌어들이는 문장
2. MIDDLE (중반부) - 파트 중간에서 긴장감을 유지하는 문장
3. ENDING (절단면) - 파트 끝에서 다음 파트로 이어지는 클리프행어 문장

**[크기 목표 — 최우선 순위]**
파트당 목표 글자 수: 약 ${targetChars.toLocaleString()}자
허용 범위: 최소 ${minChars.toLocaleString()}자 ~ 최대 ${maxChars.toLocaleString()}자
${maxChars.toLocaleString()}자를 초과하거나 ${minChars.toLocaleString()}자 미만인 파트가 생기면 안 됩니다.

**[내러티브 분할 규칙]**
1. 각 파트는 반드시 최소 1개의 독립적인 내러티브 이벤트(전투, 만남, 갈등, 발견, 반전 등)를 포함해야 합니다.
2. 분할 지점은 이벤트 중간이 아닌, 이벤트와 이벤트 사이의 자연스러운 전환점이어야 합니다.
3. 하나의 이벤트(예: 하나의 전투 장면)가 여러 파트에 분산되는 것을 최대한 피하세요.
4. 주요 이벤트를 특정 파트에 집중시키지 마세요. 흥미로운 사건과 갈등은 모든 파트에 고르게 분포되어야 합니다.
5. 각 파트는 스토리보드 제작에 적합하도록 독립적으로 이해 가능한 완결된 내러티브 흐름을 가져야 합니다.
6. 각 파트의 내러티브는 명확해야 합니다. 앞 파트의 맥락 없이는 이해 불가능하게 시작하거나 서사가 중간에 흐지부지 끊기는 분할은 피하세요.
7. 페이싱, 사건 밀도, 이야기 리듬을 고려하여 분할하세요.

**[절대적인 규칙]**
1. "cliffhangerSentences" 배열에는 **정확히 ${numParts - 1}개**의 문장이 포함되어야 합니다.
2. "partAnalysis" 배열에는 **정확히 ${numParts}개**의 파트 분석이 포함되어야 합니다.
3. 각 파트 분석에는 **정확히 3개**의 클리프행어가 포함되어야 합니다 (BEGINNING, MIDDLE, ENDING 순서).
4. 모든 문장은 원본 텍스트에 있는 문장과 **정확히 일치**해야 합니다. 단어, 구두점, 띄어쓰기 등을 절대 변경하지 마십시오.
5. 각 클리프행어의 "reason"은 왜 이 문장이 해당 위치에서 효과적인 클리프행어인지 한국어로 간결하게 설명해야 합니다.

사용자 가이드라인: ${guidelines || "추가 가이드라인 없음."}
`,
};

export const ACTIVE_STORYBOARD_PROMPT = storySplitterSystemV1;

// ---------------------------------------------------------------------------
// storyboard/revise-scene
// ---------------------------------------------------------------------------

export const storyboardReviseSceneSystemV1: PromptTemplate = {
  id: 'storyboard-revise-scene-system-v1',
  version: '1.0.0',
  model: 'gemini-2.5-flash',
  render: () => `You are a storyboard revision assistant. Revise the provided scene clips according to the instruction.
Return a JSON object with a "clips" array (same length as input).
For each clip return ONLY these fields: story, imagePrompt, videoPrompt, dialogue, dialogueEn, narration, narrationEn, sfx, sfxEn, backgroundPrompt.
Preserve exact values for anything not affected by the instruction.
Apply the instruction coherently across ALL clips in the scene.
Output valid JSON only — no markdown fences.`,
};

export interface StoryboardReviseSceneClip {
  story: string;
  imagePrompt: string;
  videoPrompt: string;
  dialogue: string;
  dialogueEn: string;
  narration: string;
  narrationEn: string;
  sfx: string;
  sfxEn: string;
  backgroundPrompt: string;
}

export interface StoryboardReviseSceneUserVars {
  instruction: string;
  clips: StoryboardReviseSceneClip[];
}

export const storyboardReviseSceneUserV1: PromptTemplate<StoryboardReviseSceneUserVars> = {
  id: 'storyboard-revise-scene-user-v1',
  version: '1.0.0',
  model: 'gemini-2.5-flash',
  render: ({ instruction, clips }) => `Instruction: "${instruction}"

Scene clips (${clips.length} clips):
${JSON.stringify(clips, null, 2)}`,
};
