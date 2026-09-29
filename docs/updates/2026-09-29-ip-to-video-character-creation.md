# IP → Video 캐릭터 설정: 프롬프트 생성 + 불러오기, 영상 생성 이미지/텍스트 두 갈래

- 브랜치: `ui-ux-integration` (커밋 전 — 검토 후 커밋 예정)
- 이어지는 작업: [2026-09-28 IP → Video 재설계](2026-09-28-ip-to-video-redesign.md)에서 만든 "캐릭터 설정 → @멘션 비디오 생성" 2단계 구조를 그대로 두고, 그 안의 두 화면을 IP→영상 프로젝트에 맞게 다시 만들었다.

## 변경 배경

`character-setup` 단계는 `PropDesigner`를 그대로 재사용하고 있었는데, 이 컴포넌트는 원래 스토리보드 CSV에서 캐릭터/아이템 ID를 "감지"하는 워크플로우를 위해 만들어진 것이다. IP→영상은 스토리보드가 없으므로 이 감지 UI가 전혀 맞지 않았고(빈 "스토리보드 CSV 가져오기" 카드가 항상 떠 있는 등), 캐릭터를 추가하려면 빈 텍스트 ID를 입력해 AI가 역할/나이/성격을 지어내게 하는 우회적인 방법만 있었다.

사용자 요청은 명확했다: 캐릭터는 이미지 생성 프롬프트처럼 자유 텍스트로 직접 만들거나, 이미 있는(시리즈) 캐릭터를 불러와서 쓴다. 영상 생성도 "이미지를 먼저 만들고 그 이미지로 영상을 만드는" 경로와 "바로 텍스트로 영상을 만드는" 경로를 사용자가 고를 수 있어야 한다.

## 변경 사항

### 1. 캐릭터 설정 화면 (`src/components/Mithril/PropDesigner/index.tsx`)

`isIpToVideo`일 때만 적용되며, 다른 프로젝트 타입(스토리보드 기반)의 기존 동작은 전혀 건드리지 않았다.

- **프롬프트로 캐릭터 만들기**: 자유 텍스트 입력 + "캐릭터 생성" 버튼. `handleCreateCharacterFromPrompt(prompt)`가 새 Prop을 세션에 추가하고, `/api/generate_prop_sheet/generate-image`를 프롬프트 원문 그대로 호출해 이미지를 생성한 뒤 `handlePropOrchestratorUpdate`를 직접 호출해 완료 처리한다 — job-queue 경로(스토리보드 감지)와 동일한 완료 처리 함수를 재사용하므로, 기존에 구현된 "캐릭터 완성 → 아이템/배경 자동 생성" 연쇄가 프롬프트 생성 캐릭터에도 그대로 이어진다.
- **캐릭터 불러오기**: `currentProject.seriesId`가 있는 프로젝트에서만 노출되는 카드. 시리즈에 등록된 마스터 캐릭터를 썸네일 그리드로 보여주고, 클릭하면 `handleLoadMasterCharacterAsNewProp(master)`가 `buildMasterAppearanceSeed()`로 만든 설명과 `master.identitySheetRef`(있으면)를 그대로 써서 새 Prop을 즉시 세션에 추가한다 — 재생성 없이 바로 사용 가능.
- 기존 "스토리보드 CSV 가져오기" 빈 상태 카드, "전체 감지"/"모두 지우기" 버튼, `DetectionPanel`(ID 감지 사이드바)은 `isIpToVideo`일 때 전부 숨겼다.
- **발견하여 고친 버그**: 캐릭터/아이템 세션을 관리하는 `createSessionFromDetection`은 같은 카테고리(character/object)의 세션이 이미 있으면 그 세션의 `props` 배열을 통째로 새 배열로 교체한다 — 스토리보드 재감지 시 "새로 감지한 목록으로 갱신"하는 게 맞는 동작이기 때문이다. 하지만 프롬프트로 캐릭터를 한 명씩 추가하는 새 흐름에서 이 함수를 그대로 쓰면, 새 캐릭터를 만들 때마다 이전에 만든 캐릭터들이 전부 사라지는 문제가 있었다. `handleCreateCharacterFromPrompt`/`handleLoadMasterCharacterAsNewProp` 양쪽에서 기존 character 세션의 props를 먼저 읽어와 새 prop을 append한 배열을 넘기도록 수정해서 해결했다(브라우저에서 캐릭터 3개를 연속 생성해 전부 공존하는 것까지 확인).

