# 트레일러 비주얼 스타일팩 — 2개 → 6개 확장안

Source: `visualstylepromptsen.md` (미쓰릴 비주얼 스타일 프롬프트, 35개 원본 프롬프트) 중에서
실사용 가능성·검증 상태·장르 커버리지를 기준으로 6개를 선정/정리했습니다.

기존 앱 기본값(`2D Anime, High Quality, Cinematic Lighting` / `2020 Japanese Anime Style, Pastel Color`)과
겹치지 않으면서, 로맨스판타지 웹소설 트레일러라는 핵심 유스케이스를 우선하고 장르 폭을 넓히는 방향으로 골랐습니다.

각 항목은 `id` / `label` / `description` / `stylePrompt`(원문 영어 프롬프트 그대로) / `status`(검증 상태) 형식이라
로컬 세션에서 `styleConfig.ts`의 `GuidedStyleConfig` 형태로 바로 옮호겨 붙일 수 있습니다.

---

## Pack 1. Crimson Gothic Romance Fantasy
- **id (제안)**: `pack-crimson-gothic`
- **원본 id**: `higgs-01`
- **status**: ✅ Higgsfield 검증 완료 — 어둡고 몽환적인 톤으로 나오는 경향 있음
- **description**: 고급 로맨스판타지 애니메이션. 진홍/검정 레이스의 고딕 로맨스 무드, 고정 캐릭터(붉은 단발 여성) 얼굴/의상 일관성 유지용.
- **stylePrompt**:
  > Maintain the same high-end romance fantasy anime illustration style and character design consistently across all frames. The character is an elegant adult woman with a short red bob haircut, soft layered strands, cool violet-gray eyes, pale luminous skin, and a calm, subtly alluring expression. She has delicate East Asian anime facial proportions, a slim neck, refined shoulders, and a graceful feminine presence. She wears a luxurious dark crimson fantasy dress with black lace trim, jewel accents, ornate gothic-romance details, and elegant accessories such as a lace choker and refined drop earrings. Keep the costume rich, decorative, and aristocratic, but balanced so the face remains the main focus. Use a premium polished 2D anime illustration style with extremely fine clean linework, detailed eyes, softly glossy hair, luminous skin, refined facial rendering, and high-detail decorative costume textures. Combine soft painterly shading with clean anime rendering. Keep the result elegant, romantic, dramatic, and visually rich. Use warm glowing indoor light mixed with a soft dreamy fantasy atmosphere. Add subtle sparkles, soft bokeh-like light, gentle rim light around the hair, and a luxurious high-end romance-fantasy mood. The palette should emphasize deep crimson, black lace, muted violet-gray, soft gold highlights, and warm blush skin tones. Preserve the same face, hairstyle, eye color, hair color, costume design, shading style, line quality, lighting mood, and color grading consistently throughout the shot. Do not shift into 3D CGI, flat cel shading, photorealistic live-action, simplified cartoon rendering, or generic anime style.

---

## Pack 2. Moonlit Romance-Fantasy Webnovel Cover
- **id (제안)**: `pack-moonlit-romance`
- **원본 id**: `higgs-02`
- **status**: ✅ Higgsfield 검증 완료
- **description**: 웹소설 표지 느낌의 차분하고 시네마틱한 달빛 톤. 쿨톤(블루/바이올렛/네이비/실버) 팔레트, 감정을 절제한 우아한 무드.
- **stylePrompt**:
  > Maintain a luxurious romance-fantasy illustration style consistently across all frames. Use refined East Asian anime-inspired character rendering with delicate clean linework, elegant facial proportions, clear luminous skin, softly glossy flowing hair, and detailed but controlled eyes. Keep the rendering polished, graceful, and emotionally restrained. Use soft cinematic moonlit lighting with cool blue, violet, deep navy, silver, and muted crimson tones. Preserve gentle rim light, subtle reflected light, soft atmospheric glow, and a premium illustrated finish. The image style should feel like a high-end romance fantasy webnovel cover: elegant, dreamy, dramatic, slightly melancholic, and visually rich, with clean character focus and softly painterly background treatment. Keep shading smooth and refined, with soft transitions rather than flat cel shading. Preserve a premium 2D illustrated look, not photorealistic and not 3D. Maintain style consistency across the entire shot, including line quality, facial rendering, hair treatment, shading, lighting mood, and color grading.

---

## Pack 3. Korean Romance-Fantasy Webtoon (스타일 전이 전용)
- **id (제안)**: `pack-krw-webtoon-transfer`
- **원본 id**: `higgs-03`
- **status**: ✅ Higgsfield 검증 완료 — ⚠️ 렌더링 스타일만 전이, 고정 캐릭터 디자인 없음
- **description**: 한국 로맨스판타지 웹툰 특유의 깔끔한 선화 + 셀셰이딩/그라데이션 혼합. 캐릭터 디자인은 매번 새로 생성(고정 얼굴 없음) — 여러 캐릭터/장면에 두루 쓰기 좋음.
- **stylePrompt**:
  > Visual Style: Maintain a refined Korean romance-fantasy 2D webtoon animation style consistently across all frames. Use clean, precise linework, polished cel shading blended with soft gradients, refined adult anime-style facial proportions, clear expressive eyes, finely layered hair strands, and detailed fabric rendering. Keep crisp character silhouettes, smooth tonal transitions, controlled highlights, and sophisticated contrast. Use delicate silver rim light along the hair, face contour, shoulders, and silhouette, with soft frontal fill light to keep facial features and expressions clear. Maintain an elegant, dreamy, romantic, premium visual mood with the polished finish of a high-end Korean romance-fantasy webtoon. Preserve the same line quality, facial rendering, eye treatment, hair rendering, cel-shading balance, gradient treatment, contrast, and lighting language throughout the entire shot. Transfer only the visual rendering style. Do not inherit any specific character design, hairstyle, costume, props, architecture, background, pose, or composition. Avoid photorealism, 3D CGI, thick outlines, chibi proportions, plastic skin, rough painterly rendering, flat low-detail cel shading, or generic anime rendering.

