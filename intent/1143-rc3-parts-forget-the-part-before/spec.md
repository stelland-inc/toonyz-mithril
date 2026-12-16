# Spec: An RC3 part is adapted with what happened in the parts before it

- **Issue:** #1143
- **Intent:** [intent.md](intent.md)
- **Author:** rafiisakh-io
- **Status:** draft
- **Date:** 2026-12-16

Covers the intent's deliverable 1. Deliverable 2 (plot memory the PD approves) gets its own spec if the trial in §6 supports
it. Backend only: the RC3 script step (01 and 02). With the switch off, every request is as today.

**Working decisions** (accepted by rafiisakh-io on 2026-12-16, with the rule text in §4 and the decision rule in §6). The PD is
occupied, so the trial does not wait for them; they confirm A1, A2 and the rule text before the mode goes into a profile:
- **A1.** The Count's gender stays hidden until the source reveals it (D8).
- **A2.** An earlier part is read from its approved run, else its latest ready one (D4).

Either can change without changing the rest of the design.

## 1. Summary

A run for part 2 or later gets an `earlier_parts` block in both its 01 and 02 requests. There are two forms, because we do not
know yet which works better:

- **`text`:** the earlier parts' text, whole;
- **`memory`:** how the previous part ended, the last place named, and what 01 understood of each earlier part.

Both are built and compared before either is connected to the app. One setting picks the form: `off`, `text` or `memory`.

## 2. Facts (from code and sandbox, 2026-12-16)

1. `understand` sends `brief`, `source_bundle`, `previous_state` and the canon. `adapt` sends `brief`, `StoryPack`,
   `editorial_contract`, `source` and the canon, but not `previous_state` (`rc3_script_step.py`).
2. The canon is added by a template variant: `CANON_RULE` is appended to 01 and 02, and the variant is used only when there are
   canon rows (`rc3_templates.py`).
3. Paragraph IDs restart at `P0001` in each run, and event IDs are the model's own (`EVT_0001`, `EV0001`, `E001` in three
   runs). The same ID means different things in two parts.
4. The story schema needs at least one `source_refs` entry for every entity, location and event.
5. A run stores `source.partIndex` (from 0) and `source.textDigest`. `rc3_source_version.source_match` says whether a run
   matches the current story, part and glossary.
6. An approval is valid when `approval.scriptDigest` equals `views.scriptDigest`.
7. `list_recent_runs` returns 5 runs, too few to cover every part.
8. `place_continuity.location_ids` finds the place IDs in tagged text.
9. Every scalar `rc3_*` setting is recorded in `envConfig`. A setting the handler reads must be in `rc3_switches.HANDLER_SIDE`,
   which a test enforces.
10. 01's glossary rows carry a character's known gender.
11. `scripts/rc3_eval/local.py` runs the same `prepare`, `understand` and `adapt` with the eval's own key, limits and budget.
12. **No usable earlier run exists** for `Ti6STiVFalJJxwo7mErx`: all its runs were made from older splits.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Setting | `rc3_earlier_parts_mode: Literal["off", "text", "memory"] = "off"`. In no quality profile. | The trial decides between two forms. `rc3_entity_registry_mode` is already a mode like this. |
| D2 | When it applies | The run's text is part N of the current split, and N is at least 2. Otherwise the request is as today. | A run on the whole chapter, or on an old split, has no earlier part. |
| D3 | Earlier parts | All of them, not only the one before. | `L_FOREST_CAMP` is named only in Part 2, and Part 4 needs it. |
| D4 | Which run (`memory`) | For each earlier part: a ready run with a StoryPack that `source_match` calls current for that part. The newest one with a valid approval, else the newest (A2). | Facts 5 and 6. A run from an old split or glossary is never used. |
| D5 | No usable run (`memory`) | That part gives no records, and is listed as `text_only`. The ending and the place still come from the split text. | A PD can adapt parts in any order. |
| D6 | No IDs that restart | Carried records have no `source_refs` and no event IDs. Character and place IDs stay. | Fact 3: a carried `P0012` would point at the wrong text. The glossary is shared by all parts. |
| D7 | 01's reading, not the script | Records come from `storyPack`, not from the earlier part's script. | It says what the source says. A script leaves things out. |
| D8 | The rule | One block, `EARLIER_PARTS_RULE` (§4), appended to 01 and 02 as template variants, with and without canon. Used only when a block is sent. | Fact 2: the same way as the canon. |
| D9 | Size | `text`: at most 20,000 characters. `memory`: at most 12,000, and the previous ending at most 600, starting at a line start. Over the limit, the oldest parts are left out whole and recorded. | Recent parts matter most. These are starting values; the trial reports the sizes used. |
| D10 | Record | `earlierParts` on the run: mode, status, reason when not sent, runs used and whether approved, place and the part it came from, parts left out, characters, digest. Never the text. | The intent's "the run records what it was given". |
| D11 | Failure | Anything that fails while building the block sends none, records the reason and lets the run go on. | As for the canon and `previous_state`. |
| D12 | Re-running an earlier part | Later parts are not marked outdated. | `earlierParts` shows which runs were used. Marking them would force paid re-runs. |
| D13 | Eval candidates | A run with a #1077 candidate gets no block (`candidate`). | Candidates replace the 02 text; mixing the two would measure neither. |
| D14 | Order of work | The trial runs before the handler is connected. | If neither form helps, nothing unused reaches the app. |

## 4. The block and the rule

`memory`, with parts numbered from 1:

