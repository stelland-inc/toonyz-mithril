# Intent: A late RC3 episode does not know who knows what

- **Author:** rafiisakh-io
- **Issue:** #1174
- **Type:** feature
- **Status:** accepted
- **Date:** 2026-12-20
- **Related:**
  - #831 (knowledge state for Pipeline A, which is now frozen; waiting for PD data). This intent is the RC3 version.
  - #1143 (memory between parts; neither form helped in its trials)
  - #1147 (must-have points: what an episode must show, not who knows it)
  - `rc3-lasting-facts-cannot-change-or-end` (the ledger of approved facts)

## Problem

An RC3 run reads its own episode's text, the glossary and the series canon. If episode 3 says that only A knows a secret, and
episode 30 does not repeat it, the run for episode 30 is not told. The longer the series, the more such facts are missing.

Three mistakes can follow:

| Mistake | How it can happen |
|---|---|
| **A secret comes out too early** | The glossary or canon states it, or the narration tells the viewer and the script gives it to a character. |
| **A character knows too much** | Narration becomes dialogue, and the speaker is someone who should not know. |
| **A character has forgotten** | They learned something in an earlier episode, and this episode's text assumes it without saying so. |

**A known risk of the first kind.** In `마도사의 탑` (project `Ti6STiVFalJJxwo7mErx`), the source keeps the Count's voice
ambiguous, but the glossary says the Count is female, and the story step (01) receives that (#1143).

**What exists today:**

- 01 writes a `knowledge_state` for each event, from the current episode only. Nothing carries it to a later episode.
- The ledger holds outfits, possessions, conditions and similar facts. None says who knows something.
- The knowledge checks in `rc3_adaptation_rules.py` compare a script with its own episode's source. By their own
  description they cannot judge "who knows what when the text never names it", or a character acting on a fact.

**Not measured:** how often these mistakes happen in RC3. No count exists.

## Proposed outcome

**Step 1: a small trial, with no product change.** We know whether a short, handwritten note about who knows what prevents
these mistakes in a late episode.

**Step 2: only if the note works.** Behind a new switch, off by default:

1. A run knows, for the characters in its episode, which secrets each one knows, does not know, or learned earlier.
2. It knows which secrets the viewer must not learn yet.
3. The records come from earlier episodes, each with its source, and only those a PD approved are used.
4. A record can end: once a secret is out, later episodes treat it as known.
5. The PD can see which records a run received.
6. If the records cannot be read, the run goes on as today and says so.

With the switch off, requests are unchanged.

## Affected users and systems

- **Users:** PD (approves records, reviews scripts)
- **Pipelines and project types:** the text-to-video types that have the RC3 stages
- **Stages:** `rc3-script`; the place where a PD approves records is open (question 5)
- **Backend:** the RC3 script job
- **Data:** the existing facts ledger is the likely home; existing entries must still load
- **Prompts:** 01 and 02 may change in step 2 (lockfile applies). Step 1 changes no production prompt.

## Constraints

- **Measure first.** Step 2 does not start before step 1 has passed.
- **Two kinds of time.** In stories with regression or flashbacks, episode order is not story order: "in her first life she did
  not know" must be possible to say (finding from #831).
- **Do not over-lock.** A wrong record can block a good dramatic choice. Any check warns and never blocks.
- **Little PD work.** No technical settings, and no long form to fill in for every episode.
- **No paid run without approval.** The trial's cost limit is agreed before it starts.

## Out of scope

- RAG or any embedding search. The records can be looked up by character.
- Missing or unclear moments (#1143, #1147).
- Turning on the existing carry-over and world-state switches.
- Pipeline A.

## Measurement

**Material.** One long series with a clear secret, and a late episode where it matters: one character knows, another does not,
and both appear. The episode's own text must not settle who knows. Not a regression story for the first trial.

| Arm | The run gets |
|---|---|
| A | What it gets today (the baseline) |
| B | The same, plus a short note, for example: "B does not know that A is the traitor. Do not reveal it." |

- At least five scripts per arm, with the same model, brief and settings.
- A PD confirms the note against the source before the run.
- A Korean reader who does not know the arm marks each script for the three mistakes above.
- The reader also marks whether the note did harm: a legitimate moment lost, or the secret hinted at because the note named it.

**Decision rule.** The exact numbers are fixed in the plan, before any paid run:

| Result | Then |
|---|---|
| A rarely makes the mistakes | Try one harder episode. If that is also clean, stop. |
| A makes them and B clearly fewer, without harm | Go to step 2. |
| A makes them and B does too | Do not build step 2. Consider a check after the script instead. |

## Open questions

1. **Which series and episode?** It needs a strong secret and enough episodes, and we must be allowed to use it. (PD)
2. ~~Does this replace #831?~~ Yes, decided on 2026-12-20. #831 is closed. (Rafi)
3. **Should the Count's gender stay hidden?** Still open from #1143. If yes, that story is a ready example, though it is a
   short one. (PD)
4. **Is "the viewer does not know yet" as important as "a character does not know"?** Proposed: both. (PD)
5. **When would a PD approve records?** Today's ledger proposes facts only after a final cut, which is late if the next
   episode's script is already being written. (PD)
