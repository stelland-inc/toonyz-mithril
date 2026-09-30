# "다음" 버튼 위치, 캐릭터/아이템/배경 확인 흐름, 용어 간소화

- 브랜치: `ui-ux-integration`
- 커밋: [`dbe809c3`](https://github.com/stelland-inc/toonyz-mithril/commit/dbe809c3) (Part N), [`f04c795f`](https://github.com/stelland-inc/toonyz-mithril/commit/f04c795f) (Part O)
- 배경 문서: `docs/todo/2026-09-29-next-button-and-easy-mode-flow.md`

## Part N — "다음" 버튼 위치 개선 + 캐릭터/아이템/배경 확인 흐름 분리

1. **`src/components/Mithril/Mithril.tsx`**: 데스크톱 레이아웃에서 `PrevNextButtons`를 `StageRail`(최상단) 밖으로 빼서, 센터 패널의 스크롤 영역 아래 고정된 하단 바로 이동. 스크롤과 무관하게 항상 보이게 함(`overflow-y-auto` 컨테이너에 `min-h-0`도 추가해 flex 오버플로우로 인한 잠재적 원인도 같이 막음).
2. **`src/components/Mithril/PropDesigner/index.tsx`**:
   - IP→영상에서 캐릭터/아이템 props를 하나의 `PropListView`("Characters and Items")로 합쳐 보여주던 것을 **"1. 캐릭터 확인" / "2. 아이템 확인" / "3. 배경 확인"** 세 구간으로 분리(각 섹션에 이미지가 하나라도 있으면 체크마크 표시). 스토리보드 기반 프로젝트 타입(webnovel-trailer 등)은 기존 통합 뷰 그대로 유지.
   - 고급 설정 카드에서 "캐릭터 라벨링" 버튼과 "수동 ID 추가" 입력을 IP→영상에서 숨김(오늘 만든 프롬프트 생성/불러오기 카드가 대체).

## Part O — 사용자 전달 UX 목록 중 코드로 바로 구현 가능한 항목

1. **용어 간소화**: "프롭 디자이너"/"Prop Designer" → "캐릭터 디자인"/"Character Design", "전역 설정"/"Global Configuration" → "기본 설정"/"Basic Settings" (관련 i18n 값 전부 교체).
2. **스토리보드 진입경로 복구**: 스토리보드 스테이지(`visibility: 'tool'`)로 가는 UI 경로가 전무했던 것을 확인 — `characterLabelingStageId`와 동일한 패턴으로 고급 설정 카드에 "스토리보드 보기" 버튼 추가(스토리보드 기반 타입만).
3. **아이템/배경 프롬프트 생성**: 캐릭터처럼 자유 텍스트로 아이템을 즉시 만드는 `handleCreateItemFromPrompt` + 카드 추가. 배경 카드에 선택적 커스텀 프롬프트 입력 추가(비워두면 기존 장르/스타일 자동 템플릿 그대로 사용).
4. **캐릭터 확인 후 다음 단계 안내**: 캐릭터에 이미지가 생기면 "마음에 드시나요? 이제 아이템을 만들어보세요 ↓" 안내 문구 노출.
5. **참조 이미지 유무 분기**: 조사 결과 `IpVideoGenerator.tsx`에 이미 구현되어 있어(모드 토글) 추가 작업 없음.
6. **IdConverter 파트 목록 시각화**: 파트 개수만큼 나뉜 얇은 세그먼트 바를 목록 위에 추가해, 화수가 많을 때도 전체 구조를 한눈에 보이게 함.
7. **소스 타입 카드 썸네일화**: 웹소설/웹툰/망가 각각을 대표하는 샘플 이미지가 저장소에 없어 사용자에게 확인 — "지금 있는 샘플로 임시 대체" 결정에 따라 웹소설 카드만 기존 소설 표지 샘플로 교체, 나머지는 아이콘 유지(추후 실제 대표 이미지가 준비되면 교체 필요).

## 검증 상태

- `npx eslint`, `npx tsc --noEmit -p .` 모두 클린(기존에 알려진 테스트 파일 baseline 에러 제외).
- 브라우저 실사용 검증은 미완료 — 이 세션의 프리뷰 환경에서 dev 서버(Next dev + Firestore 에뮬레이터 concurrently 구성)가 응답하지 않아 시도했으나 확인하지 못했다. 사용자가 로컬에서 직접 확인 필요:
  1. 캐릭터/아이템 카드가 여러 개 쌓인 화면에서 끝까지 스크롤해도 "다음" 버튼이 하단에 항상 보이는지.
  2. IP→영상에서 "1. 캐릭터 / 2. 아이템 / 3. 배경" 구간 분리와 완료 체크마크, 다음 단계 안내 문구.
  3. 고급 설정에서 캐릭터 라벨링/수동 ID 추가가 IP→영상에서만 사라졌는지, 스토리보드 기반 타입엔 "스토리보드 보기" 버튼이 정상적으로 뜨는지.
  4. 아이템 프롬프트 생성 및 배경 커스텀 프롬프트가 실제로 반영되는지.
  5. `/mithril/video` 소스 타입 픽커에서 웹소설 카드에 썸네일 이미지가 뜨는지.
