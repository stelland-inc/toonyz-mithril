# Intent: approvals skip their own checks

- **Author:** mizan
- **Issue:** none yet. This is roadmap task P0.3 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local). Part 1 covers STY-06, STY-07, UX-04, UX-05 and UX-06, and blockers 5 and 7 (the `ACTING_SCOPE` dead end).
- **Type:** fix (changes business logic: stricter approval)
- **Status:** draft
- **Date:** 2026-11-14
- **Approval:** the PD approved Phase 0 ("Mulai Phase 0"). The strict rule sits behind `RC3_WORKFLOW_CONTRACT_ENABLED`, in the `rc3.v1` profile.

## Problem

1. **Approval ignored the checks.** Approve stayed enabled while check errors remained, and approval was a plain browser write. The backend re-checked the script one stage later, and never re-checked the direction.
2. **Two check errors were dead ends.**
   - A voice-over beat on a project without voice-over (`VOICEOVER_DISABLED`) could not be edited: the editor has no delivery field, and every edit re-ran every check.
   - An acting note for a listener (`ACTING_SCOPE`, 2026-11-14 direction #4) could be neither edited nor overridden.

   Both needed a paid rerun.
3. **Any edit on a run with errors was refused.** Every edit re-ran every check and was refused while any old error remained, even one the edit did not touch.

## Proposed outcome

1. **Approvals go through the server.** `POST /rc3-approvals/script` and `/direction` apply the rule to the document as it is now, inside a transaction, and write `approval {digest, approvedBy, approvedAt, via: server, checkErrorsAtApproval, override}`.
   - The page always calls these routes.
   - Without the contract the rule is the old one: ready, with a current digest.
2. **With the contract:**
   - Check errors refuse the approval, unless every error may be overridden and the PD gives a reason of at least 10 characters. That reason is recorded with the codes it overrides.
   - The page shows the server's reason. When the server asks for a reason, it offers "Approve with this reason".
3. **One table (`rc3_workflow.REPAIRS`) decides, for every code `check_script` and `check_direction` can return, how the PD gets past it:** auto, edit, override or rerun. A test fails when the package grows a code nobody decided on. It already caught `DUPLICATE_ACTOR`.
4. **The stage that consumes an approval re-checks it.**
   - Direction creation accepts a script with errors only when each one was overridden.
   - Storyboard creation now checks the direction the same way. It never re-checked it before.
5. **Edits are refused only for errors they add.** The errors that remain are stored on the run or direction.
6. **Automatic repairs before the checks:**
   - A voice-over line with a speaker becomes spoken. One without a speaker becomes a quoted action beat (`voiceoverRepairs`).
   - An acting note outside its beat's actors, or a duplicate, is dropped (`actingRepairs`).

## Part 2

7. **Refusals are typed.** Every refused submit's `detail` is `{code, message}`, so auto-start shows the reason instead of "Could not start Direction (submit_failed)" (UX-08).
8. **Only the project's owner or an admin decides,** with the contract on. This applies to approving, continuing a review and accepting a blocked cut. It is the page's own rule (`hasProjectAccess`), and the proxies now pass the session role (UX-07).
9. **A review override names the digest of what it continued** (UX-07).
10. **One server switch for continuing a review.** `GET /rc3-approvals/config` tells the page what the backend runs. The env flag is only a fallback while the server can't say. `rc3.v1` turns continuing on (UX-07).
11. **No silent hiding.** When a review can't be continued, the page says why: the switch is off, or check errors must be fixed first (UX-12).

## Out of scope (later)

- **The remaining raw exception texts** in job errors (UX-11).
- **Explaining every other disabled button** (UX-12): Build plan, Generate in review.
- **Frame approval with a hard finding needing a reason.**
- **A delivery and kind editor for beats.**
- **Firestore security rules that deny client writes to `approval`.** There is no rules file in this repository. Until rules deny those writes, the server re-check at the consuming stage is the guard.
