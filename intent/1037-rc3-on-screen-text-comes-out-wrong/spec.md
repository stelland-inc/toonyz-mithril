# Spec: RC3 on-screen text comes out wrong

- **Issue:** #1037 (task 5 of #1031, sub-issue of #979)
- **Intent:** `intent.md` (accepted 2026-11-19)
- **Status:** accepted
- **Date:** 2026-11-19

## 1. Summary

A written line the story quotes on an object (note, letter, phone, sign) is found when the RC3
script is made, kept on the run as a short list the PD can correct, and carried by **code**, not by
a model, to every shot whose beats show it. For those shots Mithril draws the exact words on a
plain paper card (Pillow, bundled Noto Sans KR), sends the card as one more reference image to frame
and clip, and adds one fixed line to the prompt naming the words. After a clip renders, three of its
frames are read back and the shot is flagged when the words are missing or different.
Everything sits behind `RC3_SCENE_TEXT_ENABLED` (default OFF). A paid probe runs first and decides
whether the card is worth building past the probe.

Facts this rests on (read 2026-11-19):

1. The PD's project `nlfRNvVcy4gqz2V8fUke`: beats `S02_B03` and `S05_B02` hold the lines as
   `'…'라고 적혀 있다`. `S05_B02` lists `I_PAPER_NOTE` in `actor_refs`; `S02_B03` does not, but its
   shot `S02_SH03` has the single item asset `ITEM:I_PAPER_NOTE`.
2. Direction kept both lines; the newest storyboard dropped both (intent). Any fix that depends on
   05 or 06 copying text keeps this run-to-run loss.
3. `brief.text_policy` is part of the direction context (`contracts.py:78`, `rc3_video.py:207`), so
   writing scene text into the brief would stale every direction. It is left empty.
4. Clip prompts get a roster line per reference (`rc3_binding.bind_clip_prompt`, `Image 3: 종이쪽지
   (item sheet).`). `REFERENCE_LIMIT = 8` (`rc3_video.py:25`).
5. `provider_text_check` ignores quoted spans (`rc3_language.py:56`), so a quoted Korean line in an
   English prompt is not flagged by #1010.
6. A Korean font is already bundled: `mithril-backend/app/assets/fonts/NotoSansKR-Variable.ttf`.

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Probe first, 2 renders.** Before any product code, a script renders `S02_SH03` and `S05_SH01` once each **with** the card (PD project refs, same start frame and prompt as their newest clips in plan `440617f8`), both submitted in parallel (~$1.2–2, a few minutes, go-ahead needed). The control is free: those two newest clips are already no-card renders of the same shots. Scored by a person (watch both). Both exact: build all. Neither: stop, D6–D7 are not built; D2–D5 and D8 still ship (the PD sees and is warned). One of two: Rafi decides. | Intent: measure before building. Cut from ~10 renders to 2 (Rafi 2026-11-19, time); the existing clips replace the no-card arm. Deviation from the intent's ~5-shot probe. |
| D2 | **Finder, deterministic, at the script step.** When the `rc3_script` job completes, `rc3_scene_text.find(script)` scans each beat's `text` for a quoted span (`'…'`, `"…"`, `“…”`, `「…」`) followed within a few characters by 적혀 / 적힌 / 쓰여 / 쓰인 / 새겨. One entry per match. No LLM call. | Free and repeatable; both PD lines match. Written objects only (intent): speech quotes are not followed by these verbs. Misses are fixed by the PD (D4). |
| D3 | **Item.** The entry's item is the `I_…` ref in the beat's `actor_refs`; else, when the beat's shot has exactly one `ITEM:` asset, that one; else none (the PD picks). One item can carry a different text per shot (intent). | Fact 1. |
| D4 | **Storage.** `rc3Runs/{run}.sceneText = [{id, beatId, itemId, text, source: "auto" \| "pd"}]`. Not in the brief (fact 3). The Script step shows the list under the script ("화면 속 글자"): edit text, change item, remove, add (pick beat + item, type text). A row whose text no longer appears in its beat shows a hint. Edits write the list only. | PD can see and correct (intent). Separate field so a text fix never stales direction. |
| D5 | **Which shots.** A shot shows an entry when the shot's `primary_beat_ids` contain the entry's `beatId`. Computed by code from the direction, never by 03 / 05 / 06. | Fact 2: the loss is at 05; code does not drop it. |
| D6 | **Text card.** `rc3_scene_text.render_card(text)`: 1024×768 off-white paper, dark ink, Noto Sans KR (fact 6), centered, wrapped, one default for every story (intent). Uploaded once to `rc3/{project}/scene-text/{sha256(text)[:16]}.png`; same text = same file. Free. | Exact words by construction; no model writes them. |
| D7 | **Reference + prompt line.** For a D5 shot the card is appended as a reference to the frame request and the clip request, after the item's sheet, and the roster gets one fixed line: `Image N: the words written on {item name}. Show exactly '{text}' on it; add no other writing.` The card counts toward `REFERENCE_LIMIT`; a shot that would exceed it keeps its other references and is flagged `scene_text_no_room` instead (no silent drop). | Fact 4/5: same roster pattern, Hangul only inside quotes. |
| D8 | **Read-back check.** After a D5 shot's clip is stored, ffmpeg takes frames at 15 / 50 / 85 % and one `gemini-2.5-flash` call reads the written text visible on paper in each (new backend prompt `rc3_scene_text_read`, `v1`, locked). Normalized compare (drop spaces and punctuation). `ok` when at least one frame shows the exact text and no frame shows other writing. Result on the clip: `sceneTextCheck: {expected, frames: [{at, seen}], ok}`. Log-only on error (`ok: null`). | Intent: a wrong clip is flagged, not shipped silently. Text may appear mid-shot, so "at least one frame". Cost well under $0.01 per shot. |
| D9 | **Currency.** Frame and clip record `sceneText: {[itemId]: text}` they were made with (`{}` when none). They are current only when that equals the shot's D5 set now. Old docs without the field read as `{}`, so turning the gate on stales only shots that now carry text. Frontend mirrors the rule with a shared fixture. | A text fix redoes only that shot (#1027 style); no automatic spend. |
| D10 | **PD view.** Video step: a flagged clip (D8 `ok: false` or `scene_text_no_room`) shows a badge "글자가 다릅니다" with the expected line; nothing is redone automatically. Storyboard step: a D5 frame shows the card thumbnail beside its references. | PD decides (intent: no insert shot). |
| D11 | **Gate.** `RC3_SCENE_TEXT_ENABLED` (backend, default OFF). Off: no finder, no card, no prompt line, no check; prompts and requests byte-identical to today. The frontend list and badges show only when the run or clip has the fields. | New behavior default OFF; sandbox first. |

