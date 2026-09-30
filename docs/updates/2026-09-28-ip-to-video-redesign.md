# IP → Video 재설계: 프롭디자이너 캐릭터 설정 → @멘션 비디오 생성

- 브랜치: `ui-ux-integration`
- 관련 PR: [#890](https://github.com/stelland-inc/toonyz-mithril/pull/890) (NO MERGE - 기록용)
- 커밋: [`e9d58377`](https://github.com/stelland-inc/toonyz-mithril/commit/e9d58377) (기능), [`e152399d`](https://github.com/stelland-inc/toonyz-mithril/commit/e152399d) (원격 병합)

## 변경 배경

기존 "IP → Video"(Part I)는 프롬프트 한 줄만 입력하면 곧바로 비디오가 생성되는 방식이었다. ID변환/스토리각색 과정을 거치지 않는다는 점은 유지하되, 그 자리에 **캐릭터 설정 단계**를 먼저 두고(이미지 생성은 선택 사항), 이어지는 비디오 생성 단계에서 방금 만든 캐릭터를 `@` 태그로 불러와 쓸 수 있도록 재설계했다.

## 변경 사항

1. **`ip-to-video` 프로젝트 타입의 스테이지 구성 변경**
   (`src/components/Mithril/config/projectTypes.ts`)
   - 기존: 1단계(`ip-video-gen`, `IpVideoGenerator`) 단독
   - 변경 후: 1단계 `character-setup`(`PropDesigner` 재사용) → 2단계 `ip-video-gen`(`IpVideoGenerator`)
   - 새 프로젝트 타입을 만들지 않고 기존 `ip-to-video` 타입의 스테이지 배열만 교체했다. `PropDesigner`는 스크립트 없이 캐릭터를 수동으로 추가할 수 있고(`manualIds`), 이미지 생성도 원래 선택 사항이라 컴포넌트 자체는 수정하지 않았다.

2. **`IpVideoGenerator.tsx`에 `@`-멘션 자동완성 추가**
   (`src/components/Mithril/IpToVideo/IpVideoGenerator.tsx`)
   - 프로젝트의 캐릭터 목록(`getProps` → `category === 'character'`)을 불러와, 프롬프트 텍스트에어리어에 `@`를 입력하면 이름으로 필터링된 드롭다운이 뜬다.
   - 항목을 선택하면 `@이름`이 프롬프트에 삽입된다.
   - 제출 시 프롬프트에 포함된 `@이름`을 스캔해 실제 캐릭터를 찾고:
     - 이미지가 있는 캐릭터가 있으면 그 이미지를 비디오 생성 요청의 레퍼런스 이미지(`imageUrl`)로 사용.
     - 이미지가 없는 캐릭터는 이름과 설명을 프롬프트 끝에 덧붙여 텍스트로만 전달.
   - 기존에 있던 "최초 진입 시 자동 생성" 로직은 제거했다 — 이제 캐릭터 설정 단계를 먼저 거치므로, 사용자가 `@`로 캐릭터를 불러올 기회를 갖기 전에 생성이 즉시 실행되면 안 되기 때문.

3. **번역 키 추가** (`public/translations.csv` → `npm run i18n:generate`)
   - `mithril_ip_stage_characters` / `_desc`: "캐릭터 설정" 스테이지 라벨/설명
   - `mithril_ip_stage1_desc`: "프롬프트를 쓰고 @로 캐릭터를 불러와 영상을 생성하세요."로 문구 갱신
   - `mithril_ip_mention_hint`: "@를 입력해 캐릭터를 불러오세요" 힌트 문구

## 범위 밖으로 남긴 것

- 여러 캐릭터를 동시에 이미지 레퍼런스로 사용하는 것 (비디오 생성 프로바이더가 다중 이미지 입력을 지원하지 않아 제외, 첫 번째 이미지 보유 캐릭터만 사용)
- 멘션을 "칩" 형태로 렌더링하는 리치 텍스트 에디터 (일반 텍스트 `@이름` 문자열로 충분하다고 판단)
- `PropDesigner` 컴포넌트 자체의 수정 (기존 기능을 그대로 재사용)

## 검증 상태

- `npx eslint`, `npx tsc --noEmit -p .` 클린 확인 (기존에 알려진 테스트 파일 baseline 에러 제외).
- 브라우저 실사용 검증(로그인 필요)은 아직 진행되지 않음 — 다음을 사용자가 직접 확인해야 한다:
  1. `/mithril/video`에서 "IP" 카드 선택 → 프롬프트 입력 → 전송 시 프롭디자이너 화면(스크립트 없이)이 정상적으로 뜨는지
  2. 캐릭터를 수동으로 추가하고, 이미지 생성을 하거나 건너뛴 뒤 "다음"을 눌렀을 때 비디오 생성 화면으로 넘어가는지
  3. 비디오 생성 화면에서 `@`를 입력하면 방금 만든 캐릭터가 자동완성으로 뜨는지, 선택 후 생성한 결과물에 이미지/설명이 실제로 반영되는지

## 병합 노트

이 기능 커밋(`e9d58377`)을 push하기 전, 원격에 먼저 올라간 별도 커밋 [`12617291`](https://github.com/stelland-inc/toonyz-mithril/commit/12617291) "Persist character voice ID across stories via series master"(캐릭터 보이스 ID를 시리즈 마스터 기준으로 유지하는 변경, 이번 작업과 무관한 파일들을 건드림)와 충돌 없이 병합됨(`e152399d`). 두 변경 모두 보존된 상태로 `ui-ux-integration`에 push 완료.
