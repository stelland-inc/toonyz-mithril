# Intent: Physical contact between characters renders badly and nothing redirects it

- **Author:** Rafi Ramadhan
- **Issue:** #974
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-10-26

## Problem
When two characters touch — a grab, a catch, a bump, a rescue — the video model skips or
garbles the moment. Mithril's directing has no rule for ordinary (non-sexual) contact, so
the clip asks the model to draw exactly the thing it does worst.

Source: manual production pilot of 〈The Guardian of the Four Gods〉 ep. 1 (Higgsfield,
10/16–10/23), feedback log 2026-10-23 (not in the repo), sections 6 and 7, rule R10.
- G5 rescue, 1st take (15s): the monster's threads just vanished and Narin was suddenly in
  Eunho's arms; the rescue itself was never shown. Worker: "came out awkward".
- Fix: hide the contact. G5-A (6s): "A sharp burst of silver-white light explodes… The
  light fades… Narin is already held in a princess carry." Accepted on the 1st try.
- G3 doorway bump: 6 generations and never right. Solved in editing (thud sound, screen
  shake, white flash), which Mithril cannot do (rule R13, out of scope).
- The feedback log says most of the worker's notes were about two characters touching and
  door/prop blocking; this is where #971's codes A–C come from.

What Mithril has, from the code:
- `app/prompts/scene_redirection.py` puts a redirect table into the Storyboard prompt:
  sexual contact → reflection / silhouette / cutaway; death → face or hand ECU; large
  battle → one-on-one; VFX glow → must be paired with a visible physical result.
  Ordinary contact (grab, catch, carry, bump, hug) is in none of these.
- The VFX row says light effects alone don't render convincingly. The pilot's fix is a
  light burst, but one followed by a visible result (she is already held), so the two are
  compatible; design must keep it that way.
- #971 will *flag* contact clips (codes A1/A2) but deliberately does not rewrite them;
  rewriting was left to a later intent, only on a GO from its precision probe.

## Proposed outcome
1. A measured answer on Mithril's pipeline (Seedance via WebnovelTrailer): for the same
   contact clips, is the clip accepted more often when the contact is redirected (hidden
   behind a light burst, an insert shot or a cut, then the result shown) than when it is
   drawn directly?
2. If yes: clips with ordinary physical contact get a redirected staging by default, and
   the story beat (who saved whom, who pushed whom) is still clear to the PD.
3. If no: a recorded "no action", with the numbers.

## Affected users and systems
- Users: PD (reviews), creators
- Pipelines and project types: text-to-video, all types ending in WebnovelTrailer; NSFW
  variants (their sexual-contact rule already exists and must not change)
- Stages: `webnovel-storyboard` (where the redirect table lives), `direction-analysis`
  (writes the video prompt from the storyboard), WebnovelTrailer video
- Backend: storyboard and direction analysis prompts; possibly `scene_redirection.py`
- Data: none expected
- Prompts: storyboard and/or `direction_analysis_video`; version bump and relock if changed

## Constraints
- New behavior behind a gate, default OFF.
- The existing sexual-contact, death, battle and VFX rows keep their current behavior.
- Paid renders for the comparison: small fixed clip set, sized before spend.
- The beat must survive: hiding the contact must not hide what happened.

## Out of scope
- Detecting contact clips automatically (that is #971).
- Sound effects, screen shake or other editing effects (R13).
- Door and prop blocking (#971 codes B/C), unless the PD wants it folded in.

## Measurement
No baseline for contact clips on Mithril. First step: pick contact clips from sandbox
projects by hand (or from #971's tags once they exist), render each both ways with the
same inputs, PD judges blind: accepted or not, and is the beat clear. Clip set and pass
threshold fixed before rendering.

## Open questions
- Run this before or after #971's precision probe? #971 left rewrites for after its GO;
  this intent can be measured on hand-picked clips without the detector. (Rafi + PD)
- Is a light burst right for every genre, or only fantasy? A grab in a school romance may
  want an insert shot or a cut instead. (PD)
- Include door/prop blocking now, or keep this to person-to-person contact? (PD)
