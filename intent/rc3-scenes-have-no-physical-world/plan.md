# Plan: Background Bible and Scene State engine

Source: intent/rc3-scenes-have-no-physical-world/intent.md (design: `design.md`)
Issue: none yet
Status: architecture adopted. D1–D8 and T1–T4 adopted on 2026-11-15; T1 revised the same day to the Environment Owner model (no PD roles) (`design.md` §14; D8 = Bible-owned background bindings, §4.12). E0a (read-only) run on the sandbox on 2026-11-15; report in `docs/audit/rc4/E0_BACKGROUND_INVENTORY_REPORT.md` (local). E0b run on the sandbox on 2026-11-15 within its boundary (drafts in the Bible only; report in `docs/audit/rc4/E0B_BIBLE_DRAFTS_REPORT.md`, local). E1a (the Scene State engine at S0, run offline and read-only over the stored sandbox directions) done on 2026-11-15; report in `docs/audit/rc4/E1/E1A_SCENE_STATE_REPORT.md` (local). E1c (the engine wired into the direction step behind `rc3_scene_state_enabled`, and constrained staging behind `rc3_constrained_staging_enabled`; both off, in no profile) done on 2026-11-15. E1b, E1d and E2 wait for the owner. E3 (the camera solver) built on 2026-11-18 in shadow only, behind `rc3_camera_solver_enabled` (off, in no profile), at the qualitative level (`design.md` §4.8). Its active mode and its paid validation are deferred, and §17 Q1 stays open (offline report in `docs/audit/rc4/E3/`, local).
Date: 2026-11-15

## Phases

Each phase ships behind its own gate. Production changes only for approved environments (D3, D5) and only for rules at a reached enforcement stage (D4).

| Phase | Delivers | Depends on | Priority |
|---|---|---|---|
| E0a | **Read-only** (scope set on 2026-11-15): M1 inventory of every existing background, M2 recurrence ranking (distinct episodes, copies counted once), candidate relationships with evidence and confidence (never merged), completeness, migration recommendations. Writes nothing, spends nothing. Tool: `scripts/rc3_e0_inventory.py`. Production run waits for read-only access (T4) | — | P0 |
| E0b | The data model (series and project scope); M3 draft reconstruction of recurring RC3 places as new draft environments, rooms, layout versions and views; draft **Bible-owned bindings** (D8, `design.md` §4.12) with versions and a run record; each distinct picture kept as separate evidence, no master selected; resolution as a pure function and shadow report only. Writes only to the Bible's collections; never approves, merges, or replaces a reference. Tool: `scripts/rc3_e0b_drafts.py` (dry run by default) | E0a, review | P0 |
| E1 | Scene State engine at S0 (monitor): the four state layers, an episode-wide walk, inheritance by layer, room zones; D6's constrained staging behind its gate; findings recorded. Draft rooms only, with no dependency on E2 | E0b | P0 |
| E2 | The owner's layout review (D3, T1): select master, approve, approve a change, reject a recommendation, revert, with the decision log, the configurable threshold (T2); coverage map; view proposals and registration; M4 and M5 for the first environment. No dependency on E1 | E0b | P1 |
| E3 | Camera solver, visible set, `VISIBLE SET` prompt block, covering-view choice | E0, E2 | P1 |
| E4 | Continuity at S1 (warn) and S2 (review); per-rule enforcement and calibration records | E1, E3 | P1 |
| E5 | Connected rooms: connections, global frame, paths, doorways | E0, E3 | P2 |
| E6 | Cross-episode room versions; the episode exit state | E1, W3, W6 | P2 |
| E7 | S3: calibrated deterministic rules block, one by one, on production examples (T4) | E4 calibrated; production inspection | P2 |
| E8 | 3D only for complex environments (D1) | E2, E5 | P3 |

## Data

| Where | What |
|---|---|
| `series/{s}.ownerId` / `projects/{p}.ownerId` (existing), `series/{s}.settings.recurrence` | The Environment Owner who decides (T1, revised 2026-11-15: no other roles); the recurrence threshold (T2) |
| `…/rooms/{roomId}/decisions/{n}` | The owner's decisions and the recommendations, append-only: `{n, kind, by, at, reason, before, after}` (§4.12). A change to an approved room is a pending layout version, shown with its impact assessment |
| `characterMasters/{s}/characters/{c}.heightCm`, `heightStatus` | Optional canonical height (T3) |
| `continuityCalibration/{ruleId}` | Per-rule stage and calibration, with production, sandbox and synthetic sources (D4, T4) |
| `series/{s}/environments/{envId}` | Environment |
| `…/rooms/{roomId}` and `…/rooms/{roomId}/versions/{v}` | Room; its versioned layout (walls, openings, objects, zones, walkable area, coverage) |
| `…/connections/{connId}` | One physical connection, referenced by both rooms |
| `…/views/{viewId}` | Registered reference image with camera pose and visible objects |
| `series/{s}/backgroundBindings/{bindingId}` and `…/versions/{n}` | One existing background ↔ one room, draft / approved / deprecated, with its append-only history (D8, §4.12). Background docs are never written |
| `series/{s}/bibleRuns/{runId}` | One migration run: what it created, updated, skipped, and the conflicts it found |
| `projects/{p}/rc3Runs/{r}/directions/{d}/sceneState/{sceneId}` | Snapshots per shot, entry and exit |

## Verification

- QA-BG-01..20, QA-BLK-01..10 and QA-ENV-01..13 in `design.md` §15, run on fixture F1 (Narin's flat).
- Exit criteria per phase are in `design.md` §16.
