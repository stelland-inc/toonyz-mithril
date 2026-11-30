"""E-02 (roadmap SC-1, decision D9, the 03 part): Direction receives the source paragraphs its scenes cite.

With ``rc4_direction_source_paragraphs_enabled`` on, the built 03 request for every recorded scene holds exactly the
paragraphs that scene cites, in story order, each with its ID, and nothing else of the story; a scene that cites
nothing is unchanged; the texts stay within the size budget, and the truncation rules hold. QA-S1 (and a long synthetic
variant of it) and the RC3 package fixture only (P6); no provider, Firestore or S3 call. The switch-off identity is
``test_rc4_direction_source_off.py``.
"""

from __future__ import annotations

import copy
import json
import logging
import random

import pytest

from app.config import Settings
from app.core import rc3_direction, rc3_script
from app.core import rc3_direction_source as source
from app.prompts.rc3_direction_source import RC3_DIRECTION_SOURCE_RULES, SOURCE_VERSION, with_source
from app.prompts.rc3_templates import (
    ACTIVE_RC3_DIRECTION_PROMPT,
    DIRECTION_SOURCE_TEMPLATES,
    direction_template,
)
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_direction_source_cases as cases

FIVE_ORDER = ("brief", "script", "story_view", "StoryPack", "preset_candidates")


def _paragraphs(name: str) -> list[dict[str, str]]:
    run = cases.RUNS[name]()
    return rc3_script.split_paragraphs(cases.TEXTS[run["source"]["s3Key"]], rc3_script.paragraph_split_mode(run))


def _known_cited(script: dict, paragraphs: list[dict[str, str]]) -> dict[str, list[str]]:
    """Each scene's cited IDs that the source has, in story order: what the request must hold for it."""
    order = [p["id"] for p in paragraphs]
    return {scene: sorted((r for r in refs if r in order), key=order.index)
            for scene, refs in source.scene_citations(script).items()}


# --------------------------------------------------------------------------- the switch


def test_the_switch_is_off_by_default():
    assert Settings.model_fields["rc4_direction_source_paragraphs_enabled"].default is False


# --------------------------------------------------------------------------- scene citations


def test_scene_citations_are_the_scene_then_its_beats_first_seen_without_repeats():
    got = source.scene_citations(cases.qa_s1_script())

    assert got == {
        "E1_S01": ["P0001", "P0002", "P0003", "P0008"],
        "E1_S04": ["P0025", "P0024", "P0026", "P0028", "P0030", "P0029", "P0008", "P0031", "P0999"],
    }
    assert "E1_S05" not in got  # cites nothing


def test_scene_citations_read_leniently():
    script = {"scenes": [
        "not a scene",
        {"scene_id": "A", "source_refs": "P0001", "beats": [{"source_refs": None}, "x", {"source_refs": [3, "P0002"]}]},
        {"scene_id": "B", "beats": None},
        {"scene_id": "C", "source_refs": ["P0004", "P0004"]},
    ]}

    assert source.scene_citations(script) == {"A": ["P0002"], "C": ["P0004"]}
    assert source.scene_citations({}) == {}
    assert source.scene_citations(None) == {}  # type: ignore[arg-type]


# --------------------------------------------------------------------------- what is sent


def test_qa_s1_sends_exactly_the_cited_paragraphs_in_story_order_with_their_ids():
    paragraphs = _paragraphs("qa_s1")
    script = cases.qa_s1_script()
    block, record = source.build(script, paragraphs, len(paragraphs))

    texts = {p["id"]: p["text"] for p in paragraphs}
    assert [e["id"] for e in block] == ["P0001", "P0002", "P0003", "P0008", "P0024", "P0025", "P0026", "P0028",
                                        "P0029", "P0030", "P0031"]
    assert all(e["text"] == texts[e["id"]] and "truncated" not in e for e in block)
    assert [e for e in block if e["id"] == "P0008"][0]["scene_ids"] == ["E1_S01", "E1_S04"]
    assert all(set(e) == {"id", "scene_ids", "text"} for e in block)
    assert record == {
        "version": source.VERSION, "status": source.SENT,
        "paragraphIds": [e["id"] for e in block], "truncated": [], "unknownRefs": ["P0999"], "cutTo": None,
        "chars": sum(len(texts[e["id"]]) for e in block), "blockChars": source.sent_size(block),
        "budget": {"blockChars": source.MAX_BLOCK_CHARS, "paragraphChars": source.MAX_PARAGRAPH_CHARS},
    }


