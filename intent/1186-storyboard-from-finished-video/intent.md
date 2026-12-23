# Intent: The demo needs a storyboard made from a finished video

- **Author:** Rafi Isakh
- **Issue:** #1186
- **Type:** feature (demo only)
- **Status:** draft
- **Date:** 2026-12-23

## Problem

The webnovel demo has to show one episode going from story to storyboard with the same characters and places
throughout. Character and place consistency in the app is not reliable enough for that yet.

For the demo, the video will be made outside the app from the approved direction. The app has no way to use it:

- The RC3 storyboard step (stage 43, `rc3-storyboard`) comes before video and draws its own first frames. It cannot
  take pictures from a video.
- The RC3 video step (stage 44) makes its own clips from an approved storyboard. It cannot take a finished video.
- The video splitter (`video_splitter_generation.py`) was built for restyling. It shortens pieces to 5, 8 or 10
  seconds, splits shots over 10 seconds and merges pieces under 2 seconds, so its pieces do not follow the
  direction's shots.

## Proposed outcome

Flow: story setup → script → characters and places → direction → video (made outside the app) → final cut (uploaded) →
video (its clips) → storyboard. In the app the steps keep their usual order: storyboard, video, final cut.

1. On the final cut step, a person uploads one finished video for an episode with an approved direction.
2. The app cuts it into as many pieces as the direction has shots, at the strongest visual cuts. Piece 1 is shot 1,
   piece 2 is shot 2, and so on. If it finds too few cuts, it splits the longest pieces and flags them for checking.
3. The video step shows the pieces as clips, one per shot. The person can move, add or remove a cut there; the result
   always has one piece per shot.
4. The storyboard step, read-only, shows for each shot the middle frame of its piece with the camera, action and
   dialogue from the direction.
5. Optional, dropped if time is short: the person picks from 5 frames per shot instead of the middle one.

Checkable: one demo episode goes through the whole flow, and a person has checked every storyboard shot against its
piece of the video.

## Affected users and systems

- Users: the person preparing the demo, and the people who watch it.
- Pipelines and project types: demo projects only. Both RC3 project types share `RC3_STAGES`
  (`config/projectTypes.ts`), so changing that list would change normal projects.
- Stages: script, sheets and direction are used as they are. In a demo project,
  storyboard (43), video (44) and final cut (45) each show a demo page in place of their normal content.
- Backend: finding the cuts. PySceneDetect is already installed for the video splitter.
- Data: new. The uploaded video, the start and end time of each piece, and the direction version they belong to.
- Prompts: none.

## Constraints

- **Order is the only link between a piece and its shot.** The video must keep every shot of the direction, in order,
  with no added title cards or extra shots. One missed or false cut puts the wrong picture beside the shots after it,
  and the app cannot notice, so a person has to check.
- Whoever makes the video gets the approved direction's numbered shot list and the character and place images, from
  the app or sent to them.
- Everything sits behind a demo-only switch. Normal projects behave exactly as before, including on the same
  deployment.
- Pieces are saved as start and end times on the one video, not as separate files, so fixing a cut only changes a
  time.
- Only the project's owner or an admin may upload. The existing upload route for the video splitter checks sign-in
  but not project access, so it cannot be reused as it is.
- The existing video splitter keeps working as it does today.

## Out of scope

- Exporting video prompts.
- Matching pieces to shots by what they show; they are paired by order only.
- AI analysis of the shots.
- Making or editing the video in the app.
- Changes to the normal storyboard, approval or export flow.
- Fixing character and place consistency in the app.

## Measurement

No baseline: today this cannot be done. Two checks come before the build:

1. **Consistency test (no code):** 2–3 shots with the same character, made in the chosen tool from the direction text
   and images copied by hand. If the character does not stay the same, this approach does not solve the problem.
2. **Cut detection on a sample video in the demo's style:** how many cuts are right, missed and false. This has not
   been tested yet.

## Decisions (2026-12-23)

- **D1.** The upload is one finished video per episode, not one clip per shot.
- **D2.** The number of pieces is the direction's shot count. There is no matching step.
- **D3.** No prompt export.
- **D4.** The final cut step takes the upload, the video step shows the clips, and the storyboard step shows the pictures.
- **D5.** The demo is on sandbox, and this is built on the `sandbox` branch.

## Open questions

1. Which tool or studio makes the video?
2. Can they keep every shot in the direction's order, with nothing added? If not, D2 does not hold and a matching
   step is needed.
3. What is the demo date? It decides whether the frame picker stays in.
