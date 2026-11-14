# Plan: Background Bible and Scene State engine

Source: intent/rc3-scenes-have-no-physical-world/intent.md (design: `design.md`)
Issue: none yet
Status: architecture adopted. D1–D7 and T1–T4 adopted on 2026-11-15 (`design.md` §14). E0a (read-only) run on the sandbox on 2026-11-15; report in `docs/audit/rc4/E0_BACKGROUND_INVENTORY_REPORT.md` (local). Awaiting review; E0b, E1 and E2 not started.
Date: 2026-11-15

## Phases

Each phase ships behind its own gate. Production changes only for approved environments (D3, D5) and only for rules at a reached enforcement stage (D4).

| Phase | Delivers | Depends on | Priority |
|---|---|---|---|
| E0a | **Read-only** (scope set on 2026-11-15): M1 inventory of every existing background, M2 recurrence ranking (distinct episodes, copies counted once), candidate relationships with evidence and confidence (never merged), completeness, migration recommendations. Writes nothing, spends nothing. Tool: `scripts/rc3_e0_inventory.py`. Production run waits for read-only access (T4) | — | P0 |
| E0b | After E0a is reviewed: the data model (series and project scope); M3 draft reconstruction written as new draft docs only; the background→room link (proposed: kept in the Bible as a reverse index, so existing background docs are never written); the resolution order in shadow | E0a, review | P0 |
| E1 | Scene State engine at S0 (monitor): the four state layers, an episode-wide walk, inheritance by layer, room zones; D6's constrained staging behind its gate; findings recorded. Draft rooms only, with no dependency on E2 | E0b | P0 |
| E2 | The layout review (D3) with Series PD approval and proposals (T1), the configurable threshold (T2); coverage map; view proposals and registration; M4 and M5 for the first environment. No dependency on E1 | E0b | P1 |
| E3 | Camera solver, visible set, `VISIBLE SET` prompt block, covering-view choice | E0, E2 | P1 |
| E4 | Continuity at S1 (warn) and S2 (review); per-rule enforcement and calibration records | E1, E3 | P1 |
| E5 | Connected rooms: connections, global frame, paths, doorways | E0, E3 | P2 |
| E6 | Cross-episode room versions; the episode exit state | E1, W3, W6 | P2 |
| E7 | S3: calibrated deterministic rules block, one by one, on production examples (T4) | E4 calibrated; production inspection | P2 |
| E8 | 3D only for complex environments (D1) | E2, E5 | P3 |

## Data

| Where | What |
|---|---|
| `series/{s}.roles`, `series/{s}.settings.recurrence` | Series Owner, Series PD, delegates (T1); the recurrence threshold (T2) |
| `…/environments/{envId}/proposals/{id}` | A project PD's proposed change, with its impact assessment (T1) |
| `characterMasters/{s}/characters/{c}.heightCm`, `heightStatus` | Optional canonical height (T3) |
| `continuityCalibration/{ruleId}` | Per-rule stage and calibration, with production, sandbox and synthetic sources (D4, T4) |
| `series/{s}/environments/{envId}` | Environment |
| `…/rooms/{roomId}` and `…/rooms/{roomId}/versions/{v}` | Room; its versioned layout (walls, openings, objects, zones, walkable area, coverage) |
| `…/connections/{connId}` | One physical connection, referenced by both rooms |
| `…/views/{viewId}` | Registered reference image with camera pose and visible objects |
| `projects/{p}/rc3Runs/{r}/directions/{d}/sceneState/{sceneId}` | Snapshots per shot, entry and exit |

## Verification

- QA-BG-01..20, QA-BLK-01..10 and QA-ENV-01..13 in `design.md` §15, run on fixture F1 (Narin's flat).
- Exit criteria per phase are in `design.md` §16.
