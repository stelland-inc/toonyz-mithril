# M1 (identity foundation): validation register

M1-10, the free validation of M1: acceptance criteria A1 to A8 (plan
`docs/audit/m1-identity-foundation/M1_SCOPE_AND_SLICE_PLAN_2026-11-25.md`, section 2), proven together, end to end,
offline. The statuses are the ones defined in `activation-register.md`, kept apart. **A status is never inferred from
a passing test.** This register adds no status beyond what the evidence below shows: M1-10 added tests and this file
only, and changed no production code.

Built on `work/m1-10-validation` from integration `c72f3fa4a` (2026-12-05). Evidence packet (git-ignored):
`docs/audit/m1-10-validation-2026-12-05/`.

## The harness

`mithril-backend/tests/test_rc3_step3_m1_validation.py`. Each test builds one world:

- a backend seeded with what an existing app project holds (cards, glossary and the one before it, Background Bible
  documents, room records, sheets, identity records, runs, ledger; another project; a series, its environments and its
  `characterMasters`), with every kind of value Firestore stores;
- the real `Rc3Step3Store` as the server builds it (`rc3_step3_records.get_store`: the server's approver allowlist,
  never `approvers=`);
- the real K-2 routes mounted through `rc3_gate.include_rc3_routers`, called over HTTP (`httpx.AsyncClient` with
  `ASGITransport`, the async form of FastAPI's test client), signed in by the proxy's own headers (`X-Internal-Secret`,
  `X-User-Id`, `X-Mithril-Session-Id`).

Each test runs on two backends: the Store tests' in-memory client, and the local Firestore emulator (a `demo-` project
per test). Stubbed, and reading the same backend: the project, run and glossary readers, and the admin lookup. No
provider is reachable: `get_db` raises, and conftest's X-B1 guard refuses any lookup or connection outside this machine
(gRPC's own C networking is not covered by that guard; the emulator host is checked to be loopback).

**Material: QA-S1 only (P6).** The recorded glossaries M1-4 used for A1 (사방신 `rc3_source_checks`, the 2026-11-20
rows) are blocked material (coordinator decisions C37, C38, C41). The plan's replay orders are therefore run through
the Store on hand-written QA-S1 runs that exercise **the same mechanisms**, not the same shape: held by the same ID;
attached by name and age (a person of several life stages, each stage renamed, attached to the state of its own age);
attached by name for a prop; `NO_MATCH` for a name new to the second run; `AGE_UNKNOWN` for a name with no age; no age
first, then an age; `absent` for a record the second run does not name. The runs are X (`qa_s1_runs.RUN_1`), Y (`RUN_2`:
other IDs for the same people, and 태오), Z (X with no ages, the necklace under another ID), and W1 / W2 (하윤 and 미라 at
two life stages each, every stage renamed in W2; 도겸 only in W1, 태오 only in W2). The recorded-run replays stay proven
at the resolver (`test_rc3_step3_resolver.py:220`, `:234`). S3-008 (A8) reuses the existing builder and golden; it adds
no material.

**When the expected values were written (M1VR-3).** The five X/Y/Z orders' held, attached and questions values were
committed with the harness in `cd9d9cf57`; **there is no separate evidence that they were written before the harness
ran** (their layout follows `test_rc3_step3_resolver.py`'s `REPLAYS`). The two W orders and the `absent` values of all
seven orders were sealed in their own commit, `c10cdd3da`, before any run with them, and passed unchanged on their
first run (packet `run-m1vr2-first.log`). Later expected values follow the same rule: sealed first, run second.

### Where each QA-S1 order differs from the plan's rows (section 6), and why

| QA-S1 order | Held / attached / questions / absent (QA-S1) | Plan row | Plan: held / attached / questions | Difference and why |
|---|---|---|---|---|
| X then Y | 1 / 2 / 1 (태오, `NO_MATCH`) / 도겸 | A then B | 2 / 3 / 0 | QA-S1 renames the necklace (attached by name; A and B kept the phone's ID: held). Y names a person new to it (태오), B named none. Each QA-S1 person has one stage here; the stages are W's |
| Y then X | 1 / 2 / 1 (도겸, `NO_MATCH`) / 태오 | B then A | 2 / 3 / 1 (남자아이의 형, `NO_MATCH`) | The same question mechanism; the prop renamed as above; 태오 is absent because Y names a person X does not |
| X then Z | 3 / 1 / 0 / none | A then 20 Nov | 4 / 1 / 0 | The same mechanisms (same IDs with no age held; the prop under a new ID attached by name). Z names all of X's people |
| Z then X | 3 / 1 / 0 / none | 20 Nov then A | 4 / 1 / 1 (남자아이의 형) | No age first, then an age: held, the same. X names no one Z lacks, so there is no `NO_MATCH` question here (it is covered by Y then X and W) |
| Y then Z | 1 / 1 / 2 (하윤 `AGE_UNKNOWN`, 도겸 `NO_MATCH`) / 태오 | B then 20 Nov | 1 / 1 / 2 (both `AGE_UNKNOWN`) | 하윤 is under another ID in Y, so Z's no-age entry is asked `AGE_UNKNOWN`, as in the plan; the second question is `NO_MATCH` because 도겸 is new to Y |
| W1 then W2 | 2 / 3 (하윤 child, 하윤 teen, 미라 young adult) / 1 (태오, `NO_MATCH`) / 도겸 | A then B (and the multi-stage half of every A/B row) | 2 / 3 / 0 | The multi-stage mechanism of A and B: each renamed stage attached to the state of its own age, each state's card kept (M1VR-2) |
| W2 then W1 | 2 / 3 / 1 (도겸, `NO_MATCH`) / 태오 | B then A | 2 / 3 / 1 | The same, in the other order |

## Criteria

Test IDs are in `tests/test_rc3_step3_m1_validation.py` unless another file is named. "[m, e]": run on the in-memory
backend and on the emulator.

| # | Criterion | Proven by M1-10 (boundary) | Already proven elsewhere (cited, not duplicated) | Result |
|---|---|---|---|---|
| A1 | Replaying the second glossary on the first leaves one set of records, attaches the new IDs in the link, orphans no sheet, asks only where name and age differ | `test_a1_a_second_run_on_the_first_leaves_one_set_of_records_and_orphans_no_sheet` (:483), 7 orders [m, e]: the Store (`submit_links` resolve, `questions`) and the Store's `change` for the sheets. Each report (held, attached with the record's name and the age of the state reached, questions, absent) is the hand-written one. No record document changes, links only grow, each ID has one record, each ID's link entry names the state the report gives, and each held or attached ID reaches the very card drawn for that state in the first run | `test_rc3_step3_resolver.py:220`, `:234` (recorded runs, pure); `test_rc3_step3_link_plan.py:112`; `test_rc3_step3_store_links.py:70`; `test_rc3_step3_store_emulator.py:2232` (X then Y plus the owner's answer) | **PASS at the Store.** **Not met in the real app (M1V-D1)** |
| A1 places (D-2) | Places: key and per-episode link only; the record stays in the Background Bible / M4 | `test_a1_places_get_no_record_from_m1_d2` (:553) [m, e]: no M1 document holds a place ID or name, and every Background Bible document is unchanged. `test_a1_places_have_a_stable_key_and_a_per_episode_link_d2` (:583) [m, e]: **strict xfail** | — | No place record: **PASS**. Place key and link: **Known implementation defect M1V-D2** |
| A2 | A design fact written by a model is refused | `test_a2_a_design_fact_written_by_a_model_is_refused_at_the_store_and_nothing_is_written` (:603) [m, e]: the Store refuses a model, a picture read and a script (`NOT_THEIRS`, 0 attempts, nothing written); a person's design of the same field is taken. `test_a2_over_http_no_writer_is_taken_from_the_request` (:639) [m, e]: over HTTP the writer is always `owner:<uid>`; a body or operation that names a model is ignored or refused | `test_rc3_step3_facts.py:90`; `test_rc3_step3_records.py:285` (pure) | **PASS** (Store, route) |
| A3 | A story fact without a findable quote is stored as a suggestion | `test_a3_the_store_carries_no_text_so_no_story_fact_is_stored_d1` (:681) [m, e]: as built, the Store gives M1-3 no text (D-1), so every quoted fact is refused (`TEXT_UNKNOWN`) and nothing is written. `test_a3_with_the_text_a_fact_without_a_findable_quote_is_stored_as_a_suggestion` (:702) [m, e]: with QA-S1 episode 1 given at the one seam the text binding will use (`rc3_step3_store.planner_inputs`), a quote the text does not hold is stored as `suggested` with its unverified claim; the control, a quote found in its paragraph that says what the fact says (P0002, 하윤's eyes), is stored as `source`; both read back through `read_record`. **Plan section 7's risk stands:** a found quote proves the words are in the text, not that they support the fact; nothing checks that | `test_rc3_step3_facts.py:159` and the `QUOTE_*` tests; `test_rc3_step3_versions.py:1537` (pure) | **PASS** at the Store with the text injected. In the product no story fact is stored at all until the original-text binding exists (D-1; not a defect) |
| A4 | A shared record carrying a "where it applies" paragraph list is refused by the shape check | `test_a4_a_shared_record_with_a_where_it_applies_list_is_refused_at_the_store` (:749) [m, e]: a `create` with the list on the record, on a state or in its look is refused (`CONTENT`, 0 attempts), the shape check names the field, and the control (the same `create` without the list) is written. `test_a4_over_http_an_operation_with_a_where_it_applies_list_is_refused` (:780) [m, e]: over HTTP, a field an operation does not have is refused by M1-3's operation shape (`operation`), a place outside the grammar by the path check (`where`), and a place the grammar allows but the record does not have (`shared.appliesIn`, `states.<key>.paragraphs`) by the shape check itself (409 `content`); nothing written. A `create`, the other way to the shape check, is sent by no route (M1V-D1) | `test_rc3_step3_records.py:244` (pure, every depth) | **PASS** (Store, route) |
| A5 | A series record not confirmed for an episode is treated as not approved for it | `test_a5_a_series_record_not_confirmed_for_an_episode_is_never_read_as_approved_through_the_store` (:818) [m, e]: an approved, unconfirmed series record is out of reach on every Store path (`read_record`, `read_for_package`, `questions`, `change`, `confirm`, resolve: `SERIES_GATE_CLOSED`); a project whose document names the series is refused at the Store and over HTTP (409 `series_gate_closed`); nothing written. `test_a5_a_link_carrying_a_series_confirmation_reads_as_not_approved_in_the_package` (:866) [m, e]: an approved project record counts in the package (K-3) until its link carries a series confirmation; then it is `notApproved: SERIES` and its ID is not approved | `test_rc3_step3_versions.py:1986` (the confirmation rule, pure); `test_rc3_step3_scope.py` | **PASS, fail-closed form only.** The positive half of Q13 condition 2 (a confirmed series record counts) cannot be reached through any read path while the series gate is closed (Q13 condition 4); it is proven pure only |
| A6 | Two records cannot hold the same ID in one episode | `test_a6_one_id_is_never_held_by_two_records_through_the_store_and_the_route` (:905) [m, e]: an ID under two entries is asked (`ID_TWICE`), never written twice; an answer over HTTP naming an ID one record holds is refused because no question about that ID is open (409 `question_gone`: not an ID-uniqueness refusal, but the invariant holds); a link written around the Store that holds an ID twice makes the next resolve and read refuse (`ID_CONFLICT`: the uniqueness check). Slow, emulator only: `test_a6_simultaneous_resolves_of_one_run_make_one_record_per_id` (:953, 2 and 5 at once) and `test_a6_simultaneous_answers_over_http_leave_one_record_per_id` (:972, 6 answers over HTTP) | `test_rc3_step3_link_plan.py:196`, `:207`; `test_rc3_step3_store_emulator.py:2275` (simultaneous answers at the Store) | **PASS** (Store, route, emulator concurrency) |
| A7 | No existing card or background record is modified | `test_a7_a_full_m1_run_changes_no_existing_document` (:1037) [m, e]: a full M1 run (the import plan on copies; two resolves; over HTTP: list, change, approve, answer, read, cast; the questions read). Every document of the seeded app is byte for byte as it was, in kind too (1 and 1.0, a time); nothing is deleted; every new document is one of M1's own (`rc3Characters`, `rc3Items` with their logs and requests, `rc3Links`, `rc3LinkGuard`, `rc3LinkHistory`, `rc3LinkAnswers`, `rc3LinkRequests`, `rc3Step3/scope`) | `test_rc3_step3_import.py:818` (the import's inputs, pure) | **PASS** for what M1 runs today. The import plan is not carried out by anything (M1V-D1), so A7 over an executed import is not shown |
| A8 | With the switch off, nothing changes | `test_a8_with_a_switch_off_every_route_answers_as_before_and_nothing_is_read_or_written` (:1075) [m, e], for M1's switch, the foundation switch and `rc3_enabled`: every route answers 404 over HTTP (the RC3 gate's own, or `step3_records_disabled`); no project, run or glossary is read, and the server's Firestore client is asked for no reference, listing or transaction (every call counted on both backends, M1VR-5); the package refuses `OFF`; the page config says off; every document unchanged. `test_a8_the_s3_008_requests_are_byte_identical_with_m1s_switch_off_and_on` (:1118): S3-008's golden holds with M1's switches off and on. **The "on" half cannot fail today (M1VR-6):** S3-008's builders are pure and read neither M1 switch, so it is a regression check only. M1 data reaches a request or a stored document only through worker handlers (E-03's package beside a direction, the planning reads, the render pins); none runs in M1-10, and with M1 off they are covered through the package gate's `OFF` refusal, not run | `test_rc3_step3_records_routes.py:153`, `:178` (handlers); `test_rc3_step3_regression.py:197` (S3-008 off); `test_rc3_switch_matrix.py`; frontend `Rc3SheetsStep.requests.test.ts` and `golden_frontend.json` (not rerun by M1-10) | **PASS** |

Test counts and commands, per seed and on Python 3.11, are in the packet (`03-build-report.md`).

## Statuses

| Part | Implementation complete | Free validation complete | Known implementation defect | Awaiting user decision | Independently reviewed | Eligible for activation review |
|---|---|---|---|---|---|---|
| M1 (records, links, Store phases 2-5, K-2 routes) | **Partial** (behind `rc3_step3_records_enabled`, off). Missing: (1) a product trigger for the resolve that makes records and links from a glossary; (2) an executor for the M1-5 import plan; (3) the questions listing (`list_records` hard-codes `"questions": []`, `app/api/routes/rc3_step3_records.py:229`); (4) D-2's place key and per-episode link (M1V-D2); (5) the plan's M1-7 "confirm" route: K-2 has list, record, cast, change, approve and answer only (`rc3_step3_records.py:218`, `:232`, `:270`, `:336`, `:404`, `:412`). The Store carries `confirm` (Phase 5), but every confirmation is of a series record, which the series gate refuses (Q13 condition 4), so the route would refuse everything today; it is still a gap against the plan. Items (1) to (3) are being built as the slice "first records" (CD-79) on `work/m1-first-records` | **No.** A1-A8 pass at the Store and route boundaries; A1 in the browser is not met (M1V-D1) and the place key and link are missing (M1V-D2) | **Yes: M1V-D1 (Blocking for M1 acceptance; High for activation), M1V-D2** | No new decision found by M1-10 | M1-10 reviewed: READY WITH CONDITIONS (2026-12-05, `docs/audit/m1-10-validation-2026-12-05/review/01-verdict.md`); M1VR-1 and M1VR-2 addressed in this revision. M1 itself is not acceptable as a milestone (M1V-D1) | **No** |

## Known implementation defects

| ID | Severity | What | Evidence | Consequence |
|---|---|---|---|---|
| **M1V-D1** | **Blocking for M1 acceptance; High for activation** (found by the coordinator on the live local stack, `c72f3fa4a`, switches on, opted-in QA-S1 copy; confirmed by M1-10's reading; regraded after review M1VR-1: the M1 objective, a stable identity and a record for every person and prop, is not met in the product) | **No product path makes records from a normal glossary.** The K-2 routes (`app/api/routes/rc3_step3_records.py`) are only `GET ""`, `GET /record`, `GET /cast`, `POST /change`, `/approve`, `/answer`; none sends the Store a `create` or a link `resolve`. `/answer` sends an `answer`, which resolves the project's glossary again, and a `new` reply creates a record; but on a fresh project with a normal glossary the resolver asks nothing, so nothing is created. Only a glossary that lists one ID under two names raises a question there (review probe P4: `/answer new` then creates one record), and the page is never shown questions: `list_records` hard-codes `"questions": []` (line 229, "Until then none is stored") although Store Phase 3 (A-06) is merged. The M1-5 import planner (`rc3_step3_import`) has no caller in `app/`. Live: the opted-in copy answers 200 with `records: [], questions: []`; the page shows "No character records yet" and offers no way to create one | coordinator's live check; `rc3_step3_records.py:218-229`, `:412-420`; `grep submit_links` in `app/`: only `answer_question` | Everything downstream (the character page, the package, the readiness gate, planning reads) has no data in the real app. **A1 "in the browser" (M1-9) is not met in the real app**: its only evidence is the stubbed component test (`Step3CharacterRecords.test.tsx`). In M1-10 a resolve is made by the test acting as the server, which no route does. Not fixed in M1-10; being built as "first records" (CD-79, `work/m1-first-records`) |
| **M1V-D2** | Medium (an owner decision's condition not built) | **Places get no key and no per-episode link.** D-2 (approved with conditions) gives places stable keys, identity matching and per-episode links in M1, implemented in Store Phase 3 (A-06, D-2 condition 3). The resolver still lists places as `skipped` (docstring `rc3_step3_resolver.py:28`; the check and the skip `:471-472`), so no place ID is in any link | `test_a1_places_have_a_stable_key_and_a_per_episode_link_d2` (:583), `xfail(strict=True, raises=AssertionError)` on both backends | S3-301 / S3-304 cannot connect room records to M1 place keys. When fixed, the strict xfail turns into a failure and is removed. D-2 condition 5 applies (accepted M1-4 code changed: targeted tests, mutation, review) |

## Deferred and accepted findings of M1-10

| ID | Level | Finding | Why deferred |
|---|---|---|---|
| M1V-L1 | Low | The list route lists record keys straight from `projects/{p}/rc3Characters` before the Store's scope check; a project that names a series and has no records of its own answers 200 with an empty list instead of `series_gate_closed`. With records, the Store's read refuses (A5 test). Nothing of the series is read | Fail-closed already; a wording difference only |
| M1V-L2 | Low | A3's positive half is proven only with the text injected at `planner_inputs`; the real binding (U3, A-11 quoted facts) may give the text another way | D-1: the binding is not built |
| M1V-L3 | Low | `record_keys` lists only `rc3Characters`, so props never appear on the character page | By design of M1-9 (persons only); recorded so it is not mistaken for coverage |

## Not covered by M1-10

- **The browser.** M1-8 and M1-9 page behaviour is covered by their own component tests (`sameEntity.test.ts`,
  `Rc3SheetsStep.*.test.tsx`, `Step3CharacterRecords*.test.tsx`), which M1-10 did not rerun. In the real app A1 is not
  met (M1V-D1).
- **Places beyond "no record"**: the key and link (M1V-D2); room records themselves are M4 (S3-301, S3-304).
- **Quoted story facts in the product** (U3, A-11): no text reaches the Store (D-1).
- **Series records in use**: unreachable until design A (P0-6) opens Q13 condition 4's gate; the confirmation rule is
  proven pure only.
- **The import carried out** (M1-7's conditions C1-C10): no executor exists (M1V-D1).
- **Live sandbox behaviour**, the deployed Firestore rules (A-09, r4) and a real Firestore: an emulator is not
  Firestore. Store timing on the backend's machine (decision B) is not measured here.
- **Recorded (blocked) material through the Store**: P6; the recorded runs stay proven at the resolver only.
- **Paid validation**: none needed for A1-A8, none run.

## Switch facts

| Fact | State on 2026-12-05 |
|---|---|
| `rc3_step3_records_enabled` | Off by default and in no quality profile (`test_rc3_step3_records_routes.py:153`); counts only with `rc3_step3_foundation_enabled` (`rc3_step3_access.enabled`) |
| Opt-in (Question C) | `rc3_step3_records_projects_csv`, empty by default; the frozen evidence project never |
| Sandbox Firestore rules | r4 live since 2026-12-05 04:13 WIB (`185063e3…`; includes A-09) |
| Writing records on the Sandbox | **Not allowed until PR #1090 (Store rules 2) is deployed** (CD-76 a) |
| Series gate | `rc3_step3_scope.SERIES_GATE_OPEN = False`, a constant no switch opens (K-9) |

Switching anything on remains a separate act on the owner's (coordinator's) instruction; nothing here authorizes it.
