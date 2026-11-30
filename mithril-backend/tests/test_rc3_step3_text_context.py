"""Step 3 M1, unit U1: the text context and the binding of a run to its original (``rc3_step3_text_context``).

Fixtures A and B are the two stored span-tagged runs of 사방신 1화 (``rc3_source_checks``); R is the production run of
2026-11-20, tagged the legacy way (``rc3_step3_regression``). Their original is not in the repository: here each one is
rebuilt by putting one word back for each ID, which gives a synthetic original that the fixture is exactly a tagging of.
Every other text is made up in this file.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app.core import rc3_script, span_tagging
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_text_context as tc

FIX = Path(__file__).parent / "fixtures"
A = json.loads((FIX / "rc3_source_checks" / "sabangsin_paid_check.json").read_text(encoding="utf-8"))["text"]
B = json.loads((FIX / "rc3_source_checks" / "sabangsin_runtime_444b36b9.json").read_text(encoding="utf-8"))["text"]
_RECORDED = json.loads((FIX / "rc3_step3_regression" / "recorded_2026-11-20.json").read_text(encoding="utf-8"))
R = "\n\n".join(p["text"] for p in _RECORDED["run1"]["paragraphs"])

LINE, BLANK = rc3_script.PARAGRAPH_SPLIT_LINE, rc3_script.PARAGRAPH_SPLIT_BLANK
PROJECT = "itLepdDGJt8o4coUQM7y"
FORMS = {"C_NARIN_PRESENT": "나린", "C_NARIN_CHILD": "나린", "C_NARIN_PRETEEN": "나린", "I_NARIN_CELLPHONE": "핸드폰",
         "L_NARIN_STUDIO_APARTMENT": "자취방", "L_NARIN_STUDIO_APT": "자취방"}
NARIN = "C_NARIN_PRESENT"


# --- making conversions --------------------------------------------------------------------------


def untag(tagged: str, forms: dict[str, str] = FORMS) -> tuple[str, list[dict]]:
    """A synthetic original of a tagged text: each ID put back as one word; and the spans, in the original's places."""
    out, spans, at, o_at = [], [], 0, 0
    for m in span_tagging._ID_TOKEN.finditer(tagged):
        before = tagged[at:m.start()]
        out.append(before)
        o_at += len(before)
        form = forms[m.group()]
        spans.append({"start": o_at, "end": o_at + len(form), "form": form, "id": m.group(), "kind": "name"})
        out.append(form)
        o_at += len(form)
        at = m.end()
    out.append(tagged[at:])
    return "".join(out), spans


def tag(original: str, words: dict[str, str], keep=lambda n: True) -> tuple[str, list[dict]]:
    """A tagging of ``original``: each occurrence of a word of ``words`` (word -> ID) swapped for its ID, left to right,
    when ``keep(n)`` says so for the n-th occurrence."""
    hits = []
    for word, id_ in words.items():
        at = original.find(word)
        while at != -1:
            hits.append((at, at + len(word), word, id_))
            at = original.find(word, at + 1)
    hits.sort()
    spans, end = [], 0
    for n, (s, e, word, id_) in enumerate(hits):
        if s >= end and keep(n):
            spans.append({"start": s, "end": e, "form": word, "id": id_, "kind": "name"})
            end = e
    return tc._tag(original, spans), spans


def chunks_of(original: str, spans: list[dict], size: int = 500, first_index: int = 0) -> list[dict]:
    """Chunks as the ID converter cuts them (after a line break near ``size``), each with its tagged text and report."""
    out, at, index = [], 0, first_index
    while at < len(original):
        end = min(at + size, len(original))
        if end < len(original):
            cut = original.rfind("\n", at, end + 1)
            if cut > at:
                end = cut + 1
        local = [{**s, "start": s["start"] - at, "end": s["end"] - at} for s in spans if at <= s["start"] and s["end"] <= end]
        assert all(s["end"] <= end or s["start"] >= end for s in spans if s["start"] < end)  # no word across a cut
        text = tc._tag(original[at:end], local)
        report = {"index": index, "status": "tagged" if local else "fallback_original", "reason": None,
                  "accepted": len(local), "rejected": 0, "unresolved": 0, "rejectedByReason": {}, "rejectedItems": [],
                  "unresolvedItems": [], "spans": local}
        out.append({"text": text, "report": report})
        at, index = end, index + 1
    return out


def conversion(original: str, spans: list[dict], size: int = 500, mode: str | None = "span") -> dict:
    return {"mode": mode, "chunks": chunks_of(original, spans, size)}


def chapters_conversion(texts: list[tuple[str, list[dict]]], size: int = 500) -> dict:
    chunks: list[dict] = []
    for original, spans in texts:
        chunks += chunks_of(original, spans, size, first_index=len(chunks))
    return {"mode": "span", "chunks": chunks}


def chapters_revision(ids: list[str]) -> str:
    return tc.text_digest("chapters:" + ",".join(ids))


def bind(text_: str, conv_: dict, origin_: dict, revision_: str, **over) -> dict:
    args = {"project_id": PROJECT, "run_text": text_, "run_text_digest": tc.text_digest(text_),
            "run_source_revision": revision_, "split": LINE, "story_revision": revision_, "conversion": conv_,
            "origin": origin_}
    args.update(over)
    return tc.bind(**args)


def bind_file(text_: str, original_: str, spans_: list[dict], **over) -> dict:
    return bind(text_, conversion(original_, spans_), {"kind": "file", "text": original_}, tc.text_digest(original_), **over)


O_A, SPANS_A = untag(A)
O_B, SPANS_B = untag(B)


def refused(result: dict, reason: str) -> bool:
    return result["status"] == tc.UNVERIFIED and result["reason"] == reason and "context" not in result


# --- the text context ----------------------------------------------------------------------------


def test_a_context_is_written_and_read_back():
    digest = tc.text_digest("본문")
    for project in (PROJECT, "a", "a-b_c", "x" * tc.MAX_PROJECT_ID, "-tx-l-", "_p1_"):
        for split in (LINE, BLANK):
            context = tc.make_context(project, split, digest)
            assert context == f"tx-{'l' if split == LINE else 'b'}-{digest}-{project}"
            assert tc.parse_context(context) == (project, split, digest)
            assert tc.is_context(context)


