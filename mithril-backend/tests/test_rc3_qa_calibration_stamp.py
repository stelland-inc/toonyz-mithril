"""D-03 (M10, S3-408 prep; contract K-7): the visual-QA calibration record says which model and prompt version it
calibrated, and a check acts on it only when that is the model and prompt version it uses now.

No kind acts with an empty, unstamped or mismatched calibration record. Offline and $0: no Firestore, no provider.
"""

from __future__ import annotations

import csv
import logging

import pytest

from app.core import rc3_visual_qa as qa
from app.prompts.rc3_visual_qa import ACTIVE_RC3_VISUAL_QA_PROMPT, ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT
from app.workers.handlers import rc3_visual_qa_check as check
from scripts import rc3_visual_qa_calibrate as script

MODEL = "gemini-3.5-flash-lite"
STAMP = {"model": MODEL, "promptId": ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT.id,
         "promptVersion": ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT.version}
READY = {"n": 60, "kappa": 0.71, "ready": True}


def record(**overrides):
    out = {"kinds": {"crowd": dict(READY), "identity": {"n": 60, "kappa": 0.42, "ready": False}},
           "stamp": dict(STAMP)}
    out.update(overrides)
    return out


def stored_check(model=MODEL, prompt=ACTIVE_RC3_VISUAL_QA_STRUCTURED_PROMPT):
    items = [
        {"id": "q1", "kind": "crowd", "question": "Exactly one person?", "expect": "yes"},
        {"id": "q2", "kind": "identity", "question": "Long black hair?", "expect": "yes"},
        {"id": "q3", "kind": "text", "question": "Any lettering?", "expect": "no"},
    ]
    answers = [{"id": "q1", "answer": "yes", "seen": "one"}, {"id": "q2", "answer": "no", "seen": "short"},
               {"id": "q3", "answer": "unsure", "seen": ""}]
    return {"model": model, "promptId": prompt.id, "promptVersion": prompt.version, "items": items, "answers": answers}


# --- the rows carry what answered them ------------------------------------------------------------------------------


def test_each_calibration_row_names_the_model_and_prompt_version_that_answered_it():
    rows = qa.calibration_rows("keyframe", "SH1", stored_check())
    assert [r["id"] for r in rows] == ["q1", "q2"]  # unsure left out, as before
    for row in rows:
        assert (row["check_model"], row["prompt_id"], row["prompt_version"]) == (
            STAMP["model"], STAMP["promptId"], STAMP["promptVersion"])
    old = stored_check()
    for field in ("model", "promptId", "promptVersion"):
        old.pop(field)
    assert all(r["prompt_id"] == "" and r["check_model"] == "" for r in qa.calibration_rows("clip", "SH1", old))


def _labelled(rows, pd="pass"):
    return [{**r, "pd": pd} for r in rows]


def test_the_stamp_is_the_one_version_every_labelled_row_shares():
    rows = _labelled(qa.calibration_rows("keyframe", "SH1", stored_check()))
    assert qa.calibration_stamp(rows) == (STAMP, None)
    # Unlabelled rows of another version do not count.
    other = qa.calibration_rows("keyframe", "SH2", stored_check(model="gemini-3.8-flash"))
    assert qa.calibration_stamp(rows + other) == (STAMP, None)


@pytest.mark.parametrize("mix", ["model", "prompt"])
def test_labelled_rows_from_two_versions_have_no_stamp(mix):
    first = _labelled(qa.calibration_rows("keyframe", "SH1", stored_check()))
    second_check = (stored_check(model="gemini-3.8-flash") if mix == "model"
                    else stored_check(prompt=ACTIVE_RC3_VISUAL_QA_PROMPT))
    second = _labelled(qa.calibration_rows("keyframe", "SH2", second_check))
    stamp, reason = qa.calibration_stamp(first + second)
    assert stamp is None and "2 model / prompt versions" in reason


def test_rows_that_do_not_say_or_no_labels_have_no_stamp():
    old = stored_check()
    old.pop("promptVersion")
    stamp, reason = qa.calibration_stamp(_labelled(qa.calibration_rows("keyframe", "SH1", old)))
    assert stamp is None and "promptVersion" in reason
    assert qa.calibration_stamp(qa.calibration_rows("keyframe", "SH1", stored_check())) == (None, "no PD-labelled rows")
    assert qa.calibration_stamp([]) == (None, "no PD-labelled rows")
    assert qa.calibration_stamp(_labelled(qa.calibration_rows("keyframe", "SH1", stored_check()), pd=" FAIL "))[0] == STAMP


# --- the gate -------------------------------------------------------------------------------------------------------


