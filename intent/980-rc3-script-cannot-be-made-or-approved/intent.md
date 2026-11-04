# Intent: An RC3 script can't be made from a project's source, read, or approved

- **Author:** Rafi Ramadhan
- **Issue:** #980 (child 1 of epic #979)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-10-29

## Problem
The RC3 chain (epic #979, package in `mithril-backend/app/prompts/rc3/`) starts with two
prompts:
- **01 story understanding:** source → story pack (characters, places, events with cause,
  result and who knows what, unknowns), every item citing source locations.
- **02 adaptation script:** story pack → scenes, each an ordered list of action / dialogue /
  reaction beats. Dialogue text lives only in dialogue beats, one speaker each.

Nothing in Mithril runs them, and there is nowhere to read or approve the result:
- **The inputs don't exist in this shape.** 01 takes `brief`, `source_bundle` and
  `previous_state`, and must cite source locations by ID. 02 also takes an
  `editorial_contract`: required events, locked lines (beat, text, speaker), allowed
  disclosures, reorder and design policy. RC3 says the server owns the contract; the model never
  writes it (`IMPLEMENTATION.md`, "서버 소유 데이터"). Today's Story Adaptation takes one Story
  Splitter part's text plus glossary location entities (`app/models/job.py:1512`) and has no
  contract.
- **No script view or approval.** RC3 builds the synopsis view and the screenplay view from the
  same beats (`render_story` / `render_screenplay` in `contracts.py`). Direction (child 2) may
  only start from a script the PD approved, recorded with version and approver.

## Proposed outcome
On a text-to-video project, an admin can:
- enter the brief, with the PD's production conditions (must-keep events, what stays hidden,
  what must not be added) as plain sentences;
- run RC3 01 then 02 on the chosen source;
- see the model's `blocked` / `review` issues when it returns them, instead of a script;
- read a `ready` script as synopsis and as screenplay, both rendered from the same beats;
- approve it, recording the script version and the approver.

Checkable:
- The saved story pack and script pass the package's `story` / `adaptation` schemas.
- The script passes `check_script` against the project's real source, character, place and
  event IDs. The contract's ID lists are filled automatically from the glossary and from 01's
  story pack; required events and locked lines are empty in this child, so must-keep events are
  checked by the PD reading the script, not by code.
- Every RC3 call's raw request and response is saved.
- The copied A project's Story Adaptation behaves exactly as before.

## Affected users and systems
- Users: admin runs it; PD reads and approves. Regular creators see nothing.
- Pipelines and project types: text-to-video (source is a web novel).
- Stages: reads `story-splitter` parts and the `id-converter` glossary; does not change
  `story-adaptation`.
- Backend: new job type for RC3 01 + 02; LLM provider layer.
- Data: new RC3 data per project (brief, contract, story pack, script, approval, call logs),
  apart from today's documents.
- Prompts: RC3 `00_common`, `01`, `02` registered as their own templates and locked
  (#979 exception).

## Constraints
- Everything from epic #979: branch `rc3-test`, additive only, admin only, RC3 text as
  delivered, typed `t()` for UI copy.
- RC3 01 says reuse existing character, place and event IDs. The project's glossary IDs from
  IdConverter are the existing IDs.
- Validation uses the package's schemas and `check_script` unchanged. The schemas use
  `anyOf`, `allOf` and `if`/`then`, which a provider's structured-output mode may not accept.

## Out of scope
- Editing dialogue in the page; a change means a rerun or a data edit.
- RC3 03 onward (children 2–4).
- Production hardening: hash-based approval states, stale tracking, idempotency, budget
  reservation.

## Measurement
Done when one sandbox run on the test web novel produces a `ready` script that passes the
schema and `check_script`, both views render it, and an approval is recorded. No baseline: RC3
has never run on a real LLM, so the first run's schema pass or fail is itself the first
measurement, and any `blocked` / `review` result is recorded, not hidden.

## Open questions
- ~~Which LLM runs 01 and 02~~ Answered 2026-10-29: the same model as Story Adaptation, read
  from the deploy's `story_adaptation_llm_provider` / `story_adaptation_llm_model`
  (`app/config.py:77`, default `gemini` / `gemini-2.5-pro`), so A vs B compares prompts, not
  models.
- ~~Source range~~ Answered 2026-10-29: the source goes in as text, the way today's pipeline
  feeds Story Adaptation, not as a new episode mapping.
- ~~Who fills the editorial contract~~ Answered 2026-10-29: nobody types it. Its ID lists come
  from the glossary and 01's story pack. The PD's conditions go into the brief as plain
  sentences, which both prompts read. Required events and locked lines stay empty: they point
  at event IDs made by 01 and beat IDs made by 02, so they can't be written before the run, and
  `check_script` accepts them empty. Possible follow-up: after 01, the PD ticks required events
  from its event list.