def test_the_longest_context_fills_m1_1s_evidence_field_exactly():
    assert tc.MAX_PROJECT_ID == 58
    context = tc.make_context("p" * 58, BLANK, "f" * 64)
    assert len(context) == 128 == tc.MAX_CONTEXT and facts.EPISODE.fullmatch(context)
    assert facts.EPISODE.fullmatch(tc.make_context("a", LINE, "0" * 64))


def test_a_project_id_longer_than_58_characters_fails_closed():
    digest = "a" * 64
    for project in ("p" * 59, "p" * 128):
        with pytest.raises(tc.ContextError) as error:
            tc.make_context(project, LINE, digest)
        assert error.value.code == tc.PROJECT_ID_TOO_LONG
        assert refused(bind_file(A, O_A, SPANS_A, project_id=project), tc.PROJECT_ID_TOO_LONG)
        assert not tc.is_context(f"tx-l-{digest}-{project}")
    with pytest.raises(tc.ContextError) as error:
        tc.make_context("p" * 129, LINE, digest)
    assert error.value.code == tc.PROJECT_ID


@pytest.mark.parametrize("project", [None, 3, "", "a/b", "a b", "é", "__x__", "____", "a.b", "p1\n", ["p1"]])
def test_what_is_no_project_id(project):
    with pytest.raises(tc.ContextError) as error:
        tc.make_context(project, LINE, "a" * 64)
    assert error.value.code == tc.PROJECT_ID
    assert refused(bind_file(A, O_A, SPANS_A, project_id=project), tc.PROJECT_ID)


@pytest.mark.parametrize("split,digest,code", [
    ("lines", "a" * 64, tc.SPLIT), (None, "a" * 64, tc.SPLIT), ("l", "a" * 64, tc.SPLIT),
    (LINE, "A" * 64, "DIGEST"), (LINE, "a" * 63, "DIGEST"), (LINE, "a" * 65, "DIGEST"), (LINE, None, "DIGEST"),
    (LINE, "g" * 64, "DIGEST"),
])
def test_split_and_digest_are_checked(split, digest, code):
    with pytest.raises(tc.ContextError) as error:
        tc.make_context(PROJECT, split, digest)
    assert error.value.code == code


@pytest.mark.parametrize("value", [
    None, 3, "", PROJECT, "tx-l-" + "a" * 64, "tx-l-" + "a" * 64 + "-", "tx_l-" + "a" * 64 + "-p1", "tx-L-" + "a" * 64 + "-p1",
    "tx-x-" + "a" * 64 + "-p1", "tx-l-" + "A" * 64 + "-p1", "tx-l-" + "a" * 63 + "-p1", "tx-l-" + "a" * 65 + "-p1",
    "TX-l-" + "a" * 64 + "-p1", "tx-l-" + "a" * 64 + "-p1\n", " tx-l-" + "a" * 64 + "-p1", "tx-l-" + "a" * 64 + "-p/1",
    "tx-l-" + "a" * 64 + "-__p__", "tx-l-" + "a" * 64 + "-" + "p" * 59,
])
def test_what_is_no_context(value):
    assert not tc.is_context(value)
    with pytest.raises(tc.ContextError) as error:
        tc.parse_context(value)
    assert error.value.code == "CONTEXT"


def test_each_part_of_a_context_changes_it_and_nothing_else_does():
    base = tc.make_context("p1", LINE, "a" * 64)
    assert base == tc.make_context("p1", LINE, "a" * 64)
    assert len({base, tc.make_context("p2", LINE, "a" * 64), tc.make_context("p1", BLANK, "a" * 64),
                tc.make_context("p1", LINE, "b" + "a" * 63)}) == 4


def test_app_project_ids_are_not_written_as_contexts():
    for project in (PROJECT, "T102Wb2NBZvvPT07fyMU", "IvPqLgt2BOLTYtxQHMAu"):
        assert not tc.is_context(project)


def test_the_digest_is_of_the_exact_bytes():
    assert tc.text_digest("나린\n") != tc.text_digest("나린")
    assert tc.text_digest("") == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


# --- fixtures A and B ----------------------------------------------------------------------------


@pytest.mark.parametrize("tagged,original,spans", [(A, O_A, SPANS_A), (B, O_B, SPANS_B)], ids=["A", "B"])
def test_a_fixture_binds_to_its_original(tagged, original, spans):
    conv = conversion(original, spans, size=5000)
    assert "".join(c["text"] for c in conv["chunks"]) == tagged  # the conversion is the fixture, chunk by chunk
    result = bind(tagged, conv, {"kind": "file", "text": original}, tc.text_digest(original))
    assert result["status"] == tc.VERIFIED and result["reason"] is None and result["schema"] == tc.SCHEMA
    assert tc.parse_context(result["context"]) == (PROJECT, LINE, tc.text_digest(original))
    assert result["digest"] == tc.text_digest(original) and result["split"] == LINE
    paragraphs = rc3_script.split_paragraphs(original, LINE)
    assert result["paragraphs"] == len(paragraphs) == len(rc3_script.split_paragraphs(tagged, LINE)) == 88
    assert result["fingerprints"] == [facts.paragraph_fingerprint(p["text"]) for p in paragraphs]
    assert span_tagging.restore(tagged, result["map"]) == original and tc._tag(original, result["map"]) == tagged
    assert result["map"] == [{k: s[k] for k in ("start", "end", "form", "id")} for s in spans]
    assert result["origin"] == {"kind": "file", "sourceRevision": tc.text_digest(original),
                                "places": [{"kind": "file", "ref": None, "start": 0, "end": len(original)}]}
    assert result["tagged"] == {"digest": tc.text_digest(tagged), "chunks": len(conv["chunks"])}
    blank = bind(tagged, conv, {"kind": "file", "text": original}, tc.text_digest(original), split=BLANK)
    assert blank["status"] == tc.VERIFIED and blank["paragraphs"] == 7
    assert blank["context"] != result["context"] and blank["digest"] == result["digest"]


