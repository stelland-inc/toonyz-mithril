# Plan: W1, episode order and scene timelines

Source: intent/rc3-episodes-have-no-order-or-timeline/intent.md
Audit: docs/audit/MITHRIL_STORY_WORLD_AUDIT.md §9 W1
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_STORY_TIMELINE_ENABLED` / `NEXT_PUBLIC_RC3_STORY_TIMELINE_ENABLED` | off | episode order (read, PD override, ledger and previous episode by order); scene timelines (derived, PD override, applied to the ledger and the end state) |

## Pure logic: `app/core/story_position.py`

**`episode_order(projects, stored)`** returns `{order, source, problems}`.
- **Inputs:** `projects` is `{projectId: {predecessorId, name}}` for one series; `stored` is the PD's `{projectId: order}`.
- **Without a PD order:**
  - the single project whose predecessor is not in the series is episode 1;
  - from it, each project with exactly one unordered successor gets the next number (`source: chain`).
- **With a PD order:** the PD numbers stand (`source: pd`), and the chain extends from the highest one in the same way.
- **Problems** (nothing is guessed): `SEVERAL_STARTS`, `FORK`, `DUPLICATE_ORDER`, `CYCLE`, `NOT_ORDERED`. Each lists its projects.

**Order helpers:**
- `earlier_in_order(order, projectId)` gives the projects with a lower number, nearest first, or None when the project has no number.
- `previous_in_order` gives the first of those.

**`timeline_from_text(time_context)`** returns `(timeline, cue)` or None.
- **Imagined:** 상상, 공상, 망상, 백일몽, imagin, fantasy, daydream.
- **Dream:** 꿈, 악몽, dream, nightmare.
- **Main, explicitly:** 현재, present.
- **Flashback:** 과거, 회상, 플래시백, N년 전, flashback, years ago/earlier/before, in the past.
- **Precedence:** dream and imagined first; then an explicit present, which wins over past words; then flashback.

**`scene_timelines(script, scene_graphs, overrides)`** returns `{sceneId: {timeline, source, cue}}`:
- **Source order:** the PD override (`pd`), then the text (`text`), then the main default (`default`).
- **Transitions:** a default-main scene followed by a scene whose first shot has `transition_in.kind == dream_exit` becomes `dream` (`transition`).
- **`non_main(timelines)`** gives the scene ids to skip.

## Storage and reads (`Rc3RunService`)

**Episode order:**
- **`series/{s}/episodes/{projectId}`** holds `{order, status: "pd", setBy, setAt}`.
- **`set_episode_order(series, ids, by)`** writes the listed ids as 1..n and deletes the docs of projects not listed, in one batch.
- **`episode_order(project_id)`** returns `{seriesId, projects, order, source, problems}`, or None without a series.

**Earlier and previous episodes:**
- **`earlier_projects`** (W0) uses the order when the project has a number; otherwise it walks the chain as before.
- **`previous_episode(project_id)`** returns the previous project by order, or `predecessorId`. With the gate, the script job's `_previous_state` reads the previous episode through it.

**Scene timeline overrides** are stored on the run doc as `sceneTimelineOverrides.{sceneId}`. The scenes belong to the run's script, so an override survives a new direction.

## Routes: `app/api/routes/rc3_world.py` (`/rc3-world`, RC3-gated, 403 without the gate)

- **`POST /episodes {project_id}`** returns the order view: `episodes[{projectId, name, predecessorId, order, source}]` and `problems`. It returns 409 `no_series` without a series.
- **`POST /episodes/order {project_id, order[]}`** stores the PD's order:
  - 422 for a duplicate id;
  - 422 for an id outside the series;
  - otherwise it returns the new view.
- **`POST /timeline {project_id, run_id, scene_id, timeline|null}`** sets or clears one scene's override:
  - 422 for an unknown tag or a malformed scene id;
  - 404 for an unknown run or scene.

## Where timelines apply (with the gate)

- **Direction:**
  - the staging step stores the derived tags as `sceneTimelines`, without overrides, so the panel can show both;
  - the ledger contradiction check skips non-main scenes, overrides included.
- **Cut:**
  - the end state skips non-main scenes;
  - ledger proposals skip them too.
- **Pure functions:** `rc3_ledger.proposals_from_graphs` and `contradictions`, and `rc3_episode_state.end_state_from_graphs` and `episode_end_state`, take `skip` (scene ids).

## UI

- **Project Settings, in a series** (RC3 project types, with the flag): an "Episode order" list.
  - It shows each episode's number and whether it came from the chain or the PD, and the problems.
  - The PD can move episodes up or down and save the order.
- **Staging panel:**
  - each scene shows its timeline and why (the cue word, or "from the transition");
  - the PD can pick another, or "automatic" to clear the override.
- **Proxy:** `src/app/api/rc3-world/orchestrator/route.ts`, with actions `episodes`, `order` and `timeline`.
- **Client:** `src/lib/rc3/rc3World.ts`.

## Not changed

- **The staging chain:** a flashback scene still starts from the scene before it. Resolving "as of" a flashback is W6.
- **`predecessorId` and its editor:** the order reads the links and never rewrites them.

## Verification

- **Backend:** new `tests/test_rc3_story_timeline.py` covers:
  - the order (a clean chain, a fork, several starts, a cycle, PD order with an extension, duplicates);
  - the Korean and English timeline samples from sandbox runs;
  - `scene_timelines` with transitions and overrides;
  - the service reads;
  - the routes;
  - the skips in the ledger and the end state;
  - the handlers with the gate on and off.

  Results (36 new tests):
  - **Full suite:** 4,048 passed; 8 failures, the same known environment failures as before. `test_every_rc3_route_is_gated` finds no RC3 route at all in this FastAPI build; `/rc3-world` is registered in `RC3_ROUTERS` like the others.
  - **Prompt lock:** unchanged (63 templates).
  - **ruff:** no new errors.
- **Frontend:** 11 new tests cover the episode order section, when Project Settings shows it, the staging panel's timeline picker and the proxy.
  - **Full suite:** 2,566 passed.
  - **`tsc` and ESLint:** clean.
  - **Translations:** valid.
- **QA (paid), audit §9 W1 acceptance:**
  - every project in a test series has an order, or a listed reason;
  - a dream scene in ep.1 proposes no ledger fact and is not the end state.