@pytest.mark.parametrize("name", ["qa_s1", "qa_s1_long"])
def test_each_recorded_scene_gets_exactly_its_cited_paragraphs(name):
    run = cases.RUNS[name]()
    paragraphs = _paragraphs(name)
    block, record = source.build(run["script"], paragraphs, run["source"]["paragraphCount"])
    texts = {p["id"]: p["text"] for p in paragraphs}

    wanted = _known_cited(run["script"], paragraphs)
    assert wanted, "the fixture cites nothing"
    for scene in (s["scene_id"] for s in run["script"]["scenes"]):
        sent = [e for e in block if scene in e["scene_ids"]]
        assert [e["id"] for e in sent] == wanted.get(scene, [])
        for e in sent:
            assert texts[e["id"]].startswith(e["text"]) and (e["text"] == texts[e["id"]]) != bool(e.get("truncated"))
    # Story order overall, each paragraph once, nothing uncited.
    ids = [e["id"] for e in block]
    assert ids == sorted(set(ids), key=[p["id"] for p in paragraphs].index)
    assert set(ids) == {i for refs in wanted.values() for i in refs}
    assert record["blockChars"] == source.sent_size(block) <= source.MAX_BLOCK_CHARS


def test_the_stored_record_names_are_fixed():
    """The record is stored on the direction doc: its key, version and statuses are a data contract."""
    assert (source.VERSION, source.RECORD_KEY, source.PAYLOAD_KEY) == ("e02.v1", "sourceParagraphs", "source_paragraphs")
    assert (source.SENT, source.NONE_CITED, source.UNAVAILABLE, source.SOURCE_MISMATCH, source.OVER_BUDGET) == (
        "sent", "none_cited", "unavailable", "source_mismatch", "over_budget")


def _empty_record(status: str, **extra) -> dict:
    return {"version": "e02.v1", "status": status, "paragraphIds": [], "truncated": [], "unknownRefs": [],
            "cutTo": None, "chars": 0, "blockChars": 0, "budget": {"blockChars": 12000, "paragraphChars": 2000},
            **extra}


def test_no_known_citation_sends_nothing():
    paragraphs = _paragraphs("qa_s1")
    script = cases.qa_s1_script()
    for scene in script["scenes"]:
        scene["source_refs"] = []
        for beat in scene["beats"]:
            beat["source_refs"] = ["P9999"] if beat["beat_id"] == "BSH001" else []

    block, record = source.build(script, paragraphs, len(paragraphs))

    assert block is None
    assert record == _empty_record("none_cited", unknownRefs=["P9999"])


def test_an_unknown_id_two_scenes_cite_is_recorded_once():
    paragraphs = _paragraphs("qa_s1")
    script = {"scenes": [{"scene_id": "A", "source_refs": ["P9999", "P0001"], "beats": []},
                         {"scene_id": "B", "source_refs": ["P9999", "P8888", "P0001"], "beats": []}]}

    block, record = source.build(script, paragraphs, len(paragraphs))

    assert record["unknownRefs"] == ["P9999", "P8888"]
    assert block == [{"id": "P0001", "scene_ids": ["A", "B"], "text": paragraphs[0]["text"]}]


def test_unreadable_source_sends_nothing():
    block, record = source.build(cases.qa_s1_script(), None, 88)

    assert block is None and record == _empty_record("unavailable")


def test_a_source_that_no_longer_splits_as_recorded_sends_nothing():
    paragraphs = _paragraphs("qa_s1")
    block, record = source.build(cases.qa_s1_script(), paragraphs, len(paragraphs) + 1)

    assert block is None
    assert record == _empty_record("source_mismatch",
                                   paragraphCount={"recorded": len(paragraphs) + 1, "found": len(paragraphs)})


def test_without_a_recorded_count_the_split_is_not_checked():
    paragraphs = _paragraphs("qa_s1")
    block, record = source.build(cases.qa_s1_script(), paragraphs)

    assert block is not None and record["status"] == "sent"


@pytest.mark.parametrize("recorded", [None, True, "88", 88.0])
def test_only_an_int_paragraph_count_is_checked(recorded):
    paragraphs = _paragraphs("qa_s1")
    block, record = source.build(cases.qa_s1_script(), paragraphs[:-1], recorded)

    assert block is not None and record["status"] == source.SENT