### 2. 영상 생성 화면 (`src/components/Mithril/IpToVideo/IpVideoGenerator.tsx`)

`VideoEditTabs.tsx`의 모드 토글 패턴을 참고해 `mode: "text-to-video" | "image-to-video"` 상태를 추가했다.

- **바로 영상**: 기존 동작과 동일 — 프롬프트를 그대로 `submitJob()`에 전달.
- **이미지 → 영상**: 같은 프롬프트 아래 "1. 이미지 생성" 버튼이 추가로 뜬다. 클릭하면 `/api/generate_prop_sheet/generate-image`를 프롬프트 그대로 호출해 `aspect-ratio` CSS로 자리를 고정한 미리보기 영역에 결과를 보여준다(재생성 가능). 이미지가 준비되면 "2. 이 이미지로 영상 생성" 버튼이 나타나고, 같은 `submitJob()`에 생성된 이미지를 `imageUrl`로 실어 보낸다.
- `imageUrl`은 `data:` URI 그대로 넘기면 된다 — `/api/video/orchestrator/submit`이 이미 data URI를 감지해 S3에 업로드하고 CDN URL로 바꿔주는 로직(`resolveImageUrl`)을 갖고 있어서, 새 백엔드/API 작업이 전혀 필요 없었다.
- 이미지 → 영상 모드에서 방금 만든 이미지가 있으면, 기존 `@`-멘션으로 자동 매칭되는 캐릭터 이미지보다 우선 적용된다(사용자가 이 화면에서 명시적으로 준비한 이미지이므로).

### 3. i18n

`public/translations.csv`에 새 키 추가 후 `npm run i18n:generate`로 재생성(직접 `.generated.ts` 편집 금지 — 이 프로젝트의 기존 규칙):
`propdesigner_ip_create_prompt_*`, `propdesigner_ip_load_master_*`, `mithril_ip_mode_*`, `mithril_ip_step1_*`, `mithril_ip_step2_*`, `mithril_ip_generate_image`, `mithril_ip_regenerate_image`.

## 범위 밖으로 남긴 것

- 캐릭터 이름 자동 추출(현재는 프롬프트 앞 40자를 그대로 이름으로 씀) — LLM으로 짧은 이름을 뽑아내는 건 별도 API 호출이 필요해 이번 범위에서 제외.
- 이미지 → 영상에서 여러 장의 후보 이미지 중 고르게 하는 것(현재는 매번 새로 생성/덮어쓰기만 가능) — 요청 규모에 맞지 않아 제외.
- `docs/updates/2026-09-28-...` 문서에서 이미 "범위 밖"으로 남긴 항목들(다중 이미지 레퍼런스, 멘션 칩 렌더링)은 이번 변경에서도 그대로 범위 밖.

## 검증 상태

- `npx tsc --noEmit`: 수정한 두 파일(`PropDesigner/index.tsx`, `IpToVideo/IpVideoGenerator.tsx`) 모두 에러 없음(리포에 이미 있던, 이번 변경과 무관한 테스트 파일들의 `NextRequest`/`Request` 타입 불일치 에러는 그대로 남아 있음 — pre-existing).
- 브라우저 실사용 검증 완료(로컬 dev 서버 + 실제 Gemini 이미지 생성 API 호출):
  1. "프롬프트로 캐릭터 만들기"에 자유 텍스트를 입력하고 생성 → 이미지 포함 캐릭터 카드 생성 확인, 기존 캐릭터(REIA)/아이템(PISTOL) 유지 확인(세션 교체 버그 수정 후).
  2. 캐릭터 완성 후 아이템/배경 자동 연쇄 생성이 프롬프트 생성 캐릭터에도 정상적으로 이어지는 것 확인.
  3. 영상 생성 화면에서 "이미지 → 영상" 모드로 전환 → 1단계 이미지 생성(모델이 이미지를 못 만드는 일시적 오류가 1회 있었으나 기존 라우트의 알려진 flakiness이고 재시도로 정상 처리, 에러 UI 정상 표시 확인) → 이미지 미리보기 렌더링 → "2. 이 이미지로 영상 생성" 버튼 노출까지 확인.
  4. "캐릭터 불러오기" 카드는 `seriesId`가 있는 프로젝트가 로컬에 없어 실제 클릭까지는 검증하지 못함 — 기존 마스터 캐릭터 로직(`getMasterCharacters`, `buildMasterAppearanceSeed`)을 그대로 재사용하므로 코드 리뷰로 대체.
  5. 실제 비디오 생성 job 제출(`submitJob` → Python 백엔드)까지는 비용 문제로 이번 검증에서 실행하지 않음 — `imageUrl` 파라미터가 기존에 이미 지원되던 경로이므로 별도 리스크로 보지 않음.

