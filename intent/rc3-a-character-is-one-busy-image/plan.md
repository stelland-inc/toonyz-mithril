# Plan: identity assets

Source: intent/rc3-a-character-is-one-busy-image/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_IDENTITY_ASSETS_ENABLED` | off (on in `rc3.v2`) | Everything in the intent. The frontend reads it as `identityAssets` from `/rc3-approvals/config`. |

## Data

| Where | What |
|---|---|
| `projects/{p}/rc3IdentityCrops/{sha1(image)}` | The boxes, crop URLs (`face`, `body`, `torso`), errors, hair and eye colour, `printedText`, and `status` (`auto`, `approved` or `rejected`). |
| `projects/{p}/rc3Identity/{entityId}` | `inheritsFrom`, `ageNote`, `constraints` (`face_hidden`), plus a version and a decision trail. |
| S3 `mithril/rc3/{p}/identity/{key}/{kind}.png` | The crops. |
| Frame doc | `identityRefs` (per entity: which crops and why), `legacyReference`, `styleProfile`. |
| Clip doc | `identityRefs`. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_identity.py` (new) | Box checks, the cut onto grey, `choose`, `replace`, constraints, `clean_record`, `variant_findings`. |
| `app/prompts/rc3_identity_crop.py` (new) | The crop call's prompt. |
| `app/services/rc3_identity_assets.py` (new) | `crops_for` (cache, one booked call, cut, upload), `identity_references`, `style_anchor`. |
| `app/api/routes/rc3_identity.py` (new) | `GET /rc3-identity`, `POST /crops`, `POST /decision`, `PUT /record`. Writes need the project's owner or an admin. |
| `app/services/firestore.py` | The crop, record and style profile accessors. |
| `app/core/rc3_shot_spec.py` | `outfit` and `faceHidden` per visible character. |
| `app/core/rc3_state_refs.py`, `rc3_world.py`, `rc3_direction_generation.py` | A sourced outfit is a W4 state behind the flag, with its own edit prompt. |
| `app/core/rc3_visual_qa.py`, `rc3_visual_qa_check.py` | A face-hidden question; crops named by what they show. |
| `app/workers/handlers/rc3_frame_generation.py` | Crops, the constraint block, the style anchor, and the record. |
| `app/workers/handlers/rc3_clip_generation.py` | One crop per character. |
| `src/components/Mithril/PropDesigner/types.ts` | `textFree` sheet prompt. |
| `src/lib/rc3/rc3Identity.ts` (new), `src/app/api/rc3-identity/[[...action]]/route.ts` (new) | Client and proxy. |
| `hooks/useRc3Identity.ts`, `components/IdentityPanel.tsx` (new), `steps/Rc3SheetsStep.tsx`, `hooks/useRc3Sheets.ts` | The panel per character; a text-free prompt and the variant anchor at draw time. |
| `public/translations.csv` | 22 keys. |

## Verification

- **Backend:** `tests/test_rc3_identity.py` (17). The frame, ShotSpec, state-ref, visual QA, world, profile, clip, direction and approval suites: 312 passed.
- **Frontend:** `rc3Identity.test.ts`, `IdentityPanel.test.tsx`, the sheets hook and the steps: 121 passed. `tsc` is clean.
- **Pending (paid, by the PD):**
  - Cut crops for the ep.1 sheets: about 6 vision calls, under $0.01.
  - 12 keyframes on `rc3.v2`.
  - 2 outfit sheets, with W4 on.
  - Check: 0 frames with sheet text, costume matches the ShotSpec, child and adult share colours, the hidden face stays hidden (VIS-T07..T08, T10, T12, T18..T21, T26..T27, SER-T04).
