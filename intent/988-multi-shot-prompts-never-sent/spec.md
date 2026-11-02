# Spec: Multi-shot clip prompts reach Seedance

- **Issue:** #988
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-31

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).

---

## 1. Summary

What the code showed:

1. **The shots are read and then dropped.** `build_direction_analysis_result` clamps `shots_a-d`
   (`core/direction_analysis.py:52-53`), uses them only to decide the clip is multi-shot and clear
   its beats (`:55`), and returns `shots_a` to the caller for `final_shot` (`:89`, `:94`). Nothing
   `shots*` reaches the stored doc.
2. **The assembler has no multi-shot branch.** `assemble_video_prompts` is `beat` when `beats` is
   non-empty, else `legacy` (`core/video_prompt.py:65-74`). A multi-shot clip has its beats
   cleared, so it is `legacy`.
3. **The legacy text is empty where it matters.** The multi-shot rule asks for `shots_X`
   *instead of* `dynamic_description_X` (`prompts/direction_analysis.py:664-665`), and legacy's
   `Camera:` is the dynamic description. Offline repro (intent, Problem):
   `Action: … Camera:  Setting: … Style & Mood: …`.
4. **The rule also tells multi-shot clips not to write `avoid`** (`BEATS_RULE_TEXT`,
   `prompts/direction_analysis.py:683`), and the beat format's default `ALWAYS_AVOID` starts with
   `cuts` (`core/direction_beats.py:28`). So a multi-shot `Avoid:` line has to be built here, and
   without `cuts`.
5. **The trailer needs no logic change.** It sends `directionAnalysis.videoPrompts[variant]` and
   copies `videoPrompts.format` into `promptSource.format`
   (`WebnovelTrailer/utils/effectivePrompt.ts:47-52`). Only the `format` type widens.
6. **`video_prompt.py` is outside the `direction_analysis_video` content hash.** The hash covers
   `direction_beats.py` (`prompts/direction_analysis.py:1072`), not the assembler. Editing the
   assembler needs no version bump as long as `direction_beats.py` is not touched.

