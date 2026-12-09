"""#1079: the optimizer's templates, candidates and store, guards, train names, reflection input and calls (week 8),
the loop: the front, one generation in stages, the budget and the fixed inputs (week 11, plan steps 8-10), and the
experiment file, the run command's checks, the report and promotion (plan steps 11-13).

Everything here runs on fakes (a fake model and a fake ``run_local``), with no model or sandbox.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from types import SimpleNamespace

import pytest

from app.prompts.rc3_learned_rules import MAX_LINES, render_block
from app.prompts.rc3_opt_conflict import ACTIVE_RC3_OPT_CONFLICT_PROMPT as CONFLICT
from app.prompts.rc3_opt_merge import ACTIVE_RC3_OPT_MERGE_PROMPT as MERGE
from app.prompts.rc3_opt_reflect import ACTIVE_RC3_OPT_REFLECT_PROMPT as REFLECT
from app.prompts.registry import ALL_PROMPT_TEMPLATES
from scripts.rc3_eval.study import Objective, Penalties
from scripts.rc3_optimizer import guards, loop, reflect
from scripts.rc3_optimizer.candidate import (
    Candidate,
    Edit,
    EditError,
    Store,
    apply_edit,
    changed_lines,
    to_template,
    to_templates,
)

GLOSSARY = [
    {"name": "나린", "type": "CHARACTER", "variants": [
        {"id": "C_NARIN_CHILD", "description": "어린 모습"}, {"id": "C_NARIN_PRESENT", "description": "현재"},
    ]},
    {"name": "도윤", "type": "CHARACTER", "variants": [{"id": "C_DOYUN", "description": ""}]},
    {"name": "원룸", "type": "LOCATION", "variants": [{"id": "L_ONEROOM", "description": ""}]},
    {"name": "오르골", "type": "ITEM", "variants": [{"id": "I_MUSICBOX", "description": ""}]},
]

OBJECTIVE = Objective(
    version=1, status="proposal", owner="quality owner", form="guardrails_then_weighted",
    weights={"questions": 0.4, "moments": 0.2, "locked_lines": 0.2, "ending": 0.2}, guardrails=["questions", "ending"],
)

CLEAN = "Keep a character's speech level the same within a scene unless the story changes their relationship."


def _case(case_id: str = "narin_ep01", genre: str = "romance") -> SimpleNamespace:
    return SimpleNamespace(
        case_id=case_id, genre=genre, glossary=GLOSSARY,
        answer_key=SimpleNamespace(questions=[
            SimpleNamespace(id="Q1", q="나린은 왜 오르골을 버리지 못하나?"),
            SimpleNamespace(id="Q2", q="도윤은 누구인가?"),
        ]),
        contract=SimpleNamespace(required_moments=[
            SimpleNamespace(id="M1", description="나린이 원룸에서 C_NARIN_CHILD의 꿈을 꾼다"),
            SimpleNamespace(id="M2", description="도윤이 떠난다"),
        ]),
    )


def _scores(grade: str = "partial", moment_covered: bool = False, ending: bool = False) -> dict:
    return {
        "questions": {
            "score": 0.5,
            "questions": [
                {"id": "Q1", "answer": "나린이 C_NARIN_PRESENT 로서 기억한다", "grade": grade,
                 "reason": "the script never says 오르골 was from 도윤"},
                {"id": "Q2", "answer": "친구", "grade": "correct", "reason": ""},
            ],
            "must_not_violations": [],
        },
        "moments": {"score": 0.5, "items": {"M1": moment_covered, "M2": True}},
        "locked_lines": {"score": 0.0, "items": [
            {"text": "도윤아, 가지 마", "speaker_id": "C_NARIN_PRESENT", "status": "speaker_wrong"},
        ]},
        "ending": {"score": 1.0 if ending else 0.0, "kept": ending},
        "length": {"ratio": 1.0},
        "errors": {"codes": ["DIALOGUE_SPEAKER_COUNT"], "total": 1},
    }


def _run(case_id: str = "narin_ep01", **kw) -> dict:
    return {
        "case_id": case_id, "status": "scored", "scores": _scores(**kw),
        "entity_names": {"C_NARIN_CHILD": "어린 나린", "C_DOYUN": "도윤"},
    }


def _run_async(coro):
    return asyncio.run(coro)


async def _never_conflicts(_line: str) -> dict:
    return {"contradicts": False}


# --- T1-T3: templates ------------------------------------------------------------------------------------------------


def test_the_three_templates_are_registered_at_v1():
    ids = {t.id: t.version for t in ALL_PROMPT_TEMPLATES}
    assert ids["rc3_opt_reflect"] == ids["rc3_opt_merge"] == ids["rc3_opt_conflict"] == "v1"


def test_reflect_states_the_limits_and_the_rule_standard():
    text = REFLECT.render(
        lines=[("R001", CLEAN)], failures=[{"genre": "romance", "objective": 0.5, "answers": []}], log=["x -> +0.010"],
        max_lines=15, max_chars=2000,
    )
    assert "at most 15 lines and 2000 characters" in text
    assert "never a name" in text and "[R001] " + CLEAN in text and "x -> +0.010" in text


def test_merge_and_conflict_render():
    assert "Better on: romance case 1" in MERGE.render(
        lines_a=[("R001", "a")], lines_b=[("O001-1", "b")], wins_a=["romance case 1"], wins_b=[], max_lines=15,
        max_chars=2000,
    )
    assert "EXTRA RULE\nline" in CONFLICT.render(package_text="pkg", line="line")


# --- C1: candidates and the store ------------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path):
    return Store("001", root=tmp_path)


def test_apply_edit_add_reword_remove():
    parent = [("R001", "one"), ("R002", "two")]
    assert apply_edit(parent, Edit("add", text="three"), "O001-1") == [*parent, ("O001-1", "three")]
    assert apply_edit(parent, Edit("reword", "R002", "two, better"), "O001-1") == [("R001", "one"), ("R002", "two, better")]
    assert apply_edit(parent, Edit("remove", "R001"), "O001-1") == [("R002", "two")]
    for bad in (Edit("reword", "R009", "x"), Edit("remove", "R009"), Edit("add"), Edit("reword", "R001", "one"),
                Edit("rewrite", "R001", "x")):
        with pytest.raises(EditError):
            apply_edit(parent, bad, "O001-1")


def test_store_round_trips_and_keeps_the_last_record(store):
    seed = store.seed_from([("R001", "one")])
    assert seed.id == "O001-c0" and seed.status == "seed"
    with pytest.raises(ValueError, match="seeded once"):
        store.seed_from([])
    child = store.child([seed], 1, Edit("add", text="two"), [("R001", "one"), ("O001-1", "two")], "h")
    assert child.id == "O001-c1"
    store.update(child, status="batch", batch={"objective": 0.6})
    loaded = store.load()
    assert [c.id for c in loaded] == ["O001-c0", "O001-c1"]
    assert loaded[1].status == "batch" and loaded[1].batch == {"objective": 0.6}
    assert loaded[1].edit == Edit("add", text="two") and loaded[1].lines == [("R001", "one"), ("O001-1", "two")]
    assert store.next_line_id() == "O001-2"
    assert Candidate.from_dict(json.loads(json.dumps(loaded[1].to_dict()))) == loaded[1]


def test_store_refuses_a_run_id_that_is_not_digits(tmp_path):
    with pytest.raises(ValueError):
        Store("O001", root=tmp_path)


def test_seed_defaults_to_the_deployed_block(store):
    from app.prompts.rc3_learned_rules import LEARNED_RULES

    assert store.seed_from().lines == [tuple(x) for x in LEARNED_RULES]


def test_to_template_renders_the_block_in_order_and_is_never_registered():
    c = Candidate(id="O001-c4", generation=1, parents=["O001-c0"], edit=None,
                  lines=[("O001-2", "Second rule first."), ("R001", "First rule second.")])
    templates = to_templates(c)
    assert templates[False].id == "rc3_adaptation_script_opt_o001_c4"
    assert templates[True].id == "rc3_adaptation_script_canon_opt_o001_c4"
    text = templates[False].render()
    assert render_block(c.lines) in text
    assert text.index("Second rule first.") < text.index("First rule second.")
    registered = {t.id for t in ALL_PROMPT_TEMPLATES}
    assert not any(t.id in registered for t in templates.values())
    assert to_template(c, True).content_hash != to_template(c, False).content_hash


def test_changed_lines_are_new_or_reworded():
    parent = [("R001", "one"), ("R002", "two")]
    child = [("R001", "one"), ("R002", "two!"), ("O001-1", "three")]
    assert changed_lines(child, parent) == [("R002", "two!"), ("O001-1", "three")]


# --- G1-G5: guards ---------------------------------------------------------------------------------------------------


def _check(lines, names=frozenset(), ask=_never_conflicts, parent=()):
    c = Candidate(id="O001-c1", generation=1, parents=["O001-c0"], edit=None, lines=list(lines))
    return _run_async(guards.check(c, list(parent), set(names), ask))


def test_a_clean_candidate_passes():
    assert _check([("R001", CLEAN)], names={"나린", "C_NARIN_CHILD"}).ok


def test_size_rejects_a_16_line_block_and_an_overlong_one():
    result = _check([(f"O001-{i}", f"Rule number {i}.") for i in range(MAX_LINES + 1)])
    assert (result.ok, result.reason) == (False, "size")
    assert _check([("O001-1", "x" * 2001)]).reason == "size"
    assert _check([("O001-1", "a"), ("O001-1", "b")]).reason == "size"


def test_names_reject_a_train_name_a_heldout_name_an_id_and_a_label(tmp_path):
    train = guards.train_names([_case()], [_run()])
    path = guards.write_heldout_names(3, {"서진", "C_SEOJIN"}, tmp_path / "heldout_names.json")
    names = train | guards.load_heldout_names(3, path)
    assert _check([("O001-1", "When 나린 speaks to an elder, keep it polite.")], names).reason == "names"
    assert _check([("O001-1", "Never let 서진 shout.")], names).reason == "names"
    assert _check([("O001-1", "Keep C_SOMEONE_ELSE in the scene.")], names).reason == "names"
    result = _check([("O001-1", "Keep 인물A's promise in the last scene.")], names)
    assert result.reason == "names" and "인물A" in result.detail[0]


def test_a_check_code_in_a_line_is_not_taken_for_an_entity_id():
    assert guards.name_hits([("O001-1", "Avoid DIALOGUE_DELIVERY and LOCKED_LINE_MISSING problems.")], set()) == []
    assert guards.name_hits([("O001-1", "Keep C_DOYUN's line.")], set()) == ["O001-1: C_DOYUN"]


def test_heldout_names_are_refused_when_missing_or_older(tmp_path):
    path = tmp_path / "heldout_names.json"
    with pytest.raises(guards.GuardSetupError, match="not found"):
        guards.load_heldout_names(1, path)
    guards.write_heldout_names(1, {"서진"}, path)
    with pytest.raises(guards.GuardSetupError, match="version 1, the current is 2"):
        guards.load_heldout_names(2, path)
    assert guards.load_heldout_names(1, path) == {"서진"}


@pytest.mark.parametrize("text", [
    "Make sure the script answers the questions a reader might have.",
    "Write so the judge can follow who speaks.",
    "Lines that score well name the cause.",
    "This helps the evaluation.",
    "Match the answer key.",
    "Check each scene as a test would.",
    "대사의 점수를 높이려면 원인을 밝힌다.",
    "질문에 답할 수 있게 쓴다.",
])
def test_eval_words_are_refused(text):
    assert _check([("O001-1", text)]).reason == "eval_words"


def test_eval_words_leave_ordinary_words_alone():
    assert _check([("O001-1", "Keep a witness's testimony word for word, and show who gives it.")]).ok
    assert _check([("O001-1", "Show the change gradually, across the scene.")]).ok


def test_conflict_rejects_a_flagged_line_and_reads_only_changed_lines():
    asked = []

    async def ask(line):
        asked.append(line)
        return {"contradicts": "dialogue" in line, "instruction": "Each scene has at most 4 lines of dialogue."}

    result = _check([("R001", CLEAN), ("O001-1", "Give each scene at least 8 lines of dialogue.")], ask=ask,
                    parent=[("R001", CLEAN)])
    assert (result.ok, result.reason) == (False, "conflict")
    assert "at most 4 lines" in result.detail[0]
    assert asked == ["Give each scene at least 8 lines of dialogue."]


def test_a_conflict_check_that_fails_rejects_the_line():
    async def broken(_line):
        raise RuntimeError("quota")

    assert _check([("O001-1", CLEAN)], ask=broken).reason == "conflict_unchecked"
    assert _check([("O001-1", CLEAN)], ask=lambda _l: _coro({"maybe": True})).reason == "conflict_unchecked"


async def _coro(value):
    return value


def test_size_comes_before_names():
    lines = [(f"O001-{i}", f"나린 rule {i}.") for i in range(MAX_LINES + 1)]
    assert _check(lines, {"나린"}).reason == "size"


def test_fixed_text_is_02_without_a_learned_block():
    text = guards.fixed_text()
    assert "LEARNED RULES" not in text and len(text) > 1000


# --- G2 / step 5: train names ----------------------------------------------------------------------------------------


def test_train_names_include_glossary_ids_and_a_storypack_variant_name():
    names = guards.train_names([_case()], [_run()])
    assert {"나린", "도윤", "원룸", "C_NARIN_CHILD", "C_NARIN_PRESENT", "L_ONEROOM", "I_MUSICBOX"} <= names
    assert "어린 나린" in names  # from the StoryPack, not the glossary's top-level name


# --- C2, S4: reflection input ----------------------------------------------------------------------------------------


def _all_text(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def test_failures_collect_what_the_reflector_reads():
    found = reflect.failures(_case(), [_run(), _run(grade="wrong")], OBJECTIVE)
    assert [a["grade"] for a in found["answers"]] == ["partial", "wrong"]
    assert found["missed_moments"] == ["나린이 원룸에서 C_NARIN_CHILD의 꿈을 꾼다"]
    assert found["locked_lines"] == [{"text": "도윤아, 가지 마", "status": "speaker_wrong"}]
    assert found["ending_lost"] is True and found["codes"] == ["DIALOGUE_SPEAKER_COUNT"]
    assert found["weakest"] == "ending"
    assert 0 < found["objective"] < 1
    assert reflect.failures(_case(), [{"case_id": "narin_ep01", "status": "failed"}], OBJECTIVE) is None


# Objective v1's penalties: the test OBJECTIVE above has none, so a length mix-up there changes nothing.
LENGTH_OBJECTIVE = OBJECTIVE.model_copy(update={"penalties": Penalties(length_band=0.25, length_each=0.5)})


def _perfect_run(ratio: float) -> dict:
    scores = _scores(grade="correct", moment_covered=True, ending=True)
    scores["questions"]["score"] = scores["moments"]["score"] = scores["locked_lines"]["score"] = 1.0
    scores["length"]["ratio"] = ratio
    return {"case_id": "narin_ep01", "status": "scored", "scores": scores}


def test_the_objective_reads_length_as_distance_from_the_target():
    # The objective takes length as |ratio - 1| (stats.metric_value), as every eval tool gives it. Passing the raw
    # ratio scored an on-target script 0.625 and a script a quarter of the target length 1.0.
    on_target, short = _perfect_run(1.0), _perfect_run(0.25)
    values = loop.per_case_values([on_target, short], LENGTH_OBJECTIVE)["narin_ep01"]
    assert values == pytest.approx([1.0, 0.75])
    assert reflect.failures(_case(), [on_target], LENGTH_OBJECTIVE)["objective"] == pytest.approx(1.0)
    assert reflect.failures(_case(), [short], LENGTH_OBJECTIVE)["objective"] == pytest.approx(0.75)


def test_no_name_or_entity_id_survives_and_labels_are_consistent():
    parent = Candidate(id="O001-c0", generation=0, parents=[], edit=None, lines=[("R001", CLEAN)])
    inputs = reflect.reflect_input(parent, [_run()], [_case()], OBJECTIVE, log=[])
    text = _all_text(inputs["failures"])
    for name in guards.train_names([_case()], [_run()]) | {"narin_ep01", "narin"}:
        assert name.casefold() not in text.casefold(), name
    case = inputs["failures"][0]
    # 나린, 어린 나린, C_NARIN_CHILD and C_NARIN_PRESENT are one entity: one label.
    assert case["missed_moments"] == ["인물A이 장소A에서 인물A의 꿈을 꾼다"]
    assert case["answers"][0]["answer"] == "인물A이 인물A 로서 기억한다"
    assert "물건A" in case["answers"][0]["reason"] and "인물B" in case["answers"][0]["reason"]
    assert inputs["max_lines"] == MAX_LINES and inputs["lines"] == [("R001", CLEAN)]


def test_check_codes_and_the_weakest_metric_reach_the_reflector_unchanged():
    codes = ["DIALOGUE_INVENTED", "LOCKED_LINE_MISSING", "REQUIRED_MOMENT_MISSING"]
    run = _run()
    run["scores"]["errors"]["codes"] = codes
    parent = Candidate(id="O001-c0", generation=0, parents=[], edit=None, lines=[])
    case = reflect.reflect_input(parent, [run], [_case()], OBJECTIVE, log=[])["failures"][0]
    assert case["codes"] == codes and case["weakest"] == "ending"
    # An ID inside free text is still replaced, also next to Korean or punctuation.
    names = reflect.Neutraliser({})
    assert names("C_UNKNOWN의 말, (L_SOMEWHERE).") == "인물A의 말, (장소A)."


def test_labels_restart_per_case():
    other = _case("dabi_ep01", "action")
    other.glossary = [{"name": "다비", "type": "CHARACTER", "variants": [{"id": "C_DABI", "description": ""}]}]
    other.contract.required_moments = [SimpleNamespace(id="M1", description="다비가 싸운다")]
    run = {**_run("dabi_ep01"), "entity_names": {}}
    run["scores"]["questions"]["questions"] = []
    run["scores"]["locked_lines"]["items"] = []
    parent = Candidate(id="O001-c0", generation=0, parents=[], edit=None, lines=[])
    inputs = reflect.reflect_input(parent, [_run(), run], [_case(), other], OBJECTIVE, log=[])
    assert inputs["failures"][1]["missed_moments"] == ["인물A가 싸운다"]


def test_the_input_builder_has_no_heldout_input():
    params = set(inspect.signature(reflect.reflect_input).parameters)
    assert params == {"parent", "batch_runs", "cases", "objective", "log"}
    assert not any("held" in p for p in params)
    source = inspect.getsource(reflect)
    assert "heldout_names" not in source and "load_heldout_names" not in source


def test_log_summary_is_newest_first_with_the_change_against_the_parent():
    seed = Candidate(id="O001-c0", generation=0, parents=[], edit=None, lines=[], status="full",
                     full={"objective": 0.50})
    a = Candidate(id="O001-c1", generation=1, parents=["O001-c0"], edit=Edit("add", text="x"), lines=[],
                  hypothesis="fix causes", status="full", full={"objective": 0.55})
    b = Candidate(id="O001-c2", generation=2, parents=["O001-c1"], edit=Edit("remove", "R001"), lines=[],
                  hypothesis="shorter", status="batch", batch={"objective": 0.4, "parent_objective": 0.45})
    rejected = Candidate(id="O001-c3", generation=2, parents=["O001-c1"], edit=Edit("add", text="y"), lines=[],
                         hypothesis="names", status="rejected")
    assert reflect.log_summary([seed, a, b, rejected]) == [
        "remove: shorter -> -0.050 (batch)",
        "add: fix causes -> +0.050 (full)",
    ]


# --- S3, S6: the calls -----------------------------------------------------------------------------------------------


def _fake(*replies):
    calls = []

    async def ask(template, prompt, schema):
        calls.append(template.id)
        reply = replies[min(len(calls), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply

    ask.calls = calls
    return ask


def _inputs(parent):
    return {"lines": list(parent.lines), "failures": [], "log": [], "max_lines": 15, "max_chars": 2000}


def test_a_proposal_becomes_a_child(store):
    seed = store.seed_from([("R001", CLEAN)])
    ask = _fake({"edit": "add", "text": "Show why a character acts before the act.", "hypothesis": "causes missing"})
    child = _run_async(reflect.propose(store, seed, 1, _inputs(seed), ask))
    assert child.status == "proposed" and child.parents == ["O001-c0"] and child.generation == 1
    assert child.lines == [("R001", CLEAN), ("O001-1", "Show why a character acts before the act.")]
    assert child.hypothesis == "causes missing" and ask.calls == ["rc3_opt_reflect"]
    assert store.raw_path(child.id, "reflect").exists()


def test_a_malformed_reply_is_retried_once_then_logged_not_raised(store):
    seed = store.seed_from([("R001", CLEAN)])
    ask = _fake({"edit": "rewrite"}, {"edit": "reword", "line_id": "R404", "text": "x", "hypothesis": "h"})
    failed = _run_async(reflect.propose(store, seed, 1, _inputs(seed), ask))
    assert failed.status == "reflect_failed" and "R404" in failed.note
    assert len(ask.calls) == 2
    assert store.load()[-1].status == "reflect_failed"
    retried = _run_async(reflect.propose(store, seed, 1, _inputs(seed), _fake(
        RuntimeError("timeout"), {"edit": "remove", "line_id": "R001", "hypothesis": "the rule hurts"},
    )))
    assert retried.status == "proposed" and retried.lines == []


def test_a_long_hypothesis_is_malformed(store):
    seed = store.seed_from([])
    reply = {"edit": "add", "text": "x", "hypothesis": "h" * 301}
    assert _run_async(reflect.propose(store, seed, 1, _inputs(seed), _fake(reply))).status == "reflect_failed"


def test_a_merge_keeps_known_ids_and_gives_new_lines_new_ones(store):
    seed = store.seed_from([("R001", "one")])
    a = store.child([seed], 1, Edit("add", text="two"), [("R001", "one"), ("O001-1", "two")], "h")
    b = store.child([seed], 1, Edit("add", text="three"), [("R001", "one"), ("O001-2", "three")], "h")
    ask = _fake({"lines": [{"line_id": "R001", "text": "one"}, {"line_id": "O001-1", "text": "two"},
                           {"line_id": "new", "text": "three, folded in"}]})
    merged = _run_async(reflect.merge(store, a, b, ["romance case 1"], ["action case 2"], 3, ask))
    assert merged.parents == [a.id, b.id] and merged.edit == Edit("merge")
    assert merged.lines == [("R001", "one"), ("O001-1", "two"), ("O001-3", "three, folded in")]
    assert ask.calls == ["rc3_opt_merge"]
    assert _run_async(reflect.merge(store, a, b, [], [], 3, _fake({"lines": []}))).status == "reflect_failed"


def test_conflict_ask_renders_the_conflict_template():
    seen = {}

    async def ask(template, prompt, schema):
        seen["id"], seen["prompt"] = template.id, prompt
        return {"contradicts": False}

    assert _run_async(reflect.conflict_ask(ask, "PACKAGE")("a line")) == {"contradicts": False}
    assert seen["id"] == "rc3_opt_conflict" and "PACKAGE" in seen["prompt"] and "a line" in seen["prompt"]


def test_gemini_ask_needs_the_eval_key(monkeypatch):
    monkeypatch.delenv(reflect.EVAL_KEY_ENV, raising=False)
    with pytest.raises(SystemExit, match=reflect.EVAL_KEY_ENV):
        reflect.gemini_ask("gemini-3.1-pro-preview")


# --- week 11, S5: the front and parents ------------------------------------------------------------------------------

TINY_NOISE = loop.Noise(pooled_variance=1e-6)  # margin at 3 v 3 repeats: about 0.0016


def _full(cid: str, per_case: dict, generation: int = 1) -> Candidate:
    return Candidate(id=cid, generation=generation, parents=[], edit=None, lines=[],
                     full={"per_case": per_case, "complete": True}, status="full")


def test_a_case_won_beyond_noise_puts_a_candidate_on_the_front_and_one_within_noise_does_not():
    noise = loop.Noise(pooled_variance=0.01)  # margin at 3 v 3: 1.96 * sqrt(0.01 * 2/3) = 0.160
    a = _full("O001-c1", {"k1": [0.8, 0.8, 0.8], "k2": [0.5, 0.5, 0.5]})
    b = _full("O001-c2", {"k1": [0.5, 0.5, 0.5], "k2": [0.6, 0.6, 0.6]})  # wins k2 by 0.1 < 0.160
    assert loop.front([a, b], noise) == {"O001-c1": ["k1"]}


def test_the_margin_uses_a_case_s_own_noise_when_it_has_one():
    a = _full("O001-c1", {"k1": [0.8] * 3})
    b = _full("O001-c2", {"k1": [0.7] * 3})
    assert loop.front([a, b], loop.Noise(0.01)) == {"O001-c1": []}  # within pooled noise: the best mean
    assert loop.front([a, b], loop.Noise(0.01, per_case={"k1": 0.001})) == {"O001-c1": ["k1"]}


def test_batch_only_and_unfinished_candidates_are_not_on_the_front():
    a = _full("O001-c1", {"k1": [0.5] * 3})
    batch_only = Candidate(id="O001-c2", generation=1, parents=[], edit=None, lines=[],
                           batch={"per_case": {"k1": [0.9]}}, status="batch")
    unfinished = _full("O001-c3", {"k1": [0.9]})
    unfinished.full["complete"] = False
    assert loop.front([a, batch_only, unfinished], TINY_NOISE) == {"O001-c1": []}
    assert loop.front([], TINY_NOISE) == {}


def test_parents_are_weighted_by_cases_won():
    import random

    picks = loop.pick_parents({"a": ["k1", "k2", "k3"], "b": ["k4"]}, 4000, random.Random(1))
    assert 2700 < picks.count("a") < 3300
    assert loop.pick_parents({}, 3, random.Random(1)) == []
    assert loop.pick_parents({"seed": []}, 2, random.Random(1)) == ["seed", "seed"]


def test_a_merge_pair_won_different_cases():
    import random

    assert loop.merge_pair({"a": ["k1"], "b": ["k1"]}, random.Random(0)) is None
    assert loop.merge_pair({"a": ["k1"], "seed": []}, random.Random(0)) is None
    assert loop.merge_pair({"a": ["k1"], "b": ["k2"]}, random.Random(0)) == ("a", "b")


def test_the_batch_is_seeded_and_balanced_across_genres():
    cases = [_case(f"{g}_{i}", g) for g in ("romance", "thriller", "fantasy") for i in range(4)]
    batch = loop.draw_batch(cases, 6, loop.generation_rng(7, 1))
    assert sorted(c.genre for c in batch) == ["fantasy"] * 2 + ["romance"] * 2 + ["thriller"] * 2
    again = loop.draw_batch(cases, 6, loop.generation_rng(7, 1))
    assert [c.case_id for c in batch] == [c.case_id for c in again]
    assert len(loop.draw_batch(cases, 20, loop.generation_rng(7, 1))) == 12


def test_neutral_case_names_hold_no_case_id():
    names = loop.neutral_case_names([_case("narin_ep02", "romance"), _case("narin_ep01", "romance")])
    assert names == {"narin_ep01": "romance case 1", "narin_ep02": "romance case 2"}


# --- week 11, S6, S7: one generation ---------------------------------------------------------------------------------

GENRES = ("romance", "thriller", "fantasy")
SEED_LINES = [("R001", CLEAN)]


def _value(case, lines) -> float:
    """The fake's objective: a line naming the case's genre helps that genre a lot, any line helps a little."""
    return 0.5 + sum(0.05 for _, text in lines if case.genre in text) + 0.01 * len(lines)


def _scored(value: float) -> dict:
    scores = _scores()
    scores["questions"]["score"] = value
    for key in ("moments", "locked_lines", "ending"):
        scores[key]["score"] = None
    return scores


class FakeRunner:
    def __init__(self, cost: float = 0.01):
        self.cost = cost
        self.calls: list[tuple[str, int, int]] = []  # (candidate, cases, repeats)

    async def __call__(self, cases, candidate, repeats, usd):
        self.calls.append((candidate.id, len(cases), repeats))
        runs = [
            {"case_id": c.case_id, "repeat": r, "status": "scored", "scores": _scored(_value(c, candidate.lines)),
             "cost_usd": self.cost, "calls": 1, "entity_names": {"C_DOYUN": "도윤"}}
            for r in range(1, repeats + 1) for c in cases
        ]
        return {"runs": runs, "not_started": [], "cost_usd": self.cost * len(runs)}


# Of every 10 proposals, one helps romance, one thriller, and the rest a little everywhere: the batch's top two are a
# romance and a thriller line, which then win their genres beyond noise.
DEFAULT_TEXTS = ["Let romance scenes breathe.", "Let thriller scenes breathe."] + [
    f"Keep each scene's turn visible, variant {i}." for i in range(8)
]


def _reflector(texts=None):
    """Proposes ``add`` lines from ``texts`` (default ``DEFAULT_TEXTS``) in turn."""
    count = {"reflect": 0, "merge": 0}

    async def ask(template, prompt, schema):
        if template.id == "rc3_opt_merge":
            count["merge"] += 1
            return {"lines": [{"line_id": "R001", "text": CLEAN},
                              {"line_id": "new", "text": "Pace romance and thriller scenes by their turns."}]}
        i = count["reflect"]
        count["reflect"] += 1
        text = (texts or DEFAULT_TEXTS)[i % len(texts or DEFAULT_TEXTS)]
        return {"edit": "add", "text": text, "hypothesis": f"hypothesis {i}"}

    ask.count = count
    return ask


def _state(tmp_path, runner=None, ask=None, usd=None, inputs_now=None, fixed=None, **kw):
    cases = [_case(f"{g}_{i}", g) for g in GENRES for i in range(4)]
    return loop.State(
        store=Store("001", root=tmp_path), cases=cases, objective=OBJECTIVE, noise=TINY_NOISE,
        runner=runner or FakeRunner(), ask=ask or _reflector(), conflict=_never_conflicts,
        names=guards.train_names(cases), ledger=loop.Ledger(usd=usd), fixed=fixed or {}, inputs_now=inputs_now,
        seed=11, say=lambda _m: None, **kw,
    )


def test_the_seed_is_evaluated_in_full_and_is_the_first_front(tmp_path):
    state = _state(tmp_path)
    seed = _run_async(loop.start(state, SEED_LINES))
    assert state.runner.calls == [(seed.id, 12, 3)]
    loaded = state.store.get(seed.id)
    assert loaded.on_front and loaded.status == "full" and loaded.full["objective"] == pytest.approx(0.51)
    assert len(loop.load_runs(state.store, seed.id, "full")) == 36


def test_a_generation_makes_10_candidates_runs_them_in_stages_and_moves_the_front(tmp_path):
    state = _state(tmp_path)
    _run_async(loop.start(state, SEED_LINES))
    entry = _run_async(loop.generation(1, state))
    calls = state.runner.calls[1:]
    assert len(entry["proposals"]) == 10 and entry["merge"] is None and entry["sampled"] is None
    assert [c for c in calls if c[2] == 1] == [(cid, 10, 1) for cid in entry["batch_runs"]]
    assert len(entry["batch_runs"]) == 10
    assert [c for c in calls if c[2] == 3] == [(cid, 12, 3) for cid in entry["full_runs"]]
    assert len(entry["full_runs"]) == 2
    by_id = {c.id: c for c in state.store.load()}
    assert all(by_id[cid].batch["gain"] > 0 and by_id[cid].batch["parent_objective"] == pytest.approx(0.51)
               for cid in entry["batch_runs"])
    # The two picked add a romance and a thriller line: each wins its genre beyond noise, so the seed leaves the front.
    assert sorted(entry["front"]) == sorted(entry["full_runs"])
    assert not by_id["O001-c0"].on_front
    assert sorted(len(state.store.get(cid).lines) for cid in entry["full_runs"]) == [2, 2]


def test_the_reflector_reads_the_parent_s_failures_on_the_batch_only(tmp_path):
    state = _state(tmp_path)
    _run_async(loop.start(state, SEED_LINES))
    entry = _run_async(loop.generation(1, state))
    raw = json.loads(state.store.raw_path(entry["proposals"][0], "reflect").read_text(encoding="utf-8"))
    assert "도윤" not in raw["prompt"] and "인물" in raw["prompt"]  # the parent's failures, neutralised


def test_every_third_generation_merges_and_samples_a_batch_failure(tmp_path):
    state = _state(tmp_path)
    _run_async(loop.start(state, SEED_LINES))
    first = _run_async(loop.generation(1, state))
    assert len(first["front"]) == 2
    entry = _run_async(loop.generation(3, state))
    assert entry["merge"] == entry["proposals"][0] and len(entry["proposals"]) == 10
    assert state.ask.count == {"reflect": 19, "merge": 1}
    merged = state.store.get(entry["merge"])
    assert merged.parents == sorted(first["front"]) and merged.edit == Edit("merge")
    assert entry["sampled"] in entry["batch_runs"] and entry["sampled"] in entry["full_runs"]
    assert len(entry["full_runs"]) == 2
    sampled = state.store.get(entry["sampled"])
    assert sampled.full["sampled"] is True
    best = max(entry["batch_runs"], key=lambda cid: state.store.get(cid).batch["gain"])
    assert entry["full_runs"][0] == best and entry["sampled"] != best


def test_rejected_and_failed_proposals_are_never_run(tmp_path):
    ask = _reflector(texts=["Answer every question the story raises.", "Let romance scenes breathe."])
    state = _state(tmp_path, ask=ask)
    _run_async(loop.start(state, SEED_LINES))
    entry = _run_async(loop.generation(1, state))
    assert len(entry["rejected"]) == 5 and not set(entry["rejected"]) & set(entry["batch_runs"])
    assert {state.store.get(cid).guard["reason"] for cid in entry["rejected"]} == {"eval_words"}
    assert {state.store.get(cid).status for cid in entry["rejected"]} == {"rejected"}
    assert len(entry["batch_runs"]) == 5


# --- week 11, S9, S10, L2, L3: budget, fixed inputs, stop ------------------------------------------------------------


def test_the_budget_stops_before_a_batch_run_that_would_cross_it(tmp_path):
    # Seed: 36 runs at $0.01. Each batch: 10 runs, about $0.10. $0.36 + 3 batches = $0.66; a fourth would be $0.76.
    state = _state(tmp_path, usd=0.71)
    reason = _run_async(loop.run(state, 5, SEED_LINES))
    assert reason.startswith("budget: batch of ")
    assert len(state.runner.calls) == 4 and state.ledger.spent_usd == pytest.approx(0.66)
    by_status = [c.status for c in state.store.load()]
    assert by_status.count("batch") == 3 and by_status.count("proposed") == 7
    assert state.generations[-1]["batch_runs"] and "front" not in state.generations[-1]


def test_a_run_that_run_local_stops_is_recorded_unfinished_and_stops_the_loop(tmp_path):
    class Stopping(FakeRunner):
        async def __call__(self, cases, candidate, repeats, usd):
            results = await super().__call__(cases, candidate, repeats, usd)
            if repeats == 3 and self.calls[1:]:
                results["not_started"] = [{"case_id": "x", "repeat": 3}]
            return results

    state = _state(tmp_path, runner=Stopping())
    reason = _run_async(loop.run(state, 5, SEED_LINES))
    assert "unstarted" in reason
    unfinished = [c for c in state.store.load() if c.full and not c.full["complete"]]
    assert len(unfinished) == 1 and not unfinished[0].on_front


def test_a_changed_case_digest_stops_the_run_before_the_next_generation(tmp_path):
    fixed = {"cases": {"romance_0": "aaa", "romance_1": "bbb"}, "judge": {"model": "m"}}
    now = json.loads(json.dumps(fixed))
    state = _state(tmp_path, fixed=fixed, inputs_now=lambda: now)
    logged = []
    _run_async(loop.start(state, SEED_LINES))
    now["cases"]["romance_1"] = "ccc"
    reason = _run_async(loop.run(state, 5, after_generation=lambda s: logged.append(s.stop)))
    assert reason == "inputs_changed: cases.romance_1"
    assert state.generations == [] and len(state.runner.calls) == 1 and logged == [reason]


def test_the_run_stops_at_the_generation_cap_and_logs_after_each(tmp_path):
    state = _state(tmp_path)
    logged = []
    assert _run_async(loop.run(state, 2, SEED_LINES, after_generation=lambda s: logged.append(s.stop))) == "generations"
    assert [g["generation"] for g in state.generations] == [1, 2] and logged == [None, None, "generations"]


def test_changed_inputs_name_what_moved():
    a = {"cases": {"k1": "x", "k2": "y"}, "reflector": {"model": "m1"}, "noise": {"version": 1}}
    b = {"cases": {"k1": "x", "k3": "z"}, "reflector": {"model": "m2"}, "noise": {"version": 1}}
    assert loop.changed_inputs(a, b) == ["cases.k2", "cases.k3", "reflector.model"]
    assert loop.changed_inputs(a, a) == []


def test_the_ledger_estimates_from_the_prior_then_from_its_own_mean():
    ledger = loop.Ledger(usd=1.0)
    assert not ledger.would_exceed(1000)  # no mean yet: run_local's own budget stops it
    ledger = loop.Ledger(usd=1.0, run_cost_usd=0.02)
    assert ledger.would_exceed(51) and not ledger.would_exceed(50)
    ledger.add_runs({"runs": [{"cost_usd": 0.1, "calls": 3}] * 5})
    assert ledger.mean_run() == pytest.approx(0.1) and ledger.would_exceed(6) and not ledger.would_exceed(5)
    ledger.spend(0.5)
    assert ledger.would_exceed(0) and ledger.remaining() == 0.0
    assert not loop.Ledger().would_exceed(10**6)


def test_noise_is_refused_when_measured_on_another_objective(tmp_path):
    from scripts.rc3_eval import study

    path = tmp_path / "noise.json"
    path.write_text(json.dumps({"objective": {"version": 1, "digest": "other", "pooled_variance": 0.01}}))
    with pytest.raises(SystemExit, match="not for objective v1"):
        loop.load_noise(OBJECTIVE, path)
    digest = study.objective_digest(OBJECTIVE)
    path.write_text(json.dumps({"objective": {"version": 1, "digest": digest, "pooled_variance": 0.01}}))
    noise = loop.load_noise(OBJECTIVE, path)
    assert noise.pooled_variance == 0.01 and noise.margin("k", 3, 3) == pytest.approx(1.96 * (0.01 * 2 / 3) ** 0.5)


def test_the_local_runner_gives_run_local_the_candidate_s_templates_and_the_dollars_left(monkeypatch):
    from scripts.rc3_eval import local

    seen = {}

    async def fake_run_local(cases, templates, switches, repeats, budget, cache, **kw):
        seen.update(templates=templates, switches=switches, repeats=repeats, usd=budget.usd, cache=cache, **kw)
        return {"runs": []}

    monkeypatch.setattr(local, "run_local", fake_run_local)
    candidate = Candidate(id="O001-c4", generation=1, parents=[], edit=None, lines=[("R001", CLEAN)])
    runner = loop.local_runner({"k1": "setup1", "k2": "setup2"}, model="w", judge_model="j")
    _run_async(runner([_case("k1")], candidate, 3, 1.5))
    assert seen["switches"] == {"k1": "setup1"} and seen["repeats"] == 3 and seen["usd"] == 1.5
    assert seen["model"] == "w" and seen["judge_model"] == "j" and seen["cache"] is True
    assert seen["templates"].script[True].id == "rc3_adaptation_script_canon_opt_o001_c4"
    assert CLEAN in seen["templates"].script[False].render()


def test_a_stop_after_a_full_run_still_updates_the_front(tmp_path):
    # Seed $0.36, 10 batches $1.00, one full $0.36: $1.72; the second full would cross $1.80.
    state = _state(tmp_path, usd=1.80)
    reason = _run_async(loop.run(state, 5, SEED_LINES))
    assert reason.startswith("budget: full of ")
    stored = {c.id for c in state.store.load() if c.on_front}
    assert stored == set(loop.front(state.store.load(), state.noise)) and "O001-c0" not in stored


def test_a_batch_candidate_with_no_score_is_never_the_sampled_failure(tmp_path):
    class Unscored(FakeRunner):
        """Generation 3's batch runs all fail, so none of its candidates has a gain."""

        async def __call__(self, cases, candidate, repeats, usd):
            results = await super().__call__(cases, candidate, repeats, usd)
            if repeats == 1 and candidate.generation == 3:
                for run in results["runs"]:
                    run["status"] = "failed"
            return results

    state = _state(tmp_path, runner=Unscored())
    _run_async(loop.start(state, SEED_LINES))
    _run_async(loop.generation(1, state))
    entry = _run_async(loop.generation(3, state))
    assert len(entry["batch_runs"]) == 10 and entry["sampled"] is None and entry["full_runs"] == []


