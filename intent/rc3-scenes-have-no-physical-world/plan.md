# Plan: Background Bible and Scene State engine

Source: intent/rc3-scenes-have-no-physical-world/intent.md (design: `design.md`)
Issue: none yet
Status: direction adopted. D1–D5 adopted on 2026-11-15; D6 and D7 open (`design.md` §14). Not started.
Date: 2026-11-15

## Phases

Each phase ships behind its own gate. Production changes only for approved environments (D3, D5) and only for rules at a reached enforcement stage (D4).

| Phase | Delivers | Depends on | Priority |
|---|---|---|---|
| E0 | Data model (series and project scope); M1 inventory, M2 recurrence ranking, M3 draft reconstruction; the resolution order in shadow | — | P0 |
| E1 | Scene State engine at S0 (monitor): an episode-wide walk, inheritance, room zones, findings recorded | E0 | P0 |
| E2 | The PD layout review (D3) in the sheets step; coverage map; view proposals and registration; M4 and M5 for the first environment | E0 | P1 |
| E3 | Camera solver, visible set, `VISIBLE SET` prompt block, covering-view choice | E0, E2 | P1 |
| E4 | Continuity at S1 (warn) and S2 (review); per-rule enforcement and calibration records | E1, E3 | P1 |
| E5 | Connected rooms: connections, global frame, paths, doorways | E0, E3 | P2 |
| E6 | Cross-episode room versions; the episode exit state | E1, W3, W6 | P2 |
| E7 | S3: calibrated deterministic rules block, one by one | E4 calibrated | P2 |
| E8 | 3D only for complex environments (D1) | E2, E5 | P3 |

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