---

## Pack 4. Cinematic 2D (범용 · 오리지널)
- **id (제안)**: `pack-cinematic-2d`
- **원본 id**: `higgs-04` (동일 계열: 카탈로그 `cat-a-01-cinematic-2d`)
- **status**: ✅ Higgsfield 검증 완료 — 특정 IP/캐릭터 레퍼런스 없는 범용 스타일
- **description**: 로맨스판타지가 아닌 일반 장르(액션/일상/스릴러 등) 트레일러에 두루 쓸 수 있는 오리지널 시네마틱 2D. 장르 제약이 적어 "기본값 다음으로 무난한 선택지"로 배치하기 좋음.
- **stylePrompt**:
  > Visual style: Original cinematic 2D animation with clean expressive linework, softly layered shading, detailed illustrated backgrounds, natural character proportions, delicate hair and fabric texture, refined seasonal colors, atmospheric depth, and natural directional lighting. Use subtle edge highlights, soft contact shadows, and clear visual separation between the character and environment. Maintain a completely original visual identity without referencing any existing artist, studio, film, series, franchise, or character.

---

## Pack 5. Korean Webtoon Flat Color (라인웹툰/카카오페이지 연재체)
- **id (제안)**: `pack-webtoon-flat-color`
- **원본 id**: `nb-pack2-webtoon-flat`
- **status**: ⚠️ Nano Banana에서만 검증됨 — Higgsfield/미쓰릴 실제 파이프라인에서 재검증 필요
- **description**: 연재 웹툰 특유의 깔끔한 벡터형 선화, 플랫 컬러 블록, 최소한의 그라데이션. 무거운 셀 음영 없이 밝고 선명한 톤.
- **stylePrompt**:
  > STYLE: Korean webtoon flat-color illustration, clean vector-like linework, minimal gradient shading, bold flat color blocks, vertical-scroll panel composition sensibility, crisp outlines, soft ambient occlusion only (no heavy cel shadow bands), bright saturated but tasteful romance-fantasy palette

---

## Pack 6. Dark Storybook Fantasy (다크 판타지 톤)
- **id (제안)**: `pack-dark-storybook-fantasy`
- **원본 id**: `cat-d-20-dark-storybook-fantasy`
- **status**: ⚠️ Nano Banana / GPT 계열에서 사용된 카탈로그 항목 — Higgsfield/미쓰릴 재검증 필요
- **description**: 어둡고 신비로운 판타지물, 복수극/스릴러 계열 트레일러용. 채도를 낮춘 팔레트에 국소적으로 빛나는 포인트 조명, 짙은 대기감.
- **stylePrompt**:
  > Create a cinematic dark-storybook fantasy style with richly textured surfaces, mysterious stylized forms, restrained desaturated colors, deep atmospheric shadows, and selective luminous accents. Use soft volumetric light, layered haze, tactile detail, expressive silhouettes, and elegant fantasy atmosphere while preserving warmth and visual readability.

---

## 선정 기준 요약

| Pack | 장르 결 | 검증 상태 | 캐릭터 고정 |
|---|---|---|---|
| 1. Crimson Gothic Romance Fantasy | 로맨스판타지 · 고딕 | Higgsfield 검증 | O (고정 캐릭터) |
| 2. Moonlit Romance-Fantasy | 로맨스판타지 · 차분/멜랑콜리 | Higgsfield 검증 | X (스타일만) |
| 3. Korean RF Webtoon (전이) | 로맨스판타지 · 한국 웹툰체 | Higgsfield 검증 | X (스타일 전이 전용) |
| 4. Cinematic 2D (범용) | 전 장르 범용 | Higgsfield 검증 | X |
| 5. Webtoon Flat Color | 연재 웹툰체 · 전 장르 | ⚠️ 재검증 필요 | X |
| 6. Dark Storybook Fantasy | 다크판타지/스릴러 | ⚠️ 재검증 필요 | X |

**참고**: 1~4는 Higgsfield 기준으로는 이미 검증됐지만, 미쓰릴 실제 렌더러(백엔드 이미지 프로바이더)에서
1장씩 테스트 생성 후 확정하는 걸 권장합니다. 5~6은 Nano Banana에서만 검증된 상태라 우선순위를 낮춰뒀습니다.

## 코드 반영 시 참고 (로컬 세션용 메모)
- 기존 스타일 프리셋은 `src/components/Mithril/Studio/styleConfig.ts`의 `GUIDED_STYLES` / `GUIDED_STYLE_ORDER`에 있음 (현재 16개 프리셋, 이번 6개와는 별개 목록).
- "트레일러 클릭 후 나오는 2개 선택지"는 `src/components/Mithril/CreateProjectPage.tsx`의 `CATEGORY_VARIANTS['webnovel-trailer']` (General / NSFW) — 이건 등급 구분이라 이번 스타일팩과는 목적이 다름.
- 실제로 "비주얼 스타일팩 6개"를 어느 화면에 노출할지(예: 트레일러 카테고리 전용 스타일 스텝 신설 vs. 기존 `StyleDesignStep`에 추가)는 로컬 세션에서 UI 붙일 위치를 다시 정해야 함.
