"""#1143: the ``earlier_parts`` block (builder, templates and the script step's payloads). Made-up story text."""

import asyncio
import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_earlier_parts as ep
from app.core import rc3_script_step as step
from app.core import rc3_source_version as sv
from app.core.rc3_switches import ScriptSwitches
from app.prompts import rc3_templates as t
from app.prompts.rc3_earlier_parts import EARLIER_PARTS_RULE

TEXTS = [
    "L_HARBOR에 배가 닿았다.\n미라가 내렸다.",
    "L_CAMP에 불을 피웠다.\n말은 모두 달아났다.",
    "미라는 편지를 읽었다.\n배신자가 있다는 사실이었다.",
    "그것을 어떻게 알았지?\n미라가 물었다.",
]
GLOSSARY = [{"name": "숲 야영지", "type": "LOCATION", "id": "L_CAMP"}]
REVISION = "rev-1"


def pack(label="x", size=0):
    return {
        "entities": [{"entity_id": "C_MIRA", "display_name": "미라", "facts": f"{label} 말을 잃음 (P0002, P0003)." + "가" * size,
                      "source_refs": ["P0002"]}],
        "locations": [{"location_id": "L_CAMP", "facts": "숲속 P0001", "source_refs": ["P0001"]}],
        "events": [{"event_id": "EV0001", "source_refs": ["P0002"], "cause": "습격", "result": "EV0001에서 말이 달아남",
                    "knowledge_state": "미라만 앎"}],
        "unknowns": [],
    }


def run(index, run_id, *, created=1, approved=False, text=None, glossary=GLOSSARY, revision=REVISION, **over):
    doc = {
        "runId": run_id, "status": "ready", "createdAt": created, "storyPack": pack(run_id),
        "views": {"scriptDigest": "d"}, "approval": {"scriptDigest": "d"} if approved else None,
        "source": {
            "partIndex": index, "sourceRevision": revision, "glossaryDigest": sv.glossary_digest(glossary),
            "textDigest": sv.part_digests([TEXTS[index] if text is None else text])[0],
        },
    }
    return {**doc, **over}


def build(mode=ep.MEMORY, index=3, runs=(), **over):
    args = dict(text=TEXTS[index], part_index=index, part_texts=TEXTS, runs=list(runs), glossary=GLOSSARY,
                current_revision=REVISION)
    return ep.build(mode, **{**args, **over})


def by_part(built):
    return {p["part"]: p for p in built.record["parts"]}


# --- when a block is built (R1) ---


@pytest.mark.parametrize("mode", [ep.TEXT, ep.MEMORY])
@pytest.mark.parametrize("over, reason", [
    ({"index": 0}, "first_part"),
    ({"index": 0, "part_index": None}, "first_part"),
    ({"text": "\n".join(TEXTS), "part_index": None}, "not_a_current_part"),
    ({"text": "예전 분할의 글"}, "not_a_current_part"),
    ({"part_index": 9}, "not_a_current_part"),
    ({"part_index": -1}, "not_a_current_part"),
    ({"part_texts": []}, "no_split"),
])
def test_no_block_without_an_earlier_part(mode, over, reason):
    built = build(mode, **over)
    assert built.block is None
    assert built.record == {"mode": mode, "status": "skipped", "reason": reason}


def test_off_is_not_a_form():
    with pytest.raises(ValueError):
        build(ep.OFF)


# --- the two forms ---


def test_text_holds_every_earlier_part_in_story_order():
    built = build(ep.TEXT)
    assert built.block == {"mode": "text", "this_part": 4,
                           "parts": [{"part": i + 1, "text": TEXTS[i]} for i in range(3)]}
    assert [p["part"] for p in built.record["parts"]] == [1, 2, 3]


def test_the_last_place_is_found_two_parts_back():
    built = build()
    assert built.block["last_place"] == {"id": "L_CAMP", "name": "숲 야영지", "from_part": 2}
    assert built.record["place"] == {"id": "L_CAMP", "fromPart": 2}


def test_no_place_named_is_no_place():
    texts = ["가.", "나."]
    built = build(text="나.", part_index=1, part_texts=texts)
    assert built.block["last_place"] is None and "place" not in built.record


def test_ids_that_restart_are_not_carried():
    built = build(runs=[run(i, f"r{i}") for i in range(3)])
    sent = json.dumps(built.block, ensure_ascii=False)
    for token in ("source_refs", "event_id", "P000", "EV0001"):
        assert token not in sent
    third = built.block["parts"][0]
    assert third["part"] == 3 and third["entities"] == [{"id": "C_MIRA", "name": "미라", "facts": "r2 말을 잃음."}]
    assert third["events"][0]["knowledge_state"] == "미라만 앎"


def test_without_runs_the_ending_and_the_place_are_still_sent():
    built = build()
    assert built.block["previous_ending"] == TEXTS[2]
    assert built.block["parts"] == [{"part": n, "basis": "text_only"} for n in (3, 2, 1)]


# --- which run (R4, R5) ---


def test_an_approved_run_wins_over_a_newer_one():
    built = build(runs=[run(2, "new", created=9), run(2, "approved", created=1, approved=True)])
    assert by_part(built)[3] == {"part": 3, "basis": "run", "runId": "approved", "approved": True}


