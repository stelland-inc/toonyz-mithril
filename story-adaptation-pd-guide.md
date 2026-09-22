# Reviewing and editing a Story Adaptation script
# 스토리 각색(Story Adaptation) 검토 및 수정 가이드

Stage screen: **Story Adaptation** — one script per story part, switched with the part chips at the top of the page.
화면 위치: **Story Adaptation** 단계 — 파트마다 대본이 하나씩 있으며, 화면 상단 파트 칩(chip)으로 전환합니다.

The stage turns a story part into scenes and clips. It never blocks on your review — but nothing downstream should ship until a PD has actually read it. This is that pass, in the order the screen expects it.
이 단계는 스토리 파트를 씬(scene)과 클립(clip)으로 변환합니다. 시스템이 검토를 강제하진 않지만, PD가 실제로 읽기 전까지는 다음 단계로 넘어가면 안 됩니다. 아래는 화면이 기대하는 순서대로 정리한 검토 절차입니다.

## Walkthrough
## 단계별 진행

**1. Pick the part you're reviewing**
**1. 검토할 파트 선택**

Chapters longer than one part show a row of part chips above everything else. Each part carries its own script, its own jobs, its own sign-off — reviewing part 1 says nothing about part 2.
파트가 여러 개인 챕터는 최상단에 파트 칩 목록이 표시됩니다. 각 파트는 대본, 작업(job), 승인 여부를 각자 따로 가지므로 — 파트 1을 검토했다고 파트 2도 검토된 것은 아닙니다.

**2. Set the run's conditions, then generate**
**2. 생성 조건 설정 후 생성**

If nothing exists yet for this part, three config bars are open: target duration, genre, total cut count, LLM provider, directing style, and — under Additional Settings — a free-text instruction and a skip-RAG toggle. Set what matters, leave the rest on default. Click **Generate Script**.
해당 파트에 결과물이 없으면 설정 바 3개(생성 조건 / 생성 구성 / 추가 설정)가 열려 있습니다: 목표 분량, 장르, 총 컷 갯수, LLM 제공자, 연출 스타일, 그리고 추가 설정 아래 자유 지시문과 RAG 건너뛰기 토글이 있습니다. 필요한 항목만 조정하고 나머지는 기본값으로 두면 됩니다. **생성** 버튼을 클릭합니다.

**3. Read the result before touching anything**
**3. 손대기 전에 결과 먼저 읽기**

Three things sit above the scene table specifically for this pass:
씬 표(scene table) 위에 검토를 위한 정보 3가지가 있습니다:

- Direction validation counts (hard / warn / info) — a hard flag is worth opening before you sign off.
  연출 검증 카운트(하드/경고/정보) — 하드 플래그가 있으면 승인 전 반드시 열어서 확인하세요.
- RAG provenance panel — shows which reference material actually got used (or that RAG was skipped).
  RAG 출처 패널 — 실제로 사용된 참고 자료(또는 RAG 건너뜀 여부)를 보여줍니다.
- Adaptation notes — the model's own reasoning for its structural calls.
  각색 노트 — 모델이 구조적 선택을 내린 이유에 대한 설명입니다.

> As of #887, the part preview and scene text you're reading here is the **original Korean**, not a translation — IdConverter no longer translates to English, it only tags names with glossary IDs. Read it as the source, not as a round-trip through English.
> #887 이후, 여기서 읽는 파트 미리보기와 씬 텍스트는 영어 번역이 아니라 **원문 한국어**입니다 — IdConverter는 더 이상 영어로 번역하지 않고, 이름을 글로서리 ID로 태깅만 합니다. 영어를 거쳐 되돌아온 텍스트가 아니라 원문 그대로임을 전제로 읽으세요.

**4. Edit scenes and clips directly in the table**
**4. 표에서 씬과 클립 직접 수정**

