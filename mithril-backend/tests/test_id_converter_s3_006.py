"""S3-006 (Step 1, RC3 projects only).

C-42: the "one protagonist" QA check read `isProtagonist`, which no glossary carries, so it failed on every glossary.
For an RC3 project it now reads `role: "main"` on a CHARACTER (1 to 3, the glossary prompt's own limit).

R-13: the glossary was saved before the C_/I_/L_ prefix repair, so the stored glossary could keep an ID the chained
batch, the job's result and the QA report no longer use. For an RC3 project it is now saved after the repair.

Every other project (Pipeline A, or a project whose type cannot be read) runs exactly as before.
"""

import copy
import dataclasses
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.api_core import exceptions as gexc

from app.core import id_converter_qa as qa
from app.core.id_converter_qa import (
    MAIN_ROLE_LIMIT,
    build_id_converter_qa_report,
    evaluate_protagonist_qa,
    evaluate_protagonist_role_qa,
)
from app.prompts import id_converter as prompts
from app.services.firestore import _diff_location_glossary
from app.workers.handlers import id_converter_generation as h
from tests.test_id_converter_character_registry import REPORT, Wiring

# Written out, not read from the constant: a type dropped from it would run the old way unnoticed (review RV-2).
# The two comic types came with #1209.
RC3_TYPES = ["manga-to-video-rc3", "text-to-video-rc3", "webnovel-trailer-rc3", "webtoon-to-video-rc3"]


def test_the_rc3_types_are_exactly_these():
    assert sorted(h.RC3_PROJECT_TYPES) == RC3_TYPES
# Pipeline A's project types (frontend config/projectTypes.ts), a project with no type, and no project at all.
NOT_RC3_PROJECTS = [
    {"projectType": "text-to-video"},
    {"projectType": "text-to-video-nsfw"},
    {"projectType": "webnovel-trailer"},
    {"projectType": "webnovel-trailer-nsfw"},
    {"projectType": "image-to-video"},
    {},
    None,
]


def character(name: str, role: str, *ids: str, **extra) -> dict:
    return {"name": name, "type": "CHARACTER", "role": role,
            "variants": [{"id": i, "description": "d"} for i in ids], **extra}


def place(name: str, *ids: str) -> dict:
    # `_postprocess_glossary_entities` drops `role` from every non-CHARACTER.
    return {"name": name, "type": "LOCATION", "variants": [{"id": i, "description": "d"} for i in ids]}


def prop(name: str, *ids: str) -> dict:
    return {"name": name, "type": "ITEM", "variants": [{"id": i, "description": "d"} for i in ids]}


def glossary_as_returned() -> list[dict]:
    """The glossary as the handler holds it after the model call: `role` on characters, no `isProtagonist`."""
    return [
        character("유라", "main", "C_YURA_PRESENT"),
        character("민호", "supporting", "C_MINHO_PRESENT"),
        place("카페", "L_CAFE"),
    ]


def ids_of(glossary: list[dict]) -> list[str]:
    return [v["id"] for e in glossary for v in e["variants"]]


# --- C-42: the protagonist check ---------------------------------------------------------------------------------


def test_c42_the_old_check_fails_on_a_real_glossary_and_the_rc3_check_reads_the_role():
    glossary = glossary_as_returned()
    old = evaluate_protagonist_qa(glossary)
    assert (old.status, old.metrics["protagonist_count"]) == ("fail", 0)  # C-42, kept for Pipeline A
    new = evaluate_protagonist_role_qa(glossary)
    assert new.status == "pass"
    assert new.metrics == {"protagonist_count": 1, "protagonist_names": ["유라"]}


@pytest.mark.parametrize("mains", range(0, MAIN_ROLE_LIMIT + 3))
def test_c42_passes_with_one_to_three_main_characters(mains):
    glossary = [character(f"M{i}", "main", f"C_M{i}") for i in range(mains)]
    glossary += [character("S", "supporting", "C_S"), character("E", "extra", "C_E")]
    item = evaluate_protagonist_role_qa(glossary)
    assert item.metrics["protagonist_count"] == mains
    assert item.status == ("pass" if 1 <= mains <= MAIN_ROLE_LIMIT else "fail")


def test_c42_counts_characters_only():
    """An older stored glossary can keep `role` on a place or an item (the prompt's placeholder); it never counts."""
    glossary = [
        character("유라", "main", "C_YURA_PRESENT"),
        {**place("카페", "L_CAFE"), "role": "main"},
        {**prop("검", "I_SWORD"), "role": "main"},
    ]
    item = evaluate_protagonist_role_qa(glossary)
    assert item.metrics == {"protagonist_count": 1, "protagonist_names": ["유라"]}