# --------------------------------------------------------------------------- the size budget


def test_cut_length_is_none_when_everything_fits_whole():
    assert source.cut_length([], 10, 5) is None
    assert source.cut_length([5, 5], 10, 5) is None


def test_cut_length_is_the_paragraph_cap_when_only_that_cuts():
    assert source.cut_length([6, 1], 10, 5) == 5
    assert source.cut_length([6, 4], 10, 5) == 5


def test_cut_length_fills_evenly_and_keeps_short_texts_whole():
    # 2 and 3 fit whole (5 of 15); the two 20s share the other 10: 5 each.
    assert source.cut_length([2, 3, 20, 20], 15, 100) == 5
    assert source.cut_length([100, 100, 100], 10, 100) == 3
    assert source.cut_length([1, 1, 1], 2, 100) == 0
    assert source.cut_length([1, 50], 11, 100) == 10


def _cut_by_search(lengths: list[int], total: int, per: int) -> int | None:
    if all(n <= per for n in lengths) and sum(lengths) <= total:
        return None
    return max(c for c in range(per + 1) if sum(min(n, c) for n in lengths) <= total)


def test_cut_length_is_the_largest_length_that_fits():
    rng = random.Random(20261130)
    for _ in range(3000):
        lengths = [rng.randint(0, 60) for _ in range(rng.randint(0, 8))]
        total, per = rng.randint(0, 150), rng.randint(0, 70)
        assert source.cut_length(lengths, total, per) == _cut_by_search(lengths, total, per), (lengths, total, per)


def test_over_budget_every_cited_paragraph_is_still_sent_cut_to_one_length():
    paragraphs = [{"id": f"P{n:04d}", "text": t} for n, t in enumerate(["가" * 9, "나" * 40, "다" * 3, "라" * 25], 1)]
    script = {"scenes": [{"scene_id": "S1", "beats": [{"source_refs": ["P0004", "P0001"]}]},
                         {"scene_id": "S2", "source_refs": ["P0002", "P0003"], "beats": []}]}

    frame = source.sent_size([{"id": f"P{n:04d}", "scene_ids": [s], "text": "", "truncated": True}
                              for n, s in ((1, "S1"), (2, "S2"), (3, "S2"), (4, "S1"))])
    block, record = source.build(script, paragraphs, 4, budget=frame + 40, per=30)

    # The texts get 40 after the frame: 3 and 9 fit whole (12); the two left share 28: 14 each.
    assert [(e["id"], e["text"], e.get("truncated")) for e in block] == [
        ("P0001", "가" * 9, None), ("P0002", "나" * 14, True), ("P0003", "다" * 3, None), ("P0004", "라" * 14, True),
    ]
    assert record["cutTo"] == 14 and record["truncated"] == ["P0002", "P0004"] and record["chars"] == 40
    assert record["budget"] == {"blockChars": frame + 40, "paragraphChars": 30}
    assert record["blockChars"] == source.sent_size(block) == frame + 40 - len(', "truncated": true') * 2


def test_one_long_paragraph_is_cut_to_the_paragraph_cap():
    paragraphs = [{"id": "P0001", "text": "가" * 50}, {"id": "P0002", "text": "나" * 5}]
    script = {"scenes": [{"scene_id": "S1", "source_refs": ["P0001", "P0002"], "beats": []}]}

    block, record = source.build(script, paragraphs, 2, budget=1000, per=20)

    assert block[0] == {"id": "P0001", "scene_ids": ["S1"], "text": "가" * 20, "truncated": True}
    assert block[1] == {"id": "P0002", "scene_ids": ["S1"], "text": "나" * 5}
    assert record["cutTo"] == 20 and record["chars"] == 25


def test_the_budget_constants():
    assert (source.MAX_BLOCK_CHARS, source.MAX_PARAGRAPH_CHARS) == (12000, 2000)
    assert source.SEPARATOR_CHARS == len(', "source_paragraphs": ')


