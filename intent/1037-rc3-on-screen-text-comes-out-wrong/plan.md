# Plan: RC3 on-screen text comes out wrong

Source: intent/1037-rc3-on-screen-text-comes-out-wrong/intent.md, spec.md
Issue: #1037
Status: accepted
Date: 2026-11-19

## Files that change

### Backend (`mithril-backend/`)
| File | Change | Req |
|------|--------|-----|
| `app/core/rc3_scene_text.py` (new) | Pure: `find`, `item_for`, `shots_for`, `shot_texts` (shot → `{itemId: text}`), `render_card` (Pillow + `app/assets/fonts/NotoSansKR-Variable.ttf`), `card_key`, `normalize`, `matches` | R1, R3, R5 |
| `app/config.py` | `rc3_scene_text_enabled: bool = False` | R7 |
| `app/workers/handlers/rc3_script_generation.py` | Gated: write `sceneText` on the run after the script is stored | R1 |
| `app/core/rc3_storyboard.py` | `frame_request(..., cards=None)`; cards returned as `sceneTextRefs`, never in `references` | R4 |
| `app/core/rc3_binding.py` | `bind_clip_prompt(..., cards=None)`: card images after the sheets + fixed D7 roster line | R4 |
| `app/workers/handlers/rc3_frame_generation.py`, `rc3_clip_generation.py` | Gated: render + upload card, send it, record `sceneText` + `sceneTextRefs`; over `REFERENCE_LIMIT` → `scene_text_no_room` | R4 |
| `app/prompts/rc3_scene_text.py` (new), `app/prompts/registry.py`, prompt lockfile | `rc3_scene_text_read` `v1` (read writing on paper) | R5 |
| `rc3_clip_generation.py` + shared frame helper (move `_extract_frames` out of `handlers/video_technical_qc.py`) | After store: frames at 15/50/85 %, one `gemini-2.5-flash` call, `sceneTextCheck`; fail-open | R5 |
| `app/core/rc3_video.py` (`frame_image_current`, `clip_is_current`), `app/core/rc3_carry.py` | D9 rule, only when `scene_text` is passed | R6 |
| `tests/fixtures/rc3_scene_text_currency.json` (new) | Shared D9 fixture (pytest + vitest) | R6 |
| `scripts/count_rc3_scene_text.py` (new) | Free read-only count | Measurement |
| `scripts/probe_rc3_scene_text.py` (new) | D1 probe; dry run default, `--apply` spends | D1 |

### Frontend (`src/`)
| File | Change | Req |
|------|--------|-----|
| `components/Mithril/services/firestore/types.ts` | `Rc3Run.sceneText`; frame/clip `sceneText`, `sceneTextRefs`, `sceneTextCheck` | R2, R5 |
| `lib/rc3/sceneText.ts` (new) | `rc3ShotTexts` (mirror of `shot_texts`) + D9 rule | R3, R6 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `saveRc3SceneText`; D9 in `isRc3ClipCurrent` + frame currency | R2, R6 |
| `components/Mithril/Rc3Script/components/SceneTextPanel.tsx` (new), `steps/Rc3ScriptStep.tsx` | List: edit text / item, remove, add; "not in beat" hint | R2 |
| `Rc3Script/steps/Rc3StoryboardStep.tsx`, `Rc3Script/components/VideoSection.tsx` | Card thumbnail; "글자가 다릅니다" badge | R5 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | New keys, ko first | — |

## Order of work

