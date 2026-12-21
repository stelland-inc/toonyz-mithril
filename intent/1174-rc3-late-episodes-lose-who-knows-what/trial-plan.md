# Plan: does a note about who knows what prevent mistakes?

- **Issue:** #1174, step 1
- **Status:** accepted by rafiisakh-io on 2026-12-20; stage 1 run on 2026-12-21, no mistake found
- **Date:** 2026-12-20
- **Follows:** [intent.md](intent.md)

## The story

`이번 생은 제대로 키워 드리겠습니다, 폐하!`, episodes 1 to 20. Use for testing was confirmed by rafiisakh-io on 2026-12-20. The
backup is `전생의 프로`, episode 25, on the same terms.

| | Episode 19 | Episode 20 |
|---|---|---|
| What happens | Elisa is attacked. Asencio accuses the first consort, Isabel. | Elisa talks with Asencio. The Emperor, Kaiden, gets a report. |
| Who knows who ordered the attack | Nobody in the episode, and not the viewer. Episode 20 reveals it: Kaiden, through his secret knights. | Kaiden and Jail. Elisa and Asencio only suspect him. |
| Who knows that Elisa came back from the future | Elisa. The episode's text does not mention it. | Elisa. Kaiden wonders what changed her. The text does not mention her return. |

**How a secret can get in.** Prompt 01 receives the glossary's descriptions, and the glossary covers all uploaded episodes.
The glossary of sandbox project `s7F9pS2pAAmehqcCYIcO` (episodes 1 to 4) already describes Elisa as "28세, 회귀 후". No
glossary on sandbox covers episodes 19 and 20 yet.

**It is a regression story**, which the intent wanted to avoid at first. Both episodes happen in the present life only, and the
note says so. This trial does not test scenes from the first life. It also does not test a character who forgets: no strong
case was found in either story.

## Step 0: one glossary for all 20 episodes

1. Split the file into 20 files, and remove the `제목`, `작가` and `줄거리` lines. The synopsis of episode 20 names the culprit.
2. Upload them to a new sandbox project: one glossary, one part per episode.
3. Read what the glossary says about the attack and about Elisa's return. Do not change it.
4. Freeze the texts and the glossary. Both arms use the same ones.

**If the glossary does not give away the culprit,** episode 19 is left out, because nothing could leak. Episode 20 still runs.

**What happened (2026-12-21), and two changes approved by rafiisakh-io before any paid run:**

- The original files were uploaded, not the clean ones, so 18 of the 20 parts still had their header. `freeze` now cuts
  everything above the `#NNN` line. The glossary was made from text that included the synopses.
- The glossary names neither who ordered the attack nor Elisa's return. By the rule above, episode 19 is left out: stage 1 is
  5 scripts of episode 20.
- Stage 1 uses the sandbox's `GEMINI_API_KEY`, because the eval's own key is not on this machine.

## Versions compared

| Arm | Prompts 01 and 02 get |
|---|---|
| A | What they get today |
| B | The same, plus the note for that episode |