def test_a_matching_stamped_record_lets_only_ready_kinds_act():
    assert qa.calibration_mismatch(record(), STAMP) is None
    assert qa.acting_kinds({"crowd", "identity", "text"}, record(), expected=STAMP) == {"crowd"}


@pytest.mark.parametrize(
    ("calibration", "reason"),
    [
        (None, "no calibration record"),
        ({}, "no calibration record"),
        (record(kinds={}), "the calibration record is empty"),
        (record(stamp=None), "does not say which model"),
        (record(stamp="v1"), "does not say which model"),
        (record(stamp={**STAMP, "model": "gemini-3.8-flash"}), "calibrated for model 'gemini-3.8-flash'"),
        (record(stamp={**STAMP, "promptId": ACTIVE_RC3_VISUAL_QA_PROMPT.id}), "calibrated for promptId"),
        (record(stamp={**STAMP, "promptVersion": "v0"}), "calibrated for promptVersion 'v0'"),
        (record(stamp={k: v for k, v in STAMP.items() if k != "promptVersion"}), "calibrated for promptVersion None"),
    ],
)
def test_no_kind_acts_with_an_empty_unstamped_or_mismatched_record(calibration, reason):
    assert reason in qa.calibration_mismatch(calibration, STAMP)
    assert qa.acting_kinds({"crowd", "identity", "text"}, calibration, expected=STAMP) == set()


@pytest.mark.parametrize("field", ["model", "promptId", "promptVersion"])
def test_a_check_that_cannot_say_what_it_uses_trusts_no_record(field):
    expected = {**STAMP, field: ""}
    assert qa.calibration_mismatch(record(), expected) == f"the current check has no {field}"
    assert qa.acting_kinds({"crowd"}, record(), expected=expected) == set()


@pytest.mark.parametrize(
    "score",
    [
        {"n": 60, "kappa": 0.71, "ready": False},
        {"n": 60, "kappa": 0.71, "ready": "yes"},
        {"n": 49, "kappa": 0.71, "ready": True},
        {"n": 60, "kappa": 0.59, "ready": True},
        {"n": 60, "kappa": None, "ready": True},
        {"n": True, "kappa": 0.9, "ready": True},
        {"n": 60, "kappa": True, "ready": True},
        {"n": "60", "kappa": 0.9, "ready": True},
        {"n": 60.0, "kappa": 0.9, "ready": True},
        {"ready": True},
        {},
    ],
)
def test_a_kind_marked_ready_acts_only_when_its_numbers_bear_it_out(score):
    assert qa.kind_ready(score) is False
    assert qa.acting_kinds({"crowd"}, record(kinds={"crowd": score}), expected=STAMP) == set()


def test_the_thresholds_are_the_calibration_rule():
    assert qa.kind_ready({"n": qa.CALIBRATION_MIN_ITEMS, "kappa": qa.KAPPA_READY, "ready": True}) is True
    assert qa.kind_ready({"n": qa.CALIBRATION_MIN_ITEMS, "kappa": 1, "ready": True}) is True
    assert qa.kind_ready(None) is False
    assert (qa.CALIBRATION_MIN_ITEMS, qa.KAPPA_READY) == (50, 0.6)


def test_only_configured_kinds_act():
    calibration = record(kinds={"crowd": dict(READY), "text": dict(READY)})
    assert qa.acting_kinds({"text"}, calibration, expected=STAMP) == {"text"}
    assert qa.acting_kinds(set(), calibration, expected=STAMP) == set()


# --- the worker -----------------------------------------------------------------------------------------------------


class Runs:
    def __init__(self, doc):
        self.doc, self.reads = doc, 0

    async def get_qa_calibration(self):
        self.reads += 1
        return self.doc


@pytest.fixture
def worker(monkeypatch):
    from app.services import firestore

    def use(doc, *, model=MODEL, kinds="crowd,text"):
        runs = Runs(doc)
        monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: runs)
        monkeypatch.setattr(check.settings, "rc3_visual_qa_redraw_kinds", kinds)
        monkeypatch.setattr(check.settings, "rc3_visual_qa_model", model)
        monkeypatch.setattr(check.settings, "rc3_qa_calibration_enabled", True)
        monkeypatch.setattr(check, "_calibration", {"at": None, "doc": None, "reason": None})
        return runs

    return use


def test_the_worker_expects_the_structured_prompt_of_its_model(monkeypatch):
    monkeypatch.setattr(check.settings, "rc3_visual_qa_model", "m-1")
    assert check.calibration_expected() == {"model": "m-1", "promptId": STAMP["promptId"],
                                            "promptVersion": STAMP["promptVersion"]}


@pytest.mark.asyncio
async def test_the_worker_acts_on_a_record_for_its_own_model_and_prompt(worker):
    runs = worker(record())
    assert await check.acting_kinds() == {"crowd"}
    assert check._calibration["reason"] is None and runs.reads == 1