0. **Core** `rc3_scene_text.py` + `tests/test_rc3_scene_text.py` (R1, R3). Done when: pytest green; both PD beats (`S02_B03`, `S05_B02`) found and linked to `I_PAPER_NOTE`; speech quotes do not match; `shots_for` gives only `S02_SH03` and `S05_SH01`; the font has a glyph for every character of both lines.
1. **Free count, read only.** `count_rc3_scene_text.py` over sandbox RC3 runs + PD project `nlfRNvVcy4gqz2V8fUke`. Done when: lines / shots / items and misses (checked by eye against beats mentioning 쪽지 / 편지 / 메모 / 문자 / 간판) recorded in Progress.
2. **Probe, paid — go-ahead needed** (D1). Script reads prod clip docs for `S02_SH03`, `S05_SH01` (plan `440617f8`) read only, renders the two cards, uploads them to the **sandbox** bucket, submits both Seedance renders in parallel (same start frame, references and prompt as the newest clips + card + D7 line; ~$1.2–2), saves mp4s to the scratchpad. No prod Firestore writes. Done when: Rafi scored both vs. the existing clips; result in Progress. Both exact = go; neither = skip step 5 (and the card thumbnail in step 9); one = Rafi decides.
3. **Gate + script handler** (R1, R7). Done when: handler tests: gate OFF writes nothing; gate ON writes `sceneText` with `source: "auto"`.
4. **Backend currency** (R6). Done when: shared fixture green in pytest; cases: old doc no field + no text = current; old doc + shot now has text = stale; text edit stales only that shot; other shots unchanged; carry passes `scene_text`.
5. **Cards in frame and clip** (R4), only after a probe "go". Done when: `test_rc3_binding.py` (line, numbering, order; limit → `scene_text_no_room`); frame/clip handler tests; gate OFF byte-identical requests (snapshot).
6. **Read-back check** (R5). Done when: prompt registered + `python -m scripts.prompts lock` clean; handler tests: match → `ok: true`, mismatch → `ok: false`, provider error → `ok: null`, no text shot → no call.
7. **Frontend data** (R2, R3, R6). Done when: vitest on the shared fixture + `sceneText.test.ts` green; `npx tsc --noEmit` exit 0.
8. **SceneTextPanel** (R2). Done when: `SceneTextPanel.test.tsx` green (edit, item change, remove, add, hint); `npm run i18n:check` + `i18n:generate -- --check` pass; `npm run lint` exit 0.
9. **Thumbnail + badge** (R5). Done when: `VideoSection.test.tsx` badge cases green; lint exit 0.
10. **Sandbox deploy + proof** (ask first). Gate ON on sandbox; a copy of the PD project's script. Done when: R1–R6 seen on screen; gate-OFF behavior unchanged on another project.

Backend steps 3–6 can deploy before the frontend: new fields are additive and written only with the gate ON.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 5**, shared send path of frame + clip handlers | Wrong reference order or roster number breaks every RC3 clip | Cards only when gated and the shot has text; gate-OFF byte-identical test; existing binding tests stay green |
| Card refs inside `references` | `frame_request` recomputed without cards → every text shot always stale | Separate `sceneTextRefs`; currency via the D9 `sceneText` record only |
| Probe touches prod | Prod data | Read only; uploads to sandbox bucket; no Firestore writes |
| Finder misses a phrasing | Line lost silently | PD adds it in the panel; step 1 records misses |
| 2-render probe is a small sample | One lucky / unlucky draw | Go / no-go only; D8 keeps measuring every gated render |
| Moving `_extract_frames` | Breaks video technical QC | Move + re-export; QC tests stay green |

## Rejected alternatives

- Card refs in `references`: breaks `_reference_pairs` currency.
- Card URL hashing in TS for currency: needs async `crypto.subtle`; a recorded text map is simpler.
- LLM finder in prompt 02: changes the frozen package schema, costs money.
- Text in the brief: stales every direction (spec fact 3).

## Proof

- R1: `test_rc3_scene_text.py`; step 1 count.
- R2: `SceneTextPanel.test.tsx`; sandbox step 10.
- R3: `shots_for` test (only `S02_SH03`, `S05_SH01`); `sceneText.test.ts` mirror.
- R4: `test_rc3_binding.py`, frame/clip handler tests; sandbox requests.
- R5: clip handler check tests; `VideoSection.test.tsx`; sandbox.
- R6: shared fixture in pytest and vitest.
- R7: gate-OFF byte-identical tests.
- `npm run lint` exit 0; i18n checks pass.
- Probe baseline: existing no-card clips in plan `440617f8` (PD reported invented text).

## Out of scope

Subtitles, time cards, accidental text where the story has none, translation, insert shots, text
composited onto the item sheet, per-story fonts, phone-screen text (finder verbs 떠 / 표시 / 뜬; decided 2026-11-19), the `CHAR:I_PAPER_NOTE` tag bug, a frame-level
read-back (clip only).

## Progress

