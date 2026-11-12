# Spec: RC3 keeps one ID per place across runs

- **Issue:** #1016 (child of #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-11

Sandbox only, RC3 lane only, behind the RC3 kill-switch (`RC3_ENABLED` /
`NEXT_PUBLIC_RC3_ENABLED`). Backend prompt only. The package files in `app/prompts/rc3/` are not
touched. No schema, Firestore field, route, frontend or gate change.

---

## 1. Summary

Mithril appends a second block of its own, a place-ID rule, to the prompt 01 system text, after the
#1010 language block. It tells the model to reuse a glossary place's ID, to fold a part of a
glossary place into that ID with the detail in `facts`, and to give a place the glossary missed an
`L_NEW_` ID. `rc3_story_understanding` goes v2 → v3 and is relocked. Prompts 02/03/05/06 do not
change. A new probe reruns prompt 01 on recorded inputs (paid model calls, no Firestore or S3
writes) to measure before and after.

## 2. Facts (from code and sandbox, 2026-11-11)

1. Prompt 01's system text is `00_common.txt + "\n\n" + 01_story_understanding.txt + "\n\n" +
   language_lines("story")` (`app/prompts/rc3_templates.py:41-47`). The only ID line in the
   package is 01 line 3, "인물·장소·사건의 기존 ID를 재사용하고".
2. The glossary reaches 01 as `source_bundle.glossary`, one entry per variant:
   `{id, type, name, description}` (`app/core/rc3_script.py:38`, `:99`). Place entries have
   `type == "LOCATION"`.
3. Story-pack `locations[]` has only `location_id`, `source_refs` (min 1), `facts`
   (`story.schema.json:102-131`). No name field, so "new" can only live in the ID.
4. Prompt 02 gets `location_ids` from the story pack (`build_editorial_contract`, `rc3_script.py:106`)
   and `check_script` fails a scene whose `location_ref` is not in that list
   (`contracts.py:21`, `UNKNOWN_LOCATION`). So every script place is a story-pack place: a story pack
   with 0 part-of IDs gives a script with 0 part-of IDs.
5. Glossary place IDs are tagged inline in the source text, sparsely: 4 and 3 `L_` tags in ~310
   paragraphs, against 120+ `C_` tags (probe of the two sandbox `source.txt`, intent). The tag can be
   wrong: `7cgUYuQ2…` reads "여기 L_ACCIDENT_ALLEY_PRESENT 앞 골목에" (IdConverter's, #985).
6. The full request of every call is recorded at `calls[].s3Key`
   (`rc3/{project}/{run}/01_story_understanding.json`: `request.system`, `request.user`,
   `rc3_calls.py:97-100`), so 01 can be rerun on the exact recorded input.
7. Recorded cost of one 01 call on the two runs (gemini-2.5-pro): 13.4k–14.0k input tokens,
   20.7k–24.7k total. At list price that is about $0.08–$0.12 per call (estimate).
8. `test_rc3_templates.py:45` pins `rc3_story_understanding` at `"v2"` and `:30` pins the render as
   package + language block. Both change with this spec.
9. Code elsewhere that matches the `L_` prefix (`place_continuity.py`, `character_registry.py`,
   `locationRegistry.ts`) is Pipeline A or the glossary registry; none reads an RC3 story pack.
   `L_NEW_` keeps the `L_` prefix, so it still reads as a place anywhere that checks.

## 3. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | Where the rule lives | New `app/prompts/rc3_place_ids.py` with one constant `RC3_PLACE_ID_RULES` (Korean, header `## 장소 ID 규칙`). `_render_story_understanding` appends it after the language block: `COMMON + "\n\n" + 01 + "\n\n" + language_lines(STORY) + "\n\n" + RC3_PLACE_ID_RULES`. Other stages unchanged. | Same pattern as #1010 D2 (package bytes untouched, our rule last). Separate module so #1010's removal (its D10) and this one are independent. |
| D2 | Rule text | See §4. Five lines: glossary place → its `id`; inline `L_` tag in the source = that place (supporting only); inside or a part of a glossary place → that place's ID, detail in `facts`; one `locations[]` entry per glossary place; a source place the glossary lacks → `L_NEW_<영문_대문자>`, never a place without `source_refs`. | Intent outcome, bullet for bullet. Glossary list first, inline tag second (fact 5: sparse, can be wrong). |
| D3 | What "part of" means | **Inside or a part of** the place: a room, a ward, the ER, an entrance, a floor. **Not** an adjacent separate place: the alley or street in front of a building is its own place, so `L_NEW_` when the glossary lacks it. | The intent lists "the street in front" as part-of *and* expects `UP4g…`'s alley ("신혼집 앞 골목") to be `L_NEW_`; these conflict. The other glossary (`7cgUY…`) already treats the alley as its own place (`L_ACCIDENT_ALLEY_PRESENT`), and it needs its own background sheet. Accepted 2026-11-11; intent line corrected. |
| D4 | `L_NEW_` form | `L_NEW_` + upper-case English words, `[A-Z0-9_]`, e.g. `L_NEW_ALLEY_NEAR_HOME`. No `_PRESENT`-style suffix rule. | A plain prefix check is all #1013 needs. Suffixes are the glossary's convention; asking for one adds a second thing to get wrong. |
| D5 | Version | `rc3_story_understanding` v2 → v3, `_hash_extra` gains `RC3_PLACE_ID_RULES`, then `python -m scripts.prompts lock`. The other four stay v2. | Prompt management. `promptVersion` on each call (fact 6) separates v2 and v3 runs. |
| D6 | Gate | None. v3 applies to every RC3 run once merged. | #1010 D4: sandbox and kill-switch only, baseline taken first, revert is cheap. v3 runs count for the #979 A/B (§8). |
| D7 | Old runs | Load as they are. No migration, no rewrite of old story packs. | Intent: new runs only. |
| D8 | Post-call check | None here. #1013 adds it (intent, decided). | Intent out of scope. |

