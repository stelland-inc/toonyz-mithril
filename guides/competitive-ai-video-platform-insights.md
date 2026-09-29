# 경쟁 플랫폼 UX 인사이트: 캐릭터 일관성 · 스토리 파이프라인

Mithril의 IP → 영상 플로우([2026-09-28](../docs/updates/2026-09-28-ip-to-video-redesign.md), [2026-09-29](../docs/updates/2026-09-29-ip-to-video-character-creation.md) 재설계 작업)를 진행하면서, 실제 상용화된 AI 영상/웹툰 생성 플랫폼들이 "캐릭터 일관성"과 "생성 워크플로우"를 어떻게 다루는지 조사했다. 조사 시점: 2026-09-29.

## 조사 대상

| 플랫폼 | 카테고리 | 핵심 특징 |
|---|---|---|
| Runway (Gen-4.5) | AI 영상 생성 | 레퍼런스 이미지를 고정 앵커로 쓰는 image-to-video, Motion Brush |
| Kling 3.0 (Omni) | AI 영상 생성 | 레퍼런스 스틸 기반 복잡한 인물 동작 생성 |
| Pika | AI 영상 생성 | 캐릭터 1회 정의 후 여러 장면에서 외형 유지 |
| Utopai PAI | 장편 스토리텔링 AI 영상 | Characters → Storyboard → Video → Editor 4단계 파이프라인, 렌더 전 확인 단계 |
| Holywater / My Drama | 숏폼 드라마 앱 | 실사 배우 초상 기반 생성 + AI 캐릭터 챗봇으로 시청자를 공동 창작자화 |
| LlamaGen | AI 웹툰/코믹 생성 | 캐릭터 시트(정면/측면/후면 + 표정/포즈) 선(先)생성 후 특징 잠금 |
| Jenova | AI 웹툰 생성 | 중립 포즈 레퍼런스 시트를 매 에피소드 생성에 재사용해 100화 이상 일관성 유지 |

## 공통 패턴과 Mithril 현황 비교

### 1. "캐릭터 먼저, 장면은 그다음" — 이미 반영됨

Utopai PAI, LlamaGen, Jenova 전부 스토리/장면 생성에 들어가기 전에 **캐릭터를 독립적인 자산으로 먼저 확정**시킨다. Jenova는 이를 "중립 포즈 레퍼런스 시트"라 부르고, 이후 모든 에피소드 생성 요청에 이 레퍼런스를 함께 실어 보낸다.

→ Mithril의 `character-setup` 단계(캐릭터를 먼저 만들고 확정한 뒤 영상 생성으로 넘어가는 구조)가 이미 같은 방향이다. 이번에 추가한 "프롬프트로 캐릭터 만들기"도 Jenova/LlamaGen이 캐릭터 생성을 별도 툴로 분리해 둔 것과 같은 결이다.

### 2. 레퍼런스 이미지를 "고정 앵커"로 쓰는 image-to-video가 표준

Runway/Kling/Pika 세 곳 모두 2026년 기준으로 레퍼런스 이미지를 얼굴/몸/배경의 앵커로 고정하고, 그 위에 모션만 프롬프트로 지시하는 방식이 캐릭터 일관성을 지키는 사실상의 표준 워크플로우로 자리 잡았다.

→ 이번에 구현한 IP→영상의 "이미지 → 영상" 모드(1. 이미지 생성 → 2. 그 이미지로 영상 생성)가 정확히 이 패턴이다. 다만 이번 구현은 **모드를 사용자가 매번 수동으로 고르는** 방식인데, Runway/Pika는 캐릭터를 한 번 정의해두면 이후 장면마다 자동으로 그 레퍼런스를 앵커로 사용한다 — 별도 절 참고.

### 3. 렌더 전 "확인" 단계로 실패 비용을 낮춘다

Utopai PAI는 스토리보드 키프레임(장면 이미지 + 행동/대사 설명)을 먼저 만들고, 사용자가 승인해야만 실제 렌더링(영상 생성)으로 넘어간다. 값비싼 렌더링 실패를 사전에 걸러내기 위한 장치다.

→ Mithril의 이미지 → 영상 모드도 "1. 이미지 생성"에서 결과를 미리 보고 마음에 안 들면 재생성한 뒤에만 "2. 영상 생성"으로 넘어가는 동일한 2단계 확인 구조를 갖고 있다 — 별도 변경 불필요, 방향이 맞다.

