# Plan: W5, the continuity check suite and multi-step expressions

Source: intent/rc3-continuity-is-checked-only-at-the-edges/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §8, §9 W5 (ability and relationship checks moved to W7 and W8)
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_WORLD_CHECKS_ENABLED` | off | plan and script checks at staging (`worldChecks`, needs `RC3_WORLD_STATE_ENABLED`); lasting-state questions in the keyframe and clip checks (need W4's `shotStates`) |
| `RC3_NUANCE_PATH_ENABLED` | off | `nuance_path` on performances (needs `RC3_PERFORMANCE_ENABLED`): the staging schema and prompt, PERFORMANCE, the voice and the check |

## Lasting facts per shot: `rc3_state_refs.asset_facts`

W4's computation is split in two:
- **`asset_facts(...)`** returns `{shotId: {assetId: [fact]}}`: the facts true at each shot's start.
- **`shot_states`** builds its texts from it.

The checks and the state sheets therefore read the same facts.

## Checks: `app/core/story_checks.py` (pure)

**`world_checks(direction, scene_graphs, script, world_state, locations, assets, skip)`** returns a list of warnings `{level, code, sceneId, shotId, entityId, message}`, scene by scene. Scenes in `skip` (W1) are not checked.
- **`ENTRY_CONTRADICTS_STATE`:** a character present in the entry whose condition does not show a lasting condition fact at the scene's first shot. It reuses W3's `_shows` (injury words, or the fact's own words).
- **`ITEM_DESTROYED`:** an entry prop whose description matches an object destroyed in an earlier episode, or earlier in this one.
- **`ACTS_AGAINST_CONDITION`:** a character whose lasting condition says blind (`blind`, `실명`, `눈이 멀`), whose performance `gaze` is a character, prop or opening of the scene.
- **`SCRIPT_SEES_WHILE_BLIND`:** a beat of that scene, whose `actor_refs` include the blind character, and whose text has a seeing word: `see`, `look at`, `watch`, `read`, `stare`, `바라보`, `쳐다보`, `지켜보`, `들여다보`, `훑어보`, `읽`.
- **`EXPRESSION_AGAINST_LINE`:** a performance with a `line` (a speaker) and a joyful nuance (`smile.joyful`, `smile.warm`, `smile.affectionate`, `laugh.genuine`, `laugh.quiet_amusement`, `surprise.pleasant`, `cry.joy`). It also needs no `conceal`, and the shot's dialogue beat text to have a distress word, English or Korean.

## Vision questions: `rc3_visual_qa`

**`keyframe_checklist(..., lasting=False)` and `clip_checklist(..., lasting=False)`:** with `lasting`, they read `shotStates[shot]`:
- **Each in-frame character with a state:** the soft question `lasting`, "Does {who} visibly show this lasting state: {text}?" (yes).
- **The place:** `lasting_place`, "Does the place visibly show this lasting state: {text}?" (yes).
- **A destroyed object:** `destroyed`, "Is {object} visible anywhere?" (no).

The clip asks "throughout the clip".

## Multi-step expressions

- **Schema:** a performance gains `nuance_path`, at most 3 steps of `{nuance, at 0..1, cue}`, `[]` when the expression changes at most once.
- **Prompt:** an EXPRESSION PATH block, as eight registered templates `…_expression`. They are the four performance bases and their four world variants (lock 69 → 77).
- **`staging_bundle(..., expression=True)`:** applies only with performances.
- **`check_performance`** adds `NUANCE_PATH` (warning) for a path out of order, or one that does not start at `start_nuance` and end at `end_nuance`. Only performances that have a path are checked.
- **`compile_performance`:** "{step 1}, then {step 2} ({cue}), then {step 3}".
- **`rc3_voice_performance.compile_line`:** with a path, each segment takes the step at its midpoint (`at`). The delivery's sources record the path.

## Handlers and UI

- **Direction:**
  - the staging step stores `worldChecks` (gate and W3);
  - the template and schema carry the expression path with its gate.
- **Frame and clip:** the checklists get `lasting=settings.rc3_world_checks_enabled`.
- **Staging panel:** a "Continuity checks" list of `worldChecks`, by scene. It is shown when there are any.

## Verification

- **Backend:** new `tests/test_rc3_world_checks.py` covers:
  - each check on a fixture, and its quiet counterpart;
  - the skip;
  - the vision questions;
  - the expression path through the schema, the check, PERFORMANCE and the voice;
  - the templates;
  - the handlers with the gates on and off.

  Results (7 new tests):
  - **Full suite:** 4,110 passed. This includes the registry tests parametrized over the eight new templates. 8 failures, the same known environment failures as before.
  - **Prompt lock:** 69 → 77. Only the eight `…_expression` entries were added, and no existing hash changed.
  - **ruff:** no new errors.
  - **One W3 test changed:** it read the world flag as `staging_bundle`'s last argument, and the expression flag now follows it.
- **Frontend:** 1 new test covers the checks list (and none when stale or empty).
  - **Full suite:** 2,584 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **Changed while testing:**
  - **The voice path mapping.** A final step at `at = 1` reached no segment, so a line could not end on its last emotion. The first and last segments now take the path's first and last steps.
  - **W3's `_shows`.** It now accepts the fact's value or detail words, so "blind" with the detail "eyes clouded" shows in a condition that says only "blind".
- **QA (paid), audit §9 W5:**
  - each §8 case is detected on its fixture;
  - the vision questions' false-positive rate is measured on a labelled set (calibration export).
