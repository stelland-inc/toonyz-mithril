# Character master seeding — the ask for a Content PD

**Status:** open request, no owner. Written 2026-09-01 while the reasoning was fresh, because the
work it unblocks will be much harder to justify once the context is gone.

**The ask, in one line:** fill in the character master workbook for **one** series that has already
been through the pipeline, so we can measure whether the AI contradicts canon.

**Time:** half a day. If it is taking longer than that, the scope is wrong — see *When to stop*.

> **Updated 2026-09-01 — one series already has canon, so this ask is now smaller.**
> A check against production (`mithril-backend/scripts/inspect_character_canon.py`) found the
> `this-life` series populated: 20 characters, 15 with fixed attributes, and episode overrides
> under two project keys. #827 is unblocked on data and no longer needs a fresh workbook.
>
> What is still needed from a PD is **one decision, not a day of authoring** — see *An open
> question about `this-life`* at the end of this document. Read that first; the full ask below
> applies only if we later want a second series, or if the answer there is that `this-life`'s
> canon should not be used.

---

## Why this specific half-day

Three pieces of engineering work are blocked, and all three are blocked on the same thing: **there
is no series in the system carrying real character canon.** Not "the code is unfinished" — the code
is fine. There is no data to run it against.

| Blocked | What the data unblocks |
|---|---|
| [#827](https://github.com/stelland-inc/toonyz-mithril/issues/827) | Measuring how often the AI contradicts canon. Today this cannot run at all. |
| [#829](https://github.com/stelland-inc/toonyz-mithril/issues/829) | The A/B that says whether feeding canon into adaptation actually helps. |
| [#831](https://github.com/stelland-inc/toonyz-mithril/issues/831) | Designing the knowledge-state sheet against a real example instead of a guess. |

A PD's time can be spent two ways here, and they are not equal. **Reviewing AI output** unblocks
one of the three. **Populating one series** unblocks all three. This document asks for the second.

### What we are trying to find out

Right now, Stage 05 (Story Adaptation) is given the source text and nothing else. It has never been
told anything about the characters — not their fixed traits, not their relationships, nothing. Every
character detail in an adapted scene is either re-read from the chunk of text in front of it, or
invented.

We do not know whether that is a problem. It might not be: a chapter is internally consistent, and
the model reads it directly. Or it might be producing contradictions across episodes that nobody has
systematically looked for.

**We are not asking you to judge the output.** We are asking for the reference data that lets a
machine check it. Once one series has canon, the check runs on its own, repeatedly, for free.

---

## Step 1 — pick the series

Three requirements, and the third is the one people forget:

1. **You know it well enough to fill in canon without re-reading it.** This is a half-day task, not
   a research project.
2. **It has at least a few episodes**, so cross-episode contradictions are possible at all.
3. **It has already been run through Mithril** — there must be completed Story Adaptation results
   sitting in the system for this series. We score *existing* adapted scenes against your canon.
   A series with perfect canon and no adaptation output gives us nothing to measure.

If no series satisfies all three, say so. That is a real and useful answer, and it changes the plan
rather than delaying it.

---

## Step 2 — fill in the workbook

One Excel file. **Six sheet tabs, all six required** — the importer refuses the file if a tab is
missing, even if the tab is empty. Column headers must match exactly.

### `캐릭터 마스터` — one row per character

| Column | Required |
|---|---|
| 고유ID | ✅ — joins every other sheet, so keep it stable |
| 캐릭터명 | ✅ |
| 별칭 | optional — comma, semicolon or `、` separated |
| 역할 | ✅ |
| 첫 등장 | ✅ |
| 요약 | ✅ |
| 최근 갱신 배치 | optional |
| 레퍼런스 이미지 경로 | optional — **skip it for this purpose** |

### `속성_고정` — the fixed traits. **This is the most important sheet.**

One row per attribute per character. These are the facts that must never be wrong.

| Column | Required |
|---|---|
| 고유ID | ✅ — must match a row in 캐릭터 마스터 |
| 카테고리 | ✅ |
| 속성명 | ✅ |
| 값 | ✅ |
| 근거상태 | ✅ |
| 원문인용 | optional — **worth filling in**, see below |
| 위치 | optional — same |
| 창작보완 / 창작근거 | optional — use when a detail is your invention rather than the source's |
| 등록배치 / 상태 | optional |

**Why 원문인용 and 위치 matter more than they look.** They are what separates "the source says this"
from "we decided this". When the measurement finds a contradiction, the first question will be
whether the canon or the AI is wrong, and a quote settles it in seconds.

### `인물관계` — who is who to whom

| Column | Required |
|---|---|
| 고유ID | ✅ |
| 관계대상 | ✅ — write the character's **name**; the importer matches it back to their 고유ID |
| 관계유형 | ✅ |
| 설명 | ✅ |
| 근거상태 | ✅ |
| 원문인용 / 위치 / 창작보완 / 등록배치 | optional |

⚠️ 관계대상 only resolves to an ID when the name is **unambiguous** across all characters and their
별칭. If two characters share a name or alias, the link is silently left empty. Keep names distinct.

### `속성_화별변동` — what changes in a specific episode

The per-episode deltas: a temporary outfit, an injury, a changed status. Same shape as `속성_고정`
plus 화 and 배치.

| Column | Required |
|---|---|
| 고유ID | ✅ |
| 화 | ✅ — the episode label |
| 배치 | ✅ |
| 카테고리 / 속성명 / 값 / 근거상태 | ✅ |
| 원문인용 / 창작보완 / 창작근거 | optional |

**Fill in at least one episode here.** Without it we can only test fixed traits, and the
episode dimension is half of what we are trying to measure.

### `아이템` and `프롬프트조립` — required tabs, but leave them empty

Both tabs must **exist** or the file is rejected. Neither is used by this measurement.

- `아이템` — currently read by nothing in the product at all
  ([#825](https://github.com/stelland-inc/toonyz-mithril/issues/825)).
- `프롬프트조립` — feeds image generation, not story adaptation.

Headers only, no rows. Do not spend time on them.

---

## How much is enough

Aim for the smallest set that can actually show something:

| | Target | Why |
|---|---|---|
| Characters | **5–8** | Two or three is not measurable — a violation rate over three characters means nothing |
| Fixed attributes | **4–6 per character** | The ones a reader would notice being wrong |
| Relationships | **every pair that matters** | Usually far fewer rows than it sounds |
| Episode deltas | **at least one episode** | Even a handful of rows |

More is not better here. We are calibrating an instrument, not building the production canon. If
this works, the real canon comes later with proper time allocated.

---

## When to stop

Stop and tell us if any of these happen — each one is information, not failure:

- **It is taking more than a day.** The scope is wrong and we should cut it, not push through.
- **You cannot find a series meeting all three criteria in Step 1.**
- **The columns do not fit how you actually think about characters.** That is a finding about the
  schema, and it is worth more than a workbook forced into the wrong shape. Say what is missing.
- **You are inventing facts to fill rows.** Leave them out. Invented canon makes the measurement
  worse than no measurement — we would be scoring the AI against fiction.

---

## What happens next, and what you get back

**Handoff:** send the `.xlsx` file. An engineer runs two commands:

```bash
npm run character-master:xlsx-to-json -- \
  --input "<the workbook>.xlsx" \
  --series-id "<series-id>" \
  --series-name "<series name>" \
  --ip-code "<IP_CODE>" \
  --project-id "<the episode's project id>" \
  --out outputs/character-master.<series>.json

npm run character-master:import -- \
  --input outputs/character-master.<series>.json \
  --series-id "<series-id>"
```

> **Engineering note, not the PD's problem:** `character-master-import.ts` uses the unauthenticated
> Firebase client SDK with no sign-in step, so Firestore rules must permit these writes.
> Permission-denied errors are that, not a bad workbook. This is also a reason to confirm the
> deployed rules before running it — see the Gap 5 Step 0 item.

**What comes back to you, roughly a week later:** a short report saying how often the AI's adapted
scenes contradict your canon, broken down by kind — appearance, relationships, role — with a control
arm that tells us whether the automated check is trustworthy in the first place.

**And what that decides:**

| If the report says | Then |
|---|---|
| Contradictions are frequent | We build canon into the adaptation prompt (~11–19 engineer-days), and you get a QA check that flags them per scene |
| Contradictions are rare | We build almost none of it, and save the time. **This is a good outcome, not a wasted request.** |
| The check cannot tell the difference | We fix the measurement before trusting any number from it |

That third row is why the half-day is worth asking for. The alternative is building a canon system
on the assumption that it is needed — and this codebase has a track record of features that were
built, measured, and correctly thrown away.

---

## An open question about `this-life` — the one thing a PD is needed for today

This is a five-minute decision, and it is worth more than a day of new authoring.

The `this-life` series carries episode overrides under **two different project keys**, and they
are not copies of each other:

| | `episode-001` | `1lVz5mGhCtjeA6vHoeN1` |
|---|---|---|
| Characters | **13** | 7 |
| Override attributes | **55** | 22 |
| Who | the principal cast — 엘리사, 레온, 카이든, 아센시오 … | supporting cast — 델 피리온, 렛시, 로한 … |
| A real project exists for this key | **no** | yes |

Even the two characters in both (`C001` 엘리사, `C002` 레온) have entirely separate attribute
sets — nothing overlaps.

The master records explain the split. Two import runs, a week apart, with different ID schemes:

```
C001-C015           imported 2026-07-02   batch labels 1화-8화
C_델_피리온, C_렛시 …    imported 2026-07-09   no batch labels
```

So `episode-001` looks like the original pass over the main characters across 1화–8화, and the
other a later addition of supporting roles.

**The consequence:** overrides are looked up by project id, and no project exists with the id
`episode-001`. Those 55 attributes — the better half of the canon — can never be loaded by
anything. The data is intact and correct; it is filed under an address the system never asks for.

**What we need answered:**

1. Is `episode-001` still current, or was it superseded? It may have been a first pass that a
   later workflow replaced.
2. If it is current, should it be re-keyed onto a real project so it loads? The two sets are
   disjoint per character, so this is a **merge**, not a move — and where they disagree, only
   someone who knows the source can say which wins.
3. Should the two ID conventions (`C001` vs `C_델_피리온`) be reconciled, or is the split
   deliberate?

**What engineering will not do without that answer:** touch either set. A snapshot of both is
saved at `mithril-backend/outputs/episode-overrides-this-life-2026-09-01.json` and nothing in
Firestore has been modified.

Worth recording how this was nearly got wrong: `episode-001` matches the example project id in
`scripts/character-master-import.ts`'s usage block, so it was first read as leftover test data and
proposed for deletion. Comparing the documents showed it holds more than twice the canon of the
"real" project. **Check the contents before deleting anything that looks like seeding residue.**

## Reference

- Full technical analysis: `docs/prd-commercial-os-gap-analysis.md` §7 Gap 3 (repo owner's copy)
- Tracking: epic [#832](https://github.com/stelland-inc/toonyz-mithril/issues/832),
  children [#827](https://github.com/stelland-inc/toonyz-mithril/issues/827)–[#831](https://github.com/stelland-inc/toonyz-mithril/issues/831)
- Importer source of truth for columns:
  `scripts/character-master-xlsx-to-json.ts` — if this document and that file disagree, the file wins