The design in one line: **store the clamped shots on the doc as `shotsA-D`, and give the one
assembler a `multi_shot` branch that renders them with a shared Setting, Style & Mood, Lighting and
an `Avoid:` without `cuts`.**

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Shape of the prompt | Intent, Open questions (originator 2026-10-31) | §5.2, line for line |
| One assembler (#987) | `core/video_prompt.py` | The branch lives there; nothing in TS |
| Non-multi-shot text byte-identical | `tests/fixtures/video_prompt_parity.json` | Fixture stays green unchanged; the branch keys on a field old docs don't have |
| Prompt management | `direction_beats.py` in the hash | `direction_beats.py` is not edited. The multi-shot avoid list lives in `video_prompt.py`. No prompt text changes, no version bump |
| Feature gates | New gates default OFF | No new gate: `MULTI_SHOT_CLIPS_ENABLED` already decides whether any clip gets shots (C2) |
| Backend handler pattern | Pure logic in `app/core/` | Both changes are in `app/core/`; the handler is untouched |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | `build_direction_analysis_result` stores the clamped shots as `doc["shotsA"]`…`doc["shotsD"]` (list of `{action, camera}`; `[]` when the variant has fewer than 2 valid shots). A clip with no valid shots on any variant stores all four as `[]`. | Unit test on the built doc |
| FR2 | `assemble_video_prompts` returns `format: "multi_shot"` when any `shotsX` is non-empty, before the beat and legacy checks. | Unit test |
| FR3 | The multi-shot text per variant is §5.2. A variant with no shots uses the first variant (A→D) that has them. | Unit tests |
| FR4 | The multi-shot `Avoid:` never contains `cuts`. | Unit test |
| FR5 | `PromptSource.format` accepts `"multi_shot"` (`models/job.py:100`); the TS types accept it (`firestore/types.ts:1484`, `:1496`; `video/orchestrator/submit/route.ts:59`). | Model round-trip test; `tsc` |
| FR6 | Every doc without non-empty `shotsX` gets the text it gets today, byte for byte. | Parity fixture, unchanged |
| FR7 | `finalShot` is unchanged for every clip. | `test_final_shot.py`, unchanged |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | No LLM call is added or changed. `direction_analysis_video` keeps its text and version (`v7`). |
| NFR2 | No stored doc is rewritten. No backfill: no multi-shot Direction Analysis doc exists (intent, Measurement). |
| NFR3 | Story Adaptation, clip splitting, durations (12/15s) and image-to-video are untouched. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Who gets shots | `shot_count` lookup, only when `MULTI_SHOT_CLIPS_ENABLED` | `handlers/direction_analysis_generation.py:235-243` |
| Shot schema | `{shot_index, action, camera}` per item | `prompts/direction_analysis.py:236-247` |
| Rule | All variants, exactly 2 items; shot 2 opens with `cut to [size], [angle]`; no `avoid`/`beats` | `prompts/direction_analysis.py:662-676`, `:683` |
| Clamp | ≥2 items with a non-empty `action`, capped at 2, else `None` | `core/direction_analysis.py:11-22` |
| Doc build | No `shots*` stored; beats cleared on multi-shot | `core/direction_analysis.py:52-93` |
| Merge write | Per-part `set(merge=True)`; lists replace, maps deep-merge | `core/direction_analysis.py:91-92` comment |
| Assembler | `beat` / `legacy` | `core/video_prompt.py:65-74` |
| Stamp | `videoPrompts`, version, job id; storyboard `videoPrompt*` from the same result | `core/video_prompt.py:77-85` |
| finalShot input | `_legacy_shot_text(doc, built["shots_a"])` renders `Shot N: …, camera ….` | `core/final_shot.py:56-70`, `:106` |
| Trailer | Sends `videoPrompts[variant]`, stamps `format` from `videoPrompts.format` | `WebnovelTrailer/utils/effectivePrompt.ts:47-52` |
| Format type | `"beat" \| "legacy"` in Python and TS | `models/job.py:100`; `firestore/types.ts:1484`, `:1496`; `submit/route.ts:59` |

---

## 5. Design

### 5.1 Storing the shots

In `build_direction_analysis_result`, after the clamp:

```python
shots = {v: _clamp_shots(da.get(f"shots_{v.lower()}")) or [] for v in "ABCD"}
is_multi_shot = any(shots.values())
...
direction_analysis_doc.update({f"shots{v}": [_shot_fields(s) for s in shots[v]] for v in "ABCD"})
```

- `_shot_fields` keeps `action` and `camera`, stripped. `shot_index` is dropped: order is the
  list order.
- Written on **every** clip, `[]` when not multi-shot, in both the beat and the legacy branch.
  The per-part write is a merge, so a clip that was multi-shot on an earlier run must have its
  shots overwritten, the same reason `beats=[]` is written explicitly today.
- `shots_a` in the return value stays as is, so `final_shot` reads exactly what it reads today
  (FR7).

### 5.2 The multi-shot branch

`core/video_prompt.py`:

```python
MULTI_SHOT_AVOID: tuple[str, ...] = tuple(a for a in ALWAYS_AVOID if a != "cuts")
# → ("camera shake", "flickering light")

def _multi_shot_prompt(da: dict, variant: str) -> str:
    shots = _variant_shots(da, variant)          # own shots, else first A→D that has them
    parts = [f"Shot {i}: {s['action']}, camera {s['camera']}." for i, s in enumerate(shots, 1)]
    parts.append(f"Setting: {da.get('staticDescription') or ''}")
    parts.append(f"Style & Mood: {da.get('styleMood') or ''}")
    if da.get("lightingNotes"):
        parts.append(f"Lighting: {da['lightingNotes']}")
    parts.append(f"Avoid: {', '.join(MULTI_SHOT_AVOID)}")
    if da.get("archetypeCategory") == "dialogue" and da.get("audioNotes"):
        parts.append(f"Audio: {da['audioNotes']}")
    return "\n".join(parts)
```

Example, for the intent's repro doc:

```
Shot 1: Mina turns to the window, camera slow push in.
Shot 2: cut to close-up, eye level: Mina's hand tightens on the letter, camera static.
Setting: dim study, rain on glass
Style & Mood: quiet dread
Lighting: cold window light
Avoid: camera shake, flickering light
```

Choices inside the agreed shape:

- **Shot line** reuses the `Shot N: {action}, camera {camera}.` wording the deleted Python renderer
  used and `_legacy_shot_text` still uses, so the shot text `finalShot` parses and the shot text
  sent are worded the same.
- **No `Action:` line.** The shots carry the actions; `narrativeAction` would describe the clip as
  one action and pull against the cut.
- **`Lighting:` only when non-empty**, as the beat format does.
- **`Avoid:` is fixed.** The rule tells multi-shot clips not to write `avoid`, and
  `negativeConstraints` has never been sent by any format; adding it here would be the first and
  only format to send it (C3).
- **`Audio:` for dialogue**, as both other formats do.
- **Newline joins**, as the beat format does (`build_beat_prompt`). Legacy's single-space join is
  a kept quirk of the old TS assembler, not a convention to copy.

`assemble_video_prompts` checks multi-shot first:

```python
if _has_shots(da):
    return {"format": "multi_shot", **{v: _multi_shot_prompt(da, v) for v in VARIANTS}}
if _has_beats(da): ...
```

Order matters only defensively: the builder never stores both beats and shots.

### 5.3 The format value

`"multi_shot"` added to `PromptSource.format` and the three TS types. Nothing branches on the
value; the trailer copies it through (§1 item 5).

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| Storyboard clip `directionAnalysis` | + `shotsA-D` (lists) | Missing = not multi-shot; the assembler treats it as today |
| `directionAnalysis.videoPrompts.format` | can be `multi_shot` | Old docs keep `beat`/`legacy` |
| Storyboard clip `videoPrompt*` | Multi-shot clips get the §5.2 text on the next Direction Analysis run | Saved values untouched |
| Video job `prompt_source.format` | can be `multi_shot` | Unchanged |

## 7. Deploy order

One step: backend and the TS type widening together. The backend can ship first on its own. A
frontend without the widened type still sends the string (the type is compile-time only) and the
backend model then accepts it.

## 8. Security

No new input or trust boundary. `shotsA-D` come from the same model output as every other
Direction Analysis field, already clamped.

## 9. Testing

| Layer | Tests |
|---|---|
| Parity | `video_prompt_parity.json` unchanged and green; `test_fixture_covers_both_formats` widened to allow `multi_shot` only if a multi-shot fixture is added |
| Assembler | Multi-shot text exact for the repro doc; per-variant shots; variant fallback; no `Lighting:` when empty; dialogue `Audio:`; `Avoid:` has no `cuts`; a doc with `shotsA-D: []` is beat/legacy as before |
| Builder | Shots stored on multi-shot clips; `[]` on beat and legacy clips; single valid shot → `[]`; `shots_a` return value unchanged |
| finalShot | `test_final_shot.py` unchanged and green |
| Model | `PromptSource(format="multi_shot")` round-trips through `JobSubmitRequest` → `JobDocument` |
| Guards | `pytest`, prompt lockfile guard (green with no relock), `npx tsc --noEmit`, `npm run lint` exit code |
| Sandbox (child 2) | Intent's done check (§10) |

## 10. Delivery plan (child issues, one at a time)

1. **Store shots and assemble them.** §5.1–§5.3, the tests above. No sandbox spend.
2. **Sandbox done check (paid).** Pick a sandbox project with a `shotCount: 2` clip
   (`o53AMbRqrxomCSIxN1Sr` part 3 or `HPWUgYOkx1ljPBhAyTuU` part 5), run Storyboard (Direction
   Analysis auto-chains), then `scripts/audit_multi_shot_prompts.py --project-id <PID>`: shots
   stored, `videoPrompts.format == "multi_shot"`, both shot lines in the stored text. Render that
   clip once on Seedance and read the job: `resolved_prompt` has both shots,
   `prompt_source.format == "multi_shot"`. The same run records whether Gemini left
   `dynamic_description_X` empty. Watch the render for whether Seedance actually cuts.

---

## 11. Concerns and policy conflicts

**C1. Seedance may not cut.** The prompt can describe two shots and the render can still come out
as one. That is a model-capability question this issue can't fix; child 2 records what happens.
If it doesn't cut, the fallback is clip splitting for these scenes too, which is PD's call.

**C2. No new gate.** The branch only fires on docs with stored shots, which only exist when
`MULTI_SHOT_CLIPS_ENABLED` made Direction Analysis ask for them. Every other clip is proven
byte-identical by the unchanged parity fixture. A second gate would guard nothing the first
doesn't.

**C3. `negativeConstraints` stays unsent.** The model writes it for every clip and no format has
ever sent it. Sending it only for multi-shot clips would make this the one format with
clip-specific avoids from that field, untested. Left out; revisit with the beat format if PD wants
clip-specific avoids.

**C4. Shot 2 starts lower-case.** The rule has the model write `cut to …` inside `action`, so the
line reads `Shot 2: cut to close-up, …`. Not rewritten here; the words are the model's.

---

## 12. Open questions

None. The two PD questions were answered in the intent (originator, 2026-10-31).

Next step: `plan.md`, then child 1.
