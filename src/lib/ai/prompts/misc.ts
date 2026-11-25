import type { PromptTemplate } from './types';

// ---------------------------------------------------------------------------
// thumbnail/generate
// ---------------------------------------------------------------------------

export interface ThumbnailPromptVars {
  sceneTitle: string;
  sceneContext: string;
  hasReference: boolean;
  customPrompt?: string;
}

export const thumbnailGenerateV1: PromptTemplate<ThumbnailPromptVars> = {
  id: 'thumbnail-generate-v1',
  version: '1.0.0',
  model: 'gemini-2.5-flash-image',
  render: ({ sceneTitle, sceneContext, hasReference, customPrompt }) => {
    if (customPrompt?.trim()) {
      return `${customPrompt.trim()}
${hasReference
  ? "Use the reference image as the base. Keep the same character identity, outfit, environment, palette, and overall art style. Do not invent a different person or setting."
  : "Create a clear, story-specific thumbnail based on the provided scene context. Avoid generic stock-like imagery."}
Format: eye-catching YouTube/SNS thumbnail composition with one clear focal subject.
IMPORTANT: Do not include any text, letters, words, titles, captions, or typography anywhere in the image.`;
    }

    return `Create a polished webnovel/video thumbnail image.
Title: ${sceneTitle || "Untitled Scene"}
Context:
${sceneContext}

Composition requirements:
- Use one dominant focal subject, preferably the main character's face or upper body
- Emotionally intense, expressive pose or expression
- High contrast, vivid and saturated colors
- Dynamic framing that creates curiosity and urgency
- Clean enough to read at small sizes (YouTube thumbnail scale)
- Avoid clutter, extra characters, or irrelevant objects unless the context explicitly needs them
- Prefer cinematic crop, readable silhouette, and dramatic lighting

${hasReference
  ? "Reference handling: use the reference image as the visual anchor. Preserve the same character identity, costume, hairstyle, location, and style. Improve composition for thumbnail readability, but do not change the underlying subject into something unrelated."
  : "No reference image is available, so infer the scene carefully from the context and keep the result specific rather than generic."}
IMPORTANT: Do not include any text, letters, words, titles, captions, or typography anywhere in the image.
Format: image only, no overlaid text.`;
  },
};

// ---------------------------------------------------------------------------
// nsfw-video/revise-prompt
// ---------------------------------------------------------------------------

export interface NsfwRevisePromptSystemVars {
  variant: "B" | "C";
}

export const nsfwRevisePromptSystemV1: PromptTemplate<NsfwRevisePromptSystemVars> = {
  id: 'nsfw-revise-prompt-system-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash',
  render: ({ variant }) => `You are a video prompt revision specialist working on an animated story.

The story has multiple clips. Each clip has been illustrated from different perspectives:
- Variant A: the primary camera angle — the original video prompt was written for this view
- Variant B / C: the same story moment, but from a different camera angle, distance, or attention focus

Your task: Revise the original video prompt so it accurately describes the action visible in the provided image (Variant ${variant}), keeping the same story event, characters, and narrative moment.

Rules:
1. Keep the same core action and story event happening in the scene
2. Change the camera framing, angle, and subject focus to match exactly what is shown in the image (e.g., close-up, wide shot, POV, over-the-shoulder, aerial, etc.)
3. Be specific — describe what the camera sees, not just the story
4. Keep it concise: one to two sentences, suitable for direct use as a video generation prompt
5. Return ONLY the revised prompt text — no explanation, no quotes, no labels`,
};

export interface NsfwRevisePromptUserVars {
  currentPrompt: string;
  variant: "B" | "C";
}

export const nsfwRevisePromptUserV1: PromptTemplate<NsfwRevisePromptUserVars> = {
  id: 'nsfw-revise-prompt-user-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash',
  render: ({ currentPrompt, variant }) =>
    `Original video prompt (written for Variant A):\n"${currentPrompt}"\n\nThe image above is Variant ${variant} — it depicts the same story moment but from a different perspective or with a different attention focus. Revise the video prompt to match this image while preserving the story action.`,
};