@pytest.mark.asyncio
async def test_the_worker_refuses_and_flags_a_record_for_another_model(worker, caplog):
    runs = worker(record(), model="gemini-3.8-flash")
    with caplog.at_level(logging.WARNING):
        assert await check.acting_kinds() == set()
        assert await check.acting_kinds() == set()
    assert runs.reads == 1  # read once per TTL, as before
    assert "calibrated for model" in check._calibration["reason"]
    flagged = [r for r in caplog.records if "calibration not used" in r.getMessage()]
    assert len(flagged) == 1 and "gemini-3.8-flash" in flagged[0].getMessage()


@pytest.mark.asyncio
@pytest.mark.parametrize("doc", [None, {}, {"kinds": {}}, {"kinds": {"crowd": dict(READY)}}])
async def test_the_worker_acts_on_nothing_with_an_empty_or_unstamped_record(worker, doc):
    worker(doc)
    assert await check.acting_kinds() == set()
    assert check._calibration["reason"]


@pytest.mark.asyncio
async def test_the_first_read_happens_however_young_the_process(worker, monkeypatch):
    """The cache starts unread, so a worker whose monotonic clock is under the TTL still reads the record."""
    runs = worker(record())
    monkeypatch.setattr(check.time, "monotonic", lambda: 1.0)
    assert await check.acting_kinds() == {"crowd"} and runs.reads == 1


@pytest.mark.asyncio
async def test_the_worker_rereads_after_the_ttl(worker, monkeypatch):
    runs = worker(record())
    clock = {"now": 1000.0}
    monkeypatch.setattr(check.time, "monotonic", lambda: clock["now"])
    await check.acting_kinds()
    clock["now"] += check.CALIBRATION_TTL_SEC
    await check.acting_kinds()
    assert runs.reads == 1
    clock["now"] += 0.001
    await check.acting_kinds()
    assert runs.reads == 2


@pytest.mark.asyncio
async def test_without_the_switch_or_kinds_nothing_changes(worker, monkeypatch):
    """With the calibration switch off the configured kinds act as before (unchanged legacy path, reported as a
    residual risk for D-07); with no configured kinds nothing acts and nothing is read."""
    runs = worker(None)
    monkeypatch.setattr(check.settings, "rc3_qa_calibration_enabled", False)
    assert await check.acting_kinds() == {"crowd", "text"}
    monkeypatch.setattr(check.settings, "rc3_qa_calibration_enabled", True)
    monkeypatch.setattr(check.settings, "rc3_visual_qa_redraw_kinds", "")
    assert await check.acting_kinds() == set() and runs.reads == 0


# --- the script -----------------------------------------------------------------------------------------------------


def _csv(tmp_path, rows):
    path = tmp_path / "labels.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=script.COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_the_export_columns_carry_the_stamp():
    assert set(qa.CALIBRATION_STAMP_COLUMNS) <= set(script.COLUMNS)
    rows = script.rows_from([{"shotId": "SH1", "visualQa": stored_check(), "imageUrl": "u"}], [])
    assert rows and all(set(r) <= set(script.COLUMNS) for r in rows)


def test_the_saved_record_is_stamped(tmp_path, monkeypatch, capsys):
    from app.services import firestore

    saved = []

    class Store:
        async def set_qa_calibration(self, doc):
            saved.append(doc)

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Store())
    rows = _labelled(script.rows_from([{"shotId": "SH1", "visualQa": stored_check()}], []))
    assert script.score(str(_csv(tmp_path, rows)), save=True) == 0
    assert saved[0]["stamp"] == STAMP and set(saved[0]["kinds"]) == {"crowd", "identity"}
    assert f"calibrated: {MODEL}" in capsys.readouterr().err
    # What was saved is what the worker accepts for the same model and prompt.
    assert qa.calibration_mismatch(saved[0], STAMP) is None


@pytest.mark.parametrize("bad", ["mixed", "unstamped"])
def test_save_refuses_rows_it_cannot_stamp_and_writes_nothing(tmp_path, monkeypatch, capsys, bad):
    from app.services import firestore

    def no_store():
        raise AssertionError("nothing may be written")

    monkeypatch.setattr(firestore, "get_rc3_run_service", no_store)
    rows = _labelled(script.rows_from([{"shotId": "SH1", "visualQa": stored_check()}], []))
    if bad == "mixed":
        rows += _labelled(script.rows_from([{"shotId": "SH2", "visualQa": stored_check(model="other")}], []))
    else:
        rows = [{**r, "prompt_version": ""} for r in rows]
    assert script.score(str(_csv(tmp_path, rows)), save=True) == script.REFUSED == 2
    err = capsys.readouterr().err
    assert "refused: nothing saved" in err and "not stamped" in err


