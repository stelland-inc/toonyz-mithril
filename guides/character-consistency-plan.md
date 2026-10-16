# 캐릭터 일관성 강화 실행계획

> 참고: InstantID(기준 이미지 1장 고정) · IP-Adapter(참조 강도 조절) · ComfyUI(워크플로우 저장·재현)
> 원본 툴을 직접 도입하지 않고 **개념만 차용**해 현재 파이프라인(Gemini · ModelsLab · 영상 API) 안에서 구현한다.

- 브랜치: `ui-ux-integration` (구현 시 `feature/character-identity-anchor` 분기 예정)
- 승인된 진행 순서: **1단계 → 2단계(UI 포함) → 3단계** (4단계는 보류)

---

## 진행 현황

| 단계 | 내용 | 상태 |
|---|---|---|
| 0 | 현황 조사 · 기획안 작성 | ✅ 완료 (2026-09-28) |
| 1 | 기준 이미지 고정 (identity anchor 연결) | ⏳ 파일·라인 확정, 구현 승인 대기 |
| 2 | 참조 강도 조절 + UI | ⬜ 대기 |
| 3 | 일관성 레시피 저장 · 재현 | ⬜ 대기 |
| 4 | 얼굴 drift 자동 검증 (선택) | ⏸ 보류 |

---

## 0단계. 현황 조사 결과 (완료)