Open a scene row to expand its detail panel and edit clip drafts, then save. Scenes can also be reordered (drag) or removed outright — deleting asks for confirmation first.
씬 행을 열면 상세 패널이 펼쳐지고 클립 초안을 수정한 뒤 저장할 수 있습니다. 씬은 드래그로 순서 변경도 가능하고, 완전히 삭제할 수도 있습니다 — 삭제 시 확인 창이 먼저 뜹니다.

**5. Say why, when it asks**
**5. 물어보면 이유 남기기**

Every patch, reorder, or delete is logged as a correction. A small prompt follows, asking for a reason code and an optional note. It never blocks the edit — answer it when you have a second, or dismiss it and it reappears on your next visit.
수정, 순서 변경, 삭제는 모두 교정(correction)으로 기록됩니다. 이후 사유 코드와 선택적 메모를 묻는 작은 팝업이 뜹니다. 이 팝업이 수정을 막지는 않으므로 — 시간 될 때 답하거나, 닫아두면 다음 방문 시 다시 표시됩니다.

**6. Mark it reviewed**
**6. 검토 완료 표시**

Once the script reads the way it should, click **✓ Review complete**. This is the only record that a person actually opened the draft — not just that it went untouched.
대본이 원하는 방향으로 완성되었으면 **✓ 검토 완료** 버튼을 클릭합니다. 이것이 사람이 실제로 초안을 열어봤다는 유일한 기록입니다 — 단순히 수정 안 된 상태와는 다릅니다.

> Regenerating the script clears this sign-off — a new draft needs a new read, even if it's shorter than the last one.
> 대본을 다시 생성하면 이 승인 표시는 초기화됩니다 — 새 초안은 이전보다 짧더라도 다시 읽어야 합니다.

**7. Send it forward**
**7. 다음 단계로 전달**

Click **Generate Storyboard**. This is a separate, independent trigger — it does **not** require the review checkmark above, so don't rely on the button being disabled as a safety net.
**Generate Storyboard** 버튼을 클릭합니다. 이 버튼은 위 검토 완료 표시와 무관하게 독립적으로 작동합니다 — 버튼이 비활성화되어 있을 거라 기대하고 안전장치로 삼지 마세요.

Its status (generating / failed / done, with scene/clip count) shows inline right below, so there's no need to leave the page to know whether it landed.
진행 상태(생성 중 / 실패 / 완료, 씬·클립 개수 포함)는 바로 아래에 표시되므로 페이지를 떠나지 않아도 결과를 확인할 수 있습니다.

## If a draft isn't right
## 초안이 만족스럽지 않을 때

Open script → **Regenerate Script** → config bars reopen → adjust conditions → **Generate Script** → new jobId, review resets.
대본 열기 → **대본 재생성** → 설정 바 다시 열림 → 조건 조정 → **생성** → 새 작업 ID 발급, 검토 상태 초기화.

## Also on this screen
## 화면의 그 밖의 기능

| Control / 기능 | What it does / 설명 |
|---|---|
| **Import .txt** / 텍스트 가져오기 | Swaps the source text for this part before generating — for pasting in a revised draft that hasn't gone through Story Splitter. / 생성 전 이 파트의 원문을 교체합니다 — Story Splitter를 거치지 않은 수정 초안을 붙여넣을 때 사용합니다. |
| **Download** / 다운로드 | Exports the current script (scenes, genre, notes, duration) as a JSON file for sharing outside the app. / 현재 대본(씬, 장르, 노트, 분량)을 JSON 파일로 내보내 앱 밖에서 공유할 수 있습니다. |
| **Delete** / 삭제 | Clears the whole script for this part. No undo — use only when the draft is being thrown away, not edited. / 이 파트의 대본 전체를 삭제합니다. 되돌릴 수 없으니 수정이 아니라 완전히 폐기할 때만 사용하세요. |
| **Video Script** / 비디오 스크립트 | Opens the reader view of the adapted script — only reachable from here, not from the stage stepper. / 각색된 대본의 리더 화면을 엽니다 — 단계 스테퍼에는 없고 이 화면에서만 접근 가능합니다. |