## 4. Rule text (D2, exact draft)

```
## 장소 ID 규칙
- `source_bundle.glossary`에서 `type`이 `LOCATION`인 항목은 이미 정해진 장소다. 그 장소가 나오면 그 항목의 `id`를 `locations[].location_id`로 그대로 쓴다. 비슷한 새 ID를 만들지 않는다.
- 원문에 `L_`로 시작하는 ID가 적혀 있으면 그 문단의 장소를 가리킨다. 다만 대부분의 문단에는 이 표시가 없으므로 글로서리 목록을 기준으로 판단한다.
- 글로서리 장소의 안쪽이나 일부(방, 병실, 응급실, 입구, 층 등)에서 일어나는 장면은 그 글로서리 장소의 ID를 쓴다. 세부 위치는 새 ID가 아니라 `locations[].facts`에 적는다.
- 글로서리 장소 하나는 `locations[]`에 한 번만 넣는다. 세부 위치가 여러 곳이면 그 항목의 `facts`에 함께 적는다.
- 원문에 나오지만 글로서리에 없는 장소(글로서리 장소 옆의 다른 장소 포함, 예: 건물 앞 골목)는 `L_NEW_`로 시작하는 ID를 쓴다(예: `L_NEW_ALLEY_NEAR_HOME`). `L_NEW_` 뒤는 영어 대문자·숫자·밑줄로 쓴다. 원문에 이름이 나오거나 장면의 배경으로 분명히 드러난 장소만 넣는다. 장소가 나오지 않는 장면은 `locations[]`에 넣지 않으며, '알 수 없는 장소' 같은 임시 장소를 만들지 않는다. 원문 근거(`source_refs`)가 없는 장소는 만들지 않는다.
```

Wording is a draft; the measurement (§6) decides whether it holds.

**v4 (2026-11-11):** the v3 text ended "원문 근거(`source_refs`)가 없는 장소는 만들지 않는다." only. The first
after-run (v3) produced placeholder places (`L_NEW_UNKNOWN_PRESENT_DAY_LOCATION`,
`L_NEW_UNSPECIFIED_PROLOGUE_LOCATION`) citing paragraphs that name no place. The two sentences before
that last one were added: a place counts only if the source names it or clearly shows it as the setting;
a scene with no stated place gets no `locations[]` entry and no "unknown place" placeholder. This is
the one wording retry §6 allows.