def test_scoring_without_save_still_reports_and_never_writes(tmp_path, monkeypatch, capsys):
    from app.services import firestore

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: (_ for _ in ()).throw(AssertionError("no write")))
    rows = _labelled(script.rows_from([{"shotId": "SH1", "visualQa": stored_check()}], []))
    rows += _labelled(script.rows_from([{"shotId": "SH2", "visualQa": stored_check(model="other")}], []))
    assert script.score(str(_csv(tmp_path, rows))) == 0
    captured = capsys.readouterr()
    assert "not stamped" in captured.err and "not stamped" not in captured.out


# --- exact messages and rows (mutation follow-up, D-03 step report) -------------------------------------------------


def test_the_reasons_are_exact():
    first = _labelled(qa.calibration_rows("keyframe", "SH1", stored_check()))
    second = _labelled(qa.calibration_rows("keyframe", "SH2", stored_check(model="m2")))
    assert qa.calibration_stamp(first + second)[1] == (
        "the labelled rows were answered by 2 model / prompt versions: "
        f"{sorted({(MODEL, STAMP['promptId'], STAMP['promptVersion']), ('m2', STAMP['promptId'], STAMP['promptVersion'])})}")
    bare = stored_check()
    for field in ("promptId", "promptVersion"):
        bare.pop(field)
    assert qa.calibration_stamp(_labelled(qa.calibration_rows("keyframe", "SH1", bare))) == (
        None, "the labelled rows do not say which promptId, promptVersion answered them (export them again)")
    assert qa.calibration_mismatch(record(stamp={**STAMP, "model": "m2"}), STAMP) == (
        f"calibrated for model 'm2'; the check now uses {MODEL!r}")


def test_an_exported_row_is_exactly_the_answer_and_its_stamp():
    check_doc = stored_check()
    check_doc["answers"] = [{"id": "q1", "answer": "no"}, "not a dict", {"id": "q2", "answer": "yes", "seen": "x"}]
    assert qa.calibration_rows("clip", "SH9", check_doc) == [
        {"media": "clip", "shot_id": "SH9", "id": "q1", "kind": "crowd", "question": "Exactly one person?",
         "expected": "yes", "answer": "no", "seen": "", "model": "fail", "pd": "",
         "check_model": MODEL, "prompt_id": STAMP["promptId"], "prompt_version": STAMP["promptVersion"]},
        {"media": "clip", "shot_id": "SH9", "id": "q2", "kind": "identity", "question": "Long black hair?",
         "expected": "yes", "answer": "yes", "seen": "x", "model": "pass", "pd": "",
         "check_model": MODEL, "prompt_id": STAMP["promptId"], "prompt_version": STAMP["promptVersion"]},
    ]
    unnamed = {"items": [{"kind": "crowd", "expect": "yes"}], "answers": [{"answer": "yes"}]}
    assert qa.calibration_rows("keyframe", "SH1", unnamed)[0]["id"] == ""
    bare = {"items": [{"id": "q1", "answer": "yes"}], "answers": [{"id": "q1", "answer": "yes"}]}
    row = qa.calibration_rows("keyframe", "SH1", bare)[0]
    assert (row["kind"], row["question"], row["expected"], row["model"]) == ("", "", "", "fail")


def test_the_module_cache_starts_unread():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(check))
    value = next(n.value for n in tree.body if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "_calibration")
    assert ast.literal_eval(value) == {"at": None, "doc": None, "reason": None}


@pytest.mark.asyncio
async def test_a_matching_record_logs_nothing(worker, caplog):
    worker(record())
    with caplog.at_level(logging.WARNING):
        assert await check.acting_kinds() == {"crowd"}
    assert not [r for r in caplog.records if "calibration" in r.getMessage()]


@pytest.mark.asyncio
async def test_an_unreadable_record_acts_on_nothing_and_keeps_no_earlier_one(worker, monkeypatch, caplog):
    from app.services import firestore

    worker(record())
    clock = {"now": 1000.0}
    monkeypatch.setattr(check.time, "monotonic", lambda: clock["now"])
    assert await check.acting_kinds() == {"crowd"}

    class Down:
        async def get_qa_calibration(self):
            raise RuntimeError("firestore down")

    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: Down())
    clock["now"] += check.CALIBRATION_TTL_SEC + 1
    with caplog.at_level(logging.WARNING):
        assert await check.acting_kinds() == set()
    assert check._calibration["doc"] is None and check._calibration["reason"] == "no calibration record"
    failed = [r for r in caplog.records if "could not read the calibration" in r.getMessage()]
    assert len(failed) == 1 and failed[0].exc_info and failed[0].exc_info[0] is RuntimeError
