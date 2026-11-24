# Intent: fixes ship as loose gates

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P0.6 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). It covers issues STY-13 and SER-07 and the root cause RC-15 ("fixes switched off, stacked and unmeasured").
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14
- **Approval:** the PD approved Phase 0 ("Mulai Phase 0").

## Problem

1. **About 60 RC3 gates, all default off.** A default deployment runs almost none of the fixes built since 2026-11-13.
2. **Combinations are never tested together.** The sandbox turns most gates on, and stacked fixes interact:
   - four "keep the place" signals lock every room shot to the background's wide view (VIS-15);
   - the V2 voice fields and the W5 nuance path together made Gemini refuse the staging schema.
3. **A run doesn't say which switches it ran with,** so two runs can't be compared.
4. **`google-genai` is unpinned** (`>=1.0.0`). 3.x defaults to API `v1`, which has no JSON mode. The `v1beta` default in `app/__init__.py` fixes the symptom, but a future major version could break it again.

## Proposed outcome

1. **`RC3_QUALITY_PROFILE`:** `legacy` (default) or `rc3.v1`.
   - A profile sets each of its switches unless the environment sets that switch explicitly. The explicit value wins.
   - `legacy` sets nothing, so a deployment that doesn't opt in is unchanged.
2. **`rc3.v1` holds what was seen working on the 2026-11-13/14 sandbox runs:**
   - text stages: line paragraphs, shot budget, scene graph, one framing, neighbour context, evidence and continuity fixes;
   - keyframes: sheet look, keyframe fixes, zone views, sequential keyframes, no lettering, visual QA as warnings.

   It keeps consistency mode off (VIS-15) and no visual QA kind redraws until calibrated (VIS-19). Clip, audio and series layers stay out: they have no runtime evidence. The Phase 0 safety contracts join the profile as they land.
3. **Every new run, direction, storyboard, video plan and cut records `qualityProfile`:** `{name, switches, overrides}`, where `overrides` lists the switches the environment set against the profile.
4. **A gate-combination test:** every pair of the six switches that write the keyframe prompt draws a frame, and so does the `rc3.v1` set.
5. **`google-genai==3.3.0`**, the version in the sandbox and the test image, with a test that the pin matches the installed version and that a structured call goes to `v1beta`.

## Out of scope

- **Reading switches from the run** rather than the process. A run records its profile, but the stages still read the process settings. A stage created under another profile shows a different record.
- **The evaluation harness on the ep.1 baseline** (P0.6 item 5). It comes after the export contract (P0.4), whose measurements it reads.
- **A frontend profile badge.**