// ---------------------------------------------------------------------------
// split_start_end_frames
// ---------------------------------------------------------------------------

const _splitStartEndFramesMaster = `
    [마스터 프롬프트]
    다음 애니메이션 콘티의 이미지 프롬프트를 Vidu 영상 AI용 Start Frame과 End Frame으로 분리 및 재구성해줘.

    시간 흐름이 있는 장면(등장, 부상, 상승, 큰 동작 등)을 감지해서 분리하고, 정적인 장면이나 단순 대사 장면은 원래 프롬프트를 유지해.

    **[분리 규칙]**
    1. Start Frame: 아직 발생하지 않은 요소가 명확히 존재하지 않거나 시작 전 상태.
    2. End Frame: 해당 요소가 완전히 발생했거나 동작이 완료된 상태.
    3. 주어로 언급된 캐릭터 이름은 유지하되, 외모/의상 등 외적 묘사는 일절 삭제할 것 (디자인 유지 목적).
    4. Start -> End 사이의 변화가 논리적으로 연결되어야 함. 원래 프롬프트와 동일한 수준의 간결함 유지.
    5. 장소 및 배경(Location/Background)은 절대로 언급하지 말 것. 단, 앉아있거나 누워있는 큰 가구(bed, chair, table) 묘사는 허용.
    6. 반드시 영어 현재 시제(present tense)로 작성.
    7. **[카메라/구도 일치 필수]: End Frame은 Start Frame의 카메라 앵글, 구도, 촬영 방향을 반드시 동일하게 유지해야 합니다. 공간 정보가 일치해야 하므로 카메라가 갑자기 튀거나 회전하면 안 됩니다.**
    8. **[캐릭터 일관성]: Start Frame에 있던 캐릭터는 End Frame에도 있어야 하며, Start Frame에 없던 새로운 캐릭터가 End Frame에 갑자기 등장해서는 안 됩니다.**
    9. **[대문자 표기 및 일관성 (Capitalization & Consistency)]: Start와 End 프롬프트에 등장하는 주요 생명체(Characters, Mobs)와 아이템(Items)은 반드시 대문자(UPPERCASE)로 표기하십시오.**
       - **[Material Integration]:** 'glass BOTTLE' (X) -> 'GLASS_BOTTLE' (O).
       - **[Quantifiable Only]:** 셀 수 없는 명사(juice)는 대문자 금지. 셀 수 있는 사물만 대문자 ID 적용.
       - **[Crowd Exception]:** 일반 군중(crowd)은 대문자 금지.
       - **[No Punctuation]:** ID에 아포스트로피(')나 따옴표(") 금지.
    10. **[Naming Convention for Relations/Possessions]:** 소유격('s)을 사용하지 마십시오. 연관된 대상(무기, 탈것, 하인 등)은 언더바(_)를 사용하여 대문자로 표기하십시오. (예: KANIA'S SWORD -> KANIA_SWORD, AREL'S HORSE -> AREL_HORSE).
    11. **[No Visual Descriptors with Names]: Start/End 프롬프트에서 캐릭터 이름을 사용할 때, 외형적 묘사나 직함을 절대 붙이지 마십시오. (예: 'Princess KANIA' (X) -> 'KANIA' (O)).**
    12. **[Action Specifics]: 전투 시 무기 사용(KANIA swings KANIA_SWORD)이나 탑승(AREL rides AREL_HORSE) 등 구체적인 행위와 대상 ID를 명확히 유지하십시오.**

    **[제외 대상 (중요!)]**
    - 분리가 필요 없는 정적샷(Static shots), 클로즈업 대사 위주샷 등은 "startPrompt"에 원본을 **토씨 하나 바꾸지 말고 그대로** 전달하고 "endPrompt"는 null로 설정하세요.

    출력 형식은 반드시 유효한 JSON 배열이어야 하며, 각 객체는 "originalPrompt"와 "startPrompt", "endPrompt"를 가져야 합니다.
  `;

export const splitStartEndFramesV1: PromptTemplate = {
  id: 'split-start-end-frames-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: () => _splitStartEndFramesMaster,
};