@pytest.mark.parametrize("role", [None, "", "Main", " main", ["main"], 1, "lead"])
def test_c42_a_missing_or_malformed_role_is_not_a_main_character(role):
    glossary = [character("유라", "main", "C_YURA_PRESENT"), character("민호", role, "C_MINHO_PRESENT")]
    assert evaluate_protagonist_role_qa(glossary).metrics["protagonist_count"] == 1
    del glossary[1]["role"]
    assert evaluate_protagonist_role_qa(glossary).metrics["protagonist_count"] == 1


def test_c42_counts_every_main_entry_also_two_with_one_name():
    glossary = [character("유라", "main", f"C_YURA_{n}") for n in range(MAIN_ROLE_LIMIT + 1)]
    item = evaluate_protagonist_role_qa(glossary)
    assert (item.status, item.metrics["protagonist_count"]) == ("fail", MAIN_ROLE_LIMIT + 1)


def test_c42_ignores_is_protagonist_in_rc3_mode():
    glossary = [character("유라", "supporting", "C_YURA_PRESENT", isProtagonist=True)]
    assert evaluate_protagonist_role_qa(glossary).status == "fail"


def test_c42_keeps_the_report_shape():
    glossary = glossary_as_returned()
    old, new = evaluate_protagonist_qa(glossary), evaluate_protagonist_role_qa(glossary)
    assert old.item == new.item == "single_protagonist"
    assert set(old.metrics) == set(new.metrics)


def test_c42_report_unchanged_without_the_flag_and_only_the_protagonist_item_moves_with_it():
    glossary = glossary_as_returned()
    text = 'C_YURA_PRESENT walked in. "Hello," she said.'
    off = build_id_converter_qa_report("j", glossary, source_text=text)
    on = build_id_converter_qa_report("j", glossary, source_text=text, protagonist_from_role=True)
    assert off["items"][1] == dataclasses.asdict(evaluate_protagonist_qa(glossary))
    assert on["items"][1] == dataclasses.asdict(evaluate_protagonist_role_qa(glossary))
    assert [i for n, i in enumerate(off["items"]) if n != 1] == [i for n, i in enumerate(on["items"]) if n != 1]
    assert (off["overall_pass"], on["overall_pass"]) == (False, True)


def test_c42_limit_matches_every_glossary_prompt():
    """If a glossary prompt changes its `main` limit, this check must change with it."""
    sentence = f"Limit to 1–{MAIN_ROLE_LIMIT} characters maximum."
    for prompt in (prompts.GLOSSARY_SYSTEM_PROMPT, prompts.GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT,
                   prompts.GLOSSARY_SOURCE_FACTS_PLACES_SYSTEM_PROMPT):
        assert sentence in prompt
    for source_facts in (False, True):
        role = h._glossary_response_schema(source_facts)["properties"]["entities"]["items"]["properties"]["role"]
        assert "main" in role["enum"]


# --- R-13 and C-42 through the glossary job ----------------------------------------------------------------------


def unrepaired() -> list[dict]:
    """Two IDs the model returned without their prefix, one already right."""
    return [
        character("유라", "main", "YOORA_PRESENT"),
        place("카페", "CAFE"),
        prop("검", "I_SWORD"),
    ]


REPAIRED_IDS = ["C_YOORA_PRESENT", "L_CAFE", "I_SWORD"]
UNREPAIRED_IDS = ["YOORA_PRESENT", "CAFE", "I_SWORD"]


def wire(monkeypatch, project):
    """The registry tests' wiring, with the project read, the stored glossary as it was at the moment of the save
    and the order of repair, save and chain recorded."""
    w = Wiring(monkeypatch, gate=False, series_id=None, resolve=AsyncMock(return_value=({}, REPORT)))
    w.runs.get_project = AsyncMock(return_value=project)
    monkeypatch.setattr(h, "_analyze_glossary_with_gemini",
                        AsyncMock(side_effect=lambda *a, **k: (unrepaired(), MagicMock())))
    w.events, w.stored = [], []

    async def save(**kwargs):
        w.events.append("save")
        w.stored.append(copy.deepcopy(kwargs["glossary"]))

    w.converter.update_glossary = AsyncMock(side_effect=save)
    real_repair = h.repair_tag_prefixes

    def repair(glossary):
        w.events.append("repair")
        return real_repair(glossary)

    monkeypatch.setattr(h, "repair_tag_prefixes", repair)
    w.chained.side_effect = lambda *a, **k: w.events.append("chain")
    return w


def protagonist_item(w) -> dict:
    return next(i for i in w.completed_kwargs()["qa_report"]["items"] if i["item"] == "single_protagonist")


