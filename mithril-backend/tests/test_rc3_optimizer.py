"""#1079 week 8: the optimizer's templates, candidates and store, guards, train names, reflection input and calls.

The loop (front, generations, staging, budget) is week 11; everything here runs on fakes, with no model or sandbox.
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
from scripts.rc3_eval.study import Objective
from scripts.rc3_optimizer import guards, reflect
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
