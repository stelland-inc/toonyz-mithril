# Spec: Storyboard tab shows the video prompt that is sent, read-only

- **Issue:** #989
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-02

Ship in child issues, one at a time, in the order in [§10](#10-delivery-plan-child-issues-one-at-a-time).

---

## 1. Summary

What the code showed:

1. **The video tab is seven calls to one helper.** `ClipBody`'s `field()` renders an
   `EditablePromptCell` when an `edit` is passed and a read-only `Field` otherwise
   (`StoryboardViewerPopup.tsx:95-118`). The video tab calls it for `videoPrompt`, Sora, Veo and
   `videoPromptA-D` (`:166-172`). Making the tab read-only is a local change to that tab.
2. **The read-only `Field` already gives PD the Korean reading.** It wraps non-Korean text in
   `ReadingText`, which registers for the `video` reading translation (`:68-78`,
   `components/ReadingText.tsx:12-20`). Going read-only does not lose the Korean view.
3. **The text that is sent is one pure function.** The trailer takes the base prompt from
   `getEffectivePromptSource(frame, provider, variant)` (`WebnovelTrailer/index.tsx:2946`), then
   adds style lines and movement tokens on top (`:2953-2961`). The tab can call the same function,
   so it can't drift from the trailer.
4. **The trailer's frames can be rebuilt outside the trailer.** Saved trailer clips are read per part
   with `getWebnovelTrailerClipsByPart` (`services/firestore/webnovelTrailer.ts:334`), mapped to
   frames inline in the trailer (`index.tsx:1773-1860`), then given the storyboard clip's
   `directionAnalysis` (`attachDirectionAnalysis`, `utils/storyboardImport.ts:11-26`). A part with
   no saved clips is built from the storyboard (`buildFramesFromStoryboardClips`, `:33`), with
   `videoPromptA-D` left empty.
5. **The join key is not the stored `clipIndex`.** A saved trailer clip's `clipIndex` is the flat
   row index (`index.tsx:1880`, `:2182`, `:2276`). The restore reads the storyboard coordinates back from
   `sceneTitle` ("Clip S-C") with `parseSceneCoords` (`:202-206`, `:1775-1799`). The tab has to use
   the same rule, or it reads the wrong frame.
6. **The Direction Analysis edit lock goes dead.** `editLockKey` locks only video fields while
   Direction Analysis runs (`utils/storyboardEditLock.ts:4-6`, `:19`). With no editable video field,
   that branch and its `sbv_edit_locked_da` copy have no use.

The design in one line: **render the video tab's A-D read-only from `getEffectivePromptSource`
over the frame the trailer would restore, label each with its source, and drop the Sora, Veo and
main fields.**

---

## 2. Sources and policies applied

| Asked for | What exists | Applied as |
|---|---|---|
| Trailer stage owns video edits | Intent, Decisions 2026-11-02 | No video field on the tab accepts input (§5.1) |
| Remove Sora, Veo, main `videoPrompt` | Intent, Decisions 2026-11-02 | Removed from the video tab; data untouched (§5.1) |
| Show the sent text with its source | Intent, Decisions 2026-11-02 | `getEffectivePromptSource` over the restored frame (§5.2) |
| One resolver, no drift | `effectivePrompt.ts`, #987 | The tab calls it; no copy of the branch order |
| Restore logic in one place | `index.tsx:1773-1860` inline | Moved to a pure helper the trailer and the tab both call (§5.3) |
| i18n | `guides/i18n.md`, `t()` typed keys | New `sbv_*` keys in `translations.csv`, `npm run i18n:generate` |
| Image edit behavior (#934) | `syncFrame`, `frameSync.ts` | Untouched |

---

## 3. Requirements

### Functional

| ID | Requirement | Check |
|---|---|---|
| FR1 | On the editable Storyboard tab, no video field accepts input. | Component test: no `EditablePromptCell` on the video tab |
| FR2 | The video tab shows A-D only. Sora, Veo and main `videoPrompt` are not shown, in editable or read-only mounts. | Component test |
| FR3 | Each variant shows `getEffectivePromptSource(frame, provider, variant).text` for the frame the trailer would use for that clip. | Unit test on the resolver helper (§5.2) |
| FR4 | Each variant shows a source label: "Direction Analysis" for `direction_analysis`; "Edited on trailer stage" for `manual`, `csv` and `override_unknown`; no label for the two fallbacks. | Unit test on the label map |
| FR5 | A variant with empty text shows a "no video prompt yet" note instead of hiding. | Component test |
| FR6 | The video tab shows one line saying video prompts are edited on the trailer stage. | Component test |
| FR7 | The trailer restores exactly the frames it restores today. | Existing trailer tests; a parity test on the extracted helper |
| FR8 | Image prompt fields, story fields and #934 frame sync behave as today. | `frameSync.test.ts` unchanged and green |

### Non-functional

| ID | Requirement |
|---|---|
| NFR1 | No backend change. No Firestore write is added. |
| NFR2 | No stored field is removed or rewritten. `soraVideoPrompt` / `veoVideoPrompt` stay on the clip and are still copied at first trailer build. |
| NFR3 | The tab adds at most two reads per load: the part's trailer clips and the trailer meta. A failed read never blocks the tab (§5.4). |
| NFR4 | No prompt text changes; no lockfile change. |

---

## 4. Current state (verified in code)

| Area | Fact | Where |
|---|---|---|
| Viewer mounts | Editable on Story Adaptation; read-only on Image Generator and Webnovel Trailer Image Generator | `StoryAdaptation/index.tsx:1710`; `ImageGenerator/index.tsx`; `WebnovelTrailerImageGenerator/index.tsx` |
| Field render | `EditablePromptCell` with `edit`, `Field` without | `StoryboardViewerPopup.tsx:95-118` |
| Video tab | 7 fields incl. Sora, Veo, main | `StoryboardViewerPopup.tsx:163-174` |
| Viewer load | `loadStoryboardPart` + `getImageGenFrames` | `StoryboardViewerPopup.tsx:372-383` |
| Sora recompute | Every edit recomputes `soraVideoPrompt` | `StoryboardViewerPopup.tsx:474-482` |
| DA lock | Video fields locked while DA runs | `utils/storyboardEditLock.ts:4-23` |
| Resolver | trailer edit/CSV > DA > provider field > `veoPrompt` | `WebnovelTrailer/utils/effectivePrompt.ts:20-59` |
| Base prompt | `getEffectivePromptSource` before style lines | `WebnovelTrailer/index.tsx:2946-2961` |
| Saved clips | Per part, sorted by stored `sceneIndex`, `clipIndex` | `services/firestore/webnovelTrailer.ts:334-358` |
| Restore map | Inline; coords from `sceneTitle` via `parseSceneCoords` | `WebnovelTrailer/index.tsx:202-206`, `:1773-1860` |
| First build | Only when the part has no saved clips | `WebnovelTrailer/index.tsx:1864-1920` |
| DA attach | Keyed by storyboard `sceneIndex_clipIndex` | `utils/storyboardImport.ts:11-26` |
| Provider | `frame.videoApi \|\| selectedProvider`; meta `providerId` | `WebnovelTrailer/index.tsx:2905`, `:1742` |

---

## 5. Design

### 5.1 The video tab

```tsx
if (tab === "video") {
  return (
    <div className="space-y-3">
      <p className="text-[11px] text-gray-400">{tr("sbv_video_edit_on_trailer")}</p>
      {(["A", "B", "C", "D"] as const).map((v) => (
        <SentVideoPrompt key={v} label={`${v} · ${tr(VARIANT_LABEL_KEY[v])}`} sent={sentVideo?.[v]} fallback={clip[`videoPrompt${v}`]} tr={tr} />
      ))}
    </div>
  );
}
```

- `VARIANT_LABEL_KEY` is an explicit `{ A: "sbv_var_a", … }` map, not a template literal (CLAUDE.md i18n).
- `SentVideoPrompt` renders the label, the source badge (§5.2) and the text through the existing
  `Field`/`ReadingText` path, so the Korean reading keeps working. Empty text shows
  `sbv_video_none` instead of hiding the variant.
- `sentVideo` is the resolved `{A..D: {text, source}}` for the clip, passed into `ClipBody`.
  When it is missing (read-only mounts, or the trailer read failed), `fallback` shows the clip's
  stored `videoPromptX` with no label, which is what those mounts show today.
- The video tab never receives `edit`. `ClipBody` keeps `edit` for the image tab.
- Sora, Veo and main `videoPrompt` are gone from every mount. That covers the read-only viewers
  too, since they share `ClipBody` (C1).
- `onSave`'s `soraVideoPrompt` recompute stays: image and story edits still feed the first
  trailer build (NFR2).
- `editLockKey`'s Direction Analysis branch and `isVideoField` are removed, with
  `sbv_edit_locked_da`. The storyboard-generating lock stays.

### 5.2 Resolving the sent text

New pure module `StoryAdaptation/utils/sentVideoPrompt.ts`:

```ts
export type SentSourceLabel = "direction_analysis" | "trailer_edit" | null;

export function sentSourceLabel(kind: VideoPromptSource["kind"]): SentSourceLabel {
  if (kind === "direction_analysis") return "direction_analysis";
  if (kind === "manual" || kind === "csv" || kind === "override_unknown") return "trailer_edit";
  return null; // provider_field, storyboard_fallback
}

/** Per clip, per variant: what the trailer would send, and from where. */
export function resolveSentVideoPrompts(
  scenes: SceneDocument[],
  clips: ClipDocument[][],
  trailerClips: WebnovelTrailerClipDocument[] | null,
  partIndex: number,
  provider: string,
): Map<string, Record<VariantKey, { text: string; source: VideoPromptSource }>>;
```

Inside, in the trailer's order:

1. Frames: `trailerClips` non-empty → `trailerClips.map(restoreFrameFromClip)` (§5.3). Empty or
   `null` → `buildFramesFromStoryboardClips(scenes, clipsByScene, partIndex)`, as the trailer does
   for a part with no saved clips.
2. `attachDirectionAnalysis(frames, scenes, clips)`.
3. For each frame and variant: `getEffectivePromptSource(frame, frame.videoApi || provider, v)`.
4. Key the result by `${frame.sceneIndex}_${frame.clipIndex}`. These are storyboard doc indices,
   the same key `attachDirectionAnalysis` uses. The viewer looks a clip up by
   `${scene.sceneIndex}_${clip.clipIndex}`.

A clip with no frame (the part has saved trailer clips but none for this clip; or the clip has no
prompt, so the build skipped it) gets no entry and falls back to §5.1's `fallback`.

Labels:

| Source kind | Badge | Key |
|---|---|---|
| `direction_analysis` | Direction Analysis | `sbv_video_src_da` |
| `manual`, `csv`, `override_unknown` | Edited on trailer stage | `sbv_video_src_trailer` |
| `provider_field`, `storyboard_fallback` | none | — |

The fallbacks get no badge. Both mean "no Direction Analysis yet", and the text is the stored
clip text, which is what the tab showed before.

The tab shows the **base** prompt. Style lines, movement tokens and the #962 `Image N` binding are
added at submit and are not shown. They are the same for every clip in the run, and showing them
would mean copying the trailer's style-state into the tab (C2).

### 5.3 One restore helper

The inline restore map at `WebnovelTrailer/index.tsx:1773-1860` moves, unchanged, to
`WebnovelTrailer/utils/restoreFrame.ts`:

```ts
export function parseSceneCoords(frameNumber: string | number | null | undefined): { sceneIndex: number; clipIndex: number } | null;
export function restoreFrameFromClip(clip: WebnovelTrailerClipDocument, idx: number, partIndex: number): WebnovelTrailerFrame;
```

The trailer calls `savedClips.map((c, i) => restoreFrameFromClip(c, i, selectedPartIndex))`. This
is a move with no behavior change, so the trailer and the tab can't read a saved clip differently.
`parseSceneCoords` moves with it; the restore is its only caller.

### 5.4 Loading

In `StoryboardViewer`'s load effect, only when `editable`:

```ts
Promise.all([
  loadStoryboardPart(projectId, partIndex),
  getImageGenFrames(projectId).catch(() => []),
  editable ? getWebnovelTrailerClipsByPart(projectId, partIndex).catch(() => null) : null,
  editable ? getWebnovelTrailerMeta(projectId).catch(() => null) : null,
])
```

- `trailerClips === null` means the read failed. The tab then has no `sentVideo` and shows the
  fallback. It never builds frames from the storyboard after a failed read, because the result
  might contradict saved trailer edits.
- Provider: `meta?.providerId ?? getDefaultProviderId()`. It only matters for clips with no
  Direction Analysis (resolver branches 3–4).
- `resolveSentVideoPrompts` runs in a `useMemo` over `scenes`, `clips`, `trailerClips`, the
  provider and `partIndex`. A Direction Analysis completion reloads through the existing
  `refreshKey` path. Trailer edits happen on another stage, and the viewer reloads on mount.

---

## 6. Data changes

None. Reads only: `webnovelTrailer/clips` by part and the trailer meta doc, both already read by
the trailer.

## 7. Deploy order

Frontend only. Each child ships on its own.

## 8. Security

No new input or trust boundary. The tab reads two Firestore paths the same client already reads on
the trailer stage, under the same rules.

## 9. Testing

| Layer | Tests |
|---|---|
| Resolver | `sentVideoPrompt.test.ts`: DA text and badge on a clip with DA and no trailer clips; trailer edit wins with `trailer_edit` badge; CSV origin → `trailer_edit`; saved clips whose stored `clipIndex` is the flat row index still join by `sceneTitle`; clip absent from saved clips → no entry; no DA → fallback with no badge; `trailerClips === null` → empty map |
| Restore parity | `restoreFrame.test.ts`: a saved clip fixture maps to the same frame the inline code produced (snapshot taken before the move) |
| Component | Video tab: 4 variants, no `EditablePromptCell`, no Sora/Veo/main, the trailer hint line, the empty note; image tab still editable |
| Edit lock | `storyboardEditLock.test.ts` updated: the DA branch is gone, the generating lock stays |
| Existing | `effectivePrompt.test.ts`, `storyboardImport.test.ts`, `frameSync.test.ts`, `TrailerClipCard.test.tsx` unchanged and green |
| Guards | `npx tsc --noEmit`, `npm run lint` exit code (`no-raw-hangul` on new copy), `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run test` |
| Sandbox (child 3) | Intent's done check (§10) |

## 10. Delivery plan (child issues, one at a time)

1. **Video tab read-only, three fields removed.** §5.1 without `sentVideo`: A-D render read-only
   from the clip's stored `videoPromptX`, plus the hint line and empty note. Sora, Veo and main
   removed. DA lock branch and `sbv_edit_locked_da` removed. New keys `sbv_video_edit_on_trailer`
   and `sbv_video_none`. This child closes the main bug on its own: no edit that goes nowhere.
2. **Show the sent text and its source.** §5.2–§5.4: extract `restoreFrameFromClip`, add
   `resolveSentVideoPrompts`, load the trailer clips and meta, add the badges
   (`sbv_video_src_da`, `sbv_video_src_trailer`).
3. **Sandbox done check (no spend).** On a sandbox project with Direction Analysis and a trailer
   part:
   - the video tab offers no input and shows only A-D;
   - an untouched clip shows the Direction Analysis badge and the same text as the trailer card;
   - edit one variant on the trailer stage, reopen the tab: that variant shows the trailer text
     with the trailer badge;
   - no render is needed. The tab text is `getEffectivePromptSource`'s output, which is the base
     of the sent prompt by construction (§1 item 3). A job already rendered from that clip
     confirms it: its `prompt` contains the tab text, and on a job from after #987 its
     `prompt_source.kind` matches the badge. "Contains", not "ends with": the project style line
     is appended after the base prompt (`withProjectStyleLine`, `Studio/styleConfig.ts:500-503`).
   - Result 2026-11-02: passed on sandbox `YDOhPWnut06Xcff9sxkk` part 0 (Clip 3-1 A untouched;
     Clips 1-1, 2-2, 4-1 A trailer-edited; job `0ded6cb4` contains the tab text). No sandbox video
     job carries `prompt_source` yet (all 59 predate #987), so the `kind` half was not checked
     against a job; the badge mapping is unit-tested for all six kinds.

---

## 11. Concerns and policy conflicts

**C1. The read-only viewers change too.** The intent says the image generator viewers are
unaffected. They share `ClipBody`, so removing Sora, Veo and main also removes those fields there.
They were read-only there, and they show the same dead fields. Keeping them would need a prop that
exists only to show fields the intent decided to drop. Recommended: accept the removal everywhere.
Those mounts do not get the sent-text resolution: they keep showing the stored A-D, as today.

**C2. The tab shows the base prompt, not the full sent string.** Submit puts the visual style line
and movement tokens in front of the base prompt, and the backend resolves `{ID}` to `Image N`
(#962). The tab shows what PD controls per clip. Showing the full string would mean reading the
trailer's style picks into the tab. The hint line already sends PD to the trailer, which shows it.

**C3. Stale trailer frames show as they are.** After a storyboard regenerate, a part keeps its saved
trailer clips (the trailer rebuilds only an empty part, `index.tsx:1864`). The tab then shows a
trailer edit at a coordinate whose storyboard clip changed. That text is what the trailer sends, so
the tab is truthful. Fixing stale trailer frames is out of scope.

**C4. A clip the trailer never built shows its stored text.** If a part has saved trailer clips
but none for this clip, the trailer will not render it. The tab shows the stored `videoPromptX`
with no badge, as a read-only mount does. A "not in trailer" badge would be more exact, but it is
a new state the intent did not ask for.

**C5. `updatePartClipPrompt` still accepts video fields.** The context method types its field as
`EditableClipField`, which includes the seven video fields (`MithrilContext.tsx:351`). After
child 1 nothing calls it with one. Narrowing the type is optional cleanup, left out to keep the
context API frozen.

---

## 12. Open questions

None. C1 accepted (originator, 2026-11-02): Sora, Veo and main are removed from the read-only
viewers too.

Next step: `plan.md`, then child 1.