def test_escapes_count_against_the_budget():
    text = 'a"b\\c\nd\x01'  # quote, backslash, line break and a control character all grow when sent
    paragraphs = [{"id": "P0001", "text": text * 10}, {"id": "P0002", "text": "가" * 30}]
    script = {"scenes": [{"scene_id": "S1", "source_refs": ["P0001", "P0002"], "beats": []}]}
    frame = source.sent_size([{"id": i, "scene_ids": ["S1"], "text": "", "truncated": True} for i in ("P0001", "P0002")])
    escapes = source.sent_size(text * 10) - 2 - len(text * 10)
    assert escapes == 10 * (3 + 5)  # \" \\ \n one more each, \u0001 five more

    block, record = source.build(script, paragraphs, 2, budget=frame + escapes + 40, per=1000)

    assert record["cutTo"] == 20 and [len(e["text"]) for e in block] == [20, 20]
    assert record["blockChars"] <= frame + escapes + 40


def test_the_sent_block_never_exceeds_the_budget():
    rng = random.Random(1130)
    alphabet = ['가', '나', 'a', ' ', '"', '\\', '\n', '\x02', '“', '\u2028']
    for _ in range(1500):
        paragraphs = [{"id": f"P{n:04d}", "text": "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))}
                      for n in range(1, rng.randint(2, 9))]
        ids = [p["id"] for p in paragraphs]
        script = {"scenes": [{"scene_id": f"S{k}", "source_refs": rng.sample(ids, rng.randint(0, len(ids))),
                              "beats": [{"source_refs": rng.sample(ids, rng.randint(0, min(2, len(ids))))}]} for k in range(3)]}
        budget, per = rng.randint(0, 900), rng.randint(0, 70)

        block, record = source.build(script, paragraphs, len(paragraphs), budget=budget, per=per)

        if block is None:
            assert record["status"] in (source.NONE_CITED, source.OVER_BUDGET)
            continue
        assert record["status"] == source.SENT
        assert source.sent_size(block) == record["blockChars"] <= budget
        cited = {r for refs in source.scene_citations(script).values() for r in refs}
        assert [e["id"] for e in block] == [i for i in ids if i in cited]
        assert all(len(e["text"]) <= per for e in block)


def test_too_many_cited_paragraphs_for_their_ids_send_nothing():
    paragraphs = [{"id": f"P{n:04d}", "text": "가"} for n in range(1, 6)]
    script = {"scenes": [{"scene_id": "S1", "source_refs": [p["id"] for p in paragraphs], "beats": []}]}
    frame = source.sent_size([{"id": p["id"], "scene_ids": ["S1"], "text": "", "truncated": True} for p in paragraphs])

    block, record = source.build(script, paragraphs, 5, budget=frame - 1)
    assert block is None
    assert record == {**_empty_record("over_budget", frameChars=frame, citedIds=[p["id"] for p in paragraphs]),
                      "budget": {"blockChars": frame - 1, "paragraphChars": 2000}}

    block, record = source.build(script, paragraphs, 5, budget=frame)
    assert record["status"] == source.SENT and [e["text"] for e in block] == [""] * 5 and record["cutTo"] == 0


# --------------------------------------------------------------------------- payload and template


def test_payload_adds_the_block_last_only_when_it_holds_a_paragraph():
    run = cases.qa_s1_run()
    base = rc3_direction.direction_payload(run)

    assert rc3_direction.direction_payload(run, None) == base
    assert rc3_direction.direction_payload(run, []) == base and list(base) == list(FIVE_ORDER)
    with_block = rc3_direction.direction_payload(run, [{"id": "P0001", "scene_ids": ["E1_S01"], "text": "t"}])
    assert list(with_block) == [*FIVE_ORDER, "source_paragraphs"]
    assert {k: with_block[k] for k in FIVE_ORDER} == base


@pytest.mark.parametrize("state", list(cases.TEMPLATE_STATES))
def test_the_source_template_is_the_chosen_one_plus_the_block(state):
    one_framing, budget, reading = cases.TEMPLATE_STATES[state]
    base = direction_template(one_framing, budget, reading)
    wrapped = direction_template(one_framing, budget, reading, source=True)

    assert direction_template(one_framing, budget, reading, source=False) is base
    assert wrapped.render() == base.render() + "\n\n" + RC3_DIRECTION_SOURCE_RULES
    assert (wrapped.id, wrapped.version, wrapped.model) == (f"{base.id}_source", f"{base.version}.{SOURCE_VERSION}",
                                                            base.model)
    assert wrapped.content_hash != base.content_hash


def test_every_03_template_has_its_source_twin():
    states = [(a, b, c) for a in (False, True) for b in (False, True) for c in (False, True)]
    assert {direction_template(*s).id for s in states} == set(DIRECTION_SOURCE_TEMPLATES)
    assert with_source(ACTIVE_RC3_DIRECTION_PROMPT).content_hash == DIRECTION_SOURCE_TEMPLATES[
        ACTIVE_RC3_DIRECTION_PROMPT.id].content_hash


def test_the_block_names_the_input_and_keeps_the_script_as_the_reference():
    for word in ("source_paragraphs", "scene_ids", "truncated", "script", "## "):
        assert word in RC3_DIRECTION_SOURCE_RULES


def test_the_block_text_and_version_are_pinned():
    """Any change to the block's wording is a new prompt: bump SOURCE_VERSION and update this digest on purpose."""
    import hashlib

    lines = RC3_DIRECTION_SOURCE_RULES.split("\n")
    assert lines[0] == "## 원작 근거 문단" and len(lines) == 6 and all(line.startswith("- ") for line in lines[1:])
    assert hashlib.sha256(RC3_DIRECTION_SOURCE_RULES.encode("utf-8")).hexdigest() == BLOCK_SHA256
    assert SOURCE_VERSION == "source-v1"


BLOCK_SHA256 = "c99992491469d5c06249d76b54b3d9b9eaf6fdae86a4356b1697341faff02afa"


# --------------------------------------------------------------------------- the built request (handler)


async def _on_and_off(monkeypatch, name: str, state: str, **kwargs):
    on = await cases.capture(monkeypatch, name, state, source_on=True, **kwargs)
    off = await cases.capture(monkeypatch, name, state, source_on=False, **kwargs)
    assert len(on.calls) == len(off.calls) == 1
    return on, off


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["qa_s1", "qa_s1_long"])
@pytest.mark.parametrize("state", list(cases.TEMPLATE_STATES))
async def test_on_the_request_adds_only_the_cited_paragraphs_and_the_block(monkeypatch, name, state):
    on, off = await _on_and_off(monkeypatch, name, state)
    run = cases.RUNS[name]()
    paragraphs = _paragraphs(name)
    block, record = source.build(run["script"], paragraphs, run["source"]["paragraphCount"])

    sent, base = on.calls[0], off.calls[0]
    user = json.loads(sent["prompt"])
    # Nothing else changes: the five inputs are byte-identical, the block is last, the system text gains the block.
    assert list(user) == [*FIVE_ORDER, "source_paragraphs"]
    assert json.dumps({k: user[k] for k in FIVE_ORDER}, ensure_ascii=False) == base["prompt"]
    assert user["source_paragraphs"] == block
    assert sent["system_instruction"] == base["system_instruction"] + "\n\n" + RC3_DIRECTION_SOURCE_RULES
    assert {k: v for k, v in sent.items() if k not in ("prompt", "system_instruction", "meta")} == {
        k: v for k, v in base.items() if k not in ("prompt", "system_instruction", "meta")}
    assert sent["meta"] == {**base["meta"], "prompt_version": f"{base['meta']['prompt_version']}.{SOURCE_VERSION}"}
    # Nothing of the story the scenes do not cite.
    cited = {e["id"] for e in block}
    added = json.dumps(user["source_paragraphs"], ensure_ascii=False)
    for p in paragraphs:
        if p["id"] not in cited:
            assert p["text"] not in added, p["id"]
    # The read and the record.
    assert on.reads == [run["source"]["s3Key"]]
    stored = on.doc[source.RECORD_KEY]
    assert {k: v for k, v in stored.items() if k != "requestChars"} == record
    assert stored["requestChars"] == {"without": len(base["prompt"]), "with": len(sent["prompt"])}
    assert len(sent["prompt"]) - len(base["prompt"]) == source.SEPARATOR_CHARS + stored["blockChars"]
    assert source.RECORD_KEY in on.writes[0] and source.RECORD_KEY not in off.doc