## 5. Backend

- **`app/prompts/rc3_place_ids.py`** (new, pure): `RC3_PLACE_ID_RULES: str`.
- **`app/prompts/rc3_templates.py`**: `_render_story_understanding` appends the block (D1);
  `ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT` → `version="v3"`, `_hash_extra` += the block; module
  docstring notes the second block. Then `python -m scripts.prompts lock`.
- **`tests/test_rc3_templates.py`**: story render = package + language block + place block; version
  `v3` for story, `v2` for the rest; the place block is in the story hash and in no other stage's
  render; package checksum test unchanged.
- **`scripts/probe_rc3_place_ids.py`** (new): for each `--project`, reads its RC3 runs (Firestore,
  read-only), downloads each run's recorded `01_story_understanding.json`, and reruns 01
  `--runs` times with the recorded `request.user` and either the recorded `request.system`
  (`--prompt recorded`, the v2 baseline) or the current template (`--prompt current`, v3). Same
  provider path as the handler (`get_llm_provider(...).generate_structured`, gemini schema). Per run
  it classifies every `locations[].location_id` as `glossary` / `new` (`L_NEW_` prefix) / `other`,
  against the project's current glossary `LOCATION` IDs, and prints the IDs with their
  `source_refs`. `--out` writes all replies to a local JSON. No Firestore or S3 writes.
- No change to the handler, `rc3_script.py`, routes, models, credits or config.

## 6. Measurement

Projects `7cgUYuQ2rWZ4i2vJcahj` (run `7645726e`) and `UP4g0O8q5aE1Tos2SPUB` (run `7a61a148`). Paid:
12 prompt-01 calls, about $1–1.50 (fact 7). Needs a go-ahead before each paid step.

1. **Baseline:** probe `--prompt recorded --runs 3` on both projects, before any prompt change.
2. **After:** probe `--prompt current --runs 3` on both, with v3 in place.

Expected per project (from the intent table and D3):

| Place | `7cgUYuQ2…` | `UP4g0O8q…` |
|---|---|---|
| Home | `L_HANGYEOUL_PENTHOUSE_PRESENT` | `L_HANHYEOUL_NEWLYWED_HOME` |
| Accident alley | `L_ACCIDENT_ALLEY_PRESENT` | `L_NEW_*`, `source_refs` among P0211/P0212/P0230/P0268 |
| Hospital | `L_HOSPITAL_PRESENT` | `L_HOSPITAL_PRESENT` |

**Pass (all 6 after-runs):** 0 `other` IDs; hospital is `L_HOSPITAL_PRESENT`; each expected glossary
ID above is used; `UP4g…`'s alley is `L_NEW_*`. Any further `L_NEW_` entry is read by Rafi: a true
glossary miss is fine, a part of a glossary place counts as a fail.
**Fail:** adjust the §4 wording once and rerun step 2. If it still fails, stop and go back to the
intent.

Script-level check comes free: fact 4 means the story pack bounds the script, so no paid 02 rerun.
The next normal RC3 run on sandbox after merge is the end-to-end look.

Order: probe (baseline) → block + v3 + lock + tests → probe (after).

## 7. Risks

- **The model ignores a rule placed last after a long prompt.** #1010's block held in the same
  position; the probe catches it.
- **`L_NEW_` for a place the glossary has under a different name** (e.g. glossary 장례식장, source
  빈소). Counted as a fail in review, not by code; #1013's warning shows it in the UI.
- **Wrong inline tags (fact 5) steer the model.** The rule makes the glossary list the reference and
  the tag supporting. IdConverter tag quality stays #985's.
- **v3 moves other story-pack fields.** The block speaks only of `location_id` and `facts`; the
  probe output is kept (`--out`) so entities and events can be compared by eye.

## 8. Open questions

Answered 2026-11-11 (Rafi):

1. D3 as recommended: "part of" = inside or a part of the place; an adjacent place (the alley in
   front of the home) is its own place. The intent's example line is corrected to match.
2. v3 story runs count for the #979 A/B.

None open.