def test_two_taggings_of_one_original_give_one_context():
    """What D-1 (b) is for: the tagging model chooses other words on another Step 1 run; the original stays the same."""
    words = {"나린": NARIN, "그녀": NARIN, "핸드폰": "I_NARIN_CELLPHONE"}
    original = O_A
    first, first_spans = tag(original, words)
    second, second_spans = tag(original, words, keep=lambda n: n % 3 != 1)
    assert first != second
    one = bind(first, conversion(original, first_spans), {"kind": "file", "text": original}, tc.text_digest(original))
    two = bind(second, conversion(original, second_spans), {"kind": "file", "text": original}, tc.text_digest(original))
    assert one["status"] == two["status"] == tc.VERIFIED
    assert one["context"] == two["context"] and one["fingerprints"] == two["fingerprints"]
    tagged_prints = lambda t: [facts.paragraph_fingerprint(p["text"]) for p in rc3_script.split_paragraphs(t, LINE)]  # noqa: E731
    assert tagged_prints(first) != tagged_prints(second)  # what the tagged text would have given instead


def test_splitter_parts_bind_each_to_their_slice_even_when_a_line_is_cut():
    """Parts are trimmed slices of the tagged text; the splitter cuts at a sentence end, here in the middle of a line."""
    k = A.find("다.", 3600) + 2
    assert A[k] != "\n"
    parts = [A[:k].strip(), A[k:].strip()]
    conv = conversion(O_A, SPANS_A)
    results = [bind(p, conv, {"kind": "file", "text": O_A}, tc.text_digest(O_A)) for p in parts]
    assert [r["status"] for r in results] == [tc.VERIFIED, tc.VERIFIED]
    assert [r["paragraphs"] for r in results] == [38, 51]  # 89: the cut line is in both
    assert results[0]["context"] != results[1]["context"]
    for part, result in zip(parts, results):
        (place,) = result["origin"]["places"]
        assert O_A[place["start"]:place["end"]] == span_tagging.restore(part, result["map"])
        assert tc.text_digest(O_A[place["start"]:place["end"]]) == result["digest"]


def test_the_legacy_production_run_gives_no_binding():
    assert refused(bind_file(R, O_A, SPANS_A), tc.PART_NOT_FOUND)
    revision = tc.text_digest(O_A)
    for mode, reason in ((None, tc.NOT_SPAN_TAGGED), ("legacy", tc.NOT_SPAN_TAGGED), ("repair", tc.REPAIR_MODE)):
        assert refused(bind(A, conversion(O_A, SPANS_A, mode=mode), {"kind": "file", "text": O_A}, revision), reason)


# --- the same tagged text, different originals -----------------------------------------------------

WORDS = {"나린": NARIN, "그녀": NARIN}


def test_one_tagged_text_from_two_originals_is_refused_in_a_file():
    original = "나린의 집이다.\n그녀의 집이다.\n"
    tagged, spans = tag(original, WORDS)
    assert tagged == f"{NARIN}의 집이다.\n{NARIN}의 집이다.\n"
    result = bind_file(f"{NARIN}의 집이다.", original, spans)
    assert refused(result, tc.AMBIGUOUS_PART) and "2 different originals" in result["detail"]


def test_one_tagged_text_from_two_originals_is_refused_in_chapters():
    one, two = tag("나린의 집이다.\n", WORDS), tag("그녀의 집이다.\n", WORDS)
    assert one[0] == two[0]
    origin = {"kind": "chapters", "chapters": [{"id": "c1", "text": "나린의 집이다.\n"}, {"id": "c2", "text": "그녀의 집이다.\n"}]}
    result = bind(one[0], chapters_conversion([("나린의 집이다.\n", one[1]), ("그녀의 집이다.\n", two[1])]), origin,
                  chapters_revision(["c1", "c2"]))
    assert refused(result, tc.AMBIGUOUS_PART)


def test_identical_chapters_bind_once_and_name_both_places():
    text = "나린은 웃었다.\n그녀는 걸었다.\n"
    tagged, spans = tag(text, WORDS)
    origin = {"kind": "chapters", "chapters": [{"id": "c1", "text": text}, {"id": "c2", "text": text}]}
    result = bind(tagged, chapters_conversion([(text, spans), (text, spans)]), origin, chapters_revision(["c1", "c2"]))
    assert result["status"] == tc.VERIFIED and result["digest"] == tc.text_digest(text)
    assert result["origin"]["places"] == [{"kind": "chapter", "ref": "c1", "start": 0, "end": len(text)},
                                          {"kind": "chapter", "ref": "c2", "start": len(text), "end": 2 * len(text)}]


def test_an_identical_original_tagged_otherwise_is_not_a_candidate():
    text = "나린은 웃었다.\n"
    tagged, spans = tag(text, WORDS)
    origin = {"kind": "chapters", "chapters": [{"id": "c1", "text": text}, {"id": "c2", "text": text}]}
    result = bind(tagged, chapters_conversion([(text, spans), (text, [])]), origin, chapters_revision(["c1", "c2"]))
    assert result["status"] == tc.VERIFIED
    assert result["origin"]["places"] == [{"kind": "chapter", "ref": "c1", "start": 0, "end": len(text)}]


def test_a_repeated_slice_with_one_original_binds_with_both_places():
    original = "나린의 집이다.\n나린의 집이다.\n"
    tagged, spans = tag(original, WORDS)
    result = bind_file(f"{NARIN}의 집이다.", original, spans)
    assert result["status"] == tc.VERIFIED and [p["start"] for p in result["origin"]["places"]] == [0, 9]


# --- chapters ------------------------------------------------------------------------------------

CHAPTERS = ["나린은 대학생이다.\n그녀는 늦잠을 잤다.\n", "", "나린의 핸드폰이 울렸다.\n그녀는 일어났다.\n", "끝.\n"]
CH_WORDS = {"나린": NARIN, "그녀": NARIN, "핸드폰": "I_NARIN_CELLPHONE"}


def chapter_setup(order=(0, 1, 2, 3)):
    ids = [f"c{i}" for i in order]
    tagged = {i: tag(CHAPTERS[i], CH_WORDS) for i in order}
    conv = chapters_conversion([(CHAPTERS[i], tagged[i][1]) for i in order])
    origin = {"kind": "chapters", "chapters": [{"id": f"c{i}", "text": CHAPTERS[i]} for i in order]}
    return tagged, conv, origin, chapters_revision(ids)