@pytest.mark.asyncio
async def test_a_scene_with_no_citation_is_unchanged(monkeypatch):
    on, _ = await _on_and_off(monkeypatch, "qa_s1", "plain")
    block = json.loads(on.calls[0]["prompt"])["source_paragraphs"]

    assert all("E1_S05" not in e["scene_ids"] for e in block)
    assert {s for e in block for s in e["scene_ids"]} == {"E1_S01", "E1_S04"}


def _no_citations(run: dict) -> dict:
    run = copy.deepcopy(run)
    for scene in run["script"]["scenes"]:
        scene["source_refs"] = []
        for beat in scene["beats"]:
            beat["source_refs"] = []
    return run


@pytest.mark.asyncio
@pytest.mark.parametrize("state", list(cases.TEMPLATE_STATES))
async def test_on_with_no_citation_sends_the_off_request(monkeypatch, state):
    run = _no_citations(cases.qa_s1_run())
    on, off = await _on_and_off(monkeypatch, "qa_s1", state, run=run)

    assert cases.sent(on.calls[0]) == cases.sent(off.calls[0])
    assert on.doc[source.RECORD_KEY]["status"] == source.NONE_CITED
    assert "requestChars" not in on.doc[source.RECORD_KEY]


@pytest.mark.asyncio
@pytest.mark.parametrize("state", list(cases.TEMPLATE_STATES))
async def test_on_the_package_fixture_sends_its_golden_request(monkeypatch, state):
    """It has no stored source, and cites ``SRC1``: nothing is read, the request is the base one."""
    golden = json.loads(
        (cases.FIXTURES / "rc4_direction_source" / "off_requests.json").read_text(encoding="utf-8"))["requests"]
    on = await cases.capture(monkeypatch, "package", state, source_on=True)

    assert cases.digest(cases.sent(on.calls[0])) == golden[f"package.{state}.call00"]
    assert on.reads == [] and on.doc[source.RECORD_KEY]["status"] == source.UNAVAILABLE


