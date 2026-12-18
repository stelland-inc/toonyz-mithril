# Spec: The PD writes must-have points, and 02 keeps them

- **Issue:** #1147
- **Intent:** [intent.md](intent.md)
- **Author:** rafiisakh-io
- **Status:** draft
- **Date:** 2026-12-16

Covers the intent's outcome 1. Outcomes 2 and 3 get their own specs.

## 1. Summary

- On the Script step, the PD adds, edits and removes must-have points. Each has a short text and at least one source
  paragraph.
- When a run has must-have points, 02 gets one extra rule that says what they are. Without them, its request is as today.

## 2. Facts (from code, 2026-12-16)

1. The contract stores `requiredMoments: [{momentId, sourceRefs, description}]`. The API already accepts any description.
2. `editorial_inputs` sends them to 02 as `must_keep_source_refs: [{source_refs, moment}]`.
3. 02's text explains `required_events` (always sent empty) and `locked_dialogue`, not `must_keep_source_refs`. In three
   places it forbids making narration or thoughts into dialogue, or allows only action, expression or voice-over for them.
   In the saved trials, 0 of 15 scripts without a must-have point broke this, and 5 of 5 with one did.
4. `clean_contract` changes input silently: a moment without a known paragraph is dropped, paragraphs after the 20th are cut,
   and text after 300 characters is cut.
5. The panel lists suggestions only. A saved moment is matched to them by its exact paragraphs. 01 makes new events in every
   run, so **after a rerun a saved moment can be in force but not shown**, and cannot be removed.
6. Two moments on the same paragraphs overwrite each other in the panel, for the same reason.
7. Suggestion IDs (`M-P0004-1`) can repeat across runs with another meaning.
8. `GET /rc3-fidelity` does not return the source paragraphs, so the page has nothing to choose from.
9. Extra rules are added to 02 as template variants, e.g. `CANON_RULE`. The package's `.txt` files are not changed. English
   versions are made automatically.
10. `DIALOGUE_INVENTED` is an error only under `verbatim_default`, and only for a beat whose cited paragraphs contain a quote.
11. Voice-over needs both `brief.allow_voiceover` (a checkbox on the page) and `rc3_voiceover_enabled`, which is off by default
    and in no profile. When it is not allowed, `repair_voiceover` turns a voice-over with a speaker into a **spoken** line.
12. The feature is on with `RC3_FIDELITY_CONTRACT_ENABLED` or the `rc3.v2` profile and later.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Switch | No new one. It stays behind `rc3_fidelity_contract_enabled`. | Nothing changes unless a PD saved points. Where the feature is on, points already saved get the new rule on the next run. |
| D2 | Stored shape | Unchanged. | Saved contracts keep working, and so do the checks that read them. |
| D3 | IDs | A point gets a new unique ID when it is added, also from a suggestion. The panel uses that ID, not the paragraphs. | Facts 5 to 7. |
| D4 | The panel | Two lists. **Must-have points:** every saved point, each can be edited or removed. **Suggestions:** "Add" copies one into the first list, where it can be shortened. | Every point in force is visible. |
| D5 | Choosing paragraphs | `GET` also returns the run's paragraphs (`id`, `text`). The PD ticks them, with a text filter. | Fact 8. The route already checks project access. |
| D6 | Invalid points | `PUT` refuses with 422 and names the point: empty text, over 300 characters, no known paragraph, or over 50 paragraphs. The panel blocks Save for the same reasons. | Fact 4: a point must not vanish silently. 50, because broad suggestions already reach 19. |
| D7 | The rule | `MUST_HAVE_RULE` (§4), added to 02 only when `must_keep_source_refs` is not empty, with and without canon. 01 is unchanged. | Fact 9. |
| D8 | Narration as dialogue | Not allowed, also not for a must-have point. A point is kept by the source's own dialogue, visible action, or voice-over when allowed. Otherwise 02 reports it. | 02's own rule, set by the product owner, stays (see the intent). |
| D9 | Eval candidates | A run with a #1077 candidate keeps the candidate's text, without the rule. | Mixing two changes would measure neither. |
| D10 | The check | `REQUIRED_MOMENT_MISSING` is unchanged. | Checking the meaning is outcome 3. |
| D11 | Number of points | No limit. The trial tries three at once. | Only one has been tested. |
| D12 | Voice-over off | The panel says that a point found only in narration may not be possible without voice-over. Adding a point never turns voice-over on. | It is the PD's choice for each run, and it changes the audio. |
| D13 | Made-up dialogue | When a run has must-have points, the page warns about each spoken line that is not in the source's own dialogue. It is advice: it blocks nothing and is not a check error. | With voice-over off, 1 of 5 trial scripts still made up a line, and nothing reported it. `DIALOGUE_INVENTED` does not catch it: it skips a beat whose cited paragraphs have no quote (fact 10). On sandbox it also happened once with voice-over allowed (question 6). |

## 4. The rule (wording confirmed 2026-12-16)