def test_each_chapter_binds_to_its_own_file_by_content_not_position():
    tagged, conv, origin, revision = chapter_setup()
    for i in (0, 2, 3):
        result = bind(tagged[i][0], conv, origin, revision)
        assert result["status"] == tc.VERIFIED and result["digest"] == tc.text_digest(CHAPTERS[i])
        assert [p["ref"] for p in result["origin"]["places"]] == [f"c{i}"]
        assert span_tagging.restore(tagged[i][0], result["map"]) == CHAPTERS[i]
    reordered = chapter_setup((2, 0, 3, 1))
    again = bind(tagged[2][0], reordered[1], reordered[2], reordered[3])
    assert again["context"] == bind(tagged[2][0], conv, origin, revision)["context"]
    assert again["origin"]["places"] == [{"kind": "chapter", "ref": "c2", "start": 0, "end": len(CHAPTERS[2])}]


def test_the_chapter_document_binds_to_the_chapters_joined_without_the_empty_one():
    tagged, conv, origin, revision = chapter_setup()
    content = "\n\n".join(tagged[i][0] for i in (0, 2, 3))
    result = bind(content, conv, origin, revision)
    original = "\n\n".join(CHAPTERS[i] for i in (0, 2, 3))
    assert result["status"] == tc.VERIFIED and result["digest"] == tc.text_digest(original)
    assert result["origin"]["places"] == [{"kind": "chapterContent", "ref": None, "start": 0, "end": len(original)}]
    assert span_tagging.restore(content, result["map"]) == original and tc._tag(original, result["map"]) == content
    assert refused(bind("\n\n".join(tagged[i][0] for i in (0, 1, 2, 3)), conv, origin, revision), tc.PART_NOT_FOUND)


def test_a_chapter_document_of_one_chapter_is_that_chapter():
    text = "나린은 웃었다.\n"
    tagged, spans = tag(text, WORDS)
    origin = {"kind": "chapters", "chapters": [{"id": "c1", "text": text}, {"id": "c2", "text": ""}]}
    result = bind(tagged, chapters_conversion([(text, spans)]), origin, chapters_revision(["c1", "c2"]))
    assert result["status"] == tc.VERIFIED
    assert result["origin"]["places"] == [{"kind": "chapter", "ref": "c1", "start": 0, "end": len(text)}]


def test_a_part_of_a_chapter_is_no_chapter_part():
    tagged, conv, origin, revision = chapter_setup()
    assert refused(bind(tagged[0][0].split("\n")[0], conv, origin, revision), tc.PART_NOT_FOUND)


def test_chapters_must_be_the_analysed_ones():
    tagged, conv, origin, revision = chapter_setup()
    assert refused(bind(tagged[0][0], conv, origin, chapters_revision(["c0", "c1", "c2"]),
                        run_source_revision=chapters_revision(["c0", "c1", "c2"])), tc.CHAPTERS_CHANGED)
    changed = copy.deepcopy(origin)
    changed["chapters"][3]["text"] = "끝!\n"
    assert refused(bind(tagged[0][0], conv, changed, revision), tc.ORIGINAL_MISMATCH)


def test_a_chapter_edge_inside_a_replaced_word_is_refused():
    conv = chapters_conversion([("나린\n", [{"start": 0, "end": 2, "form": "나린", "id": NARIN}])])
    origin = {"kind": "chapters", "chapters": [{"id": "c1", "text": "나"}, {"id": "c2", "text": "린\n"}]}
    assert refused(bind(f"{NARIN}\n", conv, origin, chapters_revision(["c1", "c2"])), tc.ORIGINAL_MISMATCH)


def test_chapter_edges_before_the_first_word_and_right_after_a_word():
    first = "끝인가.\n"  # no word at all, before the first replaced word
    second = "그는 나린"  # ends on a replaced word
    third = "은 웃었다.\n"
    texts = [(first, []), (second, tag(second, WORDS)[1]), (third, [])]
    conv = chapters_conversion(texts)
    origin = {"kind": "chapters", "chapters": [{"id": f"c{n}", "text": t} for n, (t, _) in enumerate(texts)]}
    revision = chapters_revision(["c0", "c1", "c2"])
    for n, (text, _) in enumerate(texts):
        run = tag(text, WORDS)[0]
        result = bind(run, conv, origin, revision)
        assert result["status"] == tc.VERIFIED and result["origin"]["places"][0]["ref"] == f"c{n}", n
    assert tag(second, WORDS)[0] == f"그는 {NARIN}"


def test_a_chapter_document_of_two_chapters():
    one, two = "나린은 웃었다.\n", "그녀는 갔다.\n"
    (t1, s1), (t2, s2) = tag(one, WORDS), tag(two, WORDS)
    origin = {"kind": "chapters", "chapters": [{"id": "c1", "text": one}, {"id": "c2", "text": two}]}
    result = bind(f"{t1}\n\n{t2}", chapters_conversion([(one, s1), (two, s2)]), origin, chapters_revision(["c1", "c2"]))
    assert result["status"] == tc.VERIFIED and result["digest"] == tc.text_digest(f"{one}\n\n{two}")
    assert [s["start"] for s in result["map"]] == [0, len(one) + 2]


# --- what is refused -------------------------------------------------------------------------------


RICH = 4  # the first test chunk of A with several replaced words (chunks 0 and 1 have none)


def broken(change) -> dict:
    conv = conversion(O_A, SPANS_A)
    change(conv["chunks"])
    return bind(A, conv, {"kind": "file", "text": O_A}, tc.text_digest(O_A))


def _set(key, value, chunk=RICH):
    def change(chunks):
        chunks[chunk]["report"][key] = value
    return change


def _span(index, key, value, chunk=RICH):
    def change(chunks):
        chunks[chunk]["report"]["spans"][index][key] = value
    return change


def _drop_key(key):
    def change(chunks):
        del chunks[RICH]["report"][key]
    return change


