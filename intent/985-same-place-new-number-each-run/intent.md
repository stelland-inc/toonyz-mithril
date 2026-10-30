# Intent: The same place gets a new location number in every project of a series

- **Author:** Rafi Ramadhan
- **Issue:** #985 (part of #767; follow-up to #769 and #771)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-10-30

## Problem
The series location registry (#769) exists so that one place keeps one location number, and therefore one set of background plates, across every episode of a series. It does not do that, because it keys on the location slug the model writes.

The registry (`LocationRegistryService`, `mithril-backend/app/services/firestore.py:3642`) looks up each location by its slug after `normalize_key`, which uppercases the slug, strips `L_` and collapses `-` and spaces. The slug is the model's English wording of the Korean place name, and that wording changes from run to run.

Sandbox audit, 2026-10-29 (read-only; 61 projects with an IdConverter glossary; IP groups inferred from shared character names, mostly reruns of the same source file):
- The same location name appears in more than one project of an IP in 71 cases. The ID set is identical in **4 of 71**.
- `normalize_key` fixes **0** of the 67 that differ. The drift is in word choice, not formatting: `L_DANANG_AIRPORT` / `L_DA_NANG_AIRPORT`, `L_LOCAL_RESTAURANT` / `L_RESTAURANT_LOCAL`, `L_PINK_CATHEDRAL` / `L_PINK_CHURCH_PRESENT`, `L_SEOUL_PRESENT` / `L_SEOUL_CITY`.
- A `_PRESENT` suffix comes and goes at random, although locations average 1.03 variants each.
- The #771 aliases record renames only within one project's glossary history, not across projects.
- Short and long names of one place appear in the same IP: 공항 / 다낭 공항, 해변 / 리조트 해변, 한시장 / 한시시장.

Until today the registry never ran: `allocate` returns `{}` without `seriesId` (`firestore.py:3745`), and no sandbox project had one. #986 (closed 2026-10-30) added the series picker, and storyboard submit now sends `seriesId` (7ed77da4). From now on, every storyboard run in a series writes slug-keyed entries into `series/{seriesId}/locationRegistry/map`, so the bad keys start to pile up.

## Proposed outcome
- Two projects of the same series that refer to the same place get the same location number, whatever slug the model writes for it.
- Two different places are never merged automatically, including places with a generic or similar name (two different cafés, 집, 방). When it is not certain that two names are one place, they stay separate.
- A short and a long name of one place (공항 / 다낭 공항) share a number only after the PD confirms it.
- Registry numbers already allocated, and projects already rendered, keep resolving to the same plates.

## Affected users and systems
- Users: PD (confirms that two names are one place), creator.
- Pipelines and project types: text-to-video types that run IdConverter and a storyboard (`text-to-video`, `text-to-video-nsfw`, `webnovel-trailer`, `webnovel-trailer-nsfw`). The anime-bg variants are being deprecated.
- Stages: `IdConverter` (where the glossary location name and slug come from), `WebnovelStoryboardGenerator` (where numbers are allocated), `BgSheetGenerator` (plates keyed `{location}-{angle}`).
- Backend: `storyboard` job (`storyboard_generation.py:1564`, `:1612`), `LocationRegistryService`, the #771 alias path (`firestore.py:3354`).
- Data: `series/{seriesId}/locationRegistry/map` (`slugs`, `aliases`, `rawVariants`, `nextNumber`); `projects/{id}/idConverter/data.glossary`. Existing registry docs and background docs must still load.
- Prompts: none expected. The storyboard job already receives the glossary location `name` in `detected_locations` (`job.py:488`).

## Constraints
- Location numbers only climb and are never reused (#769). A number already in a registry keeps meaning the same place.
- A wrong merge is worse than a missed one: it puts two places on one set of plates in every later episode.
- The PD must confirm a merge before the storyboard assigns numbers. Numbers are assigned at storyboard submit (`storyboard_generation.py:1564`, `:1612`) and only climb, so a confirmation that arrives later finds the new project already on a new number, possibly with plates generated under it. A pair the PD has not answered by then stays two places.
- No PD-facing view of the registry exists today. The #771 aliases are registered automatically from glossary renames within one project (`firestore.py:3342-3354`), and the frontend only reads the registry to look up slugs (`useLocationRegistry.ts`).
- A series never spans project types; NSFW and SFW are separate series (#986).
- New gates default OFF.
- `#984` (character IDs) needs the same thing for people and should reuse this registry rather than build a second one (issue note).
- Originator suggests (for design, not decided): key on the Korean glossary `name` instead of the slug, falling back to the slug when a clip uses a location the glossary does not list.

## Out of scope
- Removing the `_PRESENT` suffix from location IDs. The IdConverter prompt creates it, and it belongs with the age vocabulary in #984/#968. This change only needs the suffix to stop changing the number.
- Projects created before #986, which have no `seriesId`. No backfill; they keep their numbers.
- Item IDs (17/51 identical in the same audit), and character IDs (#984).
- Image-to-video and video-to-video backgrounds.

## Measurement
Baseline: sandbox, 2026-10-29, 4/71 identical location ID sets across projects of the same inferred IP. The audit script is in a session scratchpad, not tracked. First steps:
- Re-run the audit as a tracked script, keyed on the Korean name, to see how many of the 67 a name key would fix and how many wrong merges it would make.
- Measure prod; sandbox is mostly reruns of one file.

After the change, on new projects in a real series, count:
- places that resolve to the same number across projects;
- wrong merges (different places, one number), which must be zero;
- PD alias confirmations per episode.

## Open questions
- What match rate counts as success, given that short/long pairs stay apart until the PD confirms them? (PD / Rafi)
- Where and how does the PD confirm that two names are one place: in the app for each episode (for example in the IdConverter glossary view, before the storyboard), or once per series in an offline review like the #986 series proposal script? Can the same step serve #984's character merges? (PD / Rafi; the measured pair count should decide whether a UI is worth building)
- How many PD confirmations per episode are acceptable? (PD)
- Does the glossary `name` for one place also drift between runs (as character names do: 수완 / 이수완), and how often? (Measurement)
- Are generic names (카페, 집, 방) common enough in one series that a name key alone would merge different places? (Measurement)
- Do prod projects show the same drift as sandbox? (Measurement)