```
## 꼭 살릴 내용 규칙
- `editorial_contract.must_keep_source_refs`는 PD가 이번 대본에서 반드시 살리도록 정한 내용이다. `moment`는 전달할 내용이고
  `source_refs`는 그 근거 문단이다.
- 대본만 본 관객이 각 `moment`의 뜻을 이해할 수 있어야 한다. 문단 ID만 연결하거나 표정과 분위기로 암시하는 것은 전달로 보지 않는다.
- 전달 수단은 다음 순서로 고른다. (가) 원작의 직접 대사, (나) 뜻이 분명한 화면 행동, (다) `brief.allow_voiceover`가 true일 때의
  voiceover.
- 이 항목을 살리기 위해서라도 지문이나 인물의 생각을 실제로 말하는 대사(`spoken`)로 새로 만들지 않는다.
- voiceover에는 `moment`와 근거 문단에 있는 사실만 담고, 인물이 아직 모르는 일을 말하게 하지 않는다.
- 목표 시간에 담기 어려우면 부차적인 설명부터 줄인다. 위 수단으로 전달할 수 없으면 조용히 빼지 말고 status=review와 issues에 해당
  `moment`와 이유를 남긴다.
```

## 5. Requirements

- R1. With the feature off, or with no must-have points, 02's template and payload are unchanged. 01's always are.
- R2. With points, 02 gets the rule once, after the canon rule when there is one.
- R3. Existing templates and their lock entries are unchanged.
- R4. The PD can add, edit and remove a point. Saving and reopening shows the same points.
- R5. Every saved point in force is shown, whatever the run suggests.
- R6. Two points can share the same paragraphs.
- R7. Each case in D6 is refused, and the stored contract stays as it was.
- R8. A contract saved before this change still loads, applies and can be edited.
- R9. Locked lines, the dialogue setting and the notice for an outdated contract work as before.
- R10. With voice-over off, the panel shows the D12 note when there is at least one point.
- R11. New page text is in `public/translations.csv`, in Korean and English at least.
- R12 (D13). With points, a spoken line made from narration is shown to the PD as a warning, also when its cited
  paragraphs have no quote. The source's own lines, whole or cut, and voice-over lines give no warning. A quote that runs over
  several paragraphs counts as the source's. Where the source writes a name as a glossary ID (`C_LEON_PRESENT`), the name
  counts as the same word. A line that only rewords the source's dialogue gives no warning either (2026-12-17): a sentence is
  warned about when two of its words, or half of them, are nowhere in that dialogue. It compares words, not meaning, so a line
  made up from words the dialogue uses elsewhere is not found. Without points, nothing changes. "Points" are those of the contract saved now,
  not of the one the run used: removing them all hides the warning, and adding one shows it on an older script.

## 6. The trial

It uses the eval's key and a spending cap, writes blind numbered scripts, and changes nothing in the app.

| Arm | Story | Points | Rule | Voice-over | Scripts |
|---|---|---|---|---|---|
| V (made already) | Part 4 | none | no | allowed | 5 |
| K (made already) | Part 4 | 1 | no | off | 5 |
| N1 | Part 4 | 1 | yes | off | 5 |
| W1 | Part 4 | 1 | yes | allowed | 5 |
| W3 | Part 4 | 3 | yes | allowed | 5 |
| S0 | a second story | none | no | allowed | 5 |
| S1 | a second story | 1 | yes | allowed | 5 |

V made the traitor clear in 2 of 5 scripts. K did in 5 of 5, each with new spoken dialogue.

**Counted by the script:** spoken lines that are not in the source's own quotes. The text is joined before quotes are read,
because a quote can run over several paragraphs. A reader checks every line it lists.

Each script lists every point of its story, also the ones its arm was not given, so the list does not give the arm away. The
pass rule uses the first point. The second story can be added after the first is marked; the trial passes only with both.

**Marked by a Korean reader**, for each point: does a viewer who knows only this script understand it? Does any voice-over line
say something the source does not?

**It passes when:**
- no script in N1, W1 or S1 has new spoken dialogue made from narration (changed after the Part 4 result, question 5: at most
  1 of 5 in N1, because the page warns about it (D13); still none in W1 and S1, which both had none. For the released feature,
  a rare one with voice-over allowed is accepted too, question 6);
- the point is clear in at least 4 of 5 scripts in W1, and in S1;
- no voice-over in W1 or S1 says something the source does not;
- every N1 script either makes the point clear or names it in `issues`.

If only N1 fails, and only because a point is neither clear nor named in `issues`, the feature needs voice-over: the page then
asks for it when a point is added. New spoken dialogue made from narration is a failure of the rule, except the 1 of 5 allowed in N1. S0 shows whether the second
story needed the point. W3 only informs D11. Five scripts per arm are a smoke test, not proof.

Expected cost: 25 new scripts, 50 calls, about $2.10 at the $0.08 to $0.09 per script of the last trials.

## 7. Open questions

1. ~~Is the Korean in §4 right?~~ Yes: natural, and no conflict with 02's other rules (answered 2026-12-16).
2. Which second story, and which point in it? Best is one where a script already lost something important. (PD)
3. ~~If W1 passes, can `rc3_voiceover_enabled` be turned on?~~ Yes (answered 2026-12-16). It is still off; turning it on is part
   of the release.
4. Should the must-have feature be on in production? Its setting there has not been checked. (Owner; needed before release)
5. ~~With voice-over off, 02 may still sometimes make up a spoken line for a must-have point (1 of 5 in N1). Is that acceptable if
   the PD is warned about it (D13)?~~ Yes: rafiisakh-io, and joonghoshin-ux as passed on by rafiisakh-io (2026-12-16).
6. ~~With voice-over allowed, 02 also made up a spoken line once on sandbox (1 of 5 runs; 0 of 15 in the trial). Is a rare one
   acceptable there too, with the same warning (D13)?~~ Yes: rafiisakh-io (2026-12-18). The rule's text stays as it is.
