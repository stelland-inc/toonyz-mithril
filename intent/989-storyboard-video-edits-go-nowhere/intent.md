# Intent: Storyboard tab video prompt edits never reach the render

- **Author:** Rafi Ramadhan
- **Issue:** #989
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-01

## Problem
The expert Storyboard tab on the Story Adaptation stage (#931; `StoryAdaptation/index.tsx:1705-1712`
mounts `StoryboardViewer` with `editable`) lets PD edit seven video fields per clip: `videoPrompt`,
Sora, Veo and `videoPromptA-D` (`StoryboardViewerPopup.tsx:166-172`). The edit is saved to the
per-part storyboard clip (`updatePartClipPrompt`). It does not change what is sent to Seedance:

- The trailer resolves each frame's prompt in this order (`WebnovelTrailer/utils/effectivePrompt.ts:31-59`):
  1. a trailer-stage edit or CSV import (`frame.videoPromptA-D`);
  2. `directionAnalysis.videoPrompts[variant]`;
  3. the provider field (`soraPrompt` / `veoPromptOverride`, copied from the Storyboard tab's Sora/Veo fields);
  4. `veoPrompt`, copied from the Storyboard tab's `videoPromptA || videoPrompt` (falling back to
     `imagePromptA`, `storyboardImport.ts:53,73`).

  Storyboard tab edits can only land in 3 or 4. Direction Analysis runs automatically after the
  storyboard, so almost every clip has 2, and it wins. Import deliberately leaves
  `frame.videoPromptA-D` empty so later DA runs show (`storyboardImport.ts:116`, #959).
- Even 3 and 4 are reached only by edits made before the trailer frames exist. Fields 3 and 4 are
  copied once, when the frames are first built (`buildFramesFromStoryboardClips`,
  `WebnovelTrailer/index.tsx:1870`). Restoring saved frames refreshes only `directionAnalysis`
  from the clip (`attachDirectionAnalysis`, `:1929`). So an edit made after that reaches no branch,
  even on a clip with no Direction Analysis.
- Any Direction Analysis re-run overwrites `videoPrompt` and `videoPromptA-D` on the clip
  (`mithril-backend/app/services/firestore.py:4246-4255`), so the edit is also lost from the tab itself.
- Image prompt edits on the same tab do get pushed to the Image Gen frame (#934, `syncFrame`,
  `StoryboardViewerPopup.tsx:429-458`). Video prompt edits have no equivalent push. The two kinds
  of field sit next to each other but behave differently.

Observed: PD edits a video prompt on the Storyboard tab, the save succeeds, and the render uses
Direction Analysis text. Expected: either the edit reaches the render, or the tab does not offer
an edit that cannot.

Repro: open a project whose clips have Direction Analysis, edit `videoPromptA` on the Storyboard
tab, then open the trailer stage. The frame's prompt shows the DA text (`source.kind = direction_analysis`).

## Proposed outcome
The trailer stage owns video prompt edits. It already lets PD edit a frame's prompt, outranks
Direction Analysis, and records where each edit came from (`videoPromptOrigin*`). The Storyboard
tab stops offering video prompt edits:
- The tab's video fields are read-only. They show the text the trailer will send for that clip
  and variant, not a value that Direction Analysis may later replace.
- The tab tells PD where video prompts are edited (the trailer stage).
- Image prompt and story fields on the tab stay editable.

Checkable: on the Storyboard tab, no video field accepts input and only A-D are shown. For a clip with Direction
Analysis, each variant's text on the tab matches the trailer frame's effective prompt
(`source.kind = direction_analysis`) and the video job's sent prompt.

## Affected users and systems
- Users: PD (expert mode)
- Pipelines and project types: text-to-video: `text-to-video`, `text-to-video-nsfw`,
  `webnovel-trailer`, `webnovel-trailer-nsfw` (the types with the `story-adaptation` stage)
- Stages: `story-adaptation` (Storyboard tab). The trailer video stage stays the edit surface and
  is not expected to change. The same viewer is opened read-only from the image generator stages;
  those are unaffected.
- Backend: none expected. `direction_analysis` job writes the fields the tab shows.
- Data: per-part storyboard clip `videoPrompt`, `videoPromptA-D`, `soraVideoPrompt`,
  `veoVideoPrompt`; trailer frame `videoPromptA-D` / `videoPromptOrigin*`
- Prompts: none expected

## Constraints
- Trailer-stage edits and CSV imports keep winning over Direction Analysis (#959).
- A Direction Analysis re-run must still update clips nobody edited (#959's reason for leaving
  frame prompts empty).
- #987's sent-prompt trace stays correct: `prompt_source` must name the real source.
- Image prompt edit behavior (#934) unchanged.
- Story fields on the tab stay editable.
- Sandbox first, then prod.

## Out of scope
- Changing what Direction Analysis writes, or the assembler format (#987, #988).
- Making Storyboard tab edits reach the render (override field, surviving DA re-runs, pushing to
  existing trailer frames). Not needed while the trailer stage owns video edits.
- Changes to the trailer stage's prompt editor.
- Image prompt fields on the tab.
- The read-only viewer on the image generator stages.

## Measurement
No baseline. Edits on the Storyboard tab leave no marker, so nobody knows how often PD has edited
a video field there and lost it. First step: on sandbox, count storyboard clips whose
`videoPromptA` differs from the text Direction Analysis last wrote for that clip, as a rough
upper bound on lost edits.

Done means: on one sandbox clip with Direction Analysis, the Storyboard tab offers no edit on any
video field, and its A-D text matches the trailer frame's effective prompt and the sent prompt.

## Decisions
- 2026-11-02: the trailer stage owns video prompt edits; PD already edits prompts there. The
  Storyboard tab's video fields become read-only. This also settles whether tab edits should
  survive a Direction Analysis re-run: there are no tab edits.
- 2026-11-02: the Sora, Veo and main `videoPrompt` fields are removed from the tab; it shows A-D
  only. Removal is display-only: the clip fields stay in Firestore and the trailer still copies
  `soraVideoPrompt` / `veoVideoPrompt` into `soraPrompt` / `veoPromptOverride` at first build.
  Nothing is lost, because nothing typed into these fields reached the render:
  - main `videoPrompt` is the same text Direction Analysis writes to `videoPromptA`
    (`firestore.py:4246-4247`), so it duplicates A;
  - Sora and Veo stay selectable trailer providers, but their fields rank below Direction Analysis
    (`effectivePrompt.ts:44-58`) and are copied only at first build, so a tab edit could reach the
    render only on a clip with no Direction Analysis whose trailer frames did not exist yet.
  The popup's `buildSoraVideoPrompt` recompute on other edits (`StoryboardViewerPopup.tsx:474-482`)
  keeps the stored value fresh for that first build and stays.
- 2026-11-02: for each variant the tab shows the text that is sent, labelled with its source:
  "Direction Analysis", or "Edited on trailer stage" when the trailer frame has its own edit or
  CSV import. Showing Direction Analysis text for a trailer-edited clip would repeat this bug in
  reverse. This needs the tab to read trailer frames; the Image Gen frame lookup
  (`findFrameForPrompt`, #934) is the precedent. Fallback, only if that read proves costly:
  Direction Analysis text plus an "overridden on trailer stage" note.

## Open questions
None.