```json
{"mode": "memory",
 "this_part": 4,
 "previous_ending": "…",
 "last_place": {"id": "L_FOREST_CAMP", "name": "숲 야영지", "from_part": 2},
 "parts": [
   {"part": 3, "basis": "run",
    "entities": [{"id": "C_NAIL_PRESENT", "name": "나일", "facts": "…"}],
    "locations": [{"id": "…", "facts": "…"}],
    "events": [{"cause": "…", "result": "…", "knowledge_state": "…"}]},
   {"part": 2, "basis": "text_only"}]}
```

`text`: `{"mode": "text", "this_part": 4, "parts": [{"part": 1, "text": "…"}, …]}`, in story order.

`EARLIER_PARTS_RULE` (Korean draft, for the PD to check):

> ## 앞 파트 참고 규칙
> - `earlier_parts`는 이 파트보다 앞선 내용이며 문맥 참고용이다. 각색할 원문은 이 파트의 문단뿐이다.
> - 앞 파트의 사건과 대사를 이 파트의 사건이나 장면으로 다시 쓰지 않는다.
> - 이 파트의 원문과 다르면 이 파트의 원문을 따른다.
> - 지시어("그것", "그 소리")와 생략된 장소·상황은 `earlier_parts`로 이해한다.
> - 이 파트가 장소를 말하지 않고 앞 장면이 이어지면 이어지는 장소의 ID를 쓰고, `source_refs`에는 그 장면이 시작되는 이 파트의 문단을 적는다.
> - `source_refs`에는 이 파트의 문단 ID만 쓴다.
> - 원작이 지금까지 감춘 정체·성별·관계는 용어집에 적혀 있어도 대본에서 밝히지 않는다.

The fifth line is needed because the schema asks for a source reference for every place (fact 4). The last line is A1.

## 5. Requirements

Builder (pure):
- R1. Part 1, a whole-chapter run and a text that is not in the current split give no block, with a reason.
- R2. The last place is found two parts back when the previous part names none.
- R3. No `source_refs` or event ID appears anywhere in a block.
- R4. An approved run wins over a newer unapproved one. An approval whose digest no longer matches does not count.
- R5. A run from another split, story or glossary is not used, and its part becomes `text_only`.
- R6. With no usable run at all, the block still has the ending and the place.
- R7. Over the size limit, the oldest parts are left out whole and listed. The block is never over the limit.
- R8. The same inputs give the same block and digest.

Script step and handler:
- R9. Mode `off`: the 01 and 02 requests, templates and run doc are the same as today (the replay goldens do not change).
- R10. Mode on, part 2 or later: 01 and 02 get the same block, and the matching template variants.
- R11. Canon and earlier parts together: both rules and both payload keys are present.
- R12. A failed read of the split or the runs: no block, the reason recorded, and the run completes.
- R13. The run doc has `earlierParts` as in D10, with no story text.
- R14. A run with a candidate gets no block.

Prompts:
- R15. The four new template variants, and the English sibling each gets automatically, are in the prompt lock. The existing ones do not change.

## 6. The trial

Run locally with `rc3_script_step`, the eval key and a budget limit. It writes nothing to Firestore. Story text stays in
`mithril-backend/.rc3_eval/`.

**Input:** Part 4 of `Ti6STiVFalJJxwo7mErx`, split job `8f440b64-3227-4868-9c71-d2354e40f795`. The script stops if the
project's split is a different one.

**Arms:** A (no block), B (`text`), C (`memory`). Five repetitions each, with the 01 cache off.
- For C, each repetition first runs 01 for Parts 1 to 3 in order, because no usable run exists (fact 12). Each part gets the
  block of the parts before it, as it would in the app.
- That is 45 model calls: 15 for those earlier parts, and 30 for the 15 scripts.

**Scoring:** rafiisakh-io, in place of the PD, reads the scripts in random order without the arm, and marks pass or fail for
each. They do not open the key or the counts before every script is marked. If the result is close (a form is 1 script away
from helping, or from not helping), the PD reads those scripts too, when available.
1. The scene is in the forest camp.
2. "그것" is understood as the traitor, and the reasoning can be followed.
3. Nothing contradicts the losses.
4. The Count's face stays hidden and gender is not stated (A1).
5. No earlier event or dialogue is adapted again.

The script also counts, without judgement: the location ID used, dialogue lines that appear only in earlier parts, check
errors, blocked runs, tokens, cost and time.

**Decision rule, fixed before anyone reads the results** (accepted 2026-12-16):
- A form **helps** when at least 2 more of its 5 scripts pass everything than in A, and it does not fail item 5 more often.
- If only one form helps, use it. If both do, use B unless C passes at least 2 more than B.
- If neither helps, stop and do not connect it.
- A blocked run wrote no script: it counts as not passing, and as not failing item 5.

**What it does not show:** the scorer knows the design and is not the PD, so this is not a judgement of quality. Five runs on one part are a smoke test. Before the mode goes into a quality profile, repeat it on
a multi-part project of another genre. The caps are not tested by a chapter this short.

## 7. Known limits

- **Gender still reaches later stages.** D8 covers the script only. Voices and character sheets read the glossary, which says
  female, so the Count's voice can still give it away. Needs its own issue if the PD confirms A1.
- **It is applied from part 2 on.** A first part that hides something gets no rule.
- **An error in an earlier part's 01 is carried forward** (`memory`). Nobody approves these records; deliverable 2 adds that.
- **The last place named may not be where the scene is**, for example after a memory of another place.
- **The source checks may warn about a carried place**, because this part's text does not name it. They are warn-only and off
  in `rc3.v4`. Adjust them if the mode goes into a profile.

## 8. Out of scope

- Plot memory records and PD approval (deliverable 2), and RAG.
- Carry-over between episodes, and the existing switches for it.
- Showing `earlierParts` on the run page. Add it when the mode goes into a profile.
- Direction and later stages.
