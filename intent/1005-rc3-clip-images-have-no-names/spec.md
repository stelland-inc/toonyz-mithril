# Spec: RC3 clips name the reference images they send

- **Issue:** #1005 (child of #979, beside #983 and #998)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-04

Sandbox only, RC3 lane only, already behind the RC3 kill-switch (`isRc3Enabled`). The clip
submit changes. Prompt 06, the plan, and the direction and storyboard steps do not. There is no
gate: binding is always on once merged, and it merges only after the probe (§6) says go.

---

## 1. Summary

At clip submit, the server works out the image order Seedance will see. That is the start
frame, then the plan's `reference_ids` sheets, built by `ordered_references`, the same function
the provider uses. The server then rewrites the outgoing text in two ways:

1. **Roster.** A short block goes in front of the prompt: `Image 1 is the opening frame.`,
   then one line per sheet, `Image N: <name> (<kind>).`
2. **Tags.** Any asset ID that prompt 06 wrote into the text, like `(CHAR:C_ELISA_PRESENT)`,
   becomes `(Image N)` if that sheet was sent, and is removed if it wasn't.

The model's prompt (`providerPrompt`) is stored as today. The text actually sent is stored as
`sentPrompt`, beside an `imageRoster`. The page shows the sent text when it differs.

What the code showed:

1. **One function decides the order.** `rc3_video.clip_request` puts the frame in
   `startImage` and the sheets in `references`, in `reference_ids` order, skipping sheets
   with no `imageRef` (`app/core/rc3_video.py:220`). The handler passes these to
   `VideoSubmitRequest(image_url=…, reference_image_urls=…)`
   (`rc3_clip_generation.py:244-251`). `SeedanceProvider` lays them out with
   `ordered_references(image_url, image_end_url, reference_image_urls)`
   (`providers/seedance.py:118`): start first, then extras, deduplicated, at most 9. All of
   them go as `role: "reference_image"`.
2. **Pipeline A's binder doesn't fit RC3 text.** `resolve_placeholders`
   (`app/core/reference_binding.py:191`) only matches `{C_…}` / `{I_…}` placeholders
   (`_PLACEHOLDER`). RC3 prompts carry `(CHAR:…)`, bare `CHAR:…`, or no IDs at all. Its
   pieces are still the right base: `ordered_references` takes a parallel `reference_ids` list
   and returns each image's position and ID, and `OPENING_FRAME_LINE` is the same opening
   sentence.
3. **`providerPrompt` must stay the unbound text.** #998's clip-current rule compares
   `clip.providerPrompt` with the plan's current prompt for the shot (`current_prompt`,
   `rc3_video.py:251`; `isRc3ClipCurrent`; `VideoSection.tsx:281`). Writing bound text into
   `providerPrompt` would mark every clip stale.
4. **Human names exist, but in two places.** Asset IDs are `CHAR:` / `ITEM:` / `BG:` plus the
   sheet name (`rc3_direction.py:15-17`, `build_assets`). For characters and items the sheet
   name is the glossary ID (`C_ELISA_PRESENT`). The readable name comes from the glossary entry
   that owns the variant: `name: "카이든"`, `variants[].id`. All variants of one person share
   that entry, and the glossary is already read at direction submit (`firestore.py:2172`). The
   run's `storyPack.entities[].display_name` ("엘리사 오베른") covers only the `_PRESENT`
   entities: 11 on mJAI, no `_BEFORE_YOUNG`. `storyPack.locations` has no name field. For
   backgrounds, `assetSources[id].name` is the BgSheet name.
5. **Prompt language varies by plan.** Two `ready` plans are English with tags on every
   prompt. One is Korean with no tags (intent table).