@pytest.mark.asyncio
async def test_an_unreadable_source_sends_the_off_request(monkeypatch, caplog):
    with caplog.at_level(logging.WARNING, logger=handler.__name__):
        on, off = await _on_and_off(monkeypatch, "qa_s1", "plain", texts={})

    assert cases.sent(on.calls[0]) == cases.sent(off.calls[0])
    assert on.reads == [cases.QA_S1_KEY] and on.doc[source.RECORD_KEY]["status"] == source.UNAVAILABLE
    # The failed read is logged with its cause, and the job goes on.
    warned = [r for r in caplog.records if r.name == handler.__name__ and r.levelno == logging.WARNING]
    assert [r.getMessage() for r in warned] == [
        f"[RC3-DIRECTION] source text unavailable at {cases.QA_S1_KEY}; directing without cited paragraphs"]
    assert warned[0].exc_info and warned[0].exc_info[0] is FileNotFoundError


@pytest.mark.asyncio
async def test_a_changed_source_sends_the_off_request(monkeypatch):
    texts = {cases.QA_S1_KEY: cases.QA_S1_TEXT + "\n덧붙인 문단."}
    on, off = await _on_and_off(monkeypatch, "qa_s1", "plain", texts=texts)

    assert cases.sent(on.calls[0]) == cases.sent(off.calls[0])
    assert on.doc[source.RECORD_KEY]["status"] == source.SOURCE_MISMATCH


@pytest.mark.asyncio
async def test_a_long_source_is_cut_to_the_budget_in_the_built_request(monkeypatch):
    """QA-S1's own paragraphs, each repeated 30 times (same IDs): the cited texts are far over the budget."""
    long_text = cases.QA_S1_LONG_TEXT
    on, _ = await _on_and_off(monkeypatch, "qa_s1_long", "plain")

    block = json.loads(on.calls[0]["prompt"])["source_paragraphs"]
    record = on.doc[source.RECORD_KEY]
    assert [e["id"] for e in block] == ["P0001", "P0002", "P0003", "P0008", "P0024", "P0025", "P0026", "P0028",
                                        "P0029", "P0030", "P0031"]
    assert sum(len(e["text"]) for e in block) == record["chars"]
    assert source.sent_size(block) == record["blockChars"] <= source.MAX_BLOCK_CHARS
    assert record["requestChars"]["with"] - record["requestChars"]["without"] <= (
        source.MAX_BLOCK_CHARS + source.SEPARATOR_CHARS)
    assert record["truncated"] and all(e["truncated"] for e in block if e["id"] in record["truncated"])
    assert all(len(e["text"]) <= record["cutTo"] for e in block)
    full = {p["id"]: p["text"] for p in rc3_script.split_paragraphs(long_text, rc3_script.PARAGRAPH_SPLIT_LINE)}
    assert all(full[e["id"]].startswith(e["text"]) for e in block)