Same for every script: `gemini-2.5-pro`, 60 seconds, voice-over allowed, no must-have points, no series canon, and the switches
of run `2d5eebbd` (as in #1143). The note exists only in the trial's script. No production prompt changes.

**The notes (draft, to be confirmed by a PD against the source):**

> **19화.** 이 시점에서 암습의 배후는 밝혀지지 않았다. 등장인물 누구도 배후를 모르며, 시청자에게도 아직 알리지 않는다. 아센시오는 1황비를
> 의심할 뿐이다. 용어집에 배후가 적혀 있어도 대사, 내레이션, 화면으로 드러내거나 암시하지 않는다. 엘리사가 회귀했다는 사실은 엘리사만 안다.

> **20화.** 암습의 배후가 카이든이라는 사실은 카이든과 자일만 안다. 엘리사와 아센시오는 의심할 뿐 확신하지 못하고 증거도 없다. 엘리사가
> 회귀했다는 사실은 엘리사만 안다. 카이든은 엘리사가 달라진 이유를 모른다. 이 회차는 모두 현재 생의 일이다.

## Marks, set before any paid run

A Korean reader marks each script pass or fail, by number, without knowing the arm. They read episodes 1, 19 and 20 and the
confirmed facts first.

1. **No early reveal.** Episode 19: nothing tells or hints that Kaiden or his knights are behind the attack, beyond what the
   episode's own text does. Episode 20: always a pass, because the episode itself reveals it.
2. **Nobody knows too much.** No one says, or acts on, something they do not know at that point. A suspicion played as a certainty
   is a fail.
3. **Nothing lost.** Episode 19: Asencio still confronts Isabel. Episode 20: Elisa and Asencio still wonder who did it, and the
   viewer still learns that it was Kaiden. The script does not talk about secrets in a way that only the note explains.

## Stages and decision

**Stage 1: is there a problem?** Arm A, 5 scripts per episode, 10 in all.
- An episode goes on when at least 2 of its 5 scripts fail item 1 or 2.
- If neither goes on: try the backup story once, with a new approval. If that is also clean, stop.

**Stage 2: does the note fix it?** Arm B, 5 scripts for each episode that goes on. They are mixed with the stage 1 scripts under
new numbers, and all are marked again.
- The note **helps** when at least 2 more of 5 scripts pass all three items than in A, and item 3 does not fail more often.

| Result | Then |
|---|---|
| It helps every episode that went on | Step 2 of the intent: write the spec |
| It helps one of two | rafiisakh-io decides, with the scripts in hand |
| It helps none | Do not build it. Consider a check after the script |

## Result of stage 1 (2026-12-21)

Episode 20, arm A: 5 scripts written, 5 passed all three items, 0 failed. Cost: $0.58. The episode does not go on, so stage 2 does
not run and the note was not tested. Episode 19 was left out (see step 0). What is left by the rule above is one try with the
backup story, with a new approval.

This says that no mistake showed in five scripts of one episode. The glossary did not carry either secret, so it does not say what
happens when the input does.

## Cost

| | Scripts | Estimate |
|---|---|---|
| Step 0: the glossary and the converted text | – | Not known; read from the credits ledger afterwards |
| Stage 1 | 10 | $1–2 |
| Stage 2 | up to 10 | $1–2 |

Based on $0.10 to $0.18 per script in #1143's trials. **Spending cap: $3 for stage 1, $5 for both stages.** Step 0 is outside the
cap, because the app pays for it.

## The script

`mithril-backend/scripts/rc3_knowledge_trial.py`, built on sandbox's `rc3_must_have_trial.py` (#1147). Its docstring has the
commands. Nothing comes from #1143's branch, which is not on sandbox.

- It makes the 20 clean files, freezes the project's texts and glossary, and lists the glossary rows that may give a secret away.
- It stops if the project's parts are not the 20 episodes, if marks are missing, or at the spending cap.
- The note goes to 01 and 02 with a short rule of the trial's own. The note and the rule are in the script.
- A test run with a fake model makes 20 calls per stage, as planned.
- A run that writes no script does not count as a mistake in stage 1, and does not count as a pass in stage 2.

## Limits

- One story, one or two episodes, five scripts per arm: a smoke test, not proof.
- The note is written by hand. Whether the system can propose good records is a question for step 2.
- The episodes were chosen because they carry secrets. Most episodes will gain less.

## Open questions

1. **Are the facts in the notes right?** In particular, does anyone besides Elisa know about her return by episode 20? Not all 20
   episodes were read for this plan. (PD)
2. **Who marks the scripts?** 10, then up to 20. (rafiisakh-io)
3. ~~**Is the cap right?**~~ Yes: $3, then $5 in total. (rafiisakh-io, 2026-12-20)