@pytest.mark.parametrize("change", [
    lambda c: c[RICH].update(report=None),
    _set("status", "unknown"), _set("status", "failed"), _set("spans", None), _drop_key("spans"), _drop_key("status"),
    _set("index", 7), _set("index", "1"), _drop_key("index"), _set("spans", "[]"),
    _span(0, "id", "c_narin"), _span(0, "id", NARIN + " "), _span(0, "form", ""), _span(0, "form", None),
    _span(0, "start", True), _span(0, "start", 1.0), _span(0, "end", None), _span(0, "start", -1),
    lambda c: c[RICH]["report"]["spans"].__setitem__(0, "span"),
    lambda c: c[RICH]["report"]["spans"].reverse(),
    lambda c: c[RICH]["report"]["spans"].append(dict(c[RICH]["report"]["spans"][-1])),
    lambda c: c[RICH]["report"]["spans"][1].update(start=c[RICH]["report"]["spans"][0]["end"] - 1),
    lambda c: c[RICH]["report"]["spans"][0].update(end=c[RICH]["report"]["spans"][0]["start"]),
    lambda c: c[RICH].update(text=None), lambda c: c.__setitem__(RICH, "chunk"), lambda c: c[RICH].pop("report"),
    _set("index", True), _set("index", float(RICH)), _span(0, "form", 3), _span(0, "id", 3), _span(0, "id", None),
    _span(0, "start", 0), _span(-1, "end", 10**6),
    lambda c: c[RICH]["report"]["spans"][0].update(start=float(c[RICH]["report"]["spans"][0]["start"])),
    lambda c: c[RICH]["report"]["spans"][0].update(end=float(c[RICH]["report"]["spans"][0]["end"])),
    lambda c: c[RICH]["report"]["spans"][0].update(form=c[RICH]["report"]["spans"][0]["form"] + "가"),
    lambda c: c[RICH]["report"].update(status="fallback_original"),
], ids=lambda f: getattr(f, "__name__", "f"))
def test_a_missing_or_incomplete_report_is_refused(change):
    assert refused(broken(change), tc.REPORT_INCOMPLETE)


@pytest.mark.parametrize("form", [" ", "  ", "\n", "\r", "나\n린", "나\r린", " 나린", "나린 ", "\t나린", "...", "\0", "-",
                                  NARIN])
def test_a_replaced_word_is_a_word_without_a_line_break(form):
    """Span tagging only ever replaces a word: a form with a line break, blank, edged with a space, without a letter or
    digit, or the ID itself is a corrupt report (independent review, finding 1)."""
    assert not tc._word_ok(form, NARIN, 0, len(form))
    assert tc._word_ok("나린", NARIN, 0, 2) and tc._word_ok("백 은호", NARIN, 5, 9) and tc._word_ok("Clara", "C_CLARA", 0, 5)
    assert not tc._word_ok("나린", NARIN, 0, 3) and not tc._word_ok("나린", "narin", 0, 2)
    # A word that is the start of its own ID, or starts with it (independent re-review, finding D).
    assert not tc._word_ok("C", "C_A", 0, 1) and not tc._word_ok("C_A는", "C_A", 0, 4) and tc._word_ok("A", "C_A", 0, 1)


def test_a_word_that_is_the_start_of_its_id_is_refused():
    original = "C_A는 C 웃었다."
    spans = [{"start": 5, "end": 6, "form": "C", "id": "C_A"}]
    assert refused(bind_file(tc._tag(original, spans), original, spans), tc.REPORT_INCOMPLETE)


def test_the_reviewers_reproductions_are_refused():
    original = "나린\n\n\n나린\n나린\n나린"
    spans = [{"start": 0, "end": 2, "form": "나린", "id": "C_A"}, {"start": 3, "end": 4, "form": "\n", "id": "C_X"},
             {"start": 5, "end": 7, "form": "나린", "id": "C_A"}, {"start": 8, "end": 10, "form": "나린", "id": "C_A"},
             {"start": 10, "end": 11, "form": "\n", "id": "C_Y"}, {"start": 11, "end": 13, "form": "나린", "id": "C_A"}]
    tagged = tc._tag(original, spans)
    assert tagged == "C_A\nC_X\nC_A\nC_AC_YC_A"
    assert refused(bind_file(tagged, original, spans), tc.REPORT_INCOMPLETE)
    blank = [{"start": 1, "end": 2, "form": " ", "id": "C_A"}]
    assert refused(bind_file(tc._tag("가 나", blank), "가 나", blank), tc.REPORT_INCOMPLETE)
    many = "가" + " ".join(["나린"] * 10) + "\n끝\n"
    words = [{"start": 1 + 3 * n, "end": 3 + 3 * n, "form": "나린", "id": "C_A"} for n in range(10)]
    words.insert(1, {"start": 3, "end": 4, "form": " ", "id": "C_X"})
    assert refused(bind_file(tc._tag(many, words), many, words), tc.REPORT_INCOMPLETE)  # no regex left to hang on


def test_a_conversion_without_chunks_is_refused():
    assert refused(bind(A, {"mode": "span", "chunks": []}, {"kind": "file", "text": O_A}, tc.text_digest(O_A)),
                   tc.REPORT_INCOMPLETE)


def test_a_repair_mode_report_without_spans_is_refused_however_it_is_passed():
    def as_repair(chunks):
        for chunk in chunks:
            chunk["report"].pop("spans")
    assert refused(broken(as_repair), tc.REPORT_INCOMPLETE)


def _moved(n):
    def change(chunks):
        span = chunks[RICH]["report"]["spans"][-1]
        span.update(start=span["start"] + n, end=span["end"] + n)
    return change


@pytest.mark.parametrize("change", [
    _span(0, "id", "C_OTHER_ONE"),
    _moved(1), _moved(-1),
    lambda c: c[RICH].update(text=c[RICH]["text"].replace(NARIN, "C_NARIN_CHILD", 1)),
], ids=["wrong_id", "moved_on", "moved_back", "other_id_in_text"])
def test_a_map_that_does_not_put_back_the_chunk_is_refused(change):
    assert refused(broken(change), tc.RESTORE_FAILED)


def test_a_map_with_another_word_puts_back_another_original():
    assert refused(broken(lambda c: c[RICH]["report"]["spans"][-1].update(form="그녀")), tc.ORIGINAL_MISMATCH)