@pytest.mark.asyncio
@pytest.mark.parametrize("project_type", RC3_TYPES)
async def test_r13_an_rc3_project_stores_the_repaired_glossary(monkeypatch, project_type):
    w = wire(monkeypatch, {"projectType": project_type})
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    w.runs.get_project.assert_awaited_once_with("p1")
    assert w.events == ["repair", "save", "chain"]
    assert len(w.stored) == 1
    assert ids_of(w.stored[0]) == REPAIRED_IDS
    assert ids_of(w.chained.call_args.args[1]) == REPAIRED_IDS
    assert ids_of(w.completed_kwargs()["glossary_result"]) == REPAIRED_IDS
    report = w.completed_kwargs()["qa_report"]
    assert [r["new_id"] for r in report["repaired"]] == ["C_YOORA_PRESENT", "L_CAFE"]
    # C-42 through the job: the RC3 check reads the role.
    item = protagonist_item(w)
    assert (item["status"], item["metrics"]["protagonist_count"]) == ("pass", 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("project", NOT_RC3_PROJECTS)
async def test_pipeline_a_and_untyped_projects_run_exactly_as_before(monkeypatch, project):
    w = wire(monkeypatch, project)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    assert w.events == ["save", "repair", "chain"]  # the old order
    assert len(w.stored) == 1
    assert ids_of(w.stored[0]) == UNREPAIRED_IDS  # R-13 stays for Pipeline A, as instructed
    assert ids_of(w.chained.call_args.args[1]) == REPAIRED_IDS
    assert ids_of(w.completed_kwargs()["glossary_result"]) == REPAIRED_IDS
    item = protagonist_item(w)
    assert item == dataclasses.asdict(evaluate_protagonist_qa(w.completed_kwargs()["glossary_result"]))
    assert (item["status"], item["metrics"]["protagonist_count"]) == ("fail", 0)  # C-42 stays for Pipeline A


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["read", "unavailable", "denied", "service"])
async def test_a_project_that_cannot_be_read_stops_the_job_before_the_model(monkeypatch, failure):
    """#1122 D7: the project also says which language to write in, so an unreadable one now stops the job."""
    w = wire(monkeypatch, {"projectType": RC3_TYPES[0]})
    errors = {  # the last two are what a real Firestore raises (review RV-3)
        "read": RuntimeError("firestore down"),
        "unavailable": gexc.ServiceUnavailable("firestore down"),
        "denied": gexc.PermissionDenied("no access"),
    }
    if failure in errors:
        w.runs.get_project = AsyncMock(side_effect=errors[failure])
    else:
        def broken():
            raise RuntimeError("no credentials")

        monkeypatch.setattr("app.services.firestore.get_rc3_run_service", broken)
    handled = AsyncMock(return_value={"job_id": "job1", "status": "failed"})
    monkeypatch.setattr(h, "_handle_glossary_error", handled)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "failed"
    error = handled.await_args.args[1]
    assert error.message == "output_language_unavailable" and error.retryable
    assert w.events == [] and w.stored == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_type", [[RC3_TYPES[0]], {"type": RC3_TYPES[0]}, {RC3_TYPES[0]}, 1,
                                          RC3_TYPES[0].encode()])
async def test_a_project_type_that_is_not_a_string_runs_as_before(monkeypatch, project_type):
    """Review finding F1: a list or a map in `in` raised, so the job failed and retried its model call."""
    w = wire(monkeypatch, {"projectType": project_type})
    handled = AsyncMock(return_value={"job_id": "job1", "status": "failed"})
    monkeypatch.setattr(h, "_handle_glossary_error", handled)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    handled.assert_not_awaited()
    assert w.events == ["save", "repair", "chain"]
    assert ids_of(w.stored[0]) == UNREPAIRED_IDS
    assert protagonist_item(w)["status"] == "fail"


@pytest.mark.asyncio
@pytest.mark.parametrize("place_tags", [False, True])
async def test_rc3_and_pipeline_a_differ_only_in_the_stored_glossary_and_the_protagonist_item(monkeypatch,
                                                                                             place_tags):
    """Both values of the #970 place-tags setting, so the result does not depend on the environment (review F4)."""
    runs = {}
    for name, project in (("rc3", {"projectType": RC3_TYPES[0]}), ("a", {"projectType": "text-to-video"})):
        w = wire(monkeypatch, project)
        monkeypatch.setattr(h.settings, "id_converter_place_tags_enabled", place_tags, raising=False)
        await h.process_glossary_analysis("job1")
        kwargs = w.completed_kwargs()
        report = {**kwargs["qa_report"], "generated_at": None}
        report["items"] = [i for i in report["items"] if i["item"] != "single_protagonist"]
        overall = report.pop("overall_pass")  # follows the protagonist item: the only failing item here
        runs[name] = {
            "overall_pass": overall,
            "stored": ids_of(w.stored[0]),
            "chained": copy.deepcopy(w.chained.call_args.args[1]),
            "result": kwargs["glossary_result"],
            "report": report,
            "other_kwargs": {k: v for k, v in kwargs.items() if k not in ("glossary_result", "qa_report")},
        }
    assert runs["rc3"]["stored"] != runs["a"]["stored"]
    assert (runs["rc3"]["overall_pass"], runs["a"]["overall_pass"]) == (True, False)
    # Pipeline A's other items do not fail ("not_applicable" counts as passing, as in the report's overall_pass).
    assert all(i["status"] in ("pass", "not_applicable") for i in runs["a"]["report"]["items"])
    assert ("location_owner" in [i["item"] for i in runs["a"]["report"]["items"]]) is place_tags
    for key in ("chained", "result", "report", "other_kwargs"):
        assert runs["rc3"][key] == runs["a"][key], key