| 개념 | 미쓰릴 현재 상태 |
|---|---|
| 기준 이미지 1장 고정 | `MasterCharacterDocument.identitySheetRef` / `variantIdentitySheets` 필드 존재. **소비처는 PropDesigner뿐** |
| 참조 강도 조절 | 없음. 레퍼런스 최대 3장(`DEFAULT_MAX_REFERENCE_IMAGES`) 첨부만 함 |
| 레시피 저장·재현 | 마스터 속성 + 화별 오버라이드 프롬프트 조립은 있으나 생성 설정 스냅샷 없음 |
| 결과 검증 | `app/core/identity_continuity.py` 뼈대 존재, `local_embeddings.py` 얼굴 임베딩 백엔드 미연결 (#875) |

### 핵심 빈틈

1. `src/components/Mithril/services/firestore/characterPromptAssembly.ts:333` `getMasterReferenceImageUrls`가 `referenceImagePath` + `promptAssemblies[].referenceImagePath`만 수집 → **`identitySheetRef` 무시**.
2. `src/app/api/nano_banana/route.ts:60-70` 캐릭터 레퍼런스를 **라벨 없이** 이미지 파트로만 붙임 → 모델이 "얼굴 기준"인지 "구도 참고"인지 구분 못 함.
3. 백엔드 `mithril-backend/app/providers/image/gemini.py:175` 는 `identity_anchor_images`(얼굴·헤어 1순위 기준)를 지원하지만, 채우는 곳은 `prop_design_sheet_generation.py` 뿐.

### 원본 툴 직접 도입을 하지 않는 이유

- **라이선스**: InstantID가 쓰는 InsightFace 얼굴 모델(antelopev2)은 비상업 연구용 → 상용 서비스 리스크.
- **화풍**: InstantID / IP-Adapter FaceID는 실사 얼굴 기준, 애니·웹툰 얼굴에 약함.
- **인프라**: SDXL 로컬 GPU 추론 필요. 현재 파이프라인은 API 기반.

---

## 1단계. 기준 이미지 고정 (InstantID 개념)

**목표**: 스토리보드/이미지 생성 시 캐릭터의 공식 아이덴티티 시트를 "얼굴·헤어 1순위 기준"으로 명시 전달.

### 수정 파일

| 파일 | 변경 |
|---|---|
| `src/components/Mithril/services/firestore/characterPromptAssembly.ts` | `getMasterIdentityAnchorUrl(master, variantToken?)` 추가 (variant 시트 → base `identitySheetRef` 순). `ResolvedCharacterPrompt`에 `identityAnchorUrls` 필드 추가. `collectReferencedCharacterIdentityAnchors()` 신규 export |
| `src/app/api/nano_banana/route.ts` | `ImageReferencesPayload`에 `identityAnchors` 추가. 캐릭터 레퍼런스 앞에 anchor 전용 지시문 파트 삽입 (백엔드 `gemini.py:182` 문구와 동일 기조) |
| `src/components/Mithril/ImageGenerator/index.tsx` (~L921) | anchor URL은 `references.identityAnchors`로, 기존 URL은 `references.characters`로 분리 전송. anchor와 중복되는 URL 제거 |
| `src/components/Mithril/WebnovelTrailerImageGenerator/index.tsx` (~L731) | 동일 |
| `ImageGenerator/ImageGeneratorOrchestrator.tsx` (~L1320), `WebnovelTrailerImageGenerator/ImageGeneratorOrchestrator.tsx` (~L906) | 백엔드 잡 요청에 `identity_anchor_urls` 전달 (구현 시 요청 스키마 추적 후 확정) |
| `src/components/Mithril/services/firestore/__tests__/characterPromptAssembly.test.ts` | anchor 우선순위 / variant 폴백 / 시트 없음 케이스 테스트 |

### UI (소규모)

- 캐릭터 칩에 "기준 이미지 고정됨" 배지, 시트 미등록 캐릭터는 경고 아이콘 + 툴팁.

### 제약

- Gemini 400 이슈 때문에 총 이미지 수 상한 유지: anchor 캐릭터당 1장, 전체 레퍼런스 합계는 기존 한도 내.

### 완료 기준

- [ ] 단위 테스트 통과
- [ ] 시트 등록 캐릭터로 3컷 생성 → 요청 payload에 anchor 라벨 포함 확인
- [ ] 시트 미등록 캐릭터는 기존 동작 그대로

---

## 2단계. 참조 강도 조절 (IP-Adapter 개념)

- `MasterCharacterDocument`에 `identityStrength: 'strict' | 'balanced' | 'loose'` (기본 `balanced`).
  - strict: 얼굴 + 의상까지 시트 기준 고정
  - balanced: 얼굴·헤어 고정, 의상은 화별 오버라이드 우선
  - loose: 화풍·분위기만 참고
- Gemini: 강도별 anchor 지시문 문구 + 레퍼런스 구성 변경.
- Flux2 / flux-klein (ModelsLab): `strength` 값 매핑 (`probe_flux_klein_multiref.py` 결과 기반).
- UI: 캐릭터 패널에 3단 세그먼트 컨트롤.

## 3단계. 일관성 레시피 저장 (ComfyUI 개념)

- 생성 1회마다 스냅샷 저장: 모델 · anchor URL · 조립 프롬프트 · 강도 · seed(지원 시).
- 백엔드 `identity_anchors_used` 필드 확장해 재사용.
- UI: 컷 카드에 "이 설정으로 다시 생성" 버튼.

## 4단계 (보류). 자동 검증 루프

- `mithril-backend/app/services/local_embeddings.py`에 얼굴 임베딩 모델 연결 → 컷 간 drift 점수 표시, 임계값 미만 시 재생성 제안.
- 상용 가능한 라이선스의 애니 얼굴 대응 모델 선정이 선행 조건.

---

## 작업 로그

| 날짜 | 내용 |
|---|---|
| 2026-09-28 | 현황 조사: `characterPromptAssembly.ts`, `types.ts`, `nano_banana/route.ts`, 백엔드 `gemini.py` / `prop_design_sheet_generation.py` / `local_embeddings.py` 확인 |
| 2026-09-28 | 기획안 제시, 진행 순서(1→2→3) 사용자 승인 |
| 2026-09-28 | 실행계획 문서 작성 (본 문서). 1단계 수정 파일 확정, 구현 승인 대기 |