# --- week 11, L1, L4, S11: the experiment file and the run command (plan step 11) -------------------------------------

from scripts.rc3_optimizer import __main__ as cli  # noqa: E402
from scripts.rc3_optimizer import experiment, promote  # noqa: E402


def _writer(tmp_path, exploratory=False):
    return experiment.Writer("001", {"generations": 2, "seed": 11}, exploratory, directory=tmp_path / "experiments")


def _two_generations(tmp_path, exploratory=False):
    state = _state(tmp_path)
    writer = _writer(tmp_path, exploratory)
    snapshots = []

    def after(s):
        snapshots.append(experiment.load(writer(s)))

    _run_async(loop.run(state, 2, SEED_LINES, after_generation=after))
    return state, writer, snapshots


def test_a_two_generation_run_writes_a_valid_o_file_after_each_generation(tmp_path):
    state, writer, snapshots = _two_generations(tmp_path)
    assert writer.path == tmp_path / "experiments" / "O001.yaml"
    assert [len(s.generations) for s in snapshots] == [1, 2, 2]
    assert [s.status for s in snapshots] == ["running", "running", "stopped"]
    final = experiment.load(writer.path)
    assert final.stop == "generations" and final.seed == "O001-c0" and len(final.candidates) == 21
    assert final.budget["runs"] == len(state.runner.calls) and final.budget["runs"] > 0 or final.budget["spent_usd"] > 0
    by_id = {c["id"]: c for c in final.candidates}
    full = [c for c in final.candidates if c["full"]]
    assert all(c["lines"] and c["hypothesis"] and "per_case" in c["full"] for c in full)
    assert all(isinstance(v, float) for v in full[0]["full"]["per_case"].values())  # means, not raw values
    assert final.winner and final.winner.beyond_noise and final.winner.vs_seed > final.winner.noise_margin
    assert by_id[final.winner.id]["full"]["objective"] == pytest.approx(final.winner.objective)
    assert all("elapsed_s" in g for g in final.generations)