## 3. Requirements

- R1 Finder (D2, D3) finds both lines in the PD project's script and links both to `I_PAPER_NOTE`.
- R2 The PD can edit, remove and add entries; the list survives reload (D4).
- R3 Shots `S02_SH03` and `S05_SH01` are the D5 shots for that project; no other shot is.
- R4 Frame and clip requests for a D5 shot carry the card and the D7 line; other shots unchanged.
- R5 A clip of a D5 shot has `sceneTextCheck`; a mismatch shows the D10 badge.
- R6 A text edit stales only the shots that show that entry (D9).
- R7 Gate off: byte-identical requests, no new fields written.

## 4. Data

| Where | Field | Notes |
|---|---|---|
| `projects/{p}/rc3Runs/{r}` | `sceneText[]` | D4; absent = `[]` |
| `…/storyboards/{s}/frames/{shot}` | `sceneText` | D9 record |
| `…/videoPlans/{plan}/clips/{shot}` | `sceneText`, `sceneTextCheck` | D9, D8 |
| S3 | `rc3/{project}/scene-text/{hash}.png` | D6 |

No migration. Old runs, frames and clips load unchanged.

## 5. Design

### 5.1 Backend
- New `app/core/rc3_scene_text.py`: `find`, `item_for`, `shots_for` (D5), `render_card`, `normalize`, `matches` (D8 compare). Pure except `render_card` (Pillow).
- `rc3_script_generation`: after the script is stored, write `sceneText` when gated.
- `rc3_frame_generation` / `rc3_clip_generation`: when gated and the shot has entries, upload card, append reference + roster line (in `rc3_binding`), record `sceneText`.
- `rc3_clip_generation`: after store, run the D8 check (fail-open).
- `rc3_carry` / `rc3_video.clip_is_current` / frame currency: D9.
- New prompt `app/prompts/rc3_scene_text.py` registered in `ALL_PROMPT_TEMPLATES`, lockfile.
- `config.py`: `rc3_scene_text_enabled: bool = False`.
- Probe: `scripts/probe_rc3_scene_text.py` (D1), dry run by default.

### 5.2 Frontend
- `types.ts`: `Rc3Run.sceneText`, frame/clip `sceneText`, `sceneTextCheck`.
- `rc3Runs.ts`: `saveRc3SceneText(projectId, runId, list)`; D9 rule in `isRc3ClipCurrent` and frame currency.
- `Rc3ScriptStep`: `SceneTextPanel` (D4). `Rc3StoryboardStep`: card thumbnail. `VideoSection`: D10 badge.
- i18n keys, ko first.

## 6. Tests

- `test_rc3_scene_text.py`: finder on the two PD beats + speech-quote negatives; item rule; shots rule; card renders (non-empty PNG, the font has a glyph for every character of the text); `matches` normalization.
- `test_rc3_binding.py`: D7 line and order; limit case gives `scene_text_no_room`.
- Handler tests: gate off byte-identical; gate on adds card + record; check stored, error → `ok: null`.
- Shared fixture `rc3_scene_text_currency.json` used by pytest and vitest (D9).
- `SceneTextPanel.test.tsx`: edit / remove / add / hint; `VideoSection.test.tsx`: badge.

## 7. Risks and proof

| Risk | Mitigation |
|---|---|
| Seedance ignores or garbles the card | D1 probe decides before D6–D7 are built |
| 2 renders is a small sample (one lucky or unlucky draw) | Read as go / no-go only; the D8 check keeps measuring every gated render after ship |
| Finder misses a phrasing (e.g. `쓰여 있었다` far from the quote, unquoted text) | PD adds the row (D4); sandbox count records misses |
| Card pushes a shot over 8 references | D7 flag, never silent drop |
| Reader (D8) misreads stylized ink | Flag only, never blocks; probe compares reader with a person |
| Gate on stales old note shots | Intended (they were wrong); no auto spend |

Proof on sandbox: R1–R6 on a copy of the PD project's script; R7 by the gate-off handler tests.

## 8. Out of scope

Subtitles, time cards, accidental text where the story has none, translation, insert shots,
compositing text onto the item sheet itself, per-story fonts, the `CHAR:I_PAPER_NOTE` tag bug.

## 9. Open questions

None. Answered 2026-11-19 (Rafi): D8 pass rule stays "exact in at least one frame, no other
writing in any frame"; D1 cut to 2 renders.
