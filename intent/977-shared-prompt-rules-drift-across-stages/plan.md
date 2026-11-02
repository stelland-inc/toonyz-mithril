# Plan: One set of common rules for Story Adaptation, Storyboard and Direction Analysis

Source: intent/977-shared-prompt-rules-drift-across-stages/intent.md, spec.md
Issue: #977
Status: accepted
Date: 2026-10-27

## Context
The CEO's 10/27 "Common Required Rules" asks for one rules block in front of the text-to-video
prompts, replacing the copies each stage carries today. Those copies drift and contradict each
other (Storyboard requires character IDs, Direction Analysis bans names; Stage 4 asks for
subtitles the video doesn't have). The spec scopes it to rules 1–7 across nine backend templates,
behind `COMMON_PROMPT_RULES_ENABLED` (default OFF), with OFF byte-identical to today. Rule 8 is
#973; the character-reference A/B is #978. All spec open questions were answered 2026-10-27;
measurement is `text-to-video` only.

Backend only. No frontend, schema or Firestore change except a job meta flag.

## Files that change

Backend (`mithril-backend/`):

| File | Change | Req |
|------|--------|-----|
| `tests/common_rules_fixtures.py` (new) | Fixed render inputs for the 9 templates (reuses the shapes in `test_storyboard_dialogue_prompt.py`, `test_story_adaptation_dialogue_prompt.py`, `test_direction_analysis_video_prompt.py`) | FR8 |
| `tests/golden/common_rules/*.txt` (new) | Today's renders, committed in step 1 | FR8 |
| `tests/test_common_rules_golden.py` (new) | Gate-OFF render == golden; `UPDATE_GOLDEN=1` rewrites | FR8 |
| `scripts/audit_common_rules.py` (new) | Read-only audit M1–M6, same CLI shape as `scripts/audit_direction_shots.py` | spec §5.1 |
| `app/prompts/common_rules.py` (new) | Word lists, rule texts, `render_common_rules(stage, character_slot=None)`, `COMMON_RULES_HASH_EXTRA` | FR1, FR4, FR5, FR7 |
| `app/prompts/direction_analysis.py` | Lists re-exported from `common_rules` (same names/contents/order); system prompts split into named parts; builders take `common_rules: bool`; v3→v4, v5→v6 | FR1, FR2, FR5, FR7 |
| `app/prompts/story_adaptation.py` | `_build_prompt` / animation / trailer, `_build_action_script_prompt`, `_build_reasoning_prompt` take `common_rules`; removable lines conditional; v20→v21, action script v2→v3, reasoning v1→v2 | FR1–FR3, FR6 |
| `app/prompts/storyboard.py` | `_render_free_form`, `_render_trailer`, `_render_slot` take `common_rules`; v9→v10, v5→v6, v4→v5; `STORYBOARD_PROMPT_ENGINE_VERSION` v8→v9 | FR1, FR2, FR4, FR5 |
| `app/prompts/expression_dictionary.py` | Lead-in line for the dictionary table when the rule sentence is dropped | FR2 |
| `app/prompts/storyboard_derive.py` | `build_derive_prompt` takes `common_rules`; v2→v3 | FR1, FR2 |
| `app/config.py` | `common_prompt_rules_enabled: bool = False` | NFR1 |
| `app/workers/handlers/story_adaptation_generation.py` | Read gate once per job; pass to `_build_prompt` (`:1553`), reasoning (`:194`), action script (`:291`); `common_rules` in each `meta` | FR9 |
| `app/workers/handlers/storyboard_generation.py` | Same for slot (`:1207`), free-form (`:2203`), trailer (`:2420`, `:2497`), derive (`:1931`) | FR9 |
| `app/workers/handlers/direction_analysis_generation.py` | Same for story (`:279`) and video (`:337`) | FR9 |
| `prompts.lock.json` | 9 relocked entries | NFR3 |
| `tests/test_common_rules.py` (new) | Module: stage map, exemption, slot defaults, list equality | FR4, FR5, FR7 |
| `tests/test_common_rules_render.py` (new) | Gate ON per template: block once at front, removed phrases absent, subtitle absent, reasoning asks for ID | FR1–FR3, FR6 |
| `tests/test_common_rules_meta.py` (new) | Handlers record `common_rules` | FR9 |

Docs: this plan.

## Order of work
Each step is one commit, tree green (`pytest`, `python -m scripts.prompts check`).

**Child 1 — baseline (read-only, free)**
1. Fixtures + golden renders + golden test on today's code (FR8). Done when: `pytest tests/test_common_rules_golden.py` passes with no prompt edits; 9+ golden files committed (both Stage 4 modes; Storyboard V1, V2, trailer, slot, derive; DA story; DA video with and without roster).
2. `scripts/audit_common_rules.py` M1–M6 (spec §5.1). Run on sandbox, `text-to-video` projects only. Done when: counts and matched terms are posted on #977; nothing written to Firestore.

**Child 2 — module, no behavior change**
3. `app/prompts/common_rules.py`: lists moved, rule texts (Korean, CEO content, rule 1 = "don't contradict the source", rule 2 with today's detail, verbatim exemption on 5/6), renderer with the stage map from spec §5.4 and slot defaults from §5.5, `COMMON_RULES_HASH_EXTRA` (FR4, FR5, FR7). `direction_analysis.py` re-exports `AGE_BLIND_*`, `ANTISLOP_*`, `ANTISLOP_STILLNESS_TERMS_*`. Done when: `test_common_rules.py` green; `test_direction_analysis_qa.py`, `test_series_video_guide.py` unchanged and green; golden green; `scripts.prompts check` passes with **no** lockfile change.

**Child 3 — Stage 4, gate OFF**
4. `common_prompt_rules_enabled` in `config.py` (NFR1).
5. Story Adaptation main + action script + reasoning take `common_rules`; ON = block first, spec §5.4 lines dropped (subtitle line, invent/character lines, 언어 규칙, dialogue prefix/ID bullets, NAME-as-subject, `primary_focus` as ID); `_hash_extra` += `COMMON_RULES_HASH_EXTRA`; bump v21 / v3 / v2; relock (FR1–FR3, FR6, NFR3). Done when: golden (OFF) green; render tests ON green; `scripts.prompts check` green.
6. Handler reads the gate **once at job start**, passes it to all three builders and the gate-feedback reruns, adds `"common_rules"` to each `meta` (FR9). Done when: meta test green.

**Child 4 — Storyboard, gate OFF**
7. Free-form, trailer, slot, derive take `common_rules`; ON drops `_DIALOGUE_PREFIX_RULE` / `_DIALOGUE_ID_RULES`, the free-form "절대 창작 금지" body (headline stays), the vague-reference items, the `EXPRESSION_ENFORCEMENT_RULE` sentence (table stays with a lead-in), derive's no-invention line; bump v10 / v6 / v5 / v3; engine v9; relock (FR1, FR2, FR4, FR5). Done when: golden, render, `test_storyboard_dialogue_prompt.py`, lock check green.
8. Handler wiring at the five render sites + meta (FR9). Done when: meta test green.

**Child 5 — Direction Analysis, gate OFF** (riskiest)
9. Split `STORY_MASTER_SYSTEM_PROMPT` and `VIDEO_MASTER_SYSTEM_PROMPT` into named module-level parts, and keep both names as the assembled OFF string (builders untouched in this commit). Commit this **alone**. Done when: golden byte-identical, and `scripts.prompts check` passes with no lockfile change (the hash covers the builder source plus the assembled string, both unchanged).
10. ON: block first; drop 표현 규칙 / Age-Blind / Antislop sections; video pass gets a one-line stillness ban with the hold exception; back-references at narrative_action, beats, roster reworded to "공통 규칙 …"; slot text for `da_story` / `da_video` per spec §5.5 (FR1, FR2, FR5). Done when: render tests ON green; `test_direction_analysis_video_prompt.py`, `test_prompt_no_handheld.py` green.
11. Handler wiring (`:279`, `:337`) + meta (FR9).

**Child 6 — sandbox ON + measure**
12. Set `COMMON_PROMPT_RULES_ENABLED=true` on the sandbox worker. Run 5 new `text-to-video` projects through to video. Rerun the audit. Done when: before/after table posted on #977.

**Child 7 — prod ON, then cleanup**
13. Prod ON if thresholds in Proof hold. Two weeks later: remove OFF paths + golden files, bump versions, relock.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 9, splitting the DA system-prompt f-strings** | A stray space or newline changes the live DA prompt with the gate OFF | Separate commit; golden byte-equality is the gate; no behavior change allowed in that commit |
| Bare `C_` IDs reach Seedance (spec C4) | Action script now writes IDs into `clip_narrative`; if DA copies one into `narrative_action`, the legacy `Action:` line sends it raw | DA slot forbids bare IDs outside `beats`; audit M3 before/after; prod blocked if M3 rises |
| Gate flipped mid-pipeline | DA auto-chains after Storyboard and reads the gate at its own start, so one project can mix ON and OFF | Flip only on sandbox between projects; job meta records the state per job |
| Same version, two texts (spec C2) | Provenance by version can't tell ON from OFF | `common_rules` in job meta; both paths hashed |
| Storyboard gets three new rules (C6) | New behavior with no linter | Audit M1, M6 before/after |
| `focusCharacter` behavior changes (C3) | Reasoning now returns IDs; any code expecting names breaks | `_seed_focus_character` only copies the value; #954 already expects IDs; audit M5 |
| Prompt length | Gemini prompts grow by the block | Block replaces existing copies; NFR4 cap checked in render test |

## Rejected alternatives
- **Sibling templates** (shot-plan precedent): doubles nine large templates; drift between copies is the problem this issue fixes.
- **Ungated in-place bump** (#969 precedent): Storyboard gets new rules, which is new behavior, so the team norm (default OFF) applies.
- **Gemini `system_instruction`**: only one handler uses it; would need provider plumbing in every stage and wouldn't cover the OpenAI/Anthropic routes the per-stage LLM env vars allow.
- **Deleting DA's "no character names" outright** (CEO table): lets names or bare IDs into fields that reach Seedance; moved into the rule 3 slot instead.

## Proof
- FR1, FR2, FR3, FR6: `tests/test_common_rules_render.py` (gate ON, per template).
- FR4, FR5, FR7: `tests/test_common_rules.py`; existing `test_direction_analysis_qa.py`, `test_series_video_guide.py`.
- FR8: `tests/test_common_rules_golden.py`.
- FR9: `tests/test_common_rules_meta.py`.
- NFR1: config default test in `test_common_rules.py`.
- NFR3: `python -m scripts.prompts check`; `test_prompt_lockfile.py`, `test_prompt_version_guard.py`.
- NFR4: render test asserts block length cap.
- NFR2, NFR5, NFR6: by review — no schema, no i2v template, no QA gating touched.
- Measurement (sandbox, `text-to-video`, 5 new projects vs child-1 baseline):
  - M1, M6 (age/filler words, vague references in Storyboard image prompts): must fall or stay.
  - M2 (DA linter violation rate): must not rise.
  - M3 (bare `C_` / names in DA model-facing fields): must not rise; any rise blocks prod.
  - M4 (dialogue verbatim rate; IDs/prefix in dialogue): must not fall / rise.
  - M5 (`focusCharacter` not an ID): must fall.

## Out of scope
- #978 character-reference A/B (this plan only leaves the slot argument).
- #973 on-screen text and manga symbols.
- Stages 1–3, 7, 8 and the image/video model prompts.
- Stage 4 sub-prompts beyond action script and reasoning (emotion progression, Pass B, shot plan, global context).
- Frontend `storyboard/revise-scene` route (spec C10, left as is).
- Measuring trailer and NSFW types (they share the templates but aren't measured this round).
- Eval run (waived, recorded on #977).