def test_a_first_word_before_its_chunk_is_refused():
    original = "나린은 웃었다."
    spans = [{"start": 0, "end": 2, "form": "나린", "id": NARIN}]
    conv = conversion(original, spans)
    conv["chunks"][0]["report"]["spans"][0].update(start=-1, end=1)
    assert refused(bind(tc._tag(original, spans), conv, {"kind": "file", "text": original}, tc.text_digest(original)),
                   tc.REPORT_INCOMPLETE)


def test_a_last_word_beyond_its_chunk_is_refused():
    """A last word whose end lies beyond its chunk would shift every later place (mutation finding)."""
    original = "가 나린"
    spans = [{"start": 2, "end": 4, "form": "나린", "id": NARIN}]
    conv = conversion(original, spans)
    conv["chunks"][0]["report"]["spans"][0]["end"] = 9
    assert refused(bind(tc._tag(original, spans), conv, {"kind": "file", "text": original}, tc.text_digest(original)),
                   tc.REPORT_INCOMPLETE)
    assert tc._restored("가 " + NARIN, [{"start": 2, "end": 4, "form": "나린", "id": "C_OTHER_ONE"}]) is None


def test_a_chunk_that_puts_back_another_text_is_not_the_stored_original():
    assert refused(broken(lambda c: c[RICH].update(text=c[RICH]["text"] + "가")), tc.ORIGINAL_MISMATCH)


def test_a_part_map_that_does_not_restore_is_refused(monkeypatch):
    k = A.find("다.", 3600) + 2
    conv = conversion(O_A, SPANS_A)
    real = span_tagging.restore
    calls = []

    def restore(tagged, spans):
        calls.append(1)
        return real(tagged, spans) if len(calls) <= len(conv["chunks"]) else "?"
    monkeypatch.setattr(span_tagging, "restore", restore)
    assert refused(bind(A[:k].strip(), conv, {"kind": "file", "text": O_A}, tc.text_digest(O_A)), tc.RESTORE_FAILED)


def test_digests_and_the_story_are_checked():
    revision = tc.text_digest(O_A)
    file = {"kind": "file", "text": O_A}
    conv = conversion(O_A, SPANS_A)
    assert refused(bind(A, conv, file, revision, run_text_digest=tc.text_digest(A + " ")), tc.TAGGED_DIGEST)
    assert refused(bind(A, conv, file, revision, run_text_digest=tc.text_digest(A).upper()), tc.TAGGED_DIGEST)
    for missing in (None, "", 3):
        assert refused(bind(A, conv, file, revision, run_source_revision=missing), tc.STORY_UNKNOWN)
    assert refused(bind(A, conv, file, revision, story_revision="0" * 64), tc.STORY_CHANGED)
    assert refused(bind(A, conv, file, revision, story_revision=None), tc.STORY_CHANGED)
    newer = O_A.replace("(계속)", "(끝)")
    assert refused(bind(A, conv, {"kind": "file", "text": newer}, revision), tc.ORIGINAL_DIGEST)
    assert refused(bind(A, conv, {"kind": "file", "text": newer}, tc.text_digest(newer)), tc.ORIGINAL_MISMATCH)
    other, other_spans = tag(newer, {"나린": NARIN})
    assert refused(bind(A, conversion(newer, other_spans), file, revision), tc.ORIGINAL_MISMATCH)


def test_a_text_that_is_not_in_the_conversion_is_not_found():
    assert refused(bind_file(A + "\n덧붙인 줄", O_A, SPANS_A), tc.PART_NOT_FOUND)
    inside = A[A.find(NARIN) + 2:A.find(NARIN) + 40]  # starts inside an ID
    assert inside in A and refused(bind_file(inside, O_A, SPANS_A), tc.PART_NOT_FOUND)
    ends = A[:A.find(NARIN) + 3]  # ends inside an ID
    assert refused(bind_file(ends, O_A, SPANS_A), tc.PART_NOT_FOUND)


def test_a_found_slice_may_begin_and_end_at_an_id():
    start = A.find(NARIN)
    # In the synthetic original every C_NARIN_PRESENT is 나린, so the bare ID has one original, found at every place.
    result = bind_file(A[start:start + len(NARIN)], O_A, SPANS_A)
    assert result["status"] == tc.VERIFIED and result["digest"] == tc.text_digest("나린")
    assert len(result["origin"]["places"]) == A.count(NARIN)
    line = A[start:A.find("\n", start)]
    found = bind_file(line, O_A, SPANS_A)
    assert found["status"] == tc.VERIFIED and found["map"][0]["start"] == 0


# --- paragraphs ------------------------------------------------------------------------------------


def test_a_verified_binding_has_the_tagged_texts_paragraphs():
    for split, count in ((LINE, 88), (BLANK, 7)):
        result = bind_file(A, O_A, SPANS_A, split=split)
        assert result["paragraphs"] == count == len(rc3_script.split_paragraphs(A, split))
        assert len(result["fingerprints"]) == count and len(set(result["fingerprints"])) == count - 1  # two "*" lines


def _p(*texts):
    return [{"id": f"P{n:04d}", "text": t} for n, t in enumerate(texts, 1)]


def _w(form, id_=NARIN):
    return {"start": 0, "end": len(form), "form": form, "id": id_}


def test_paragraphs_match_pair_by_pair_along_the_map():
    words = [_w("나린"), _w("그녀"), _w("나린", "C_A"), _w("그녀", "C_Y")]
    assert tc._paragraphs_match(_p("나린은 웃었다.", "그녀와 x나린그녀"), _p(f"{NARIN}은 웃었다.", f"{NARIN}와 xC_AC_Y"), words)
    for original, tagged, words in [
        (_p("나린은 웃었다!"), _p(f"{NARIN}은 웃었다."), [_w("나린")]),  # another letter
        (_p("은 웃었다."), _p(f"{NARIN}은 웃었다."), [_w("나린")]),  # no word behind the ID
        (_p("가나"), _p(NARIN), [_w("나린")]),  # the ID stands where another word is
        (_p("나린은"), _p("나린은"), [_w("나린")]),  # a word of the map not swapped
        (_p("나린은", "끝"), _p(f"{NARIN}은"), [_w("나린")]),  # a paragraph more
        (_p("나린은"), _p(f"{NARIN}은", "끝"), [_w("나린")]),  # a paragraph less
        (_p("나린은", "그녀"), _p(f"{NARIN}은", NARIN), [_w("나린")]),  # an ID not in the map
        (_p("나린은 웃"), _p(f"{NARIN}은 웃었다"), [_w("나린")]),  # the tagged one is longer
        (_p("나린은 웃었다"), _p(f"{NARIN}은 웃"), [_w("나린")]),  # the original is longer
    ]:
        assert tc._paragraphs_match(original, tagged, words) is False, (original, tagged)
    assert tc._paragraphs_match(_p("그대로", "C_X 그대로"), _p("그대로", "C_X 그대로"), [])