### 4. 캐릭터 시트: 여러 각도/표정을 한 번에 확보

LlamaGen은 캐릭터 하나를 정의할 때 정면/측면/후면, 표정, 포즈 변형을 한 번에 생성해 "시트"로 관리하고, 특정 특징(얼굴 구조, 색상)은 잠그고 나머지(의상, 헤어스타일)만 바꾸는 식의 부분 편집을 지원한다.

→ Mithril의 `CharacterSheetGenerator`(별도 컴포넌트, IP→영상과는 다른 프로젝트 타입에서 사용 중)가 이미 유사한 다각도 시트 개념을 갖고 있다. IP→영상의 캐릭터 설정 단계는 지금 "프롬프트 1개 → 이미지 1장"으로 더 단순한데, 이는 사용자가 요청한 "간편함 우선" 방향과 맞다. 다만 향후 캐릭터가 여러 장면에서 다른 각도로 나와야 하는 요구가 생기면, `CharacterSheetGenerator`의 다각도 생성 로직을 IP→영상에도 옵션으로 가져오는 것을 고려할 수 있다.

### 5. 시청자를 공동 창작자로 — Mithril 범위 밖

Holywater/My Drama는 시청자가 캐릭터와 채팅하며 새 장면 생성에 영향을 주는 기능까지 나갔다. 이는 소비자 대상 엔터테인먼트 앱의 리텐션 전략에 가까운 것으로, Mithril처럼 제작자가 콘텐츠를 만드는 B2B 성격의 툴과는 목적이 다르다. 참고만 하고 이번 작업 범위에는 포함하지 않았다.

## 다음에 고려해볼 만한 것 (제안, 미구현)

1. **캐릭터 레퍼런스 자동 적용**: 현재 IP→영상의 "이미지 → 영상" 모드는 사용자가 프롬프트를 다시 쓰고 이미지를 수동으로 생성해야 한다. 캐릭터 설정 단계에서 이미 만든 캐릭터 이미지가 있다면(`@`-멘션으로 이미 지원 중), "이 캐릭터로 영상 만들기" 버튼 하나로 이미지 생성 단계를 건너뛰고 바로 image-to-video로 넘어가는 지름길을 추가하면 Runway/Pika 식의 "정의 후 자동 재사용"에 더 가까워진다.
2. **렌더 실패 방지용 미리보기 강화**: Utopai처럼 영상 생성 직전에 최종 프롬프트 + 참조 이미지 + 설정(길이/화면비)을 한 화면에 요약해서 보여주는 확인 카드를 추가하면, 지금처럼 버튼을 누른 뒤에야 실패를 아는 구조보다 비용 낭비를 줄일 수 있다.
3. **여러 후보 중 선택**: 지금은 이미지 생성 결과가 1장만 나오고 재생성 시 덮어쓴다. Pika/LlamaGen처럼 후보를 여러 개 만들어 그중 고르게 하면 재시도 비용(시간+비용)을 줄일 수 있다 — 다만 이번 "간편함 우선" 방향과는 트레이드오프가 있어 별도 논의 필요.

## 참고 자료

- [Best AI Video Generators in 2026 — Runway/Kling/Pika 비교](https://pixflow.net/blog/best-ai-video-generator/)
- [We Tested Utopai's PAI — Decrypt](https://decrypt.co/361085/utopai-pai-review-best-long-firm-ai-video-generator)
- [Utopai Studios — Wikipedia](https://en.wikipedia.org/wiki/Utopai_Studios)
- [My Drama takes on Character.AI — Holywater Tech 블로그](https://www.holywater.tech/blog/short-series-app-my-drama-takes-on-character-ai)
- [Holywater (company) — Wikipedia](https://en.wikipedia.org/wiki/Holywater_(company))
- [AI Comic Generator with Consistent Characters — LlamaGen](https://llamagen.ai/features/ai-comic-generator)
- [AI Webcomic Generator — Jenova](https://www.jenova.ai/en/resources/ai-webcomic-generator)
- [Best AI for Webtoon Creation — Jenova](https://www.jenova.ai/en/resources/best-ai-for-webtoon-creation)
