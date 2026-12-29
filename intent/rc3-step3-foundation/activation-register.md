# Step 3 foundation: activation register

The record of what each Step 3 part needs before it may be switched on for real work. Work item S3-001 of the Step 3
architecture proposal, Revision 3 (`docs/audit/STEP3_ARCHITECTURE_AND_IMPLEMENTATION_PROPOSAL_2026-11-22.md`,
section 13.5). That proposal is not in git; this file is the copy that is.

Update a row whenever its status changes. A status is never inferred from a passing test.

## The statuses, kept apart

| Status | Meaning here |
|---|---|
| **Implementation complete** | The code is on `integration/rc4-redesign`, behind a switch that is off by default. |
| **Free validation complete** | Checks that cost no provider call passed: unit, fixture and regression tests, type checks, request snapshots, offline browser checks. |
| **Known implementation defect** | Something the code gets wrong or cannot see, found by free validation or a review. Fixed by more implementation, not by a decision. |
| **Awaiting user decision** | What the right behaviour is has not been decided, or the part changes Step 1, Step 2 or a live request. Only the owner can unblock it. |
| **Awaiting paid validation** | The part changes a request to a model, or needs a model's reply. **Paid runs are not authorized at this stage**; each needs the owner's explicit approval. |
| **Independently reviewed** | Reviewed by reviewers who did not write the code (in this project: AI reviewer agents, not human reviewers), with the verdict recorded. A review is neither validation nor approval. (Added 2026-11-24.) |
| **Eligible for activation review** | Implemented, free validation complete (CI included) and independently reviewed with no open Critical or High finding. What is left are activation conditions for an activation review with the owner to settle: open Medium findings, owner decisions that condition switching on (not the part's design), sequencing, infrastructure checks, deployment. It authorizes nothing. (Added 2026-11-24.) |
| **Eligible for activation** | All of the above clear. Switching on is still a separate act on the owner's instruction, never because tests pass. |
| **Approved for activation** | The owner's explicit, recorded instruction to switch a named part on in a named environment. **None has been given for production.** On 2026-11-25 the owner authorized the three Step 3 switches **for sandbox only** (section "Owner decision of 2026-11-25: the three Step 3 switches in sandbox"). (Added 2026-11-24; updated 2026-11-25, when it said "None has been given".) |
| **Production release** | Not part of this plan. A separate future decision. |

A part can be in several columns at once; the columns are never merged into one phrase.

## Switches

| Switch | Default | In a quality profile? | What it turns on | Read by |
|---|---|---|---|---|
| `rc3_step3_foundation_enabled` | off | No (checked by `tests/test_rc3_step3_switches.py`) | S3-004 a (the "No look stated" badge), the S3-005 "versions of one person" block (only when identity assets are also on), S3-007's shadow log (alone it refuses nothing for a picture; S3-007's refusals need the switch below as well) | Backend `config.py` and `changed_sheets`; the page through `/rc3-approvals/config` as `step3Foundation` |
| `rc3_step3_sheet_pin_enforcement_enabled` (S3-007 SW-1, owner decision O-10; added by `43539ac8`) | off | No (checked by `tests/test_rc3_step3_switches.py`) | S3-007 image pinning, and only together with the foundation switch: a direction made then is marked `sheetPinImage: true`, and a marked direction whose pinned picture is no longer on its sheet reads as changed (refused) | Backend `config.py`, `changed_sheets` and direction creation (`sheet_pin_enforced()`); the page through the same config as `step3SheetPin` (the server sends the two switches ANDed) |
| `rc3_step3_sheet_prompt_guard_enabled` | off | No | S3-004 b, and only together with the foundation switch | The page through the same config as `step3SheetPromptGuard`; the page reads that key only (a hook test and a real-page test since `14a081be`; section "Open verification gaps") |
| `rc3_step3_planning_enabled` (E-04a, S3-206; CD-61) | off, in every environment | No (checked by `tests/test_rc4_e04_planning.py`) | Direction (03) is sent each scene's approved people's behaviour facts; v4 staging each approved ID's outfit at the scene's start; the storyboard (05) each approved ID's look; English only; only through the Step 3 package's gate (records switch with the foundation switch, opt-in list). **Must not be turned on anywhere until E-04b (S3-110, the graded gate) exists** (AC-E04-1; section "E-04: Step 3 planning reads and the graded gate"). E-04b: the graded gate on the Direction submit route. E-04c: the storyboard's comparison with its direction's stored package (`directionPackage`), the gate's copy on the direction (`step3Gate`) and the page's two marks | Backend `config.py`; the direction (03, staging) and storyboard (05) handlers, the Direction submit route; the page through `/rc3-approvals/config` as `step3Planning` (sent only while on, E-04c) |

One switch carries S3-004 a and the S3-005 versions block, so neither can be switched on alone. S3-007 has its own
switch since `43539ac8` (owner decision O-10 of 2026-11-23, which settles S3-007-D4): its refusals need both switches,
and the foundation switch alone gives S3-007's shadow log only (section "S3-007: what it compares").

**Most of S3-005 is behind neither M0 switch.** The identity panel's variant-link form and its wording, the loop and
"no sheet" checks, the conflict box, the list lifecycle (fix passes 6 and 7) and the server's save transaction, guard
document and 409/422 refusals all run whenever identity assets are on (`rc3_identity_assets_enabled`, which the quality
profiles `rc3.v2` and later turn on, `rc3_profiles.py`), with both M0 switches off. Only the "versions of one person"
block above the form needs the foundation switch as well.

**S3-006 is behind no switch** (`a0e47cf0`, Step 1; section "S3-006: Step 1 protagonist check and glossary save
order"). It runs in every RC3 project wherever a backend built from this branch runs, with every switch off
(switches-off item 13); Pipeline A is unchanged.

## E-04: Step 3 planning reads (S3-206) and the graded gate (S3-110)

E-04a (`work/e04-scene-planning-reads-package`, reviewed READY WITH CONDITIONS 2026-12-03) built the reads behind
`rc3_step3_planning_enabled`, off. E-04b (`work/e04b-readiness-gate`) built the graded gate behind the same switch: the
Direction submit route (which the automatic start also uses) builds one package (A-19, amended by CD-66 with a `roles`
and `kinds` map, schema v2) and stops when a main or supporting character, or one whose role is not known, is not
approved; extras, groups and narrators only warn; story props and rooms are listed as not checked. A start with a
written reason, by a person the approver rule lists, goes on and is stored beside the direction
(`directions/{d}/step3/gate`: who, when, the reason, the script IDs). Coordinator decision CD-61 (2026-12-03) adopts
Q3 and Q7 as the proposal states them: with the switch on, a graded gate warns or stops when main characters are not
approved, and an override is recorded with its reason; roles and relationships are never sent to Direction.

E-04c (`work/e04c-package-current`, 2026-12-04; closes E04B-D1 option (b) and E04B-D3) adds, behind the same switch:
the storyboard (05) compares the package it builds with the one its direction stored (E-03) and records
`step3Planning.directionPackage` (only for a direction whose own `step3Planning` record shows it planned from that very
package, fix pass E04C-R-M1, else `unknown` / `NOT_PLANNED`; `current` only on proof; `changed` with the record keys
and their script IDs; `unknown` with a reason when the stored package is missing, not built, unreadable, not the one
planned from, too large to compare beyond its versions, or built from other inputs; never a refusal, never a change to
the 05 request); the submit route copies what
the gate said onto the direction (`step3Gate`: status, automatic or not, the override's time, reason and script IDs;
no user ID), before the job is queued, a failed copy failing the start as a failed gate record does; the page config
says the switch is on (`step3Planning`, sent only while on), and the page marks a direction started past a stop
("Planned with characters not approved", with the reason as plain text) on the Direction and storyboard steps, and a
storyboard whose `directionPackage` is `changed` ("Characters changed since Direction"), and, by coordinator decision
on E04C-R-L1, one quiet line for a comparison that failed ("Could not check the characters against Direction"). Off: byte-identical to the
base `a600340b4` (`tests/test_rc4_e04c_off_baseline.py`). `firestore.py` unchanged.

| Status | E-04a (S3-206) | E-04b (S3-110) | E-04c (E04B-D1 b, E04B-D3) |
|---|---|---|---|
| Implementation complete | On `integration/rc4-redesign` (MERGE 39, `78e6be495`) | On `integration/rc4-redesign` (`07cb912d1`, follow-up `82b177b30`; batch gate 2) | No: on `work/e04c-package-current` (local, not merged) |
| Free validation complete | Yes (off-baseline, on-tests, mutants, D3 gate on `32c3a8aa6`) | Step-end checks only (CD-64); the merge-batch D3 gate is the coordinator's | Step-end checks only (off-baseline recorded on the base, targeted tests, diff-scoped mutants, tsc, eslint, translations); the merge-batch D3 gate is the coordinator's |
| Independently reviewed | Yes, READY WITH CONDITIONS | Yes, READY WITH CONDITIONS (2026-12-04); fix pass MC-1..MC-3 `6b1c6d7ba`; spot-check READY TO MERGE (S-L1, S-L4, S-I1 fixed in the next commit; S-L2, S-L3 recorded) | Yes, READY WITH CONDITIONS (2026-12-04, head `89562d2e6`); fix pass for E04C-R-M1, R-L1, R-L2, R-L3 on the same branch; spot-check pending |
| Awaiting user decision | Question B (the language of model text) | Role source decided (CD-66). Supporting characters stop as main ones do: decided by CD-68 (E04B-Q3) | The six mark lines' copy (with E04B-Q5-copy) |
| Awaiting paid validation | PV-12 | None of its own (the gate sends nothing to a model); it is switched on with PV-12's reads | None of its own (nothing reaches a model) |

Activation conditions, each to be met before `rc3_step3_planning_enabled` is turned on anywhere:

| ID | Condition |
|---|---|
| AC-E04-1 | **E-04b exists**: the graded gate (S3-110) built, reviewed and gated, switched on together with the reads. The switch is never turned on before it. E-04b is built on `work/e04b-readiness-gate`, reviewed (spot-check READY TO MERGE), merged through the next gated batch |
| AC-E04B-1 | The approver allowlist (`rc3_step3_approver_uids`) names the owner where the switch is turned on; with it empty nobody can start Direction past a stop with a reason (the gate still stops) |
| AC-E04B-2 | Whoever turns the switch on reads that the gate builds one Step 3 package per Direction submit on the API (one read-only store transaction, the history of each linked record replayed; not bounded in time, as the K-2 cast route's) |
| AC-E04B-3 | The owner confirms who may start Direction past a stop (E04B-R-L1). Kept as built by coordinator decision: the submit's access (the project's owner or an admin) plus the approver allowlist; the reviewer recommended the project's owner on the allowlist, as approve |
| AC-E04B-4 | The A-09 rules tests (static and emulator) name `directions/{d}/step3/gate` as client-denied, and the live rules pass them (E04B-R-L5) |
| AC-E04B-5 | E04B-R-L6 closed (the stop/warn split rests on a role nobody approves; details in the review's confidential file) by one of the review's options, or explicitly accepted by the owner |
| AC-E04B-6 | E04B-D3 (later screens mark a start past a stop, the stored reason rendered as plain text) and E04B-D1 / AC-R4 built and reviewed. **Built by E-04c** (`work/e04c-package-current`, 2026-12-04): the direction copy `step3Gate` and the two page marks; reviewed READY WITH CONDITIONS, fix pass done; **pending until the fix pass is spot-checked**. E04B-S-L3 (an abandoned automatic start keeps its per-version lock) was to be decided with this item: not changed by E-04c, carried as E04C-Q2 |
| AC-E04C-1 | (E04C-R-L3) The marks rest on read-only documents: the A-09 rules tests (static and emulator) name `projects/{p}/rc3Runs/{r}/directions/{d}` and `…/directions/{d}/storyboards/{s}` as client read-only (no client write of `step3Gate` or `step3Planning`), and the target environment's live rules pass them. The Sandbox rules R1 `7fdbe01e` and candidate r3 allow only `get, list` there (read by the reviewer); no test pins it; production not seen |
| AC-E04C-2 | (E04C-R-L3) **Owner question, open, not accepted:** the override reason, kept by E-04b only in the client-denied gate document, is copied onto the direction document (`step3Gate.override.reason`) so the page can show it, and is readable by every client that can read the project's directions |
| AC-E04B-7 | E04B-R-L8 (a record in a scene only by a paragraph is never asked about by the gate): listed as not checked (`PARAGRAPH_ONLY_MEMBERS`) in the fix pass; building the gate with paragraphs instead is the owner's later choice |
| AC-E04-2 | The owner decides Question B (`rc4_approved_look.LOOK_LANGUAGE` / `model_text` are the one place) |
| AC-E04-3 | The Step 3 records switch's own conditions (A-09 rules live, G-5, SA-4, the project's opt-in) |
| AC-E04-4 | Approver rule condition 4: an approval marked `unverified` is re-confirmed before production use |
| AC-E04-5 | PV-12 paid validation, on QA-S1 only, measuring entry-outfit adherence per person and scene (a reply post-check follows if adherence is below the owner's bar) |
| AC-E04-6 | Request sizes measured on a real QA-S1 episode with the switch on |
| AC-R4 | The "not current" mark (or the storyboard reusing the direction's stored package) decided, so 03 and 05 cannot silently plan from different approved versions. **Decided as option (b) and built by E-04c** (`work/e04c-package-current`, 2026-12-04): the storyboard records `step3Planning.directionPackage`; the page marks a `changed` one and shows one quiet "could not check" line for a failed comparison; reviewed READY WITH CONDITIONS (E04C-R-M1 fixed in the fix pass); **pending until the fix pass is spot-checked**. **Known limit (every reason that shows nothing):** `NOT_PLANNED` (the direction was made before the planning switch was on, or its planning reads were refused: it did not plan from the package, so there is nothing to compare), `NO_PACKAGE` with a closed gate (`OFF`, `NOT_OPTED_IN`, `PERSON_REFUSED`), `TOO_LARGE` and `INPUTS_CHANGED` with every pinned version the same (a too-large package's link or membership change, a beat edit, a text read again, or E04B-S-I2's script drift: recorded in the storyboard's data, not shown), and `current`. Shown as "could not check": `NOT_BUILT`, `READ_FAILED`, `UNREADABLE`, `MISSING`, `OTHER_PACKAGE`, and `NO_PACKAGE` for any other refusal. The owner has not accepted the silent ones (E04C-R-L1) |

## Local commit, push and deploy (risk statement; corrected after the eighth re-review, updated after the ninth; release gate: the owner's Option A of 2026-11-23)

Both M0 switches off does **not** make every M0 change invisible. The S3-005 identity panel (its form, conflict box,
stale note, per-card busy marks, the handling of a save's own record) and the server's identity save (one transaction,
the guard document `rc3IdentityLinks/guard`, the 409 and 422 refusals, the changed stored-data outcomes) are live in any
project where identity assets are on, which includes every project on quality profile `rc3.v2` or later.
**Updated 2026-11-25:** the same holds for the identity save's contention fix (`dde51aeb`): behind no Step 3 switch, live
wherever a build that holds it runs with identity assets on (item 15 of the list of changes visible with the Step 3
switches off).
- A **local commit** changes no running system.
- A **push** of `integration/rc4-redesign` (a shared branch) and any **deploy** built from it make those identity
  changes live wherever such a build runs with identity assets on. That is a separate decision from the local commit.
- At the time of writing (after `c20f7a8f`): the full backend pytest suite has not run since fix pass 3 and is not
  described as passed (only the seven M0 backend test files have run under pytest since: 1,531 of 1,531 on
  2026-11-23, section "How the free checks were run"); under the release gate below it is optional, not a push
  prerequisite. The identity transaction's concurrency has never been checked against a real Firestore or an
  emulator; the in-memory tests do not establish how a real Firestore behaves. The real Step 3 composition (the sheets
  step under the real project loader, with the real identity hook and panels) is tested by the page-wiring tests,
  14 of 14, committed locally in `c20f7a8f` (section "Step 3 page wiring"); the studio shell (`Mithril.tsx`) is not
  rendered, so that is Step 3 composition coverage, not studio-shell coverage. F9-1 (a change made back during a save
  could be silently replaced after a 409 whose read afterwards fails or is overtaken) is fixed **for the first newer
  record** in a targeted pass (section "F9-1 targeted fix"), independently reviewed (PASS WITH CONDITIONS) and
  committed locally.
- **F9-1b** (Medium, a silent loss of a user edit): in `ec15cc76`, while the conflict box over a changed-back form is
  open, a second newer record arriving before the PD chooses replaces the change silently, and the 409 message stays
  on screen saying the changes are kept; live there with **both M0 switches off**, wherever identity assets are on. The
  targeted F9-1b fix keeps the conflict open until the PD chooses, also when a later record has the same values (the
  owner's option A of 2026-11-23; section "F9-1b targeted fix"). It was independently re-reviewed before option A and
  with it (both PASS WITH CONDITIONS) and is committed **locally** on top of `ec15cc76` together with this register. So
  F9-1b no longer blocks a push by itself; it was one push blocker among several, and that local commit lifts none of
  the others.
- **Release gate: Option A** (decided by the owner on 2026-11-23, after a read-only release-gate audit that found no
  repository, CI or release rule requiring the full backend suite). Wherever this register speaks of what a push or a
  deploy needs, it means this list; a local commit lifts none of it.
  - **Required for a normal push:** the repository's CI checks passing (`.github/workflows/ci.yml` runs them on every
    push of a branch other than `main`: full-project lint, the two translation checks, the frontend suite and the two
    backend prompt guards; their local mirror passed on 2026-11-23, section "How the free checks were run"; CI runs on
    the push, and its result on the pushed commits is checked after it: for the M0 commits up to `bf3e0193`, run
    45156797615 succeeded on 2026-11-23; for CP1.1 to CP1.4 and their register updates, pushed up to `aab6890c` on
    2026-11-23, run 45209547153 succeeded); and the owner's explicit push decision.
  - **Not required before a push under Option A:** the full backend pytest suite (462 test files): optional
    additional confidence; it has not run since fix pass 3 and is not described as passed. The seven M0 backend test
    files (1,531 of 1,531) are the unit and in-memory evidence for the backend code M0 changed. Nor is a real
    Firestore or emulator check of the identity transaction required before a push.
  - **Required before a deployment that runs this backend against a real Firestore with identity assets on:** the
    identity transaction checked against a Firestore emulator (or a dedicated project no one else uses; the sandbox
    Firestore is shared): the guard's conflict detection, also when the guard does not exist yet; the failed create
    at commit and the save run again after it; rollback after a failed commit; conflicts raised during reads; the
    installed SDK's own retry loop. Until then real Firestore concurrency is unverified; the in-memory store and the
    SDK source reading do not establish it (section "Open verification gaps").
    **Updated 2026-11-25:** the emulator check ran with the owner's approval and passes since `dde51aeb` (11 passed,
    0 skipped; section "Pushes and O-14 on the emulator"). It is emulator evidence: real Firestore concurrency stays
    unverified, and no part's eligibility or activation status changed.
  - Already met: the page-wiring tests are committed (`c20f7a8f`, 14 of 14); RR12-1 (a test that asserts the ordinary
    conflict text, recommended before a push) is closed by tests 13a–13d, committed locally as `9797597c` (section
    "F9-1b targeted fix", "RR12-1 closed"). The local branch is integrated with `origin`: on 2026-11-23 the remote
    branch was fetched, `96835d5d` ("bump version"; it changes only the `package.json` version line and touches no M0
    file) was the only commit not yet integrated, and it was merged with `--no-ff` (no rebase, no conflict) as merge
    commit `0619fc97` (parents `2f5bda23`, this register's release-gate update, and `96835d5d`). The merge rewrote
    nothing: the five M0 checkpoint commits `f1df6ef1`, `ec15cc76`, `7cebef00`, `9797597c` and `c20f7a8f` keep their
    SHAs. At the last verification, right after the merge, the branch was 7 commits ahead of the fetched
    `origin/integration/rc4-redesign` (`96835d5d`) and 0 behind; this record adds one more local commit, and the remote
    has not been fetched again since.
  - Option A changes no part's eligibility or activation status: nothing is eligible, and both M0 switches stay off.
- On the owner's instruction of 2026-11-23, the reviewed fix pass 9 state (with this register as it then stood) is
  committed **locally** on `integration/rc4-redesign` as `f1df6ef1`, the reviewed F9-1 targeted fix (with this
  register, corrected after its re-review) as a further local commit on top of it (`ec15cc76`), and the reviewed F9-1b
  targeted fix with option A (with this register, corrected after the option-A re-review) as a third local commit on
  top of that (`7cebef00`); RR12-1's tests followed as `9797597c`, the Step 3 page-wiring tests as `c20f7a8f` and the
  release-gate register update as `2f5bda23`. Until then the local branch was also one commit behind `origin`
  (`96835d5d`); on the owner's instruction of 2026-11-23 that commit was fetched and merged in as `0619fc97`, with every
  earlier SHA unchanged, so the branch is no longer behind (7 ahead, 0 behind the fetched reference at the last
  verification). At that point none was pushed. On the owner's explicit push authorization of 2026-11-23 the branch
  was then pushed to `origin` as a fast-forward (`96835d5d..bf3e0193`, no force; CI run 45156797615 succeeded on
  `bf3e0193`), so every commit up to `bf3e0193` is pushed. CP1.1 (`140d3438`, section "CP1.1: the stale-config Draw
  fix") and its register update (`d49773fa`), then CP1.2 (`2c643516`), CP1.3 (`ff0c0a96`), CP1.4 (`0a43e487`) and
  their register update (`aab6890c`) (section "CP1.2–CP1.4: Character Linking feature completion") were committed
  locally on top of it, then pushed on the owner's push instruction of 2026-11-23 as a fast-forward
  (`bf3e0193..aab6890c`, no force, no tags, no PR; `origin` was checked to be still at `bf3e0193` just before; CI run
  45209547153 succeeded on `aab6890c`); the push record `f4bfd371` was pushed after it (`origin` was then at `f4bfd371`).
  The S3-005 final quality pass (`7edd4f25`, section "S3-005 final quality pass") was then committed locally on
  top of `f4bfd371`, on the owner's instruction of 2026-11-24, with its register update `f219eb98`. Both were then
  pushed: the local remote-tracking ref `origin/integration/rc4-redesign` moved from `f4bfd371` to `f219eb98` by a push at 2026-11-24 07:43 +0700 (local reflog), after `f219eb98` was committed (07:09 +0700). This register holds no record of that push decision or of a CI run on `f219eb98`; both are for the owner to confirm (found by the S3-004 a × S3-005 integration audit, 2026-11-24). Wherever identity assets are on it changes what the character cards show and, in the
  cases that section describes, the drawing request, so its push is an owner decision under the release gate above.
  S3-004 a (look detection), developed on `feat/rc4-s3-004a-look-detection` (from `d49773fa`): CP2.4 (`77dfb984`)
  and CP2.1–CP2.3 with the owner's decision R9-1 (`30dae1f6`), committed locally on the owner's instruction, were
  merged into `integration/rc4-redesign` by `45f09a61` with the integration test (section "S3-004 a: look detection").
  It was then pushed: the local remote-tracking ref `origin/integration/rc4-redesign` moved from `f219eb98` to
  `55cc67cf` (the merge and this register's record of it) by a push at 2026-11-24 09:06 +0700, and to `59bcae62` by
  a push at 09:18 +0700 (local reflog). `59bcae62` is a test-only commit after it (`test(rc3): increase prompt guard
  test timeout`, `src/lib/rc3/sheetLook.test.ts` only). Both pushes were on the owner's instructions of 2026-11-24
  (09:06 and 09:16 +0700). CI run 45309961579 on `55cc67cf` failed (Lint and Test: the prompt guard test in
  `sheetLook.test.ts` timed out on Node 22); CI run 45311379659 on `59bcae62` succeeded (both jobs). Recorded by the
  pre-push audit of 2026-11-24.
  S3-007 (sheet image pinning: SW-1 and CP3.1–CP3.4 under the owner's decisions O-7 to O-10), developed on
  `feat/rc4-s3-007-sheet-image-pinning` (from `d49773fa`): committed locally on the owner's instruction of 2026-11-23
  (`a71d4261`), rebased without conflicts onto `2c643516`, `55cc67cf` and `59bcae62` (the patch byte-identical each
  time), and fast-forwarded into `integration/rc4-redesign` on the owner's instruction of 2026-11-24 as `43539ac8`
  (`--ff-only`, no merge commit). This register update is a separate commit after it. Neither is pushed:
  `origin/integration/rc4-redesign` was at `59bcae62` (the local remote-tracking ref, not fetched again). With both
  switches off it changes what the config reply and the environment record carry (switches-off item 11); its push is
  an owner decision under the release gate above (section "S3-007: what it compares").
  The S3-004 b checkpoint was recorded here by `43b11e45` (register only). Its code, `c0f63388`, was merged into this
  branch on the owner's instruction of 2026-11-24 as `8db3249c` (`--no-ff`, so `c0f63388` keeps its hash; rehearsed in
  a temporary worktree and fast-forwarded only after its checks passed; see the S3-004 b row); with it the branch is two
  commits ahead of `origin` (`04566c69`), three with that record (`74249377`), none pushed. P1,
  `43ccf320` (`perf(rc3): chunk look detection regexes for Node 22`; `sheetLook.ts` and its test only), was committed
  on the owner's instruction of 2026-11-24: Node 22's V8 compiles a regexp source over about 20 KB to unoptimized
  code, so each look category is now compiled as several regexps under 16,000 characters, cut between whole entries.
  The patterns, `patternSources` and every answer are unchanged (0 differences over 678,521 inputs on Node 22 and
  24); the prompt guard test went from about 6.4 s to about 0.9 s on Node 22. After a read-only pre-push audit, the
  owner decided on 2026-11-24 to correct this register first and then push `43539ac8` to this correction together.
  That correction is `4ad8081f` (`docs(rc3): correct activation register before pushing integration`). The push
  followed on 2026-11-24 at 10:56 +0700 (local reflog): `59bcae62..4ad8081f`, a normal fast-forward with no force,
  publishing six commits (`43539ac8`, `ac342520`, `bc855534`, `43b11e45`, `43ccf320`, `4ad8081f`). The remote
  `origin/integration/rc4-redesign` and the local branch both reached `4ad8081f` (checked with `git ls-remote`). CI
  run 45322901521 on `4ad8081f` succeeded in both jobs: Lint and Test (all 295 frontend test files passed: 7,164
  tests, 6 expected fail; the previously slow prompt guard test in `sheetLook.test.ts` took about 1.4 s) and Prompt
  guards (backend) (134 tests passed). Still unverified: ruff (not installed locally, run by no CI workflow) and the
  full backend pytest suite (not run; not a CI step). Neither is described as passed. Where this register calls those
  commits "not pushed", that was true when written.
  **After `4ad8081f` (recorded by the M0 activation register review, 2026-11-24).** `04566c69` (this register's
  record of that push and its CI run) was pushed at 2026-11-24 11:57 +0700 (local reflog, "update by push"; `git
  ls-remote` showed `origin/integration/rc4-redesign` at `04566c69` when this was written). CI run 45329895968 on
  `04566c69` succeeded in both jobs (Lint and Test; Prompt guards (backend)). The decision to push `04566c69` is not
  recorded here and was not found in the session records checked: **unverified**. The push of `f219eb98` (above, "for
  the owner to confirm") was made on the owner's instruction of 2026-11-24 ("push integration/rc4-redesign to
  origin"), after checking that `origin` was still at `f4bfd371`; CI run 45299444685 on `f219eb98` succeeded, as did
  run 45211709588 on the push record `f4bfd371`. Since `04566c69` five commits are local only, each committed on the
  owner's instruction of 2026-11-24: S3-004 b's `c0f63388` and its merge `8db3249c`, the register record `74249377`,
  the S3-004 b fix pass `3d27a779` and the M0 close-out tests `14a081be`. When this was written the branch was 5
  commits ahead of `origin` and 0 behind; this register update, once committed, is one more. **CI has not run on any
  of them.** Their push is an owner decision under the release gate above. Integration previews on Vercel are
  blocked for commits by this Git author, who has no access to the Vercel projects (a read-only investigation of
  2026-11-24, `docs/audit/deployment/VERCEL_DEPLOYMENT_BLOCKED_INVESTIGATION_2026-11-24.md`, git-ignored, in the
  S3-004 a worktree); that is an access matter, not a CI result.
  **After `8c887f99`.** The M0 readiness register update `8c887f99` and S3-007's R-M1 and R-M3 `9d73e884` were committed on
  the owner's instructions of 2026-11-24; neither is pushed. The branch is 7 commits ahead of `origin` (`04566c69`) and
  0 behind; this register update, once committed, is one more. CI has not run on any of the seven.
  **The push of 2026-11-24 at 18:22 +0700 (recorded after it, on the owner's instruction).** On the owner's explicit
  push authorization of 2026-11-24, after checking that `git ls-remote` still showed `origin` at
  `04566c6914878436c9a8004aca3ee8e3f9d6a4cd` and that the local branch was at
  `c9ae5dde93701d711457b002538b889b0b1d2789` with a clean working tree, `integration/rc4-redesign` was pushed as a
  normal fast-forward (`04566c69..c9ae5dde`, no force), publishing nine commits: `c0f63388`, `8db3249c`, `74249377`,
  `3d27a779`, `14a081be`, `8c887f99`, `9d73e884`, `29f8a089` and `c9ae5dde`. Afterwards `git ls-remote` showed
  `origin` at `c9ae5dde`, and the local branch was even with it (0 ahead, 0 behind). CI run 45383577012 on `c9ae5dde`
  succeeded in both jobs: Lint and Test (Node 22: lint and both translation checks passed; 299 frontend test files,
  7,451 tests passed, 6 expected fail) and Prompt guards (backend) (Python 3.11: 134 passed). CI does not run ruff or
  the full backend pytest suite; neither is described as passed, and the four known backend baseline failures stay as
  recorded (section "Open verification gaps"). Vercel's checks on `c9ae5dde` for `toonyz-mithril` and
  `mithril-sandbox` both reported "Deployment was blocked": the Git-author access restriction above, separate from CI
  and not a CI result; nothing was deployed. Where this register calls any of these nine commits "not pushed" or says
  CI has not run on them, that was true when written. This record, once committed, is one local commit ahead of
  `origin`.
  **S3-006 (2026-11-24).** On the owner's approval of 2026-11-24 ("strictly limited to RC3 projects"), S3-006 (C-42
  and R-13, Step 1) was developed on `feat/rc4-s3-006-step1-fixes` from `682d8bb2` (then even with `origin`),
  committed on the owner's instruction as `a0e47cf0` (`fix(rc3): S3-006 protagonist check and glossary save order for
  RC3 projects`) and fast-forwarded into this branch on the owner's instruction (`--ff-only`, no merge commit). This
  register update is a separate commit after it. Neither is pushed, and CI has not run on either. S3-006 is behind no
  switch: a push and a deployment of this backend make it live in every RC3 project (switches-off item 13); its push
  is an owner decision under the release gate above. After its independent review of 2026-11-24, the review fix pass
  `50f8cb55` and this register's update of it were committed on the owner's instruction; none of the four S3-006 commits
  is pushed.
  **The push of 2026-11-24 at 19:39 +0700 (recorded after it, on the owner's instruction).** On the owner's explicit
  push instruction of 2026-11-24, after checking that `git ls-remote` still showed `origin` at
  `682d8bb204d15c2b96769917941cea22b934d97b` and that the local branch was at
  `57153277f44b6fb3cd56d2cc73389145860825da` with a clean working tree, `integration/rc4-redesign` was pushed as a
  normal fast-forward (`682d8bb2..57153277`, no force), publishing the four S3-006 commits `a0e47cf0`, `7c9d64e4`,
  `50f8cb55` and `57153277`. Afterwards `git ls-remote` showed `origin` at `57153277`, and the local branch was even
  with it (0 ahead, 0 behind). CI run 45395683927 on `57153277` succeeded in both jobs: Lint and Test (Node 22: lint
  and both translation checks passed; 299 frontend test files, 7,451 tests passed, 6 expected fail) and Prompt guards
  (backend) (Python 3.11: 134 passed). CI runs neither ruff, the full backend pytest suite nor S3-006's own tests
  (`test_id_converter_s3_006.py`); none of them is described as passed by CI. Vercel's checks on `57153277` for
  `toonyz-mithril` and `mithril-sandbox` both reported "Deployment was blocked" (the Git-author access restriction
  above, not a CI result); nothing was deployed, so S3-006 is not live anywhere. Where this register calls these four
  commits "not pushed" or says CI has not run on them, that was true when written. This record, once committed, is
  one local commit ahead of `origin`.
  Nothing is deployed or switched on.

## M0 register

Status as of 2026-11-24, after M0, its first review and fix pass, nine independent re-reviews (AI reviewer agents, not
human reviewers: the first four FAIL; the fifth to ninth PASS WITH CONDITIONS for a local commit with both switches
off) and fix passes 2 to 9. Code on `integration/rc4-redesign`, committed on the owner's instruction and pushed: M0 up
to `bf3e0193`, then CP1.1 to CP1.4 with their register updates up to `aab6890c` (both on 2026-11-23). **No
switch is on anywhere, and no part is eligible for activation.** (Corrected 2026-11-25: this said "nothing is deployed
or switched on anywhere". Since 2026-11-24 the sandbox frontend holds part of M0: section "M0 close-out pass".) Paid validation (PV-1 and every
other paid run) remains deferred and unauthorized. The seventh re-review (of fix pass 7) found N1–N8; fix pass 8 fixed
N1, N2 and N6, which the eighth re-review confirmed. The eighth re-review found F8-1, F8-2, F8-3 and a missing
crop-action test; fix pass 9 addressed those four. The ninth (final) re-review (of fix pass 9) confirmed F8-1 (for
network, 500 and 422 failures and a 409 whose read afterwards succeeds with a newer record), F8-2 and the crop-action coverage; found F8-3
improved but not fully closed; and found **F9-1**, a narrow regression that fix pass 9 introduced (section "Ninth
re-review findings"). The reviewed fix pass 9 state is committed as `f1df6ef1` (pushed 2026-11-23). F9-1 is fixed
**for the first newer record** in a targeted pass on top of it (section "F9-1 targeted fix"), independently reviewed
(F9-1 re-review: PASS WITH CONDITIONS) and committed as `ec15cc76` (pushed 2026-11-23). **F9-1b** (Medium; verified on
`f1df6ef1` and `ec15cc76`) is fixed in a further targeted pass on top of `ec15cc76` (section "F9-1b targeted fix"):
re-reviewed (PASS WITH CONDITIONS), then changed for the owner's option A of 2026-11-23 (an open conflict stays also
when a later record has the same values), re-reviewed again with option A (PASS WITH CONDITIONS; the test gaps RR12-1
to RR12-3 and F-1 stayed open) and committed on top of `ec15cc76` (pushed 2026-11-23); RR12-1 closed afterwards by
tests committed locally on top of `7cebef00` (RR12-2, RR12-3 and F-1 open); the Step 3 page-wiring tests followed as
`c20f7a8f`, the release-gate register update as `2f5bda23`, and the remote commit `96835d5d` was merged in as
`0619fc97` (all pushed on 2026-11-23, up to `bf3e0193`). CP1.1 (`140d3438`) then fixed the stale-config Draw (section
"CP1.1: the stale-config Draw fix"). CP1.2 to CP1.4 then completed S3-005 Character
Linking within the M0 scope: the card shows what a linked Draw adds, the card and Draw use one identity list, a
reference that is not used is said on the card, and a page-level test runs the real sheets hook under the real page;
committed as `2c643516`, `ff0c0a96` and `0a43e487` (section "CP1.2–CP1.4: Character Linking feature completion").
CP1.1 to CP1.4 and their register updates were pushed on 2026-11-23, up to `aab6890c` (the push record `f4bfd371`
after it). That completes the CP1 workstream. The S3-005 final quality pass followed on 2026-11-24 as `7edd4f25`:
the deferred CP1.3 UX follow-ups, accessibility and copy; committed locally, then pushed with its register update
`f219eb98` on 2026-11-24 (section "Local commit, push and deploy": the push decision and its CI run are not recorded
here). Neither makes S3-005 eligible for activation (the other blockers in its row remain). A local commit and a push are separate decisions
(section "Local commit, push and deploy", which also records the owner's release gate, Option A).

S3-004 a (look detection) was developed on its own branch, `feat/rc4-s3-004a-look-detection`, from `d49773fa`:
- **CP2.4** (ordering tests) is committed locally as `77dfb984`.
- **CP2.1–CP2.3** (owner decision O-5, its fix pass and corrections 2 to 5, the inline middle dot and owner decision
  R9-1, all owner-approved) are committed locally as `30dae1f6`, after eleven independent AI reviews.
- Both were merged into `integration/rc4-redesign` by `45f09a61`, together with the integration test
  `useRc3Sheets.integrationScan.test.ts`, after a disposable no-commit rehearsal of the same merge (2026-11-24)
  merged without conflicts and passed the checks listed in section "S3-004 a: look detection".

S3-007 (sheet image pinning) was developed on its own branch, `feat/rc4-s3-007-sheet-image-pinning`, from
`d49773fa`, under the owner's decisions O-7 to O-10 of 2026-11-23:
- **SW-1 and CP3.1–CP3.4** are one commit, rebased three times without conflicts and fast-forwarded into
  `integration/rc4-redesign` as `43539ac8` on 2026-11-24; pushed with `4ad8081f` on 2026-11-24 (CI run 45322901521
  succeeded).
- **Independently reviewed on 2026-11-24** (two AI reviewer agents, not human reviewers, on the pushed `04566c69`):
  READY FOR ACTIVATION REVIEW, no Critical or High finding; its three Mediums (R-M1 to R-M3) are conditions of
  activation. R-M1 and R-M3 are since fixed in `9d73e884` (the owner's decisions of 2026-11-24; reviewed again with no
  blocking finding; pushed with `c9ae5dde` on 2026-11-24, CI run 45383577012 succeeded); R-M2 stays open. Its free checks are in section "S3-007: what it compares".

S3-004 b (the prompt guard): `c0f63388`, merged as `8db3249c`; the integrated independent review of 2026-11-24 found
it NOT READY (B1, B2, OD-1); the fix pass `3d27a779` and the switch-isolation tests `14a081be` followed on the owner's
instructions. They stayed local, without CI, until all were pushed with `c9ae5dde` on 2026-11-24; CI run 45383577012 succeeded on it. Section "M0 activation readiness" below keeps the
five statuses apart for every part. **No part is approved for activation.** (2026-11-25: authorized for sandbox only,
production unchanged: section "Owner decision of 2026-11-25: the three Step 3 switches in sandbox".)

S3-006 (Step 1: the protagonist check and the glossary's save order) was approved by the owner on 2026-11-24 for RC3
projects only, and developed on `feat/rc4-s3-006-step1-fixes` from `682d8bb2`: one commit, `a0e47cf0`,
fast-forwarded into `integration/rc4-redesign` on 2026-11-24; independently reviewed on 2026-11-24 (APPROVE WITH
NON-BLOCKING FINDINGS) and followed by the review fix pass `50f8cb55`; pushed with `57153277` on 2026-11-24 at 19:39 +0700 (CI run 45395683927 succeeded); not deployed; behind no switch (section "S3-006: Step 1
protagonist check and glossary save order").

The columns keep apart: implemented; free validation (what actually ran, and what did not); independently reviewed
(which pass, with what result); known defects and activation blockers; owner decisions; paid validation; eligibility.

| Part | Implemented | Free validation (ran / not run) | Independently reviewed | Known defects and activation blockers | Awaiting user decision | Awaiting paid validation | Eligible for activation | Production release |
|---|---|---|---|---|---|---|---|---|
| S3-001 Step 3 switches and this register | Yes: three switches, all off by default and in no quality profile (`rc3_step3_foundation_enabled`; `rc3_step3_sheet_pin_enforcement_enabled`, SW-1 in `43539ac8`; `rc3_step3_sheet_prompt_guard_enabled`), and this register | Ran: frontend config checks. Backend switch tests (`test_rc3_step3_switches.py`, incl. the guard-switch AND): 13 of 13 under pytest on 2026-11-23 (the seven M0 files only; section "How the free checks were run"). The guard's key on the page: a hook test and a real-page test (G11) since `14a081be` (2026-11-24): with the foundation switch on and the guard key off or missing, nothing of the guard is offered; a hook that reads the guard from `step3Foundation` fails exactly these two tests over the Step 3 and `lib/rc3` test folders (5,013 other tests pass). The switch tests ran again within the backend Step 3 set on 2026-11-24 (3,154 passed, 6 xfailed) | Yes, fourth and fifth re-reviews: both default off, in no profile, set by no env/CI/deploy file, no other path turns them on. SW-1's switch: checked by the S3-007 independent review (2026-11-24: foundation AND enforcement on the server, in the config reply and on the page). `14a081be` (tests only): not independently reviewed | **Closed by `14a081be`** (pushed with `c9ae5dde` on 2026-11-24; CI run 45383577012 succeeded): the gap where no frontend test failed if the page read the guard from the foundation switch. A narrower variant survives and is equivalent: the hook's internal guard reference alone reading the foundation switch, which nothing reads unless the guard key is on, and the server sends that key as foundation AND guard (`rc3_approvals.py:328`) | — | — | Nothing to activate | Not released; not in this plan |
| S3-008 Regression test over the recorded runs | Yes | Ran (frontend, every pass): `step3Regression.test.ts` checks **202 sheet-request texts** byte-identical with the switches off: 84 character, 84 character with identity assets on, 24 background, 10 item (126 distinct texts). The golden file's 334 entries are those 202, plus 122 Prop Designer entries (21 of them `isIdentity` booleans, not prompts), 8 row lists and 2 anchor entries. The 50 backend goldens come from builders M0 did not change (a tripwire, not evidence about M0); last run under pytest on 2026-11-23 (`test_rc3_step3_regression.py`, 3 of 3; the goldens not rewritten, `RC3_STEP3_WRITE_GOLDEN` unset). The generator script was a throwaway and is gone. On 2026-11-24 (the S3-004 b fix pass and the M0 close-out): `step3Regression.test.ts` 187 of 187 (the file also carries the guard-on checks added with S3-004 b); `golden_frontend.json`, `golden_backend.json` and `recorded_2026-11-20.json` byte-identical to HEAD (SHA-256) | Yes. Fourth re-review: rebuilt all 210 sheet-prompt and row entries from the pre-M0 code, 210 of 210 matched, and the 8 prompts recorded from production character for character. Fifth re-review: a transcription of the pre-M0 `defaultPrompt` passes all three S3-008 tests | Covers request TEXT only, identity-assets-on prompts included. Not covered by S3-008 itself: the sheets hook's config wiring (a hook that hard-codes identity assets off, or reads the guard from the foundation switch, still passes S3-008; other tests catch both, since CP1.1 and CP1.4 and since `14a081be`), the Draw request body (references, variant anchor), S3-007, the config response, the environment record, the identity panel | — | — | Nothing to activate (a test) | — |
| S3-007 Pinned image in the "sheets changed" check | Yes: **`43539ac8`** (SW-1, CP3.1–CP3.4; fast-forwarded into this branch on 2026-11-24; pushed with `4ad8081f` on 2026-11-24 at 10:56 +0700), backend and page. The picture counts only with its own switch and the foundation switch both on, and only for a direction marked `sheetPinImage: true` (made while both were on): forward only, O-8. Addresses compared per O-7, backgrounds per O-9. The foundation switch alone gives a shadow log only (section "S3-007: what it compares"). **R-M1 and R-M3, `9d73e884`** (`fix(rc3): validate direction sheets and explain unavailable directions`, committed on the owner's instruction of 2026-11-24; pushed with `c9ae5dde` on 2026-11-24): every direction approval runs `changed_sheets`, whatever the switches; changed sheets refuse it with 409 `sheets_changed` and their asset ids, sheets (or the direction) that cannot be read with 503 `sheets_unreadable`, both after the direction's own checks, and no approval is written; a direction with no stored snapshot is approved as before, with no read. The page says both refusals in KO and EN with the story's names, never ids; a failed config read is tried again at most twice (after 2 s and 8 s), with no other trigger. The Storyboard, Video and Final Cut direction pickers say which approved directions they leave out and why (the script changed, or which sheets changed), which direction is shown instead of a dropped pick, and, with none left, replace "Approve a direction first"; re-making a direction is said to be a new paid call. Final Cut's direction options now carry the Direction step's numbers (owner decision of 2026-11-24). Options, selection and generation are unchanged | Ran (2026-11-23/24): S3-007's 7 backend files 776 of 776 under pytest and its 3 page files 402 of 402 (also on the merged tree in the main checkout); the full frontend suite on `43539ac8` (295 files, 7,158 passed with 6 expected fails; against `55cc67cf` the only differences are in S3-007's three test files); TypeScript, ESLint and both translation checks clean; goldens and prompt guards 137; 19 of 19 mutants killed (before the commit). The full backend suite in one process has no failure beyond this virtualenv's pre-existing event-loop failures (compared by test id with `55cc67cf`; not a pass). CI on the pushes: run 45322901521 on `4ad8081f` and run 45329895968 on `04566c69` succeeded (both jobs). The independent review re-ran S3-007's 3 page files (402) and its backend files one file per process on `04566c69`; a per-file backend sweep of `04566c69` against `2b390aba` found no new failure (a comparison, not a full-suite pass). **Not run:** ruff, a browser, real Firestore or an emulator. **R-M1 and R-M3 (`9d73e884`; 2026-11-24, sandboxed, no network):** full frontend suite 299 files, 7,451 passed + 6 expected fail (run before a whitespace-only change to three test files); focused frontend tests 1,334 passed; the approval proxy 13; S3-008 187, the golden files byte-identical; the backend approval-related files, one process per file, 1,042 passed + 1 skipped by design; a per-file sweep of the 236 RC3 and prompt-guard backend files: 232 pass, and in each of the other 4 one test fails identically on an untouched copy of `8c887f99` (baseline failures, not regressions: `test_rc3_gate::test_every_rc3_route_is_gated`, `test_rc3_neighbour_redraw::test_ffmpeg_reads_the_clips_last_frame_for_real` (no ffmpeg in the sandbox), `test_rc3_shot_budget::test_rc3_clips_ask_for_the_plan_length_exactly` and `test_rc3_voice_language::test_v3_and_v2_lines_carry_their_options_into_request_and_cache`), so the full backend suite has not passed as a whole; TypeScript, ESLint on the changed files, both translation checks, the snapshot check and `next lint` (0 errors) pass; 14 targeted mutants of the review fixes caught. **Not run on `9d73e884` when it was committed:** ruff, CI (not pushed then), real Firestore or an emulator, a browser. Since then: CI run 45383577012 on `c9ae5dde`, which carries it, succeeded on 2026-11-24 (Lint and Test: 299 files, 7,451 passed + 6 expected fail; Prompt guards (backend): 134 passed); the offline browser check is recorded in this row; ruff, real Firestore and an emulator still not run | **Yes, 2026-11-24:** two AI reviewer agents (not human reviewers), each in a fresh context (the backend; the page and page-to-server parity), on the pushed `04566c69`; every finding reproduced by the review's author. Verdict **READY FOR ACTIVATION REVIEW**: no Critical or High; Mediums R-M1 to R-M3; Lows R-L1 to R-L5; Info R-I1 to R-I3. Mutants: backend 30 of 32 killed (M31 equivalent; M11 differs only on R-L2 inputs), page 20 of 27 (6 survivors are R-L5, 1 equivalent); parity fuzz: 0 differences on realistic data. The verdict authorizes nothing. Report: `docs/audit/s3-007/S3_007_INDEPENDENT_REVIEW_2026-11-24.md` (git-ignored, in the S3-004 a worktree). (Before SW-1 and CP3.1–CP3.4, the fourth M0 re-review confirmed the earlier check short-circuits with the switch off). **R-M1 and R-M3 (`9d73e884`), reviewed 2026-11-24 by AI reviewer agents (not human reviewers):** the backend and proxy review found no blocking finding (five Lows, fixed); the page review found one High (Final Cut's position numbers contradicted the notice), fixed by the owner's decision to use the Direction step's numbers, and Lows, fixed; a focused re-review of the fixes found no blocking finding. Open, non-blocking: N1 (a test-only reset does not cancel a read in flight), N2 (the page's own fallback list of changed sheets is untested), N3 (no test asserts the logged traceback). The reviews were returned in the session; their working files were kept in a temporary scratch folder only | Accepted limit (O-9; CP0 S7-F3): a picture redrawn at the same address with the same stamp stays invisible (BgSheet angles, also a BgSheet save that only adds `?t=`). **Activation conditions (the independent review's Mediums):** **R-M1, fixed by `9d73e884`** (the owner's decision of 2026-11-24): it was that the page cached one failed config read for the page load and treated it as enforcement off, and that server-side approval ran no sheet check (S7-F5), so a changed direction could be approved and every later step then refused it; the server now checks on every approval and fails closed, and a failed config read is tried again twice. Remaining limit: a sheet changed between the approval's check and its commit is caught by every later step, not by the approval. **R-M2, open:** page builds older than `43539ac8` treat the foundation switch alone as enforcement, so the foundation switch must not be turned on while such a build is deployed or open in a browser tab. **R-M3, fixed by `9d73e884`** (the owner's decision of 2026-11-24): a refused direction dropped out of the Storyboard, Video and Final Cut pickers with no explanation (S7-F6); the pickers now explain it in KO and EN, rendered by page tests only. A browser check of a refused direction and of the picker notices: done offline on 2026-11-24 (headless Chromium; the real Storyboard, Video, Final Cut and Direction steps, the real pickers, notices and approval call, with stubbed data; KO and EN at 1280 and 375 px): 36 runs, every check passed; no model or Firestore requests were made, and all test responses were stubbed locally (`docs/audit/m0-remaining-blockers/M0_REMAINING_BLOCKERS_2026-11-24.md`, git-ignored); not in the real studio or a deployed build, which stays open. Also open: R-L1 to R-L3 (trailing spaces, BOM-only addresses, `?…?t=`; a read-only count of real addresses needs approval; reproduced at `29f8a089` with the pure functions, and with enforcement on, since `9d73e884`, they would also refuse an approval: owner decision); deployment. CI passed on the push of `43539ac8` (corrected 2026-11-24: no longer a blocker for that commit) and on the push of `c9ae5dde`, which carries `9d73e884` (run 45383577012, 2026-11-24: no longer a blocker for R-M1 and R-M3) | **No longer: O-7 to O-10 decided 2026-11-23** (S3-007-D1 to D4 settled; section "S3-007: what it compares"). Switching either switch on is a separate owner decision. R-M1 and R-M3: decided by the owner on 2026-11-24 and implemented in `9d73e884`. R-M2 is an activation-sequencing condition for the owner at activation (section "Deferred decisions") | — (no model request changes; a refused direction is recovered by a paid Direction re-run) | **No.** Eligible for activation **review** since the independent review of 2026-11-24; R-M1 and R-M3 fixed (`9d73e884`; CI passed on the push of `c9ae5dde`); R-M2 and deployment unsettled; not approved | Not released; not in this plan |
| S3-004 a "No look stated" mark | Yes, behind the foundation switch. **CP2.1–CP2.3 (owner decision O-5 and the approved corrections, with R9-1): committed on `feat/rc4-s3-004a-look-detection` as `30dae1f6` (on top of CP2.4, `77dfb984`) and merged into this branch by `45f09a61`** (section "S3-004 a: look detection") | Before CP2.1: 187 answers from meaning, all right; held-out 31 of 45; a reviewer's own probes 70 of 97. **`30dae1f6`:** named cases 409 of 409; held-out 36 of 45 (baseline 31); CP0 held-out 25 of 27 (baseline 21; strictly new 24 of 26, baseline 20); CP2.1 held-out 27 of 32 (**accepted by the owner**); typical 59 of 60; adversarial dataset 131 of 131 asserted items; page = backend on 428 patterns, 717 snapshot texts and 46,533 generated cases; the guard's output unchanged against `77dfb984` on 116 cases, 90,090 combinations and 346,332 shaped inputs; 556 of 556 mutants killed by a correctness test | M0: fourth and fifth re-reviews (nothing ranks or pre-selects a base). **CP2.1–CP2.3: AI reviewer agents R1–R11 (2026-11-23/24); the last, R11, found no blocker** | Bounded word lists (O-5), not a morphological analyser. Accepted misses: 흉터투성이, 금발에다. Left out by the owner in R9-1: 했었다; after a vowel 라, 라서, 라는. Known: endings no one proposed (흑발입니다, 날씬해요, 대머리여서), 안대 read as a verb with the new forms (손 안대면), homographs and non-assertive uses (구두나 서면으로, 금발이면 좋겠다), unlisted beauty words (예쁜, 아름다운, 미모) and 눈동자색 (section "Known limits"). It decides which clauses the guard protects when the guard is on (the guard's output was unchanged against `77dfb984` when `30dae1f6` was merged). Since the S3-004 b fix pass (`3d27a779`, B2) the guard also asks `lookOf` whether an English adjective run ends in a look phrase, so a change to the look lists can change the guard's suggestions: the guard fixture is checked again with each list change. The fix pass changed neither the lists nor the classifier. No browser check of the mark is recorded here (it is asserted on the real page in tests, e.g. G11 in `14a081be`). The ordering test gap is **closed by CP2.4** | O-5: **decided 2026-11-23 (accepted)**; CP2.1 held-out 27 of 32: **accepted 2026-11-23**; the fix pass and corrections 2 to 5, the inline middle dot and R9-1: **decided and applied** (2026-11-23/24). Open: R11's options (more endings, a 안대 guard, 눈동자색) | — (no model call) | **No.** (Corrected 2026-11-24: SW-1 is done, `43539ac8`, and O-7 to O-10 are decided.) The foundation switch alone now turns on this mark, S3-005's "versions of one person" block (with identity assets on) and S3-007's shadow log, with no refusal. S3-004 a has no open Critical or High finding and needs no paid evidence: **eligible for activation review only as part of a review of the foundation switch as a whole**, which must also settle S3-005's versions block (CP1.4 and the final quality pass not independently reviewed), S3-007's shadow log, R-M2 (no build older than `43539ac8` deployed or open) and deployment. Not approved | Not released; not in this plan |
| S3-004 b Personality and scene clauses: suggested for the PD to leave out of the character description (O-11) | Yes, behind its own switch, which stays **off**. CP4.1–CP4.3 committed as `c0f63388` (`feat(rc3): add producer-approved prompt guard suggestions`, parent `43539ac8`, branch `feat/rc4-s3-004b-prompt-guard`) and merged into this branch on the owner's instruction of 2026-11-24 as `8db3249c` (`--no-ff`; pushed with `c9ae5dde` on 2026-11-24): the guard only suggests; the request is byte-identical until the PD accepts (an accepted removal is saved as the PD's own description); Keep is stored as `rc3LookSuggestionKept`; a hidden-face rule is suggested only once the face-hidden constraint is saved, and the identity panel suggests that box when the story says the face is hidden (O-12). **Fix pass `3d27a779`** (`fix(rc3): S3-004b B1, B2 and OD-1 in the prompt guard suggestions`; committed on the owner's instruction of 2026-11-24 after the integrated review; pushed with `c9ae5dde` on 2026-11-24): **B1**, Accept waits (bounded at 8 rounds, no sleeps) for every description save still running, then writes nothing over a newer, unsaved or failed edit, after a project switch or after the page left the step; a failed save of the description box hides the suggestion until the PD's own text is saved; the description box is locked while Accept runs; Draw and restore wait for a running Accept. **B2**, an English personality word that opens a comma run ending in a look phrase stays; `lookOf` decides first, the guard's existing body nouns only as a fallback; no new vocabulary. **OD-1** (the owner's decision of 2026-11-24, option b), a scene setting after a kept clause on the same line is never suggested. The hidden-face rule that touches a face look is covered by tests. **Switch isolation, `14a081be`** (`test(rc3): cover S3-004b guard switch isolation`, tests only, 2026-11-24, pushed with `c9ae5dde`): the foundation switch alone never turns the guard on, in the hook and on the real page | Ran (free, sandboxed): the 24 CP0 section 7 cases (19 failed on `43539ac8`; all pass) and one section 3D case (corrected 2026-11-24 from "25"); guard fixture 157 cases (5 changed for O-12, 41 added, written before running); invariants over 4,000 held-out descriptions × 2; the 334 golden entries (202 sheet-request texts) unchanged, with the draw request under the guard checked by the hook and real-page tests (corrected 2026-11-24: the golden test itself does not exercise the guard); hook, page and real-page tests; full frontend suite 296 files / 7,292 + 6 expected fail; 29 targeted mutants, 28 caught; offline browser check KO/EN, desktop and 375 px. On the merge `8db3249c` (with P1 `43ccf320`, which also changes `sheetLook.ts`; checked in a temporary worktree before this branch was fast-forwarded to it): tsc 0, ESLint 0 on the 17 changed TS files, both translation checks, `next lint` 0 errors (252 earlier warnings, none in a changed file), full frontend suite 296 files / 7,298 + 6 expected fail, the 24 CP0 section 7 cases and the section 3D case, the backend look and switch tests 2,987 + 6 expected fail, the 29 mutants again (28 caught, the same survivor). Not run: real Firestore, paid image validation, CI on the merge (not pushed then; CI passed later on the push of `c9ae5dde`, run 45383577012). **Fix pass and close-out (2026-11-24, sandboxed, no network):** guard fixture 183 cases (157 before; 5 expectations changed for OD-1 and A1, each with its reason); full frontend suite 296 files, 7,404 passed + 6 expected fail (with `14a081be`); backend Step 3, identity and prompt guards 3,154 passed + 6 xfailed; snapshot up to date; tsc, ESLint, both translation checks and `next lint` with 0 errors; 33 targeted mutants for B1, B2, OD-1 and the hidden face, each caught by a behavioural test; the wrong-switch hook caught by the two new tests only; an offline browser check (headless Chromium, the real Step 3 page with stubbed data, every request but the page's own blocked: none attempted) in KO and EN at 1280 and 375 px: each card shows what the guard computes, the Draw request is identical before Accept, after Keep and with the guard off, the box is locked during Accept, and a failed typed save keeps the text and withdraws the suggestion. **CI:** not run on `c0f63388`, `8db3249c`, `74249377`, `3d27a779` and `14a081be` while they were local; run 45383577012 on `c9ae5dde`, which carries all five, succeeded after the push of 2026-11-24 (Lint and Test: 299 files, 7,451 passed + 6 expected fail; Prompt guards (backend): 134 passed). **Not run:** ruff; the full backend suite; real Firestore or an emulator; PV-1. Reports: `docs/audit/s3-004b/` (git-ignored, main checkout) | **Yes, 2026-11-24 (AI reviewer agents, not human reviewers).** The integrated review of `74249377`: **NOT READY — BLOCKING FINDINGS** (B1 Major: Accept could overwrite an edit still saving; B2 High class: H2 only partly fixed; OD-1: an owner decision; the touching-rule mutant shown reachable). The fix pass: review D found three ways Accept could lose text (D1 to D3), fixed; review E confirmed them fixed and found E-2, E-3, E-5 and two test gaps, all fixed; the final focused check found no blocker or major issue. `14a081be` (tests only): not independently reviewed | **`c0f63388`** (merged as `8db3249c`) fixed H1 for settings before what they govern, H2 for a single adjective before a look phrase, M1 for the listed leaning words, M2 (O-12), L1 for double quotes, and L2 to L4 (corrected 2026-11-24 from "both Highs", after the integrated review). **`3d27a779`** fixed the integrated review's B1 and B2 and applied OD-1. The touching rule is reachable (계란형 + line break + a confirmed hidden-face rule) and tested since `3d27a779`; the earlier note that it cannot trigger was wrong. CI, an activation blocker here until 2026-11-24, passed on the push of `c9ae5dde` (run 45383577012). **Open, activation blockers:** `rc3LookSuggestionKept`'s compatibility with the Firestore security rules is unverified (the rules are not in this repository; Keep is written from the page with a merge `setDoc` on the same prop document as the description, so a refusal is unlikely but unchecked); deployment. **Open, non-blocking** (the fix report's section 12): English nouns no list knows (expression, grin, posture) and the other B2 limits; dangling fragments (M1 class) and single or curly quotes (L1 class); the preview strikes the first occurrence of a repeated phrase; `statesHiddenFace` over-matches; Keep pressed before the face-hidden box is saved suppresses the later hidden-face suggestion; literal NBSP and ideographic spaces in four regexes; the "334 goldens with the guard on" test is vacuous; a write that never settles keeps the box locked (E-7); the 8-round bail-out says nothing (P4); N1 (a revert typed while a save fails hides the suggestion until the box is left again); A3 (face-hidden unticked during an Accept wait); an error line that stays after a successful retry (pre-existing; seen in the browser check) | O-11, O-12 and O-13 decided (CP0 section 9) and reconfirmed by the owner on 2026-11-24 ("Ya, tetap"); **OD-1 decided 2026-11-24: option b**. Two choices of the fix pass were flagged in its report and approved with it for commit, not as separate decisions: B2's fallback to the guard's body nouns, and OD-1 protecting a setting after any kept clause (not only after one `lookOf` reads as a look). No behaviour decision open | **PV-1** not authorized: the effect of an accepted removal on the picture is unverified (suggest mode needs no PV-1 to ship as information only; automatic removal stays off) | **No: stays OFF.** Not yet eligible for activation review: the Firestore rules check comes first (CI, also listed here until 2026-11-24, passed on the push of `c9ae5dde`, run 45383577012). Not approved | Not released; not in this plan |
| S3-005 Versions of one person; variant links (the identity panel and its save run whenever identity assets are on, with both M0 switches off; only the "versions of one person" block needs the foundation switch too) | Yes. Fix pass 5: the save is checked and written in one transaction; a form version check; the form kept apart from what is saved. Fix pass 6: the identity list is kept through re-reads and the form never syncs while no list is read. Fix pass 7: the stored record from the save's reply is shown at once; the stale note with "Read again"; actions finish through the current loader and a lifetime check; no form carried into another project. Fix pass 8: edits made during the card's own save are kept field by field (N1); one busy mark per card, held by the request that set it (N2, N6). Fix pass 9: a settled save's mark is retired in the first render after it settles (F8-1; see F9-1 for the case this gets wrong); the mark is recorded only for a save the hook accepted (F8-2). F9-1 targeted fix: a save refused with 409 keeps its mark until a record newer than its base has been judged with it. F9-1b targeted fix (with the owner's option A): a per-card `held` mark, set when the sync keeps the PD's form against a record newer than its basis (the conflict box shows); while it is set the form never follows a newer record on its own, also when that record has the same values as the form (the box then says so, with the latest `{saved}` summary); cleared by Keep my changes (only the basis moves), Use the saved settings, another project's list, the card's own qualifying stored save, or the panel unmounting. CP1.1–CP1.4 (Character Linking feature completion; pushed 2026-11-23 up to `aab6890c`): Draw reads the current config (CP1.1); one builder for the card and Draw, the card showing the identity reference and the sentence Draw adds (CP1.2); the card and Draw use the same identity list, and a linked reference that is not used, or an upload the four-image limit leaves out, is said on the card (CP1.3); an edit in progress in the prompt box survives the identity list arriving (CP1.4); sections "CP1.1" and "CP1.2–CP1.4". S3-005 final quality pass (`7edd4f25`, committed 2026-11-24, pushed with `f219eb98`; see "Local commit, push and deploy"): Draw waits for an identity read or action still running and goes by the list it confirms, never by one that could not be read again; the card's linking copy, notices and reference tiles reworked (section "S3-005 final quality pass") | Frontend ran (panel, hook, page, proxy tests; the real hook + real panel tests of fix passes 6 to 9 pass now; the tests that show each fix fail on the previous files, but not every new test does (corrected after the eighth re-review: each section's control gives the counts); fix pass 8: 28 new tests; fix pass 9: 32 new tests (17 save-mark, 9 crop-action, 6 test-helper); the F9-1 targeted fix: 17 more, `IdentityPanel.conflict409.test.tsx`; the F9-1b targeted fix with option A: 23 more, `IdentityPanel.sticky.test.tsx` (16 fail on `ec15cc76`, 4 on the panel before option A); see their sections); the Step 3 page-wiring tests: 14 in `Rc3SheetsStep.identity.test.tsx`, the real Step 3 composition (the sheets step under the real project loader, without the studio shell) with the real hook and panels (section "Step 3 page wiring"; independently reviewed, corrected, committed locally in `c20f7a8f`). Backend: until 2026-11-23 the identity tests ran only outside pytest: (1) on host Python with stand-ins (the real save method's source loaded verbatim, the in-memory transactional Firestore of the test suite, a stand-in for pytest's decorators): 8 of 8, and the three race tests fail when the guard write is removed; (2) in the fifth and sixth re-reviews, with the real FastAPI, pydantic and google-cloud-firestore 2.34.1 modules of an existing virtualenv of another checkout (it has no pytest), network denied by `sandbox-exec`: 11 of 11, and 18 of 18 incl. the SDK's own retry loop, data still in the in-memory store; (3) in the seventh re-review, the same way (the test file's in-memory transaction decorator, so not the SDK's retry loop): 24 of 24 (8 link-transaction tests, 3 identity and record-route tests, 13 switch cases), and a guard mutant and a version mutant each fail 3 tests. Fix passes 8 and 9 and the F9-1 and F9-1b targeted passes changed no backend file. On 2026-11-23 `test_rc3_identity.py` (22) and `test_rc3_identity_links.py` (8) passed under pytest, still on the in-memory store (the seven M0 files only; section "How the free checks were run"). **The full backend pytest suite did not run. Real Firestore (or an emulator) did not run** (under the owner's Option A neither is a push prerequisite; the emulator check is required before a deployment against a real Firestore with identity assets on; section "Local commit, push and deploy"). CP1.1–CP1.4: T1–T4; the CP1.2 builder, R-3 and L-1 tests; the CP1.3 card and hook tests; 7 page-level tests with the real sheets hook under the real page (CP1.4); the last focused run 370 of 370, the 202 S3-008 texts byte-identical, the full frontend suite 292 files / 5,242 tests (section "CP1.2–CP1.4"). Final quality pass: focused 417 of 417, the S3-008 goldens 120 of 120, the full frontend suite 292 files / 5,270 tests, 17 of 17 mutants caught on the final code, an offline browser check of the rendered page (section "S3-005 final quality pass"); CI run 45299444685 on its push (`f219eb98`) succeeded | Fix pass 4: FAIL. Fix pass 5: fifth re-review PASS WITH CONDITIONS (concurrency "plausible but not fully verified"). Fix pass 6: sixth re-review PASS WITH CONDITIONS (the draft reset fixed; found a stored save shown as unsaved after a failed read, and an action using its captured loader). Fix pass 7: seventh re-review PASS WITH CONDITIONS (both fixes hold on their main paths; found N1–N8). Fix pass 8: eighth re-review PASS WITH CONDITIONS (N1, N2, N6 confirmed fixed; found F8-1, F8-2, F8-3, the crop-action test gap and register errors). Fix pass 9: ninth (final) re-review PASS WITH CONDITIONS for a local commit (F8-1 for network/500/422 and a 409 whose read afterwards succeeds with a newer record, F8-2 and the crop coverage confirmed; F8-3 improved, not fully closed; found F9-1 and register errors). F9-1 targeted fix: re-review PASS WITH CONDITIONS (fixed for the first newer record; F9-1b confirmed on `f1df6ef1`, not made worse; two Low test gaps; register corrections). F9-1b targeted fix: re-review PASS WITH CONDITIONS before option A (sticky across successive records; found EQ-1, decided by the owner as option A, the T1 test gap and register corrections). Option A: re-review PASS WITH CONDITIONS on 2026-11-23 (four AI reviewer agents, not human reviewers: the equality rule correct, EQ-2 prevented, regressions preserved, every count reproduced; found the test gaps RR12-1 to RR12-3, F-1, F-2 and register corrections). CP1.1: two AI reviewer agents, APPROVE WITH FOLLOW-UP. CP1.2: two AI reviewer agents, APPROVE WITH FOLLOW-UP; the L-1 fix, a targeted review, APPROVE WITH FOLLOW-UP. CP1.3: one AI reviewer agent, REJECT (one blocker), fixed, targeted re-review APPROVE. CP1.4: **not independently reviewed**. The S3-005 final quality pass: **not independently reviewed** | Fixed in fix pass 7, confirmed by the seventh re-review on their main paths: a stored save shown as unsaved when the read after it failed (and the predictable 409 after it); an action finishing through the loader it captured (an earlier project's re-read, a list filled while off); a form carried into another project's list; an earlier list's running/failed marks shown on the next. Fixed in fix pass 8, confirmed by the eighth re-review: N1 (an edit made during the card's own save silently dropped, incl. a change back to the earlier value), N2 (one busy value for all cards), N6 (an earlier save's completion clearing a later save's sent form). Fixed in fix pass 9 and confirmed by the ninth re-review: F8-1 (a failed save's mark held a clean form against a later record: a false conflict, whose Keep could re-save old values over the newer record) for network, 500 and 422 failures and a 409 whose read afterwards succeeds; F8-2 (a press the hook refused replaced the sent save's mark); the crop-action test gap closed. Improved, not fully closed: F8-3 (a flaky test helper; two waits after an in-place project switch keep the old race). **F9-1, introduced by fix pass 9 and found by the ninth re-review** (rated Low by the reviewers; Medium under the owner's rule that a silent loss of an edit is at least Medium): after a 409 whose read afterwards fails or is overtaken by a later read, a change made back during the save was silently replaced by the next newer record; **fixed for the first newer record in the F9-1 targeted pass (17 tests), independently reviewed (PASS WITH CONDITIONS), committed locally**; the 409 message stays on screen while the conflict is unresolved. **F9-1b on the same path** (Medium under the owner's rule; verified on `f1df6ef1` and `ec15cc76`): a second newer record arriving before the PD chooses silently replaced the change while the 409 message still said it was kept; live with both switches off; **fixed in the F9-1b targeted pass (an open conflict stays until the PD chooses, also when a later record has the same values: the owner's option A of 2026-11-23; 23 tests), re-reviewed before option A and with it (both PASS WITH CONDITIONS), committed locally**; no longer a push blocker by itself (a push still needs everything listed in "Local commit, push and deploy"). Test gaps from the option-A re-review (open, not fixed): RR12-1 (Low to Medium, the reviewers split; recommended before a push, not a local-commit blocker): no test asserted the ordinary conflict text, so a panel that always showed the same-values text passed every panel test (**closed by tests 13a–13d in the sticky file, committed locally on top of `7cebef00`**); RR12-2 (Low): the `{saved}` summary in the same-values text is not asserted; RR12-3 (Low; T2 of the F9-1b re-review): no test pins that the card's own qualifying stored save clears an open conflict (two mutants survive). F-1 (Low, pre-existing, separate from option A; open): after a 409, if the first newer record already has the form's values, no box opens; the form follows it and later records normally, while the 409 message still says the changes are kept (N4). Low (F9-1b re-review R2, confirmed by the option-A re-review as D3-1): Use the saved settings during the card's own save in flight can leave a conflict over the accepted record (rare; since F9-1b it stays until the PD chooses). Low, pre-existing (D3-2, the N8c / L2 family): the card's own older save reply briefly puts the list back over a newer record, and a Keep pressed in that window is lost. Low test backlog from the F9-1 re-review: two mutants of the fix survive the repo tests (`newerJudged` never set; the `'stale'` exclusion dropped from the own-save check); Informational: no hook-level test of the `onRefused` contract. Open: N3, N4, N5, N7 (Low), N8a, N8b, N8d (Informational), N8c (Low, reachable: L2) and the other eighth and ninth re-review items, each in their sections. Open, Low (earlier reviews): "Nothing is linked until you save" can show while another card is linked to this one; a refused new choice does not say the old link is still saved; the 409 message outlives the decision and points "below" to a box shown above it (see N4); after an unknown-base refusal the page still offers that base (its card list is not re-read); a generic failure shows raw English text (pre-existing); a held base cannot be re-selected once changed away; a failed first read hides the panel with no message (pre-existing); `listState` stays 'loading' while identity assets are off (no panel then); "Keep my changes" re-sends the whole form, so fields changed elsewhere go back to the form's values (the conflict box shows what is saved now); one error line for all cards: starting an action on one card clears another card's error message (pre-existing; found in fix pass 8, not fixed). Open, uncertain or by design: if a first-save guard collision's rollback also fails, the save could end in a 500 (not verified); retry exhaustion or a conflict during a read is a bare 500, not a "busy" code; (**updated 2026-11-25:** since `dde51aeb` the save runs again after each of these three, and a save that never gets through is 503 `record_busy`; checked on the in-memory store and, for retry exhaustion, on the emulator; not on a real Firestore); `base_version` is optional (a client that omits it skips the stale-form check); a sheet's existence is read outside the transaction; Firestore security rules are not in this repo; the ops copy script `mithril-backend/sandbox/seed_copy.py` and an old API instance during a deploy write records outside the transaction. CP1.3 and its re-review left Low follow-ups (section "CP1.2–CP1.4", "Follow-ups"): four resolved by the S3-005 final quality pass (`7edd4f25`), one still deferred | The stale-config Draw issue (below): **decided** (owner, 2026-11-23: option A, refs) and **fixed by `140d3438`** (CP1.1; pushed 2026-11-23): a saved link now reaches the next Draw also when the config arrives late. Done since in CP1.2–CP1.4 (pushed 2026-11-23): the prompt box shows what a linked draw adds; a link that cannot be used, and a fourth reference left out, are said on the card (section "CP1.2–CP1.4: Character Linking feature completion"). Whether to require `base_version`. (Decided 2026-11-23: an open conflict stays until the PD chooses, also when a later record has the same values, option A; not extended to F-1, which stays open and separate) | — | **No.** Not eligible for activation review: CP1.4 and the final quality pass are not independently reviewed; the Firestore emulator check (O-14, not approved) is required before any deployment against a real Firestore with identity assets on; (**updated 2026-11-25:** O-14 approved, run and passed on the emulator since `dde51aeb`, section "Pushes and O-14 on the emulator"; this alone makes nothing eligible; a real Firestore is not verified); the Firestore security rules are not in this repository. Most of it runs whenever identity assets are on (section "Switches"). Not approved | Not released; not in this plan |
| S3-006 "One protagonist" check; glossary saved after its ID repair | Yes: **`a0e47cf0`** and the review fix pass `50f8cb55` (both on this branch since 2026-11-24; pushed with `57153277` on 2026-11-24 at 19:39 +0700 (CI run 45395683927 succeeded); not deployed), backend only, **RC3 projects only and behind no switch**: it runs in every RC3 project wherever a backend with it runs (switches-off item 13). Pipeline A, and a project whose type cannot be read, run as before | Ran (2026-11-24): `test_id_converter_s3_006.py` 29 of 29; the Step 1 test files and both prompt guards, each in its own process, also in the main checkout after the fast-forward; every backend test file in its own process (460 files, offline) with the same results as an untouched copy of `682d8bb2` apart from the new file; 16 of 16 mutants killed; after the fix pass `50f8cb55`: 35 of 35, 17 of 17 mutants. CI run 45395683927 on `57153277` succeeded (lint, the frontend suite and the prompt guards; it does not run these tests). **Not run:** ruff, the full backend suite in one process, a glossary job against a real Firestore | **Yes**, 2026-11-24: APPROVE WITH NON-BLOCKING FINDINGS (two AI reviewer agents); the fix pass not re-reviewed | By the owner's instruction Pipeline A keeps both defects; glossaries stored before are not rewritten. Open review findings F2 and F3 (Low, owner decisions). Pushed; **not deployed** (Vercel blocked the deployments for this Git author) | **No longer:** approved 2026-11-24 for RC3 projects only; the 1 to 3 rule for `role: "main"` accepted when the owner had it committed (2026-11-24) | None (no model request changes) | No switch to turn on: it goes live with a push and a deployment, both owner decisions | Not released; not in this plan |

## M0 activation readiness (2026-11-24; the M0 activation register review)

The five statuses are kept apart (definitions in "The statuses, kept apart"); a "Yes" in one column says nothing about
the next. **No part is approved for activation: the owner has given no instruction to switch anything on, and this
review changed no switch.** (That was the state of this review, 2026-11-24. On 2026-11-25 the owner authorized the three switches for
sandbox only; the table's column says so.)

| Part | Implementation complete | Independently reviewed | Free validation complete | Eligible for activation review | Approved for activation | What the next step needs |
|---|---|---|---|---|---|---|
| S3-001 switches and this register | Yes: three switches, off by default, in no quality profile | Yes (fourth and fifth M0 re-reviews; SW-1's switch in the S3-007 review). `14a081be` (tests): reviewed 2026-11-25 (AI reviewer agent), APPROVE; S3-001 APPROVE at `076d6164` | Yes; the page's guard key pinned since `14a081be` (CI passed on it: run 45383577012 on `c9ae5dde`) | Not applicable: the switches are how activation happens | Not applicable | — |
| S3-008 regression test | Yes | Yes; again 2026-11-25 at `076d6164`: APPROVE WITH NON-BLOCKING FINDINGS (this record was wrong, not the test) | Yes: 187 of 187 on 2026-11-24. **Corrected 2026-11-25:** the frontend golden and the recorded inputs are unchanged, but `golden_backend.json` is not byte-identical to before M0: the sandbox merge `0721261f` (the PD's prompt edits, owner decision of 2026-11-24) moved 4 of its 50 entries (`system.01`, `system.01.canon`, `system.02`, `system.02.canon`). M0 itself changes no request | Not applicable (a test) | Not applicable | — |
| S3-004 a "No look stated" mark | Yes (merged `45f09a61`, pushed) | Yes: R1 to R11; R11 found no blocker; again 2026-11-25 at `076d6164`: APPROVE WITH NON-BLOCKING FINDINGS (a wording note) | Yes (CI passed on every push since `59bcae62`); ruff not run; no browser check recorded | **Yes, only within a review of the foundation switch as a whole** | **Sandbox only** (owner, 2026-11-25; not activated yet). Production: No | The owner's activation review of the foundation switch: S3-005's versions block, S3-007's shadow log, R-M2, deployment |
| S3-004 b prompt guard | Yes (`c0f63388`, `8db3249c`, `3d27a779`, `14a081be`; pushed with `c9ae5dde` on 2026-11-24) | Yes: the integrated review NOT READY; the fix pass reviewed again, the final focused check found no blocker; `14a081be` not reviewed. 2026-11-25 at `076d6164`: S3-004 b APPROVE WITH NON-BLOCKING FINDINGS, `14a081be` APPROVE | Free checks yes, with an offline browser check; CI passed (run 45383577012 on `c9ae5dde`); the Firestore rules unverified; PV-1 not authorized (not needed to suggest; needed for any automatic removal) | **Not yet** | **Sandbox only** (owner, 2026-11-25; not activated yet). Production: No | The Firestore rules check for `rc3LookSuggestionKept` (the push and its CI are done); then an activation review |
| S3-005 Character Linking | Yes (pushed up to `f219eb98`); **the close-out fixes of 2026-11-25 (R-1, R-2, R-3, R-4, R-6): committed locally as `e2d2f23f`; not pushed, CI not run** (**updated 2026-11-25:** pushed with `f4902347`, CI run 45490034893 succeeded; the identity save's contention fix `dde51aeb` pushed, CI run 45512309416 succeeded) | **Yes, since 2026-11-25:** CP1.4 and the final quality pass (two AI reviewer agents: APPROVE WITH NON-BLOCKING FINDINGS, two Mediums), then the fixes: the first two versions were rejected, a third still had findings, the last is FIX CORRECT WITH NON-BLOCKING FINDINGS and APPROVE WITH NON-BLOCKING FINDINGS: no Critical, High or Medium | Local: yes (section "M0 close-out pass"), with an offline browser check. **CI: not run on the close-out fixes** (`e2d2f23f`, not pushed). No emulator or real Firestore (**updated 2026-11-25:** CI passed on `f4902347` and on `dde51aeb`; O-14: emulator PASS since `dde51aeb`, 11 passed, 0 skipped; no real Firestore) | No | **Sandbox only**, for the "versions of one person" block under the foundation switch (owner, 2026-11-25; not activated yet); the rest of S3-005 has no Step 3 switch. Production: No | A push and CI on the close-out fixes (`e2d2f23f`); O-14 (the emulator; the release gate asked for it before a deployment against a real Firestore with identity assets on: see "M0 close-out pass" for what is already deployed) (**updated 2026-11-25:** both done, O-14 on the emulator only); the security rules; a check in the real studio |
| S3-007 sheet image pinning | Yes (`43539ac8`, pushed with `4ad8081f`; R-M1 and R-M3 in `9d73e884`, pushed with `c9ae5dde` on 2026-11-24) | **Yes: READY FOR ACTIVATION REVIEW** (2026-11-24); R-M1 and R-M3 reviewed again, no blocking finding. 2026-11-25 at `076d6164` (after the sandbox merge): APPROVE WITH NON-BLOCKING FINDINGS, one Medium (F1, the page ignored linked sheets), fixed the same day (committed locally as `e2d2f23f`; not pushed, CI not run) (**updated 2026-11-25:** pushed with `f4902347`, CI run 45490034893 succeeded) | `43539ac8`: yes (CI passed). `9d73e884`: free checks yes, CI passed (run 45383577012 on `c9ae5dde`); offline browser check done; not validated in the real studio or a deployed build; no emulator | **Yes** | **Sandbox only** (owner, 2026-11-25; not activated yet). Production: No | R-M2 sequencing; a check in the real studio once a build is deployed (the offline browser check is done); deployment |
| S3-006 (Step 1) | Yes (`a0e47cf0` and the review fix pass `50f8cb55`, on this branch since 2026-11-24; pushed with `57153277` on 2026-11-24 at 19:39 +0700 (CI run 45395683927 succeeded)); RC3 projects only, behind no switch | **Yes** (2026-11-24): APPROVE WITH NON-BLOCKING FINDINGS; the fix pass not re-reviewed. 2026-11-25: the fix pass `50f8cb55` and the whole part re-reviewed at `076d6164`: APPROVE WITH NON-BLOCKING FINDINGS (Low and Info only) | Free checks yes (35 tests; every backend test file in its own process equal to an untouched copy of `682d8bb2`; 17 of 17 mutants; since 2026-11-25 (`e2d2f23f`) 48 tests, none building a Firestore client); CI run 45395683927 succeeded (it does not run these tests); ruff not run | Not applicable: no switch; it goes live with a deployment | Not applicable | The owner's decisions on F2 and F3; deployment (blocked on Vercel for this Git author) |
| M0 as a whole | Yes since `a0e47cf0` (2026-11-24): every part implemented; the close-out fixes of 2026-11-25: committed locally as `e2d2f23f`; not pushed, CI not run (**updated 2026-11-25:** pushed with `f4902347`, CI run 45490034893 succeeded; then `dde51aeb`, CI run 45512309416 succeeded) | Yes, every part, since 2026-11-25 (AI reviewer agents, not human reviewers; no open Critical or High; no open Medium in the code of M0) | Local only for the close-out fixes; CI waits for a push (**updated 2026-11-25:** CI passed on `f4902347` and `dde51aeb`; O-14: emulator PASS) | No | **Sandbox only**, the three Step 3 switches (owner, 2026-11-25; not activated yet). Production: No | Everything above; section "M0 close-out pass" lists what is left |

**M0 integration state when this was written:** `integration/rc4-redesign` at `14a081be`, 5 commits ahead of
`origin` (`04566c69`) and 0 behind; CI last ran on `04566c69` (run 45329895968, success). A per-file backend sweep of
`04566c69` (each test file in its own process) found no new failure against `2b390aba`; it is not a full-suite run,
and it does not cover the five local commits. Nothing from this branch is recorded as deployed (section "Local commit,
push and deploy").

**Updated after `9d73e884` (2026-11-24):** the branch is at `9d73e884`, 7 commits ahead of `origin` (`04566c69`) and 0 behind:
`c0f63388`, `8db3249c`, `74249377`, `3d27a779`, `14a081be`, `8c887f99` and `9d73e884`; CI has run on none of them, and this
register update, once committed, is one more. A per-file sweep of the 236 RC3 and prompt-guard backend files on `9d73e884`:
232 pass; in each of the other 4 one test fails identically on an untouched copy of `8c887f99` (baseline failures, not
regressions; the S3-007 row names them). The full backend suite has not passed as a whole.

**Updated after the push of 2026-11-24 (18:22 +0700):** `integration/rc4-redesign` and `origin` are both at
`c9ae5dde` (0 ahead, 0 behind): the nine commits `c0f63388` to `c9ae5dde` were pushed as a fast-forward from
`04566c69` on the owner's authorization, and CI run 45383577012 on `c9ae5dde` succeeded in both jobs (Lint and Test:
299 files, 7,451 passed + 6 expected fail; Prompt guards (backend): 134 passed). That settles CI for those commits and
nothing else: R-M2, O-14, the Firestore security rules for `rc3LookSuggestionKept`, R-L1 to R-L3, PV-1's
authorization, a check in the real studio or a deployed build, and the four backend baseline failures all stay open,
and no part's eligibility or activation status changed. Nothing is deployed (Vercel blocked both projects'
deployments for this Git author: an access matter, not a CI result) and no switch is on. This register update, once
committed, is one local commit ahead of `origin`.

**Updated after `a0e47cf0` (2026-11-24):** S3-006 is implemented, so every M0 part is. `integration/rc4-redesign` is
at `a0e47cf0`, 1 commit ahead of `origin` (`682d8bb2`) and 0 behind; this register update, once committed, is one
more. CI has not run on either. No part's eligibility or activation status changed, and no switch is on.

**Updated after the S3-006 review (2026-11-24):** reviewed on `7c9d64e4` (APPROVE WITH NON-BLOCKING FINDINGS); the
review fix pass `50f8cb55` and this register update follow it, so the branch is 4 commits ahead of `origin` (`682d8bb2`)
and 0 behind once this is committed. None is pushed and CI has run on none.

**Updated after the push of 2026-11-24 (19:39 +0700):** `integration/rc4-redesign` and `origin` are both at
`57153277` (0 ahead, 0 behind): the four S3-006 commits `a0e47cf0` to `57153277` were pushed as a fast-forward from
`682d8bb2` on the owner's instruction, and CI run 45395683927 on `57153277` succeeded in both jobs (Lint and Test: 299
files, 7,451 passed + 6 expected fail; Prompt guards (backend): 134 passed). CI does not run S3-006's tests, ruff or
the full backend suite. F2 and F3 stay open; no part's eligibility or activation status changed. Nothing is deployed
(Vercel blocked both projects' deployments for this Git author) and no switch is on, so S3-006 is not live anywhere.
This register update, once committed, is one local commit ahead of `origin`.

**Updated after the pushes of 2026-11-25 (04:20 and 06:43 +0700):** `integration/rc4-redesign` and `origin` are both at
`dde51aeb` (0 ahead, 0 behind); CI succeeded on both pushes, and O-14 passes on the emulator (section "Pushes and O-14
on the emulator"). No part's eligibility or activation status changed, these pushes deployed nothing, and no switch is
on as far as this repository shows. This register update, once committed, is one local commit ahead of `origin`.

## Owner decision of 2026-11-25: the three Step 3 switches in sandbox

**Decided by the owner on 2026-11-25:** when M0 is merged and deployed to the **sandbox** environment, all three Step 3
switches must be on there:

| Switch | Sandbox | Production |
|---|---|---|
| `RC3_STEP3_FOUNDATION_ENABLED` | `true` | off, unchanged |
| `RC3_STEP3_SHEET_PIN_ENFORCEMENT_ENABLED` | `true` | off, unchanged |
| `RC3_STEP3_SHEET_PROMPT_GUARD_ENABLED` | `true` | off, unchanged |

- **Scope:** the sandbox environment only. The code defaults stay `False` and no quality profile sets them. Production is
  neither approved nor activated.
- **Status:** authorized, **not activated**. Nothing was merged, deployed or switched on with this record. Activation
  counts as done only when the deployment and the effective runtime values are verified.
- **How it happens.** A merge alone turns nothing on: each environment's own settings do. The sandbox stack's `api` and
  `worker` both read `mithril-backend/sandbox/.env` on its VM, so the engineer who deploys sets the three values there and
  recreates both services. `GET /api/rc3-config` shows the API's effective values; the worker's are checked apart. Steps:
  `docs/audit/m0-remaining-blockers/SANDBOX_DEPLOYMENT_HANDOFF_2026-11-25.md` (git-ignored).
- **It waives nothing.** Still outstanding: O-14 (release gate, the owner's Option A of 2026-11-23: required before a
  deployment that runs this backend against a real Firestore with identity assets on), the Firestore rules inspection,
  and R-M2 (no build older than `43539ac8` deployed or open when the foundation switch is on: the build deployed on sandbox
  today, `4ef61b2a`, is older, so frontend and backend are deployed before the switches, and old tabs and any other stack
  that uses the sandbox Firestore are closed or updated). No check that fails is bypassed to switch a flag on. No paid run.
- **Updated 2026-11-25:** of those, O-14 passes on the emulator since `dde51aeb` (section "Pushes and O-14 on the
  emulator"). The Firestore rules inspection of both projects and R-M2 stay outstanding, and the switches stay
  authorized for sandbox only and **not activated**; production is not approved.
- **The other statuses are unchanged:** S3-004 b's eligibility stays "Not yet" (the rules for `rc3LookSuggestionKept`),
  S3-005's stays "No", R-L1 to R-L3 stay open (with both S3-007 switches on they can refuse a direction in sandbox).

## M0 close-out pass (2026-11-25; on top of `076d6164`; committed locally as `e2d2f23f`; not pushed, CI not run)

**Updated 2026-11-25:** this section is the state before the push. `e2d2f23f` and its record `f4902347` were pushed later
the same day with CI passing (section "Pushes and O-14 on the emulator").

On the owner's instruction (autonomous M0 completion: investigate, fix, review, verify; no commit, push, deployment,
switch, paid call or download). Reviewers are AI reviewer agents, not human reviewers.

**Git state, verified.** `integration/rc4-redesign` and `origin` at `076d6164`, 0 ahead, 0 behind, tree clean at the
start. `076d6164` is the merge of sandbox (`4ef61b2a`) into this branch (parents `50bd4190` and `4ef61b2a`); pushed on
2026-11-24 at 20:43 +0700, CI run 45406327108 succeeded (325 files, 7,841 passed + 6 expected fail; Prompt guards 136).
Not in `sandbox` yet: `origin/sandbox` is `4ef61b2a`, 23 commits behind this branch. Nothing of M0 is in `main`.

**What is deployed (corrected).** Vercel deployed `4ef61b2a` on both projects (status "success", 2026-11-24). That
frontend holds this branch up to `59bcae62`: S3-005 up to its final quality pass, S3-004 a, and the switches' code. It
does not hold S3-007, S3-004 b, S3-006, R-M1 or R-M3. Whether the sandbox BACKEND was redeployed, and whether identity
assets are on there, cannot be seen from here. So the statements "nothing is deployed" were wrong for the sandbox
frontend since 2026-11-24, and the release gate's order (the O-14 check before a deployment against a real Firestore
with identity assets on) may already have been passed over there. No switch is on as far as this repository shows.
R-M2: that deployed build is older than `43539ac8`, so the foundation switch must not be on while it is deployed or open.

**Fixed (all in `e2d2f23f`).**

| Id | What was wrong | Where |
|---|---|---|
| R-1 (Medium) | The linked-character card showed the raw ID of a base the page does not name (the server names such a row by its ID) | `SheetEditArea.tsx` |
| R-2 (Medium) | The prompt box lost typed text (newer typing while a save ran, saves ending out of order, a failed save, a drawing landing, an emptied box), and Draw could be paid from other words than the box showed | `useRc3Sheets.ts`, `SheetEditArea.tsx`, `sheets.ts` |
| R-3 (Low) | Draw gave up when a newer page read overtook its own re-read | `useRc3Identity.ts` |
| R-4 (Low) | An ungrammatical English line | `translations.csv` |
| R-6 (found here) | A landing drawing stored the SENT prompt over the producer's edit: the same-person sentence became part of it and was sent twice by the next drawing; an edit saved while a drawing ran was lost (places too) | `rc3Sheets.ts`, `rc3Identity.ts` |
| F1 (S3-007, Medium), F6 | The page ignored sheets linked from another ID, so it offered a direction the server refuses; a null angle broke the check | `rc3Runs.ts` |
| R3-3 (S3-004 b, Low) | A write, reload or error of one project could land on another project's rows (not reachable through the page today) | `useRc3Sheets.ts` |
| Tests | S3-006 (RV-1 to RV-4; it built a Firestore client in each handler test, 70 s, now 1.5 s), S3-007 (the picker's reason under enforcement, "at most twice", the merge's frame rule), hermetic page tests, a CP1.4 test on the wrong card | — |

**How it was reviewed.** S3-005 (CP1.4 and the final pass), S3-006, S3-007, S3-004 a and b, S3-001, S3-008 and
`14a081be` were each reviewed at `076d6164`. The R-2 fix took four versions: the first was not correct (text still lost,
a regression); the second was rejected by one of two reviewers (Draw could send older text; a lint error); the third by
both (a test that made the run exit 1; one of them also found two write-order Mediums); on the last, both found no
Critical, High or Medium. After that verdict only tests changed (the sheets hook's tests, the emulator tests); every one
of those changes was reviewed, the last by two fresh reviewers (final freeze below): APPROVE. The product code is
byte-identical to what both approved. One of them ran every sequence of up to four steps of saves, empties, rebuilds, acknowledgements
and refusals against a fake document: row and document never disagree and the newest text is never lost; at `076d6164`
the newest was lost in 414 of 1,036 runs. 53 mutants of the final code: 52 killed, 1 equivalent.

**Validated (2026-11-25).**

| Kind | Result |
|---|---|
| Local, no network | TypeScript, lint and both translation checks exit 0; frontend 325 files, 7,935 passed + 6 expected fail, exit 0 (also run again in the checkout itself); `next build` exit 0; backend one process per file: 490 files, 483 pass (14,505 tests); CI's two prompt guards 136 passed |
| Old code against the new tests | 16 of the first 66 tests fail on `076d6164`, 12 on the first version of the fix |
| Offline browser | The real Step 3 page with stubbed data and the server's own row names, KO and EN, 1024 and 375 px: readable names; failed save, refused Draw, retry, exact request, slow save while typing, one-press Rebuild. Nothing sent. **Not** the studio shell, a deployed build or a real Firestore |
| CI | **Not run on these changes** (`e2d2f23f`, not pushed). Last CI success: 45406327108 on `076d6164` (**updated 2026-11-25:** run 45490034893 on `f4902347`, which carries `e2d2f23f`, succeeded in both jobs) |
| Real studio, emulator, real Firestore, paid | Not run (**updated 2026-11-25:** the emulator was run later the same day, section "Pushes and O-14 on the emulator"; the others still not run) |

**The backend files that do not pass, one process each.** None is from M0 or from this pass:

| File | Since | Cause |
|---|---|---|
| `test_rc3_gate` | known | This venv's FastAPI 0.165 keeps routers nested |
| `test_rc3_neighbour_redraw` | known | No `ffmpeg` here |
| `test_rc3_shot_budget` | known | The venv's event-loop fixture (passes alone) |
| `test_rc3_voice_language` | known | The sandbox forbids its fixed `/tmp` path |
| `test_worker_validation_failure` | at least `59bcae62` | Its stub of `botocore` lacks a name `s3.py` imports; a collection error, not recorded here until now |
| `test_irregular_bubble_matte` | at least `59bcae62` | A script (`argparse`, no test functions), so pytest collects nothing and exits 5; not recorded here until now |
| `test_rc4_p4f_closure` | the sandbox merge (`4ef61b2a` fails, `50bd4190` passes) | **A merge regression in an RC4 P4 guard**, missed by the merge check of 2026-11-24, which ran 273 files and not this one; owner decision below |

Ruff: not installed here; not run (an install needs approval). No CI workflow runs it.

**Second pass of 2026-11-25 (verification; on the owner's instruction).** Git state unchanged (`076d6164`; `origin/sandbox`
`4ef61b2a`, an ancestor, no open PR to it). The O-14 tests are 11: the interleaving of a conflict during reads is now
forced (a second save begins between the first one's reads, or right after them; guard missing and present; whether
Firestore then conflicts is not forced, and is printed); on the in-memory store they fail when the save reads outside its
transaction or does not run again after a failed create. Two facts for the run: the
emulator needs JDK 21 or newer, and `emulators:exec` sets a local host from this repository's `0.0.0.0`, so the tests do
run (a run that skips proves nothing). The effective identity-assets and Step 3 values of a deployed backend can be read
in the studio's own `GET /api/rc3-config` reply. Handoff for the sandbox deployment:
`docs/audit/m0-remaining-blockers/SANDBOX_DEPLOYMENT_HANDOFF_2026-11-25.md`; evidence kept in
`docs/audit/m0-closeout-evidence-2026-11-25/` (both git-ignored).

**R-L1 to R-L3**, probed on both sides (pure functions, page and backend agree; nothing changed): R-L1 a stored trailing
space then `?t=` refuses once, and a paid re-run clears it; R-L3 `?v=1?t=5` refuses on every re-save, also after a re-run;
R-L2 a BOM-only first angle refuses from the start, and no re-run clears it (the sheet must be fixed). All only for a
marked direction with both switches on. Owner decisions, open.

**Final freeze of 2026-11-25 (the last unreviewed changes).** Two fresh AI reviewer agents reviewed exactly what had
changed after the last verdict, both test-only: (1) in `test_rc3_identity_emulator.py`, two docstrings and also code (a
plan counter, longer waits, cancelling the second save, prints); (2) one block in `useRc3Sheets.test.ts`. The emulator
review found one Medium, a false sentence ("more plans than saves means the SDK retried": the save's own second run also
plans again), so a retry could have been recorded as proven when it never ran; fixed in code (that test seeds the guard,
so no save of it runs a second time) and in wording, with a safety assertion on the emulator host; re-reviewed: APPROVE. The
pin review: APPROVE WITH NON-BLOCKING FINDINGS; its one Low (a replaced Rebuild could clear the producer's newer unsaved
text unnoticed by any test; the code is right) closed with the two assertions it proposed; re-reviewed: APPROVE. No product
code changed. Checks in the checkout afterwards: TypeScript, `npm run lint` (identical copy), both translation checks and
the frontend suite exit 0 (325 files, 7,935 passed + 6 expected fail); the affected backend files pass; the emulator tests
skip with no host and with a non-local one (11 skipped).

**Four states, kept apart (2026-11-25).**

| State | |
|---|---|
| A. M0 engineering work complete | **Yes, locally**: every part implemented and independently reviewed, no open Critical, High or Medium in M0's code (committed locally as `e2d2f23f`; not pushed, CI not run) (**updated 2026-11-25:** pushed, CI passed; O-14 then found a defect in the identity save, rated Medium by the session that ran it, fixed by `dde51aeb`, pushed, CI passed) |
| B. M0 ready for final activation review | **No**: CI has not run on the close-out; O-14, the Firestore rules, a sandbox deployment with the real-studio checks and the owner's open decisions are missing (**updated 2026-11-25:** still **No**: CI has run and O-14 passes on the emulator; the Firestore rules, real Firestore concurrency, R-M2, a sandbox deployment with the real-studio checks and the owner's open decisions are still missing) |
| C. M0 approved for activation | **Sandbox only**: the owner authorized the three Step 3 switches there on 2026-11-25. **Production: No** |
| D. M0 activated | **No**: no switch is on as far as this repository shows. In sandbox it stays unconfirmed until the deployment and the effective runtime values are verified |

**Left, and why.** Owner: push and CI of this pass; F2, F3; R-L1 to R-L3; the raw ID in the sent sentence; the RC4
guard line; PV-1; activation. External: O-14 (a JDK and the emulator: approval), the deployed Firestore rules of both
Firebase projects, a sandbox deployment with the backend redeployed (Rafi), and then the real-studio checks. Accepted as
Low: failed text is lost on leaving Step 3; a place write that never ends holds its row; a save that succeeds while a
restore is written; records of unedited drawings can read "Edited" after a restore.

**Updated 2026-11-25:** of these, the push and CI of this pass are done, and O-14 was approved, run and passes on the
emulator; the rest stays open (section "Pushes and O-14 on the emulator").

## Pushes and O-14 on the emulator (2026-11-25)

Reviewers are AI reviewer agents, not human reviewers. Push times are the local reflog's.

**Pushes to `origin/integration/rc4-redesign`**, each a fast-forward of this one branch on the owner's authorization (no
force, no tags, no PR; the remote head was checked just before and after):

| | First push (2026-11-25 04:20 +0700) | Second push (2026-11-25 06:43 +0700) |
|---|---|---|
| Range | `076d6164..f4902347` | `f4902347..dde51aeb` |
| Commits | `e2d2f23f` (`e2d2f23ffad41893d69961d10fdb59dc5d266864`): M0 implementation and tests, 24 files; `f4902347` (`f4902347f67c6b0138284bac0a22752c48317258`): the M0 activation register | `dde51aeb` (`dde51aeb835a99c268ac12741e6158d4d8cc2dfc`): `fix(rc3): back off identity saves after Firestore contention`, 14 files |
| CI run | 45490034893 on `f4902347`: success | 45512309416 on `dde51aeb`: success |
| Lint and Test | SUCCESS (325 files, 7,935 passed + 6 expected fail) | SUCCESS (325 files, 7,938 passed + 6 expected fail) |
| Prompt guards (backend) | SUCCESS (136 passed) | SUCCESS (136 passed) |

CI does not run the identity backend tests, the full backend suite, ruff or O-14. Vercel blocked both projects' Preview
deployments of both pushes (this Git author has no access; not a CI result).

**O-14 (the identity save's transaction). Firestore Emulator: PASS. Real Firestore: NOT VERIFIED.** Approved by the owner
and run on 2026-11-25, on this machine only: Firestore emulator v1.22.0 on `127.0.0.1`, JDK 21, a `demo-` project with
anonymous credentials, google-cloud-firestore 2.34.1; no shared or real Firestore. `tests/test_rc3_identity_emulator.py`
(11 tests) is unchanged since `e2d2f23f`.

| Run | Result |
|---|---|
| First run, on `f4902347` (before the fix) | **9 passed, 2 failed, 0 skipped.** Three or more saves of one project at the same instant collided on the links guard; the SDK's five immediate attempts collided again in step, and its `ValueError` escaped as a 500 (25 of 30 trials with 3 to 8 saves). The stored data was correct in all 72 trials of that measurement |
| Since the fix | **11 passed, 0 skipped**, in all 17 runs; four of them on the exact committed code (`dde51aeb`), including three immediately before the commit |
| Identity backend tests (`test_rc3_identity_links.py`, `test_rc3_identity.py`) | 47 passed (in-memory store) |
| Stress trials, 3 and 8 simultaneous saves | 0 failed saves in 160 trials, stored data correct in every one, slowest save 18.7 s; run before the last two small edits (how an error after a failed rollback is read; a docstring) |
| Full backend, one process per file, on the committed code | 490 files, 484 pass; the six that do not fail the same way on `f4902347` (the close-out table's files without `test_rc3_voice_language`, which passed in this run) |

**The fix (`dde51aeb`).** An attempt after a collision waits a random time before it reads again (limit 2 s, doubled up to
8 s); at most 8 attempts, none starting after 20 s; none waits before the first. The save goes on after the SDK gives up
and decides on the error that ended the transaction, also when the rollback after it fails. A save that never gets through
is `RECORD_BUSY` (503 `record_busy`), worded by the page in KO and EN; the PD's form is kept. It is behind no Step 3
switch: it runs wherever `rc3_identity_assets_enabled` is on, with the Step 3 switches on or off (item 15 of "Changes
visible with the Step 3 switches OFF").
Reviews: one reviewer, twice, then a fresh one on the exact diff that was committed, which ran the real SDK against a fake
gRPC server: APPROVE WITH NON-BLOCKING FINDINGS, no Critical, High or Medium. Left as Low: a save whose commit landed but
whose reply was lost, followed by nothing but collisions, can run again (with a base version, as the page sends, it is
refused as changed; at the limit its "not saved" answer is wrong); the error walk could misread an error if the save were
called inside another handler (no caller does); four wrong variants pass the tests; the busy wording at the edges; the 20 s
limits when an attempt starts, not the whole request.

**What this does not establish.** The emulator is not the Firestore service: a real Firestore's lock waits, what its
rollback of an aborted transaction answers and what it returns for a resent commit are unknown. In the one emulator run that
was traced, every conflict was raised at commit; none raised by a read was seen. Bursts of 12 or more saves at the same
instant were only modelled, with differing results.

**Operational note: the local Step 4 stack (2026-11-25; read-only check at 06:58 +0700, updated after its rebuild at
07:17).** A Docker stack on the owner's Mac (Colima, compose project `mithril-sandbox`), run by another session from the
worktree of `feat/rc4-step4-direction-reading`. **It is not the shared sandbox deployment**, which runs elsewhere, has not
been looked into (no server access) and is not described here. This stack uses the Firebase project
`toonyz-mithril-sandbox`; the shared backend's database was not confirmed from here.

| | First container | Second container | Running since 07:17 |
|---|---|---|---|
| Built, started (+0700) | 04:22, 04:23 | 06:42, 06:43 (rebuilt by that session) | 07:17, 07:17 (rebuilt on the owner's authorization) |
| Code | `8e03c31a` | `be9ebd5c` (its `firestore.py` was byte-identical to that commit's, which is `8e03c31a`'s) | `facb52db` (a local merge of `dde51aeb` onto `be9ebd5c`, without conflict, not pushed); six backend files checked in both services, byte-identical |
| Against O-14 | Started **before** O-14 was first run (that run ended at 04:53: 9 of 11) | Started after O-14 passed, but **on the code that failed it**: `save_identity_record` as in `f4902347`, without `dde51aeb` | Holds `dde51aeb`, the save code O-14 passes with on the emulator |
| M0 | Up to `076d6164` (so `43539ac8` too); neither `e2d2f23f` nor `dde51aeb` | The same | All of it up to `dde51aeb` |
| Effective settings, API and worker | Identity assets **on**; the three Step 3 switches **off**; Firestore `toonyz-mithril-sandbox` | The same | The same (no setting was edited) |

- **Not covered by O-14.** The emulator result says nothing about this stack's use of the sandbox Firestore, also now that
  it runs the same save code. **Real Firestore concurrency remains NOT VERIFIED.** The release gate asks for the emulator
  check before such a backend runs against a real Firestore with identity assets on; here the stack ran first.
- **Identity writes: UNKNOWN** for 04:23 to 06:43: the first container's logs went with it, and Docker kept no events. The
  second container's logs (06:43 to 07:17, saved before it was replaced, git-ignored) and the running one's (07:17 to the
  check at 07:19) hold no identity request, no contention error and no traceback. The web server on port 3009 that the
  session runs beside it (since 04:23) named no `rc3-identity` route in its trace up to 06:50, while it named other RC3
  routes; that covers that server only, as any other client could call the stack. The sandbox Firestore was not read.
- **No evidence of corruption or data loss** was found in what was looked at (the logs and the trace above, no data), and
  none is claimed. What is known of the code: without `dde51aeb`, three or more saves at the same instant could fail with
  a server error on the emulator; the stored data stayed correct there.
- **The rebuild (07:17).** Only the API and the worker were recreated; no Step 3 switch, setting, remote sandbox or
  production was touched, and no test write or paid call was made. At its start the stack ran its usual stale-job cleanup
  (0 jobs cleaned). Before it, on the merge: 491 of 497 backend files pass, the same 6 fail on `be9ebd5c`; frontend 8,141
  passed + 6 expected fail. Afterwards: `/health` 200, the worker listening, the queue empty. The pages were not checked in
  a signed-in browser. The earlier images are kept for rollback under the tag `before-m0-dde51aeb`.

**Still open (2026-11-25); O-14's pass makes no part eligible for activation:**

| Item | Status |
|---|---|
| Firestore security rules of `toonyz-mithril` and `toonyz-mithril-sandbox` | **NOT INSPECTED** |
| Real Firestore concurrency | **NOT VERIFIED** |
| R-M2 | **OPEN** |
| R-L1, R-L2 and R-L3 | **OPEN** |
| Shared sandbox server access | **UNAVAILABLE** from the current machine |
| Sandbox deployment | **NOT DONE** |
| The three Step 3 switches in sandbox | **APPROVED BY OWNER, NOT ACTIVATED** |
| Production activation | **NOT APPROVED** |

## Fix pass 5: what changed (S3-005 only)

**The save race (fourth re-review, High).** Before: the route read the stored links, checked them, then wrote with a
plain `set`; two saves could each pass on the old links and together store a loop. Now
`Rc3RunService.save_identity_record` (`mithril-backend/app/services/firestore.py`) is the only writer of identity
records and runs one Firestore transaction (`firestore.async_transactional`, the pattern this file already uses):
- it reads a per-project guard document (`projects/{id}/rc3IdentityLinks/guard`) and every stored record, inside the
  transaction;
- it decides the save from exactly that (`rc3_identity.plan_save`: a stale form, an unknown base, a new link that would
  make a loop, however long the chain);
- it writes the record and the guard together. Every save reads and writes the guard, so two overlapping saves always
  conflict: Firestore commits one and retries the other, which reads the first one's link and is checked again. A
  record created by another save (which a transaction is not documented to notice) does not matter, because the guard
  is. The first save of a project creates the guard; if another save created it first, the create is meant to fail (a
  write precondition) and the save to run once more against the guard that now exists. **Not verified:** which error
  the real SDK raises for that failed create at commit, and what happens if Firestore's rollback then fails too (the
  fifth re-review showed the re-run could be skipped then, ending in a 500 with nothing written).
By design this makes the check and the write one step. Evidence, kept apart:
- **SDK source inspection** (fifth re-review): google-cloud-firestore 2.34.1 (read from an existing virtualenv of
  another checkout; this repo pins only `firebase-admin>=6.5.0`, so the deployed version is not known): the decorator,
  the `transaction=` reads, reads before writes, a full re-run per attempt, retry only on `Aborted` at commit.
- **In-memory store** (`tests/rc4_ledger_firestore.py`, not Firestore): forced interleavings (two saves, three saves
  closing a circle, 60 seeded rounds, with and without the store noticing new and missing documents), also through the
  SDK's own retry loop; the control shows the old order of steps storing a loop. The rounds test notices a missing
  guard only through its guard counter, not by finding a loop.
- **Runs outside pytest only** (host runner; real modules without pytest, network denied). The backend pytest suite
  did not run. (As of fix pass 5. On 2026-11-23 these tests also passed under pytest, on the same in-memory store;
  section "How the free checks were run".)
- **Real Firestore or an emulator: not run** (needs approval). Under the owner's Option A it is not a push
  prerequisite; it is required before a deployment that runs this backend against a real Firestore with identity
  assets on (section "Local commit, push and deploy").

**A stale form.** The page sends the stored version its form started from (`baseVersion`). If the record was saved
again since, nothing is written (409 `record_changed`). The same transaction closes a pre-existing lost update of the
decision trail (two saves of one card no longer drop a decision).

**Edits kept (completed in fix pass 6).** The page no longer reads the records before saving (that read reset the
form). The form (draft) is kept apart from what is saved: a newer saved record replaces the form only while the form
holds no edits, or already equals it (this card's own save). Otherwise the PD's edits stay and the panel says the
settings were saved again since, showing what is saved now, with "Keep my changes" and "Use the saved settings". Save
waits for that choice. **Not complete in fix pass 5:** the fifth re-review found that while the identity list re-loaded,
a form whose unsaved values equalled an empty record (for example None on a card whose only saved setting was the link,
or the face rule unticked on a card that had only that) was reset to the saved record. Fixed in fix pass 6.

**An unchanged base.** A base equal to the stored one adds no link, so it can make no new loop: the server keeps it and
saves the other fields, also when the base has no drawn sheet now (before, the whole save was refused) or the stored
links already loop. A new or changed base is checked in full. Nothing stored is repaired or cleared; only the PD's own
choice of another base or None changes a link.

**Wording.** A new choice beside a saved link: "Saved: this card is linked to {saved}. Chosen, not saved yet: {base}.
The link to {saved} stays until you save; saving replaces it with {base}." A stored loop: "Saved: … the saved links
already go round in a circle … The link is kept as it is, and the other settings can still be saved." Refusals say the
changes are kept; "the list has been read again" (it was not) is gone. Korean says the same.

## Fix pass 6: what changed (S3-005 only)

**Why the form was reset.** The sheets page re-reads the identity records whenever any character's sheet changes
(`refreshKey`: every character card's image, `Rc3SheetsStep.tsx`). On every re-read the hook first set the list to null,
and a failed read also set it to null (`useRc3Identity.ts`; the same before M0). While the list was null the panel
rendered nothing, but its form sync still ran against an empty placeholder record, so a form equal to that placeholder
counted as "not edited" and was reset, then reset again to the saved record when the list came back.

**Now.** The hook tells the list's states apart (`listState`): 'loading' (no list read yet for this project), 'ready',
'reloading' (the last list stays on screen while a new read is on its way), 'stale' (the last re-read failed; the earlier
list stays), 'failed' (the first read failed; no list). A list with no records is a read list, never null. Only another
project, or identity assets turned off, clears the list; only the latest read asked for is applied (an older answer
arriving late is ignored). The panel never compares the form with the placeholder while no list is read. **No component
read `listState` after fix pass 6** (the hook and its tests did; a stale list looked exactly like a fresh one; see fix
pass 7). Nothing else changed: the save transaction, the guard, `base_version`, the 409/422 contract and the wording are as in fix pass 5. Draw
reads its own copy of the identity list and is not affected.

**Tests** (written before the fix, from the required behaviour): the real hook and the real panel wired as the page
wires them, through a background re-read: the reproduced None case, a failed and a successful save after it, the face
rule unticked, a draft unlike both records, a newer record (conflict, Keep, save on the new version), a clean form
following a newer record, a failed re-read, a first load and a read list with nothing saved; the hook's states (first
load, re-read, failed re-read, read empty list, failed first read, another project, an older answer arriving late); and
the panel alone given no list for a moment. Against the fix pass 5 files (swapped in by a scratch test config) 13 of
them fail; with the current files all pass (the same config with the swap off: 46 of 46). What that control shows, as
the sixth re-review checked it: the swap really loads the old files (direct and transitive imports); the reset itself
is caught by the panel-level test and the newer-record test; the 7 hook tests fail on the old hook only because it had
no `listState`; three wired reload tests fail at "card visible during the read", before their after-read checks. An
independent reviewer's own swap reproduced the reset after the read answers (None back to the saved base; an unticked
face rule ticked again). Not every new test shows the same failure. Sixth re-review: fixed, PASS WITH CONDITIONS.



## Fix pass 7: what changed (S3-005 only)

**A stored save shown as unsaved (sixth re-review).** After a save, the hook threw away the server's reply and showed
only what the next list read returned. When that read failed, the list kept the record from before the save: the panel
showed the old link as "Saved", the PD's choice as unsaved and Save enabled, and a second Save got a predictable 409
(the stored version had moved on). The reply to `PUT /rc3-identity/record` is `{"record": stored}`: the record exactly as
the transaction stored it (cleaned values, the new version, the decision trail; `rc3_identity.plan_save`). The hook now
puts that record into the list as soon as the reply arrives, then reads the list again. So a save the server stored is
always shown as saved, with its version, and Save is off for it; a failed read afterwards only leaves the rest of the
list as it was. The panel now reads `listState`, for one thing only: on 'stale' it shows "Saved. The list could not be
read again afterwards, so the other settings shown here may be out of date." on the card that was just saved (otherwise
"The saved settings could not be read again just now, so what is shown here may be out of date.") with a "Read again"
button. Reading again happens only when the PD presses it; there is no timer or automatic retry. 'loading', 'reloading'
and 'failed' are still not shown (a failed first read still hides the panel, as before M0). The server, the transaction
and the API contract are unchanged.

**Edits after or during a save.** Edits made after the save stay a draft on the stored version (Save sends that
version), and a later successful read of the same record keeps them without a conflict; a newer record from elsewhere
still raises the conflict box. Edits made while the card's own save is on its way are no longer shown as "saved again
since" (the sixth re-review's Low): when the stored record is the one this card sent, it becomes the form's new basis and
the edits stay a draft on it. **Incomplete (seventh re-review, N1):** an edit that brought the form back to the value
saved before the save (or unticked a face rule just sent ticked) was taken for "no edits" and silently replaced by the
stored record; and recognising the card's own save depended on React rendering the stored record before the read after
the save finished. Fixed in fix pass 8.

**An action across lifetimes (sixth re-review, latent).** `act` called the list loader it captured when the save
started, so a save still on its way when the project changed (or identity assets were turned off) re-read the earlier
project's list, could drop the new project's read, or filled the list while off. Now every action reads through the
loader current when it finishes, and checks a lifetime number (`generation`) that moves on with every change of project
or identity assets (also off and back on): an action of an earlier lifetime puts nothing on screen (no stored record,
no error, no re-read) and still reports its own result to its caller. A change of project or identity assets also
clears the running and failed marks. The panel never carries a form started on one project's list into another
project's list. This does not rely on the page unmounting the step when the project changes.

**Tests.** Real hook + real panel (`IdentityPanel.save.test.tsx`): a save stored and read back; stored but the read
failed (shown as saved, Save off, the note, the button); a new edit after it (draft on version 4, kept by Read again,
saved with version 4); repeated failed reads; a newer record from elsewhere (conflict, Keep, save on version 5); a failed
save; a genuine 409; a 422; edits during the card's own save; a save completing after a project change, a refused one
after a project change, identity assets turned off during a save, off and on again, and an old project's read answering
late. Hook (`useRc3Identity.test.ts`): the stored record shown before the read answers, `reload()`, a save completing
after a project change. Against the fix pass 6 files (a scratch config swapping them in) 12 of these fail: the nine
wired save and lifetime tests and three hook tests (one, `reload()`, because the function did not exist); the same
config with the swap off passes all 63 identity tests. Five of the new wired tests (a save read back, a failed save, a
409, a 422, a late old read) already passed on fix pass 6 and guard against regressions. Seventh re-review: PASS WITH
CONDITIONS; it found that the test "A is never read again" covers only an in-place project change, while the app
unmounts the step on a project change (N5), and that the in-flight edit test passed partly because of React's flush order.

## Seventh re-review findings (N1–N8), and their status after fix pass 9 (ninth re-review)

Found by the seventh independent re-review (four AI reviewer agents, read-only, 2026-11-23) of fix pass 7. Each item is
kept apart. N1, N2 and N6 were fixed in fix pass 8 and confirmed fixed by the eighth re-review (four AI reviewer agents,
read-only, 2026-11-23); the other items are open.

| ID | Severity | Finding | Origin | Status |
|---|---|---|---|---|
| N1 | Low | An edit made during the card's own save is silently dropped when the save is stored: saved C_T v3, C_C sent, C_T chosen again before the reply, reply C_C v4 → C_C shown as saved, nothing unsaved. Same for a face rule unticked during the save. Cause: the "no edits" check (`draft` equals the form's basis) ran before the own-save check, and a change back to the earlier value equals the basis | At HEAD too (before M0 every edit during a save was lost); fix pass 7's claim was incomplete | Fixed in fix pass 8; locally tested; eighth re-review: fixed, no reproducible loss of a typed edit in any browser-realistic order (its side effect F8-1 is in the next section) |
| N2 | Low | One busy value for all cards: card A saving, then card B saving, re-enabled A's Save while A's save was still on its way; a second click sent a duplicate save on the old version and got a 409 that told the PD the settings were "saved again" by someone else | One busy value at HEAD; the 409 from fix pass 5's version check | Fixed in fix pass 8; locally tested; eighth re-review: fixed for human input (request counts and buttons); a same-turn press could still corrupt the panel's mark (F8-2, fixed in fix pass 9) |
| N3 | Low | One frame with the wrong form before the panel's sync effect runs: on first load the conflict box and "unsaved" show for one commit (HEAD showed "unsaved" only); an in-place project switch showed the earlier project's draft for one commit. Fix pass 8 adds one more case of the same kind: when the card's own save is stored with edits made during it, one commit can show the conflict box before the sync. Visible only if the browser paints between the commit and the effect | Fix passes 5–7 | Open (not addressed by fix passes 8 or 9) |
| N4 | Low | A 409 whose read afterwards also fails: the message points "below" to a conflict box that is not shown, Save stays enabled and sends the same version, so the 409 repeats until Read again succeeds. The "Saved." stale note also stays next to a later failed save | Fix passes 5–7 | Open (not addressed by fix passes 8 or 9; per-card busy marks do not change it). Since fix pass 9 the same path also drops a change made back during the save: F9-1 |
| N5 | Low | A save that finishes after the step unmounted (the app's real project switch: `MithrilProjectLoader` unmounts its children) reads the earlier project's list once more (one wasted GET; nothing shown). No unmount moves the lifetime on | At HEAD | Open (Low). Its path is covered in the real Step 3 composition by the page-wiring tests B2 and G, which check that such late work cannot change the current page and do not require the extra read (section "Step 3 page wiring") |
| N6 | Low (latent) | A save of an earlier lifetime finishing late cleared the later save's sent form (`.finally` set it to null whichever save it was), so the later save was not recognised as the card's own and showed a false conflict. Reachable only with an in-place project switch, which the app does not do today | Fix pass 7 | Fixed in fix pass 8 (each save writes only its own outcome, on its own object; the busy marks are owned by request); eighth re-review: fixed in the hook and the panel, shown directly (the hook's request map and the panel's mark read in probes) and by four mutants. The tests that show the panel part fail on the fix pass 7 files; the two hook-mark tests pass on fix pass 7 too (its lifetime check already kept the hook's mark) |
| N7 | Low | The variant findings shown (hair, eyes) are not recalculated when a save's stored record is put into the list (`withStored`), so after a failed read the finding for the old base stays shown under the stale note | Fix pass 7 | Open |
| N8a | Informational | A save that fails in an earlier lifetime is silent: no message, not logged; when the PD returns to that project the draft is gone | Fix pass 7 | Open (by design for what is shown; not documented before) |
| N8b | Informational | A 2xx reply without a usable record (no `record`, or no numeric `version`) still counts as stored: nothing is reconciled, so the change looks unsaved and Save repeats with the old version (409). The current backend cannot send such a reply | Fix pass 7 | Open |
| N8c | Low (corrected after the eighth re-review; was "Informational, unreachable in practice") | No guard against an older version. Reachable (L2): another session stores v5 after this card's own save stored v4; a read brings v5 before this card's reply; the reply's v4 is then put back into the list (`withStored`, no version comparison) and taken for the card's own save, replacing the form's basis; the next read brings v5 and the form follows it, which can silently undo a "Keep my changes" the PD chose against v5. With a failed read after the reply the card shows v4 as "Saved" under the stale note. No typed field is lost, and the server's 409 still protects the next save | Fix pass 7 | Open (not addressed by fix pass 9) |
| N8d | Informational | `lastSaved` holds only the latest save: after card B's confirmed save, card A's stale note drops to the general wording | Fix pass 7 | Open |

Register corrections from the same review are in "Corrections to earlier statements" (fix pass 7).

## Fix pass 8: what changed (S3-005 only; N1 and N2)

**N1: edits made during the card's own save.** Three forms meet when a save is stored: the record saved before it
(the form's basis), the form sent, and the form now (which the PD may have changed while the save was on its way). The
panel keeps the form sent (with the version it was based on and its project) from Save until the record that save stored
reaches the card's list, whether through the save's reply or any read. When it does (version = base + 1, the same values
as sent, cleaned as the server stores them), the stored record becomes the form's basis, and the form is merged field by
field (`afterOwnSave`, `IdentityPanel.tsx`): a field the PD changed after pressing Save (the base, the age note, the face
rule) keeps the PD's value, even a change back to the value saved before; every other field takes the stored value. The
form is then compared with the stored record as usual, so a change made during the save is an unsaved draft on the new
version, Save stays available, and the next save sends the stored version. This own-save check now runs before the "no
edits" check. From Save until the save's outcome has been judged, a newer record from elsewhere never replaces the form
(it is a conflict, and the PD decides), even when the form equals its basis. A save writes only its own outcome
('stored' or 'failed') on its own object and never clears the mark; the panel's sync retires it (the own record seen, a
failed save judged, a stored save overtaken by a newer record, or another project's list). So the result no longer
depends on whether React renders a record before or after the save's promise settles (the seventh re-review's timing
note). **Corrected after the eighth re-review:** that holds for every order a browser produces; one order seen only in
mocks (a save's reply and the read after it both answering before React renders once) ends in a conflict where the
step-by-step order follows the newer record (nothing is lost). After a failed save whose outcome arrives with no new
record, the mark stayed until the next record arrived, and that record was judged as a conflict rather than followed.
**Corrected after the eighth re-review (F8-1): "conservative; nothing is lost" was wrong.** On a clean form (the PD had
changed it back) that is a false conflict box saying the PD's changes are kept although there are none; Save is blocked
until the PD chooses, and "Keep my changes" would re-save the old values over the newer record. Fixed in fix pass 9.
Unchanged: a failed,
refused (409, 422) or network-failed save keeps the form as it is now; the conflict box, Keep and Use the saved settings.

**N2: per-card busy marks.** The hook's `busy` is now a list of the cards an action is running for (a save, a crop cut
or a crop decision), not one value. Each mark is held by the request that set it (a request number) in a map that is
replaced with every lifetime of the list; only that request clears it when it finishes, whether it succeeded or failed.
So one card's action finishing never clears another card's mark, an action of an earlier lifetime never clears (or
holds) a mark of a later one, and a card cannot start a second action while its first is running: the card's buttons are
disabled, and the hook does not send a second action for a card whose action is running (it resolves false).
**Corrected after the eighth re-review:** fix pass 8 also listed "the panel's Save handler ignores a press while busy"
(`if (busy) return`) as a protection; it could never run (when busy, the button is disabled and React fires no click;
when the handler runs, its `busy` is false), and removing it changed no test. The protection is the hook's synchronous
per-card claim, plus the disabled buttons. Fix pass 9 removed that dead check. Other cards stay free; there is no page-wide lock. The single error line
(starting an action on one card clears another card's error message) is pre-existing and unchanged.

**Not changed:** the backend, the transaction, the guard document, `base_version`, the 409/422 contract, the hook's
list lifecycle (fix pass 6), the stored-save display and Read again (fix pass 7), the lifetime check, the prompt guard,
S3-004 a, S3-007, Draw and every prompt.

**Tests** (real hook + real panel, network calls stood in): `IdentityPanel.inflight.test.tsx` (N1, 19 tests): the
reproduced C_T → C_C sent → C_T case; a face rule unticked during the save; an age note changed, and emptied again;
several fields at once, and several fields all changed back to the record saved before; an untouched field taking the server's cleaned value; a field set back to the value sent; no edit;
a network failure, a 409 after a change back whose read afterwards succeeds (a conflict, not adopted), a 409 with an edit (Use the saved settings), a
422; a background read answering before the reply with the stored record and with the old record, and after the reply; a
failed read after the save; a newer record from another session during the save, with and without an edit since. Each
checks the form shown (select, age note, face box, unsaved mark, conflict box, Save) and the save request actually sent
(form and base version). `IdentityPanel.concurrency.test.tsx` (N2/N6, 9 tests, two cards on one hook): A then B with B
finishing first and A first; the duplicate (button and a direct call: one request only); a failed save clearing only its
own mark; a successful one likewise; an earlier lifetime's save stored late or failing late while the same card's later
save is on its way (mark kept, nothing of the old project read or shown); and the later save's sent form surviving the old
save's completion, stored or failed. Each checks the buttons and the requests sent. Existing tests changed only where
`busy` was a single value (two mocks and two hook assertions).

**Controls** (a scratch test config swapping in copies of the fix pass 7 panel and hook; its own tests pass with the
swap): `IdentityPanel.inflight.test.tsx` 11 of 19 fail on the fix pass 7 files, each on what the form shows (for example
`expected 'C_C' to be 'C_T'`): every case where the form during the save came back to its basis in at least one field,
plus the untouched field taking the server's cleaned value. The 8 that pass on fix pass 7 guard against regressions: an
age note typed during the save, several fields whose result differs from the earlier record, a field set back to the
value sent, no edit, a network failure, a 409 with an edit, a 422, and a newer record with no edit since. `IdentityPanel.concurrency.test.tsx` 9 of 9 fail on them, but only at the
first `busy` check; a copy without the 15 `busy` assertions fails 7 of 9 on the buttons or the conflict box, and the 2
earlier-lifetime busy tests pass on fix pass 7 (its lifetime check already kept the hook's mark). **Corrected after the
eighth re-review:** the old `busy` values were a string in 5 of the 9 first failures and `null` in the other 4 (not "a
string" in all); of the 7 behavioural failures, 4 are on Save's disabled state, 2 on the conflict box (the N6 tests) and
1 is a 5-second timeout (the duplicate test awaits a reply nobody answers once fix pass 7 sends the second save), not an
assertion. So the N2 file does not fail on fix pass 7 for behaviour in every test: 2 of its 9 tests pass there once the
structural `busy` checks are removed, and the N1 file has 8 of 19 tests that pass on fix pass 7. The register's
S3-005 row said the new tests "fail on the previous files": only some do, as counted here. Eighth re-review: PASS WITH
CONDITIONS (section "Eighth re-review findings").

## Eighth re-review findings, and their status after fix pass 9

Found by the eighth independent re-review (four AI reviewer agents, read-only, 2026-11-23) of fix pass 8. Kept apart from
N1–N8. Statuses after the ninth (final) re-review of fix pass 9 (four AI reviewer agents, read-only, 2026-11-23).

| ID | Severity | Finding | Origin | Status |
|---|---|---|---|---|
| F8-1 | Low | A failed save (network, 500, or a 409/422 whose read afterwards changed nothing) left its sent mark in place; a later newer record from elsewhere was then judged against it, so a clean form (the PD had changed it back) got a false conflict box, Save blocked, and "Keep my changes" could re-save the old values over the newer record | Fix pass 8 | Fixed in fix pass 9 for a network failure, a 500, a 422 (whose read afterwards changes nothing) and a 409 whose read afterwards succeeds with a newer record; confirmed by the ninth re-review (probes with and without React's test `act`, StrictMode on and off; the tests fail on the fix pass 8 code for behaviour). Not for a 409 whose read afterwards fails or is overtaken: F9-1 |
| F8-2 | Low | Two Save presses in one JavaScript turn (only automation; separate human presses are split by a re-render) sent one request, but the refused second press replaced the first save's mark, so its stored record showed a false conflict | Fix pass 8 | Fixed in fix pass 9; confirmed by the ninth re-review (one request, `onSent` called once and only for the accepted save, an edit during it kept; 2 of the 3 discriminating tests fail on fix pass 8 for behaviour, the third because the fix pass 8 hook has no `onSent`). No repo test pins that a refused press records nothing (a reviewer probe does) |
| F8-3 | Low (test reliability) | The new tests' `open()` helper waited only for the card to appear; the first render with the list still holds the pre-list form (N3's window), so a test that typed into the age note or ticked the face rule at once could lose that edit to the panel's first sync under load: 1 failure in 4 full-suite runs during the eighth re-review | Fix pass 8 (tests) | Improved in fix pass 9, **not fully closed** (ninth re-review): `open()` in the four files now waits for the synced form; two later waits after an in-place project switch still wait only for list state (`IdentityPanel.concurrency.test.tsx` around line 233, `IdentityPanel.save.test.tsx` around line 269) and keep the old race; the new wait is already true before the sync for a saved record that looks like the empty form (none is opened today). Run evidence (which cannot prove a flake gone): fix pass 9: 7 of 7 full-suite runs passed (one under parallel load) and 12 of 12 loaded identity runs; ninth re-review: 2 of 2 full-suite runs, 5 + 1 identity runs, all passed. The 6 helper tests also pass on fix pass 8, so they do not reproduce the original flake |
| Crop test gap | Low (test gap) | No test covered the per-card exclusion of crop cut and crop decision; a mutant leaving their buttons enabled while busy survived all 91 identity tests, and the hook's refusal was caught only by a timeout | Fix pass 8 | Closed in fix pass 9 (9 tests); confirmed sufficient by the ninth re-review (mutant results reproduced exactly). Not covered: the first Cut button (shown only for a card without crops) while the card is busy; a mutant leaving it enabled survives (the hook still refuses the second action) |
| L2 | Low | See N8c (corrected): an older own reply can be put back over a newer record read just before it | Fix pass 7 | Open |
| I1 | Informational | A 409 where another session stored exactly the form sent: the message tells the PD to choose, but no conflict box shows | Fix pass 7 | Open |
| F3 | Low / Informational | Identity assets off and on again for the same project replace the busy map, so a duplicate save or (paid) crop cut could be sent; not reachable today (the config is read once per page load) | Fix pass 7 design | Open |
| F5 | Informational | A card stays busy through the read after its action, and that read has no timeout: a read that never answers keeps the card busy | Pre-existing | Open |
| F6 | Informational | Between the render of a new project and the effect that resets the lifetime, an old action still counts as current for one frame (one GET of the old project possible; its state writes are overwritten) | Pre-existing | Open |
| R8-4 | Informational (test quality) | The fix pass 8 duplicate test (`IdentityPanel.concurrency.test.tsx`) awaits the refused call; a regression shows as a 5-second timeout, not a failed check | Fix pass 8 | Open in that test; fix pass 9's own direct-call tests check without waiting |
| Single error line | Low | Starting an action on one card clears another card's error message (one page-level `error`) | At HEAD | Open |

## Ninth (final) re-review findings, and their status

Found by the ninth independent re-review (four AI reviewer agents, read-only, 2026-11-23) of fix pass 9. Kept apart from
N1–N8 and the eighth re-review's items. None blocks a local commit; F9-1 is to be fixed before any push.

| ID | Severity | Finding | Origin | Status |
|---|---|---|---|---|
| F9-1 | Low as rated by the two reviewers who found it independently; **Medium** under the owner's rule that a silent loss of a user edit is at least Medium (narrow path) | Saved C_T v3 → choose C_C → Save → choose C_T again while the save is on its way → the server refuses with 409 → the read afterwards fails (or a later read, asked after it, answers after the save settled) → the mark is retired in the render after the save settled (`IdentityPanel.tsx`, the effect after the sync) although no record was judged with it → "Read again" (or the later read) brings v4 → the form, clean against v3, silently follows v4: no conflict box, no unsaved mark, while the 409 message still says the changes are kept. Fix pass 8 kept C_T and showed the conflict box. Nothing wrong is written to the server | Fix pass 9 | **Fixed for the first newer record** in the F9-1 targeted pass (section "F9-1 targeted fix"): a save refused with 409 keeps its mark until a record newer than its base has been judged with it; the 409 message stays on screen while the conflict is unresolved. 17 tests (7 of them fail on `f1df6ef1`); independently reviewed (F9-1 re-review: PASS WITH CONDITIONS); committed locally. **Not fixed on the same path: F9-1b**: a second newer record arriving before the PD chooses still silently replaces the change (separate finding; fixed since, with option A, in the F9-1b targeted fix, committed locally) |
| F9-1 code comment | Informational (documentation in code) | The comment above `submitted` in `IdentityPanel.tsx` says the hook settles a save only after "everything the save brings" is in its state; that is not true after a 409 whose read afterwards fails or is overtaken. Left unchanged in the local commit so the committed code is the reviewed fix pass 9 code; to be corrected with the F9-1 fix | Fix pass 9 | Corrected in the F9-1 targeted pass (the comment now states the retention and retirement conditions, including the 409 case) |
| F9-2 | Informational | The rule that recognises the card's own stored record (version = base + 1 and the same values as sent, compared as the server stores them) has remaining ambiguity: another session's record with exactly the values sent, read while the save is on its way, is taken for the card's own save (the 409 that follows then shows its message with no conflict box; harmless for the data); a "network failure" whose PUT was in fact stored is later treated as another session's record; the page compares with JavaScript `trim` while the server uses Python `strip`, which differ on rare characters (a possible false conflict against the card's own save) | Before fix pass 9 | Open |
| T1 | Low (test reliability) | Two waits after an in-place project switch keep the old `open()` race (see F8-3) | Before fix pass 9 | Open |
| T2 | Informational (test) | The new `open()` wait is already true before the panel's first sync for a saved record that looks like the empty form; no current test opens such a record | Fix pass 9 | Open |
| T3 | Low (test gap) | No repo test pins that a press the hook refuses records nothing (a reviewer probe does: a refused Save in the same turn as a Cut, then a newer record on a clean form); the `if (!accepted) return` check in the Save handler is not load-bearing (removing it changes no outcome) | Fix pass 9 | Open |
| T4 | Low (test quality) | The mock-based panel tests' `saveRecord` stand-in never calls `onSent` and resolves to a value the hook cannot produce (stored but never sent); their 7 assertions only check that a fourth argument is a function | Fix pass 9 | Open |
| T5 | Low (test gap) | The first Cut button (a card without crops) is never tested while the card is busy | Before fix pass 9 | Open |
| T6 | Medium for activation (test gap) | No test renders the real Step 3 page (`Rc3SheetsStep.tsx`) with the real identity hook and panels; `Rc3Steps.test.tsx` replaces the hook with an out-of-date stand-in (no `listState`, `listProject`, `lastSaved`, `reload`; `saveRecord` resolves to nothing). Untested: the `refreshKey` built from the character images, the drawn-only `others` list, the gates on the panel | M0 (the page tests' stand-in for the hook was added with M0; HEAD's page tests did not render the identity panel's hook) | **Closed by tests committed locally in `c20f7a8f`** (added after `9797597c`): `Rc3SheetsStep.identity.test.tsx`, 14 tests, 14 of 14 passed, the real Step 3 composition (the sheets step directly under the real project loader; the studio shell not rendered) with the real hook and panels, incl. the refresh key, the drawn-only base list, the sheet-entry gate and the character-only gate (section "Step 3 page wiring"). Independently reviewed on 2026-11-23 by AI reviewer agents: PASS WITH CONDITIONS; corrected after the review (not re-reviewed). `Rc3Steps.test.tsx` keeps its stand-in (unchanged) |

## Fix pass 9: what changed (S3-005 only; F8-1, F8-2, F8-3, crop-action tests)

**F8-1: when a save's mark is retired.** The sent mark (`Sent`: the form sent, its base version, its project, and once
known its outcome) exists so that records arriving while the save is on its way, or with its failure (the read the hook
makes after a refusal), are judged with it: an edit made during the save, even a change back to the value saved before,
is then not silently replaced by a newer record (N1), and the card's own stored record is recognised and merged field by
field. **Corrected after the ninth re-review:** this holds only when the read after a 409 succeeds and is the one
applied; see F9-1.
Each Save press that the hook sends now moves a per-card counter when its promise settles, and an effect declared after
the panel's sync retires the mark in that render, if the mark is still there and has an outcome. The hook settles a save
only after the records it applied are in its state (the stored record from the reply, the read after the save, the read
after a refusal, when that read succeeds and is not overtaken), and React renders those state updates no later than the
counter's, so the sync has already judged each of them with the mark (the ninth re-review confirmed this ordering for
every order a browser produces, with StrictMode on and off). A read that fails, or is overtaken by a later read that
answers after the save settled, applies no record before the mark is retired: F9-1. The mark's whole lifecycle:
- **Recorded** when the hook accepts the save (F8-2 below); one mark per card; a later accepted save replaces it.
- **Stored save:** retired by the sync when its stored record reaches the card's list (the reply, or any read), the form
  merged field by field; retired when a newer record shows it was overtaken; at the latest retired in the render after it
  settled (so a stored record that never reached the list, N8b, no longer holds the form either).
- **409:** the hook reads the records again before the save settles. When that read succeeds, the newer record is
  judged with the mark (a conflict over the PD's form, even a change back, not adopted; never taken for the card's own
  save, since the outcome is "failed"), then the mark is retired. **When that read fails, or a later read answers after
  the save settled, the mark is retired with no record judged, and the next newer record silently replaces a change made
  back during the save (F9-1; fixed for the first newer record in the F9-1 targeted pass, which keeps such a mark until
  a newer record is judged; independently reviewed; a second newer record still exposed F9-1b, fixed since in the F9-1b
  targeted fix).**
- **422:** the hook reads the records again only for the refusals it words itself (a loop, an unknown base; and the
  409's "changed"); the other 422s (for example an age note too long, an unknown constraint, a malformed request) bring
  no read. **500, network failure:** no read. In each case, when the failure brings no record change, the mark is retired
  in the render after the save settled, and from then on a clean form follows a newer record (as fix passes 5–7 did) and
  a dirty form shows the conflict box. (Corrected after the ninth re-review: this bullet said "the same" as a 409.)
- **A newer record read while the save is on its way:** judged with the mark (a conflict over the PD's form); the
  conflict stays after the save fails, until the PD chooses.
- **Another project's list:** retired by the sync.
- **A save of an earlier lifetime settling late:** marks only its own object and retires nothing: the effect retires
  only the current mark, and only once that mark itself has an outcome.
No success is invented and no version is derived on the page: the basis version always comes from a record the server
returned.

**F8-2: the mark only for a save the hook sent.** `saveRecord` takes an optional `onSent` callback; the hook calls it
synchronously, in the same step in which it claims the card (after its per-card check, before the request goes out),
and never for a save it refuses. The panel records the mark only inside `onSent`, so a refused press (a second press in
the same turn, before the button is re-rendered disabled) records nothing, changes no basis and raises no conflict; its
settled promise is ignored. The dead `if (busy) return` in the Save handler is removed. Protection against a duplicate
is the hook's synchronous per-card claim and the disabled buttons. Other cards still save independently.

**F8-3: the test helper.** `open()` in `IdentityPanel.inflight`, `.save`, `.reload` and `.concurrency` tests now waits until
each card's form shows its saved record (the base select's value, the face box, the age note when a base is set, no
unsaved mark, no conflict box), not merely until the card appears. No sleeps or longer timeouts; a failed first read
fails the wait after its default 1-second limit with a clear message. **Not fully closed (ninth re-review):** two later
waits after an in-place project switch still wait only for list state (T1), and the new wait is already true before the
sync for a saved record that looks like the empty form (T2). Every run so far passed (fix pass 9: 7 full-suite runs, one
under parallel load, and 12 loaded identity runs; ninth re-review: 2 full-suite runs and 6 identity runs); passing runs
cannot prove a flake gone, and the 6 helper tests also pass on fix pass 8. The product behaviour behind it (N3: one
commit with the pre-list form) is unchanged and still open.

**Crop-action tests.** The rule as built (fix pass 8), not changed: while any action of a card runs (a save, a crop cut or
recut, an approve or reject), that card's other action buttons are disabled and the hook sends no second action for it;
other cards stay free. `IdentityPanel.crops.test.tsx` (9 tests, two cards with crops on one real hook) checks each
pairing: recut then save; save then recut; approve then save; save then approve/reject; recut then decide; another card's
save while one card saves; a failed cut freeing the card (and a retry sent); a completed cut clearing only its own card's
mark; an earlier lifetime's cut finishing after a later decision on the same card. Each checks the four buttons' state
and the requests sent (direct hook calls are checked without waiting on them).

**Tests** (real hook + real panels; network calls stood in): `IdentityPanel.snapshot.test.tsx` (17: F8-1 with a network
failure, a 500 and a 422 whose read brings nothing new; a read of the same record then v4; a dirty form then v4 with Keep
and with Use the saved settings; a 409 after a change back; a 409 with an edit; a newer record read during the save then a
failure; a read asked for during the save answered after the failure; another session storing exactly the form sent
after a failure; a new save after a failed one; an earlier lifetime's save failing late; F8-2: two presses in one turn;
two direct calls in one turn; another card in the same turn; a save that throws at once), `IdentityPanel.crops.test.tsx`
(9), and 6 helper tests in `IdentityPanel.inflight.test.tsx` (an age note and a face rule changed at once after `open()`,
the initial clean form, a draft through a re-read, a slow first read, a re-read started at once). Existing tests changed:
the four `open()` helpers, and 7 assertions in `IdentityPanel.test.tsx` that now expect `saveRecord`'s fourth argument.

**Controls** (a scratch config swapping in copies of the fix pass 8 panel and hook, hash-checked; a probe confirmed the
swap loads them; the existing save, reload, concurrency and hook tests pass under the swap, 44 of 44): `IdentityPanel.snapshot.test.tsx` 8 of 17
fail on fix pass 8: 7 on the conflict box shown (the F8-1 cases and the same-turn presses), 1 because the fix pass 8 hook
never calls `onSent` (an interface difference, not behaviour). The other 9 pass on fix pass 8 and guard against
regressions (the 409 cases, a dirty form, a failed save not taken for a stored one, a new save after a failed one, a late
earlier-lifetime failure, a throwing save). `IdentityPanel.crops.test.tsx` passes on fix pass 8 (coverage of existing
behaviour, 9 of 9); against mutants of the current code: buttons left enabled while busy, 8 of 9 fail (button state); the
hook's per-card refusal removed, 5 of 9 fail (request counts; the 4 others are protected by the disabled buttons alone);
both, 8 of 9. The 6 helper tests pass on fix pass 8 (test-only change). Ninth (final) re-review: PASS WITH CONDITIONS
(section "Ninth (final) re-review findings"); its own controls and mutants reproduced these counts.

## F9-1 targeted fix (S3-005 only; on top of `f1df6ef1`; independently reviewed; committed locally)

**What was wrong (F9-1, found by the ninth re-review).** Fix pass 9 retired a save's sent mark in the first render after
the save settled, on the premise that the hook settles a save only after every record it brings is in its state. After
a 409 that premise fails: the hook reads the records again, but that read can fail (the list is then marked stale), or
be overtaken by a later read that answers only after the save settled (its own answer is then dropped as an older
request). The mark was retired with no record judged, so the record that explains the 409 (a "Read again", a background
read) arrived on a form that, when the PD had changed a field back during the save, equalled its basis and counted as
"no edits": the form silently followed the newer record. Fix pass 8 kept the mark (until the next record) and showed the
conflict box.

**The fix.** The hook's `saveRecord` takes an optional `onRefused` callback, called synchronously in the hook's refusal
branch (before the read after the refusal, and only while the save still belongs to the list shown) with the refusal it
words itself ('changed' for a 409; 'loop'; 'unknown_base'); a callback that throws does not change the hook's handling.
The panel's Save handler notes a 'changed' refusal for that press only, and the save's settled outcome becomes 'stale'
instead of 'failed'. The sync notes on the mark when it judges a record newer than the mark's base version
(`newerJudged`). Retention and retirement of a 'stale' mark:
- **kept** at the save's settle unless a record newer than its base has already been judged with it (the read after
  the 409 succeeded with a record newer than the base, or a newer record arrived while the save was on its way);
- **retired** by the sync when a record newer than its base is judged with it: the conflict-or-follow decision is made
  with the mark in place (a form that differs from the newer record keeps the PD's values and shows the conflict box,
  with Keep my changes and Use the saved settings; a form equal to it simply follows), and the mark goes. **This
  protects the change for that first newer record only:** once the mark is gone, a form equal to its basis counts as
  having no edits again, so a second newer record arriving before the PD chooses replaces it silently (F9-1b, below;
  fixed afterwards in the F9-1b targeted pass, which keeps the conflict open until the PD chooses),
  while the 409 message stays on screen;
- a read that brings the **unchanged base version** retires nothing (the list is not newer, and the card's sync does not
  even run for an identical record);
- retired by **another project's list**, or **replaced** by a later accepted save of the card (its own mark);
- a 'stale' mark is never taken for the card's own stored save.
Reads out of order are handled as before by the hook (only the latest read asked for is applied; an older answer,
success or failure, is dropped), so an older read can neither resolve nor erase the conflict, nor put an older record
back. Ownership is as before: one mark per card (panel), set only for an accepted request (`onSent`), the outcome and
the 409 note written only on that press's own object; the hook calls `onRefused` only for the current lifetime. The next
save's base is the version of the record the form's basis comes from: after Keep my changes, the newer record's version;
after Use the saved settings, likewise. Unchanged: every other failure (network, 500, the 422s) retires its mark at
settle as in fix pass 9; the hook's list lifecycle; the backend and its 409/422 contract.

**Tests** (`IdentityPanel.conflict409.test.tsx`, 17; the real hook and real panels, the page's rule that a panel is not
rendered while identity assets are off; network calls stood in). Every test checks the form shown (the select, the age
note, the conflict box and its text, the unsaved mark, Save, the error text, as each case needs); 14 of the 17 also
check the save requests actually sent (form and base version); 2b, 4 and 7a check only the form shown and the list's
state, not a request (corrected after the F9-1 re-review: the register said each test checks the request sent; the test
file's own header says the same and is left as reviewed). The cases:
1 the reproduced case (409, the read after it fails, Read again brings v4: C_T kept, a conflict, Keep, next save on v4);
2 the read after the 409 still on its way, a later read brings v4 first, the earlier read then fails; 2b the read after
the 409 overtaken by a later read that answers after the save settled; 3 an older read answering after the newer one;
4 a read of the unchanged v3 resolves nothing, the next v4 still conflicts; 5a Keep and a stored save on v4; 5b Use the
saved settings and a later edit saved on v4; 5c once judged, the 409 is resolved: a later v5 on the clean form is
followed (no false conflict); 6 another card saving while card A's 409 is unresolved; 7a another project; 7b identity
assets off and on; 8a a new save after the unresolved 409 (its own 409 and read judged with the new form); 8b an earlier
project's save refused with 409 late, while the same card's later save is on its way; 9 a network failure, a 500 and a
422 (loop) each followed by a newer record on a clean form (fix pass 9 kept); 10 two Save presses in one turn (F8-2 kept).

**Controls and mutants** (scratch configs outside the repo; the committed code read with `git show f1df6ef1:<path>`, so
neither the commit nor the working tree was altered for the comparison): against the `f1df6ef1` panel and hook, 7 of the
17 fail (1, 2b, 4, 5a, 5b, 5c, 6), each on what the form shows (the select follows v4, or no conflict box); 2 and 3 pass
there (the newer record arrives while the save is still on its way, which fix pass 9 already handled), and 7a–10 pass
there (regression guards). Mutants of the fix: without the settle-time guard for an unresolved 409, 7 fail; without the
panel noting the 409, 7 fail; without the sync retiring a judged 409, 1 fails (5c). The existing identity tests pass
unchanged except the 7 mock-based assertions on `saveRecord`'s arguments in `IdentityPanel.test.tsx`, which now expect
a fifth argument.

**Found by this pass, out of its scope, not fixed: F9-1b** (**Medium** under the owner's rule that a silent loss of an
edit is at least Medium; narrow: it needs a second newer record before the PD chooses). While a conflict over a form that equals its basis is open (the PD changed a
field back during a save, and a newer record v4 was judged as a conflict), a second newer record v5 arriving before the
PD chooses is followed silently: fix pass 5's rule that a form with no edits of its own follows a newer record applies,
because the form equals its basis. A scratch probe on the current code: after v4, the select still shows C_T with the
conflict box; after v5, it shows None, no conflict, nothing unsaved, while the 409 message still says the changes are
kept. **Verified present on the committed baseline `f1df6ef1`** by the F9-1 re-review (there, on the 409 path whose read
succeeds with v4, with v4 arriving while the save is on its way, and with the read bringing v5 then v6: the second
newer record is followed silently, exactly as on the current code). Whether fix pass 8 already had it cannot be
verified: fix pass 8 has no commit of its own (corrected after the F9-1 re-review). The fix makes F9-1b better and never
worse: on the paths the baseline already handled the behaviour is identical; on F9-1's own path the silent loss moves
from the first newer record (F9-1) to the second (F9-1b). Not a stale or older response, so outside F9-1's rule. Live
with both M0 switches off wherever identity assets are on; **must be fixed, or explicitly accepted by the owner, before
any push or deploy.** Recorded for a decision.

**F9-1 re-review (2026-11-23; four AI reviewer agents, read-only, not human reviewers): PASS WITH CONDITIONS.** F9-1
fixed for the first newer record (the reproduced case and the overtaken-read variant show the conflict on v4; Keep and
Use the saved settings lead to a correct next save on v4; `onRefused` correctly scoped, ordered and guarded; no browser
ordering retires the mark early); out-of-order reads and card, project, request and lifetime isolation correct; F8-1,
F8-2, N1, N2, N6 and fix passes 5–7 preserved (312 tests in 12 files; a mutant generalising the 409 rule to every failure
is caught); the baseline and mutant claims above reproduced. Its findings, kept apart:
- F9-1b confirmed on `f1df6ef1`, not made worse (above): **Medium, open** at the time (fixed since in the F9-1b
  targeted fix, with option A, committed locally).
- Low (test gaps, backlog): two mutants of the fix survive the repo tests (caught only by reviewer probes): never
  setting `newerJudged` (one ordering then shows a false conflict after Use the saved settings), and dropping the
  `'stale'` exclusion from the own-save check.
- Informational: no hook-level test of the `onRefused` contract (synchronous, before the read, current lifetime only,
  a throwing callback swallowed); the kept 409 mark also judges an edit made by hand after the refusal (a conflict
  instead of following v4; conservative); an unresolved 409 mark can carry into a new lifetime of the same project
  (p1 → p2 before its list loads → p1; the panel tracks the project, not the lifetime; conservative); test 4's
  unchanged-v3 step is trivially true (its value is the later v4 step).
- Low, pre-existing: a later accepted save replaces the 409 mark; if that save then fails without a record change, the
  next newer record is followed (the 409 message has been replaced by the new failure's text).
- Register corrections R1–R7, applied here and where each statement stood: "fixed" now reads "fixed for the first newer
  record", with F9-1b open on the same path and the 409 message kept on screen; F9-1b added to the push/deploy blockers
  and the switch-off list; a stale "(F9-1, open)" corrected; what the tests check stated exactly; "the read after the
  409 succeeded" now says "with a newer record"; review and commit status updated; F9-1b's history stated as verified
  on `f1df6ef1` only.

**Status:** fixed for the first newer record; locally tested; independently reviewed (PASS WITH CONDITIONS); committed
locally on the owner's instruction as `ec15cc76` (not pushed). F9-1b was open at that commit; see "F9-1b targeted fix"
for its later fix (with option A; independently reviewed, committed locally on top of `ec15cc76`). Feature eligibility
unchanged: nothing is eligible.

## F9-1b targeted fix (S3-005 only; on top of `ec15cc76`; re-reviewed, changed for the owner's option A, re-reviewed again, committed locally)

**What was wrong (F9-1b, recorded by the F9-1 pass, confirmed on `f1df6ef1` and `ec15cc76` by the F9-1 re-review).**
Whether the form follows a newer record or keeps the PD's values was decided afresh at each record, from the values
alone: a form equal to the record it started from (its basis) counted as "no edits" and followed the newer record. The
save's sent mark (fix pass 8, F9-1) overrode that rule only while the mark was in place, and the mark is retired once
the first newer record has been judged with it. So after a change made back during a save (the form then equals its
basis), the conflict box shown at the first newer record (v4) lasted only until the second (v5): the form then
followed v5 silently, while the 409 message still said the changes were kept. Nothing in the form's state recorded that
a conflict was open.

**The fix.** The panel's form state gains `held` (`IdentityPanel.tsx`, `FormState`), separate from the save's sent mark
(which still identifies one request and its values, and is still retired as before): `held` records that a conflict box
has been shown over this form.
- **Set** by the sync when it keeps the PD's form against a record whose version is not the form's basis version (the
  conflict box shows then). This happens on every path that opens a conflict, not only after a 409: an ordinary
  conflict over the PD's edits, a newer record read while the card's save is on its way, a 422 or a network failure
  followed by a newer record (corrected after the F9-1b re-review, which found the register tied it to the 409 path).
- **While set,** the rule "a form with no edits follows a newer record" does not apply, and (option A, below) neither
  does the rule "a form equal to the saved record follows it". A later newer record (v5, v6, …) only becomes the latest
  saved record: the list and the conflict box show it (the box's "saved now" summary), and the PD's form, including
  edits made while the box is open, stays exactly as it is. The box stays on screen while `held` is set (option A).
- **Keep my changes** clears it and sets the form's **basis** to the latest saved record (its values and version); the
  PD's form itself is kept exactly as it is, and the next save sends the whole form on that version. A field changed in
  a newer record therefore goes back to the PD's value when the PD saves (the existing Keep semantic). A newer record
  arriving after Keep and before the save shows the conflict again over the PD's form (fix pass 5's rule for a form
  with edits). (Corrected after the F9-1b re-review: this said "rebases the form on the latest saved record (its values
  and version)", which read as if the record's values were merged into the form; they are not.)
- **Use the saved settings** replaces the form with the latest saved record (values and version) and clears it.
- **A later saved record with the same values as the PD's form** (the base, the age note as the server stores it, the
  face rule on or off): **the owner's decision of 2026-11-23, option A** — the box stays open until the PD chooses; its
  text then says that what is saved now is the same as the PD's settings, gives the summary of the latest saved record
  (`{saved}`, as the ordinary conflict text does, updated as later records arrive), says nothing is lost and asks the
  PD to choose one of the two buttons (`rc3_identity_conflict_same`, Korean and English); either choice leaves nothing
  unsaved. (Corrected after the option-A re-review, I-4: the `{saved}` summary was not mentioned.) (Before option A, such a
  record closed the box and the form followed it; the re-review found that this let a later different record be
  followed silently while the 409 message still said the changes were kept.) The same holds when the PD sets the form
  to the saved values by hand while the box is open: the box stays and says so.
- **What clears it:** Keep my changes and Use the saved settings (the PD's choice); and, without the PD's choice, only
  another project's list (the form is replaced, fix pass 7), the panel unmounting (with the page's own wiring a card's
  panel is not rendered while identity assets are off, so turning them off and on starts a fresh form), and the card's
  own qualifying stored save (`afterOwnSave`, fix pass 8), which starts a fresh basis. A stored save qualifies only when
  the card's sent mark belongs to this project, its outcome is neither a failure nor a 409 refusal, the stored version
  is the sent base version plus one, and the stored values are the values sent; a save from an earlier lifetime of the
  list (another project, or identity assets turned off and on) never touches the current form (the hook's lifetime
  check). (Corrected after the F9-1b re-review: this said the own stored save "cannot happen while the box is open"; it
  can, when a newer record is read before the save's own reply, the N8c / L2 path, and the box then closes on the
  card's own older record.) **After the card's own qualifying stored save has closed the box, later records follow the
  normal sync** (corrected after the option-A re-review, F-2): a form with no edits of its own follows the next newer
  record silently. On the N8c / L2 path the read after the save brings back the newer record that opened the box (the
  server's version check means it was saved on top of the card's own), and the clean form follows it; a Keep pressed
  while the save was still on its way is then lost (D3-2, pre-existing, Low). The code comment at the equality rule in
  `IdentityPanel.tsx` ("only the PD's choice closes it") names less than this list (I-2); the reviewed code is kept as
  reviewed, so that comment is unchanged (backlog). (Corrected after the option-A re-review, I-2: this said "cleared
  without the PD's choice only by" another project's list and the card's own stored save, without the unmount or the
  conditions.)
Card isolation is as before (one form per card's panel); reads out of order are dropped by the hook (only the latest
read asked for is applied), so an older read can neither replace the latest saved record nor clear the box. Not
changed: the hook, the save's sent mark and its retirement (F9-1), the accepted-request bookkeeping (F8-2), the
backend. Changed in what the PD sees (corrected after the re-review, which found "nothing else changed" wrong): on the
non-409 failures (a network failure, a 500, a 422) and on an ordinary conflict, a form equal to its basis is no longer
replaced silently by a second newer record once a conflict box has been shown over it.

**Tests** (`IdentityPanel.sticky.test.tsx`, 23; the real hook and real panels, a panel not rendered while identity assets
are off; network calls stood in; every test checks the form shown and the conflict box, with the saved record it shows,
or its absence; 16 of the 23 also check the save requests sent with their base version (tests 1, 3 and 12a the full
list of requests, the other 13 the last request), all but 6d, 8a, 8b, 8c, 10b, 10d and 11; only 6 of the 23 (1, 2, 6,
8c, 9a, 9b) also check the latest version in the list, although the test file's header says most do: corrected after
the option-A re-review, I-1, the test file kept as reviewed): 1 the reproduced case (v4 conflict, then
v5: C_T kept, the box shows v5); 2 v5, v6, v7 in turn, then Keep on v7; 3 Keep after v5 → base 5; 4 Use the saved
settings after v5 takes v5, a re-read of v5 brings nothing back, a later edit is saved on v5; 5 an age note and the face
rule changed while the box is open survive v5, Keep sends them on v5; 6 (option A) a newer record with the same values
keeps the box open with the "same" text, nothing unsaved, Keep closes it, the next save is on v5; 6b the same closed
with Use the saved settings; 6c a record with the same values, then a different one, before the PD chooses: the box
shows the newest, C_T kept, Keep on v6; 6d the PD sets the form to the saved values while the box is open: the box stays
and says so, a later record is still judged; 7 another card follows and saves on its own record while card A's box
stays open; 8a another project; 8b a resolved conflict, then identity assets off and on; 8c an earlier project's read
answering late during the current project's open conflict; 9a an older read answering after a newer one; 9b the read
after the 409 answering after later reads brought v4 and v5; 10a Keep and a stored save, then a newer record is
followed; 10b Use the saved settings, then a newer record is followed; 10c after Keep, a newer record before the save is
a conflict again; 10d Keep closes the conflict (the PD then sets the form to the saved values; v6 is followed); 11 F9-1's
first-record conflict kept; 12a an ordinary conflict with no save, the edit undone, then v5; 12b a network failure
after a change back with v4 read during the save, then v5; 12c a 422 (a loop) whose read afterwards brings v4, then v5.
F9-1 (`IdentityPanel.conflict409.test.tsx`), F8-1/F8-2 (`.snapshot`, `.concurrency`) and the other identity tests pass
unchanged. Not asserted by any test at the option-A re-review: the ordinary conflict text (RR12-1; asserted since by
tests 13a–13d, "RR12-1 closed" below), the `{saved}` summary inside the same-values text (RR12-2), and the card's own
qualifying stored save clearing an open conflict (RR12-3).

**Controls and mutants** (scratch configs outside the repo; committed code read with `git show`; the panel as first
re-reviewed kept as a hash-checked copy): against the `ec15cc76` panel 16 of the 23 fail; against the panel as first
re-reviewed (before option A) 4 fail (6, 6b, 6c, 6d), exactly the option-A behaviour. Mutants of the current panel: a
record with the same values closing the box again, 3 fail (6, 6b, 6c); the box not shown while `held` (only while the
form differs), 4 fail (6, 6b, 6c, 6d); `held` set only on the 409 path, 3 fail (12a, 12b, 12c: the re-review's T1 gap,
closed). Further mutants on the current panel, run over all nine identity panel test files (150 tests; verified by the
option-A re-review and re-run before the commit): without the `held` check in the follow rule, 15 fail; `held` never
set, 16 fail (all of them in the sticky file); Keep not clearing `held`, 1 fails (10d); Use the saved settings keeping
`held`, 2 fail (sticky 10b and one F9-1 test); the same-values text never shown, 3 fail (6, 6c, 6d); the same-values
text always shown, none failed at `7cebef00` (RR12-1; 4 fail since tests 13a–13d). (Corrected after the option-A
re-review, R-3: this said "the first round's results also stand: … 9 fail; … 9 fail"; those counts were taken on the
first round's 17 tests, before option A, and do not describe the current 23.)

**F9-1b re-review (2026-11-23; four AI reviewer agents, read-only, not human reviewers): PASS WITH CONDITIONS** for
the panel before option A. Technically correct and sticky across successive records (v5 to v8, edits kept, older reads
dropped, StrictMode the same); Keep keeps the draft and moves only the basis; Use the saved settings takes the latest
record; card, project and lifetime isolation hold; F9-1, F8-1, F8-2, N1, N2, N6 and fix passes 5–7 preserved (329 tests);
every baseline and mutant count reproduced. Conditions and findings, kept apart:
- EQ-1 (Medium, product decision): a record with the same values closed an open conflict without the PD's choice,
  against the owner's acceptance text; EQ-2 (consequence): a later different record was then followed silently while
  the 409 message said the changes were kept. **Decided by the owner on 2026-11-23: option A; implemented here.**
- T1 (Low, test gap): `held` was tested only on the 409 path. **Closed here** (tests 12a–12c).
- Register corrections D1 (the non-409 paths changed too), D2 (Keep moves only the basis), D3 (the equality decision
  not in the decisions table), D4 (the own stored save can happen while the box is open), and the code comment that
  said only the PD's choice closes the box (EQ-4). **Corrected here** (this section, the decisions table, the comment).
- Open, Low (backlog): T2 (still open after the option-A re-review, as RR12-3), no test pins that the card's own stored
  save clears `held` (a mutant keeping it passes);
  R2, pressing Use the saved settings while the card's own save is still on its way leaves the save's mark in place, so
  the read after its 409 can show a conflict over the record the PD just accepted (rare; now it stays until the PD
  chooses); the 409 message (N4) stays on screen while the box is open and after the PD's choice.
- Informational: the comparison is on values only (an older record with the same values would set an older basis; not
  reachable through the hook while the box is open); the age note is compared even while its field is hidden (no base);
  trailing spaces and constraint notes the PD cannot edit take the saved values; with a wiring that kept the panel
  mounted while identity assets are off, an open box would survive off and on (not the page's wiring).

**Option A re-review (2026-11-23; four AI reviewer agents, read-only, not human reviewers; the implementer coordinated
and re-ran the key findings): PASS WITH CONDITIONS**, no code blocker for a local commit. Confirmed: no path closes an
open box on value equality alone (records equal to the basis, to the draft, after trimming the age note, with the face
rule on or off, a cleared base; the version judged apart from the values); the EQ-2 chain (a record with the same
values, then a different one) prevented on every path probed (background reads, "Read again", the read after a 409, a
save still on its way, a network failure, another card's read); the new text shown only while the box is open over a
form equal to the saved record, `{saved}` filled from the latest record in both languages, the CSV row and the
generated file correct (byte-identical to the generator's output); Keep and Use as described (v5, v7, v8); the non-409
paths, with no false conflict after a failed save that found no newer record (F8-1); F9-1, F8-1, F8-2, N1, N2, N6 and
fix passes 5–7 preserved (335 of 335 identity tests in 13 files); every count in this section reproduced; full suite 2
of 2 runs (288 files, 5,133 tests); TypeScript, ESLint and the translation check clean. Findings, kept apart (none
fixed in this commit):
- RR12-1 (test gap; Low to Medium, the reviewers split): no test asserts the ordinary conflict text; a panel that
  always showed the same-values text ("Nothing is lost") over a form that differs passes all 150 panel tests.
  Recommended before a push; not a local-commit blocker. **Closed after the commit by tests 13a–13d ("RR12-1 closed"
  below; committed locally, not independently reviewed).**
- RR12-2 (test gap, Low): the `{saved}` summary inside the same-values text is not asserted (a mutant blanking it
  passes).
- RR12-3 (test gap, Low; T2 above): no test pins that the card's own qualifying stored save clears an open conflict;
  two mutants survive (one keeps the box after that save, one shows a false same-values box over it). Low: neither
  loses data (the server's version check still refuses a stale write).
- F-1 (Low, pre-existing, the same on `ec15cc76`; separate from option A and not extended to it, on the owner's
  instruction of 2026-11-23; open): after a 409, if the first newer record already has the form's values, no box ever
  opens; the form follows that record and later records normally, while the 409 message still says the changes are
  kept (N4). Nothing of the PD's is lost at that record (it holds the PD's values).
- F-2 (register; corrected above, "What clears it"): after the card's own qualifying stored save closes the box, later
  records follow the normal sync.
- R2 confirmed (D3-1, Low): Use the saved settings while the card's own save is on its way, then its 409 and a re-read
  bringing a newer record: a conflict box over the record the PD just accepted, which since F9-1b stays until the PD
  chooses (on `ec15cc76` a later record was followed).
- D3-2 (Low, pre-existing, the N8c / L2 family): the card's own older save reply briefly puts the list back over a newer
  record; a Keep pressed in that window is lost and the form ends clean on the newer record.
- N4 (Low, open): the 409 message points "below" to a box shown above it and stays on screen after Keep or Use.
- Informational: the comparison sees the age note while its field is hidden (it errs towards showing a conflict) and
  ignores the face rule's note (this page never sets it); a list back at the basis version hides the box while `held`
  stays set (F-4; unreachable while versions only go up); the basis-version condition on setting `held` is not pinned
  by a test (practically equivalent without it).
- Wording concerns (not defects; the copy is unchanged): "Keep my changes" reads oddly when nothing differs; "to
  continue" does not say what continuing unlocks; "사라진 내용은 없으니" may read more naturally than "잃은 내용은
  없으니"; "(in another tab, or by someone else)" can be wrong when the newer record is the PD's own save whose reply was
  lost (copied from the existing text).
- Register corrections R-1 (the S3-005 row), R-2 (one list of push requirements), R-3 (the mutant counts), I-1 (the
  latest version checked by 6 of 23 tests), I-2 (what clears `held`), I-4 (`{saved}` in the new text) and F-2: **made
  here**, each where the statement stood.
- Process: two of the reviewer agents ran a Python command against the review's rule (a no-op and a version check); no
  file was touched, and the repository was verified unchanged after the review.

**Status:** fixed (including the owner's option A); independently re-reviewed before option A and with it (both PASS
WITH CONDITIONS); committed **locally** on top of `ec15cc76` with this register, on the owner's instruction of
2026-11-23 (not pushed). The register corrections made after the option-A re-review are not themselves re-reviewed.
The test gaps RR12-1 to RR12-3 and F-1 were open at that commit; RR12-1 is closed since (below), RR12-2, RR12-3 and F-1
stay open. Feature eligibility unchanged: nothing is eligible.

**RR12-1 closed (2026-11-23; committed locally on top of `7cebef00`, not independently reviewed).** Four tests at the end
of `IdentityPanel.sticky.test.tsx` (now 27 tests; the real hook and real panels, network calls stood in). They read the
box's words from the screen: its text is split around `{saved}` into the fixed words of the ordinary text
(`rc3_identity_conflict`) or the same-values text (`rc3_identity_conflict_same`) and the summary between them; `held` is
never inspected.
- 13a, an ordinary conflict with no save (an edit, then v4 and v5 that differ from the form): the ordinary text with the
  summary of v4, then of v5 (the latest record), never the same-values text; the PD's choice kept; both buttons on
  screen, labelled and enabled.
- 13b, after a 409 (the F9-1 conflict): the ordinary text with v4's summary; then v5 with the form's values: the
  same-values text and not the ordinary text's closing words; nothing unsaved; both buttons.
- 13c, switching both ways with no stale text: same-values (v5) → ordinary with v6's summary (the PD's base, age note
  and face rule unchanged) → same-values (v7) → ordinary with v7's summary after the PD types an age note → same-values
  after the PD clears it.
- 13d, the same in English (`language_override` set to `en`): ordinary with v4's summary → same-values → ordinary with
  v6's summary.
The summary inside the same-values text is deliberately not asserted (RR12-2 stays open). Command:
`node_modules/.bin/vitest run --config <scratch config, cache outside the repo>
src/components/Mithril/Rc3Script/components/IdentityPanel.sticky.test.tsx`: 27 of 27 passed. Mutants of the panel (a
scratch copy swapped in; all nine identity panel test files, 154 tests): always the same-values text (the RR12-1
regression) 4 fail (13a–13d); never the same-values text 6 fail (6, 6c, 6d, 13b–13d); the two texts swapped 7 fail; the
ordinary text without its summary 46 fail; the same-values text without its summary none fail (RR12-2); the unchanged
panel 154 of 154. Also: the 13 identity and regression files 339 of 339; full suite 2 of 2 runs (288 files, 5,137
tests); TypeScript, ESLint on the test file and the translation check clean. No production, hook, backend or
translation file changed. RR12-2 and RR12-3 stay open (Low backlog); F-1 and N4 unchanged.

## Step 3 page wiring (T6; tests only; added after `9797597c`; independently reviewed, corrected after the review; committed locally in `c20f7a8f`)

**What was missing (T6).** `Rc3Steps.test.tsx` renders the real sheets step but replaces `useRc3Identity` with an
out-of-date stand-in (no `listState`, `listProject`, `lastSaved` or `reload`), and the identity panel and hook tests
render the real hook and panels through a stand-in page. No test ran the real step with the real hook and panels.

**The test file:** `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.identity.test.tsx`, 14 tests. Nothing else
in the repo changed (no production, hook, backend, translation or switch file; `Rc3Steps.test.tsx` unchanged).
- **What it is: a Step 3 composition test, not a studio-shell test.** Real: the sheets step (`Rc3SheetsStep.tsx`),
  placed directly as the child of the real project loader (`MithrilProjectLoader.tsx`), under the real
  `ProjectProvider` and `LanguageProvider`; `useRc3Step`; `useRc3Config` (the config read from `/api/rc3-config`,
  kept for the page load); `useRc3Identity`; every identity panel; the identity client (`rc3Identity.ts`), so request
  URLs, methods, the JSON header and bodies are the real ones.
- **Not rendered: the studio shell.** In the studio the loader's child is `<Mithril />` (`Mithril.tsx`): its
  providers (`CostProvider`, `StageSidebarProvider`, `MithrilProvider`), the hydration gate and `MithrilContent`,
  which renders the step as `StageComponent` in a desktop or a mobile tree, with the stage rail and its locks; around
  it `MithrilAuthGate`. None of this is rendered. The test's wrapper swaps the step for another stage's placeholder in
  place of the shell's stage switch.
- Stand-ins: `fetch` (each request recorded and held until the test answers it, fails or delays it; any request other
  than the config and the identity API fails the test, and so does an identity request no test step handled); the
  studio's app context (`useMithril`), sign-in (`useMithrilAuth`) and router; the loader's project read (`getProject`,
  Firestore); the Firestore-backed hooks that give the step its sheet rows, run and style profile (`useRc3Sheets`,
  `useRc3Upstream`, `useRc3StyleProfile`, `useRc3VoiceProfiles`); the voice cast and room review panels (as
  `Rc3Steps.test.tsx` does). The `useRc3Sheets` stand-in has its rows at mount (the real hook starts with none and
  fills them later), and its `draw` is a stand-in (the real one reads the identity list for a variant's anchor).
- Both M0 switches stay off: every config the tests serve has `step3Foundation` and `step3SheetPromptGuard` false
  (set after any per-test values, so no test can turn them on). Identity assets are a separate setting
  (`rc3_identity_assets_enabled`, `identityAssets` in the config), turned on and off per test through that config.

**What the step does (read from the code; the tests hold the step-level parts, the shell's are read only):**
- The switches are read once per page load. Each mount of the step starts with no config (identity assets off: no
  identity request, no panel) and turns them on when the config arrives; within one mount they never turn off again.
  On the real page, identity assets go from on to off only with a new page load, which mounts a new step, hook and
  panels; never under a mounted panel.
- One identity hook serves every card of the step. A card's panel is rendered only for a character card with a sheet
  entry, while identity assets are on, and shows nothing until a list has been read. Two of these gates decide what
  is seen: the sheet-entry gate and the character-only gate (place and prop cards have sheet entries too). The step's
  identity-assets check on the panel (`Rc3SheetsStep.tsx:469`; the container's at `:455`) is redundant on the real
  page: the panel draws nothing until a list has been read (`IdentityPanel.tsx:237`), and the hook reads none while
  identity assets are off. Only drawn characters are offered as a base. The list is read again when a character's
  sheet image changes (the refresh key), not for a place or a prop.
- Stage switch: `Mithril.tsx` renders the current stage's component with no `key`, so leaving Step 3 for another stage
  and coming back mounts a new step (new hook, new panels), and the config is not read again in that page load. The
  tests reproduce this with their wrapper, not with `Mithril.tsx`. The studio also remounts the step when the window
  crosses the 768 px desktop/mobile breakpoint (`useIsDesktop`, `Mithril.tsx:187-202`); not tested.
- Another project: the UI opens a project from another page (the project list, a new project, the home page,
  quickstart), so the whole studio, loader included, is unmounted and the step mounts fresh on the new page. Test G
  simulates a different path: an in-place `?project=` change while the studio stays on screen (Next keeps the page
  mounted then; no control does this today). There the loader shows its loading screen in place of the step while it
  reads the project, so the step remounts, but only because the read takes time: in an AI reviewer's experiment the
  step stayed mounted and saw the new project in place when the project read had already finished and the change was
  rendered synchronously (`flushSync`); then only the hook's own guards keep the projects apart.
- The hook's guards, seen from the page: the scope reset runs on each mount when the config arrives (from no project
  to this project), with nothing to clear (a scratch copy that throws there fails 11 of 14 tests). Its switch from
  one project to another and a failed generation check are not reached through any control exercised here (a copy
  that throws on a project switch passes 14 of 14); a reviewer found one edge case that could reach the switch for one
  commit (below). The check that drops an older read's answer (`asked`) changes outcomes here (F, F2). The hook and
  panel tests cover every guard directly.

**Scenarios** (each checks the forms and conflict boxes shown and the exact identity requests sent):
- A, first load: the loader's loading screen, then the step; no request before the project is known; one config read;
  no identity read and no panel until the config arrives; no panel while the list is on its way; then the saved record
  on each character card with an entry (four cards) and no identity panel anywhere else: not on the character card
  without an entry, the place card or the prop card (both on the page with entries of their own; the check counts
  every identity panel on the page); only drawn characters offered as a base; crop tools only on a drawn card; no "No
  look stated" mark and no versions block (both switches off); a prop redrawn reads nothing, a character redrawn reads
  the list once.
- B1, identity assets on, then off, then on, one page load each: off, no panel and no identity request while the rest
  of the step works; on again, a fresh form from the saved record (the earlier draft gone).
- B2, leaving Step 3 with a save on its way and coming back (through the wrapper): a new hook and panels, the config
  not read again, the draft gone. The earlier visit's save then lands: the new visit's form, conflict box, unsaved
  mark, error and stale note do not change. The earlier hook's extra read (N5) is allowed but not required: if it is
  made it is answered with the newer record, which the new visit's untouched form would follow if it reached it; the
  expected request log has it or not, as it happened. The new visit learns the newer record with its own next read.
- C1, Save: the request (`PUT /api/rc3-identity/record`, JSON, the whole form and the base version); Save disabled while
  it runs; the stored record (the server's cleaned age note) shown at once, before the read after it; the next save
  based on the stored version. C2: a 500 shows its message on that card only and keeps the form; no read follows.
- D, the F9-1 path: edit, Save, change back while it runs, 409 (the proxy's real body:
  `{"error":"RECORD_CHANGED","code":"record_changed"}`), the read after it lost, Read again brings v4: the PD's form
  kept, the ordinary conflict text with v4's summary, both choices, Save blocked.
- E, from D: a background read brings v5 with the form's values (the same-values text, nothing unsaved, both choices),
  then v6 that differs (the ordinary text with v6's summary); the form never changes; Keep, and Save sends the whole
  form on v6. The full request log.
- F, from D: three background reads, the first held back; v5, then v6 shown in the box; Use the saved settings takes
  v6 and closes the box; the held read then answers with v4 and changes nothing; the next save is based on v6. The full
  request log.
- F2, from D: a background read held back, a later one answers v5; the held read then fails: no stale note (the list
  shown is the latest read), the box still names v5, the form unchanged. The full request log.
- G, from D, the simulated in-place `?project=` change, with another card's save and a background read of project A on
  their way: the loader's loading screen replaces the step; B's step shows B's records only, with no box, unsaved mark,
  error or stale note. A's save and A's background read then answer; A's hook's extra read (N5) is allowed, not
  required, and answered if made; none of it changes B's forms, boxes, unsaved marks, errors or stale notes; a save on
  B sends B's project and version. The config is read once in all. The full request log.
- H1, identity assets off: Draw goes to the sheets hook with its row; the kind tabs and the entry list work; no panel,
  no identity request. H2, the config read fails (500): the same. H3, RC3 off: the step says so; no identity request.
  H4, no approved script: the step points to Step 2 (the button goes to stage 40); no card; the list is still read once.

**Results** (2026-11-23, after the review's corrections; every run inside `sandbox-exec` with the network denied,
writes allowed only in a scratch folder, credential and `.env` files unreadable, an empty environment; vitest's cache
in the scratch folder): the new file 14 of 14, three runs; B2 and G 2 of 2 on the current code, and 2 of 2 with N5
fixed in a scratch copy of the hook, by each of two different fixes (the lifetime moved on at unmount; no read after
unmount); `Rc3Steps.test.tsx` 50 of 50; the 13 identity and regression files 339 of 339, and 353 of 353 with the new
file; full suite one run (289 files, 5,151 tests); TypeScript, ESLint on the new file and the translation check clean.
Before the corrections: 13 tests, 352 of 352 with the 13 files, full suite 2 of 2 runs (289 files, 5,150 tests).

**Controls** (scratch copies swapped in by a scratch Vite plugin; no repo file changed; unchanged copies of the step,
hook, loader and config hook pass 14 of 14):
- the identity hook replaced with the old stand-in of `Rc3Steps.test.tsx`: 11 fail (all but H1–H3); the identity
  panel taken out of the step: 10 fail (all but H1–H4); the hook told identity assets are on whatever the config says:
  4 fail (A, B1, H1, H2);
- the character-only gate removed (place and prop cards get panels): 10 fail, A among them at its check of every
  identity panel on the page (the others at the same check in their setup);
- undrawn characters offered as a base too: A fails; the refresh key built from every row: A fails; every card treated
  as drawn: A fails;
- the hook's check that drops an older read's answer removed: on a successful read, F fails; on a failed read, F2 fails;
- the config read on every mount: B2 and G fail (the second config read is never answered);
- the loader keeping the step mounted while it loads another project: G fails (its loading-screen check);
- N5 fixed, by each of the two scratch fixes above: 14 of 14 pass (B2 and G do not require the extra read).
- Survivors: the step's identity-assets check on the panel removed (`Rc3SheetsStep.tsx:469`): 14 of 14 (redundant,
  above; with the container's at `:455` removed too, a reviewer read that each character card then gets an empty
  bordered strip while the voice bible is off; not run); the hook's scope reset, generation check and successful-read
  `asked` check removed together: only F fails (in G the loader's remount keeps the projects apart).
- A scratch copy of G without its loading-screen check passes against the unchanged code, the loader mutant alone and
  the guard mutant alone; it fails at its checks of B's forms (project A's values in B's form) when the loader mutant is
  combined with all three hook guards removed, with the scope reset alone removed, or with the generation check alone
  removed.

**Independent review (2026-11-23; four AI reviewer agents, read-only, not human reviewers, each in its own sandboxed
scratch folder; the implementer coordinated and re-ran the key findings): PASS WITH CONDITIONS.** Confirmed: the
step, hook, panels, client and loader are real and none is mocked; the stand-ins are external dependencies or panels
unrelated to identity; every mutation claim reproduced; every count matched; no test contradicts F9-1, F9-1b option
A, RR12-1, F8-1, F8-2, N1, N2, N6 or fix passes 5–7. The conditions, and what this pass did (corrections by the
implementer after the review, not re-reviewed):
- B2 and G required N5's extra read (Medium): narrowed; they pass with N5 as it is and with N5 fixed.
- The character-only gate was not asserted while the register and a test comment said the gates were (Medium):
  asserted in A; its removal now fails A.
- Register overclaims (the studio shell; the project-change path; "not reached" for the hook's guards; the
  identity-assets check named as the panel's own; "closed" for uncommitted work; N5 in the "not tested" list):
  corrected in this section, T6, the gaps table and the push list.
- The backend pytest statements were stale: corrected (section "How the free checks were run" and the rows).
- Optional items, all made: the proxy's real 409 body; exact request logs in D, E, F and G; the late failed read (F2);
  every identity request must be handled by a test step; the unused `panel` helper removed.

**Observations (no production code changed; reported, not fixed):**
- N5 (Low, open, seventh re-review) occurs in this composition: a save that finishes after the step unmounted makes
  its hook read the earlier project's list once more; nothing is shown. B2 and G check that such late work cannot
  change the current page, and do not require the extra read. N5 is not fixed.
- The step reads the identity list once even when no approved script shows any card (H4). Informational.
- The step's identity-assets check on the panel is redundant on the real page (the survivor above). Informational.
- Outside identity code, pre-existing (read by a reviewer, not run): `useGuidedDesign.ts:466-467` and the rename flow
  (`RenameProjectModal.tsx:115` → `MithrilHeader.tsx:80`) call `setCurrentProject` from a closure after an `await`.
  One that lands after another project was opened would change `currentProjectId` under a mounted step for one commit
  (the hook then switches projects in place) before the loader reloads. Informational.

**What this establishes:** the real step, hook and panels work together as the panel tests assumed: the sheet-entry
and character-only gates, the drawn-only base list, `drawn`, the refresh key, the config lifecycle, a new step after
the wrapper's stage switch and after the simulated project change, the Save request, the 409 and Read again path, the
open conflict over later records (option A), Keep, Use the saved settings, and an older read answering late with a
record or failing.

**What it does not establish:** the full studio shell (`Mithril.tsx`, its providers, `MithrilContent`,
`StageComponent`, the desktop/mobile trees, the stage rail); the viewport remount at 768 px; the real route-change path
by which the UI opens another project; sheet rows arriving after mount (the stand-in has them at mount; a reviewer's
probe showed the real step then reads the list twice on first load, harmlessly); the sheets hook's identity read
before a character Draw (`fetchRc3Identity` and `variantAnchor` in `useRc3Sheets`), and the Draw request body; a late
refusal (a 409 or 500 reaching the earlier hook); a late answer while the new page has an edited draft; a real server
or the Next.js proxy (the proxy has its own test); real Firestore or an emulator; browser timing (React Testing
Library's `act` flushes effects at once; N3); English (the panel tests cover it, 13d).

**Status:** the page-wiring tests are committed in `c20f7a8f` (pushed 2026-11-23), 14 of 14. Independently reviewed
on 2026-11-23 by AI reviewer agents: PASS WITH CONDITIONS; the conditions were addressed in the corrections pass,
which has not been re-reviewed. T6 (test coverage of the real Step 3 composition) is closed by that commit; full
studio-shell integration is not tested and is not claimed, and the limits listed above stand. Feature eligibility
unchanged: nothing is eligible. RR12-2, RR12-3, F-1, N4, N5, D3-1, D3-2 and the rest of the backlog are unchanged.

## The guard's rules (S3-004 b; fix pass 4, then CP4.1 and suggest only (CP4.2) in `c0f63388`, merged as `8db3249c`; off)

A removal needs a whole clause that is confidently independent; when in doubt the text stays. A removable clause stays
when the last word before it leans on it (a Korean connective ending; a syllable whose final consonant is ㄴ or ㄹ, found
by Hangul decomposition; a case particle; an English word that cannot end a phrase), when its own last word leans on
the clause after it, or when the next clause starts with a conjunction or a relative word. A word ending in a
single-word look noun (흑발, 눈, 얼굴) leans on nothing; a sentence stop ends any leaning. An unclosed quotation or
bracket, or a stray closing bracket, leaves the description unchanged. Between kept clauses the strongest separator
stays (line break > sentence stop > semicolon > comma); the last kept clause takes the description's ending without
list separators or a second full stop; a kept text that would newly end in "!", "?" or "…" leaves the description
unchanged. The notice beside Draw lists exactly the clauses left out, says the rules can be wrong, and is not shown
for an edited prompt (sent as typed). The fourth re-review found the dependency shapes these rules miss (see the S3-004 b
row); CP4.1 and the S3-004 b fix pass fix the listed ones (the row lists what is still open).

Since `8db3249c` (the merge of `c0f63388`), this branch's code has the fix pass 4 rules above with the changes below.

S3-004b CP4.1 (`c0f63388`): a scene setting governs every clause after it (never suggested while anything kept follows
it; nothing after a kept setting is suggested); `a`/`an` are not connectors and a personality word before an English
look noun phrase past a comma stays (`guard.bodyNounsEn`, `guard.visualModifierSetsEn` → `faceWordsEn`); leaning words
(`guard.leaningWordsKo`, `guard.leaningStartsEn`) keep what follows; a double quote opens a quotation after a word too;
CRLF stays whole; a kept clause keeps its own sentence stop; a hidden-face rule is suggested only with the constraint
saved (O-12). CP4.2: the result is a suggestion, never applied to a request by the guard. The notice beside Draw
described above is replaced by that suggestion (`LookSuggestion`), shown on the card.

S3-004b fix pass (`3d27a779`, 2026-11-24). **B2:** an English personality clause that opens a run of clauses joined
by commas only (a final "and" or "or" allowed, as in an Oxford comma) keeps itself when the run ends in a look phrase:
a phrase of at least two words that `lookOf` reads as a look or, only where `lookOf` reads nothing, that the guard's
existing `bodyNounsEn` / `visualModifierSetsEn` lists catch. One-word items may continue a run; a Korean clause never
opens one. No vocabulary was added (`honest, open expression` still suggests leaving out `honest`). **OD-1** (the
owner's decision of 2026-11-24, option b): a clause found by the scene-setting phrases is never suggested when a kept
clause comes before it on the same line; a line break (`\n`, `\r\n` or a lone `\r`) ends the line; this holds also for
a hidden-face rule that carries a setting (review finding A1). Leading settings (H1) are unchanged. The CP0 positive
control is now `검은 머리, 소심한 성격, 꿈속의 모습.` → `검은 머리, 꿈속의 모습.`; `She has white wings, in a dream` and
`은발에 날개, 꿈속의 모습` stay whole. **B1** is in the sheets hook, not in these rules (the S3-004 b row).

## Changes visible with the Step 3 switches OFF (complete list, after fix pass 9; items 6 to 9 added with CP1.1 to CP1.4, item 10 with the S3-005 final quality pass, item 11 with S3-007, item 12 with S3-007 R-M1 and R-M3, item 13 with S3-006, item 14 with the M0 close-out pass, item 15 with the identity save's contention fix)

**Request path.** Items 1 to 5: no code path changes how a request to a model is built (item 6, CP1.1, does, in the
cases it describes; so do items 8, 9 and 10, CP1.3, CP1.4 and the S3-005 final quality pass, in the narrower cases they describe; item 7, CP1.2, does
not); only the 202 sheet-request texts are
confirmed byte-identical to the pre-M0 baseline (request-text compatibility only, see S3-008). **Stored data.** The save
changes (item 2) change what can be stored: a new link that would make a loop is refused, an unchanged base with no
drawn sheet is now kept instead of refusing the whole save, and a stale form writes nothing. The stored identity records
are read later by Draw on the sheets page (the variant anchor, identity assets on) and by the keyframe and clip
workers, so a later request can differ because the stored data differs, although no request builder changed.
Everything else below differs from the pre-M0 code with both switches off. The identity items (1, 2) need identity
assets on, which the quality profiles `rc3.v2` and later turn on.

1. **The identity panel** (identity assets on, with or without the Step 3 switch):
   - the wording of every link state (saved, a new choice, a new choice beside a saved link, being removed, a saved
     base with no sheet here, a stored loop, a new loop) and of the refusals;
   - a disabled entry in the list that shows a saved or chosen base the list cannot offer, never "None";
   - bases whose saved links lead back to the card are left out of the list (with no note saying why);
   - Save is disabled for a new link that would loop, a new base with no sheet here, and while the form conflicts with
     a newer saved record (the "saved again since" box);
   - Save sends the form's version;
   - the age note counts as changed only when it differs once trimmed (as the server stores it), so a change of
     spaces alone no longer enables Save (before M0 it did);
   - after a refused save the list is read again (one extra `GET /rc3-identity` per refusal);
   - fix pass 6: the identity panel stays on screen while the list is re-read after a sheet change, and after a failed
     re-read it keeps showing the last list read (before M0 it disappeared until the read answered, and after a failed
     read until the next sheet change); an older read answering late is ignored; the list is cleared when the project
     changes or identity assets are turned off. Consequence until fix pass 7: after a stored save whose next read
     failed, the panel showed the old record as saved and the change as unsaved, and a second Save got a 409;
   - fix pass 7: the record a save stored is shown at once from the save's reply; a failed read shows a note ("Saved.
     The list could not be read again …" on the card just saved, otherwise "… could not be read again just now …")
     with a "Read again" button (no automatic retry); edits during one's own save no longer raise the conflict box; an
     action (a save, a crop cut or a crop decision) that finishes after the project or identity assets changed shows
     nothing (no record, error or re-read); changing project or identity assets clears the running and failed marks;
     no form is carried into another project's list;
   - fix pass 8: an edit made while the card's own save is on its way stays an unsaved draft on the stored version,
     field by field, also a change back to the value saved before (before M0, and until fix pass 8 for such a change
     back, it was replaced by the stored record); a newer record from elsewhere that arrives while the card's save is on
     its way, or with its failure (the read after a 409), shows the conflict box instead of replacing the form
     (corrected after the eighth re-review: in fix pass 8 the save's mark then lasted until the next record arrived, not
     only "until the outcome is known", so after a failed save one later record raised a false conflict on a clean form;
     fix pass 9: the mark is retired in the render after the save settles, see the fix pass 9 section); each card has its
     own busy mark: a card's buttons stay disabled until its own action (save, crop cut or crop decision) finishes,
     whatever other cards do, and a card's second action is not sent while its first runs, silently (before M0 the last
     action to start held the only mark, so another card's action finishing, or starting, re-enabled a card whose action
     was still running);
   - fix pass 9: after a failed save whose failure brings no record change, a clean form follows a newer record again
     and a dirty form shows the conflict box (as before fix pass 8); a second Save press in the same turn records nothing;
     **and (F9-1, fix pass 9 only) after a 409 whose read afterwards fails or is overtaken, a change made back during
     the save was silently replaced by the next newer record, with the 409 message still saying the changes are kept
     (fix pass 8 showed the conflict box there);**
   - F9-1 targeted fix (independently reviewed, committed locally): after a 409 whose read afterwards fails or is
     overtaken, the form keeps what the PD had (even a change back to the value saved before), and the next record
     newer than the save's base (a "Read again", a background read) shows the conflict box over it; a read that brings
     the unchanged base version changes nothing; other failures behave as in fix pass 9;
   - **F9-1b (Medium), with both switches off, in `ec15cc76`:** while that conflict box over a changed-back form is
     open, a second newer record arriving before the PD chooses replaces the PD's change silently (no conflict box,
     nothing unsaved), while the 409 message still says the changes are kept;
   - F9-1b targeted fix (with option A; independently reviewed, committed locally): once a conflict box has been shown over
     the PD's form, on any path (after a 409, a failed save or an ordinary conflict), it stays open over later newer
     records until the PD chooses Keep my changes or Use the saved settings; the box shows, and the choice works
     against, the latest saved record; when a later record has the same values as the PD's form, or the PD sets the
     form to the saved values, the box stays and says that what is saved is the same (with the latest saved record's
     summary) and nothing is lost (new text, Korean and English); Keep keeps the PD's form and moves only its basis to
     the latest record; besides the PD's choice, only another project's list, the panel unmounting or the card's own
     qualifying stored save closes the box, and later records then follow the normal sync;
   - one commit with the form from before the list arrived (N3): on first load the conflict box and "unsaved" can show
     for one frame (before M0, "unsaved" only), and when the card's own save is stored with edits made during it the
     conflict box can show for one frame before the sync.
   Fix pass 4's extra read before each save is removed, its lost edits after a failed save are fixed, and its blocked
   saves on a card whose stored links loop are fixed (fix pass 5); the reset while the list re-loads is fixed (fix pass 6);
   the stored-save display and the action lifetimes are fixed (fix pass 7); edits during one's own save and the shared
   busy mark are fixed (fix pass 8); the false conflict after a failed save and the mark replaced by a refused press are
   fixed (fix pass 9).
2. **`PUT /rc3-identity/record`**: one transaction that reads the project's guard and every identity record; it writes
   the record and the guard document (`rc3IdentityLinks/guard`, a new collection, one document per project). New
   refusals: 422 `INHERITS_FROM_LOOP` for a new or changed link, 409 `record_changed` for a stale form (only when the
   caller sends `base_version`). An unchanged base without a drawn sheet is now kept (before M0 the whole save was
   refused with `INHERITS_FROM_UNKNOWN`). The page's proxy forwards `base_version`. Two saves of one card at the same
   time no longer drop an entry from its decision history (the transaction reads the stored trail before adding to it;
   before M0 a plain read-then-write could lose one). The reply is the stored record, which the page now shows (fix
   pass 7); the reply itself did not change.
3. **Two new config keys, both false.** `GET /rc3-approvals/config` returns `step3Foundation: false` and
   `step3SheetPromptGuard: false`.
4. **The environment record.** `rc3_env_config.recorded_keys` records every scalar `rc3_*` setting, so a stage document's
   `envConfig` now carries `rc3_step3_foundation_enabled: false` and `rc3_step3_sheet_prompt_guard_enabled: false`, and
   its digest differs from one written before M0. A job compared with a stage written before M0 records
   `sameAsStage: false` and these two keys in its `diff` (`rc3_env_config.py:127-134`). Nothing in the backend or the
   page reads `sameAsStage`, the `diff` or the digest (draw evidence only copies them).
5. **The page bundle and one fetch.** `sheetLook.ts` and the look-term file are part of the sheets page and their
   patterns are compiled when it loads, switches on or off: about 24.5 KB of JSON and 20.5 KB of TypeScript before
   minification; 301 of 311 look entries compile to lookbehind patterns (measured by the fifth re-review, not by a
   build). `useRc3SheetDocs` reads the server config (one cached config request per page load, plus one re-render when
   it answers, in every component that uses it).
6. **A sheet Draw made before the server config or the genre arrived (CP1.1, `140d3438`; pushed 2026-11-23).** Draw now
   reads the config and the genre the page has at the click, not those of the render that made
   `draw`. With identity assets on, a linked variant drawn after a late config now gets the identity-list read, the
   variant anchor (the base's face crop, or its whole sheet without usable crops), the same-person sentence and the
   text-free wording, which it silently missed before; in any project, a genre changed while the step is open is now
   sent. This **changes the drawing request** in those cases (owner decision O-1, option A). A Draw made after the
   config and genre were known sends a byte-identical request to before (an independent reviewer's comparison over 36
   scenarios). Section "CP1.1: the stale-config Draw fix".
7. **What a linked character's card shows (CP1.2, `2c643516`; pushed 2026-11-23).** Wherever identity
   assets are on, a linked character's card shows, before Edit is opened, whose identity the next drawing follows and
   which picture is sent (the base's face crop, or its whole sheet "sent instead"); the prompt box shows the
   identity clause, and the same-person sentence Draw adds is shown under it. The Draw request is unchanged: one
   builder now makes it for the card and for Draw, and a reviewer's comparison over 20,000 generated cases found it
   identical to before.
8. **The card and Draw on one identity list; a reference not used is said (CP1.3, `ff0c0a96`; pushed 2026-11-23).**
   Wherever identity assets are on: Draw sends what the card shows, from the list the page holds, without
   reading it again; this **changes the drawing request** only when the server's list changed after the page read it
   (a re-read on its way, or one that failed, which the card then says). With no list on the page, Draw reads it at
   the click, as before. Character cards say when the link is being checked, could not be checked or read, or points
   to a base with no drawn sheet, and after a Draw what it went with or without; the identity reference is the
   first reference tile, and an upload the four-image limit leaves out is marked "Not sent" (no upload is removed;
   the limit and the order are unchanged). New and reworded copy: the identity panel's saved-link hint and its
   saved-link-with-no-sheet line, and the order hint.
9. **An edit in progress in the prompt box (CP1.4, `0a43e487`; pushed 2026-11-23).** In any project: the
   prompt box is no longer rebuilt while the PD is typing in it when what it shows changes (the identity list
   arriving, which adds the identity clause). Before, the text being typed was replaced and lost; now it is saved
   when the PD leaves the box, compared with what the box showed when the edit began, and sent as their edit.
10. **Draw during an identity refresh; the card's linking copy (S3-005 final quality pass, `7edd4f25`; committed
   2026-11-24 and pushed with `f219eb98`, see "Local commit, push and deploy").** Wherever identity assets are on: Draw no longer sends the list on screen while
   a read or an identity action of it is still running; it waits for them (joining the same request, never asking
   twice) and sends what they confirm. A list whose last read failed is read once more at the press; if that fails
   too, the drawing goes without the identity reference, where CP1.3 sent the last list read ('stale'). This
   **changes the drawing request** in those cases only; a Draw of a confirmed list the card already showed sends
   what it sent before. On character cards: lines that name the action say Redraw on a drawn card (the style-drift
   failure too, in any project); the outage wording no longer implies a link; a base that is not a card on the page
   points to the link settings; the last-drawing notice is a neutral history line, left only when the card could
   not show it beforehand; "Left out" / "보내지 않음" follows the uploads as they are now; reference images have
   alt text, remove buttons say which image, and a spinner shows while the list is re-read. The identity panel names
   characters as the page does (an ID only where two cards share a name). Copy: 7 new and 18 reworded strings, KO
   and EN. No upload is removed; the four-image limit, the order (identity reference first) and the base choice are
   unchanged.
11. **One more key in two server records (S3-007, `43539ac8`; pushed with `4ad8081f`).** `GET /rc3-approvals/config` also
   returns `step3SheetPin: false` (the foundation and enforcement switches ANDed). The environment record (item 4)
   now also carries `rc3_step3_sheet_pin_enforcement_enabled: false`, so a stage's `envConfig` digest differs from one
   written before `43539ac8`, and a job compared with such a stage records `sameAsStage: false` with this key in its
   `diff`; nothing reads them (item 4). Nothing else: no direction is marked, no picture is compared, nothing is
   logged, and every case of the shared fixture `rc3_sheet_pin_cases.json` gives its `expected` answer (its 46
   earlier cases unchanged, the 4 former `pendingDecisions` cases with the same answer as before).
12. **Direction approval, the picker notices, Final Cut's numbers and the config read (S3-007 R-M1, R-M3, `9d73e884`; pushed
   with `c9ae5dde` on 2026-11-24; this item said "not pushed" until 2026-11-25).** With every switch off too:
   - the server refuses the approval of a direction whose sheets changed (409 `sheets_changed`) or cannot be read
     (503 `sheets_unreadable`), by the rule every later step already applies. The page hid Approve for a changed sheet
     before, so this shows for a stale tab, a failed sheet listener, an older build or a direct API call; a direction
     with no stored snapshot is approved as before;
   - Storyboard, Video and Final Cut show an inline notice when an approved direction is left out of their direction
     picker (its script or its sheets changed); with none left it replaces "Approve a direction first";
   - Final Cut's direction options are labelled with the Direction step's numbers instead of their position;
   - a failed or refused read of the page config (`/api/rc3-config`) is tried again at most twice per page load (after
     2 s and 8 s); before, one failure was kept for the page load.

   No request to a model changes: the 202 S3-008 texts and the golden files are byte-identical.
13. **Step 1's glossary job (S3-006, `a0e47cf0` and the review fix pass `50f8cb55`; pushed with `57153277`, not deployed).** Behind no switch. In an RC3 project (`projectType`
   `text-to-video-rc3` or `webnovel-trailer-rc3`):
   - the glossary is stored after the C_/I_/L_ prefix repair (R-13). An ID the model returned without its prefix is
     now stored repaired, as the chained batch, the job's `glossary_result` and its QA report already had it.
     Glossaries stored before are not rewritten. A later Step 1 run on such a project stores the repaired ID. Step 1
     started from the page first clears the stored glossary (`glossary: []`), so that run records no diff; only a job
     that saves over a stored glossary (a retry after a successful save, for example) records a repaired place ID in
     `glossaryDiff` (#771) as a rename. No location alias is added either way: the location registry's key ignores
     `L_` (`CAFE` and `L_CAFE` are one key), which is also why the place keeps its location number, except for an ID
     whose prefix the repair doubles (known limits);
   - the QA report's `single_protagonist` item reads `role: "main"` on a CHARACTER and passes with 1 to 3 (C-42); it
     failed on every glossary before, and the report's `overall_pass` follows it. The report is observability only
     (no reroll rule is on), so no job outcome changes with it.

14. **The M0 close-out fixes of 2026-11-25 (committed locally as `e2d2f23f`; not pushed, CI not run; behind no switch).** (**Updated 2026-11-25:** pushed with `f4902347`, CI run 45490034893 succeeded.) In every project that opens
    the Step 3 sheets page (RC3 only):
    - **The prompt box** never loses the producer's text: a save that ends late, a failed save, the identity list, a
      drawing landing, closing Edit. An edit is one write (prompt, Korean, basis); only the newest is written. It is also
      kept on a card with no description (marked `-`).
    - **Draw** of a row refuses while the drawing instructions in its box could not be saved (new KO and EN line), and
      waits for edits left after the press. Until now it drew from the older instructions (a paid call).
    - **A landing drawing** keeps a prompt the producer edited (characters, items and places). Before, it stored what was
      SENT: for a linked character that includes the same-person sentence, which the next drawing then sent twice and
      which stayed after the link changed. Edited prompts stored that way before are read without the sentence; their
      documents are not rewritten. **This changes a request only there:** a redraw of an edited, linked card sends the
      sentence once instead of twice. Every S3-008 golden is unchanged by it.
    - **The linked-character card** shows no raw ID for a base the page does not name. What is sent is unchanged.
    - **Draw** joins a newer identity read that overtakes its own (R-3), instead of going without the reference.
    - **The sheet check on the page** counts sheets linked from another ID (`rc3Aliases`), as the server always did
      (S3-007 F1); a null background angle no longer breaks it.
    - What ends after the page moved to another project never lands on that project's rows.

   In every project, Pipeline A included, the glossary job reads the project document once per attempt for its type;
   a failed read (which logs a warning) or a `projectType` that is not a string runs the job as before. Pipeline A's
   stored glossary and QA report are unchanged. Step 1's own model request does not change. The later RC3 steps that
   read the stored glossary (script, voice bible, voices, direction, clips, derived inputs) now read the repaired
   IDs, the same IDs the converted text already used: R-13's intended effect. In the admin QA rollup, RC3 and
   Pipeline A glossary jobs share one `single_protagonist` row although they run different rules (review finding F2;
   known limits).

15. **The identity save's contention fix (`dde51aeb`; pushed 2026-11-25, CI run 45512309416 succeeded; behind no Step 3
    switch).** Wherever `rc3_identity_assets_enabled` is on, with the Step 3 switches on or off:
    - a save that meets no other is unchanged: the same requests, no added wait;
    - a save that collides with others of its project waits a random time before it runs again, at most 8 attempts, none
      starting after 20 s (before: at once, at most 5); a Draw of that card pressed meanwhile waits for it, as before,
      for longer;
    - a save that never gets through is answered 503 `record_busy` (before: a server error); the page says in KO or EN
      that it was not saved, keeps the PD's form and reads the list again.

    With identity assets off it changes nothing. Not deployed by its push.

S3-004 a CP2.1–CP2.3 (`30dae1f6`, merged by `45f09a61`) adds no item: the "No look stated" mark is shown only
with the foundation switch on, and the prompt guard is behind its own switch; its output is unchanged against
`77dfb984` (116 cases, 90,090 combinations, 346,332 shaped inputs).

S3-004 b's fix pass (`3d27a779`) and the tests `14a081be` add no item, by reading their diffs (not measured
separately): with the guard switch off the hook returns none of the guard's functions (pinned since `14a081be`), the
card shows no suggestion, the description box is never locked, and a failed description save shows the same error as
before. Internally, Draw and restore also wait for running Accepts (there are none with the guard off), and a failed
description save marks the row, which only the guard reads. For `c0f63388` this register recorded no item when it was
merged; that was not re-checked in this review.

## Corrections to earlier statements

- (2026-11-24, after the S3-006 review) `7c9d64e4` said that a re-run of Step 1 records a repaired place ID as a
  rename and, with a series, adds a location alias, so the place keeps its location number; `a0e47cf0`'s commit
  message says the same. No alias is added (the location registry's key ignores `L_`, so `CAFE` and `L_CAFE` are one
  key, and that is why the number is kept), and Step 1 started from the page first clears the stored glossary, so the
  rename is recorded only when a job saves over a stored glossary. "No request to a model changes" did not say that
  the later RC3 steps read the repaired IDs. Corrected in place (switches-off item 13, the S3-006 section); the
  commit message stays as written. S3-006 was recorded as not independently reviewed; it was reviewed on 2026-11-24.
- (2026-11-24, after `9d73e884`) S3-007's R-M1 and R-M3 were recorded as open activation conditions awaiting the owner's
  decisions, and S7-F5 and S7-F6 as not built: both were decided by the owner on 2026-11-24 and implemented in `9d73e884`.
  Updated in place (the M0 status paragraph, the S3-007 row and readiness row, its section, the gap and decision
  tables); R-M2 stays open. "Five local commits" now reads seven where it describes the present.
- (2026-11-24, the M0 activation register review) Corrected in place: S3-007 was recorded as not independently
  reviewed and not pushed (the M0 status paragraph, its row, its section heading and lifecycle table, its free checks,
  switches-off item 11 and the gap table); it was pushed with `4ad8081f` (CI succeeded) and reviewed on 2026-11-24
  (READY FOR ACTIVATION REVIEW). S3-004 a's eligibility cited SW-1 as not done and S3-007's decisions as pending; both
  are done. S3-004 b was recorded as not independently reviewed, with "both Highs" fixed, "25" CP0 cases, the 334
  goldens checked with the guard on, and the touching rule unable to trigger; each is corrected after the integrated
  review of 2026-11-24. The push of `f219eb98`, left for the owner to confirm, was on the owner's instruction (CI run
  45299444685 succeeded); the push of `04566c69` and its CI run are now recorded, its push decision as unverified.
  The S3-001 frontend gap is closed by `14a081be`. Statements that were true when written are kept.

- (2026-11-24, after the S3-004 b merge) The statements that `c0f63388` is not merged into this branch (the
  pre-push audit's correction below) were true until `8db3249c`; each is updated where it stands.
- (2026-11-24, pre-push audit of `integration/rc4-redesign`) Three corrections, each made where the statement stood.
  `43b11e45` described S3-004 b's `c0f63388`, which is not merged, as if it were this branch's guard (the S3-004 b row,
  the guard's rules, the known limits, the gap table, the hidden-face row); this branch still carries the fix pass 4
  guard and its defects. `bc855534` left the push decisions and CI runs of `55cc67cf` and `59bcae62` for the owner to
  confirm: both pushes were on the owner's instructions; CI failed on `55cc67cf` (a test timeout) and succeeded on
  `59bcae62`. P1 (`43ccf320`) was not recorded; it is now (section "Local commit, push and deploy").
- (2026-11-24, while recording S3-007) `55cc67cf` recorded S3-004 a's push as an owner decision still to come, and its
  ruff check as one CI "must run". The local reflog shows `55cc67cf` pushed at 2026-11-24 09:06 +0700 and `59bcae62`
  at 09:18 +0700, and no CI workflow runs ruff. Corrected in place: the push section, the S3-004 a lifecycle row, its
  free checks, its ruff gap row, the Push / deploy gap row and the deferred-decisions row. The push decisions and CI
  runs are for the owner to confirm.
- (2026-11-24, S3-004 a × S3-005 integration audit) The S3-005 final quality pass was recorded as "committed locally,
  not pushed" in `f219eb98`; the local reflog shows `f219eb98` pushed at 2026-11-24 07:43 +0700. Corrected in place;
  the push decision and its CI run are for the owner to confirm. Six statements were corrected (the push section, the
  M0 status paragraph, the S3-005 row, switches-off item 10, the final-pass heading and the Push / deploy gap row),
  plus the final pass's "Pushed" row. Statements about earlier commits that were true when written are kept.
- "334 frontend requests" (fix passes 2–4): 202 of the 334 entries are sheet-request texts.
- Fix pass 4 marked S3-005 free validation complete; the backend check and its tests had never run.
- Fix pass 4 said "Nothing is linked until you save" no longer showed beside a saved link; it still did for a new
  choice (fixed in fix pass 5).
- Fix pass 4's list of switch-off changes missed the lost edits, the blocked saves on a stored loop, the extra read
  and the bundle/config fetch.
- "(decision S3-007-D4)" read as decided; D4 is pending. (Right when written; D4 was decided since, as O-10 on
  2026-11-23.)
- The offline browser harness is git-ignored in the worktree (`.claude/m0-harness/`), not outside git.
- The fix pass 4 report said ESLint ran on 26 changed TS/TSX files; it ran on 23 (26 was every modified file).
- Fix pass 5 (corrected after the fifth re-review): the S3-008 row said the goldens do not cover identity assets on;
  they do (84 entries), and the gap is the hook's config wiring and the Draw path. "122 Prop Designer prompts" included
  21 booleans. "Edits kept" was overstated until fix pass 6. The switch-off list missed the extra read after a refusal.
  The guard re-run after a failed create was stated as fact; it is not verified. The guard-switch test gap was missing.
- Fix pass 6 (corrected after the sixth re-review): the switch table and the shared-switch sentence said the foundation
  switch carries S3-005; most of S3-005 runs with identity assets alone. The `listState` description did not say that no
  component read it. The switch-off list missed the stored-save display after a failed read, the list clearing on a
  project or identity-assets change, the decision-history change and that `rc3.v2`+ turns identity assets on. The backend
  test command read as current; it last ran in fix pass 3. "13 of them fail against the fix pass 5 files" did not say
  what that control does and does not show (now stated in the fix pass 6 section).
- Fix pass 7 (corrected after the seventh re-review): "edits made while the card's own save is on its way stay a draft"
  was incomplete (N1). "An action" finishing after a lifetime change covers crop cuts and crop decisions as well as
  saves. "None changes a request sent to a model" did not separate the request path (unchanged) from the stored data
  (changed: loops refused, an unchanged no-sheet base kept), which later Draws and workers read. The switch-off list
  missed that a change of spaces alone in the age note no longer enables Save. The fix pass 7 root cause said a failed
  read "kept the old list visible": that was the fix pass 6 code (before M0 a failed read hid the panel). The findings
  N1–N8 were not recorded (now in their own section). The fix pass 7 test "A is never read again" covers only an
  in-place project change (N5).
- Fix pass 8 (corrected after the eighth re-review; each correction is also made where the statement stood):
  1. "Conservative; nothing is lost" for a failed save's lingering mark was wrong: it raised a false conflict on a clean
     form, and "Keep my changes" could re-save old values over the newer record (F8-1; fixed in fix pass 9).
  2. N8c "unreachable in practice" was wrong: an older own reply can be put back over a newer record read just before
     it and undo a Keep (L2; open).
  3. "The panel's Save handler ignores a press while busy" described a check that could never run; the protection is
     the hook's synchronous per-card claim and the disabled buttons (the check is removed in fix pass 9).
  4. "No longer depends on whether React renders a record before or after the save's promise settles" holds for browser
     orders only; one mock-only order differs (nothing lost).
  5. The switch-off list said the mark lasts "until the save's outcome is known"; it lasted until the next record
     (fix pass 9 defines the lifecycle).
  6. The control's old `busy` values: 5 strings and 4 `null` (not "a string"); one of the 7 behavioural failures is a
     timeout.
  7. "The new tests fail on the previous files" was overstated: 8 of 19 N1 tests and 2 of 9 N2 tests (behaviour only)
     pass on fix pass 7.
  8. The verification gaps did not list crop cut and crop decision: no behavioural test covered their per-card
     exclusion, and a mutant leaving their buttons enabled survived the identity tests (closed in fix pass 9).
  9. Nothing said what a push or deploy makes live with both switches off (now the section "Local commit, push and
     deploy").
- Fix pass 9 (corrected after the ninth re-review; each correction is also made where the statement stood):
  1. "Never silently replaced" / "never adopted" for a 409 assumed that the read after the 409 succeeds; when it fails
     or is overtaken, a change made back during the save is silently replaced (F9-1; fixed for the first newer record
     in the F9-1 targeted pass, F9-1b open on the same path). The same overclaim stood in a code comment in
     `IdentityPanel.tsx`; left unchanged in `f1df6ef1`, corrected in the F9-1 targeted pass.
  2. "422, 500, network failure: the same" as a 409 was wrong: the hook reads the records again only for the refusals it
     words itself (changed, loop, unknown base); a 500, a network failure and the other 422s bring no read.
  3. F8-3 was marked "fixed" with no run evidence; it is improved, not fully closed (T1, T2), and the runs are now listed
     with the note that passing runs cannot prove a flake gone.
  4. Stale wording: the backend test command "is not evidence for fix passes 4 to 8" (now 4 to 9); N3 and N4 said "not
     addressed by fix pass 8" under a heading about fix pass 9; the S3-005 row said only fix pass 8 changed no backend file
     and rated N8c Informational, against the Low in the N1–N8 table.
- F9-1b targeted fix (corrected after the F9-1b re-review; each correction is also made where the statement stood): Keep
  moves only the form's basis to the latest record and keeps the PD's form (it said "rebases the form on … its values");
  `held` and its effect are not limited to the 409 path, and the non-409 failures did change in what the PD sees (it
  said "nothing else changed"); the card's own stored save can arrive while the box is open (it said it cannot); the
  equality rule was an open owner decision missing from the decisions table (now decided, option A); the code comment
  said only the PD's choice closes the box while a record with the same values also closed it (true since option A for
  such a record; the comment still names only the PD's choice, although another project's list, the panel unmounting
  and the card's own qualifying stored save also close the box: I-2, below).
- F9-1b option A (corrected after the option-A re-review; each correction is also made where the statement stood): the
  S3-005 row did not list the `held` fix, the 23 tests or the F9-1b re-reviews in their columns (R-1); what lifts the
  push block was stated three ways, one implying that a local commit alone lifts it (R-2; now one list, in "Local
  commit, push and deploy"); "the first round's results also stand: … 9 fail; … 9 fail" described the first round's 17
  tests, not the current 23 (R-3; now 15 and 16); the tests paragraph did not say that only 6 of the 23 tests check the
  list's latest version, while the test file's header says most do (I-1; the header is left as reviewed); what clears
  `held` named only the PD's choice, another project's list and the card's own stored save, without the unmount or the
  conditions (I-2); the new text's `{saved}` summary was not mentioned (I-4); nothing said that later records follow
  the normal sync after the card's own stored save closes the box (F-2).

## S3-007: what it compares (owner decisions O-7 to O-10; `43539ac8`, pushed with `4ad8081f`; independently reviewed 2026-11-24; R-M1 and R-M3 in `9d73e884`)

The work happened in its own worktree, apart from the S3-005 and S3-004 a work. CP0 is the M0 feature-completion
plan in the git-ignored `docs/audit/m0-feature-completion/` (section 9 records O-7 to O-10).

**Lifecycle, kept apart.**

| Stage | S3-007 (SW-1, CP3.1–CP3.4) |
|---|---|
| Implemented | Yes |
| Free validation | Yes (below) |
| Independently reviewed | **Yes, 2026-11-24:** READY FOR ACTIVATION REVIEW (two AI reviewer agents, not human reviewers; no Critical or High; the Mediums R-M1 to R-M3 are activation conditions; see its row in the M0 register). R-M1 and R-M3, fixed in `9d73e884`, reviewed again the same day: no blocking finding |
| Committed | Yes, locally, on the owner's instruction of 2026-11-23: `a71d4261` (`feat(rc3): add Step 3 sheet image pinning enforcement`), parent `d49773fa`, 21 files. Rebased without conflicts onto `2c643516` (`a68c5474`), `55cc67cf` (`303e0092`) and `59bcae62` (`43539ac8`); the patch byte-identical each time |
| Merged into `integration/rc4-redesign` | Yes: fast-forward to `43539ac8` (`--ff-only`, no merge commit), on the owner's instruction of 2026-11-24 |
| Pushed / deployed / activated | Yes: pushed on 2026-11-24 at 10:56 +0700 (`59bcae62..4ad8081f`; CI run 45322901521 succeeded; section "Local commit, push and deploy") / No / No (no switch changed). R-M1 and R-M3 (`9d73e884`): committed locally, then pushed with `c9ae5dde` on 2026-11-24 at 18:22 +0700 (CI run 45383577012 succeeded) / not deployed / not activated |

**Owner decisions, 2026-11-23.** CP0 numbers S3-007's decisions differently from this register; both are given.

| This register | CP0 | Decision | Answer now |
|---|---|---|---|
| S3-007-D1: the same address with a `?t=` query added | D1 | **O-7:** addresses are compared with surrounding white space trimmed and only query parameters named exactly `t` dropped; every other parameter, value, letter case and order is kept. For the comparison only: a stored `imageRef` is never rewritten | current |
| S3-007-D3: a background address that differs only by surrounding spaces | — | O-7 (the trim; the trimmed set is the union of Python's and JavaScript's white space, written out in `rc3_direction.IMAGE_ADDRESS_SPACE` and `rc3Runs.ts`) | current |
| S3-007-D2a: a background's empty Front View filled after its `medium` angle was drawn; D2b: `medium` redrawn without a new stamp behind a filled Front View | D3 | **O-9:** a pinned picture is current while its snapshot address, cleaned as in O-7, is still among the sheet's pictures, cleaned the same way: a prop's one address; any angle of a background. The same-address, same-stamp redraw limit is accepted | both current |
| — | D2: directions that already exist | **O-8:** forward only. Only a direction made while both switches are on is marked `sheetPinImage: true`; an unmarked direction is never refused for its picture, and the server logs the difference instead (shadow) | — |
| S3-007-D4: its own switch | D4 | **O-10:** a separate switch, `rc3_step3_sheet_pin_enforcement_enabled`, off by default and in no profile, counting only together with the foundation switch (section "Switches") | — |

The four former `pendingDecisions` cases of `mithril-backend/tests/fixtures/rc3_sheet_pin_cases.json` are ordinary
cases now, each naming its decision.

**What it compares.** As before, only a direction with a saved `sheetPin` is checked (directions made since #1000;
an older one reads current), and a changed description or stamp, or a sheet gone, reads as changed under every
switch. The picture is compared only for a direction marked `sheetPinImage: true`, with both switches on: the
snapshot `imageRef` in its `assetSources` (written by `build_assets`, which S3-007 does not change) is looked up
among the sheet's current pictures (O-7, O-9). One server function, `changed_sheets`, answers for the nine refusing
paths: direction edit, storyboard create, storyboard edit, the storyboard's background binding, frame create, frame
restore, video request create, video request edit and clip create (409 `sheets_changed`). The page asks the same
question through `rc3DirectionSheetChanges`; both sides read the same fixtures. A refused direction is recovered by
re-running Direction, a paid model call; forward only means no direction made before enforcement is refused for its
picture.

| Foundation | Enforcement | A direction made now | A marked direction whose picture left its sheet | An unmarked one |
|---|---|---|---|---|
| off | off or on | not marked | not compared, nothing logged | not compared, nothing logged |
| on | off | not marked | not refused; one shadow log line ("enforcement off") | not refused; one shadow log line ("enforcement off") |
| on | on | marked | **refused** (409; the page names the sheet and offers no Approve) | not refused; one shadow log line ("direction not marked") |

The shadow line is `[RC3-SHEET-PIN] shadow: …` at INFO, with the project, the direction and the asset ids only, no
address; it is written only when a picture left its sheet, never for a description or stamp change.

**Changed against the M0 code with the foundation switch on.** Under M0 the foundation switch alone compared the
picture for every pinned direction (a prop's address trimmed; a background's first angle with a picture, as stored)
and refused on a difference. Since `43539ac8` the foundation switch alone refuses nothing for a picture; it logs.

**Two kinds of wrong answer, as they stand:**
- a **false refusal** (work refused although the picture did not change): a re-save that only adds or changes `?t=`,
  or adds spaces, no longer causes one (O-7); a filled Front View no longer does (O-9). Another query parameter
  changing (`?v=1` to `?v=2`) still reads as changed, by design;
- a **missed stale direction** (the picture changed and nothing notices): a picture redrawn at the same address with
  the same stamp. Accepted with O-9 (CP0 S7-F3). The older BgSheet screen redraws a background angle at a fixed
  address (`backgrounds/{bgId}/{angle}.webp`, `src/components/Mithril/services/s3/types.ts:189`) and keeps the
  angle's earlier stamp (`src/components/Mithril/services/firestore/bgSheet.ts:291`); its full saves add `?t=` after
  new content at the same address, which O-7 now reads as the same picture. Also `props/{propId}/designsheet.webp`,
  and `backgrounds/{bgId}/medium.webp` saved by the Prop Designer. And by O-8, an unmarked direction is never refused
  for its picture (logged only).

**Open, not built:**
- S7-F6 (Informational, copy; the independent review's Medium R-M3, an activation condition): with enforcement on, refused directions drop out of the downstream pickers with no
  explanation; **built in `9d73e884`** (R-M3), no longer open;
- S7-F5 (Informational; part of the independent review's Medium R-M1, an activation condition): server-side direction approval runs no sheet check; only the page blocks it; **fixed in `9d73e884`** (R-M1), no longer open;
- the shadow line can repeat when Firestore runs a transaction again (several refusing paths check inside one);
- outside S3-007, unchanged: the older screens' saves without merge (CP0 S7-F2, owner decision O-15).

**Free checks (2026-11-23/24).**
- **Mutants:** 19 of 19 killed before the commit (12 backend, 7 page), on the same patch.
- **On the commit:**
  - backend: S3-007's 7 files (`test_rc3_direction_core.py`, `test_rc3_step3_switches.py`, the direction,
    storyboard, video, frame-restore and R0 route tests) 776 of 776; goldens and prompt guards 137; the identity
    route and links 30. Run again on the merged tree in the main checkout after the fast-forward;
  - page: S3-007's 3 files (`rc3Runs.test.ts`, `useRc3SheetDocs.test.ts`, `DirectionSection.test.tsx`) 402 of 402,
    also on the merged tree;
  - with S3-005 and S3-004 a (on `303e0092`, `55cc67cf` plus this patch): S3-005's 17 Character Linking and Step 3
    golden files 537; S3-004 a's look, CP2.4 and integration-test files 3,117 with 6 expected fails; its 5 backend
    look files 2,975 with 6 xfailed; a scratch test of S3-007 with CP1.2's identity reference (29) passed;
  - the full frontend suite on `43539ac8`: 295 files, 7,158 passed with 6 expected fails. Compared test by test with
    an untouched copy of `55cc67cf` (7,007 with 6 expected fails), the only differences are in S3-007's three test
    files;
  - TypeScript 0 errors; `next lint` 0 errors, no warning in an S3-007 file; both translation checks pass.
- **The full backend suite, one process:** 2,458 failed and 11,470 passed, against 2,410 and 11,237 on the
  untouched `55cc67cf`. Nearly every failure, on both, is "There is no current event loop" (pytest-asyncio 0.26 with
  the `event_loop` fixture of `tests/conftest.py`). The difference is 50 new S3-007 tests, which pass with their files
  run alone, less 2 failing tests of `55cc67cf` that S3-007 renamed; no test that exists on `55cc67cf` newly fails.
  This is a comparison, not a pass.
- **Parity:** two fixtures read by both pytest and vitest. `rc3_sheet_pin_cases.json` has 66 cases: the 46 earlier
  ones unchanged, the 4 former pending ones, 16 new; each runs unmarked and marked. `rc3_image_address_cases.json`
  holds the trim set, 38 hand cases and 200 generated ones (seed 1007).
- **CI:** run 45322901521 on `4ad8081f` and run 45329895968 on `04566c69` succeeded (both jobs).
- **Not run:** ruff (not installed locally, and no CI workflow runs it), a browser, real Firestore or an emulator.

## CP1.1: the stale-config Draw fix (S3-005; `140d3438`, pushed 2026-11-23)

**What it fixes.** The stale-config Draw described under "Known issues outside M0" below: S5-F1 (a Draw made before the
server config arrived went out as if identity assets were off) and S5-F2 (a stale genre). S5-F1, S5-F2 and R-1 to R-7
are the IDs of the M0 feature-completion plan (CP0, kept in the git-ignored `docs/audit/m0-feature-completion/`).

**The change.** In `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts`:
- **Two refs.** `configRef` and `pipelineSettingsRef` are set on every render, as `promptGuardRef` already was.
- **Three reads.** The three Draw-path reads use them: the genre and identity assets in `defaultPrompt`, and identity
  assets in `submitSheetJob`.
- **Memoization kept.** `draw` stays memoized with the same dependencies; nothing else changed.

This is owner decision O-1, option A (2026-11-23). Option C (Draw waits until the config is known) was not chosen.

| Stage | State |
|---|---|
| Implemented | Yes |
| Tested | Yes (below) |
| Independently reviewed | Yes: two AI reviewer agents (not human reviewers), read-only: **APPROVE WITH FOLLOW-UP**; no Critical, High or Medium finding |
| Committed | Locally: `140d3438` (`fix(rc3): use current config when drawing linked characters`), parent `bf3e0193` |
| Pushed | Yes: 2026-11-23, together with CP1.2 to CP1.4 (`bf3e0193..aab6890c`, fast-forward; CI run 45209547153 succeeded on `aab6890c`) |
| Deployed | **No** |
| Activated | **No**: no switch changed; `rc3_identity_assets_enabled`, `rc3_step3_foundation_enabled` and `rc3_step3_sheet_prompt_guard_enabled` stay off |

**Free checks (2026-11-23).** Every run was inside `sandbox-exec`, with the network denied, writes only in a scratch
folder and an empty environment.
- **Regression tests T1–T4 pass** (`useRc3Sheets.test.ts`):
  - T1: run present at mount, config late;
  - T2: run after mount, then config;
  - T3: genre changed while mounted, with the prompt box captured during render as the page builds it;
  - T4: the real `useRc3Config` hook answering after `draw` was made.
- **The `bf3e0193` hook fails T1–T4.**
- **R-2 test strengthening complete.** Moving the ref writes from render into an effect fails T3 and T4; before R-2 it
  passed every test. Each one-line revert of a changed read fails at least one of T1–T4.
- **Goldens:** the 202 S3-008 sheet-request texts are byte-identical, and the golden fixtures are unchanged.
- **Full frontend suite:** 289 files, 5,155 tests.
- **Static checks:** TypeScript 0 errors; ESLint clean on both files.
- **Reviewer's comparison:** a Draw made after the config and genre were known sends requests byte-identical to
  before, over 36 scenarios and 5 kinds of row.

**Review follow-ups. None blocks CP1.1.**

| ID | Finding | Disposition |
|---|---|---|
| R-1 (Low) | The refs hold the latest rendered value, not the latest committed one; this differs only under a suspended React transition, and `src` uses none | Accepted risk; revisit if transitions are introduced |
| R-2 (Low) | T3 checked the prompt box after rendering | **Resolved** (T3 strengthened, T4 added) |
| R-3 (Low) | "The base's face is sent first" is not proven | **Resolved in CP1.2** (`2c643516`): a test sends the base's face before an uploaded reference |
| R-4 (Low, pre-existing) | A failed config request is cached for the page (`useRc3Config.ts:59-64`), and a Draw before the config ever loads goes out as identity off | Separate task; owner decision on Option C or a loading note |
| R-5 (Informational, pre-existing) | On a project switch, the previous project's genre stays until the new settings load | Optional backlog |
| R-6 (Informational) | A `draw` memoized too hard (`run` dropped from its dependencies) passes every test | **Resolved by CP1.4** (`0a43e487`): re-checked on 2026-11-23, dropping `run` fails the page-level tests 1 (ko) and 1 (en); the hook tests alone still pass with it |
| R-7 (Informational) | The S3-008 golden test calls the prompt builder, not the hook | Accepted; the reviewer's comparison above is the evidence for the hook |

**CP1.2 to CP1.4 are done** (section "CP1.2–CP1.4: Character Linking feature completion"). S3-005 is still **not
eligible for activation**: every other blocker in the S3-005 row remains, including the emulator check before any
deployment and the shared foundation switch.

## CP1.2–CP1.4: Character Linking feature completion (S3-005; pushed 2026-11-23)

With CP1.1 (`140d3438`), these three checkpoints complete the S3-005 Character Linking work of the M0
feature-completion plan (CP0). That is one workstream done within the agreed M0 scope, not an activation: S3-005 stays
**not eligible**, because every other blocker in its row remains (the emulator check before a deployment against a real
Firestore with identity assets on, the shared foundation switch, the open Low items).

| Checkpoint | Commit (parent) | Independently reviewed (AI reviewer agents, not human reviewers) |
|---|---|---|
| CP1.2 | `2c643516` `feat(rc3): unify linked character draw prompt and identity reference` (`d49773fa`) | Two agents: APPROVE WITH FOLLOW-UP. The L-1 fix: a targeted review, APPROVE WITH FOLLOW-UP; its catch then narrowed before the commit |
| CP1.3 | `ff0c0a96` `fix(rc3): keep identity linking and draw references consistent` (`2c643516`) | One agent: REJECT, one blocker (a fourth upload silently left out when Draw read the list itself); fixed; targeted re-review APPROVE |
| CP1.4 | `0a43e487` `fix(rc3): preserve character linking state during page updates` (`ff0c0a96`) | **No**: committed on the owner's instruction after the free checks |

| Stage | State |
|---|---|
| Implemented | Yes: CP1.1 to CP1.4 |
| Tested | Yes (below) |
| Committed | Locally, as above |
| Pushed | Yes: on the owner's instruction of 2026-11-23, `bf3e0193..aab6890c` as a fast-forward (no force, no tags, no PR). Before the push: `origin` checked to be still at `bf3e0193`; the CI mirror run locally (full-project lint 0 errors, its 252 warnings all earlier and none in a changed file; both translation checks; the full frontend suite, 292 files / 5,242 tests); no backend file changed. CI run 45209547153 succeeded on `aab6890c` |
| Deployed | **No** |
| Activated | **No**: no switch changed; `rc3_identity_assets_enabled`, `rc3_step3_foundation_enabled` and `rc3_step3_sheet_prompt_guard_enabled` stay off |

**CP1.2: one builder for the card and Draw.**
- `rc3NextDrawing` (`utils/nextDrawing.ts`) builds the next drawing of a character or item card once, for the prompt
  box and for Draw. It returns:
  - the box text and the exact prompt sent;
  - the reference images in sending order: the identity reference first, within the existing four-image limit;
  - the anchor: which base, and whether its face crop or its whole sheet.
  The logic moved unchanged from `submitSheetJob`; `variantAnchor` returns what it did (S3-008).
- The card shows, before Edit is opened, whose identity the next drawing follows and which picture is sent. The prompt
  box shows the identity clause, and the same-person sentence Draw adds is shown under it.
- L-1, from the review: a malformed identity reply counts as no list (fail-open, as before). The catch covers only the
  anchor lookup, so an error while building the prompt itself still fails the Draw visibly.
- R-3, from CP1.1's review: a test sends the base's face before an uploaded reference.
- Kept by design: a prompt the PD edited in Korean is shown in Korean while its English translation is sent (#1010 D8).

**CP1.3: the card and Draw agree, and a reference that is not used is never silent.**
- **One list.** The page hands Draw the identity list the card shows (`draw(row, identityList)`), and Draw sends what
  the card shows without reading the list again. With no list on the page (still being read, or the first read
  failed), Draw reads it at the click, as before. A list that could not be read again ('stale') stays the one shown and
  sent, and the card says it is the last read. (Changed by the S3-005 final quality pass, `7edd4f25`: a list being re-read is
  waited for, and one that could not be read again is no longer sent.)
- **Link status on the card, before Draw.** Each character card says when its link is being checked, could not be
  checked, could not be read, or points to a base with no drawn sheet.
- **Fail-open kept, with a notice.** After a Draw that went without the identity reference, or with one the card could
  not show before the click, the card keeps a notice. The notice is scoped to its card and project, cleared when that
  card's next Draw starts, and never set when the request is refused.
- **Four uploads and a reference.** The identity reference is the first tile. The upload the four-image limit leaves
  out is marked "Not sent" / "보내지 않음", and the card says that removing one chooses which are sent. No upload is
  removed; the limit and the order are unchanged. The review's blocker was this case when Draw read the list itself;
  the fix shows that request's own result on the card.
- **Copy, KO/EN.** The identity panel's saved-link hint now says the linked picture is sent when it is available and
  that the card says when it cannot be used. It used to say the link "does not mean the next draw will follow it". The
  saved-link-with-no-sheet line changed the same way. The order hint now reads "sent first, then your images from left
  to right" and shows only beside uploads. In all, 12 new and 3 reworded strings.

**CP1.4: the real page.**
- **New page-level test** (`steps/Rc3SheetsStep.linking.test.tsx`, 7 tests).
  - Real: the sheets step under the project loader, the sheets hook, the identity hook, the config hook, the identity
    client, the name wiring, the card and the Draw button.
  - Stand-ins only for: the network (each request held until the test answers it), the Firestore services, the run
    snapshot and the studio contexts.
  - Covered, in Korean and English:
    - the run first, the config later, then the identity list; a linked child's card and its Draw request carry the
      same identity;
    - the list still loading, or its first read failed, when Draw reads it itself; the card shows that request's result
      and follows the page's list when it arrives;
    - prompt text kept while the PD types;
    - an in-place project switch: A's notices and A's late Draw never reach B.
- **Fixed, after reproducing it on the real page first.**
  - The fault: text the PD was typing in the prompt box was replaced and lost when the identity list arrived, because
    the box is rebuilt whenever what it shows changes.
  - Now: an edit in progress keeps the box. Leaving it saves the edit as before, compared with what the box showed when
    the edit began.

**Free checks (2026-11-23).** Every run was inside `sandbox-exec`, with the network denied, writes only in a scratch
folder and an empty environment.

| Check | CP1.2 | CP1.3 | CP1.4 |
|---|---|---|---|
| Focused tests | Hook 87, builder 15, card 7 (KO/EN) | 363 of 363 | 370 of 370 |
| S3-008 goldens | The 202 sheet-request texts byte-identical | Same; 120 of 120 tests, fixture unchanged | Same |
| Full frontend suite | 291 files, 5,193 tests | 291 files, 5,235 tests | 292 files, 5,242 tests |
| TypeScript, ESLint, translation checks | Clean | Clean | Clean |
| Mutation checks | All caught, including the too-wide and the missing L-1 catch | All caught but one: the page's same-project guard on the list (defensive; it differs for one render at most) | 10 of 10 caught: no list to the card or to Draw, a missing or wrong base name, Draw ignoring the link, Draw reading its own list, a stale config, the CP1.3 last-sent guard, the prompt-box fix |
| Other | A reviewer's comparison over 20,000 generated cases: the Draw request identical to before | — | — |

**Follow-ups: none blocks the CP1 workstream, none fixed in CP1.2 to CP1.4; four resolved since by the S3-005 final
quality pass (`7edd4f25`).**

| Item | From | Status |
|---|---|---|
| The panel's "no sheet here" line judges from this page's drawn cards, while Draw uses the server's identity list (renamed characters, characters outside the run's cast). The panel can say the next drawing goes without the reference while the card shows it | CP1.3 review (Low) | **Resolved** (`7edd4f25`): the panel no longer says what the next drawing does; for a base that is not a drawn character on this page it says so and points to the card, which shows whether the picture goes; the card points to the link settings instead of "draw it first"; names as the page shows them, never a raw ID |
| Two lines say "Draw" / "그리기를 누르면" where a drawn card's button reads "Redraw" / "다시 그리기". During an identity outage, the after-Draw notice on an unlinked card says its link "could not be read" | CP1.3 review (Low) | **Resolved** (`7edd4f25`): every line that names the action uses the button's own word; the outage lines say whether the character is linked "couldn't be checked", never that a link exists |
| While the list is being re-read (after the PD rejects a face crop, say), Draw sends the list on screen, one step behind. A failed re-read keeps sending it ('stale', which the card says) | CP1.3 review (Low) | **Resolved** (`7edd4f25`): Draw waits for the read or action and goes by what it confirms; a failed re-read is tried once more at the press, then the drawing goes without the reference and the card names the one not sent |
| The hook holds notices for one project at a time, and no test pins the rule within one hook instance. On this page the step remounts on a project switch, so it is not reachable through the UI; CP1.4 tests the page-level switch | CP1.3 review (Low) | Deferred |
| After the PD removes an upload, or the page's list arrives unlinked, the last-drawing notice still says "(marked “Not sent” …) remove one" though nothing is marked | CP1.3 re-review (Low) | **Resolved** (`7edd4f25`): the next drawing's own line follows the uploads as they are now; the last-drawing notice states only how many that request left out, and not while the next drawing leaves out the same ones |
| The page's same-project guard on the identity list is not pinned by a test | CP1.3 mutation check | Accepted (defensive) |
| R-1, R-4, R-5, R-7 | CP1.1 review | Unchanged (section "CP1.1"); R-2, R-3 and R-6 resolved |

## S3-005 final quality pass: premium Character Linking UX (`7edd4f25`; committed 2026-11-24; pushed, see the Pushed row)

The deferred CP1.3 UX follow-ups (A to E of the owner's final-pass brief), with accessibility, phone layout and the KO
and EN copy of the linked-character card. It completes the S3-005 Character Linking experience within the M0 scope. It
is not an activation and does not make S3-005 eligible: every other blocker in its row remains.

| Stage | State |
|---|---|
| Implementation complete | Yes |
| Tests and UI validation | Passed: free, local checks and an offline browser check of the rendered page (below). No production validation; no image-quality validation (no paid call was made) |
| Independently reviewed | **No** (not required by the owner for this commit) |
| Committed | Locally, on the owner's instruction of 2026-11-24: `7edd4f25` `fix(rc3): finalize premium character linking UX`, parent `f4bfd371`. 17 files: 7 source, 8 test, the translation file and its generated copy. The committed diff is byte-identical to the validated working tree |
| Pushed | Yes: the local remote-tracking ref `origin/integration/rc4-redesign` moved from `f4bfd371` to `f219eb98` by a push at 2026-11-24 07:43 +0700 (local reflog), after `f219eb98` was committed (07:09 +0700). This register holds no record of that push decision or of a CI run on `f219eb98`; both are for the owner to confirm (found by the S3-004 a × S3-005 integration audit, 2026-11-24) |
| Deployed | **No** |
| Activated | **No**: no switch changed; `rc3_identity_assets_enabled`, `rc3_step3_foundation_enabled` and `rc3_step3_sheet_prompt_guard_enabled` stay off |

**What changed.**
- **D, identity freshness** (`useRc3Identity.forDraw`, `useRc3Sheets.draw`). Draw goes by the list it confirms at the
  press, not by whatever list the card happens to show:
  - it joins every read and identity action of the list still running (one request, never a second), bounded so a
    page that keeps re-reading cannot hold it;
  - a list whose last read failed, or no list yet, is read once more (the same read the card shows);
  - if that fails too, or the page moved to another project meanwhile, the drawing goes without the identity
    reference: an earlier reference is never sent;
  - only the latest read applies (out-of-order safe); a page that is gone makes no new read.
- **E, conditional notices.** A Draw of a confirmed list the card already showed leaves no notice. Otherwise the card
  says what the last drawing did (the face or the whole sheet sent first; not refreshed; unavailable; unreadable), as a
  neutral history line. How many uploads that request left out is not repeated while the next drawing leaves out the
  same ones. "Left out" / "보내지 않음" follows the uploads as they are now: removing or re-adding one changes it at once.
- **B, Draw vs Redraw.** Every line that names the action uses the button's own word (`drawActionKey`), including the
  style-drift failure.
- **C, neutral outage wording.** "Couldn't check whether this character is linked" instead of wording that implies a
  link. A base that is not a card on this page points to the link settings instead of "draw it first".
- **A, names.** The identity panel names characters as the page does (an ID only where two cards still share a name);
  a base the page does not name is spelled out, never a raw ID. The panel's saved-link lines for such a base say it
  "isn't one of the drawn characters on this page" and leave what the next drawing does to the card.
- **Accessibility and layout.** Reference images have alt text with their position and whether they are sent; remove
  buttons say which image; a left-out tile is dashed and greyed, not only faded; tile badges wrap instead of being cut
  at 375 px; a spinner and "Checking for changes" show while the list is re-read.
- **Copy, KO and EN:** 7 new and 18 reworded strings.

**Kept as it was.** No automatic redraw propagation; the base selection policy (Look Detection does not choose the
base); the identity reference first; the four-image limit; uploads never deleted; CP1.1 to CP1.4; Pipeline A, Step 1
and Step 2.

**Free checks (2026-11-24).** Every run was inside `sandbox-exec`, as for CP1 (network denied, writes only in a scratch
folder).

| Check | Result |
|---|---|
| Focused Character Linking tests | 417 of 417 (16 files) |
| S3-008 goldens | 120 of 120 |
| Full frontend suite | 292 files, 5,270 tests (5,242 at CP1.4) |
| TypeScript, ESLint (the 15 changed source and test files), both translation checks | Clean |
| `next lint` | 0 errors (the one Rc3Script warning is in `SeriesSheetOffer.tsx`, not changed) |
| Mutation checks | 17 of 17 caught on the final code. An 18th, against an earlier version of the page-gone guard, survived; the guard was narrowed to block only the re-read and an unmount test added, and both mutants of the new guard are caught |
| Rendered page | An offline browser harness (git-ignored, not in the commit; every Firestore, backend and provider path stubbed, nothing sent): a held refresh (no request until it settles, then the confirmed list sent and shown), a failed refresh (no reference, the neutral notice), an in-place project switch (nothing carried over), KO and EN, 375 px width (no overflow) |

**Decisions taken in the pass, within the brief.** A failed refresh never uses the earlier reference, even one the card
showed (the notice names it). An ID is still added where two cards truly share a name (the 나린 / 나린 case of the
2026-11-15 sandbox QA).

**Still open.** The CP1.3 follow-up on notices held for one project at a time (Low; not in this pass's scope); R-1,
R-4, R-5 and R-7 (section "CP1.1"); every other blocker in the S3-005 row. S3-005 stays **not eligible for
activation**.

## S3-004 a: look detection (CP2.4, CP2.1–CP2.3; branch `feat/rc4-s3-004a-look-detection`)

The work happens in its own worktree, apart from the S3-005 work on `integration/rc4-redesign`. CP0 is the M0
feature-completion plan in the git-ignored `docs/audit/m0-feature-completion/`. The evidence for this section is in
the S3-004a worktree's git-ignored `docs/audit/s3-004a/`, mainly `S3_004A_FINAL_ENGINEERING_REPORT_2026-11-24.md`
and `S3_004A_S3_005_INTEGRATION_AUDIT_2026-11-24.md`.

**Lifecycle, kept apart.**

| Stage | CP2.4 (ordering tests) | CP2.1–CP2.3 (classifier rules, parity, guard check) |
|---|---|---|
| Implemented | Yes (tests only) | Yes |
| Free validation | Yes (below) | Yes (below) |
| Independently reviewed | No separate review; mutants shown | Yes: AI reviewer agents R1–R11 (not human reviewers), 2026-11-23/24. The last, R11 (false positives and negatives of R9-1), found no blocker |
| Committed | Yes, locally: `77dfb984` (`test(mithril): cover sameEntity glossary ordering`), parent `d49773fa` | Yes, locally, on the owner's instruction of 2026-11-24: `30dae1f6` (`feat(rc3): complete bounded look detection`), parent `77dfb984`, 9 files |
| Merged into `integration/rc4-redesign` | Yes: `45f09a61`, after a clean no-commit rehearsal (2026-11-24) | Yes: the same merge |
| Pushed / deployed / activated | Yes, with the merge (`55cc67cf`, pushed 2026-11-24 09:06 +0700 on the owner's instruction; CI run 45309961579 failed on a test timeout, fixed by `59bcae62`, whose CI run 45311379659 succeeded) / No / No | The same / No / No (no switch changed) |

**CP2.4.** Two test files:
- `useRc3Sheets.sameEntityOrder.test.ts`: the real hook, with drawn and undrawn rows and face-only, build-only,
  identity-only, outfit-only, empty and no-look descriptions, in English and Korean; glossary order and its reverse.
- `useRc3Sheets.sameEntityScan.test.ts`: the memo calls only `sameEntitySuggestions`, the hook returns it as is, the
  hook imports only types from `sheetLook`, and `rc3Identity.ts` never reads the look lists.

Of the three sort mutants of the M0 review (has a sheet, face, build) and three variants, five survived the 2,909 Rc3
tests at `d49773fa`; the sixth (a face sort by regex) was already caught by the M0 test "keeps three or more versions
in glossary order" in `useRc3Sheets.test.ts`. Each new CP2.4 file kills all six. Rerun on 2026-11-24 against the merged hook (`f219eb98` with `30dae1f6` merged, no commit): all six mutants fail CP2.4's two files and the whole Rc3Script folder (1,641 tests); the M0 test in `useRc3Sheets.test.ts` that already caught the regex face sort at `d49773fa` still does.

**Owner decisions, all recorded in the evidence folder.**
- **O-5, decided 2026-11-23, ACCEPTED:** a bounded word list:
  - a Korean right boundary with enumerated particles, copulas and stacks;
  - compounds only through explicit entries or the suffixes 머리, 차림 and 컷;
  - context-sensitive 가면;
  - an exclusion-phrase mask read by `lookOf` only;
  - generated English -s/-es/-ed forms.
  Not a morphological analyser. Not authorized: `_IDENTITY`, the transient list and `rc3_look_terms_cases.json`,
  glossary order, identity-base choice.
- **CP2.1 held-out 27 of 32, accepted 2026-11-23:** 투성이 and 에다 stay limitations, with a strict sentinel.
- **The fix pass (B-1 to B-5) and corrections 2 to 5 (F, G, H, I), approved 2026-11-23/24:**
  - copulas after a vowel and stem endings;
  - bounded `afterWords` entries;
  - English forms keep their base's `notAfter`;
  - the 가면 rules: terminators, 같은, bullets, labels, modifiers.
- **The inline middle dot, decided 2026-11-24:** `·` before 가면 같은 + 무표정/미소/얼굴/표정 only, not after 에/로/에게.
- **R9-1, decided 2026-11-24 (common Korean endings):**
  - Option A′ without 했었다: 9 particles, 14 copulas, 12 vowel-final copulas, 13 stem endings and 7 잘생 endings;
  - 라, 라서 and 라는 after a vowel left out;
  - no 곱슬-specific rule.

**The CP0 held-out baseline.** The 27 CP0 held-out cases ("21 of 27") were recovered exactly and sit in the fixture
as `heldOutCp0` (CP0-HO-01..27). A test asserts the dataset hash
`d212d123e53e246ac0800343bee9ff9dc0a202357c0eead2c16ea367cb0660ea`. The strictly new baseline is 20 of 26.

**Results on `30dae1f6` (backend copy = page).**

| Group | Before CP2.1 | `30dae1f6` | Gate in the tests |
|---|---|---|---|
| Named cases | 215 of 252 (then) | 409 of 409 | 100% |
| `heldOut` | 31 of 45 | 36 of 45 | every case outside `knownLimitations` right; not below 31 |
| `heldOutCp0` | 21 of 27 | 25 of 27 | every case outside `knownLimitations` right; not below 21 |
| `heldOutCp0`, strictly new | 20 of 26 | 24 of 26 | not below 20 |
| `heldOutCp21` (written before any CP2.1 run) | 28 of 32 | 27 of 32 | **owner-accepted at 27**: an immutable floor of 27, and a strict sentinel that fails on 28 |
| Typical review phrases (`typicalR1`) | 59 of 60 | 59 of 60 | not below 59 |
| Adversarial dataset (separate file, 155 items; only owner-example and owner-rule items asserted) | 88 of 131 | 131 of 131 | 100% of asserted |

**Parity and the guard.**
- **Page and backend agree:** 428 identical pattern strings, 717 snapshot texts, 46,533 generated cases (case by case
  and by digest), and 117,512 parity texts.
- **The snapshot:** written by `scripts/generate_rc3_step3_look_snapshot.py`; a test fails on a stale snapshot.
- **The guard:** its own code (`sceneClause`, `sheetLookText`) is byte-identical. Its look test calls `lookOf`, which
  since CP2.1 masks the exclusion phrases first, so the guard sees them through `lookOf`. Its output is unchanged
  against `77dfb984` on 116 fixture cases, 90,090 combinations and 346,332 shaped inputs: an empirical result, which
  the integration reviewer's own differential (38,636 inputs) agrees with. The list's `_comment` sentence "the prompt
  guard does not read them" is to be read that way.

**Free checks on `30dae1f6` (2026-11-24).** They ran on the S3-004a working tree at HEAD `77dfb984`, just before the
commit; the commit holds exactly those files, and the merged-tree runs reproduce the counts.
- **Frontend:** the full suite, 291 files, 6,871 passed with 6 expected fails (strict sentinels: the CP2.1 27-of-32
  floor and the five forms R9-1 left out). TypeScript has 0 errors and ESLint is clean.
- **Backend:** 3,080 passed with 6 xfailed across 8 files; the snapshot `--check` is up to date.
- **Mutants:** 556 of 556 killed by a correctness test (541 by a behaviour case; 15 pinned by a closed list, each
  explained).
- **Not run:** ruff (not installed locally, and no CI workflow runs it; `mithril-backend/pyproject.toml` configures
  it).

**Integration rehearsal (2026-11-24; before the merge `45f09a61`).**
- **The rehearsal:** in a disposable clone, `f219eb98` with `30dae1f6` merged `--no-commit --no-ff`.
- **The merge:** no conflicts, and no file needed a textual merge. No path is changed on both sides; this register
  file is changed on the integration side only.
- **The checks on the merged tree:**
  - frontend 294 files, 6,986 passed with 6 expected fails (295 files, 7,007 passed with the integration test below);
  - TypeScript and ESLint clean;
  - backend 3,113 passed with 6 xfailed across 14 Step 3, look and identity files;
  - snapshot `--check` up to date.
- **CP2.4 against S3-005's hook:** the scan and order tests pass, and the six sort mutants fail on the merged hook.
- **A gap found:** CP2.4's scan reads `rc3Identity.ts`, while since CP1.2 the anchor is chosen through `nextDrawing.ts`
  and `useRc3Identity.ts`, and no committed test checks that the anchor ignores the description. The merge adds an
  integration test for both, `useRc3Sheets.integrationScan.test.ts` (gap row in "Open verification gaps").
- **Record:** `S3_004A_S3_005_INTEGRATION_AUDIT_2026-11-24.md`.

## S3-006: Step 1 protagonist check and glossary save order (owner approval of 2026-11-24; `a0e47cf0`, review fix pass `50f8cb55`; pushed with `57153277`)

| Step | State |
|---|---|
| Approved | 2026-11-24, by the owner: "strictly limited to RC3 projects"; Pipeline A unchanged; regression tests for both issues; legacy compatibility checked; no push, deployment or switch; a report before the commit |
| Implemented | `a0e47cf0` on `feat/rc4-s3-006-step1-fixes` (from `682d8bb2`), committed on the owner's instruction after the report |
| Integrated | Fast-forwarded into `integration/rc4-redesign` on the owner's instruction (`--ff-only`, no merge commit) |
| Pushed / deployed | Pushed with `57153277` on 2026-11-24 at 19:39 +0700, on the owner's instruction (CI run 45395683927 succeeded; it does not run S3-006's tests) / not deployed (Vercel blocked the deployments for this Git author). Behind no switch, so a deployment is what makes it live |
| Independently reviewed | Yes, 2026-11-24, on `7c9d64e4`: **APPROVE WITH NON-BLOCKING FINDINGS** (two AI reviewer agents, not human reviewers); no Critical, High or Medium finding (below) |
| Review fix pass | `50f8cb55`, on the owner's instruction of 2026-11-24: F1 and F4 fixed, this register's wording corrected; not re-reviewed |

**What it changes.** Both findings come from the Step 3 audit of 2026-11-22 (C-42, R-13). Files:
`mithril-backend/app/core/id_converter_qa.py` and `mithril-backend/app/workers/handlers/id_converter_generation.py`.
- **C-42.** The "exactly one protagonist" QA check read `isProtagonist`, which no glossary carries (the glossary schema
  has `role`), so it failed on every glossary. For an RC3 project, `evaluate_protagonist_role_qa` counts CHARACTER
  entities with `role: "main"` and passes with 1 to 3. The glossary prompt defines `main` as the protagonist and
  co-protagonists and limits it to "1–3 characters maximum" (all three glossary prompts); a test fails if the prompt's
  limit and the check's `MAIN_ROLE_LIMIT` drift apart. "Exactly one" was the alternative put to the owner; the owner
  had the change committed with 1 to 3. The item keeps its key (`single_protagonist`) and its metric keys, so the
  report keeps its shape; nothing in the frontend reads the item, and no reroll rule uses it.
- **R-13.** The glossary was saved before `repair_tag_prefixes`, although the comment there said the stored glossary
  saw the repaired IDs, so a stored glossary could keep an ID that the chained batch, the job's result and the QA
  report no longer used. An RC3 project now saves after the repair; the save still comes before the batch is chained,
  and a failed save still fails the job before it. The misleading comment is corrected.

**Which projects.** `_is_rc3_project` reads the project's `projectType` through the RC3 run service, as RC3-01's
`_tagging_mode` does, and compares it with `RC3_PROJECT_TYPES` (`text-to-video-rc3`, `webnovel-trailer-rc3`).
Pipeline A's types, a project with no type, no project document, a failed read and (since the review fix pass
`50f8cb55`) a `projectType` that is not a string all run the old order and the old check. Every glossary job therefore
reads the project document once per attempt.

**Legacy.** Glossaries stored before are not rewritten; nothing migrates. Job documents and their QA reports keep what
they recorded. A later Step 1 run on an older RC3 project stores repaired IDs. A place keeps its location number
because the location registry's key ignores `L_` (`CAFE` and `L_CAFE` are one key, so no alias is added), except for
an ID whose prefix the repair doubles (known limits). The #771 diff records a rename only when a job saves over a
stored glossary: Step 1 started from the page first clears it (tested: the diff on its own). Pipeline A
keeps both defects, as instructed: the same glossary run both ways differs only in the stored glossary and the
protagonist item (tested).

**Free checks (2026-11-24).**
- `tests/test_id_converter_s3_006.py`: 29 of 29: the role check (0 to 5 mains, characters only, `isProtagonist`
  ignored, the report's shape, the prompt's limit), the job for both RC3 types, five non-RC3 project types, no type
  and no project, a failed read and a failed service, the RC3 and Pipeline A runs compared, a failed save and a
  failed repair, and the two legacy cases. The registry tests' wiring
  (`test_id_converter_character_registry.py`) now fakes the project read, so no test reaches a real Firestore.
- Every backend test file in its own process (460 files), offline: identical to an untouched `git archive` copy of
  `682d8bb2`, apart from the new file and one probe test file (5 tests) that failed only in the copy (it reads the repository's
  `eval/` folder, which the copy did not include). The remaining failures are the known baseline ones
  (`test_rc3_gate`, `test_rc3_neighbour_redraw`, `test_rc3_shot_budget`; `test_worker_validation_failure.py` does
  not import in this virtualenv), the same on the copy.
- 16 of 16 mutants killed, among them: an RC3 save before the repair, every project saved after it, the flag not
  passed or passed for every project, a failed read counted as RC3, exactly one main, no upper limit, any entity type
  counted, the item key renamed, the limit changed.
- After the fast-forward, in the main checkout: S3-006 29, QA 16, registries 5 and 6, place tags 16, span tagging 8,
  glossary versioning 14, prompt guards 130 and 4.
- **Not run:** ruff (not installed locally, run by no CI workflow), CI (not pushed), the full backend suite in one
  process, a glossary job against a real Firestore, a browser (nothing on a page changes).

**Independent review (2026-11-24).** Two AI reviewer agents (not human reviewers), each given the code and the
approved scope, not the author's report: one on C-42, R-13 and stored data, one on RC3 isolation, Pipeline A and side
effects. Verdict: **APPROVE WITH NON-BLOCKING FINDINGS**. Their own checks: 13 of 13 and 16 of 17 mutants killed (the
survivor, an `endswith("-rc3")` test, behaves the same with today's two RC3 types); 320 Pipeline A or untyped
scenarios (project shapes, switch combinations, failure modes) identical to an untouched copy of `682d8bb2` in every
recorded effect; 128 RC3 scenarios differing only in the stored IDs, the protagonist item and `overall_pass`. The
author checked F1, F2, F4 and the wording finding against the code before the fix pass.

| Finding | Severity | State |
|---|---|---|
| F1: a `projectType` that is not a string (a list or a map) raised in `_is_rc3_project`; the job failed as a retryable error and repeated its model call on each retry, in any project, Pipeline A included | Low | **Fixed** in `50f8cb55`: only a string is compared; a test covers a list, a map, a set, a number and bytes |
| F2: the admin QA rollup (`qa_rollup.py`) groups by job type and item, so RC3's role rule and Pipeline A's `isProtagonist` rule share one `single_protagonist` row, with the first label it reads | Low | Open: owner decision (accept it, or a separate item key for RC3, which changes the report's shape) |
| F3: `repair_tag_prefixes` is case-sensitive, so `l_cafe` becomes `L_l_cafe`; before S3-006 only the batch had such an ID, now an RC3 glossary stores it too, and a re-run would number that place anew | Low (existing) | Open: outside S3-006's scope; owner decision on a follow-up |
| F4: the Pipeline A and RC3 comparison test failed with `ID_CONVERTER_PLACE_TAGS_ENABLED=true` (set in the local sandbox `.env`) | Low (test) | **Fixed** in `50f8cb55`: the test runs with that setting off and on |
| F5: a failed project read runs an RC3 project the old way, with only a log warning; nothing on the job says which way it ran | Low (by design) | Open, optional: within the approved "runs as before" |
| Wording: `a0e47cf0`'s message and this register said a re-run adds a location alias and records the rename; "no request to a model changes" did not mention the later RC3 steps | Informational | Register corrected in place (section "Corrections to earlier statements"); the commit message stays as written |
| The series registries run before the repair (an older order; both registries off by default); CI runs only the prompt guards, so these tests do not run in CI; duplicate main entries count separately; a `text-to-video` project in the RC3 Script lane is not RC3 here | Informational | Recorded |

**After the review fix pass `50f8cb55`.** `test_id_converter_s3_006.py` 35 of 35, also with
`ID_CONVERTER_PLACE_TAGS_ENABLED=true`, and with that, the two registries, span tagging and source facts all set on;
17 of 17 mutants killed (the 16 above and the F1 string check removed). Every backend test file in its own process:
460 files, the same results as the first S3-006 sweep apart from the new file's 35 tests
(and the same as the untouched copy of `682d8bb2` apart from that file and the probe test the copy could not run).

**Open.** The owner's decisions on F2 and F3; deployment. (Pushed on 2026-11-24 with `57153277`; CI run 45395683927
succeeded.)

## Known issues outside M0 (owner decisions, not changed by M0)

**Stale config in Draw (pre-existing; reproduced on the pre-M0 code). Fixed by `140d3438` (CP1.1; pushed 2026-11-23;
section "CP1.1: the stale-config Draw fix"); kept here as the record of the defect.** In
`src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts`, `draw` is a `useCallback` whose dependencies are
`[projectId, customApiKey, currentProject, run, setState, patchRow]`; the server config is not among them.
`useRc3Config` returns null on the first render of every mount. So when the config arrives after `draw` was made
(likely when Step 3 opens with the run and project already loaded), `submitSheetJob` and `defaultPrompt` read the
config of that first render:
- `config?.identityAssets` is read as off: the prompt keeps the printed-label wording, and the variant anchor (the base
  character's face crop and the "same person" sentence) is not fetched or sent;
- the prompt sent differs from the prompt shown in the box;
- `pipelineSettings` (the genre) can be stale the same way.

It cannot send a wrong image (the config only goes from unknown to known within a page load); it sends the request
as if identity assets were off, until the run or project changes and `draw` is made again. M0's own guard reads the
config through a ref and is not affected. **Effect on S3-005: a link the owner saves may be ignored by the next
draw**, so the card never says a sheet was drawn on another face, nor that the next draw will follow the link. **Required future change:** Draw reads the current
config (through a ref, or by waiting until the config is known), with a test where the config arrives late for
identity assets and the variant anchor, and a check that the prompt sent equals the prompt shown. It changes the live
identity-assets drawing request, so it needs the owner's decision. (Decided 2026-11-23: option A, through refs; done
in CP1.1, `140d3438`, with those tests, T1–T4.)

**The live backend word lists.** `rc3_scene_graph._IDENTITY` (keyframe LOOK filter, staging, visual check) and
`character_facts_lint._TRANSIENT_PATTERNS` (Step 1 glossary check) have the substring and mixed-script defects the
M0 review found ("chairman" read as hair, "머리가 좋은" as hair, "blood가" not read). M0 leaves them unchanged and
pins their answers (`tests/test_rc3_step3_look_terms.py`). Fixing them changes Step 1 and live image requests: owner
decision.

## Where Step 3's classification runs

- **Runtime:** only the page, `src/lib/rc3/sheetLook.ts`, reading `mithril-backend/app/core/rc3_step3_look_terms.json`.
- **Backend:** `mithril-backend/app/core/rc3_step3_look.py` reads the same file and builds byte-identical patterns,
  but no live code path imports it (a test checks that). It is deferred support code for the tests; there is **no
  frontend/backend runtime parity**, only a tested agreement between the two implementations.
- **Part b** (the guard) exists on the page only.
- **S3-004 a CP2.1–CP2.3 (`30dae1f6`, merged by `45f09a61`):**
  - The exclusion phrases (`lookExclusions`) are masked by `lookOf` / `look_of` only. The guard's look test calls
    `lookOf`, so the guard sees the exclusions through it; the guard's output is unchanged against `77dfb984`.
  - The parity snapshot is written only by `mithril-backend/scripts/generate_rc3_step3_look_snapshot.py`; a test
    compares the file with what the script writes, so a stale snapshot fails.
  - The generated cases (`generated_cases`) live in the backend copy, which is still read by no live path.
  - The page reads the classifier in two places only: the mark (`Rc3SheetsStep.tsx`) and the guard
    (`sheetPrompt.ts`). The sheets hook imports one type from it; the identity anchor (`rc3Identity.ts`,
    `nextDrawing.ts`) and the identity hook do not read it.
- **S3-004 b fix pass (`3d27a779`):** the guard also calls `lookOf` to decide whether an English adjective run ends in
  a look phrase (B2), so the classifier's answers shape the guard's suggestions there too. The guard's output changed
  in that pass (OD-1 and B2; the guard fixture records each change with its reason); the classifier, its lists and the
  parity snapshot did not.

## How the free checks were run

- Backend, offline (`--network none`) in the test image, **last run in fix pass 3** (the full suite not since:
  Docker/Colima stay off on the owner's instruction; it is not evidence for fix passes 4 to 9):
  `docker run --rm --network none -v "$PWD/mithril-backend:/app" -w /app mithril-backend-test:local python -m pytest -q -p no:cacheprovider tests`
- Backend, the seven M0 test files only (2026-11-23; recorded here after the page-wiring review): a dedicated
  virtualenv outside the repo (`~/.venvs/mithril-backend-test`, Python 3.12.14; the test image uses 3.11), installed
  from PyPI outside the sandbox from `mithril-backend/requirements.txt` plus `pytest>=8.3.0` and
  `pytest-asyncio>=0.24.0,<1.0`, which resolved to pytest 8.4.2 and pytest-asyncio 0.26.0 (held below 1.0 because
  `tests/conftest.py:12` redefines `event_loop`, which 0.26 warns will become an error; `pyproject.toml` itself sets no
  cap). pytest ran inside `sandbox-exec`: all network denied, writes only in a scratch folder, credential stores and
  the repo's `.env` files unreadable (no `.env` exists where `app/config.py` would read one). The seven files M0 added
  or changed: `test_rc3_direction_core.py` 185, `test_rc3_identity.py` 22, `test_rc3_identity_links.py` 8,
  `test_rc3_step3_look.py` 1,256, `test_rc3_step3_look_terms.py` 44, `test_rc3_step3_regression.py` 3,
  `test_rc3_step3_switches.py` 13: **1,531 collected, 1,531 passed**, each file alone and all together; 2 deprecation
  warnings (the `event_loop` redefinition; Starlette's renamed 422 constant). The backend tree was HEAD's; no repo file
  was written (no `.pytest_cache`, no new `__pycache__`). **Not run:** the other backend test files (optional under
  the owner's Option A; 462 in `mithril-backend/tests`, 458 of them at its top level), real Firestore or an emulator
  (not a push prerequisite under Option A; required before a deployment against a real Firestore; the identity tests
  use the in-memory store `tests/rc4_ledger_firestore.py`). **Limitation:** the saved outputs (collection, per-file
  and combined results, the installed versions, the sandbox profile) record the results, not the full command line,
  working directory or environment, so the run cannot be reproduced from them alone; the commands were reported
  at the time (`env -i`, `python -B -m pytest -p no:cacheprovider --basetemp=<scratch>`, run from `mithril-backend/`),
  and the `pip check` result (no broken requirements) was reported, not saved.
- Frontend: `npx vitest run`, `npx tsc --noEmit`, `npx eslint <files>`, `npm run i18n:check`.
- CI mirror (2026-11-23, at `c20f7a8f`, after the owner chose Option A): the checks `.github/workflows/ci.yml` runs
  that had not run locally. Each ran inside `sandbox-exec` (network denied, writes only in a scratch folder, credential
  and `.env` files unreadable) under `env -i` with only `HOME` and `TMPDIR` (both in the scratch folder), `PATH`,
  `LANG`, and for the frontend `NEXT_TELEMETRY_DISABLED=1` and `CI=1`; the repo's `git status`, ignored files
  included, was the same before and after, and no new `__pycache__` appeared in `mithril-backend/`.
  - `npm run lint` (CI's command; run as `npm run lint -- --cache-location <scratch>/`, because with the default cache
    ESLint would write `.next/cache/eslint` in the repo; a fresh cache lints everything, like CI's fresh checkout; a
    first try with `--no-cache` stopped at once because ESLint then deletes the existing cache file there, which the
    sandbox refused, so nothing changed): exit 0, **0 errors**, 252 warnings in 115 files, none in a file M0 changed.
  - `npm run i18n:generate -- --check`: the `tsx` command could not open its local socket in the sandbox (`listen
    EINVAL`), so the same script ran as `node --import tsx scripts/generate-translations.ts --check`: "✓
    src/lib/i18n/translations.generated.ts is up to date", exit 0 (the check mode writes nothing).
  - Backend prompt guards, CI's two files (`python -B -m pytest tests/test_prompt_lockfile.py
    tests/test_prompt_version_guard.py -q -p no:cacheprovider`, from `mithril-backend/`; both only read the repo:
    `prompts.lock.json` against the registered templates, and an AST scan of `app/workers/handlers`):
    **134 passed** (lockfile 130, version guard 4), exit 0, no warnings.
  - Differences from CI: Node v24.22.1 here, Node 22 in CI; Python 3.12.14 here (the existing virtualenv
    `~/.venvs/mithril-backend-test`; no Python 3.11 on this machine), 3.11 in CI; that virtualenv holds the whole
    `requirements.txt` (jsonschema 4.26.0, CI's pin; pydantic 2.14.4), where CI installs only pytest, pydantic and
    jsonschema. CI itself had not run on the M0 commits then (nothing was pushed); after the push of 2026-11-23, CI
    run 45156797615 succeeded on `bf3e0193`.
- Step 3 page wiring (2026-11-23): every command inside `sandbox-exec` (network denied, writes only in a scratch folder,
  credential and `.env` files unreadable, `env -i`), vitest with a scratch config whose cache is outside the repo; the
  translation check as `node --import tsx scripts/check-translations.ts` (the `tsx` command opens a local socket, which
  the sandbox refuses). Controls through a scratch Vite plugin that swaps a module for a scratch copy. The independent
  review of 2026-11-23 ran the same way, each AI reviewer agent in its own scratch folder and sandbox.
- Goldens: `mithril-backend/tests/fixtures/rc3_step3_regression/`. They were written from the code before M0 and must
  never be edited by hand. A mismatch means a change reached a request with the switch off.
- Look evidence, kept apart: `rc3_step3_look_expected.json` (answers written from meaning before the run; correctness),
  its `heldOut` set and `knownLimitations`; `rc3_step3_look_cases.json` (a snapshot the backend copy generated; parity
  only, not correctness); `rc3_step3_guard_expected.json` (guard outputs written from its rules before the run; any
  output changed after a run says so in its `why`).
- Offline browser check: a throwaway harness, git-ignored in the worktree (`.claude/m0-harness/`), rendered the real
  Step 3 page on a copy of the recorded test project. Database, backend and provider paths were stubbed; requests were
  recorded and refused, so nothing was sent.
- Fix passes 4 and 5: the backend test image could not be used (Docker/Colima not started on the owner's instruction)
  and the host Python has no FastAPI, pydantic, pytest or Firestore client. Fix pass 5 ran the new transaction tests on
  host Python with a throwaway runner outside the repo (stand-ins for the Google modules and pytest's decorators; the
  real save method's source loaded verbatim). That is not a pytest run and proves nothing about a real Firestore.
- Fifth to seventh re-reviews: the identity tests (and in the seventh, the switch tests) ran on a host runner with the
  real FastAPI, pydantic and google-cloud-firestore modules of an existing virtualenv of another checkout (no pytest
  there), network denied by `sandbox-exec`; not pytest, and the data stayed in the in-memory store.
- Fix pass 8: frontend only (no backend file changed). Old-code controls ran the new tests against copies of the fix
  pass 7 panel and hook through a scratch test config outside the repo.
- Eighth re-review and fix pass 9: every vitest run used a scratch config whose cache is outside the repo (the default
  config writes `node_modules/.vite/vitest/…/results.json`, which other worktrees share through a `node_modules`
  symlink). Fix pass 9: frontend only (no backend file changed); controls against copies of the fix pass 8 panel and
  hook, and mutants of the current files, through scratch configs outside the repo.
- Ninth (final) re-review: the same scratch configs; full suite 2 of 2 runs passed (286 files, 5,093 tests; one while the
  reviewers ran, one idle); identity files 10 of 10 (175 tests); request-text regression 120 of 120; TypeScript, ESLint on
  the 30 changed files and the translation check clean; the backend identity and switch tests on the host runner (not
  pytest; real FastAPI, pydantic and google-cloud-firestore modules of another checkout's virtualenv; network denied)
  24 of 24, with the guard and version mutants each failing 3 tests.
- F9-1 targeted fix: frontend only (no backend file changed); the same scratch configs; the comparison with the
  committed baseline used copies of the `f1df6ef1` panel and hook read with `git show` (no worktree, no checkout).
- F9-1b targeted fix: the panel only (no hook or backend file changed); the same scratch configs; comparisons with
  copies of the `ec15cc76` and `f1df6ef1` panel and hook read with `git show`; full suite 2 of 2 runs passed (288 files,
  5,127 tests). Option A: the panel and one new translation row (`rc3_identity_conflict_same`, regenerated with the
  project's generator); controls against the `ec15cc76` panel and the panel as first re-reviewed; full suite 2 of 2 runs
  passed (288 files, 5,133 tests).
- Option-A re-review: the same kind of scratch configs (one folder per reviewer agent, caches outside the repo); the
  panel before option A (a hash-checked copy) and the `ec15cc76` panel (read with `git show`) swapped in through a
  scratch Vite plugin; 335 of 335 identity tests; full suite 2 of 2 runs passed (288 files, 5,133 tests); TypeScript,
  ESLint and the translation check clean; the held mutants in "F9-1b targeted fix" re-run before the commit. Not run:
  the backend pytest suite, a real Firestore or an emulator, the real page wiring, a browser.
- S3-007 (2026-11-23/24; results in section "S3-007: what it compares"): the backend with the same virtualenv
  (`~/.venvs/mithril-backend-test`; pytest 8.4.2, pytest-asyncio 0.26.0), `python -m pytest -q -p no:cacheprovider`
  from `mithril-backend/`, **not** inside `sandbox-exec`; the frontend with `vitest run --no-cache` from the S3-007
  worktree (whose `node_modules` is a symlink to the main checkout's; its `node_modules/.vite` was checked unchanged
  after each run), `tsc --noEmit`, `next lint`, `npm run i18n:check` and `npm run i18n:generate -- --check`. The
  baselines were `git archive` copies of `d49773fa` and `55cc67cf` in a scratch folder; full-suite results were
  compared by test id (backend) and by test name (frontend). After the fast-forward, the S3-007 checks ran again in
  the main checkout, whose `git status` stayed clean.
- S3-004 b fix pass and M0 close-out (2026-11-24): the frontend with `vitest run` through a scratch config outside the
  repo (its cache outside the repo), `tsc --noEmit`, ESLint on the changed files, `next lint`, `npm run i18n:check` and
  `npm run i18n:generate -- --check`; the backend with `python -m pytest -q -p no:cacheprovider` and
  `PYTHONDONTWRITEBYTECODE=1` on the Step 3 look, terms, switches and regression files, the identity and identity-link
  files and the two prompt guards, plus the snapshot generator's `--check`; every command inside `sandbox-exec`, the
  network denied and writes limited to a scratch folder. Mutants were scratch copies swapped in through a Vite alias.
  The offline browser check bundled the real Step 3 page from this checkout with every Firestore, backend and provider
  module stubbed, and drove it in headless Chromium (a Playwright build already on the machine), every request other
  than the page's own blocked and logged (none attempted). Not run: ruff, the full backend suite, real Firestore or an
  emulator, CI.
- S3-007 R-M1 and R-M3 (`9d73e884`, 2026-11-24): the same sandboxed commands; every backend test file in its own process
  (several files in one process fail on the virtualenv's event-loop fixture). The four backend files with a failing
  test were run again on an untouched `git archive` copy of `8c887f99` in a scratch folder: the same test fails in each.
  Mutants: scratch copies of the backend and Vite-aliased copies of the page files. Not run: ruff, the full backend
  suite in one process, real Firestore or an emulator, CI, a browser.
- S3-006 (`a0e47cf0`, 2026-11-24): the backend virtualenv (`~/.venvs/mithril-backend-test`), `python -m pytest -q -p
  no:cacheprovider` with `PYTHONDONTWRITEBYTECODE=1`, inside `sandbox-exec` with IP network denied, with Google's
  default credentials pointed at an empty folder and no service-account setting, from the S3-006 worktree, then from
  the main checkout after the fast-forward. Every backend test file in its own process on the change and on an
  untouched `git archive` copy of `682d8bb2` in a scratch folder, compared file by file. Mutants: scratch copies of the
  two backend files. Not run: ruff, CI, the full backend suite in one process, real Firestore. The review fix pass ran
  the same way; the reviewer agents used the same offline runners and their own scratch copies (probes, mutants, a
  differential probe against `682d8bb2`), and changed nothing in the repository.

## Known limits

- Free checks prove what would be sent. They prove nothing about a picture, a clip or a voice.
- The look lists are word lists on mostly Korean text: an unlisted look word is missed by part a; an idiom or an
  occupation built on a look word can be read as a look (see `knownLimitations`).
- Part b removes only whole clauses matching its two rules; a personality or scene phrase inside a clause that also
  says something else stays in the prompt, by design. Since fix pass 4 it also keeps a removable clause after a name
  or noun ending in ㄴ or ㄹ that is not in the look lists (나린, 소년), after a word ending in a connective-like syllable
  (가면 is listed; 태도, 비서 are not), on a bulleted line ("- 소심한 성격"), and when a quotation or bracket is left
  open. These keep text; they never lose it.
- The S3-005 save is one transaction by design (fix pass 5); that is shown on the in-memory store and by reading the
  SDK source only, not against a real Firestore, and the full backend pytest suite has not run since fix pass 3 (the
  seven M0 test files passed under pytest on 2026-11-23, on the same in-memory store; under the owner's Option A the
  full suite is optional, and the real Firestore check is required before a deployment, not before a push).
- S3-004 b suggests only (O-11); its switch stays off. `c0f63388` (merged as `8db3249c`) and the fix pass
  `3d27a779` fix the defects its row lists, after the integrated review of 2026-11-24; all three were pushed with `c9ae5dde` on 2026-11-24 (CI run 45383577012 succeeded). Its
  suggestions come from bounded word lists and clause rules: English nouns no list knows (expression, grin, posture)
  and Korean heads after an English personality word are not read as looks, and when in doubt the text stays. Known
  limitations in its row.
- **S3-004 a under O-5 (`30dae1f6`)** is a bounded vocabulary, not a morphological analyser:
  - unlisted words and constructions may stay undetected;
  - accepted held-out misses: 투성이 compounds and the particle 에다;
  - left out by the owner in R9-1: the stem ending 했었다 (곱슬했었다; its R4 label awaits a separate review) and,
    after a vowel, 라, 라서 and 라는 (they would read 모자라다 as 모자);
  - found by review R11, recorded as owner options: endings no one proposed (흑발입니다, 날씬해요, 대머리여서,
    금발인데도, 잘생겼잖아); 안대 read as a verb with the new forms (손 안대면); homographs (구두나 서면으로, 모자인데
    "mother and son"); non-assertive uses (금발이면 좋겠다, 날씬할까?); 눈동자색 is not a look term.
- **S3-007 (`43539ac8`)** compares addresses, not pictures: a picture redrawn at the same address with the same stamp
  is invisible (accepted with O-9), and by O-8 a direction made before enforcement is never refused for its picture.
  Its comparison is checked on fixtures and in-memory services only, not against real Firestore data. Since `9d73e884`
  the approval checks the sheets too; a sheet changed between that check and the approval's commit is caught by every
  later step, not by the approval.
- **S3-006 (`a0e47cf0`)** changes RC3 projects only: Pipeline A keeps C-42 (its check still fails on every glossary)
  and R-13 (its stored glossary can still keep an unrepaired ID). The RC3 check trusts the model's `role`; it does not
  judge whether the right characters are `main`. Stored glossaries are fixed only when Step 1 runs again. Review
  findings left open: the admin QA rollup shows RC3's and Pipeline A's protagonist rules in one row (F2), and the
  prefix repair doubles a lowercase or hyphenated prefix (`l_cafe` to `L_l_cafe`), which an RC3 glossary now stores
  and which a re-run numbers as a new place (F3, older than S3-006).

## Open verification gaps (not decisions; each prevents activation)

| Gap | What is missing | State |
|---|---|---|
| Backend pytest | The full backend suite (462 test files); the seven M0 files (incl. the identity transaction and route tests and the switch tests) have run | Partly run: the seven M0 backend test files under pytest on 2026-11-23, 1,531 of 1,531, in an isolated no-network environment (section "How the free checks were run"; the saved outputs do not record the full command line or environment). The full backend suite has not run since fix pass 3 and is not described as passed. **Not a push prerequisite under the owner's Option A (2026-11-23): optional additional confidence.** If it is run, compare it with the merge base `2b390aba`: earlier full runs on this branch line in the backend test image (around 2026-11-18; recorded outside this register, not re-checked here) each had the same 8 environment failures (`test_audit_adaptation_places::test_is_inside_repo`, five in `test_probe_character_source_facts`, `test_propose_series_groups::test_refuses_path_inside_repo`, `test_rc3_gate::test_every_rc3_route_is_gated`). A per-file sweep of `04566c69` (2026-11-24; each test file in its own process, against `2b390aba`; `docs/audit/backend/BACKEND_PER_FILE_BASELINE_2026-11-24.md`, git-ignored, in the S3-004 a worktree) found 0 new failures and 5 pre-existing failures identical on both; all 10,601 tests present on both had the same outcome. It is not a full-suite run, and the five local commits after `04566c69` are not in it. On `9d73e884` (2026-11-24), a per-file sweep of the 236 RC3 and prompt-guard files: 232 pass, and in each of the other 4 one test fails identically on `8c887f99` (`test_rc3_gate::test_every_rc3_route_is_gated`, `test_rc3_neighbour_redraw::test_ffmpeg_reads_the_clips_last_frame_for_real` (no ffmpeg in the sandbox), `test_rc3_shot_budget::test_rc3_clips_ask_for_the_plan_length_exactly` and `test_rc3_voice_language::test_v3_and_v2_lines_carry_their_options_into_request_and_cache`): baseline failures, not regressions, and not fixed here. Their causes (2026-11-24, each run on copies of `04566c69` and HEAD): `test_rc3_gate`, this venv's FastAPI 0.165 keeps each included router as one route with no `path` (`requirements.txt` does not pin FastAPI), so the test finds no RC3 route; `test_rc3_neighbour_redraw`, no ffmpeg on this machine; `test_rc3_shot_budget`, the venv's event-loop fixture (the test passes alone); `test_rc3_voice_language`, the sandbox's `/tmp` restriction (it passes when its fixed `/tmp/x.mp3` may be written). Identical at `04566c69` and HEAD; not regressions; no test changed. Open (optional) **2026-11-25:** run, offline. One process per file: 490 files, 483 pass (14,505 tests), 7 do not (section "M0 close-out pass"; none from M0). The whole suite in one process (on `076d6164` plus the close-out tests as they stood then): 2,872 failed, 11,859 passed, 35 skipped, 7 xfailed; 2,869 of the failures are this venv's "no current event loop" error, and every file that fails there for another reason also fails alone. |
| Real Firestore or emulator | The guard's conflict detection (also when the guard does not exist yet), the failed-create error at commit, rollback after a failed commit, conflicts raised during reads | Not run; needs approval (O-14 in the CP0 register; not approved as of 2026-11-24). The in-memory store and SDK source reading are not this. **Under the owner's Option A: not required before a push; required before a deployment that runs this backend against a real Firestore with identity assets on** (an emulator, or a dedicated project no one else uses; the sandbox Firestore is shared). Real Firestore concurrency stays unverified until then. 2026-11-24: this machine has no Java runtime and no emulator jar; `firebase-tools` 15.28.1 is in `node_modules`. The check needs both installed (approval, O-14); still open **2026-11-25:** the integration tests are written (`tests/test_rc3_identity_emulator.py`, 11, skipped unless a local emulator is set; their bodies pass on the in-memory store, which says nothing about Firestore). Not run: no Java runtime here, and O-14 is not approved. Plan: `docs/audit/m0-remaining-blockers/O14_AND_RULES_TEST_PLAN_2026-11-25.md` (git-ignored). **Updated 2026-11-25:** O-14 approved by the owner and run on a local emulator: 9 of 11 on `f4902347`, then, since `dde51aeb`, **emulator PASS: 11 passed, 0 skipped, 17 runs** (section "Pushes and O-14 on the emulator"). **Real Firestore: not verified**; this gap stays open for it. |
| Guard switch on the page | `useRc3Sheets.ts` reads the guard from `config.step3SheetPromptGuard`; the server sends `step3Foundation AND rc3_step3_sheet_prompt_guard_enabled` as that key (`rc3_approvals.py:327-328`). A page that read `step3Foundation` instead would turn the guard on with the foundation switch alone, and every frontend test then (about 5,000) still passed; only the backend AND and its test (`test_rc3_step3_switches.py`, 13 of 13 under pytest on 2026-11-23) protect it | **Closed by `14a081be`** (tests only; committed 2026-11-24, pushed with `c9ae5dde`, CI run 45383577012 succeeded; not independently reviewed): a hook test and a real-page test fail if the page reads the guard from the foundation switch, and only they (5,013 other Step 3 and `lib/rc3` tests pass with that fault) |
| Hook config wiring | A hook that hard-codes identity assets off still passed every test; the goldens call the prompt builder, not the hook | **Closed for Draw by CP1.1** (`140d3438`, pushed 2026-11-23): T1, T2 and T4 assert that a draw with identity assets on sends the identity read, the anchor and the identity wording, and T3 that the genre the box shows is sent. CP1.4 (`0a43e487`) adds page-level tests with the real hook under the real page: removing the config ref's write, or `run` from `draw`'s dependencies, fails them. The guard's switch key stays a separate gap (row above) |
| S3-004 a ordering | A ranking inside the sheets hook's `sameEntity` memo (by sheet, face or build) passes every test | **Closed by CP2.4** (`77dfb984`, merged by `45f09a61`): real-hook order tests with drawn rows plus a source scan of the memo. Rerun on 2026-11-24 against the merged hook (`f219eb98` with `30dae1f6` merged, no commit): all six mutants fail CP2.4's two files and the whole Rc3Script folder (1,641 tests); the M0 test in `useRc3Sheets.test.ts` that already caught the regex face sort at `d49773fa` still does. |
| Identity-anchor scan after CP1.2 | CP2.4's scan pins that `rc3Identity.ts` never reads the look lists; since CP1.2 the anchor is chosen through `nextDrawing.ts` and `useRc3Identity.ts`, which no scan covers (neither reads the lists today) | **Closed by the integration test merged with S3-004 a** (`45f09a61`; found by the integration audit, 2026-11-24, whose reviewer rated the gap Major). `useRc3Sheets.integrationScan.test.ts` (21 tests) walks every import of the three anchor files and fails if one reaches the look module, its list or the guard helpers, and checks by behaviour that `rc3NextDrawing` gives the same anchor whatever the description. It catches 11 of 12 anchor mutants, five of which (and two hand-written look checks) pass every committed test; the twelfth, the hook dropping the identity list when the guard leaves text out, is caught by S3-005's `useRc3Sheets.test.ts`. Not covered: a look check written into the sheets hook itself (its draw path around `rc3NextDrawing`); a hook-level test is a follow-up |
| ruff on the S3-004 a Python files | Not installed locally; syntax checks only. No CI workflow (`.github/workflows/`) runs ruff; `mithril-backend/pyproject.toml` configures it | Open: needs a local install or a CI step |
| S3-007 review | SW-1 and CP3.1–CP3.4 (`43539ac8`) had no independent review; only the author's free checks and 19 mutants | **Closed 2026-11-24:** READY FOR ACTIVATION REVIEW (no Critical or High). Its Mediums R-M1 to R-M3 stay open as activation conditions (its row in the M0 register) |
| S3-007 in a browser | A refused direction's message (the sheet named, no Approve) and the downstream pickers with enforcement on (S7-F6: refused directions drop out with no explanation) | **Done offline, 2026-11-24** (see the S3-007 row): 36 runs, every check passed; no model or Firestore requests were made, and all test responses were stubbed locally. Not covered: the real studio shell, a deployed build, real Firestore data; those stay open. (Until then: not run in a browser; the explanation built since `9d73e884`, R-M3, was rendered in KO and EN by page tests (Storyboard, Video, Final Cut), and R-M1's page behaviour was covered by hook and page tests, not in a browser.) |
| ruff and CI on the S3-007 Python files | ruff is not installed locally and no CI workflow (`.github/workflows/`) runs it; CI's own checks ran on the push of `4ad8081f`, which contains `43539ac8` (run 45322901521 succeeded) | CI: passed (also run 45329895968 on `04566c69`). Open: ruff needs a local install or a CI step |
| S3-004 b guard | The High findings in its row; then the integrated review's B1, B2 and OD-1 | Fixed by `c0f63388` (merged as `8db3249c`) and the fix pass `3d27a779`; independently reviewed (the integrated review NOT READY, then the fix pass reviewed; final focused check: no blocker). The touching rule is reachable and tested (the "equivalent mutant" note was wrong). CI on the five commits that were local, open here until 2026-11-24, passed on the push of `c9ae5dde` (run 45383577012). **Open:** the Firestore rules for `rc3LookSuggestionKept`; no paid image validation (PV-1 not authorized) |
| Deployed SDK version | The repo pins only `firebase-admin>=6.5.0`; 2.34.1 was read, not the deployed version | Unknown |
| The real Step 3 page with the real identity hook | `Rc3Steps.test.tsx` mocks the identity hook (with an out-of-date stand-in: no `listState`, `listProject`, `lastSaved`, `reload`), so the step's wiring (the panel unmounted while identity assets are off, `refreshKey`, the remount on a project change, cards sharing one hook, the drawn-only `others` list) is tested only with the hook and panels rendered directly (T6) | **Closed by tests committed locally in `c20f7a8f`**, 14 of 14 (independently reviewed on 2026-11-23 by AI reviewer agents, PASS WITH CONDITIONS; corrected after the review, not re-reviewed; section "Step 3 page wiring"). A Step 3 composition test, not a studio-shell test. Not covered there: the studio shell, the viewport remount, the route-change path, sheet rows arriving after mount, the sheets hook's identity read before a Draw, a late refusal, a late answer over an edited draft, a real server or the proxy, real Firestore, a browser |
| Browser timing | Every identity test runs under React Testing Library's `act`, which flushes effects at once; the one-commit flashes (N3) and other effect-window orderings are not checked in a browser | Open |
| Identity sequences not tested | The 409 message after a read that fails (N4; the form's behaviour there is tested since the F9-1 fix), a second newer record during an open conflict (F9-1b; tested since the F9-1b targeted fix), a 2xx without a record (N8b), an older version arriving (N8c / L2), an edit between a reply's commit and the panel's sync effect, an identical record stored by another session during a save (I1, F9-2), a press the hook refuses recording nothing (T3), the first Cut button while busy (T5). (N5's path, a save landing after the step unmounted, is covered since by the page-wiring tests B2 and G, without requiring N5's extra read; N5 stays open, Low.) | Open |
| Crop cut and crop decision exclusion | Before fix pass 9 no behavioural test; a mutant leaving their buttons enabled survived every identity test | Closed in fix pass 9 (`IdentityPanel.crops.test.tsx`, 9 tests; the button mutant fails 8 of 9, the hook-refusal mutant 5 of 9); confirmed by the ninth re-review; the first Cut button is not covered (T5) |
| F9-1b and option A test pins | RR12-1: no test asserted the ordinary conflict text (a panel always showing the same-values text passed every panel test); RR12-2: the `{saved}` summary in the same-values text is not asserted; RR12-3 (T2): no test pins that the card's own qualifying stored save clears an open conflict (two mutants survive); `held` on the non-409 paths is tested (12a–12c) | RR12-1 **closed** by tests 13a–13d (the always-same mutant fails 4; committed locally, not independently reviewed). RR12-2 and RR12-3 open, Low backlog (option-A re-review) |
| F9-1 test pins | Two mutants of the F9-1 fix survive the repo tests (never setting `newerJudged`; dropping the `'stale'` exclusion from the own-save check); no hook-level test of the `onRefused` contract | Low / Informational backlog (F9-1 re-review) |
| Push / deploy | What a push or deploy makes live with both switches off (section "Local commit, push and deploy") | Owner decision. F9-1: fixed for the first newer record (independently reviewed, committed locally). F9-1b (Medium, live with both switches off in `ec15cc76`): fixed with option A, independently reviewed, committed locally on top of `ec15cc76`; no longer a push blocker by itself. **Release gate, the owner's Option A of 2026-11-23 (section "Local commit, push and deploy"; a local commit lifts none of it). Required for a normal push:** the CI checks passing (local mirror passed on 2026-11-23; CI runs on the push: run 45156797615 succeeded on `bf3e0193`; run 45209547153 succeeded on `aab6890c`, which carries CP1.1 to CP1.4 and their register updates); the owner's explicit push decision. **Not required before a push:** the full backend pytest suite (optional) and the real Firestore or emulator check. **Required before a deployment against a real Firestore with identity assets on:** the emulator check of the identity transaction. Already met: the page-wiring tests committed (`c20f7a8f`); RR12-1 closed by tests 13a–13d (`9797597c`); the branch integrated with `origin` (`96835d5d` fetched and merged as `0619fc97` on 2026-11-23, every M0 SHA unchanged; 7 ahead and 0 behind the fetched reference at the last verification); the owner's push of 2026-11-23 (`96835d5d..bf3e0193`, fast-forward). CP1.1 to CP1.4 and their register updates were pushed on the owner's instruction of 2026-11-23 (`bf3e0193..aab6890c`, fast-forward). The S3-005 final quality pass (`7edd4f25`) and its register update `f219eb98` were pushed on 2026-11-24 (local reflog; the push decision and its CI run are for the owner to confirm). Confirmed later by the M0 activation register review (2026-11-24): pushed on the owner's instruction; CI run 45299444685 succeeded. S3-004 a's merge (`45f09a61`) with its register record `55cc67cf` was pushed on 2026-11-24 at 09:06 +0700, and the test-only `59bcae62` at 09:18 (on the owner's instructions; CI failed on `55cc67cf`, run 45309961579, a test timeout, and succeeded on `59bcae62`, run 45311379659). S3-007 (`43539ac8`), its register updates (`ac342520`, `bc855534`), the S3-004 b register record (`43b11e45`) and P1 (`43ccf320`) were committed locally; after a read-only pre-push audit the owner decided on 2026-11-24 to correct this register and then push them with the correction (`4ad8081f`); pushed at 10:56 +0700 (`59bcae62..4ad8081f`), CI run 45322901521 succeeded in both jobs (ruff and the full backend suite still unverified). `04566c69` was pushed at 11:57 +0700 (CI run 45329895968 succeeded; the push decision unverified). The five commits after it (`c0f63388` to `14a081be`), then `8c887f99`, `9d73e884`, `29f8a089` and `c9ae5dde`, nine in all, were pushed on the owner's explicit authorization of 2026-11-24 at 18:22 +0700 (`04566c69..c9ae5dde`, fast-forward, no force; `origin` checked to be still at `04566c69` just before); CI run 45383577012 succeeded in both jobs. Nothing is deployed: Vercel blocked the deployments of `toonyz-mithril` and `mithril-sandbox` on `c9ae5dde` (this Git author has no access to the Vercel projects; not a CI result). A deployment stays open: it is the owner's decision, and one against a real Firestore with identity assets on still needs the emulator check |
| CI on the local commits | `c0f63388`, `8db3249c`, `74249377`, `3d27a779` and `14a081be` (S3-004 b, its register record, its fix pass, the switch-isolation tests), then `8c887f99` (this register's readiness update) and `9d73e884` (S3-007 R-M1 and R-M3): seven commits, then the register updates `29f8a089` and `c9ae5dde`: nine commits, local and without CI until 2026-11-24 | **Closed 2026-11-24:** all nine pushed on the owner's authorization (`04566c69..c9ae5dde`, fast-forward, 18:22 +0700); CI run 45383577012 on `c9ae5dde` succeeded in both jobs (Lint and Test, Node 22: lint and both translation checks passed, 299 test files, 7,451 passed + 6 expected fail; Prompt guards (backend), Python 3.11: 134 passed). CI does not cover ruff, the full backend suite, real Firestore or a deployed build; those stay open where this register lists them |
| Firestore security rules for `rc3LookSuggestionKept` | Keep (S3-004 b) writes `rc3LookSuggestionKept` from the page with a merge `setDoc` on the prop document, the same path as the description save; the rules are not in this repository | Open: needs the rules source or someone who can read them; unverified until then. 2026-11-24: no rules file in this repository, its history or any sibling repository on this machine; the deployed rules are needed (Firebase project access) and the emulator (O-14) **Corrected 2026-11-25:** the page never signs in to Firebase, so rules cannot tell one project's editor from another person, on this path or any other client write of this page; what must be verified is whether the deployed rules limit WHICH FIELDS may be written on a props document, and that clients are denied on `rc3Identity`, `rc3IdentityLinks` and `rc3IdentityCrops` (no client code uses them). Needed from the responsible engineer: the deployed rules of `toonyz-mithril` and `toonyz-mithril-sandbox`. |
| S3-006 review, CI and ruff | Review: **closed 2026-11-24** (APPROVE WITH NON-BLOCKING FINDINGS; the fix pass `50f8cb55` not re-reviewed). CI run 45395683927 on `57153277` succeeded (2026-11-24), but CI runs lint, the frontend suite and the prompt guards, not S3-006's tests. ruff is not installed locally and no CI workflow runs it | CI: passed for what it runs. Open: ruff; S3-006's tests run only locally |
| S3-004 b in a browser | The suggestion, Accept, Keep and failure paths of the fix pass on a rendered page | **Done offline, 2026-11-24** (headless Chromium, the real Step 3 page with stubbed data, KO and EN, 1280 and 375 px, nothing sent): every check passed. Not covered: the studio shell, a real Firestore, a deployed build |

## Deferred decisions and open questions, kept apart

| Item | Kind | Owner of the next step |
|---|---|---|
| Stale-config Draw (`draw` memoized without the config) | Pre-existing defect whose fix changes a live request | **Decided 2026-11-23** (O-1, option A: refs); fixed by `140d3438` (CP1.1; pushed 2026-11-23). Separate, open: R-4 (a failed config request cached for the page; Draw before the config is known), an owner decision on option C or a loading note |
| S3-007-D1, D2, D3, D4 | Behaviour decisions | **Decided 2026-11-23:** O-7 (D1, D3), O-9 (D2a, D2b; the in-place redraw limit accepted), O-10 (D4), with O-8 (forward only, shadow log); implemented in `43539ac8` (section "S3-007: what it compares") |
| Merge S3-007 (`43539ac8`) into `integration/rc4-redesign`; its push | Integration decision | Merged by fast-forward on the owner's instruction of 2026-11-24 (no merge commit); pushed on the owner's decision of 2026-11-24 (after a read-only pre-push audit) with the register correction `4ad8081f`, at 10:56 +0700; CI run 45322901521 succeeded |
| Switching S3-007 on (the foundation and the enforcement switches) | Activation decision | Owner decision; S3-007 is eligible for activation **review** since its independent review (2026-11-24), not eligible for activation: R-M1 to R-M3 and deployment unsettled; not approved **2026-11-25:** authorized for sandbox only (section "Owner decision of 2026-11-25: the three Step 3 switches in sandbox"); production not approved |
| Hidden-face phrases in the sheet prompt (S3-004 b) | Policy | **Decided: O-12** (option 3 with option 4's confirmation): suggested only once the PD saves the face-hidden constraint; implemented in `c0f63388`, merged as `8db3249c`. PV-1 still not authorized, so the picture is not judged |
| PV-1 and every other paid run | Paid validation | Not authorized; each needs the owner's explicit approval |
| Live backend lists (`_IDENTITY`, `_TRANSIENT_PATTERNS`) | Change Step 1 and live image requests | Owner decision |
| O-5: S3-004 a bounded word list and its limits | Behaviour decision | **Decided 2026-11-23: accepted** (section "S3-004 a: look detection") |
| CP2.1 held-out 27 of 32 (below its baseline 28) | Acceptance decision | **Decided 2026-11-23: accepted as a documented limitation**; no O-5 amendment (투성이, 에다 not added) |
| The CP2.1 fix pass (B-1 to B-5), corrections 2 to 5, the inline middle dot, R9-1 (common endings: Option A′ without 했었다) | Behaviour decisions | **Decided and applied** (2026-11-23/24); committed in `30dae1f6` |
| R11 options for S3-004 a: more endings (polite and "because" forms), a 안대 verb guard, 눈동자색 as a term, the R4 label of 곱슬했었다 | Behaviour decisions | Owner decision; none blocks a merge |
| Merge S3-004 a (`30dae1f6`) into `integration/rc4-redesign`; its push | Integration decision | Merged by `45f09a61` (rehearsed without conflicts on 2026-11-24); pushed with `55cc67cf` on 2026-11-24 at 09:06 +0700 on the owner's instruction (CI run 45309961579 failed on a test timeout; `59bcae62`'s run 45311379659 succeeded) |
| Person and character-state data model (M2–M3) | Data-model questions | Later milestones; not authorized |
| S3-006 | Changes Step 1 | **Decided 2026-11-24:** approved for RC3 projects only (Pipeline A unchanged); the 1 to 3 rule for `role: "main"` accepted when the owner had it committed; implemented in `a0e47cf0` (section "S3-006: Step 1 protagonist check and glossary save order") |
| Push of S3-006 (`a0e47cf0`, `7c9d64e4`, the review fix pass `50f8cb55` and its register update) | Integration decision (release gate, Option A); S3-006 has no switch, so the push and a deployment make it live in RC3 projects | **Decided 2026-11-24:** pushed on the owner's instruction (`682d8bb2..57153277`, fast-forward, 19:39 +0700); CI run 45395683927 succeeded. A deployment is a separate decision; nothing is deployed |
| S3-006 review F2: one admin QA rollup row for two protagonist rules | Observability decision | Owner: accept, or a separate item key for RC3 (changes the report's shape); open |
| S3-006 review F3: the prefix repair doubles a lowercase or hyphenated prefix | Behaviour decision outside S3-006 (Step 1; Pipeline A shares the repair) | Owner: a follow-up or not; open |
| Whether `PUT /rc3-identity/record` must require `base_version` (today optional; without it the stale-form check is skipped) | API contract | Owner decision |
| Whether a later saved record with the same values as the PD's form closes an open conflict box (F9-1b re-review, EQ-1) | Behaviour decision | **Decided by the owner on 2026-11-23: option A** — the box stays until the PD chooses; implemented in the F9-1b targeted fix (independently reviewed, committed locally) |
| Whether option A also covers a 409 whose first newer record already has the form's values (F-1, option-A re-review) | Behaviour question (Low, pre-existing) | Not extended, on the owner's instruction of 2026-11-23: F-1 stays open and separate from option A; the 409 message left on screen there is N4 |
| Real Firestore / emulator check of the identity transaction | Verification that needs a real or emulated database | Owner approval needed (see "Open verification gaps"; CP0's O-14, not approved as of 2026-11-24). Under Option A it gates a deployment against a real Firestore with identity assets on, not a push **Updated 2026-11-25:** approved by the owner and run: emulator PASS since `dde51aeb` (section "Pushes and O-14 on the emulator"). Real Firestore: not verified |
| OD-1: a scene setting after the look it governs (S3-004 b) | Behaviour decision | **Decided 2026-11-24: option b** (never suggested after a kept clause on the same line); implemented in `3d27a779` |
| R-M1 (S3-007): should direction approval run the sheet check on the server (S7-F5), and how should the page treat a config it has not read (as unknown rather than off, or retry a failed fetch)? | Behaviour decision | **Decided 2026-11-24:** every approval runs the check whatever the switches; changed sheets 409, unreadable 503, nothing written; directions without a snapshot unchanged; KO and EN refusals with readable names; a failed config read tried again at most twice, no tab-focus retry. Implemented in `9d73e884` |
| R-M2 (S3-007): the foundation switch on only when no build older than `43539ac8` is deployed or open | Activation sequencing | Owner, at activation; open |
| R-M3 / S7-F6 (S3-007): build the picker explanation (KO and EN), then the browser check | Scope decision | **Decided 2026-11-24:** both reasons, whatever the switches, inline `role="status"`, the direction shown instead of a dropped pick named, KO and EN; Final Cut's direction options labelled by the Direction step's numbers (decided the same day, after the review); read-only access to a dropped direction's finished work deferred to M1. Implemented in `9d73e884`. The browser check is still open |
| R-L1 to R-L3 (S3-007): trailing spaces, BOM-only addresses, `?…?t=`; a read-only count of real addresses | Behaviour decision; real-data access | Owner; open (the count needs approval) |
| The Firestore security rules for `rc3LookSuggestionKept` (and for the identity records) | Verification outside this repository | Owner: who provides the rules or checks them; open |
| Push of the local commits (`c0f63388` to `9d73e884`, seven, and this register update) | Integration decision (release gate, Option A) | **Decided 2026-11-24:** the owner authorized the push; the nine commits `c0f63388` to `c9ae5dde` (the seven, `29f8a089` and the register update `c9ae5dde`) were pushed at 18:22 +0700 (`04566c69..c9ae5dde`, fast-forward), and CI run 45383577012 succeeded. A deployment is a separate decision, not taken; nothing is deployed |
| Read-only access to the finished work of a dropped direction (follow-up of R-M3) | Scope decision | Deferred to M1 by the owner (2026-11-24); not started |
| The four backend tests that fail on untouched HEAD too (`test_rc3_gate::test_every_rc3_route_is_gated`, `test_rc3_neighbour_redraw::test_ffmpeg_reads_the_clips_last_frame_for_real` (no ffmpeg in the sandbox), `test_rc3_shot_budget::test_rc3_clips_ask_for_the_plan_length_exactly` and `test_rc3_voice_language::test_v3_and_v2_lines_carry_their_options_into_request_and_cache`) | Pre-existing failures, not regressions | Not fixed in this work (owner instruction of 2026-11-24: no silent fixes of unrelated baseline failures); owner decision |
| M0 close-out 2026-11-25: Draw refuses while the drawing instructions could not be saved (new KO and EN line) | Behaviour of a paid call | Made in the close-out because the page already promises that the next drawing follows these instructions exactly; the owner may overrule |
| M0 close-out 2026-11-25: an edited prompt survives a landing drawing (characters, items, places) | Stored data | Made in the close-out (R-2, R-6); the owner may overrule |
| The same-person sentence SENT to the image model names a base outside the page by its raw ID | Changes a request (S3-008 goldens) | Owner; open. The card's own lines no longer show it; the box that shows the sentence exactly as it is sent does |
| RC4 P4-F closure guard: `rc3_lipsync.py::_prepare_rc4` unclassified since sandbox's split of `prepare` (fails on sandbox `4ef61b2a` and here since the merge; passes on `50bd4190`) | A guard of RC4 P4, outside M0 | Owner; one line in `tests/test_rc4_p4f_closure.py` (CONSUMER, like `prepare`), verified in a scratch copy: 194 of 194. Not applied |
| Sandbox #1039 in this branch: an `I_` actor the glossary calls a CHARACTER is drawn as an item, and its drawn character sheet drops off the card (no recorded run has one) | Behaviour (S3-004 review R3-2) | Owner: accept (recorded as kept in the merge note), or a golden and a rule |
| S3-006 RV-5: two glossary entries that repair to one ID are stored as duplicates with no report item | Observability (changes the report) | Owner; open, Low |
| S3-007 F2, F3, F5 (the remedy line after a newer direction; English server texts with IDs on job submits; frame currency when #1027's documents exist) | Copy and scope (Low) | Owner; open, none blocks |
| Push of the close-out fixes (`e2d2f23f`) and this record | Integration decision | Owner; committed locally on the owner's instruction; the push is open. CI has not run on them **Decided 2026-11-25:** pushed on the owner's authorization (`076d6164..f4902347`, fast-forward); CI run 45490034893 succeeded. The contention fix followed (`f4902347..dde51aeb`; CI run 45512309416 succeeded). A deployment is a separate decision, not taken |
| Activation of any M0 part (switching the foundation, enforcement or guard switch on anywhere) | Activation decision | Owner; **decided 2026-11-25 for sandbox only: all three switches on when M0 is deployed there** (section "Owner decision of 2026-11-25: the three Step 3 switches in sandbox"); **production: none approved** |
| E04B-D1 (E04B-Q6, E04-R-L3; AC-R4): the storyboard plans from its own package, not the direction's | Activation condition | **Option (b) built by E-04c** (`work/e04c-package-current`, 2026-12-04): the storyboard records `step3Planning.directionPackage` and the page marks a `changed` one; option (a) (the storyboard reusing the stored package as a prompt input) not taken. Closed once E-04c's fix pass is spot-checked |
| E04B-D3: later screens mark a direction started past a stop | Activation condition (AC-E04B-6) | **Built by E-04c**: the direction copy `step3Gate` and the page marks, the reason as plain text. Closed once E-04c's fix pass is spot-checked |
| E04C-Q1: the seven `rc3_step3_mark_*` lines (KO and EN; the seventh, "could not check", from the fix pass) | Copy | Owner's copy review, with E04B-Q5-copy; open |
| E04C-R-L1: may an `unknown` comparison that is an expected state show nothing (the AC-R4 known limit) | Owner decision | Owner; open. The fault reasons show a quiet line since the fix pass (coordinator decision) |
| E04C-R-L3: the override reason readable on the direction document (AC-E04C-2) | Owner decision | Owner; open, not accepted |
| E04C-Q2 (E04B-S-L3): an abandoned automatic start keeps its per-version lock, so a later automatic start for that version is quiet | Behaviour decision | Owner or coordinator; not changed by E-04c (freeing the lock changes #1023's one-start-per-version design); open |

## SC-2c: the presence guarantee (`rc3_blocking_prompt_enabled`)

SC-2 (E12, merged `26116c0d1`) and SC-2b (v4.2-b2, merged `141f0312a`) put the BLOCKING rules and each shot's
`faces_seen` on the v4 staging request, behind `rc3_blocking_prompt_enabled`, **off in every environment and in no
profile**. The paid checks on QA-S1 (P1, V3) showed the model still cuts a three-person shot down to its `faces_seen`
under both wordings. SC-2c (`work/sc2c-presence-guarantee`, from `141f0312a`) adds an engine check behind the same switch:
`app/core/rc3_presence.py` finds a character who acts in a shot (an action or reaction beat of it) or, where two or
more people act, is there and witnesses it, and who is left out of `in_frame` or performances; the findings
(`PRESENCE_DROPPED`) ride in the scene's one existing repair call, the repair is verified as any repair and refused
when it leaves its scope (review SC2C-R-H1: a repair sent presence violations only may only add the named people, a witness reacting to an event of that shot, coordinator decision CD-67; any repair keeps every person and performance of the first reply, every reaction keeps the event it names (SC2C-R-M4) or, when a mixed repair dropped that event, becomes empty (SC2C-R-L7), and the camera of every shot no violation names is kept; an action-only actor put back never reacts to someone else's event (SC2C-R-L5), and a reaction-beat actor is asked for, and held to, a reaction like a witness (CD-69, SC2C-R-M5)); the engine writes no performance. What stays open is recorded in
`stateValidation.repairs.presence` (advice: no review item, no check code). Off, every staging request and stored record
is unchanged (`tests/test_rc3_sc2_staging_off_baseline.py`, `tests/test_rc3_sc2c_presence.py`).

This section is placed at the end of the register, not as a row of the "Switches" table, so it does not collide with
E-04a's row there; the coordinator may move it when both are merged.

| Status | SC-2c |
|---|---|
| Implementation complete | On the branch, not on `integration/rc4-redesign` |
| Free validation complete | Step-end checks only (CD-64): targeted tests at seed 0, manual mutants under the lock, the off-baseline, `scripts.prompts check`; the offline replay on the 17 stored QA-S1 replies. No D3 gate (the coordinator gates the merge batch) |
| Independently reviewed | Yes: 06 NOT READY (SC2C-R-H1) → fix pass `e77475389` → spot-check READY WITH CONDITIONS (MC-1: SC2C-R-M4, with L4, L5; MC-2: the E-04a merge) → MC-1 `14213f86a` → spot-check 11 READY WITH CONDITIONS (MC-3: SC2C-R-M5, L6, L8) → MC-3 `efacec28f` (coordinator decision CD-69, with L7) → spot-check 12 READY WITH CONDITIONS (MC-4: SC2C-R-M6, M7) → MC-4 in the next commit; spot-check of it pending |
| Awaiting user decision | AC-SC2C-3, AC-SC2C-4 |
| Awaiting paid validation | None of its own: AC-SC2C-1 ran 2026-12-04 (V4, 5 calls, $0.2977 of the $0.90 cap): PASS, "not refuted" on one scene, n = 3 |

Activation conditions, each to be met before `rc3_blocking_prompt_enabled` is turned on anywhere (SC-2's own condition,
the owner's paid staging check, stays):

| ID | Condition |
|---|---|
| AC-SC2C-1 | **The SC-2c paid check on QA-S1** (packet `docs/audit/sc2c-2026-12-03/06-paid-check-plan.md`, git-ignored) has run on the owner's own yes for that run and is not refuted. The switch is never turned on before it. That check covers `rc3_step3_planning_enabled` off only; the two switches on together (the `_blocking_step3` templates) need their own check (review SC2C-R-L3) |
| AC-SC2C-2 | SC-2c independently reviewed, its conditions met, and merged through a gated batch |
| AC-SC2C-3 | The owner decides whether an open presence check (`repairs.presence.status: review`) blocks approval; today it is advice only |
| AC-SC2C-4 | The owner accepts the cost: at most one extra staging repair call for a scene nothing else sent to repair (measured on QA-S1: 3 of 17 stored replies, ≈ $0.06 to $0.15 each at P1/V3 prices) |
| AC-SC2C-5 | (Also SC2C-R-L9: the event identity includes `target`, `to` and conditions, so a reaction to an event the engine corrects can only be emptied; look at it with the rest of this row.) The witness rule's stand-in for "high-salience" (two or more people act in the shot, from the script's action and reaction beats) is looked at on a real episode that P6 clears, or the owner accepts it as is; a threat spoken in dialogue alone is not covered. It includes false positives on a crowded scene (review SC2C-R-M1): since the fix pass a witness is required only when the first reply framed them in a neighbouring shot, and at most two per shot. Since the spot-check (SC2C-R-M3): a person trimmed from several shots in a row is flagged only at the first of them, so one repair restores one shot; look at it with the rest of this row |

## D-04: check questions from approved records (`rc4_record_check_questions_enabled`)

D-04 (S3-316, M10; branch `work/d04-record-check-questions`, from `6222fadb8`) is built warn-only behind
`rc4_record_check_questions_enabled`, **off in every environment and in no profile**, on coordinator decision CD-72
(2026-12-04, under the owner's full-autonomy mandate: M10's build checkpoint taken for S3-316 only; PV-5 and switching
on stay with the owner). With the visual check, the scene graph and the sheet look on, the keyframe and clip checks also
ask, soft, about each character's approved Step 3 look (C-06's, read only through C-07's gated package reader): the
approved hair, the outfit where LOOK prints the costume, the marks (never for a hidden face), and that a face the record
hides is hidden; such a face gets no face or expression question. Off, every check is byte-identical
(`tests/test_rc4_d04_record_questions_off_baseline.py`, recorded on the base first). Stream D's register,
`intent/rc3-step3-foundation/quality-register.md`, holds the row and its conditions AQ-1 to AQ-7.

| Status | D-04 |
|---|---|
| Implementation complete | On the branch, not on `integration/rc4-redesign` |
| Free validation complete | Step-end checks only (policy v1): targeted tests at seed 0, the off-baseline, the switch matrix, diff-scoped mutation under the lock. No D3 gate (the coordinator gates the merge batch) |
| Independently reviewed | Not yet |
| Awaiting user decision | Question B (AQ-4) |
| Awaiting paid validation | PV-5 (AQ-1) |

Activation conditions, each to be met before `rc4_record_check_questions_enabled` is turned on anywhere: **PV-5** paid
validation on its own run card (AQ-1); **D-07 calibration** of each record kind, at least 50 PD labels per kind and
κ ≥ 0.6 under the D-03 stamp, before any record kind may do more than warn (AQ-2); the Step 3 records switch and its
own conditions (the A-09 rules deployed, G-5, SA-4, the project opted in; AQ-3); Question B confirmed, since the
questions carry English record text to a model (AQ-4); approver-rule condition 4 (AQ-5); the per-check cost checked
once (AQ-6); where any card kind can act, the record questions kept off there or PV-5 measuring how often the
card answers stay the same with and without them, and calibrations keeping checks with `recordQuestions` apart (AQ-7).

## Spatial ownership, stage 2: what is already so in a shot's first picture (`rc3_staging_first_picture_enabled`)

Built 2026-12-23 behind `rc3_staging_first_picture_enabled`, **off in every environment and in no quality profile**, on
the owner's yes for the design and the code only. On the v4 staging path, staging may say of any event whether it is over,
under way, still to come or unclear in a shot's first picture (`timing`; one that is over is applied before that picture,
`at_cut`), in its own words what is done when no verb names it (`action`), who touches whom or what in that picture
(`contacts`, a state apart from any event), what no field can hold or the text leaves open (`not_staged`), and that somebody
stands in a doorway (`doorway`, their zone unchanged). A thing put down with no place told has no place. Since `first-v4`
(the four findings of held-out test 2, 2026-12-23): each thing and each part of the place burns and goes out by itself
(`burning`; the condition words of a fire are written from it only); `kneel` is a verb; somebody may open from outside the
door they come in by; a note says which recorded fact it makes untrue (`replaces`), changes nothing, and is held for review
until an event changes the state (`NOTE_AGAINST_STATE`; `NOTE_WITHOUT_FIELD`, never sent to a repair, where no event or field could say it; `NOT_BURNING` for a fire nobody told of: `rc3_first_picture.GATES`,
beside the engine's own lists, which the app serves); the presence check takes a shot's own end, never the next one's start.
Since `first-v5` (found while the third held-out test was prepared, 2026-12-23): an injury somebody has as the scene starts names the
paragraphs that tell of it (`told_in`), the evidence S5 C4 asks of an `injure` event, judged the same way; before, the prompt asked for it
in the entry and the engine dropped it from every shot. Each one taken is recorded for a person to see
(`INJURY_TOLD`). It is not taken where an `injure` event of the scene tells of it for the same person (same words or paragraph), and a
repair may name the paragraphs or stage the event, never only take the injury out. Known and accepted: code
cannot tell two injuries told in one paragraph from one told twice (held for a person; a repair may then keep either of the two), nor
whether a paragraph really tells of the injury (hence the record); a repair that has the same person hurt a second time by the same
somebody in the same unnamed shot, or that removes one of two identical injuries, or that mends one whose
event is under the person's other id, is refused; a repair that names an injury's paragraphs may also add another injury to that same
person by somebody nobody named, or repeat that somebody's events in the shot. Independently reviewed 2026-12-23, three rounds by one
reviewer who did not write it: NOT READY, READY WITH CONDITIONS, READY (no Medium or higher open).
Since `first-v6` (after the third held-out test, 2026-12-23): a change may be nobody's in the cast. An event's `actor` is `unknown` when the
text does not name who did it or `nobody` when no person did, for changes to a thing, a door, the place or a body only. Each is recorded
(`DOER_NOT_TOLD`), and the thing, the door, the place it goes to and the paragraph are checked as ever; a repair may let either of them
move a thing or a door only where a note it was asked about, or an unnamed act of the first reply, already says so, or have a shut door
somebody goes through found open in that shot's first picture. A thing one of them took is recorded as taken, so a note that nobody knows who has it is
answered by that, unless the note names one person besides the one who had it (both since 2026-12-23, after the audit of the fourth held-out
test; reviewed by somebody else, NOT READY, then READY). Known of these two: a short form or a pronoun ("her hand") is not read as a name; only who had it in their own hand counts as the one who had it, not who held the bag it was in; of a thing already taken so in the first reply, a note
that names only the one who had it is held; any crossing of a door not open may be answered by "found open", also of a door shut on screen in an earlier
shot, with `DOER_NOT_TOLD` as the only record; on a cut that runs on, or for a door opened in view, the honest answer is still refused. Before, the check asked for an event, an event had to have an actor, and a repair named somebody the
text did not. A note about a posture no event brings about ("carried") is held for a person and not sent back to the model
(`NOTE_WITHOUT_FIELD`). Who leaves goes on their feet. A door whose opening or closing is under way is ajar in that shot's first picture,
not in a shot that runs on from the last. Independently reviewed 2026-12-23, three
rounds by one reviewer who did not write it: NOT READY, READY WITH CONDITIONS, READY WITH CONDITIONS (no High; its two Mediums fixed after
the third and covered by tests). Known: code cannot tell whether the text does name who did it (hence the record); that permission is not
tied to the shot or the direction the note tells of; some honest repairs are refused and stay with a person (a door only a note without an
id tells of, an absent person's act given to `unknown`); a thing taken by
nobody knows whom that the next scene has in a place is there again without a question; standing after leaving holds within one scene; somebody
behind a door that is opening is no longer said to be out of sight; the review screen shows the two words as they are, in English, and needs
wording before the switch is on. Off, every staging
request is byte-identical (`tests/test_rc3_sc2_staging_off_baseline.py`).

| Status | Stage 2 |
|---|---|
| Free validation | Step-end checks: the readers' output on seven stored Directions unchanged, targeted tests at seed 0 |
| Independently reviewed | Three rounds by one reviewer who did not write it (2026-12-23): NOT READY, NOT READY, READY WITH CONDITIONS; no High open after the third, its two Mediums fixed after it and covered by tests. The shut-door rule: four more rounds by another reviewer, READY. Phase-end regression on `932e9e3a6` against `887761f9a` (2026-12-23): seeds 0, 1 and 12345 and Python 3.11, no new failure (the base fails 32 at each seed); `test_rc3_switch_matrix.py` ran alone with 4 GB on 3.11. Emulator tests and mutation were not run: no store change, and the switch is off. Evidence: `docs/audit/staging-first-picture-stage2/phase-end-932e9e3a6/` (local) |
| Paid validation, 2026-12-23 ($4.63, Gemini 4 Neon) | Of the **earlier form only** (`at_cut` yes or no, prompt `first-v1`, then `first-v2`): the six shots known to be wrong are right in both passes, three of them re-run with `first-v2` and three seen with `first-v1` only. They were also the examples the rules were tuned on, all from two stories, so this is no evidence for other scripts. The form above (`first-v3`) was then run once on twelve unseen scenes ($2.41, 44 shots, answers written first): 115 of 118 by the marker, 112 correct, 1 wrong, 3 left open and said so, 2 answers arguable after reading. **Not met**: that run used an older base prompt (24 verbs), so the fields have never been sent with the full set of 37; its cast lists leaked who is absent; rules, scenes and answers have one author. A second test (twelve scenes by another author, all 37 verbs) was run once as snapshot v2 ($3.24): 161 of 185, four faults of the code found and fixed since (`first-v4`), its repairs never sent because the runner stalled. A third test (eight unseen scenes, `first-v5`, about $2.93) was run once: 165 of 183 by the marker, 176 after two readings; five of its six conditions met, the sixth not (a repair named somebody as the taker of a thing whose taker the text leaves open), and two of its four repairs were refused by Google's spending cap. A fourth test (eight unseen scenes, `first-v6`, $3.66) was run once: 199 of 218 by the marker, 214 after two readings (both by an AI), all of its conditions met, every one of the 19 questions about who did it right; its three repairs were answered and taken. **Not exercised in it**: the two repair rules fixed just before it (a note about a holder, a door found open). Found in it and fixed after: the presence check asked for somebody who was in the back room with its door shut, and the repair put them in the frame (`rc3_first_picture.shut_away`). It asks as before unless the reply places that person at one end of a shut door, the only opening on that side, and everybody framed at the other end or where people walk to from it, and the engine's walk agrees with the reply on where everybody is, in every shot of the scene. Its limits, where a forgotten person may **not** be asked for: a door one can see through; a framed person whom the reply moves through a door as a plain move, to stand with the one left out; time that passes between their leaving and the shot, as for who has left; a second opening whose two ends the reply names by description instead of by ID (Low, deferred). Where it asks though it need not: two shut doors in a row, people nobody walked between, and most of a place with a room of its own, whose walk refuses most crossings; no stored reply has such a room. With the switch on, a repair is now shown its reply in the form the schema asks for, and the presence check no longer asks for somebody who has left by that picture (`first-v4`: somebody whose act is over and who is still there is asked for again), nor, since the fourth test, for somebody the reply itself has behind a shut door from all the shot frames |

Turning it on anywhere is the owner's decision; the paid validation, the independent review and the phase-end regression above are
done. Not covered by them: a scene with a room of its own, several scenes in a row, and any picture. Until stage 5, no picture or clip request reads `doorway`
or `timing`; `at_cut`, `contacts` and `action` do change them.

## Spatial ownership, stage 2F: versions of the Staging (`rc4_staging_versions_enabled`)

Built 2026-12-23 behind `rc4_staging_versions_enabled`, **off in every environment and in no quality profile**, on the owner's yes for the
free stage that comes before the review screen (stage 4). No model is called and no screen is added. With it on:

- A Direction keeps a `stagingRecord`: one digest of its whole Staging, one of each shot (that shot's own entry, who is where as it
  starts and ends, the place, the light, and the same of the shots its picture is planned from: the one before it, on into the next scene at
  the same place, and those whose view it may come back to) and the version of each scene. Each scene as it was once staged
  is kept in `directions/{d}/sceneVersions/{sceneId}.{digest}` and never written over; the same content has the same ID, so going back to an
  earlier version makes its pictures current again.
- The approval of the Direction names the Staging it is of (`stagingDigest`). When the Staging changes, the approval stops standing by itself; it is
  never deleted. Storyboard, picture, plan and clip jobs are then refused (`staging_not_approved`) in the route and again in the
  job before anything is paid. Approving sends the Staging the page showed; another one now is refused (`staging_changed`).
- Each picture and clip records the digest of its shot (`stagingShot`). One made from other positions than its shot has now stops
  counting as approved or current; those of other shots are left alone. A paid render already running is finished and kept, whatever the
  fact gate says of the changed positions, and is stale by itself (`stagingAsked`); no further render is paid for it. The final approval compares the
  take the cut uses, also one from the clip's history.
- `change_staging` is the one way a stored scene gets other Staging, in one transaction; a change made for an older Staging is refused.
  Nothing calls it yet (stage 4). A state-review answer writes its record and versions in its own transaction.

Unknown is never called stale: a picture without a record is stale only when it is known to be older than its shot's change. A Direction that
has a record keeps it true with the switch off too, so switching off and on again loses nothing.

| Status | Stage 2F |
|---|---|
| Free validation | 876 small changes on the 54 stored shots, against the texts of the picture and clip requests and all a shot is planned from: no shot whose request changes is left unmarked. A first measure (487 changes) said so too and was wrong: it changed camera fields nobody reads and left the planning out; the review found it. The rule for shots that may come back to a view was also compared with the real one on 9,269 such pairs of these scenes: none missed; a reviewer's 1,500 made-up Directions found two rare cases (a door that hides somebody), fixed, then none. Two changes at once on a Firestore emulator: one kept whole, the others refused |
| Independently reviewed | 2026-12-23, by one reviewer who did not write it: NOT READY (two High, three Medium, one Low). A second round found the first two again by other ways, and they were fixed too; the third said READY, and its two Medium and one Low are fixed. Fixed: a paid render thrown away by the fact gate or the story check (and, found here, its video kept for reuse as what the new positions make), shots planned from a changed one left unmarked, an earlier take in the final approval, an approval of positions nobody saw, a further paid render after the change. Left as a condition: the words (5) |
| Phase-end regression | On `763474b16` against `887761f9a` (2026-12-24): seeds 0, 1 and 12345 and Python 3.11, no new failure (the base fails 32 at each seed; Python 3.11 is compared with the base's 3.12 failures); `test_rc3_switch_matrix.py` ran alone with 4 GB on 3.11. Emulator: 355 passed, 2 failed, and both fail on `395a64ec1` too: `test_the_deployed_rules_protect_identity` (CD-25, the rules of the Sandbox) and `test_two_records_put_at_once_leave_the_one_read_last` (stage 1, now and then: three writers wait for each other's lock). Mutation was not run: the switch is off. Evidence: `docs/audit/interactive-review/stage-2f-phase-end-763474b16/` (local) |
| Paid validation | None needed; no model is called |

Before it is turned on: (1) the page shows an approval that fell (`isRc3DirectionApproved`), but not yet which pictures and clips are stale: the
backend refuses with the shots' names, the page still shows them as approved. That comes with the stage 4 screen. (2) The refusal
`staging_not_approved` is shown in the backend's words, in English. (3) Turned off after it was on, the page (which reads the record, not the
switch) may ask for one more approval than the backend. (4) A shot may be marked though its request is the same (883 of 2,958 marks in the
check above): the mark is of the data, not of the words sent. (5) **Before stage 4:** the storyboard's and the clip plan's words were written from the
Staging of their time and are not compared, so a shot staged again would be drawn from its new positions with the old words, and be
called current. Stage 4 must write the words of the changed shots again, or refuse to draw them. (6) A cut may still be made and downloaded
from a stale clip; the final approval asks for a reason (`clips_stale`).

## Spatial ownership, stage 3: Direction's positions as data (`rc4_direction_positions_enabled`)

Built 2026-12-24 behind `rc4_direction_positions_enabled`, **off in every environment and in no quality profile**. With it on, 03 and its
editor end each shot with `positions`: who is where and how the doors are, in the shot's first picture and at its own end, repeating what the
shot's words say and left empty where they do not. No extra call. The field is taken off the reply before the package check, so `direction`, its
digest and every later step are as ever. The data is settled value by value (what contradicts itself, or names nobody of the story or no room
or door of the place plan, is emptied and listed in `dropped`) and kept on the Direction as `directionPositions`, each shot with a digest of its
words: once somebody edits those words, the data no longer counts.

Only `rc4_intent_mismatch.report` reads it, and nothing calls that yet (stage 4). Where a shot has the data it is compared by the data, and what
the data leaves empty is unknown; the sentences are not read instead. **Staging is not sent it**: the comparison is worth something only while the
two are written apart. The editor is told the IDs and names of the plan's rooms and doors, not the plan itself.

| Status | Stage 3 |
|---|---|
| Free validation | Off: 64 different cases of the Direction job (reading, place plan, shot agreement, repair, four outcomes of the edit) give the same bytes as before. Before Gemini had written any of it, separate AI readers filled it from the words alone, without seeing staging. On the 54 stored shots of four stories: 11 differences, all real on reading, among them all 8 found by hand before stage 1 that can be compared (a ninth, somebody who leans, has no word in staging). On 32 shots of 8 scenes by another author, with answers written beforehand: no wrong value among those on presence, posture, doorways and doors after reading; 7 people whom the text says are gone were left out, and the rule now asks for them. The final wording (empty strings, people who are gone) was not read again by anybody |
| Independently reviewed | 2026-12-24, by one reviewer who did not write it: READY WITH CONDITIONS, no High. All seven Mediums fixed and tested (a contradiction half settled, a heard position missing from the digest, another door of the plan taken for the staged one, a doorway counted as two rooms, blank text, claims beyond what is known, and a reply schema of a shape Gemini has refused: it is plain strings now). Low, left: notes that `repair_acting_scope` removes may have been the source of a value |
| Regression | Step end, 2026-12-24, against `244ba417c`: the full backend suite at seed 0, 40,166 passed, 30 failed, no new failure (all 30 fail on the base). No emulator run: no store change. Phase end, 2026-12-24, on the committed `a0000cd00` with the repository's own gate, base `887761f9a`: the full suite on seeds 0, 1 and 12345, 40,165 / 40,165 / 40,166 passed, 31 / 31 / 30 failing, **0 new**. Python 3.11 (one worker): 39,989 passed, 29 failing; the gate prints FAIL there because it has no list of known failures for 3.11, but they are the same 29 as on the stage 2F tip and all of them also fail in the full suite. `test_rc3_switch_matrix.py` alone with 4 GB instead of 2: 192 of 192. Not run: emulator (no store change) and mutation (the code is switched off) |
| Paid validation | Run once, 2026-12-24, on `a0000cd00`, $2.47, the owner's yes; stories, rules and pass lines were frozen before the first reply. Two new short stories (one with a place plan), each directed with and without the data: 8 of 8 replies whole and valid; 409 of 426 values are what the shot's words say (96.0%), presence 90/91, doors 30/30, doorways 4/4; nothing both readers found was left out; no check error in any of the four; two judges a story, not told which was which, found the one with the data slightly worse in one story and slightly better in the other. **Every pass line met.** Seven of the 17 wrong values are one person who leans, written as standing. Price of Direction and its editor: +35% ($1.05 to $1.42, one sample). One Direction each: a small loss of quality would not show. Staging and the comparison with it were not part of it |

Before it is turned on: (1) a reader of the data (stage 4): until then it costs more
and nobody uses it. (2) Without a place plan only in and out of a door
are told apart as places. (3) Not covered: what people hold, which way they face, how two of them stand to each other, and where in the picture
they are at the end.

## Spatial ownership, stage 4A: position differences as questions (`rc4_position_review_enabled`)

Built 2026-12-24 behind `rc4_position_review_enabled`, **off in every environment and in no quality profile**. With it on, Step 4 gets a tab with
each place where Direction (its data of stage 3) and the staging put a person or a door differently: what each side says, how the scene is just
before and after, the script's lines, the options with where each comes from, anything else the staging can record, and own words. A person
chooses what is right and which part is to be corrected, says that both mean the same, or puts it off. No model call and no price.

Owner decisions, 2026-12-24: (1) the smallest unit to redo is one scene with its other shots locked (stage 4B); (2) open questions hold the
approval of the Direction, and no written reason lifts it; what the staging cannot record only warns; (3) "something else" calls no model.

Every decision is kept (`directions/{d}/positionDecisions`); the latest of each question stands on the Direction (`positionReview`) and counts
only while both sides say what they said. The approval names the decisions it is of (`positionsDigest`) and lapses when one is made after it,
whatever the switch says. Shots whose positions can no longer be compared (edited words, a staging of other words, a scene nobody can read) hold
the approval too: undo the edit or make the Direction again.

| Status | Stage 4A |
|---|---|
| Free validation | 54 stored shots of four stories: 10 questions, each one of the 11 differences known from stage 3 (two are one question), no note, nothing left uncompared. 3,000 invented Directions: no question asked twice, none where both sides agree, and every hold could be cleared. The switch changes no model request |
| Independently reviewed | 2026-12-24, by one reviewer who did not write it: first NOT READY (two High: two names of one door asked a question no answer could settle; an edit of one character lifted the hold), then, both fixed, READY WITH CONDITIONS. The conditions (a window of the place plan asked about as a door; a late reply that emptied the page) and the Lows of the second round are fixed and tested, and were not reviewed again. Deferred: Low, number 4 below |
| Regression | Step end, 2026-12-24, uncommitted on `b4575d725`: the full backend suite at seed 0, 40,217 passed, 31 failed: 30 known from stage 3 and one new, the switch missing from `registry.NOT_REACHED`. Declared since; that file alone then passed, 193 of 193, and the full suite was not run again. Emulator: 4 of 4 for the store of the answers. Page: 11,037 passed before the review's fixes, 8,018 of the parts concerned after them. Not run: three seeds and Python 3.11 (phase end) |
| Paid validation | None: there is nothing to pay for |

Before it is turned on: (1) `rc4_direction_positions_enabled` has to be on, or there are no questions. (2) **Stage 4B**: until then an answer
that asks for a correction cannot be carried out, and the approval stays held. (3) Places and doors have the names the staging or the place plan
gave them, often English in a Korean page. (4) An approval does not say which decisions its approver had seen: somebody else's answer
between opening the page and approving counts (Low, deferred: it is recorded who decided what).

## Spatial ownership, stage 4A: fixes of the consistency audit (`rc4_position_names_enabled`)

Built 2026-12-24, after an audit found that about half of the position questions were false and that whole kinds of contradiction were never
found. Part of it changes the comparison behind `rc4_position_review_enabled` and needs no switch of its own: nothing else reads it. The rest
changes a request and is behind the new `rc4_position_names_enabled`, **off in every environment and in no quality profile**.

What the comparison does now: an action staging has under way in the first picture makes the state before and after it both true, of that
person or door only; "fallen" agrees with sitting, kneeling and lying, never with standing; somebody "passing" is only who goes through a door
or is outside where the scene is played; what cannot be decided is listed on the page and holds nothing; differences of one cause are asked
together, and each keeps its own answer.

What the switch adds, for scenes without a place plan: staging is sent the short names Direction's positions use for rooms and doors, never who
is where, and says in the same reply which of its zones and openings each is. No extra call. A link is dropped where both names say otherwise, and
a fault in it never costs the staging. The staging repair then also asks for nobody in a shot whom Direction's positions say it does not show, and (2026-12-25) for nobody as a witness
whom Direction does not have in the shot at all (its positions, acting and character assets; as before for a shot whose positions list nobody or
name somebody who is not in the story). Whom it leaves out for that reason is stored (`repairs.presence.unlisted`), should Direction have
forgotten them.

Also 2026-12-25, behind `rc3_staging_first_picture_enabled` (off): a note that the text leaves open where a **person** is (`why`: "unclear",
`replaces`: "place") stays held for a person (`NOTE_WITHOUT_FIELD`), but is no longer sent to a paid repair: somebody who is there always has one zone, so asked
again the model could only choose again. The same note of a thing is still sent ("taken by unknown" can be written), and so is one about
posture or presence. A scene staged before this with such a note does not replay to the same record: with that switch on it has to be staged
again. None is stored but in test folders.

| Status | Consistency fixes |
|---|---|
| Free validation | 146 stored shots: 31 questions became 22; all 14 real ones stayed, 9 of 15 false ones went; of 2,388 planted errors none that was caught before is missed. Ten new scenes (5 Korean, 5 English, 50 shots): see the report. **Staging was played by Claude there, not by Gemini** |
| Independently reviewed | 2026-12-24: first NOT READY (two High: one answer for a group could approve content that was not on the screen; a wrong room link hid a real contradiction). Both fixed; second round READY WITH CONDITIONS, no High. Its condition (a second group arrived already answered) and its two Mediums (somebody told in the room staging has them leave; data set aside without a word) are fixed and tested, and were not reviewed again. Deferred, Low: a room name linked to every zone of a scene is taken when it is the only such name (it is right for a scene in one room); `open` that arrives, with `enter` only in the next shot, is asked rather than listed |
| Regression | Targeted only, 2026-12-24, uncommitted on `48202cf4f`: the position, presence, first-picture and closure files, the switch matrix 194 of 194, the page parts concerned 7,213. Not run: the full backend suite, three seeds, Python 3.11 (one phase end is planned for all of stage 4) |
| Repair triggers, 2026-12-25 | Found on the paid run below. Six stored Gemini replies played again as the real job: the findings sent to a repair went from 7 to 1, and the 1 is right. 26 stored first replies of 16 scenes: 13 different witnesses are no longer asked for, none of them named in the words of their shot; people who only watch a shot and whom Direction lists, taken out of its picture one at a time: 160 found before, 160 now (263 of 263 for people who act, whom the rule never touches). (Those test scenes give every shot every character asset, so assets were left out of `told_of` for the measuring; in the 20 real Direction shots of 2026-12-24 none of the 18 unlisted people was among the shot's assets, and one was named, in its sound) |
| Repair triggers reviewed | 2026-12-25, independent: first NOT READY (High: a note calling a place unclear was only recorded, so a real contradiction could pass in silence; it is held now). Second round READY WITH CONDITIONS, no High; its conditions are met by the figures above and this list. Accepted, Low: a repair sent for something else that also settles a held place note and drops it is refused as a whole (it could as well be another guess; the scene stays held); a list with an empty or over-long name, or past the 200th dropped entry of an episode, counts as whole; somebody unlisted who is framed without a performance is not stored in `unlisted` |
| Paid validation | 2026-12-25, $1.86, six new scenes, one request each, no repair sent: Gemini takes the schema; 18 of 18 room names and 8 of 8 door names linked rightly, no wrong link, 4 of 4 names the scene does not settle left open. Small: it does not show that 9 of 10 questions are real |

Before it is turned on: (1) `rc4_direction_positions_enabled` and `rc4_position_review_enabled`. (2) Done 2026-12-25: the small
paid check of the links. (3) Stage 4B, as above.

## Spatial ownership, stage 4B: one scene staged again with what was decided (`rc4_scene_restage_enabled`)

Built 2026-12-25 behind `rc4_scene_restage_enabled`, **off in every environment and in no quality profile**. It does nothing unless
`rc4_staging_versions_enabled`, `rc4_position_review_enabled`, `rc3_constrained_staging_v4_enabled` and `rc3_state_v2_readers_enabled` are on too.
With it on, the tab of stage 4A offers each scene whose decisions wait for the staging: the price is shown, a person agrees, the scene is asked
for again **once**, and what comes back is shown beside what was there. Nothing changes before the person approves it, and an approved one can be
put back exactly while nothing else has changed.

How it is held:

- **One paid call at most for each press.** No retry of any kind, no repair, no second provider call for a reply that is not JSON. The server
  compares the most it can cost with the maximum the person was shown, and limits the length of the reply to match. A task delivered twice is taken once. Google's library is told not to resend by itself.
- **Other shots cannot change.** The reply is not trusted about it: only the rows of the people and doors that were decided about, in the shots that
  were, are taken from it; the rest is what was stored. A result in which anybody else would still be otherwise in another shot, of this scene or
  a later one, is refused. **Not so with own words among the decisions**: code cannot know whom they mean, so that whole shot is taken, and the
  other shots where somebody else changes are named for the person to look at. What follows for the corrected person is shown, never refused.
- **The engine decides, not the reply.** The whole chain is evaluated again with the scene in place, and each decision is read from the states it
  gives. A decision that is not so in the result is never offered for approval.
- **Never late.** The basis (staging, words, decisions) is named at the preview and compared at the start, when the reply is judged and at the
  approval, which is one transaction. Changed meanwhile: not used, and said so.

| Status | Stage 4B |
|---|---|
| Free validation | Six stagings Gemini made earlier, played again with invented replies: 350 right corrections: 310 read as done, 40 refused, see (2) below; 350 replies that corrected nothing, none read as done; the same corrections among changes nobody asked for gave the same result, and none of those reached a locked shot |
| Tests | Unit, page, switch matrix (195 of 195, no driven request changes) and closure files, on the final code; the backend parts concerned have one failure, which the base has too; emulator 7 of 7 (two starts at once, one task delivered twice, an approval and another change at once). Not run: the full backend suite, three seeds, Python 3.11 (one phase end is planned for all of stage 4) |
| Independently reviewed | 2026-12-25, by one reviewer who did not write it. First NOT READY (three High: a result that had lost the chosen person was offered as "cannot be told"; somebody to be seen from the start could never be put there, and was charged each time; somebody else could change the whole next scene). Second round NOT READY (High: a right correction was refused when the person wore a bag with something in it). Third, narrow: READY WITH CONDITIONS, no High. Its condition (a change to what the corrected person carries was not said) is fixed and tested, and was not reviewed again. Accepted, Low: number (3) below |
| Paid validation | One small trial, 2026-12-25, on the owner's yes, $1.04: six stored stagings with 13 planted mistakes, one request each. 13 of 13 decisions done as chosen, nothing else changed, six of six could be approved and undone exactly. It is no rate: short scenes, planted mistakes, no page, queue or store. An answer in own words that differs from the Direction makes the app ask once more |

Before it is turned on: (1) a small paid check on real scenes, with its own permission. (2) A correction that makes a later, locked shot impossible
(somebody moved out of the room whose door they open next) is refused **after** the call was paid for: the page says so, and another answer or an
edit of the Direction is needed. (3) What the comparison of stage 4A leaves undecided (a room by a word its description does not
settle, ajar for open, the center of the picture for a side) is offered with "please check yourself" and both values, not refused; whether it
should be refused is the owner's to say. A storyboard made before the change still counts as current, as it does after an answer of the state review;
drawings and clips go stale (`rc4_staging_versions_enabled`), the approval of the Direction lapses. (4) A scene that was sent the injuries of an
earlier one cannot be made again alone once those have changed. (5) That the reply's length limit counts the model's thinking, on which the
maximum price rests, is to be confirmed in the paid check. (6) A Direction staged before the switches it
needs, or whose stored scenes today's engine no longer reproduces, cannot have one scene made again: the page says the whole Direction has to be.

## Spatial ownership, stage 4C: the words of one shot written again as was decided (`rc4_direction_rewrite_enabled`)

Built 2026-12-28 behind `rc4_direction_rewrite_enabled`, **off in every environment and in no quality profile**. It does nothing unless all
of stage 4B is on, `rc4_scene_restage_enabled` included. With it on, a decision that Direction's own words are wrong can be carried out: the
shots it is about are written again **once** for a price shown before, the page has every changed text beside the one before, and nothing
changes before the person approves. An approved one can be put back exactly while nothing else has changed. The price, the one call, the
approval and the undo are stage 4B's.

How it is held:

- **Only words and positions of the shots a decision is about.** Shot number, script lines, purpose, length, who acts and every other shot are
  never taken from the reply. What is said aloud stays word for word. A shot that cannot tell it without a cut says so and is refused
  (`needs_split`, stage 4D).
- **Code never says that a sentence tells the choice.** It checks that the positions beside the words have it and that a sentence of that moment
  was changed, and refuses a sentence that plainly tells another thing. The page then says "recorded as you chose, please read the sentence" and
  shows the sentence of each moment. A reader that did say "done" was tried and removed: in three rounds of review ordinary sentences
  passed it ("In the photograph, the host is standing").
- **Nobody else.** Data about anybody no decision is about is put back where no new sentence names them. What contradicts it is refused, and
  every sentence that came or went and is not surely about the decided alone is listed to be read.
- **The staging is kept**, and a decision that neither side had goes on to stage 4B without being asked again.

| Status | Stage 4C |
|---|---|
| Free validation | Seven tries on six stored scenes with invented replies: right ones pass all marks; replies that change nothing, change more than was asked, or are broken are all caught |
| Tests | 2026-12-28, on the final code: 87 of its own, 55 of the word reader, stage 4B 57, closure 548, switch matrix 196 of 196, emulator 5 of 5, page 110 of the parts concerned, types and lint clean. Not run: the full backend suite, three seeds, Python 3.11 (one phase end is planned for all of stage 4) |
| Independently reviewed | 2026-12-28, by one reviewer who did not write it, four rounds. The first three NOT READY; the High of the last two was one and the same: code said "done" for sentences that did not say it. Closed by taking that answer away. Fourth: READY WITH CONDITIONS, no High. Its two Mediums (data that leaves the choice out or has another word was offered; unchanged texts that may contradict were not shown) are fixed and tested, and were not reviewed again, as the reviewer advised. Accepted, Low, beside the list below: an approval can count again when, after an undo, the very same words are approved a second time; a true sentence with two steps about somebody else ("sits, then gets up") is refused |
| Paid validation | One small trial, 2026-12-28, within the owner's $10 for the rest of stage 4: $0.73, seven tries on six scenes with 15 planted mistakes, one request each, and one staging after it. 15 of 15 decisions are in the positions as chosen, six of six could be approved and undone exactly, nothing locked changed, the one that needs a cut was refused. A reader who did not know what was right found 15 of 17 decided things in the new words by the frozen marking, which asked for 16: **that mark failed**. Both misses are "bar" for "the bar"; by meaning it is 17 of 17. No corrected shot contradicts itself, three of the planted ones did. It is no rate: short scenes, planted mistakes, no page, queue or store |

Before it is turned on: (1) stage 4B's list. (2) Accepted, Low: a reply that corrects only the positions, because the sentence was right all
along, is refused after it was paid for (the prompt asks for the sentence to be written plainly in any case; accepting it would let an approval
given before an undo stand after it); speech after a colon without quotation marks is not protected; a new sign or note in quotation marks is
refused; a fuller sentence about somebody else with fuller data is refused; that the words come before the staging is kept by the page
only, the server would take them the other way round.

## Spatial ownership, stage 4D: one scene divided into shots again as was decided (`rc4_scene_split_enabled`)

Built 2026-12-28 behind `rc4_scene_split_enabled`, **off in every environment and in no quality profile**. It does nothing unless all of
stage 4C is on, `rc4_direction_rewrite_enabled` included. Where stage 4C says that one shot cannot tell a decision, the scene can be
divided into shots again. That is **two steps with one paid call each, each at a price shown before it**: Direction divides the scene, the
person looks at the new shots, then their staging is made. One approval at the end uses both; before it nothing changes, and after it everything
can be put back exactly while nothing else has changed. The price, the one call, the approval and the undo are stage 4B's.

How it is held:

- **Only this scene.** Every other scene's shots, numbers, words and staging are the stored ones. A shot that comes back word for word is the
  earlier shot whole: its data, purpose and camera are not taken from the reply.
- **New numbers.** Code names the new shots with numbers the scene never had, also not in a division that was undone, so a picture or clip of an
  earlier shot is never taken for one of a new shot.
- **Every script line once and in order**, and everything in quotation marks is said as before, by the same person: nothing new, lost or doubled.
- **Where a decision was made is found by code**, not by the model: at the first or last script line of its shot, with a new shot without a line
  right beside it where the earlier neighbour stayed as it was. What was chosen has to be so at that very point. As soon as the place can be read
  in two ways (a shot moved, joined over the point, or a shot without a line whose it is nobody can tell), the app says "please check yourself"
  and lists the sentences of every place it may be. As in stage 4C it never says that a sentence tells it.
- **What cannot come along is said first.** Other answers about the scene's earlier shots end with those shots. They are listed, with what the
  person wrote, before anything is paid and before the approval. Where the new staging differs from the new words, it is asked again.
- **What the script does not have** is refused (`needs_script`), and nothing is offered to pay for while that is so.

| Status | Stage 4D |
|---|---|
| Free validation | Rehearsals of the prepared paid test with made-up replies: right 10 of 10 criteria; nothing done 3, careless 5, broken 2, as they should. 62 offline checks of the marking. 27,762 groups of random divisions: no certain place that is another shot's; 60,000 ordinary divisions per kind: where only the decided shot changes the place is always certain and right |
| Tests | `tests/test_rc4_scene_split.py` 122, on the emulator with 4A to 4C 8, function classification 548, 4A and 4B 108, 4C 87, the page's parts 115. The full suite, three seeds and Python 3.11 are run once at the end of stage 4 |
| Independently reviewed | 2026-12-28, five rounds by one reviewer: NOT READY four times (High: a wrong division could pass, or a right one be refused after payment, around shots without a script line and shots that were moved), each fixed with tests; fifth: **READY WITH CONDITIONS**. Its two Medium (a right division refused) and one Low were fixed after it, with tests; those last changes were not reviewed again, and they can only turn a refusal into "please check yourself" |
| Paid validation | 2026-12-28, one run, $2.14 (the owner's budget of that day), four invented scenes and one that had to be refused: **11 of 12 criteria**. 11 of 11 decisions as chosen, four of four scenes approved whole and put back exactly, one request a step, the scene that needs another script refused. Missed: a reader noted a jump between two shots in three scenes (one allowed); all three were in the earlier Direction already, at cuts nobody decided about. It is no rate |

Before it is turned on: (1) the lists of stages 4B and 4C. (2) The storyboard of the whole episode has to be made again after an approval, because
it is current only while it has exactly the Direction's shots; the page says so. (3) Pictures of shots in later scenes that are planned from this
scene's earlier shots count as out of date (stage 2F's rule); the page lists those shots. (4) Accepted, Low: a rule nobody may accept that was there
before for the same person is not counted again when it appears in more of the new shots; the price of the second step is not shown before the
first; the server does not ask for a `needs_split` before a scene is divided, only the page does; stage 4C is offered again when an attempt on
another scene became the latest one; the comparison with the first version shows a person's division as a change. A line that an
unseen voice says is not noticed when it is given to another unseen voice, or when it repeats an acted line. An audio text that quoted only the
beginning of an acted line and drops it is refused. A door with another name counts as the scene's only door where no name links exist (stage 4A's
rule).

### Phase end of stage 4 (4A to 4D), 2026-12-28, on `c9555e999`

| Check | Result |
|---|---|
| Full backend suite, seeds 0, 1, 12345 | 40,969 tests each; 0 new failures against the base `887761f9a` and against stage 3 |
| Python 3.11 | 40,772 tests, the 29 failures of stage 3 and no other; the gate's own verdict is FAIL, because this step has no run of the base beside it. The switch matrix alone with 4 GB: 197 of 197 |
| Emulator, every suite | 141 of 141 |
| Front end (on `2b1acd9d3`; nothing of it changed since) | 11,090 tests, type check clean, lint without errors on the changed folders |

A first run on `2b1acd9d3` had one new failure (stage 4D read the staging prompt switch itself); fixed in `c9555e999`, then everything was run again.
**Not shown by any of this:** that nine of ten questions the app asks are real ones on new scenes, and how all of it works through the real page
and queue. Every switch of stages 2F to 4D stays off.

## Spatial ownership, stage 5A to 5C: the first picture from the approved positions (`rc4_picture_from_approved_enabled`)

Built 2026-12-28 behind `rc4_picture_from_approved_enabled`, **off in every environment and in no quality profile**. It does nothing unless
`rc4_position_review_enabled`, `rc4_shot_agreement_enabled` and `rc3_place_plan_enabled` are on too. Before it, step 5 read the sentences again
and could move somebody or open a door that was approved otherwise.

- **5A, the approved picture** (`app/core/rc4_approved_picture.py`): of each shot, who is in its first picture, where, in which doorway, how each door
  is, who touches whom: the approved staging's. Who comes in later, and the side and depth where they are one step off the staging: Direction's data
  (the owner's decision of 2026-12-28). It is made of the stored Direction, before anybody's edit of the storyboard's words.
- **5B, the request**: people, doors and doorways of the request and of the place plan come from it, and no sentence moves them. The sentences are still
  sent whole; they win on expression, hands and touch, and on a pose only where the two sides did not agree on one. Direction also says in which room
  the camera stands (`camera_place`, the owner's decision of 2026-12-28), asked for only with the switch on.
- **5C, the guard**: before the first paid call, and again on the request as it is sent, the plan is measured against the approved picture. A person
  missing or too many, another room, a spot farther than 0.8 m, a doorway, a door, sides swapped, or no plan at all stops the shot before anything is
  paid. One step aside is only told. The page says who or which door in plain words and opens Step 4. A sentence of the first picture is changed on
  the storyboard only after the person said that nobody and no door moves by it; that answer is in the edit's record.

| Item | State on 2026-12-28 |
|---|---|
| Off | Identical to the merged code on 12 of the 14 demo shots: loaded Direction, plans, shot specs, staging text, prompts, schemas, content hashes (S03_SH06 and S03_SH07 were left out of that comparison: too slow) |
| 123 stored shots with position data | Nobody missing or too many; 30 pictures differ from the staging's by Direction's framing or by who comes in later |
| 14 demo shots | 13 pass, nobody farther than 0.8 m from the approved spot; S03_SH01 is held: its camera cannot show one of the two people |
| Real models and pictures | **None.** Whether an image model keeps to the request is stage 5D's paid test |

**Before it is turned on:** the paid test of 5D on stories never used, with the camera's place asked of the real Direction; a Direction made anew, for `camera_place` is not in stored ones (without it the camera's side is read from the words, as before).

**Accepted Lows and limits:**
- A shot whose place has no approved plan is drawn with the approved people and doors, not compared, and the page says so.
- "The camera cannot show somebody" holds the drawing and has no "draw it anyway": that is the owner's choice to add.
- The guard reads no free text, and does not check which way somebody faces, what they hold, or the camera's side of a door.
- The page's question about an edited sentence comes after that sentence was translated (a small text call), and it is translated again on "no".
- Clips (step 6) still read the words. That is stage 6A to 6C, below.

## Spatial ownership, stage 6A to 6C: the clip from the approved positions (`rc4_clip_from_approved_enabled`)

Built 2026-12-29 behind `rc4_clip_from_approved_enabled`, **off in every environment and in no quality profile**. It does nothing unless
`rc4_picture_from_approved_enabled` (with all it needs), `rc4_staging_versions_enabled`, `rc3_scene_graph_enabled` and
`rc4_story_in_clips_enabled` are on too. Before it, a clip read the staging again beside its approved picture, and told somebody who comes in during
the shot as already standing there.

- **6A, the record** (`app/core/rc4_approved_clip.py`): of each shot whose picture was drawn as approved, who is there when it opens, who comes in
  later and by which door, and what is different when it ends (only where Direction and Staging agree on it). A shot whose picture was drawn the
  older way is told as before.
- **6B, the text**: the clip's staging text and the facts of prompt 06 come from it. An instruction a person edited is not written over; the page says
  where it speaks against the approved positions.
- **6C, the guard and the page**: the finished text is read back before anything is paid. Sides swapped, a person missing, too early or not of the
  shot, or a door in another state stops the clip. One step aside is only recorded. A clip waits for its own picture and for that of the shot it goes
  straight on from, not for every picture; the final video still needs every one (both the owner's decisions of 2026-12-29). After the clip two more
  questions are asked and only shown; nothing is made again for them.

| Item | State on 2026-12-29 |
|---|---|
| Off | The staging text and every measured value of 94 stored shots are the same as before the change |
| On, the same 94 shots | Nobody told as there too early (11 were), nobody held for a picture that is right, no side or depth told otherwise; the text is 191 words in the middle (200 before) |
| Faults put in on purpose | 519 of 519 held; none of the 94 right shots held |
| Real models and video | **None.** Whether the video model keeps to the text is stage 6D's paid test |

| Independent review | 2026-12-29, two rounds: NOT READY (five High, four Medium), all fixed, then **READY to merge with the switch off**. Its two new Mediums and most Lows were fixed after it and not read again |

The seven stories of that measurement were also used to build stage 5, so they are not independent evidence.

The review changed: people whose names begin alike or are the same keep their own lines; the clip is told that the approved positions win on its
opening and the story on what happens; a render already paid for is finished, and no other is bought with a text that is held; somebody behind a shut
door does not hold the clip; the page knows a picture drawn from older positions; the short video text (`rc4_compact_prompt_enabled`) is not used for
these clips.

**Accepted, with the reason:**

- The instruction the model wrote is compared with the positions, recorded and told on the page, but does not hold the clip. Whether it should is the
  owner's choice.
- An instruction that names somebody in Korean only is not compared (the staging names are English).
- A clip the server refused for a reason the page does not know waits until a picture changes or the page is opened again.
- A clip that was finished because it was already paid for keeps the finding in its record; the page does not show it on a finished clip.
- A shot whose own words tell the opening otherwise than the approved positions is not noted on the clip; Step 4 is where that is asked.

**Before it is turned on:** the paid test of 6D (old and new side by side), and a look at the page in a real browser.

## Three script rules (`rc4_script_scene_rules_enabled`)

Built 2026-12-28, **off in every environment and in no quality profile**. The PD's edit of 2026-12-21 left out 84 sentences of 01, 02, 03, 05 and 07.
Of them 48 are still said in other words, 9 lost only a detail, 9 are of no use to a model, and 18 are gone; those make three rules: places and times
that differ are kept apart, spoken words are dialogue beats, and the script goes on to its last required result. The owner chose three short, general
rules (2026-12-28) and not the old sentences, which spoke of one story. They are Mithril's own block (`app/prompts/rc4_script_scene_rules.py`), added
to 01, 02 and 07 by the handlers, so an edit of the PD's files cannot drop them.

| Item | State on 2026-12-28 |
|---|---|
| Off | 01, 02 and 07 are asked exactly what they were asked before; nothing new is stored |
| On, tested without a model | The block comes once: plain, canon, must-have, with the narrative plan, with the source facts, in Korean and English projects |
| Independent review | 2026-12-28, two rounds: READY WITH CONDITIONS (no High; four Medium in the wording, one in the tests: all fixed), then **READY**. Its two last Lows were fixed after it and not read again |
| Real models | **None.** |

**Before it is turned on:** a small paid check of the script step through the real worker, with the switch on and off, on stories with a dream or a
flashback, a phone call, a line read aloud and a crowd line; the owner's own yes.

**Accepted Lows:** the local evaluation scripts (`scripts/rc3_eval`, `scripts/rc3_optimizer`) do not add the block and the switch is not in a run's
stored configuration (recording it there would change what is stored with it off); a call made with it says so in its prompt version (`scene-v1`). 07
follows the switch of the moment, not of the script it reads.