## 추가 변경 (같은 날, 별도 커밋 `b018d5c3`): 캐릭터 생성을 리스트 인라인 카드로

사용자가 실제로 화면을 써보다가, 위 섹션 1의 "프롬프트로 캐릭터 만들기"가 독립된 카드로 아이템 카드와 나란히 있는 것보다, 캐릭터 리스트 자체가 생성 UI를 겸하는 편이 더 자연스럽다고 요청했다(정확한 요청: "간편모드 위치의 새 캐릭터 생성 버튼을 클릭하면 ... 왼쪽 이미지는 비어있고, 캐릭터 프롬프트를 입력해서 캐릭터를 생성하는 방향").

- **`PropDesigner/index.tsx`**: 섹션 1의 독립 "프롬프트로 캐릭터 만들기" 카드를 제거. 캐릭터 `PropListView` 호출에 `onCreateFromPrompt={handleCreateCharacterFromPrompt}`, `isCreatingFromPrompt`, `createDraftLabel`, `createDraftPlaceholder` prop을 추가해 생성 로직 자체(세션 append 버그 수정분 포함)는 그대로 재사용.
- **`PropListView.tsx`**: `isEasyMode` 토글이 있던 헤더 자리(IP→영상에서는 이미 숨겨진 자리)에 "+ 새 캐릭터 생성" 버튼을 추가. 클릭하면 리스트 콘텐츠 맨 위에 draft 카드(`isDraftOpen` state)가 열리는데, 실제 캐릭터 카드와 동일한 레이아웃(`w-full md:w-2/5` 이미지 슬롯 + 우측 컬럼)을 쓰되 왼쪽은 빈 placeholder 아이콘만 보여준다. 우측엔 `draftPrompt`에 바인딩된 `Textarea` + 취소/생성 버튼. "생성" 클릭 시 `onCreateFromPrompt(draftPrompt)`를 호출하고 완료되면 draft를 닫는다 — 실패해도 기존 핸들러가 이미 안전하게 폴백하므로 draft 쪽에서 별도 에러 처리는 하지 않는다.
- 같은 커밋에서 "레퍼런스 이미지" 업로드 버튼 색을 `bg-gray-700`에서 좀 더 밝은 `bg-gray-500`(hover `bg-gray-400`)으로 변경(사용자 요청).
- 새 i18n 키 1개만 추가: `propdesigner_ip_new_character`("새 캐릭터 생성"/"New character"). 나머지 라벨은 기존 `propdesigner_ip_create_prompt_placeholder`/`propdesigner_cancel`/`propdesigner_generate`/`propdesigner_processing`를 재사용.

### 검증 상태 (추가분)

- `npx eslint`, `npx tsc --noEmit -p .` 클린(기존 베이스라인 테스트 파일 에러만).
- 브라우저 실사용 검증(로컬 dev 서버, 로그인 상태): 새 IP→영상 프로젝트 생성 → "1. 캐릭터" 헤더의 "+ 새 캐릭터 생성" 클릭 → draft 카드(빈 이미지 + 프롬프트 입력)가 리스트 맨 위에 뜨는 것 확인 → 한국어 프롬프트("은발에 푸른 눈을 가진 냉철한 마법사 소녀") 입력 후 생성 → **Gemini가 실제로 짧은 이름("은설", 2자)을 생성해 적용되는 성공 케이스를 이번에 처음 직접 확인함**(이전 Part Q 검증에서는 매번 타임아웃 폴백만 관찰됐었음) → 이미지 생성 완료 후 draft가 자동으로 닫히고 "1. 캐릭터" 섹션에 완료 체크마크가 뜨는 것까지 확인. "레퍼런스 이미지" 버튼이 더 밝은 회색으로 바뀐 것도 확인.