def test_a_part_whose_paragraphs_do_not_pair_is_refused(monkeypatch):
    """The word rules already keep the paragraphs paired; this guard stays if the split ever disagrees."""
    real = rc3_script.split_paragraphs
    monkeypatch.setattr(rc3_script, "split_paragraphs",
                        lambda text, mode: real(text, mode)[1:] if text == A else real(text, mode))
    assert refused(bind_file(A, O_A, SPANS_A), tc.PARAGRAPHS)


def test_an_id_right_after_a_latin_letter_is_found_along_the_map():
    """Too strict before the review (finding 6): the old check went by the ID's look, not by the map."""
    original = "x나린 왔다.\nAB나린\n"
    tagged, spans = tag(original, {"나린": NARIN})
    assert tagged == f"x{NARIN} 왔다.\nAB{NARIN}\n"
    assert bind_file(tagged, original, spans)["status"] == tc.VERIFIED


def test_a_chunk_that_is_a_nul_character_is_a_text_like_any_other():
    assert bind_file("\0", "\0", [])["status"] == tc.VERIFIED


# --- inputs ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("over,reason", [
    ({"run_text": ""}, tc.INPUT), ({"run_text": None}, tc.INPUT), ({"run_text_digest": None}, tc.INPUT),
    ({"split": "lines"}, tc.SPLIT), ({"split": None}, tc.SPLIT),
    ({"conversion": None}, tc.INPUT), ({"conversion": {"mode": "span"}}, tc.INPUT),
    ({"conversion": {"mode": "span", "chunks": "x"}}, tc.INPUT),
    ({"origin": None}, tc.INPUT), ({"origin": {"kind": "files", "text": O_A}}, tc.INPUT),
    ({"origin": {"kind": "file"}}, tc.INPUT), ({"origin": {"kind": "chapters"}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": []}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": [{"id": "c1"}]}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": [{"id": 1, "text": O_A}]}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": ["c1"]}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": 3}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": [{"id": "a,b", "text": O_A}]}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": [{"id": "", "text": O_A}]}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": [{"id": "c" * 65, "text": O_A}]}}, tc.INPUT),
    ({"origin": {"kind": "chapters", "chapters": [{"id": "c1", "text": "\ud800"}]}}, tc.INPUT),
    ({"origin": {"kind": "file", "text": "\ud800"}}, tc.INPUT), ({"origin": {"kind": "file", "text": 3}}, tc.INPUT),
    ({"run_text": 3}, tc.INPUT), ({"run_text": "\ud800"}, tc.INPUT), ({"run_text": ["A"]}, tc.INPUT),
    ({"split": []}, tc.SPLIT), ({"split": {}}, tc.SPLIT), ({"split": ("line",)}, tc.SPLIT),
    ({"origin": {"kind": "other", "chapters": [{"id": "c1", "text": O_A}]}}, tc.INPUT),
])
def test_what_cannot_be_read_as_input_is_refused(over, reason):
    """Never raised (independent review, findings 2 and 4): an unhashable split, a lone surrogate, a comma in a chapter ID."""
    assert refused(bind_file(A, O_A, SPANS_A, **over), reason)


@pytest.mark.parametrize("split", [[], {}, ("line",), None, 3])
def test_a_split_rule_of_another_type_is_refused_by_make_context(split):
    with pytest.raises(tc.ContextError) as error:
        tc.make_context(PROJECT, split, "a" * 64)
    assert error.value.code == tc.SPLIT and str(error.value).startswith("SPLIT: ")


def test_the_stored_words_are_exactly_these():
    """What U3 will store: the schema, the statuses, the reasons and the kinds are a contract, not names."""
    assert (tc.SCHEMA, tc.VERIFIED, tc.UNVERIFIED) == ("rc3.source.binding.v1", "verified", "unverified")
    assert tc.REASONS == ("INPUT", "PROJECT_ID", "PROJECT_ID_TOO_LONG", "SPLIT", "TAGGED_DIGEST", "STORY_UNKNOWN",
                          "STORY_CHANGED", "NOT_SPAN_TAGGED", "REPAIR_MODE", "REPORT_INCOMPLETE", "RESTORE_FAILED",
                          "ORIGINAL_DIGEST", "CHAPTERS_CHANGED", "ORIGINAL_MISMATCH", "PART_NOT_FOUND", "AMBIGUOUS_PART",
                          "PARAGRAPHS")
    assert (tc.SPAN_MODE, tc.REPAIR, tc.FILE, tc.CHAPTERS, tc.CHAPTER, tc.CHAPTER_CONTENT, tc.TAGGED, tc.FALLBACK) == (
        "span", "repair", "file", "chapters", "chapter", "chapterContent", "tagged", "fallback_original")
    assert tc.MAX_PLACES == 100 and tc.MAX_CONTEXT == 128 and tc.MAX_MATCHES == 10_000 and tc.MAX_ID == 128
    assert tc._storable("나린") is True and tc._storable("\ud800") is False and tc._storable(3) is False
    assert tc.is_context(tc.make_context("p1", LINE, "a" * 64)) is True and tc.is_context("p1") is False
    with pytest.raises(tc.ContextError) as error:
        tc.parse_context("p1")
    assert str(error.value) == "CONTEXT: this is no text context"


# --- places ------------------------------------------------------------------------------------------


def test_overlapping_places_with_different_originals_are_refused():
    original = "나린 그녀 나린"
    tagged, spans = tag(original, {"나린": "C_A", "그녀": "C_A"})
    assert tagged == "C_A C_A C_A"
    assert refused(bind_file("C_A C_A", original, spans), tc.AMBIGUOUS_PART)


