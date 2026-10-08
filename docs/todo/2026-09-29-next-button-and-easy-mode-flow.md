# 오늘(2026-09-29) 진행할 작업: Next 버튼 위치 개선 + 간편 모드 단계별 확인 흐름 개선

> ✅ **완료 (2026-09-29)**: 아래 작업 1, 2 모두 구현 완료 — 커밋 [`dbe809c3`](https://github.com/stelland-inc/toonyz-mithril/commit/dbe809c3)(작업 1, 2)와 [`f04c795f`](https://github.com/stelland-inc/toonyz-mithril/commit/f04c795f)(관련 추가 항목), `ui-ux-integration`에 push됨. 상세는 `docs/updates/2026-09-29-next-button-terminology-and-flow.md` 참고. 브라우저 실사용 검증(로그인 필요)만 남음.

> 이 문서는 다른 Claude 세션이 이어서 구현할 수 있도록 남기는 작업 브리핑입니다. 이 repo의 전역 규칙(`~/.claude/CLAUDE.md`)에 따라 **코드 작성 전 기획안을 먼저 정리해 사용자 승인을 받은 후 구현을 시작**해야 합니다 — 아래는 조사된 현재 상태와 문제 설명이며, 확정된 구현 계획이 아닙니다.

브랜치: `ui-ux-integration`
관련 Notion 일정표: "Mithril UI/UX 작업 정리 & 10/2 일정" 페이지의 섹션 5 (#10, #11)

---

## 작업 1: "다음" 버튼 위치 개선

### 문제
파이프라인 각 단계(캐릭터 설정, 영상 생성 등)의 Prev/Next 버튼이 **화면 최상단**에 있어서, 콘텐츠가 긴 페이지(캐릭터/아이템 카드가 여러 개 쌓인 화면 등)에서 아래로 스크롤하면 Next 버튼이 화면 밖으로 사라진다. 사용자가 다음 단계로 넘어가려면 다시 위로 스크롤해야 해서 사용자 흐름에 맞지 않는다.

### 현재 구조 (조사 완료)
- [`src/components/Mithril/Mithril.tsx:369-381`](../../src/components/Mithril/Mithril.tsx): `stageNav`라는 이름으로 `<PrevNextButtons>` 컴포넌트를 생성.
- 같은 파일 392~400행 부근: `stageNav`를 `<StageRail nav={stageNav} ...>`로 **StageRail(최상단 단계 표시기, "1 캐릭터 설정 2 영상 생성" 같은 스테퍼)의 prop으로 전달**해서, 물리적으로 StageRail 안에 렌더링됨. StageRail은 페이지 최상단에 고정되어 있다.
- `PrevNextButtons` 컴포넌트 정의: 같은 파일 167~206행 부근 (`onPrev`, `onNext`, `onFinish`, `stacked` prop 등).
- 이 구조가 이 앱의 **모든 프로젝트 타입/모든 단계에 공통**으로 적용되는 셸(`Mithril.tsx`)이므로, 여기를 고치면 전체 파이프라인에 영향을 준다 — IP→영상뿐 아니라 스토리보드 기반 프로젝트 등 전부 해당.

### 고려할 방향 (확정 아님, 논의 필요)
- 콘텐츠 하단에 별도로 Next/Prev를 복제해서 배치할지, 아니면 스크롤에 따라붙는(sticky) 하단 바로 옮길지 결정 필요.
- 스테이지에 따라 콘텐츠 길이가 천차만별(캐릭터 카드 10개 vs 텍스트 한 줄)이므로, 모든 단계에 일관되게 적용될 하나의 패턴을 찾아야 함.
- `nextBlockedReason`(다음으로 못 넘어가는 이유 표시)이 있는 경우 UI 처리도 같이 고려.

---

## 작업 2: 간편 모드 단계별 확인 흐름 개선

### 문제
"간편 모드"(비전문가 모드)에서 캐릭터/아이템/배경이 한 화면에 **flat하게 섞여서** 나열된다. 사용자가 지금 어떤 단계가 끝났고 무엇을 확인해야 하는지 한눈에 파악하기 어렵다 — 캐릭터 확인 → 아이템 확인 → 배경 확인처럼 순차적으로 구분되는 흐름이 필요하다는 지적.

### 현재 구조 (조사 필요 — 이 세션에서 깊게 들어가지 않음)
- 관련 파일 추정: [`src/components/Mithril/PropDesigner/PropListView.tsx`](../../src/components/Mithril/PropDesigner/PropListView.tsx) (`isEasyMode` 분기 존재), [`src/components/Mithril/PropDesigner/index.tsx`](../../src/components/Mithril/PropDesigner/index.tsx).
- `isEasyMode` 플래그가 이미 존재하며 캐릭터 카드의 프롬프트 표시 방식(간편/고급)을 분기하는 데 쓰이고 있음 — 이 플래그를 확장해서 "단계별 확인" UI에도 활용할 수 있을지 검토.
- 오늘 IP→영상에 추가한 "프롬프트로 캐릭터 만들기" / "캐릭터 불러오기" 카드, 배경 카드가 전부 같은 페이지 안에 있고, 그 아래 캐릭터/아이템 세션 목록이 카테고리 구분 없이 이어짐(관련: `docs/updates/2026-09-29-ip-to-video-character-creation.md`).

### 고려할 방향 (확정 아님, 논의 필요)
- 캐릭터 → 아이템 → 배경을 명확히 구분된 하위 단계(sub-step)로 쪼갤지, 아니면 한 화면 안에서 시각적 그룹핑(완료 체크마크, 접기/펼치기 등)만 강화할지 결정 필요.
- 전문가 모드와 간편 모드가 같은 컴포넌트를 공유하므로, 간편 모드 전용 레이아웃 분기를 얼마나 깊게 넣을지(유지보수 비용) 고려.
- 이번에 같이 지적된 "IP→영상 고급 설정 잔재 제거"(Notion #12: 캐릭터 라벨링 버튼, 수동 ID 추가 입력 제거)와 맞물려 있음 — 간편 모드 흐름을 정리하면서 같이 처리하면 효율적일 수 있음.

---

## 참고 문서 (같은 세션에서 작성됨)
- `docs/updates/2026-09-29-ip-to-video-character-creation.md` — 오늘 만든 프롬프트 캐릭터 생성/불러오기/이미지-영상 분기 기능
- `docs/updates/2026-09-29-local-backend-pipeline-fixes.md` — 로컬 백엔드 이미지/영상 생성 안 되던 원인 정리 (Firestore 프로덕션 오염 이슈 포함, 아직 정리 안 됨)
- `guides/competitive-ai-video-platform-insights.md` — 경쟁 플랫폼 UX 조사
