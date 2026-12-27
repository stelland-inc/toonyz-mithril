# Testing & Review Efficiency Policy

**Status:** in force from 2026-11-26, set by the owner, who is the user. **Scope:** all phased work in this repository: the Step 3 roadmap (M0 to M14), its slices and units (for example M1-6 Store phases and steps, U1 to U7), and any later work organised in steps and phases. **Applies to:** every person and every Claude session, account or conversation working in this repository. It does not depend on any conversation history or account memory. **Changed by the owner on 2026-12-22:** output comes first, and mutation testing is limited (section A).

The rules are binding defaults. An explicit instruction from the owner for a particular step overrides them for that step only. Examples: "run full regression now", or "review this step independently".

## Words used here

- **Step:** one authorized unit of implementation inside a phase, for example M1-6 Phase 2 Step 2.5.
- **Phase:** a group of steps with a planned end, for example M1-6 Phase 2, which ends with its regression step (2.8) and review step (2.9).
- **Changed modules:** the source files a step changes or adds, and the test files that cover them.
- **Seeds:** runs under `PYTHONHASHSEED` values. The three-seed set is 0, 1 and 12345.
- **Undo or mutation testing:** deliberately breaking code to show that a test fails. Targeted means only the functions a step changed. Full means every module of the phase.
- **Live code:** code whose result can reach a picture, a clip, a prompt, a cost or stored user data with the switches as they are, or as the phase will set them. Code that only records in shadow, and that nothing reads, is not live.
- **Output comparison:** the same stored inputs run through the old and the new code, with every difference listed. For Direction and Staging work these are the stored Directions (54 shots on 2026-12-22), offline and free.
- **Slow test:** a test that uses a real emulator, real concurrency, real timeouts or real processes. Mark it so it can be run on its own (for pytest, `@pytest.mark.slow`).

## A. Tiered testing

| Timing | Required testing |
|---|---|
| During implementation | Only the unit tests relevant to the changed modules |
| End of each step | The output comparison where the change can alter an output, the changed modules' tests, the relevant emulator tests, and one seed. No mutation testing |
| End of each phase | Full regression, three seeds, Python 3.11 compatibility validation, and one mutation run where the rules below ask for it |

Full regression runs once per phase, not after every step, unless a specific risk calls for more. When it does run more, the step report names the risk.

Output first (owner, 2026-12-22):

- Passing tests and killed mutants show that the tests notice a change. They do not show that the output is right. A step report therefore says first what changed in the output and whether that is right, and only then gives the test counts.
- A new test for a fix is still shown to fail on the old code.
- Pictures and clips are judged by looking at them, several fixes together. Paid runs still need the owner's yes each time.

Mutation testing (owner, 2026-12-22):

- It runs once, at the end of a phase, on the final commit, and only for changed live code that affects an output, a cost or the safety of stored data. Code in shadow gets none until the phase that makes it live.
- It is not repeated to raise the number of killed mutants. It is repeated only when the run itself was not valid, or when the code it covered changed in a way that matters.
- Survivors are read once: fix what shows a real fault, list the rest.

Other heavy runs (full regression, three seeds, Python 3.11) also run once, on the final commit of the phase, not after each small fix.

## B. Independent review

- One independent review per phase.
- Every step still has its own implementation checklist and its relevant tests.
- Blocking and High findings are always fixed.
- Medium findings are fixed when that is inexpensive. Otherwise, give enough test evidence or document the accepted risk.
- Low findings are recorded for assessment at the end of the phase.
- Do not repeat the independent review automatically after every remediation.
- Repeat a review when a High finding has been remediated, or when material risk warrants it.
- A phase is never declared accepted without its required final review.

## C. Concurrency testing

- Prefer fake clocks and fake transports for retry, timeout and in-doubt logic.
- Use real emulator tests only for scenarios that genuinely need real concurrency behaviour.
- Mark expensive tests as slow.
- Run slow tests at the appropriate step-end checkpoints.

## D. Infrastructure optimization

These are standing improvement items. Each one still needs its own authorization before code changes.

- Investigate and resolve the roughly 2,400 legacy backend test failures that appear when the whole backend suite runs in one process. Check especially the pytest-asyncio event-loop configuration. Until this is resolved, compare failing test IDs against the base commit; never read the single-process total as a regression signal.
- Evaluate pytest-xdist, with at most four workers per session.
- Do not run several resource-intensive test sessions at the same time on one machine.
- While one session runs expensive tests, other sessions work on implementation or lightweight tasks.

## E. Approval batching

- Where practical, group sequential low-risk steps under one approval checkpoint, instead of waiting for approval after every step.
- Never bypass the owner's explicit approval for architectural decisions, scope changes, destructive operations or high-risk changes.

## Non-negotiable quality requirements

Efficiency never means lower engineering quality. These stay mandatory:

- Never remove acceptance criteria to make a step pass.
- Never skip required tests silently.
- Never hide or reclassify findings to obtain approval.
- Never claim that tests passed without actual execution evidence.
- Keep baseline comparisons where they are needed.
- Maintain regression coverage.
- Full phase-end validation stays mandatory.
- An independent review stays mandatory before phase acceptance.
- Document every deferred finding and the reason it was deferred.

A target such as "30 to 60 minutes per step" is a target. It is never a reason to skip testing.

## Transition

- The policy applies from the next eligible step after 2026-11-26.
- Work already in progress finishes under the instructions it was started with.
- Running implementations, tests and reviews are not interrupted or restarted to apply this policy.

## How a session applies it

1. Read this file before starting or continuing any step or phase.
2. In each step report, state the testing tier that was run (section A) and give the evidence: commands, counts and pass or fail.
3. In each phase report, list every deferred finding (Medium accepted-risk and Low) with its reason, before asking for acceptance.
4. If the owner's instruction for a step conflicts with this file, follow the instruction for that step and say so in the report.