def test_a_run_killed_after_the_first_generation_keeps_its_log(tmp_path):
    class Killed(FakeRunner):
        async def __call__(self, cases, candidate, repeats, usd):
            if candidate.generation == 2:
                raise KeyboardInterrupt
            return await super().__call__(cases, candidate, repeats, usd)

    state = _state(tmp_path, runner=Killed())
    writer = _writer(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        _run_async(loop.run(state, 5, SEED_LINES, after_generation=writer))
    kept = experiment.load(writer.path)
    assert len(kept.generations) == 1 and kept.status == "running"
    state.stop = "interrupted: KeyboardInterrupt"
    assert experiment.load(writer(state, status="interrupted")).status == "interrupted"


def test_the_o_file_withholds_any_text_that_names_a_case(tmp_path):
    named = Candidate(
        id="O001-c3", generation=1, parents=["O001-c0"], edit=Edit("add", text="나린 stays calm."),
        lines=[("R001", CLEAN), ("O001-1", "나린 stays calm.")], hypothesis="도윤 needs more lines",
        guard={"ok": False, "reason": "names", "detail": ["O001-1: 나린"]}, status="rejected",
    )
    record = experiment.candidate_record(named, {"나린", "도윤"})
    assert record["lines"] is None and record["hypothesis"] is None
    assert record["guard"]["detail"] == ["O001-1"] and record["withheld"] == ["lines", "hypothesis"]
    assert "text" not in record["edit"] and "나린" not in json.dumps(record, ensure_ascii=False)


def test_people_s_part_of_the_o_file_survives_a_rewrite(tmp_path):
    state, writer, _ = _two_generations(tmp_path)
    exp = experiment.load(writer.path)
    exp.promotion.candidate = "opt_o001_c5"
    experiment.save(exp, tmp_path / "experiments")
    writer(state)
    assert experiment.load(writer.path).promotion.candidate == "opt_o001_c5"


def test_a_run_refuses_to_start_without_parity_unless_exploratory():
    with pytest.raises(SystemExit, match="--exploratory"):
        cli.check_start(None, exploratory=False)
    with pytest.raises(SystemExit, match="not passed"):
        cli.check_start({"passed": False, "date": "2027-03-01"}, exploratory=False)
    cli.check_start(None, exploratory=True)
    cli.check_start({"passed": True}, exploratory=False)


def test_held_out_cases_are_left_out_and_held_out_names_are_required(tmp_path, monkeypatch):
    from scripts.rc3_eval.split import parse_split

    split = parse_split({"held_out_version": 2, "series": {
        "narin": {"side": "train", "since": "2027-01-01"}, "dabi": {"side": "held_out", "since": "2027-01-01"},
    }})
    cases = [SimpleNamespace(case_id="narin_ep01", series="narin"), SimpleNamespace(case_id="dabi_ep01", series="dabi")]
    assert [c.case_id for c in cli.train_cases(cases, split, say=lambda _m: None)] == ["narin_ep01"]
    with pytest.raises(SystemExit, match="split.yaml"):
        cli.heldout_names(None, exploratory=False)
    assert cli.heldout_names(None, exploratory=True)[0] == set()
    path = tmp_path / "heldout_names.json"
    monkeypatch.setattr(guards, "HELDOUT_NAMES_PATH", path)
    monkeypatch.setattr(guards.load_heldout_names, "__defaults__", (path,))
    with pytest.raises(SystemExit, match="heldout names"):
        cli.heldout_names(split, exploratory=True)
    guards.write_heldout_names(2, ["다비"], path)
    assert cli.heldout_names(split, exploratory=False) == ({"다비"}, {"version": 2, "count": 1})


def test_run_ids_are_never_reused(tmp_path):
    (tmp_path / "exp").mkdir()
    (tmp_path / "exp" / "O002.yaml").write_text("{}")
    (tmp_path / "runs" / "O004").mkdir(parents=True)
    assert experiment.next_run(tmp_path / "exp", tmp_path / "runs") == "005"
    assert experiment.next_run(tmp_path / "none", tmp_path / "none") == "001"
    assert experiment.parse_id("O012") == experiment.parse_id("012") == "012"


def test_the_measured_run_cost_comes_from_the_newest_local_results(tmp_path):
    def write(name, mode, costs):
        (tmp_path / name).mkdir()
        runs = [{"cost_usd": c, "calls": 4} for c in costs] + [{"cost_usd": 0, "calls": 0}]
        (tmp_path / name / "results.json").write_text(json.dumps({"inputs": {"mode": mode}, "runs": runs}))

    assert cli.measured_run_cost(tmp_path / "missing") is None
    write("20270101T000000Z-local", "local", [0.10, 0.20])
    write("20270102T000000Z", "sandbox", [9.0])
    assert cli.measured_run_cost(tmp_path) == pytest.approx(0.15)


def test_storypack_names_from_each_evaluation_join_the_name_guard(tmp_path):
    state = _state(tmp_path)
    state.names = set()
    _run_async(loop.start(state, SEED_LINES))
    assert {"C_DOYUN", "도윤"} <= state.names


# --- week 11, L5: the report (plan step 12) --------------------------------------------------------------------------


def test_the_report_renders_from_the_o_file(tmp_path):
    _, writer, _ = _two_generations(tmp_path)
    exp = experiment.load(writer.path)
    text = promote.report(exp)
    assert f"{exp.winner.id}: objective" in text and "beyond noise on train" in text
    assert "```diff" in text and "  [R001] " + CLEAN in text
    assert any(line.startswith("+ [O001-") for line in text.splitlines())
    assert "### Lineage" in text and "- O001-c0 (generation 0, seed)" in text
    assert "| romance_0 |" in text and "## The front by generation" in text
    assert "| 0.002 |" in text  # the per-case noise margin, from the noise row the O-file records
    assert text.count("\n| 1 |") == 1 and text.count("\n| 2 |") == 1
    assert "## Guard rejections" in text and "## The batch filter" in text
    assert "Cost: $" in text


def test_the_batch_filter_miss_rate_counts_sampled_failures_that_beat_their_parent():
    def c(cid, parents, objective, sampled=False):
        return {"id": cid, "parents": parents, "full": {"objective": objective, "sampled": sampled}}

    exp = SimpleNamespace(candidates=[
        c("a", [], 0.5), c("b", ["a"], 0.6, True), c("d", ["a"], 0.4, True), c("e", ["a"], 0.9),
    ])
    assert promote.filter_misses(exp) == (1, 2)


def test_the_report_says_when_nothing_beat_the_seed(tmp_path):
    state = _state(tmp_path, ask=_reflector(texts=["Keep each scene's turn visible."]))
    state.noise = loop.Noise(pooled_variance=1.0)  # every gain is within noise
    writer = _writer(tmp_path)
    _run_async(loop.run(state, 1, SEED_LINES, after_generation=writer))
    exp = experiment.load(writer.path)
    assert exp.winner is None and exp.best is not None
    assert "None: no candidate beat the seed beyond noise. Best:" in promote.report(exp)
    assert "Nothing to promote" in promote.promote(exp, [], [], [])[0]


# --- week 11, L6, S12: promotion (plan step 13) ----------------------------------------------------------------------


def test_promote_prints_the_checklist_and_writes_draft_rules_that_rules_py_accepts(tmp_path):
    from app.prompts import rc3_candidates
    from scripts.rc3_corrections import rules as rules_mod

    state, writer, _ = _two_generations(tmp_path)
    exp = experiment.load(writer.path)
    rules = [{"id": "R001", "status": "accepted", "rule": CLEAN}]
    text, path = promote.promote(exp, rules, [], [], run_dir=state.store.directory)
    assert path == state.store.directory / "rules.draft.yaml"
    for step in ("1. held-out on sandbox", "2. blind PD check", "3. each line reviewed", "4. shipped", "5. watched"):
        assert f"[ ] {step}" in text
    assert '--reason "O001"' in text and "Decision: none yet" in text

    import yaml

    drafts = yaml.safe_load(path.read_text(encoding="utf-8"))
    winner_lines = {c["id"]: c for c in exp.candidates}[exp.winner.id]["lines"]
    new = [text for lid, text in winner_lines if lid != "R001"]
    assert [d["rule"] for d in drafts] == new and drafts[0]["id"] == "R002"
    for i, d in enumerate(drafts):
        # Unedited, a draft is refused only for its placeholder; once someone signs it, rules.py accepts it.
        assert rules_mod.check_rule(d, f"draft[{i}]") == [
            f"draft[{i}]: decided_by is still a placeholder (<quality owner>); name who decided"
        ]
        assert rules_mod.check_rule({**d, "decided_by": "quality owner"}, f"draft[{i}]") == []
        assert d["source"] == "optimizer" and d["trials"] == ["O001"] and d["line_id"].startswith("O001-")
        assert d["reasoning"].startswith("hypothesis ") and d["evidence"]["report"] == "O001"
    # The seed's batch failures (_scores): one of each kind per run; ties go to the first kind, answers.
    first = drafts[0]
    assert first["category"] == "cause_missing" and first["evidence"]["projects"] > 0
    assert set(first["evidence"]["failures"]) == {"answers", "missed_moments", "locked_speaker_wrong",
                                                  "endings_lost", "codes"}

    entry = promote.candidate_entry(exp)
    parsed = eval("{" + entry + "}", {"Candidate": rc3_candidates.Candidate})  # noqa: S307 - our own text
    (name, candidate), = parsed.items()
    assert name == "opt_" + exp.winner.id.lower().replace("-", "_") and candidate.lines == tuple(map(tuple, winner_lines))


def test_the_checklist_reads_what_people_recorded(tmp_path):
    state, writer, _ = _two_generations(tmp_path)
    exp = experiment.load(writer.path)
    winner_lines = [tuple(x) for x in {c["id"]: c for c in exp.candidates}[exp.winner.id]["lines"]]
    uses = [{"date": "2027-04-02", "kind": "promotion", "points": 2, "reason": "O001 winner"},
            {"kind": "promotion", "reason": "O0012"}]
    steps = dict((s, (done, detail)) for s, done, detail in promote.checklist(exp, uses, [], []))
    assert steps["1. held-out on sandbox"] == (False, "run on 2027-04-02 (2 points); result not recorded in "
                                                      "promotion.held_out")
    exp.promotion.held_out = {"passed": True, "vs_current": 0.02, "beyond_noise": True, "guardrails_ok": True}
    exp.promotion.pd_check = {"pairs": 30, "decisive": 24, "agree": 18}
    rules = [{"id": f"R00{i}", "status": "accepted", "source": "optimizer", "trials": ["O001"], "rule": text}
             for i, (_, text) in enumerate(winner_lines, start=2)]
    exp.promotion.watch = {"month": "2027-05"}
    steps = promote.checklist(exp, uses, rules, winner_lines)
    assert all(done for _, done, _ in steps), steps
    exp.promotion.pd_check = {"pairs": 30, "decisive": 19, "agree": 19}
    assert promote.pd_passed(exp.promotion.pd_check) is False  # too few decisive pairs


def test_an_exploratory_run_is_never_promoted(tmp_path):
    state, writer, _ = _two_generations(tmp_path, exploratory=True)
    text, path = promote.promote(experiment.load(writer.path), [], [], [], run_dir=state.store.directory)
    assert "never promoted" in text and path is None
    assert not (state.store.directory / "rules.draft.yaml").exists()


def test_rules_accept_an_optimizer_source_and_o_trials():
    from scripts.rc3_corrections import rules as rules_mod

    rule = {"id": "R009", "status": "accepted", "category": "other", "rule": "x", "exceptions": "",
            "evidence": {"projects": 1, "pds": 0, "corrections": 0, "report": "O001"}, "decided_by": "owner",
            "decided_at": "2027-04-10", "check": "none", "source": "optimizer", "trials": ["O001"]}
    assert rules_mod.check_rule(rule, "r") == []
    assert rules_mod.check_rule({**rule, "source": "manual", "trials": ["E004", "O001"]}, "r") == []
    assert any("source must be" in p for p in rules_mod.check_rule({**rule, "source": "bot"}, "r"))
    assert any("names its optimizer run" in p for p in rules_mod.check_rule({**rule, "trials": ["E004"]}, "r"))
    assert any("trial IDs" in p for p in rules_mod.check_rule({**rule, "trials": ["X001"]}, "r"))


def test_a_shipped_line_may_be_kept_by_a_signed_optimizer_run(tmp_path):
    from scripts.rc3_eval import trial as trial_mod

    rules = {"R005": {"status": "accepted", "trials": ["O001"]}}
    line = [("R005", "Let romance scenes breathe.")]
    assert trial_mod.shipped_line_problems([], rules, learned=line, review=[], optimizer_kept={"O001"}) == []
    assert trial_mod.shipped_line_problems([], rules, learned=line, review=[], optimizer_kept=set()) == [
        "LEARNED_RULES: R005 has no rule_02 trial with a signed keep"
    ]

    def write(name, **data):
        (tmp_path / f"{name}.yaml").write_text(json.dumps(data))

    write("O001", decision="keep", decided_by="owner", exploratory=False)
    write("O002", decision="keep", decided_by="", exploratory=False)
    write("O003", decision="keep", decided_by="owner", exploratory=True)
    write("O004", decision=None)
    problems, kept = trial_mod.optimizer_keeps(tmp_path)
    assert kept == {"O001"}
    assert problems == ["O002.yaml: decision keep has no decided_by",
                        "O003.yaml: an exploratory run is never promoted (S14), so it can't be kept"]


def test_a_block_with_the_same_text_twice_is_refused_by_size():
    lines = [("R001", CLEAN), ("O001-1", "  " + CLEAN.upper() + " ")]
    assert "two lines share a text" in guards.size_problems(lines)
    assert guards.size_problems([("R001", CLEAN), ("O001-1", "Let romance scenes breathe.")]) == []


def _remove_only(learned_has_removed: bool):
    from datetime import UTC, datetime

    seed = {"id": "O001-c0", "generation": 0, "parents": [], "status": "full", "edit": None,
            "lines": [["R001", CLEAN], ["R002", "Let romance scenes breathe."]], "hypothesis": "", "guard": None,
            "batch": None, "full": {"objective": 0.5}, "on_front": False}
    winner = {**seed, "id": "O001-c1", "generation": 1, "parents": ["O001-c0"],
              "edit": {"kind": "remove", "line_id": "R002"}, "lines": [["R001", CLEAN]], "hypothesis": "drop R002",
              "full": {"objective": 0.6}}
    now = datetime.now(UTC)
    exp = experiment.Experiment(
        id="O001", exploratory=False, status="stopped", started_at=now, updated_at=now, time_s=1.0, settings={},
        inputs={}, budget={}, generations=[], candidates=[seed, winner], seed="O001-c0",
        winner=experiment.Winner(id="O001-c1", objective=0.6, vs_seed=0.1, noise_margin=0.01, beyond_noise=True),
    )
    learned = [("R001", CLEAN)] + ([("R002", "Let romance scenes breathe.")] if learned_has_removed else [])
    return {step: (done, detail) for step, done, detail in promote.checklist(exp, [], [], learned)}


def test_a_winner_that_only_removes_a_line_has_nothing_to_review_and_ships_once_the_line_is_gone():
    before = _remove_only(learned_has_removed=True)
    assert before["3. each line reviewed as a rule"] == (True, "no new or reworded lines: nothing to review")
    done, detail = before["4. shipped through #1077"]
    assert not done and "removed line(s) still shipped: R002" in detail
    assert _remove_only(learned_has_removed=False)["4. shipped through #1077"][0] is True