def test_two_originals_behind_the_same_words_are_refused():
    """Independent re-review, finding A: one place's ID is followed by text that the other place's ID holds."""
    original = "나린_B\n나린"
    spans = [{"start": 0, "end": 2, "form": "나린", "id": "C_A"}, {"start": 5, "end": 7, "form": "나린", "id": "C_A_B"}]
    assert tc._tag(original, spans) == "C_A_B\nC_A_B"
    result = bind_file("C_A_B", original, spans)
    assert refused(result, tc.AMBIGUOUS_PART) and "2 different originals" in result["detail"]


def test_places_inside_ids_do_not_use_up_the_limit():
    """Independent re-review, finding B: a clean place after many matches inside IDs is still looked at."""
    original = "나린 " + "그녀 " * 100 + "그녀"
    spans, at = [{"start": 0, "end": 2, "form": "나린", "id": "C_A"}], 3
    for _ in range(100):
        spans.append({"start": at, "end": at + 2, "form": "그녀", "id": "C_AA"})
        at += 3
    spans.append({"start": at, "end": at + 2, "form": "그녀", "id": "C_A"})
    assert refused(bind_file("C_A", original, spans), tc.AMBIGUOUS_PART)
    only_one = original[:at] + "끝이"
    assert bind_file("C_A", only_one, spans[:-1])["status"] == tc.VERIFIED


def test_a_crafted_run_cannot_keep_the_search_busy():
    """Independent re-review, last finding: matches with an edge inside an ID did not count, so the search had no bound."""
    import time
    story = "나린가 " * 20000
    tagged, spans = tag(story, {"나린": "C_A"})
    run = tagged[1:5001]  # starts inside an ID: every match does
    start = time.perf_counter()
    result = bind_file(run, story, spans)
    assert refused(result, tc.AMBIGUOUS_PART) and "more than 10000 matches" in result["detail"]
    assert time.perf_counter() - start < 5
    run = "_A가 C"  # starts inside an ID: found once between each two repetitions, never as a place
    exactly = "나린가 " * (tc.MAX_MATCHES + 1)
    tagged, spans = tag(exactly, {"나린": "C_A"})
    assert tagged.count(run) == tc.MAX_MATCHES
    assert refused(bind_file(run, exactly, spans), tc.PART_NOT_FOUND)
    one_more = exactly + "나린가 "
    tagged, spans = tag(one_more, {"나린": "C_A"})
    assert refused(bind_file(run, one_more, spans), tc.AMBIGUOUS_PART)
    assert tc._word_ok("나린", "C_" + "A" * 126, 0, 2) and not tc._word_ok("나린", "C_" + "A" * 127, 0, 2)
    long_id = [{"start": 0, "end": 2, "form": "나린", "id": "C_" + "A" * 1000}]
    assert refused(bind_file(tc._tag("나린", long_id), "나린", long_id), tc.REPORT_INCOMPLETE)


def test_overlapping_places_with_one_original_are_all_named():
    result = bind_file("나나", "나나나", [])
    assert result["status"] == tc.VERIFIED and [p["start"] for p in result["origin"]["places"]] == [0, 1]


def test_a_part_found_at_more_than_the_limit_is_refused_quickly():
    """Independent review, finding 3: repeated text used to take quadratic time and give tens of thousands of places."""
    import time
    assert bind_file("가.", "가.\n" * 100, [])["status"] == tc.VERIFIED
    assert len(bind_file("가.", "가.\n" * 100, [])["origin"]["places"]) == 100
    result = bind_file("가.", "가.\n" * 101, [])
    assert refused(result, tc.AMBIGUOUS_PART) and "more than 100 places" in result["detail"]
    story = "가." * 100000
    start = time.perf_counter()
    assert refused(bind_file(story[:50000], story, []), tc.AMBIGUOUS_PART)
    assert time.perf_counter() - start < 5


def test_the_order_of_the_checks():
    """Cheapest and most basic first: the project before the split, the run before the story, the story before the work."""
    assert bind_file(A, O_A, SPANS_A, project_id="p" * 59, split="x")["reason"] == tc.PROJECT_ID_TOO_LONG
    assert bind_file(A, O_A, SPANS_A, split="x", run_text=None)["reason"] == tc.SPLIT
    assert bind_file(A, O_A, SPANS_A, run_text_digest="0", run_source_revision=None)["reason"] == tc.TAGGED_DIGEST
    assert bind_file(A, O_A, SPANS_A, run_source_revision=None, conversion=None)["reason"] == tc.STORY_UNKNOWN
    assert bind_file(A, O_A, SPANS_A, story_revision="x", conversion={"mode": "repair", "chunks": []})["reason"] == (
        tc.STORY_CHANGED)
    assert bind_file(A, O_A, SPANS_A, conversion={"mode": "repair", "chunks": []})["reason"] == tc.REPAIR_MODE


def test_bind_changes_nothing_it_is_given():
    conv, origin = conversion(O_A, SPANS_A), {"kind": "file", "text": O_A}
    before = copy.deepcopy((conv, origin))
    result = bind(A, conv, origin, tc.text_digest(O_A))
    assert (conv, origin) == before and result["status"] == tc.VERIFIED
    result["map"][0]["form"] = "x"
    assert bind(A, conv, origin, tc.text_digest(O_A))["map"][0]["form"] == SPANS_A[0]["form"]
    tagged, chapters_conv, chapters_origin, revision = chapter_setup()
    before = copy.deepcopy((chapters_conv, chapters_origin))
    content = "\n\n".join(tagged[i][0] for i in (0, 2, 3))
    assert bind(content, chapters_conv, chapters_origin, revision)["status"] == tc.VERIFIED
    assert bind(tagged[2][0], chapters_conv, chapters_origin, revision)["status"] == tc.VERIFIED
    assert (chapters_conv, chapters_origin) == before


def test_every_refusal_has_a_known_reason_and_no_context():
    for result in (bind_file(R, O_A, SPANS_A), bind_file(A, O_A, SPANS_A, split="x"), broken(_set("status", "unknown"))):
        assert set(result) == {"schema", "status", "reason", "detail"} and result["reason"] in tc.REASONS
