# Spec: Scene images use the right references and follow their image prompt

- **Issue:** #967
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-20

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan). Each phase after the
first depends on what the one before it measured.

---

## 1. Summary

Scene frames (stage key `image-gen`) choose character sheets by searching the prompt text. A
character the prompt names in plain text gets no sheet. Earlier frames are attached under an
instruction to copy them exactly, which pulls in pose and background from other scenes. The user
can't see any of this.

This spec:

1. measures how often each failure happens (audit, no image cost)
2. replaces the five copies of reference collection with one shared builder: clip roster first,
   fixed priority, capped at 10, every reference given a role
3. tells the model what each reference is for, using registered, versioned prompt text
4. shows each frame's references on its card, read-only, as the backend actually loaded them
5. settles whether to keep earlier-frame references with a paid A/B on sandbox, then turns the
   result on by default

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Brand guidelines | **None in the repo or in any available skill.** Mithril's visual language is defined only by its existing components. | Match the existing `FrameCard.tsx` idiom (§7). See concern C1. |
| Security policies | **No written policy.** There are enforced controls in code: SSRF allowlist (`app/services/s3.py` `assert_allowed_url`), `X-Internal-Secret` proxy auth, Mithril session cookie. | §8 keeps every new input behind these controls. See concern C5. |
| UX standards | **No written standard.** `guides/i18n.md` (typed `t()`, `mithril/no-raw-hangul` lint) is the only enforced UX rule. The `frontend-design` skill is available. | i18n rules are mandatory. From `frontend-design`, only the copy rules and the accessibility floor apply. Its "distinctive aesthetic" direction is set aside (concern C2). |
| Engineering policy | `CLAUDE.md`, `guides/prompt-management.md`, `guides/ci-policy.md`. Team practice: measure first, new gates default OFF, one child issue at a time. | Followed throughout. Prompt text conflict in concern C3. |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | If a frame's adaptation clip lists a character (`focusCharacter` / `charactersFeatured`) and that character has a PropDesigner sheet, the sheet is attached. This holds whether the prompt uses the token or a plain name. | Audit: "featured character with a sheet but no sheet attached" = 0 on new jobs |
| FR2 | No more than 10 references are sent. When the cap bites, lowest priority is dropped first: sheet > background > master > ref frame > earlier frame. | Unit test. Audit: jobs over 10 = 0 |
| FR3 | Every reference carries a role (`sheet`, `background`, `master`, `ref_frame`, `prior_frame`, `upload`) and a label that contains the exact prompt token where one exists. | Unit test on the builder; contract test on the submit route |
| FR4 | Earlier-frame use follows one policy: `legacy` (today), `identity_only` (same part, at most 2, marked identity only) or `off`. | Unit test for each policy |
| FR5 | The model is told each reference's role. `prior_frame` and `ref_frame` are marked identity only: ignore pose, framing, background and lighting. A short line after the images says the scene comes from the prompt. | Prompt lockfile entry; backend unit test on the assembled parts |
| FR6 | Each frame card shows the references used for its latest image: thumbnail, role and name, and whether the backend loaded each one. View only. | `FrameCard.test.tsx` |
| FR7 | Each frame card warns when a character in its clip roster or prompt has no sheet. | `FrameCard.test.tsx` |
| FR8 | `ImageGenerator` (both the orchestrator and legacy paths), `WebnovelTrailerImageGenerator` (both paths) and `NsfwImageGenerator` all use the same builder. | No copy of `collectReferenceUrls` left; lint/grep check in review |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | Behind gates, default OFF. When OFF, the request to Gemini is byte-identical to today. |
| NFR2 | No new LLM or image call in the generation path. Cost per frame does not change. |
| NFR3 | Old frames and old job docs (no `clipUid`, no roles) still load and still render the card. |
| NFR4 | Text added to the image request stays under ~300 characters total (Gemini 400 gotcha on long image prompts). |
| NFR5 | All new UI copy goes through `t()` with keys in `public/translations.csv`, Korean and English both present. |
| NFR6 | No reference URL is fetched unless it passes `assert_allowed_url`. Today's behavior, restated as a requirement. |

---

## 4. Current state (verified in code)

The full list with line references is in the intent's Problem section. What matters for the design:

- **Five copies** of reference collection: `ImageGenerator/ImageGeneratorOrchestrator.tsx:1261`,
  `ImageGenerator/index.tsx`, `WebnovelTrailerImageGenerator/ImageGeneratorOrchestrator.tsx:~890`,
  `WebnovelTrailerImageGenerator/index.tsx:~850`, `NsfwImageGenerator/NsfwImageGeneratorOrchestrator.tsx:765`.
  The NSFW copy sends no labels and doesn't dedupe. Production runs the orchestrator path
  (`NEXT_PUBLIC_USE_IMAGE_ORCHESTRATOR=true` in `.env.vercel`).
- **Roster selection already exists for video.** `shared/referenceSelection.ts`
  (`selectReferenceSheets`, #964) puts the clip roster first and falls back to prompt text, joined
  by `clipUid` (`WebnovelTrailer/index.tsx:2945`). The image stage doesn't use it.
- **`ImageGenFrame` has no `clipUid`.** Storyboard clips have one (`types.ts:1483`).
  `ImageGeneratorOrchestrator` already loads `adaptedScenesByPart` (#597).
- **Backend contract:** `reference_urls` and `reference_labels` already exist on the image request
  (`models/job.py:205-208`) and are stored on the job doc (`firestore.py:310`). The frontend
  `JobQueueDocument` types only `reference_urls` (`jobQueue.ts:79`).
- **Failed fetches are silent.** `image_generation.py:194` logs and skips. The card can't show what
  "was sent" from the request alone, because the backend may have dropped some of it.
- **Reference wording is inline** in `providers/image/gemini.py:226-244`. It is not in
  `app/prompts/` and not covered by the lockfile.

---

## 5. Design

### 5.1 Phase 0: Audit, read-only (`mithril-backend/scripts/audit_frame_references.py`)

For the last N image jobs per project (default 30 days), for the given project IDs or all of them:

1. Load the job doc (`prompt`, `reference_urls`, `reference_labels`, `status`, `error_message`).
2. Join to the frame (`projects/{pid}/imageGen/settings/frames/{frameId}`), then its storyboard clip
   (`clipUid`), then the adaptation clip roster (`charactersFeatured`, `focusCharacter`).
3. Load PropDesigner sheets (`propDesigner/settings/props`, `category == "character"`). Use the
   legacy `characterSheet` path only as a fallback.
4. Classify each reference URL: sheet / background / master / earlier frame / unknown.
5. Report (CSV + console summary):
   - frames whose roster or prompt has a character with a sheet, but the sheet wasn't attached, split
     into `plain_name`, `token_variant_miss`, `no_roster_join`
   - references per job (p50/p95), earlier-frame share, jobs over 10, jobs failed with
     `Too many reference images`
   - how many references are labelled with something other than the prompt token

Reuse the Python sheet matching the video side already uses, so both sides read the same way. No
writes and no model calls. Run on sandbox, then on prod with read-only credentials.

**Exit criterion:** findings go on #967. If the missing-sheet rate is under 2% and jobs over 10
are 0, drop §5.2's roster binding and keep only roles and the card.

### 5.2 Phase 1: Shared reference builder (frontend, pure)

New `src/components/Mithril/shared/frameReferences.ts`. Pure, no React, unit-tested.

```ts
export type ReferenceRole = 'sheet' | 'background' | 'master' | 'ref_frame' | 'prior_frame' | 'upload';
export type PriorFramePolicy = 'legacy' | 'identity_only' | 'off';

export interface FrameReference {
  url: string;
  role: ReferenceRole;
  /** Glossary token when one applies (C_/I_/B_), else null. */
  id: string | null;
  /** Sent to the model: "C_SEOLYONGHO_ADULT (설용호)" — token first, readable name second. */
  label: string;
}

export interface BuildFrameReferencesInput {
  prompt: string;
  clip?: ClipCharacters | null;            // from referenceSelection.ts
  sheets: SheetWithUrl[];                  // PropDesigner + legacy stage sheets
  localAssets: LocalAsset[];               // user uploads, incl. isRemoved blockers
  background?: { url: string; name: string } | null;
  masterRefs: { url: string; characterId: string }[];
  priorFrames: { url: string; characterId: string; partIndex: number }[]; // newest first
  refFrame?: { url: string; label: string } | null;
  partIndex: number;
  policy: PriorFramePolicy;
  cap?: number;                            // default 10 = backend max_reference_images
}

export function buildFrameReferences(input: BuildFrameReferencesInput): FrameReference[];
```

How it works:

- **Sheet selection** calls `selectReferenceSheets(prompt, sheets, clip)` as it is. Roster first,
  then prompt text. Local replacement and `isRemoved` keep today's rules.
- **Priority and cap:** sheets for roster characters → other sheets → background → masters (≤ 2
  per character) → `ref_frame` → `prior_frame`. Dedupe by URL; the first role wins. Stop at `cap`.
- **Earlier frames:**
  - `legacy`: today's set, up to 4
  - `identity_only`: same `partIndex` only, at most 2 in total, only for characters that have no
    sheet attached, or 1 per character when a sheet is attached
  - `off`: none

  The A/B (§5.5) decides the default.
- **Labels:** token first so it matches the prompt. Readable name in parentheses via
  `humanizeIdTokens`. Strip newlines, cap at 80 characters (§8).
- `labelReferenceUrls` stays for the old path while the gate is OFF.

**Roster join (frontend):** add `clipUid?: string` to the three `ImageGenFrame` types. Fill it in
`loadFramesFromStoryboard` from the storyboard clip, and persist it on save. To find the adaptation
clip, match `clipUid` against `adaptedScenesByPart[part][scene].clips`. With no `clipUid`
(older frame), fall back to position. When a `clipUid` is present but doesn't match, pass
`clip = null`, so the prompt text decides (same rule as #964; the adaptation was regenerated).
`WebnovelTrailerImageGenerator` and `ImageGenerator/index.tsx` need `getStoryAdaptations` loaded
the same way the orchestrator does. NSFW CSV frames have no roster and use prompt text alone.

**Gates (build-time, same pattern as the other `NEXT_PUBLIC_USE_*` flags):**
- `NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER`, default OFF. OFF means the current collectors run.
- `NEXT_PUBLIC_IMAGE_PRIOR_FRAME_POLICY`, default `legacy`.

### 5.3 Phase 2: Roles in the request and the prompt (backend + proxy)

**Contract.** Add a field to the image request in `models/job.py` (and the batch and editor
variants that carry `reference_labels`, lines 536/639 if those callers adopt it):

```python
# Parallel to reference_urls: sheet | background | master | ref_frame | prior_frame | upload. Empty = legacy.
reference_roles: list[str] = []
```

Validate it the same way as `reference_labels`: same length as the URLs, or empty. Reject unknown
roles with `invalid_request`. Store it on the job doc. The proxy at
`src/app/api/image/orchestrator/submit/route.ts` passes `referenceRoles`. Add
`reference_labels` and `reference_roles` to the frontend `JobQueueDocument`.

**Load result.** In `_stage_prepare`, record per index whether the fetch succeeded, and write
`reference_loaded: list[bool]` to the job doc after Stage 1. The card reads it (FR6). A failed
fetch still doesn't fail the job; it is now visible instead of silent.

**Prompt text.** Move the reference intro wording out of `providers/image/gemini.py` into a new
registered template, `ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT` in the existing `app/prompts/image.py`
(`id="image_reference_roles"`, `version="v1"`, added to
`ALL_PROMPT_TEMPLATES`, `python -m scripts.prompts lock`). Templates:

> **Changed in Child 2 (shipped wording):** one legend in the header plus a `Reference n — label (role):`
> tag per image, so the added text stays under 300 characters whatever the reference count. The table
> below is the original draft and would exceed NFR4 at 10 references.

| Role | Intro line (draft; final wording via eval) |
|---|---|
| block header | `REFERENCE IMAGES — each one is named below. They show how characters, items and places look. The scene itself comes from the prompt above.` |
| `sheet` / `master` | `Reference {n} — {label}: draw this character or item with this face, hair, outfit and colors.` |
| `background` | `Reference {n} — {label}: the setting.` |
| `ref_frame` / `prior_frame` | `Reference {n} — {label}, earlier frame: identity only. Ignore its pose, framing, background and lighting.` |
| closing line | `Now draw the scene from the prompt above.` |

Use them only when `reference_roles` is non-empty **and** `IMAGE_REFERENCE_ROLES_ENABLED` (new
`config.py` setting, default `False`). Otherwise the `NAMED` / `PROP` / `POSE` branches run
unchanged, so the request is byte-identical (NFR1). The `subject_is_character` (pose scaffold) path
is never touched. Added text, worst case 10 references: about 280 characters (NFR4).

`storyboard_editor.py` ↔ `storyboard-editor.ts` parity is unaffected; this template has no
frontend twin.

### 5.4 Phase 3: References on the frame card (frontend UI)

Add a **References** row to `FrameCard.tsx`, under the Story box (`FrameCard.tsx:474`). It is
always visible when the frame has a completed or failed job, and collapsed to one line by default.

```
References (5)                                     [Show ▾]
┌────┐ ┌────┐ ┌────┐ ┌────┐ ┌────┐
│img │ │img │ │img │ │img │ │ ⚠  │
└────┘ └────┘ └────┘ └────┘ └────┘
설용호   한세훈   Throne   Earlier   Not
sheet   sheet   room     frame 2A  loaded
⚠ No sheet for C_ELISA — add one in Prop Designer
```

- **Source:** the frame's latest job doc (`reference_urls`, `reference_labels`, `reference_roles`,
  `reference_loaded`), via the existing image job subscription, so it shows what was sent and
  loaded, not what the client meant to send. On completion the frontend snapshots these onto the
  frame doc (`references`), so the strip survives job-doc cleanup. On old jobs with no roles, show labels only.
- **Thumbnails:** 40px, `object-cover`, `loading="lazy"`. Clicking one opens the existing
  `ImageModal`. No add, remove or reorder (intent: view only).
- **Missing-sheet warning (FR7):** `missingCharacterSheets([prompt + roster ids], sheets)`. The
  text names the character and where to fix it.
- **Copy** (new keys in `public/translations.csv`, Korean first, then `npm run i18n:generate`):

  | key | en | ko (draft, PD to confirm) |
  |---|---|---|
  | `imagegen_refs_title` | References ({n}) | 참조 이미지 ({n}) |
  | `imagegen_refs_role_sheet` | Character sheet | 캐릭터 시트 |
  | `imagegen_refs_role_background` | Background | 배경 |
  | `imagegen_refs_role_prior_frame` | Earlier frame {label} | 이전 프레임 {label} |
  | `imagegen_refs_not_loaded` | Not loaded | 불러오지 못함 |
  | `imagegen_refs_missing_sheet` | No sheet for {name}. Add one in Prop Designer. | {name}의 시트가 없습니다. 소품 디자이너에서 추가하세요. |
  | `imagegen_refs_none` | No references were sent with this image. | 이 이미지에는 참조 이미지가 사용되지 않았습니다. |

  Role keys use an explicit `Record<ReferenceRole, TranslationKey>` map, not a template literal
  (`guides/i18n.md`).
- **Look:** match the card as it is: `text-[11px] font-bold text-slate-200` heading,
  `bg-slate-900/60 border-slate-700` well, `text-[10px] text-slate-400` captions, amber for the
  warning, rose for "Not loaded". No new tokens, fonts or motion.
- **Accessibility floor:** thumbnails are `<button>` elements with
  `aria-label="{role}: {name}"`, have visible focus, and use the role text as their `alt`.
  Warnings carry an icon plus text, never color alone. The Show/Hide toggle uses `aria-expanded`.

Apply this to all three image components (FR8). The trailer card is a separate component and
gets the same sub-component, `shared/FrameReferenceStrip.tsx`.

### 5.5 Phase 4: A/B on sandbox, paid (`mithril-backend/scripts/probe_frame_reference_ab.py`)

One sandbox project with PropDesigner sheets and recurring characters. The project is still to be
chosen (intent open question). Take 20 frames across at least 4 scenes. Build each arm's references
in the script by porting the §5.2 rules, call the Gemini image provider directly, and upload under
a per-arm key. Don't overwrite fixed keys: sandbox CloudFront ignores `?t=`.

| Arm | Sheets | Earlier frames | Roles |
|---|---|---|---|
| A | today's prompt match | `legacy` | off |
| B | roster | `legacy` | on |
| C | roster | `identity_only` | on |
| D | roster | `off` | on |

Judge (existing judge harness, `gemini-2.5-pro`), each frame scored 1–5 on:
1. identity: each character compared with its sheet
2. prompt match: subjects, action, framing and setting from the image prompt
3. carried-forward error: an earlier frame's defect copied into this frame (yes/no)

Read the results per frame, paired against A (see the #829 practice: pairwise, not pooled). Two
seeds per arm.

**Decision rule (pre-registered):**
- the default policy is the arm with the best prompt-match score that doesn't lose identity to B by
  more than 0.3
- ties go to the simpler policy (D, then C)
- roles are turned on if B beats A on prompt match

### 5.6 Phase 5: Default ON

Flip `NEXT_PUBLIC_USE_FRAME_REFERENCE_BUILDER`, `IMAGE_REFERENCE_ROLES_ENABLED` and the
earlier-frame default per §5.5. Re-run the §5.1 audit two weeks later. Delete the old collectors
in a follow-up once the gate has been ON in prod for one release.

---

## 6. Data changes

| Where | Change | Old data |
|---|---|---|
| `ImageGenFrame` (×3 types) + `imageGen/settings/frames/{id}` | `clipUid?: string`, `references?` (snapshot of the job's references) | Missing means positional join |
| Image job request + job doc | `reference_roles: list[str] = []`, `reference_loaded: list[bool]` (backend-written) | Empty means legacy rendering on the card |
| `JobQueueDocument` (TS) | Add `reference_labels?`, `reference_roles?`, `reference_loaded?` | Optional |
| `public/translations.csv` | 7 keys (§5.4) | — |
| `mithril-backend/prompts.lock.json` | `image_reference_roles` v1 | — |

No migration. No backfill.

## 7. Deploy order

1. Backend: new optional fields, `reference_loaded`, registered template, gate OFF. Safe with the
   old frontend because the fields default to empty.
2. Frontend: builder, `clipUid`, card strip, gates OFF. The card strip may ship ON by itself: it
   only reads.
3. A/B, then set gate values. Do backend first if roles go ON, because the frontend only sends roles
   when its own gate is ON.

## 8. Security

- **SSRF:** reference URLs are client-supplied. All fetches already go through
  `download_image` → `assert_allowed_url` (HTTPS, allowlisted S3/CloudFront hosts,
  `follow_redirects=False`). No new fetch path. The A/B script must use the same function.
- **Prompt injection through labels:** labels are built from sheet names that users write. They
  reach the model as text. Mitigations:
  - strip control characters and newlines, cap at 80 characters (frontend and again on the backend)
  - the role decides the instruction, never the label text; labels are only interpolated into a
    fixed template
- **Role allowlist:** unknown roles are rejected server-side (`invalid_request`), so a client can't
  invent an instruction.
- **Data exposure:** the card shows only URLs already on the frame's own job doc, which the client
  already reads through `onSnapshot`. Nothing new reaches another project. **Unverified:**
  Firestore security rules are not in this repo (concern C5).
- **Secrets:** no new keys. The audit and A/B scripts read existing `.env`. The prod audit runs
  with read-only credentials.
- Run `/security-review` on the Phase 2 PR (it adds request fields and prompt text).

## 9. Testing

| Layer | Tests |
|---|---|
| Unit (vitest) | `frameReferences.test.ts`: roster vs prompt fallback; plain-name prompt with roster still gets the sheet; `clipUid` mismatch falls back to prompt text; cap and priority order; dedupe; each policy; label sanitizing; `isRemoved` blocks the PropDesigner fallback |
| Component | `FrameCard.test.tsx`: strip renders roles, not-loaded state, missing-sheet warning, old jobs with no roles, keyboard focus and `aria-expanded` |
| Contract | `src/test/routes/`: image submit proxy forwards `referenceRoles`; length mismatch rejected |
| Backend (pytest) | request validation (lengths, unknown role); gate OFF gives byte-identical `parts`; gate ON assembles role lines in order; `reference_loaded` written on a fetch failure |
| Prompt guards | lockfile + version guard for `image_reference_roles` (CI-blocking) |
| i18n | `npm run i18n:check`, `npm run i18n:generate -- --check`, `mithril/no-raw-hangul` |
| Manual | sandbox project: generate 5 frames per image component with gates ON; confirm the strip matches the job doc |

## 10. Delivery plan (child issues, one at a time)

1. **Audit script** (§5.1). Post findings on #967. Gates everything after it.
2. **Backend contract + `reference_loaded` + registered role template** (§5.3), gate OFF.
3. **Shared builder + `clipUid` on frames** (§5.2), replacing the five collectors, gate OFF.
4. **Frame card reference strip** (§5.4). Can go before 3 if the audit shows the UI is the urgent part.
5. **A/B probe** (§5.5). Paid. Budget to be approved first.
6. **Default ON + re-audit** (§5.6); remove old collectors in a later release.

---

## 11. Concerns and policy conflicts

**C1. There are no brand guidelines, UX standards or security policies to conform to.** No such
documents exist in the repo (`guides/` has i18n, CI, prompts, character consistency, seeding,
eval gate, competitor notes), and no available skill holds them. I could not "apply" them. The spec
conforms to what is enforced: CLAUDE.md, the `guides/` above, existing component styling, and the
controls in code. If written policies exist outside the repo, this spec needs a review against them
before Phase 3 (UI) and Phase 2 (security surface).

**C2. The `frontend-design` skill contradicts the codebase convention.** The skill asks for a
distinctive, opinionated visual identity and specifically warns against all-caps labels and
identical card kits. The repo rule is that new code reads like the surrounding code. `FrameCard`
already uses `uppercase tracking-widest` badges and a uniform slate card. A distinctive strip
inside one existing card would make the card inconsistent. **Resolution:** the card's existing
idiom wins. From the skill I took only the copy rules (plain language, errors that say how to fix
the problem, user-facing names like "Earlier frame" rather than `prior_frame`) and the
accessibility floor. New labels use sentence case. Existing all-caps badges are left alone, since
changing them is out of scope.

**C3. Prompt text lives outside the prompt-management system.** The wording this spec changes sits
inline in `providers/image/gemini.py`, which the lockfile doesn't cover, so editing it in place
would pass CI. That is allowed but against the guide's rule. **Resolution:** move only the new,
role-aware text into a registered template, and leave the legacy branches inline and unchanged.
That way the gate-OFF path stays byte-identical. Cost: two places hold reference wording until the
legacy branches are deleted (the follow-up after Phase 5). Migrating the legacy text too would change the
prompt behavior of every other `gemini_image_provider` caller and needs its own issue.

**C4. Earlier frames: user preference vs measured risk.** The originator wants earlier frames kept
for consistency. The code shows they are the likeliest cause of the scene mismatch (copy-exactly
instruction, other scenes' pose and background, drift compounding frame to frame). This spec does
not decide it. The A/B decides, with a decision rule written before the run (§5.5). If the
originator wants earlier frames kept regardless of the result, `identity_only` is the fallback, and
that should be stated before the A/B so the run isn't wasted.

**C5. Firestore security rules can't be verified.** `firestore.rules` isn't in this repo. The card
adds no new reads, but I can't confirm job docs are scoped to their project's members. Whoever
owns the Firebase console should confirm this before Phase 3 ships.

**C6. The reporter's case can't be reproduced.** The project was deleted. The audit measures the
failure classes across other projects. It can't confirm they are what this user saw.

**C7. The A/B cost has no budget yet.** 20 frames × 4 arms × 2 seeds = 160 Gemini image calls,
plus judge calls. I haven't priced it (check `credits.py` rates). It needs approval before
Phase 4, per the team's rule for paid probes.

**C8. Shared builder changes NSFW behavior.** NSFW frames start getting labels, dedupe and the cap
for the first time. Its CSV frames have no roster, so they use prompt text only. NSFW should be in
the manual check, and its owner should sign off.

**C9. Gemini's limit on long image prompts.** Role lines add up to ~280 characters on top of the
character continuity block. If 400s rise in Phase 5, drop the closing line first, then shorten the
intros. Watch `error_message` on image jobs for a week after the flip.