def test_an_approval_of_an_earlier_script_does_not_count():
    edited = run(2, "edited", created=1, approved=True, views={"scriptDigest": "changed"})
    built = build(runs=[edited, run(2, "new", created=9)])
    assert by_part(built)[3] == {"part": 3, "basis": "run", "runId": "new", "approved": False}


@pytest.mark.parametrize("stale", [
    run(2, "split", text="예전 글"),
    run(2, "story", revision="rev-0"),
    run(2, "glossary", glossary=[]),
    run(2, "blocked", status="blocked"),
    run(2, "empty", storyPack=None),
    run(2, "other part", source={**run(2, "x")["source"], "partIndex": 1}),
], ids=lambda r: r["runId"])
def test_a_run_that_does_not_fit_is_not_used(stale):
    assert by_part(build(runs=[stale]))[3] == {"part": 3, "basis": "text_only"}


# --- size and record (R7, R8) ---


@pytest.mark.parametrize("mode", [ep.TEXT, ep.MEMORY])
def test_over_the_limit_the_oldest_parts_go_first(mode, monkeypatch):
    runs = [run(i, f"r{i}", storyPack=pack(size=300)) for i in range(3)]
    texts = [x + "가" * 300 for x in TEXTS]
    runs = [{**r, "source": {**r["source"], "textDigest": sv.part_digests([texts[i]])[0]}} for i, r in enumerate(runs)]
    args = dict(runs=runs, part_texts=texts, text=texts[3])
    whole = build(mode, **args)
    assert whole.record["leftOut"] == []
    monkeypatch.setitem(ep.MAX_CHARS, mode, whole.record["chars"] - 1)
    cut = build(mode, **args)
    assert cut.record["leftOut"] == [1] and 1 not in by_part(cut)
    assert len(json.dumps(cut.block, ensure_ascii=False)) == cut.record["chars"] <= ep.MAX_CHARS[mode]


def test_a_text_that_cannot_fit_is_not_sent(monkeypatch):
    monkeypatch.setitem(ep.MAX_CHARS, ep.TEXT, 10)
    assert build(ep.TEXT).record["reason"] == "too_large"


def test_the_ending_starts_at_a_line_or_a_sentence():
    lines = "\n".join(f"{i}번째 줄이다." for i in range(200))
    assert len(ep.ending(lines)) <= ep.MAX_ENDING_CHARS
    assert ep.ending(lines).split("\n")[0] in lines.split("\n")
    assert ep.ending("이어지는 문장이다. " * 100).startswith("이어지는")
    assert len(ep.ending("가" * 2000)) == ep.MAX_ENDING_CHARS


def test_the_same_inputs_give_the_same_block_and_the_record_has_no_text():
    runs = [run(i, f"r{i}") for i in range(3)]
    one, two = build(runs=runs), build(runs=list(reversed(runs)))
    assert one == two and len(one.record["digest"]) == 64
    for mode in (ep.TEXT, ep.MEMORY):
        stored = json.dumps(build(mode, runs=runs).record, ensure_ascii=False)
        assert "미라" not in stored and "배신자" not in stored


# --- templates (R11, R15) ---


@pytest.mark.parametrize("canon", [False, True])
def test_the_rule_is_added_last_and_only_with_earlier_parts(canon):
    for base, earlier in zip(t.script_step_templates(canon, False), t.script_step_templates(canon, True)):
        assert EARLIER_PARTS_RULE not in base.render()
        assert earlier.render() == base.render() + "\n\n" + EARLIER_PARTS_RULE
        assert (t.CANON_RULE in earlier.render()) is canon


# --- the script step (R9-R11) ---

FIXTURE = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "rc3_replay" / "narin_ep01" / "fixture.json").read_text("utf-8")
)


def payloads(earlier_parts, canon=()):
    story, script = t.script_step_templates(bool(canon), bool(earlier_parts))
    inputs = step.ScriptInputs(
        text=FIXTURE["text"], s3_key=None, brief=copy.deepcopy(FIXTURE["job"]["rc3_brief"]),
        glossary=FIXTURE["glossary_doc"]["glossary"], fidelity_contract=None, fidelity_skipped=None, canon=list(canon),
        previous_state=None, place=None, story_template=story, script_template=script, provider_id="gemini", model="m",
        switches=ScriptSwitches(), earlier_parts=earlier_parts,
    )
    seen = []

    async def ask(template, stage, schema_name, file_name, payload):
        seen.append((template.id, payload))
        return copy.deepcopy(FIXTURE["replies"][stage]["response"])

    async def go():
        prepared = step.prepare(inputs)
        await step.adapt(inputs, prepared, await step.understand(inputs, prepared, ask), ask)

    asyncio.run(go())
    return seen


def test_both_stages_get_the_same_block():
    block = build().block
    off, on = payloads(None), payloads(block)
    assert [i for i, _ in on] == ["rc3_story_understanding_earlier", "rc3_adaptation_script_earlier"]
    for (_, without), (_, with_block) in zip(off, on):
        assert "earlier_parts" not in without
        assert with_block == {**without, "earlier_parts": block}


def test_canon_and_earlier_parts_go_together():
    for _, payload in payloads(build().block, canon=[{"id": "C_MIRA"}]):
        assert payload["series_canon"] and payload["earlier_parts"]
