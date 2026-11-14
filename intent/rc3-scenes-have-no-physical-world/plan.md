# Plan: Background Bible and Scene State engine

Source: intent/rc3-scenes-have-no-physical-world/intent.md (design: `design.md`)
Issue: none yet
Status: proposed. Not started; waiting for the decisions in `design.md` §14.
Date: 2026-11-15

## Phases

Each phase ships behind its own gate, in shadow mode first; no workflow changes until §14 is approved.

| Phase | Delivers | Depends on | Priority |
|---|---|---|---|
| E0 | Data model; non-destructive migration of backgrounds, place records and views into rooms; layout read by vision | — | P0 |
| E1 | Scene State engine in shadow mode: an episode-wide walk, inheritance, room zones, findings recorded | E0 | P0 |
| E2 | Layout review in the sheets step; coverage map; view proposals and registration | E0 | P1 |
| E3 | Camera solver, visible set, `VISIBLE SET` prompt block, covering-view choice | E0, E2 | P1 |
| E4 | Continuity checks shown (warn), deterministic repairs, vision kinds | E1, E3 | P1 |
| E5 | Connected rooms: connections, global frame, paths, doorways | E0, E3 | P2 |
| E6 | Cross-episode room versions; the episode exit state | E1, W3, W6 | P2 |
| E7 | Calibrated rules may block approval | E4 calibrated | P2 |
| E8 | Optional 3D guide | E2, provider support | P3 |

## Data

| Where | What |
|---|---|
| `series/{s}/environments/{envId}` | Environment |
| `…/rooms/{roomId}` and `…/rooms/{roomId}/versions/{v}` | Room; its versioned layout (walls, openings, objects, zones, walkable area, coverage) |
| `…/connections/{connId}` | One physical connection, referenced by both rooms |
| `…/views/{viewId}` | Registered reference image with camera pose and visible objects |
| `projects/{p}/rc3Runs/{r}/directions/{d}/sceneState/{sceneId}` | Snapshots per shot, entry and exit |

## Verification

- QA-BG-01..20, QA-BLK-01..10 and QA-ENV-01..13 in `design.md` §15, run on fixture F1 (Narin's flat).
- Exit criteria per phase are in `design.md` §16.