---

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Bind at submit, in the clip handler.** Prompt 06, its schema, the plan doc and `generation` are untouched. | Package fidelity (#979). Binding needs the final image list, which only exists at submit (sheets with no image are skipped there). |
| D2 | **Number from `ordered_references`.** Call it with `startImage.imageUrl`, no end image, the reference URLs, and the matching asset IDs as `reference_ids`. Pass the same ordered list to the provider path, unchanged. | One ordering function, so the text and the payload can't disagree. Dedupe and the 9 cap apply to both. |
| D3 | **Always add a roster block; also rewrite tags in place.** Roster first, then a blank line, then the prompt. Known tags become `(Image N)`; parentheses are kept if they were there. Tags whose sheet wasn't sent, and any other `CHAR:` / `ITEM:` / `BG:` token, are removed with their parentheses and spacing, and listed in `unboundTags`. | Korean plans have no tags, so only a roster binds them. English plans have tags, and replacing them in place ties the exact noun to the image. Removal guarantees no raw ID reaches Seedance. |
| D4 | **Roster lines are in English, with the name as written in the source.** For example: `Image 1 is the opening frame.` / `Image 2: 엘리사 (character sheet).` / `Image 3: 레온 황자 별채 (background).` Kinds are `character sheet`, `item sheet` and `background`. | "Image N" is the referent Seedance documents, and pipeline A already sends it in English. The name stays Korean so it matches Korean prompt text. Whether English or Korean wording works better is measured (§6), not assumed. |
| D5 | **Name lookup order.** For characters and items: the glossary entry `name` of the variant whose `id` is the asset's entity ref. If none, the run's `storyPack.entities[].display_name`. If none, no name: `Image N: a character sheet.` For backgrounds: `assetSources[id].name`, else `a background`. Never print an asset ID or a glossary ID. | Finding 4. The glossary covers every variant; the storyPack misses most non-`_PRESENT` ones. The generic fallback keeps the "no raw IDs" outcome. |
| D6 | **Two sheets with the same name get the variant cue.** If two images in one roster would read the same (`_BEFORE_YOUNG` and `_PRESENT` of one person), each line adds the first clause of its glossary variant `description`, cut at 40 characters. | Rare, but otherwise the roster says "엘리사" twice and binds nothing. |
| D7 | **A shot with no sheets still gets `Image 1 is the opening frame.`** | Intent outcome. The frame is sent as a plain reference, so this is the only thing marking it as the start. |
| D8 | **No gate. The probe decides before merge.** Binding always runs once merged. The static check and the probe (§6) run first, and the change merges only on a go. | RC3 is sandbox only and admin only, behind `isRc3Enabled`, so there's no prod path to protect. The probe builds both arms offline, so it doesn't need a switch. A gate would add a second code path and config drift for a switch nobody needs to flip. If binding later turns bad, reverting it is cheap. |
| D9 | **Store what was sent; never touch `providerPrompt`.** The clip doc gains `sentPrompt`, `imageRoster`, `unboundTags` and `imageBinding: true`. The S3 submit JSON already holds the exact request. | Finding 3: the clip-current rule keeps working, and the PD can still see what the model wrote. `imageBinding` tells clips made after this change from older ones, which lack the field. |
| D10 | **Binding is not part of clip-current.** Clips made before this change don't go stale when it ships. | The image list and the prompt are pinned already. The roster is derived from them, so a change in binding policy isn't a change in the shot. |
| D11 | **The roster text is a code constant, not a prompt template.** It is not in the lockfile. | Same as pipeline A's `OPENING_FRAME_LINE`. It is a fixed sentence, not an LLM prompt. Its wording is pinned by unit tests. |

---

## 3. Data

Clip doc `.../videoPlans/{planId}/clips/{shotId}` gets new optional fields, written at
`submitting` beside the existing `clip_request` spread. Old clips don't have them and load as
today: `sentPrompt` missing reads as `providerPrompt`.

| Field | Type | Meaning |
|---|---|---|
| `sentPrompt` | string | The exact `prompt` in the Seedance request |
| `imageRoster` | `{n, role: "start" \| "sheet", assetId \| null, name \| null, kind \| null}[]` | Position → image, as numbered |
| `unboundTags` | string[] | Asset tags found in the prompt and removed (D3) |
| `imageBinding` | `true` | Set on every submit after this change; missing on older clips |

Nothing changes on plans, directions or storyboards. No migration.

---

## 4. Backend

**Pure core** (`app/core/rc3_video.py`, or `app/core/rc3_binding.py` if it grows past about
80 lines; no I/O):
- `asset_names(assets, asset_sources, glossary, story_pack) -> dict[asset_id, (name | None, kind)]`
  per D5 and D6.
- `bind_clip_prompt(prompt, request, names) -> {sent_prompt, roster, unbound_tags}`. It calls
  `ordered_references` (D2), builds the roster (D4, D7), and rewrites tags (D3). The tag
  pattern is `\(?(CHAR|ITEM|BG):[^\s(),.;]+\)?`, matched against the plan's known IDs first.
  Spacing cleanup reuses the `_remove` rules from `reference_binding.py`; factor them into a
  shared helper rather than copying.

**Handler** (`rc3_clip_generation.py`, around lines 232-270):
1. After `clip_request`, read the glossary once (`get_id_converter_service`,
   as `firestore.py:2172` does, and treat a failed read as "no glossary"). Build the names and
   call `bind_clip_prompt`.
2. Send `VideoSubmitRequest(prompt=sent_prompt, …)`. Images are unchanged.
3. Add `sentPrompt`, `imageRoster`, `unboundTags` and `imageBinding` to the `update_clip` at
   `submitting`. The S3 submit JSON carries `sent_prompt` because it already serializes the
   request.

No route, model, config, credit or prompt-lockfile changes.

---

## 5. Frontend

- **Types:** `Rc3Clip` gains `sentPrompt?`, `imageRoster?`, `unboundTags?` and
  `imageBinding?`. The converter defaults `sentPrompt` to `providerPrompt`.
- **Shot row** (`VideoSection.tsx`, next to the "Sent with" block at `:281`): when
  `clip.sentPrompt !== clip.providerPrompt`, a disclosure "Sent to Seedance" shows the roster
  as a small list (Image N → thumbnail + name) and the full sent text. If `unboundTags` is
  non-empty, a muted line lists them as "removed".
- The existing references strip gets the image number on each thumbnail (frame = 1), from
  `imageRoster` when present.
- **Copy:** new `rc3_video_binding_*` keys in `public/translations.csv` (ko + en), then
  `npm run i18n:generate`. Use typed `t()` only.
- No new controls.

---

## 6. Measurement (before merge)

There is no baseline yet. The probe is `scripts/probe_rc3_image_binding.py`. It runs offline
and writes nothing to Firestore; its outputs go to S3 under `rc3-probe/1005/`.

- **Shots:** 6 multi-character shots, 3 from mJAI `878f0fe7` (Korean, no tags) and 3 from
  WUQo `b8431a51` (English, tags). Same frame, same references, same duration.
- **Arms per shot:** (a) today's text, (b) bound with an English roster, (c) bound with a
  Korean roster (`이미지 1은 시작 프레임이다.` …). Arm (c) exists only to settle D4.
- **Cost:** 6 × 3 = 18 clips × about $0.60 = **about $11**. Seed is held if the Ark API
  accepts one; otherwise two repeats of the two best arms (about $7 more).
- **Judge:** the PD, blind to arm. For each named character in each clip: right face and
  costume, yes or no.
- **Go:** (b) or (c) beats (a) on identity correct-rate, with no arm worse on motion. Set the
  roster language to the winner, then merge. **No-go:** the change does not merge, and the
  findings go back to the intent.
- **Order:** core and its unit tests first, then the probe on the core alone (handler not wired
  yet), then the handler and page, then merge.
- **Static check** (unit tests and a dry-run mode of the probe): over all 43 jobs in the three
  `ready` plans, no `CHAR:` / `ITEM:` / `BG:` in the sent text, and each roster `n` maps to the
  URL at position `n` of the payload.

---

## 7. Risks

- **The roster could steer the model the wrong way.** For example, Seedance might paste the
  sheet's layout into the clip. The probe catches this; the change doesn't merge if it does.
- **A long roster on a 9-image shot.** That's 10 short lines at most. No prompt length cap
  exists in the code (#998 finding 5).
- **The glossary changes after the plan.** Names are read at submit, so a renamed character
  shows the new name. That's acceptable: names don't change images, and the roster is stored
  per clip.
- **Seedance can't take a Korean name in an English sentence.** That's covered by arm (c).

---

## 8. Open

- stella: is a server roster plus tag rewrite acceptable for the #979 A/B, given that the
  model's text is kept and shown? If not, add a per-run `imageBinding` choice set when the
  run is created. A/B runs then go out unbound and "RC3 + fixes" runs go out bound. It is a
  run property, not an env flag, so both kinds can coexist on sandbox.