@pytest.mark.asyncio
@pytest.mark.parametrize("project", [{"projectType": RC3_TYPES[0]}, {"projectType": "text-to-video"}])
async def test_a_failed_save_still_fails_the_job_before_the_batch_is_chained(monkeypatch, project):
    w = wire(monkeypatch, project)
    w.converter.update_glossary = AsyncMock(side_effect=RuntimeError("write failed"))
    handled = AsyncMock(return_value={"job_id": "job1", "status": "failed"})
    monkeypatch.setattr(h, "_handle_glossary_error", handled)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "failed"
    handled.assert_awaited_once()
    w.chained.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("project", [{"projectType": RC3_TYPES[0]}, {"projectType": "text-to-video"}])
async def test_the_save_goes_to_the_jobs_own_project_with_the_same_arguments_whenever_it_runs(monkeypatch, project):
    """Review RV-1: where the save sits moved for RC3 projects, not what it writes to."""
    w = wire(monkeypatch, project)
    w.job.series_id = "series-9"
    await h.process_glossary_analysis("job1")
    w.converter.update_glossary.assert_awaited_once()
    kwargs = dict(w.converter.update_glossary.await_args.kwargs)
    kwargs.pop("glossary")
    assert kwargs == {"project_id": "p1", "current_step": "analysis", "glossary_job_id": "job1", "series_id": "series-9"}


@pytest.mark.asyncio
async def test_a_failed_repair_still_saves_an_rc3_glossary_once(monkeypatch):
    w = wire(monkeypatch, {"projectType": RC3_TYPES[0]})

    def broken(_glossary):
        w.events.append("repair")
        raise ValueError("bad variant")

    monkeypatch.setattr(h, "repair_tag_prefixes", broken)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    assert w.events == ["repair", "save", "chain"]
    assert ids_of(w.stored[0]) == UNREPAIRED_IDS
    assert w.completed_kwargs()["qa_report"]["repaired"] == []


# --- Legacy compatibility -----------------------------------------------------------------------------------------


def test_legacy_an_old_rc3_glossary_with_an_unrepaired_place_keeps_its_location_number():
    """A glossary stored before S3-006 can hold `CAFE`; Step 1 run again stores `L_CAFE`. The existing #771 diff
    reads that as a rename (not a removed and an added place), and its alias keeps the location number."""
    diff, aliases = _diff_location_glossary([place("카페", "CAFE")], [place("카페", "L_CAFE")])
    assert diff == {"added": [], "removed": [], "renamed": [{"from": "CAFE", "to": "L_CAFE"}]}
    assert aliases == {"L_CAFE": "CAFE"}


def test_legacy_the_pipeline_a_check_is_untouched():
    """The old evaluator still reads `isProtagonist` exactly as before (its own tests in test_id_converter_qa.py)."""
    assert qa.evaluate_protagonist_qa([character("A", "main", "C_A", isProtagonist=True)]).status == "pass"
    assert qa.evaluate_protagonist_qa([character("A", "main", "C_A")]).status == "fail"


@pytest.mark.asyncio
@pytest.mark.parametrize("language,english", [("en", True), ("ko", False), (None, False)])
async def test_the_job_asks_for_the_projects_language(monkeypatch, language, english):
    """#1122 R8: one project read picks both the model call's template and the recorded one."""
    wire(monkeypatch, {"projectType": RC3_TYPES[0], **({"outputLanguage": language} if language else {})})
    record = AsyncMock()
    monkeypatch.setattr(h, "record_prompt_call", record)
    result = await h.process_glossary_analysis("job1")
    assert result["status"] == "completed"
    assert h._analyze_glossary_with_gemini.await_args.kwargs["english"] is english
    assert record.await_args_list[0].args[2].id.endswith("_en") is english
