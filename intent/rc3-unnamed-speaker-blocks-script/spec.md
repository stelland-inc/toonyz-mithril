# Spec: A line with no known speaker becomes a narration beat in the RC3 script

- **Issue:** none yet (RC3 test lane, epic #979; related #1013)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted (Rafi, 2026-11-12, with the plan)
- **Date:** 2026-11-11

Sandbox only, behind the RC3 kill-switch (`RC3_ENABLED`). Backend plus one frontend note. No prompt, schema,
package or gate changes.

---

## 1. Summary

After the adaptation model (prompt 02) returns a `ready` script and before `check_script` runs, a deterministic
repair in `app/core/rc3_script.py` turns every dialogue beat with an empty `actor_refs` into an `action` beat
with `delivery: "visual"`, its text kept in quotes. The run saves without `DIALOGUE_SPEAKER_COUNT` and goes on to
direction. The run doc lists the repaired beats, and the run detail shows a quiet note naming them.

## 2. Facts (from code and sandbox, 2026-11-11)

1. `check_script` raises `DIALOGUE_SPEAKER_COUNT` for a dialogue beat with `len(actor_refs) != 1`, and
   `VOICEOVER_DISABLED` for `delivery: "voiceover"` (`contracts.py:30-32`). A non-dialogue beat only needs
   `delivery: "visual"` (`:33`). `actor_refs: []` is valid on any beat in the schema (`minItems: 0`).
2. An `action` beat with no actors already saves clean in sandbox (run `7cgUYuQ2…/7645726e`, `S04_B04`).
3. The handler validates the payload, then calls `run_check_script`, `run_check_error_refs` and `render_views`
   in that order, and writes `script`, `checkErrors`, `checkErrorRefs` and `views` in one update
   (`rc3_script_generation.py:186-200`).
4. Every model call's request and reply live in S3 (`CallRecorder`, `rc3_calls.py:97`), so the model's
   unrepaired script stays on record.
5. `render_story` prints an action beat's `text` as-is and a dialogue beat as `name: “text”`
   (`contracts.py:45`). Prompt 06 receives `render_story` output in `job_context.story_view` (`contracts.py:78`).
6. Lip-sync reads dialogue beats only (`rc3_dialogue.job_line`, `kind == "dialogue"`, `rc3_dialogue.py:65`).
   Today one beat with no speaker skips lip-sync for the whole clip (`:79-80`). An action beat is ignored, so a
   registered speaker's line in the same clip is lip-synced again.
7. The first PD edit freezes `modelScript = run.script` (`firestore.py` `apply_script_edit`). That is the
   repaired script, so "reset beat" and "reset all" return to the narration beat. `reset_beat` restores `text`
   and `actor_refs`, never `kind` (`rc3_script.py:377`).
8. The beat editor edits `text` on any kind and the speaker only on dialogue (`apply_beat_edit`,
   `rc3_script.py:354`; `ScriptBeatEditor.tsx:220`). A repaired beat has editable text and no speaker dropdown.
9. Sheets, direction missing lists, frame chips, frame checks and reference binding read `actor_refs`. A beat
   with `[]` adds nothing to any of them (`scriptRefs`, `missing_entities`, `missing_for_shot`,
   `link_asset_ids`).
10. Sandbox baseline: 3 of 4 runs on the 한여름 chapter saved with `DIALOGUE_SPEAKER_COUNT`. Two carried
    `voiceover`, one `spoken`. None had a matching speaker in `storyPack.entities`.

## 3. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | Which beats | `kind == "dialogue"` and `actor_refs` empty (missing, `[]`, or only blank strings). Nothing else. | Intent: a beat naming an unknown or several actors keeps its check error. |
| D2 | What changes | `kind` → `"action"`, `delivery` → `"visual"`, `actor_refs` → `[]`. `beat_id`, `source_refs`, `event_refs` unchanged. | Fact 1: passes the package check. Fact 2: shape already seen clean. |
| D3 | Text | Wrap in `“` `”` (the quotes `render_story` uses) unless it already starts with `“`, `"` or `「`. No speaker lead-in. | Fact 5: still reads as speech in the story view and in 06's `story_view`. The repair cannot know "the doctor", so it invents nobody. |
| D4 | Where it runs | New pure `repair_unnamed_speakers(script) -> (script, repairs)` in `app/core/rc3_script.py`. The handler calls it right after payload validation, before `run_check_script` (fact 3). | Outside the package (intent constraint). One call site. |
| D5 | Record | New run-doc field `unnamedSpeakerRepairs`: list of `{beatId, kind, delivery, text}` holding the **original** values, in script order. `[]` when nothing was repaired. Absent on older runs. | Intent open question resolved: a run-doc field, not `adaptation_changes` (package schema). Original values make a wrong call visible and reversible by hand. |
| D6 | Stored script | `script` is stored repaired. `views` and `scriptDigest` are computed on the repaired script. | Approval, direction pinning and edits all work on one script. Fact 4: the model's own version is still in S3. |
| D7 | PD note | Run detail shows an amber note under the check-result line: KO `화자가 없는 대사를 내레이션으로 표시했습니다: {beats}`, EN `Lines with no known speaker shown as narration: {beats}`. New key `rc3_script_unnamed_speaker_repaired`. Not shown when the list is empty or absent. | Intent: quiet note, not a red error. Typed `t()` with Korean first. |
| D8 | Gate | None. | Intent constraint: the repair fires only on a beat that blocks the run today, and changes nothing else. |
| D9 | PD edits | Unchanged. Repaired beats are edited like any action beat (text only); resets return to the repaired beat (fact 7). The edit route does not run the repair. | Fact 8. The repair is a one-time step on the model's reply, not a rule on PD edits. |
| D10 | Old runs | Not repaired. Re-running the script stage gives a repaired run. No backfill, no button. | Intent decision. Alternative B stays open for later. |
| D11 | Blocked replies | Not repaired: a `blocked` reply has no payload (`rc3_script_generation.py:181`). | Nothing to repair. |

## 4. Requirements

- R1. A `ready` reply with a dialogue beat whose `actor_refs` is `[]` saves with no `DIALOGUE_SPEAKER_COUNT` and
  no `VOICEOVER_DISABLED` from that beat. The beat is `action`, `visual`, `actor_refs: []`, and its text is the
  original in `“…”`.
- R2. `unnamedSpeakerRepairs` lists every repaired beat with its original `kind`, `delivery` and `text`, in
  script order. It is `[]` for a reply with nothing to repair.
- R3. A dialogue beat with an unknown actor, or with two actors, is not repaired and still raises its error.
- R4. Every other beat is byte-identical to the model's reply, and `views.scriptDigest` equals
  `contracts.digest` of the stored (repaired) script.
- R5. Text that already starts with a quote mark is not quoted again.
- R6. The run detail shows the D7 note with the repaired beat ids when the list is non-empty, and no note when it
  is empty or absent.
- R7. A beat edit and "reset beat" on a repaired beat succeed and keep it an action beat.
- R8. Repairing the three stored error scripts from the sandbox baseline (fact 10) gives `check_script == []`
  with the death-notice line present in each.

## 5. Risks and proof

- **Risk: the model ignored a registered speaker,** and the repair hides it as narration. Fact 10: none of the
  baseline beats had one. The D7 note and D5 original values make it visible, and the PD can rewrite the text.
  The proof counts it (step 4).
- **Risk: a narration beat is the wrong shot.** Direction may stage the line as an action instead of a voice.
  Accepted: the same as any narration beat, and today the run cannot reach direction at all.
- **Risk: the line is not heard.** Accepted (intent): today it would ship silent anyway (fact 6), and a named line
  in the same clip now gets lip-synced again.

Proof:

1. Unit (`tests/test_rc3_script_core.py`): fixture beat `B2` with `actor_refs: []` as `spoken`, then as
   `voiceover` → repaired as R1, record as R2, `run_check_script` clean. Unknown and two-actor cases unchanged (R3).
   Untouched beats equal (R4). Already-quoted text kept (R5). A script with nothing to repair returns `[]` and an
   equal script.
2. Handler (`tests/test_rc3_script_handler.py`): a reply with an empty-speaker dialogue beat stores the repaired
   script, `checkErrors == []`, `unnamedSpeakerRepairs` with one entry, and a digest over the repaired script
   (R1, R2, R4). A clean reply stores `unnamedSpeakerRepairs == []`.
3. Route (`tests/test_rc3_script_route.py`): text edit and reset-beat on a repaired beat return 200 and keep
   `kind: "action"` (R7).
4. Frontend (`RunDetail.test.tsx`): note with beat ids for a non-empty list; no note for `[]` or absent (R6).
   `npm run i18n:generate -- --check` passes.
5. Offline, free, read-only: run `repair_unnamed_speakers` + `run_check_script` on the stored scripts of
   `OFfO2U7z…/7c9d5589`, `X4NtOFTy…/c5f3482c`, `UP4g0O8q…/7a61a148` (R8). Count repaired beats whose
   speaker matches an entity: expect 0.
6. Sandbox (paid, needs go-ahead): re-run the script stage on the `OFfO2U7z…` source. `checkErrors` empty, the
   note names the death notice, and direction starts.

## 6. Open questions

None blocking. Filing an issue for this change (or folding it into #1013) is still open in the intent.