Step 0 DONE (07a5846f): core + 12 tests green. Item rule also uses `sourceItemRefs` and the shot's single `ITEM:` asset (D3 fallback).
Step 1 DONE 2026-11-19 (script 17957ff1), read only:
- PD project `nlfRNvVcy4gqz2V8fUke` (prod, 1 run): 2 lines, 2 shots, 0 without item. `S02_B03` -> `I_PAPER_NOTE` -> `S02_SH03`; `S05_B02` -> `I_PAPER_NOTE` -> `S05_SH01`. R1 and R3 hold on real data. Note: the second line reads '고마워요, 서윤 누나.' and the first '아빠, 오늘은 다리로 가지 마세요'. Candidate misses `S05_B01`, `S05_B03` mention 쪽지 but quote nothing (correct).
- Sandbox (37 runs, 28 projects): 0 lines, 13 candidate beats, all phone messages (메시지). Only one quotes the text: `S02_B01` of `EzEiQ8WcYCyN1IiXzRMc` ("화면에는 '엄마가 할 말이 있으니까 9시쯤 연락해.' 라는 메시지가 떠 있다"), the verb is 떠 있다, not in the finder's list. The rest quote nothing.
- Read: the finder covers paper/sign phrasing ("적혀 있다") and no phone-screen phrasing. Phone messages are a gap; the PD can add the row (D4). Decided 2026-11-19 (Rafi): phone screens are out of scope; the verb list stays as is.
Step 2 probe RAN 2026-11-19 (598173bf), sandbox bucket, $1.22 (2 x $0.61), no audio, no prod writes. Scored by Rafi:
- `S02_SH03` showed '아빠, 오늘은 다리로 가지 마세요' (exact).
- `S05_SH01` showed '아빠, 오늘은 다리로 가지 마세요', not its own '고마워요, 서윤 누나.' (beat `S05_B02`: "쪽지를 펼치자 그 안에는 '고마워요, 서윤 누나.'라고 적혀 있다", so the finder's line is right).
- Cause found: the S05 **start frame already shows the S02 note text** (frame `cf100563…`), and the Minjae character sheet (a reference) also draws that note with the same words. Seedance copies the start frame; the card never had a chance. The no-card frame is what is wrong, so the probe did not test the card for S05.
- Verdict per D1: one of two, Rafi decides. A clip-only card cannot fix a shot whose frame is wrong; step 5 must put the card into the frame request too (already in the plan), and a stale-sheet text can still win.
Rafi confirmed 2026-11-19: the S05 start frame already showed the wrong note text. Decision on step 5 still open (recommended: one follow-up probe, frame with card then one clip, before building step 5).
Step 3 DONE (3744a1a8): `rc3_scene_text_enabled` gate; script handler writes `sceneText` (source auto) only when ON; 3 handler tests.
Step 4 DONE: `rc3_scene_text.current` / `texts_by_shot`; `scene_texts` param on `frame_image_current`, `frame_approved`, `clip_is_current` (compared only when passed); `rc3_carry` compares `sceneText` only when the new side has it; carry callers pass it when the gate is ON; shared fixture `tests/fixtures/rc3_scene_text_currency.json` (pytest now, vitest in step 7). `pytest -k rc3`: 1194 passed.
Step 2 follow-up probe RAN 2026-11-19 (script probe_rc3_scene_text_frame.py), $0.65: `S05_SH01` frame redrawn with the card as a last reference + one fixed sentence. Frame: old S02 text and "- Min-jae" gone, the right words present but turned sideways and partly blurred. Clip from that frame, same refs/prompt/card line: Rafi scored it EXACT (the right words). Both shots now exact with the card -> **GO for step 5**, card in frame AND clip. Probe note: no Redis on the laptop, the probe no-ops the Gemini rate limit.
Step 5 DONE: cards in frame and clip, gated. `frame_request(..., cards)` returns `sceneTextRefs` + `sentPrompt` (stored `prompt` and `references` unchanged, so currency still compares them); `bind_clip_prompt(..., cards, reference_limit)` adds the D7 line and a `scene_text` roster item; over the limit keeps the sheets and sets `sceneTextNoRoom` (frame limit = Gemini max refs, clip limit = REFERENCE_LIMIT, sheets + cards). Handlers record `sceneText`, `sceneTextRefs`, `sceneTextNoRoom` only when the gate is ON; gate OFF = same calls as before (existing tests untouched and green, plus explicit gate-off tests). Cards upload to `rc3/{project}/scene-text/{hash}.png` via `rc3_calls.upload_scene_cards`. `pytest -k "rc3 or probe or count"`: 1333 passed.
Open: restoring a frame from history (#1019) does not touch `sceneText`; check in step 10 that a restore cannot mark a wrong-text image current.
Step 6 DONE: read-back check. `app/services/video_frames.py` (frame extraction moved out of `video_technical_qc`, old private names re-exported; QC and gpu_eval tests green); prompt `rc3_scene_text_read` v1 registered and locked (lockfile +4 lines only, `scripts.prompts check` OK, 53 templates); `rc3_scene_text.check_result` (ok = every expected text exact in at least one frame, no frame with other or partial writing); `handlers/rc3_scene_text_check.check_clip` (15/50/85 %, one gemini-2.5-flash read, 60 s timeout, any error -> `ok: null`); clip handler writes `sceneTextCheck` after the clip is stored, only when the gate is ON and the shot has text. Reader parse and the live Gemini call are not exercised against a real clip yet: step 10 on sandbox (also compare the reader with a person on the two probe clips).
Step 7 DONE: frontend data. `src/lib/rc3/sceneText.ts` (`rc3ShotTexts`, `rc3SceneTextsByShot`, `rc3SceneTextsForRun`, `rc3SceneTextCurrent`: mirrors of the backend rules, `rc3SceneTextsForRun` is `undefined` for a run with no `sceneText`, so the feature-off path compares nothing); types (`Rc3Run.sceneText`, frame/clip `sceneText`, `sceneTextRefs`, `sceneTextNoRoom`, clip `sceneTextCheck`); `saveRc3SceneText` (merge, one key); D9 in `isRc3FrameImageCurrent` / `isRc3FrameApproved` / `isRc3StoryboardApproved` / `isRc3ClipCurrent`; passed by StoryboardSection, VideoSection, useRc3Upstream, finalCut, autoStart (`completesRc3Storyboard`). Shared fixture read by vitest (8 cases) + 16 `sceneText.test.ts` + 5 currency/save cases. `npx tsc --noEmit` exit 0, `npm run lint` exit 0 (existing warnings only), vitest `src/components/Mithril` + `src/lib/rc3`: 2075 passed.
Step 8 DONE: `Rc3Script/components/SceneTextPanel.tsx` (+ `sceneTextOptions`): rows with item select, text input (saves on blur, marks `source: "pd"`), remove, add row (beat + item + text, all required), "not in beat" hint, empty note. Wired in `RunDetail` after `GlossaryGaps`, shown only when `run.sceneText` is an array (gate ON) and a project is open; disabled when the run is not editable; saves through `saveRc3SceneText`. Items are listed by ID (the story pack has no item names). 10 new i18n keys (`rc3_scene_text_*`, ko + en). `SceneTextPanel.test.tsx` 8 passed; `npx tsc --noEmit` exit 0; `npm run lint` exit 0; `i18n:check` valid, `i18n:generate -- --check` up to date; `src/components/Mithril/Rc3Script` vitest 745 passed (before the test file's lint disable line, which changes no behavior). Not seen on screen yet: step 10.
Step 9 DONE (8b395e06): `VideoSection` shows "글자가 다릅니다" + the expected line only when `sceneTextCheck.ok === false` (exact, unread `null` and unchecked clips show nothing), and a "no room" warning for `sceneTextNoRoom`; `StoryboardSection` FrameCard shows the card thumbnail + text from `sceneTextRefs` under the sheets, and the no-room note. Nothing is redone automatically. 4 new i18n keys (`rc3_scene_text_mismatch/expected/no_room/card`). New tests: 3 in `VideoSection.test.tsx`, 1 in `StoryboardSection.test.tsx`; both files 123 passed; `npx tsc --noEmit` exit 0; `npm run lint` exit 0; i18n check + generate check pass.
Step 10 PARTIAL 2026-11-19 (sandbox, flag ON; data read only, run `9b6e09e4` of `nlfRNvVcy4gqz2V8fUke`):
- R1: finder on the run's `modelScript` gives `ST1` = `S02_B06` → `I_PAPER_NOTE` → '아빠, 오늘은 다리로 가지 마세요'; Rafi removed `ST1` in the panel and re-added it as `pd-1` (confirmed). `S04_B05` ("…라는 글씨가 보인다") has no writing verb, added by hand as `pd-2` (expected miss).
- R2: panel saves (`pd-1`, `pd-2`, `source: "pd"`).
- R3/R4: storyboard `ef62ce70` gives cards only to `S02_SH04`, `S04_SH04`; storyboard `d3e872c3` only to `S02_SH04`, `S04_SH05`; all other frames `sceneText: {}`, no card, no `sceneTextNoRoom`. 4 card URLs HTTP 200. Clip `S04_SH05` (plan `3a202175`) sends the card as Image 5 with the D7 line and records `sceneText`.
- R5: same clip `sceneTextCheck.ok: true` (exact at 15 %, nothing at 50 / 85 % after the tilt up): first live read-back, reader matched.
- Plans `9c717a7b`, `280d2e62` failed with `DIALOGUE_TOO_LONG: S02_SH05` (#1030 check, not #1037).
- Still open: R6 edit stales only its shot, frame-history restore, gate OFF (on-screen checks); mismatch badge not seen on real data (unit test only); `S02_SH04` clip not rendered.
- Side: `S04_SH05` again sends `CHAR:I_PAPER_NOTE` as a character sheet (separate bug, no issue yet).
Step 10 DONE 2026-11-19 (Rafi, on screen): a scene-text edit stales only the shot carrying that line (other shots and the direction stay current); a frame restored from history does not count a wrong-text image as current; a gate-OFF project shows no panel, card or badge and keeps today's currency. The "This text is no longer in the beat" hint showed for the edited rows, as designed (stored texts after the check: '아빠, 오늘은 다리로 가지 마세요!', '고마워요, 누나.'; not reverted at the time of writing).
**Prod rollout done 2026-11-19 (Rafi):** `RC3_SCENE_TEXT_ENABLED=true` in the prod env, backend then frontend deployed. #1037 closed.
