"""Step 3 M0 (S3-004 a): the backend copy of the Step 3 look reading (``app/core/rc3_step3_look.py``).

The Step 3 page is what classifies at runtime (``src/lib/rc3/sheetLook.ts``); this module is deferred support code,
read by no live path (checked below). Three kinds of evidence, kept apart:

- correctness: ``fixtures/rc3_step3_look_expected.json``, answers written from each phrase's meaning before the
  classifier was run against them, plus a held-out set run once without tuning (its misses are listed);
- parity: ``fixtures/rc3_step3_look_cases.json``, a snapshot this module generated; the page must give the same
  answers and build byte-identical patterns (``sheetLook.test.ts``). Parity is not correctness;
- coverage: every list term must find itself (a self-check of the list, not of meaning).
"""

import hashlib
import json
from pathlib import Path

import pytest

from app.core import rc3_step3_look as look

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "rc3_step3_look_expected.json").read_text(encoding="utf-8"))
SNAPSHOT = json.loads((FIXTURES / "rc3_step3_look_cases.json").read_text(encoding="utf-8"))
KNOWN = {k["text"] for k in EXPECTED["knownLimitations"]}


def _checked(cases):
    return [c for c in cases if c["look"] != "ambiguous" and c["text"] not in KNOWN]


def _probes() -> list[tuple[str, str, str]]:
    """(kind, expected, text): every look term alone, after each word it needs, or before each word it needs; every
    scene-state term. The page builds the same probes (sheetLook.test.ts ``probes``)."""
    probes: list[tuple[str, str, str]] = []
    for name in look.LOOK_CATEGORIES:
        for entry in look.category_entries(look.TERMS["look"][name]):
            if "pattern" in entry:
                probes.append(("look", name, entry["probe"]))
                continue
            term = entry.get("ko", entry.get("en"))
            words = [w for s in entry.get("beforeSets") or [] for w in look.TERMS["modifiers"][s]]
            words += entry.get("before") or []
            if words:
                probes += [("look", name, f"{w} {term}") for w in words]
            elif entry.get("afterWords"):
                particle = (entry.get("afterParticles") or [""])[0]
                probes += [("look", name, f"{term}{particle} {w}") for w in entry["afterWords"]]
            else:
                probes.append(("look", name, term))
    for state in look.TERMS["sceneStates"]["labels"]:
        for entry in state["entries"]:
            probes.append(("scene", state["label"], entry.get("probe") or entry.get("ko") or entry.get("en")))
    return probes


PROBES = _probes()


def test_the_evidence_loads():
    assert len(_checked(EXPECTED["cases"])) >= 180
    assert len(EXPECTED["heldOut"]) >= 45
    assert len(SNAPSHOT["cases"]) >= 280
    assert len(PROBES) >= 500


@pytest.mark.parametrize("case", _checked(EXPECTED["cases"]), ids=lambda c: f"{c['look']}: {c['text'][:40]!r}")
def test_the_answers_written_from_meaning(case):
    got = look.look_of(case["text"])
    assert got["stated"] is case["look"], case["reason"]
    if case["look"]:
        assert EXPECTED["kindToCategory"][case["kind"]] in got["categories"], case["reason"]


@pytest.mark.parametrize("case", _checked(EXPECTED["heldOut"]), ids=lambda c: f"{c['look']}: {c['text'][:40]!r}")
def test_the_held_out_answers_outside_the_known_limitations(case):
    got = look.look_of(case["text"])
    assert got["stated"] is case["look"], case["reason"]
    if case["look"]:
        assert EXPECTED["kindToCategory"][case["kind"]] in got["categories"], case["reason"]


def test_the_known_limitations_are_held_out_cases_with_their_answer_unchanged():
    held = {c["text"]: c["look"] for c in EXPECTED["heldOut"]}
    for limit in EXPECTED["knownLimitations"]:
        assert held[limit["text"]] == limit["expected"]


@pytest.mark.parametrize("case", SNAPSHOT["cases"], ids=lambda c: repr(c["text"])[:50])
def test_the_parity_snapshot(case):
    assert look.look_of(case["text"]) == {"stated": case["stated"], "categories": case["categories"]}
    assert look.scene_state_terms(case["text"]) == case["sceneStates"]


def test_the_patterns_are_the_ones_the_snapshot_hashed():
    """sheetLook.test.ts hashes the page's patterns the same way and compares with the same value."""
    sources = [look.entry_pattern(e) for n in look.LOOK_CATEGORIES for e in look.category_entries(look.TERMS["look"][n])]
    sources += [look.entry_pattern(e) for e in look.TERMS["notLook"]["hiddenFace"] + look.TERMS["notLook"]["sceneSetting"]]
    sources += [look.entry_pattern(e) for s in look.TERMS["sceneStates"]["labels"] for e in s["entries"]]
    assert {"count": len(sources), "sha256": hashlib.sha256("\n".join(sources).encode("utf-8")).hexdigest()} == (
        SNAPSHOT["patterns"]
    )


@pytest.mark.parametrize(("kind", "expected", "text"), PROBES, ids=[f"{k}:{e}:{t}" for k, e, t in PROBES])
def test_every_term_finds_itself(kind, expected, text):
    if kind == "look":
        assert expected in look.look_of(text)["categories"]
    else:
        assert expected in look.scene_state_terms(text)


@pytest.mark.parametrize(
    "entry", look.TERMS["notLook"]["hiddenFace"] + look.TERMS["notLook"]["sceneSetting"], ids=lambda e: e["probe"]
)
def test_every_hidden_face_and_setting_phrase_is_taken_out(entry):
    assert entry["probe"] not in look.without_not_look(entry["probe"], keep_face=False)


def test_a_hidden_face_keeps_the_face_that_is_stated():
    assert look.look_of("갸름한 얼굴이 반쯤 가려진 소녀") == {"stated": True, "categories": ["face"]}
    assert look.look_of("얼굴이 보이지 않는 남자아이") == {"stated": False, "categories": []}


def test_the_patterns_are_built_as_the_page_builds_them():
    """sheetLook.test.ts asserts the same three strings."""
    assert look.SP == "[ \\t\\n\\r\\f\\v" + "\\" + "u00a0" + "\\" + "u3000]"
    assert look.entry_pattern({"ko": "키", "end": True}) == (
        "(?<![가-힣])키(?:" + "|".join(look.TERMS["particles"]) + ")?(?![가-힣])"
    )
    assert look.entry_pattern({"ko": "안경", "notAfter": ["점"]}) == "(?<![가-힣])안경(?!" + look.SP + "*(?:점))"
    assert look.entry_pattern({"en": "t-shirt"}) == "(?<![A-Za-z])t-shirt(?![A-Za-z])"


def test_nothing_live_reads_the_step3_lists():
    """Deferred support code: only this module and the page read the Step 3 lists (M0)."""
    app = Path(__file__).parent.parent / "app"
    readers = sorted(
        str(p.relative_to(app))
        for p in app.rglob("*.py")
        if "rc3_step3_look" in p.read_text(encoding="utf-8") and p.name != "rc3_step3_look.py"
    )
    assert readers == []
