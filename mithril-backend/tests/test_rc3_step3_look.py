"""Step 3 M0 (S3-004 a): the backend copy of the Step 3 look reading (``app/core/rc3_step3_look.py``).

The Step 3 page is what classifies at runtime (``src/lib/rc3/sheetLook.ts``); this module is deferred support code,
read by no live path (checked below). Three kinds of evidence, kept apart:

- correctness: ``fixtures/rc3_step3_look_expected.json``, answers written from each phrase's meaning before the
  classifier was run against them: the named cases (100%), and three held-out groups that may not fall below their
  baselines (their misses are listed in ``knownLimitations``);
- parity: ``fixtures/rc3_step3_look_cases.json``, a snapshot this module generated
  (``scripts/generate_rc3_step3_look_snapshot.py``); the page must give the same answers, build byte-identical
  patterns and compute the same digest over every generated case (``sheetLook.test.ts``). Parity is not correctness;
- coverage: every list term finds itself, and every vocabulary unit is generated with the forms the O-5 rules allow
  and the neighbours they rule out (a self-check of the lists and rules, not of meaning).
"""

import hashlib
import json
import re
import time
from pathlib import Path

import pytest

from app.core import rc3_step3_look as look
from app.prompts.character_canon import APPEARANCE_CATEGORY_PREFIXES
from scripts.generate_rc3_step3_look_snapshot import render as render_snapshot

FIXTURES = Path(__file__).parent / "fixtures"
EXPECTED = json.loads((FIXTURES / "rc3_step3_look_expected.json").read_text(encoding="utf-8"))
SNAPSHOT = json.loads((FIXTURES / "rc3_step3_look_cases.json").read_text(encoding="utf-8"))
HELD_OUT = ("heldOut", "heldOutCp0", "heldOutCp21")
KNOWN = {(k.get("group", "heldOut"), k["text"]) for k in EXPECTED["knownLimitations"]}


def _want(case):
    """The expected answer: ``look`` (fix pass 2, CP2.1 groups) or ``step3`` (the CP0 cases, kept as written)."""
    return case["look"] if "look" in case else case["step3"]


def _category(case):
    return EXPECTED["kindToCategory"][case["kind"]] if "kind" in case else case["cat"]


def _right(case) -> bool:
    got = look.look_of(case["text"])
    if got["stated"] is not _want(case):
        return False
    if _want(case) and _category(case) not in got["categories"]:
        return False
    return case.get("notCategory") not in got["categories"]


def _checked(group):
    return [c for c in EXPECTED[group] if _want(c) != "ambiguous" and (group, c["text"]) not in KNOWN]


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
GENERATED = look.generated_cases()


def test_the_evidence_loads():
    assert len(_checked("cases")) >= 240
    assert len(EXPECTED["heldOut"]) >= 45
    assert len(EXPECTED["heldOutCp0"]) == 27
    assert len(EXPECTED["heldOutCp21"]) >= 32
    assert len(SNAPSHOT["cases"]) >= 400
    assert len(PROBES) >= 500
    assert len(GENERATED) >= 25000


@pytest.mark.parametrize("case", _checked("cases"), ids=lambda c: f"{c['look']}: {c['text'][:40]!r}")
def test_the_answers_written_from_meaning(case):
    got = look.look_of(case["text"])
    assert got["stated"] is case["look"], case["reason"]
    if case["look"]:
        assert _category(case) in got["categories"], case["reason"]
    if case.get("notCategory"):
        assert case["notCategory"] not in got["categories"], case["reason"]


@pytest.mark.parametrize(
    ("group", "case"),
    [(g, c) for g in HELD_OUT for c in _checked(g)],
    ids=lambda v: v if isinstance(v, str) else repr(v["text"])[:40],
)
def test_the_held_out_answers_outside_the_known_limitations(group, case):
    assert _right(case), case.get("reason", case["text"])


CP21_REGRESSION = (
    "Owner-accepted (2026-11-23): under O-5 heldOutCp21 is 27/32, below its pre-CP2.1 baseline of 28 (CP21-HO-14 "
    "흉터투성이, CP21-HO-15 금발에다 주근깨투성이: 투성이 is not an approved suffix, 에다 not an enumerated particle; both "
    "stay in knownLimitations). Strict on purpose: reaching 28 again fails the run, so a change in this group's score "
    "gets an explicit review instead of silently moving the accepted result. A drop below 27 fails the immutable floor "
    "(test_the_cp21_held_out_floor_is_27_of_32) and the per-case held-out test, not this sentinel."
)


@pytest.mark.parametrize(
    "group",
    ["heldOut", "heldOutCp0", pytest.param("heldOutCp21", marks=pytest.mark.xfail(strict=True, reason=CP21_REGRESSION))],
)
def test_no_held_out_group_falls_below_its_baseline(group):
    right = sum(_right(c) for c in EXPECTED[group] if _want(c) != "ambiguous")
    assert right >= EXPECTED["baselines"][group]


def test_the_strictly_new_cp0_cases_do_not_fall_below_their_baseline():
    new = [c for c in EXPECTED["heldOutCp0"] if c["strictlyNew"]]
    assert len(new) == 26
    assert sum(_right(c) for c in new) >= EXPECTED["baselines"]["heldOutCp0StrictlyNew"]


def test_the_cp0_cases_are_kept_as_written():
    """The 27 CP0 cases, recovered exactly (docs/audit/s3-004a, git-ignored): text, step3 and cat as written."""
    canonical = json.dumps(
        [{k: c[k] for k in ("text", "step3", "cat") if k in c} for c in EXPECTED["heldOutCp0"]],
        ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == (
        "d212d123e53e246ac0800343bee9ff9dc0a202357c0eead2c16ea367cb0660ea"
    )
    assert [c["id"] for c in EXPECTED["heldOutCp0"]] == [f"CP0-HO-{i:02d}" for i in range(1, 28)]


def test_every_known_limitation_is_a_current_miss_of_its_held_out_case():
    """The list stays true: each entry is a held-out case the classifier still gets wrong, exactly as recorded."""
    for limit in EXPECTED["knownLimitations"]:
        group = limit.get("group", "heldOut")
        case = next(c for c in EXPECTED[group] if c["text"] == limit["text"])
        assert _want(case) == limit["expected"], limit["text"]
        assert look.look_of(limit["text"]) == limit["classifierGave"], limit["text"]
        assert not _right(case), f"no longer a miss: {limit['text']} (move it to resolvedLimitations)"


def test_the_resolved_limitations_stay_resolved():
    for limit in EXPECTED["resolvedLimitations"]:
        assert look.look_of(limit["text"]) == limit["classifierGivesNow"], limit["text"]
        assert look.look_of(limit["text"])["stated"] is limit["expected"], limit["text"]


@pytest.mark.parametrize("case", SNAPSHOT["cases"], ids=lambda c: repr(c["text"])[:50])
def test_the_parity_snapshot(case):
    assert look.look_of(case["text"]) == {"stated": case["stated"], "categories": case["categories"]}
    assert look.scene_state_terms(case["text"]) == case["sceneStates"]


def test_the_patterns_are_the_ones_the_snapshot_hashed():
    """sheetLook.test.ts hashes the page's ``patternSources()`` the same way and compares with the same value."""
    sources = look.pattern_sources()
    assert {"count": len(sources), "sha256": hashlib.sha256("\n".join(sources).encode("utf-8")).hexdigest()} == (
        SNAPSHOT["patterns"]
    )
    assert look._FLAGS == re.IGNORECASE | re.ASCII


def test_the_generated_answers_are_the_ones_the_snapshot_digested():
    """sheetLook.test.ts computes the same digest over the same generated cases: equal digests, equal answers."""
    assert look.generated_digest(GENERATED) == SNAPSHOT["generated"]


def test_every_generated_case_is_found_or_ruled_out_by_its_own_entry():
    patterns = {}
    wrong = []
    for case in GENERATED:
        key = (case["category"], case["entry"])
        if key not in patterns:
            entry = look.category_entries(look.TERMS["look"][case["category"]])[case["entry"]]
            patterns[key] = re.compile(look.entry_pattern(entry), look._FLAGS)
        if bool(patterns[key].search(case["text"])) is not case["match"]:
            wrong.append(case)
    assert wrong[:20] == []


def test_every_generated_positive_is_read_as_its_category():
    wrong = [c for c in GENERATED if c["match"] and c["category"] not in look.look_of(c["text"])["categories"]]
    assert wrong[:20] == []


def test_every_vocabulary_unit_is_generated():
    """0 untested units: each entry of each category (each modifier + term, each term + following word) appears."""
    units = {(c["category"], c["entry"]) for c in GENERATED}
    for name in look.LOOK_CATEGORIES:
        for index, _ in enumerate(look.category_entries(look.TERMS["look"][name])):
            assert (name, index) in units, (name, index)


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


def test_the_exclusions_are_read_by_the_look_check_only():
    """O-5: a separate mask for lookOf; the hidden-face and scene phrases (NOT_LOOK) do not take exclusions out."""
    for text in ("머리가 좋은 천재", "follows suit", "목이 마른 나그네"):
        assert look.without_exclusions(text) != text
        assert look.without_not_look(text) == text
    assert look._NOT_LOOK.pattern == "|".join(
        f"(?:{look.entry_pattern(e)})" for e in look.TERMS["notLook"]["hiddenFace"] + look.TERMS["notLook"]["sceneSetting"]
    )


def test_the_patterns_are_built_as_the_page_builds_them():
    """sheetLook.test.ts asserts the same strings."""
    sp = "[ \\t\\n\\r\\f\\v" + "\\" + "u00a0" + "\\" + "u3000]"
    assert look.SP == sp
    base = look.TERMS["particleStacks"] + look.TERMS["copulas"]
    forms = "|".join(sorted(base + look.TERMS["particles"], key=len, reverse=True))
    vowel = "|".join(sorted(base + look.TERMS["vowelCopulas"] + look.TERMS["particles"], key=len, reverse=True))
    assert look.PARTICLE_FORMS == forms
    assert look.PARTICLE_FORMS_VOWEL == vowel
    # 흑발 ends in a final consonant: no vowel copula after it; after the suffix 머리 (no final consonant) they may follow.
    joins = f"(?:머리)(?:{vowel})?|(?:차림|컷)(?:{forms})?"
    assert look.entry_pattern({"ko": "흑발", "end": True}) == f"(?<![가-힣])흑발(?:{joins}|(?:{forms}))?(?![가-힣])"
    assert look.entry_pattern({"ko": "미녀", "end": True}) == f"(?<![가-힣])미녀(?:{joins}|(?:{vowel}))?(?![가-힣])"
    assert look.entry_pattern({"ko": "가면", "end": True, "needsForm": True}) == f"(?<![가-힣])가면(?:{forms})(?![가-힣])"
    assert look.entry_pattern({"ko": "날씬", "stem": True}) == (
        "(?<![가-힣])날씬(?:" + "|".join(look.TERMS["stemEndings"]) + f")?(?:{forms})?(?![가-힣])"
    )
    assert look.entry_pattern({"ko": "안경", "notAfter": ["점"]}) == "(?<![가-힣])안경(?!" + sp + "*(?:점))"
    assert look.entry_pattern({"en": "t-shirt"}) == "(?<![A-Za-z])t-shirt(?![A-Za-z])"
    # Generated in order (-s forms, then -ed forms), never repeating a listed term ("dresses" is listed here).
    assert look.english_forms({"en": ["dresses"], "enForms": {"s": ["dress", "jacket"], "ed": ["dimple", "dress"]}}) == [
        "jackets", "dimpled", "dressed",
    ]


def test_every_korean_look_term_ends_its_word():
    """O-5: the right boundary is the default for every Korean term of the look lists. Pattern entries are as written,
    and an entry with afterWords is bounded by what it requires next (fix pass, B-3: 키가큰 as on 77dfb984)."""
    for name in look.LOOK_CATEGORIES:
        for entry in look.category_entries(look.TERMS["look"][name]):
            if "ko" in entry and "pattern" not in entry:
                if entry.get("afterWords"):
                    assert "end" not in entry and not look.entry_pattern(entry).endswith("(?![가-힣])"), entry
                else:
                    assert look.entry_pattern(entry).endswith("(?![가-힣])"), entry


def _forms_of(word):
    """The -s/-es and -ed/-d forms the list would generate from ``word`` (as ``_english_form_entries``)."""
    return {word + ("es" if re.search("(?:s|x|z|ch|sh)$", word) else "s"), word + ("d" if word.endswith("e") else "ed")}


def test_the_generated_english_forms_keep_their_exclusions_and_only_verb_bases_get_the_verb_context():
    """B-4 and the second correction (F-2): every generated form keeps its base entry's notAfter; only the forms of an
    enVerbBases word (also a verb: mask, coat, dress …) may not be followed by an enVerbContext word."""
    verb_forms = set().union(*(_forms_of(b) for b in look.TERMS["enVerbBases"]))
    context = set(look.TERMS["enVerbContext"])
    seen_verb = seen_noun = 0
    for name in look.LOOK_CATEGORIES:
        category = look.TERMS["look"][name]
        bases = {e["en"]: e for e in category.get("entries") or [] if "en" in e}
        generated = [e for e in look.category_entries(category) if e.get("en") in look.english_forms(category)]
        assert len(generated) == len(look.english_forms(category))
        for entry in generated:
            not_after = set(entry.get("notAfter") or [])
            if entry["en"] in verb_forms:
                assert context <= not_after, entry
                seen_verb += 1
            else:
                assert not (context & not_after), entry
                seen_noun += 1
        for base in ("coat", "cape"):
            if base in bases:
                plural = next(e for e in generated if e["en"] == base + "s")
                assert set(bases[base]["notAfter"]) <= set(plural["notAfter"])
    assert seen_verb >= 8 and seen_noun >= 20


# CP2.1 fix pass (owner, 2026-11-23): the accepted CP2.1 held-out result as an immutable floor. It does not read
# knownLimitations, so listing a new miss there cannot lower it; the group itself is pinned by its hash.
CP21_SIZE = 32
CP21_FLOOR = 27
CP21_SHA256 = "e4e4f9ace0864b2cffb893757e5bad775f7eae33980620df127014856f288ee4"


def _canonical(records, keys):
    rows = [{k: r[k] for k in sorted(keys) if k in r} for r in records]
    return hashlib.sha256(
        json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def test_the_cp21_held_out_floor_is_27_of_32():
    group = EXPECTED["heldOutCp21"]
    assert len(group) == CP21_SIZE
    assert _canonical(group, ("id", "text", "look", "kind", "reason")) == CP21_SHA256
    assert sum(_right(c) for c in group) >= CP21_FLOOR


# The 60 phrases of the CP2.1 review (R1 batch 2): a targeted regression set (59 of 60 on 77dfb984), pinned.
TYPICAL_SIZE = 60
TYPICAL_FLOOR = 59
TYPICAL_SHA256 = "1e5900ce74beb2f32fd068bc51c349337ba93fe3d9ef98cca9f0c81af80e1d18"


def test_the_typical_review_phrases_do_not_fall_below_77dfb984():
    group = EXPECTED["typicalR1"]
    assert len(group) == TYPICAL_SIZE
    assert _canonical(group, ("id", "text", "look", "cat", "tag")) == TYPICAL_SHA256
    assert sum(_right(c) for c in group) >= TYPICAL_FLOOR == EXPECTED["baselines"]["typicalR1"]


def _bare_mask_terminators():
    """Fourth correction (H-1): the bare-가면 entry's terminators, read from the list itself. The punctuation may follow
    horizontal spaces; the quotes count only directly after 가면 (G-2); a line break also ends it (G-1)."""
    pattern = next(e["pattern"] for e in look.TERMS["look"]["outfit"]["entries"] if e.get("probe") == "가면")
    punctuation = pattern.split("[^ \\t\\n\\r\\f\\v\\u00a0\\u3000", 1)[1].split("]))", 1)[0].replace("\\]", "]")
    quotes = pattern.split("(?=[", 1)[1].split("])", 1)[0]
    return list(punctuation), list(quotes)


# The supported terminators, pinned. Each isolated case below runs on this list, so removing a mark or quote from the
# implementation fails that mark's own case (and the equality test), not only the pattern hash.
SUPPORTED_PUNCTUATION = list(",.;:!?…)]」』/·。、，．！？：；）】〉》")
SUPPORTED_QUOTES = list("\"'“”‘’")


def test_the_bare_mask_terminators_are_the_25_marks_and_6_quotes():
    punctuation, quotes = _bare_mask_terminators()
    assert punctuation == SUPPORTED_PUNCTUATION
    assert len(SUPPORTED_PUNCTUATION) == 25 and len(set(SUPPORTED_PUNCTUATION)) == 25
    assert quotes == SUPPORTED_QUOTES


@pytest.mark.parametrize("mark", SUPPORTED_PUNCTUATION)
def test_each_punctuation_mark_alone_ends_a_bare_mask(mark):
    """No colour word or other look word anywhere: only the mark makes 가면 the noun. Removing it fails this case."""
    assert look.look_of(f"상징은 가면{mark}")["categories"] == ["outfit"], mark
    assert look.look_of(f"상징은 가면 {mark}")["categories"] == ["outfit"], mark
    assert look.look_of(f"학교에 가면{mark}")["stated"] is False, mark  # verbal: the locative rules it out


@pytest.mark.parametrize("quote", SUPPORTED_QUOTES)
def test_each_quote_ends_a_bare_mask_only_directly_after_it(quote):
    assert look.look_of(f"상징은 가면{quote}")["categories"] == ["outfit"], quote
    assert look.look_of(f"시간이 가면 {quote}괜찮아{quote}라고 말한다")["stated"] is False, quote


@pytest.mark.parametrize("brk", ["\n", "\r\n", "\r"])
def test_a_line_break_alone_ends_a_bare_mask(brk):
    assert look.look_of(f"상징은 가면{brk}다음 줄")["categories"] == ["outfit"], repr(brk)
    assert look.look_of(f"학교에 가면{brk}다음 줄")["stated"] is False, repr(brk)


# Fifth correction (I-1 to I-3, owner-approved 2026-11-24): the bounded 가면 같은 entry, pinned by correctness cases.
# Each branch and each guard of the entry has a case below that fails when it is removed, widened or bypassed; none of
# these relies on the pattern hash.
LINE_ENDINGS = {"LF": "\n", "CR": "\r", "CRLF": "\r\n"}
LINE_STARTS = {"text start": "", "after LF": "외모:\n", "after CR": "외모:\r", "after CRLF": "외모:\r\n"}
INDENTS = {"no indent": "", "1 space": " ", "2 spaces": "  "}
PARTICLE_WORDS = {"에": "집에", "로": "서울로", "에게": "친구에게"}
SAME_MODIFIERS = ["마치", "흡사", "꼭", "차가운"]
BULLETS = ["-", "*", "•", "·"]
# Decision A: the live glossary's appearance labels (character_canon.APPEARANCE_CATEGORY_PREFIXES) plus 표정.
DASH_LABELS = ["머리색", "머리", "눈동자색", "눈동자", "미모", "얼굴형", "얼굴", "키", "손", "외모", "체형", "복장", "의상",
               "헤어", "표정"]
_H = "[ \\t\\u00a0\\u3000]"


def _same_pattern() -> str:
    return next(e["pattern"] for e in look.TERMS["look"]["outfit"]["entries"] if e.get("probe") == "마치 가면 같은 얼굴")


def _outfit(text: str) -> bool:
    return "outfit" in look.look_of(text)["categories"]


def test_the_dash_labels_are_the_glossary_appearance_labels_and_the_expression_label_at_a_line_start():
    """Decision A: the labels are character_canon.APPEARANCE_CATEGORY_PREFIXES plus 표정, each at both line starts."""
    assert sorted(DASH_LABELS) == sorted([*APPEARANCE_CATEGORY_PREFIXES, "표정"])
    found = re.findall(r"\(\?<=(\^|\[\\n\\r\])\(\?:([가-힣|]+)\)" + re.escape(_H) + "-" + re.escape(_H) + r"\)",
                       _same_pattern())
    assert sorted({lead for lead, _ in found}) == ["[\\n\\r]", "^"]
    for lead in ("^", "[\\n\\r]"):
        labels = [w for got, group in found if got == lead for w in group.split("|")]
        assert sorted(labels) == sorted(DASH_LABELS), lead
    assert _same_pattern().count("-" + _H + ")") == len(found)  # no other label–dash form


def test_the_approved_modifiers_are_exactly_four_whole_words():
    found = re.findall(r"\(\?:\(\?<=([가-힣]+)" + re.escape(_H) + r"\)\(\?<!\[가-힣\]\1" + re.escape(_H) + r"\)\)",
                       _same_pattern())
    assert found == SAME_MODIFIERS
    assert len(re.findall(r"\(\?<=[가-힣]+" + re.escape(_H) + r"\)", _same_pattern())) == len(SAME_MODIFIERS)


@pytest.mark.parametrize("indent", INDENTS)
@pytest.mark.parametrize("ending", LINE_ENDINGS)
@pytest.mark.parametrize("particle", PARTICLE_WORDS)
def test_a_particle_and_a_line_break_rule_out_a_verbal_mask_before_gateun(particle, ending, indent):
    """I-2 / H-3: each of the 18 guards (에, 로, 에게 × LF or CR, CRLF × no, one or two spaces). The line start alone
    counts (first line), so only the guard rules out the second."""
    brk, ind = LINE_ENDINGS[ending], INDENTS[indent]
    assert _outfit(f"외모:{brk}{ind}가면 같은 무표정")
    assert look.look_of(f"{PARTICLE_WORDS[particle]}{brk}{ind}가면 같은 반")["stated"] is False


@pytest.mark.parametrize("modifier", SAME_MODIFIERS)
@pytest.mark.parametrize("indent", INDENTS)
@pytest.mark.parametrize("ending", LINE_ENDINGS)
@pytest.mark.parametrize("particle", PARTICLE_WORDS)
def test_a_particle_and_a_line_break_also_rule_out_a_modifier_before_the_mask(particle, ending, indent, modifier):
    """I-2: the guards take precedence over the approved modifiers (72 guards: the 18 above × 4 modifiers)."""
    brk, ind = LINE_ENDINGS[ending], INDENTS[indent]
    assert _outfit(f"외모:{brk}{ind}{modifier} 가면 같은 얼굴")
    assert look.look_of(f"{PARTICLE_WORDS[particle]}{brk}{ind}{modifier} 가면 같은 반")["stated"] is False


@pytest.mark.parametrize(("modifier", "longer"), [("마치", "끝마치"), ("흡사", "모습이흡사"), ("꼭", "꼭꼭"), ("차가운", "덜차가운")])
def test_each_modifier_counts_only_as_a_whole_word(modifier, longer):
    """Decision B (마치) and H-4: a modifier counts at the start, after a space or after punctuation, never inside a
    longer word."""
    for before in ("", "그는 ", "외모: ", "외모:\n"):
        assert _outfit(f"{before}{modifier} 가면 같은 얼굴"), before
        assert look.look_of(f"{before}{longer} 가면 같은 반")["stated"] is False, before


@pytest.mark.parametrize("start", LINE_STARTS)
def test_one_or_two_spaces_of_indentation_count_only_at_a_line_start(start):
    lead = LINE_STARTS[start]
    for ind in (" ", "  ", "\t", "　", "\t "):
        assert _outfit(f"{lead}{ind}가면 같은 무표정"), repr(ind)
    assert look.look_of(f"{lead}   가면 같은 무표정")["stated"] is False  # three spaces: unsupported (I-1)
    assert look.look_of(f"{lead}\t\t\t가면 같은 무표정")["stated"] is False


@pytest.mark.parametrize(
    "text",
    [
        "거기 가면 같은 반",
        "거기  가면 같은 반",
        "그는   가면 같은 반",
        "꿈에서 가면 같은 반 친구를 만난다",  # the scene mask leaves " , " and a space
        "이 장면에서 가면 같은 반 애들이 놀린다",
    ],
)
def test_spaces_after_a_word_are_not_indentation(text):
    assert look.look_of(text)["stated"] is False


@pytest.mark.parametrize("start", LINE_STARTS)
@pytest.mark.parametrize("bullet", BULLETS)
def test_a_bullet_counts_only_at_a_line_start(bullet, start):
    """I-1: the 18 bullet forms (text start or a line break × 0–2 spaces before × 0–2 spaces after), each bullet."""
    lead = LINE_STARTS[start]
    for pre in INDENTS.values():
        for post in INDENTS.values():
            assert _outfit(f"{lead}{pre}{bullet}{post}가면 같은 무표정"), (pre, post)
    assert look.look_of(f"{lead}   {bullet} 가면 같은 무표정")["stated"] is False  # three spaces before the bullet
    assert look.look_of(f"{lead}{bullet}   가면 같은 무표정")["stated"] is False  # three after it


@pytest.mark.parametrize(
    "text",
    [
        "학원-가면 같은 반",
        "학원-가면 같은 반 애들이 있다",
        "그러니까 - 가면 같은 반이잖아",
        "학교 * 가면 같은 반",
        "학교 • 가면 같은 반",
        "학교 · 가면 같은 반",
        "학원·가면 같은 반",
        "**거기** 가면 같은 반",
        "집에 가서 -가면 같은 반",
        "집에 - 가면 같은 반",
        "외모: - 가면 같은 반",
    ],
)
def test_a_bullet_in_mid_line_is_not_a_line_start(text):
    assert look.look_of(text)["stated"] is False


@pytest.mark.parametrize("label", DASH_LABELS)
def test_a_label_dash_value_line_counts(label):
    """Decision A: label, a space, a hyphen and a space, at the start of the text or right after a line break."""
    for lead in ("", "성격: 조용함\n", "성격: 조용함\r", "성격: 조용함\r\n"):
        assert _outfit(f"{lead}{label} - 가면 같은 무표정"), repr(lead)


@pytest.mark.parametrize(
    "text",
    [
        "집 - 가면 같은 반",  # not labels (one to four syllables)
        "학원 - 가면 같은 반",
        "그래서 - 가면 같은 반",
        "그러니까 - 가면 같은 반이잖아",
        "학교에\n학원 - 가면 같은 반",
        "그는 표정 - 가면 같은 반",  # a label not at the line start
        "무표정 - 가면 같은 반",
        "  표정 - 가면 같은 반",
        "외모:\n 표정 - 가면 같은 반",
        "- 표정 - 가면 같은 반",
        "표정-가면 같은 반",  # only "label, space, hyphen, space"
        "표정 -가면 같은 반",
        "표정- 가면 같은 반",
        "표정  -  가면 같은 반",
        "표정 -  가면 같은 반",
        "표정 – 가면 같은 반",
        "표정 — 가면 같은 반",
    ],
)
def test_a_dash_after_anything_but_a_label_at_a_line_start_is_not_a_look(text):
    assert look.look_of(text)["stated"] is False


@pytest.mark.parametrize("label", DASH_LABELS)
def test_the_entry_itself_reads_each_label_dash_value_line(label):
    """복장 and 의상 are outfit words on their own, so look_of cannot show that the label rule fired: the entry's own
    pattern must match the label line, and not the same words without the spaces around the hyphen."""
    entry = re.compile(_same_pattern(), look._FLAGS)
    for lead in ("", "성격: 조용함\n", "성격: 조용함\r\n"):
        assert entry.search(f"{lead}{label} - 가면 같은 무표정"), repr(lead)
        assert not entry.search(f"{lead}{label}-가면 같은 반"), repr(lead)


# Review of the fifth correction (T-1): the bullet set and the mid-line punctuation set are closed lists, pinned like
# the labels and modifiers, and each mark has its own case.
SAME_BULLETS = ["-", "*", "•", "·"]
SAME_PUNCTUATION = list(",.;:!?…()[]「」『』\"'“”‘’。、，．！？：；（）【】〈〉《》/")


def test_the_bullets_and_the_mid_line_punctuation_are_closed_lists():
    pattern = _same_pattern()
    found = re.findall(r"\(\?<=(?:\^|\[\\n\\r\])(?:" + re.escape(_H) + r")*\[([^\]]*)\](?:" + re.escape(_H) + r")*\)", pattern)
    bullets = [b for b in found if f"[{b}]" != _H]  # the rest are the four indentation forms
    assert len(bullets) == 18 and len(found) == 22
    assert {b.replace("\\-", "-") for b in bullets} == {"".join(SAME_BULLETS)}
    head = "(?<![^\\n\\r])|(?<=["
    start = pattern.index(head) + len(head)
    marks = pattern[start:pattern.index("])|", start)]
    assert list(marks.replace("\\[", "[").replace("\\]", "]")) == SAME_PUNCTUATION
    assert f"|(?<=[{marks}]{_H})|" in pattern  # the same set with one space
    assert len(SAME_PUNCTUATION) == len(set(SAME_PUNCTUATION)) == 38


@pytest.mark.parametrize("mark", SAME_PUNCTUATION)
def test_each_mid_line_punctuation_mark_alone_counts_before_the_mask_like_phrase(mark):
    assert _outfit(f"그는{mark}가면 같은 무표정"), mark
    assert _outfit(f"그는{mark} 가면 같은 무표정"), mark
    assert look.look_of(f"그는{mark}  가면 같은 반")["stated"] is False, mark  # two spaces: only at a line start


@pytest.mark.parametrize("mark", ["+", ">", "ㆍ", "—", "○", "▶", "~", "→"])
def test_other_marks_are_neither_bullets_nor_punctuation_before_the_mask_like_phrase(mark):
    assert look.look_of(f"{mark} 가면 같은 반")["stated"] is False, mark
    assert look.look_of(f"외모:\n{mark} 가면 같은 반")["stated"] is False, mark
    assert look.look_of(f"그는{mark}가면 같은 반")["stated"] is False, mark


# Inline middle dot (owner decision 2026-11-24): a · right after a Hangul syllable, written "·" or " · " (the two
# formats in project data), counts before 가면 같은 only when one space and a verified appearance head follow. The · is
# still not general punctuation, and still a bullet only at a line start.
INLINE_DOT_SEPARATORS = ["·", " · "]
INLINE_DOT_HEADS = ["무표정", "미소", "얼굴", "표정"]
INLINE_DOT_PARTICLES = ["에", "로", "에게"]


def test_the_inline_middle_dot_context_is_closed():
    """The separators and the heads, read from the entry, are exactly the pinned lists; · is not mid-line punctuation."""
    guard = r"((?:\(\?<![가-힣]+ ?· ?\))*)"
    found = re.findall(
        r"\(\?:\(\?:\(\?<=\[가-힣\]( ?· ?)\)" + guard + r"\|\(\?<=\[가-힣\]( ?· ?)\)" + guard + r"\)\(\?=가면"
        + re.escape(_H) + r"\?같은" + re.escape(_H) + r"\(\?:([가-힣|]+)\)\)\)",
        _same_pattern(),
    )
    assert len(found) == 1
    first, first_guards, second, second_guards, heads = found[0]
    assert [first, second] == INLINE_DOT_SEPARATORS
    for sep, guards in ((first, first_guards), (second, second_guards)):  # review R8 (F1): 에, 로, 에게 before the ·
        assert re.findall(r"\(\?<!([가-힣]+)( ?· ?)\)", guards) == [(w, sep) for w in INLINE_DOT_PARTICLES]
    assert heads.split("|") == INLINE_DOT_HEADS
    assert "·" not in "".join(SAME_PUNCTUATION)
    # the two separators, their 3 + 3 particle guards and the 18 line-start bullet forms
    assert _same_pattern().count("·") == 2 + 6 + 18


def test_the_mask_like_entry_starts_with_the_mask():
    """Audit 2026-11-24 (performance): the entry's 90 guards are tried only where 가면 starts. Same answers."""
    assert _same_pattern().startswith("(?=가면)(?<!")


@pytest.mark.parametrize("particle", INLINE_DOT_PARTICLES + ["으로"])
@pytest.mark.parametrize("sep", INLINE_DOT_SEPARATORS)
def test_a_locative_before_the_inline_middle_dot_is_the_verbal_mask(sep, particle):
    """Review R8 (F1): 에, 로 (also 으로) or 에게 right before the · is the verbal 가면, as with a space (O-5 reading 4)
    or a line break (H-3). The same word without the particle is the control."""
    word = {"에": "학교에", "로": "서울로", "에게": "친구에게", "으로": "집으로"}[particle]
    for head in INLINE_DOT_HEADS:
        assert look.look_of(f"{word}{sep}가면 같은 {head}")["stated"] is False, head
    assert _outfit(f"{word[:-len(particle)]}{sep}가면 같은 얼굴")


@pytest.mark.parametrize("gap", [" ", "\t", " ", "　"])
def test_each_horizontal_space_before_the_head_counts(gap):
    """Review R8 (F4): the gap between 같은 and the head is one horizontal space of the shared class, each tested."""
    for sep in INLINE_DOT_SEPARATORS:
        assert _outfit(f"냉정함{sep}가면 같은{gap}미소"), repr(gap)
        assert look.look_of(f"냉정함{sep}가면 같은{gap}{gap}미소")["stated"] is False, repr(gap)


@pytest.mark.parametrize(("gap", "counts"), [("", True), (" ", True), ("\t", True), ("  ", False), ("      ", False)])
def test_mask_and_like_are_written_together_or_with_one_space_after_an_inline_middle_dot(gap, counts):
    """Review R8 (F4): in the inline context 가면 and 같은 have no space or one; wider gaps do not count."""
    assert ("outfit" in look.look_of(f"냉정함·가면{gap}같은 미소")["categories"]) is counts


@pytest.mark.parametrize("text", ["냉정함·가면 같은 미소", "흑발·가면 같은 무표정"])
def test_the_owner_inline_middle_dot_examples_are_looks(text):
    assert _outfit(text)


@pytest.mark.parametrize(
    "text",
    ["거기·가면 같은 반 친구", "그러니까·가면 같은 반이잖아", "꿈에서·가면 같은 반 친구를 만난다", "학교에 가면·같은 반 친구가 있다"],
)
def test_the_owner_inline_middle_dot_verbal_examples_are_not_looks(text):
    assert look.look_of(text)["stated"] is False


@pytest.mark.parametrize("head", INLINE_DOT_HEADS)
@pytest.mark.parametrize("sep", INLINE_DOT_SEPARATORS)
def test_each_supported_separator_and_head_counts(sep, head):
    assert _outfit(f"냉정함{sep}가면 같은 {head}")
    assert _outfit(f"성격: 조용함, 냉정함{sep}가면 같은 {head}")
    assert look.look_of(f"냉정함{sep}가면 같은 반")["stated"] is False  # the same separator before a verbal phrase


@pytest.mark.parametrize("text", ["냉정함·가면 같은 미소를 짓는다", "냉정함·가면 같은 무표정한 얼굴", "냉정함·가면 같은 표정이다",
                                  "냉정함 · 가면 같은 얼굴로 웃는다", "냉정함·가면같은 미소"])
def test_an_inflected_head_still_counts(text):
    assert _outfit(text)


@pytest.mark.parametrize(
    "tail",
    ["반", "반 친구", "반이잖아", "사람", "얼음", "표지판", "미술관", "건물이 나온다", "시간에 도착한다", "반 친구의 얼굴", "기분이다"],
)
def test_no_other_word_is_appearance_evidence_after_an_inline_middle_dot(tail):
    """Only the four heads count, and only right after 같은 (a head later in the text does not)."""
    for sep in INLINE_DOT_SEPARATORS:
        assert look.look_of(f"냉정함{sep}가면 같은 {tail}")["stated"] is False, sep


@pytest.mark.parametrize(
    "sep",
    ["· ", " ·", "  ·  ", "  ·", "·  ", "\t·\t", " · ", "　·　", "ㆍ", "•", "-", "*", " - ", " • "],
)
def test_unsupported_separators_before_the_mask_like_phrase_are_not_looks(sep):
    assert look.look_of(f"냉정함{sep}가면 같은 미소")["stated"] is False, repr(sep)


@pytest.mark.parametrize(
    "text",
    [
        "냉정함·가면 같은  미소",  # two spaces before the head
        "냉정함·가면 같은미소",  # no space before the head
        "abc·가면 같은 미소",  # no Hangul syllable before the ·
        "그는 ·가면 같은 미소",
        "외모:·가면 같은 미소",
        "그러니까·학교 가면 같은 미소",  # a word between the · and 가면
        "학교에 가면·같은 미소",  # the · after 가면
    ],
)
def test_an_inline_middle_dot_counts_only_in_its_exact_form(text):
    assert look.look_of(text)["stated"] is False


@pytest.mark.parametrize("lead", ["", "외모:\n", "외모:\r", "외모:\r\n"])
def test_the_middle_dot_bullet_at_a_line_start_is_unchanged(lead):
    """At a line start · is still a bullet and needs no head (I-1): 가면 같은 반 there is read by the line-start rule."""
    assert _outfit(f"{lead}· 가면 같은 무표정")
    assert _outfit(f"{lead}·가면 같은 무표정")
    assert look.look_of(f"{lead}   · 가면 같은 무표정")["stated"] is False  # three spaces before the bullet


def test_no_exclusion_phrase_reaches_the_hidden_face_and_scene_mask():
    """Fix pass (N-1): every exclusion phrase is untouched by without_not_look (the guard's mask on the page)."""
    for entry in look.TERMS["lookExclusions"]:
        text = entry.get("ko", entry.get("en"))
        assert look.without_exclusions(text) != text, text
        assert look.without_not_look(text) == text, text
        assert look.without_not_look(text, keep_face=False) == text, text


def test_nothing_live_reads_the_step3_lists():
    """Deferred support code: only this module and the page read the Step 3 lists (M0)."""
    app = Path(__file__).parent.parent / "app"
    readers = sorted(
        str(p.relative_to(app))
        for p in app.rglob("*.py")
        if "rc3_step3_look" in p.read_text(encoding="utf-8") and p.name != "rc3_step3_look.py"
    )
    assert readers == []


def test_the_snapshot_is_exactly_what_the_generator_writes():
    """The documented check (``python -m scripts.generate_rc3_step3_look_snapshot --check``) as a test, so CI runs it:
    a new fixture or adversarial text, or a changed answer, pattern or digest, without regenerating fails here."""
    assert (FIXTURES / "rc3_step3_look_cases.json").read_text(encoding="utf-8") == render_snapshot()


def test_an_optional_particle_is_built_without_two_space_runs_in_a_row():
    """Audit 2026-11-24 (performance): "" among ``afterParticles`` means "no particle". The lookahead makes the
    particle group optional instead of writing two space runs in a row, which backtrack quadratically. Same answers;
    sheetLook.test.ts asserts the same strings."""
    sp = look.SP
    assert look.entry_pattern({"ko": "가면", "afterParticles": [""], "afterWords": ["쓴"]}) == f"(?<![가-힣])가면(?={sp}*(?:쓴))"
    assert look.entry_pattern({"ko": "가면", "afterWords": ["쓴"]}) == f"(?<![가-힣])가면(?={sp}*(?:쓴))"
    assert look.entry_pattern({"ko": "머리", "afterParticles": ["", "가"], "afterWords": ["긴"]}) == (
        f"(?<![가-힣])머리(?={sp}*(?:(?:가){sp}*)?(?:긴))"
    )
    assert look.entry_pattern({"ko": "머리", "afterParticles": ["가", "는"], "afterWords": ["긴"]}) == (
        f"(?<![가-힣])머리(?={sp}*(?:가|는){sp}*(?:긴))"
    )
    assert f"{sp}*(?:){sp}*" not in "\n".join(look.pattern_sources())


def test_a_long_run_of_spaces_after_a_bare_mask_is_read_in_linear_time():
    """Audit 2026-11-24: 가면 followed by 20,000 spaces took seconds (quadratic); it now takes milliseconds."""
    start = time.perf_counter()
    assert look.look_of("가면" + " " * 20000 + "x")["stated"] is False
    assert look.look_of("가면" + " " * 20000 + "쓴 남자")["categories"] == ["outfit"]
    assert time.perf_counter() - start < 2.0


# The adversarial regression dataset (audit 2026-11-24): separate from the acceptance fixtures. Only items whose
# answer comes from the owner (an example or an approved rule) are asserted; unreviewed items are reported, not tested.
ADVERSARIAL = json.loads((FIXTURES / "rc3_step3_look_adversarial.json").read_text(encoding="utf-8"))["items"]
ASSERTED_BASES = ("owner-example", "owner-rule")
UNREVIEWED_BASES = ("meaning-unreviewed", "real-text-unreviewed")


def test_the_adversarial_dataset_is_well_formed():
    ids = [x["id"] for x in ADVERSARIAL]
    assert len(ids) == len(set(ids)) and len({x["text"] for x in ADVERSARIAL}) == len(ADVERSARIAL)
    by_id = {x["id"]: x for x in ADVERSARIAL}
    assert {x["basis"] for x in ADVERSARIAL} <= set(ASSERTED_BASES + UNREVIEWED_BASES)
    groups = {x["group"] for x in ADVERSARIAL}
    assert len(groups) == 12
    for x in ADVERSARIAL:
        assert x["expected"] in (True, False, "ambiguous") and x["reason"] and x["source"], x["id"]
        assert (x["expected"] is True) == ("category" in x), x["id"]
        control = by_id[x["control"]]  # the adjacent control exists
        if x["basis"] in ASSERTED_BASES:  # and, for a reviewed item, answers differently (an unreviewed limitation's
            # control is the reviewed case its rule does read, e.g. 그의 가면 같은 미소 next to 마치 가면 같은 얼굴)
            assert (control["expected"], control.get("category")) != (x["expected"], x.get("category")), x["id"]
    for group in groups:  # every group has asserted looks and asserted non-looks
        asserted = [x for x in ADVERSARIAL if x["group"] == group and x["basis"] in ASSERTED_BASES]
        assert {x["expected"] for x in asserted} == {True, False}, group


@pytest.mark.parametrize("item", [x for x in ADVERSARIAL if x["basis"] in ASSERTED_BASES], ids=lambda x: x["id"])
def test_each_reviewed_adversarial_item(item):
    got = look.look_of(item["text"])
    assert got["stated"] is item["expected"], (item["text"], got)
    if item["expected"]:
        assert item["category"] in got["categories"], (item["text"], got)


# Review R9 (R9-2): every enumerated list word has its own behaviour case, so removing one fails a correctness test
# and not only the snapshot. The literal lists below are the owner-approved enumerations (O-5, fix pass B-1/B-2,
# second correction F-2, owner decision R9-1); a change to a list must change them too.
APPROVED_PARTICLES = ["가", "이", "은", "는", "을", "를", "의", "에", "와", "과", "도", "만", "로", "으로", "처럼", "에서", "에게", "까지", "랑", "이랑", "하고", "보다", "마저", "조차", "뿐", "부터", "한테", "밖에", "만큼", "이나", "이든"]
APPROVED_COPULAS = ["이다", "이고", "이며", "인", "임", "이었다", "이었고", "이었던", "이었으며", "이지만", "인데", "이라서", "이라", "이라는", "이던", "이면", "이에요", "이야", "이므로", "이니까", "이었지만", "이었는데", "이었음"]
APPROVED_VOWEL_COPULAS = ["다", "고", "며", "였다", "였고", "였던", "였으며", "지만", "던", "면", "예요", "야", "므로", "니까", "였지만", "였는데", "였음", "나", "든"]
APPROVED_PARTICLE_STACKS = ["까지도", "까지는", "까지만", "에서는", "에서도", "에서만", "에게는", "에게도", "에는", "에도", "에만", "와는", "과는", "와도", "과도", "로는", "으로는", "로도", "으로도", "만은", "만이", "만을", "하고는", "이랑은", "랑은", "이랑도", "랑도", "보다는", "보다도"]
APPROVED_COMPOUND_SUFFIXES = ["머리", "차림", "컷"]
APPROVED_STEM_ENDINGS = ["한", "하다", "하고", "하며", "하게", "하지만", "한데", "하던", "함", "해", "해서", "했다", "했고", "했던", "하면서", "하면서도", "하여", "해진", "해지고", "해졌다", "해져", "했지만", "했으며", "할", "하지", "하진", "하나", "하니", "하네", "하다고", "하여서", "할까", "해도", "해졌음", "했는데", "했으나", "했음"]
APPROVED_EN_VERB_BASES = ["mask", "coat", "cap", "cloak", "dress", "hood", "vest"]
APPROVED_EN_VERB_CONTEXT = ["his", "her", "their", "its", "my", "your", "our", "the", "a", "an", "every", "each", "this", "that", "these", "those", "him", "them", "it", "me", "us", "quickly", "slowly", "hurriedly", "carefully"]
# An exclusion phrase that alone would read as a look; and those that act only next to another look word (e.g. 검은
# 머리가 좋…, the accepted R1-T-60 limitation), which are pinned by the list only, not by a behaviour case.
EXCLUSIONS_THAT_ACT_ALONE = ["콧대가 높", "목이 마른", "체형 교정", "follow suit", "follows suit", "followed suit", "dress rehearsal", "dress rehearsals", "dress code", "tall tale", "tall tales", "pale imitation", "thin excuse", "hat trick", "robin hood", "wears many hats", "wear many hats", "wearing many hats", "cloaked in mystery", "cloaked in secrecy"]
EXCLUSIONS_THAT_ACT_ONLY_IN_CONTEXT = ["머리가 좋", "머리가 나쁘", "머리가 나쁜", "머리를 굴리", "머리를 굴려", "얼굴이 두껍", "얼굴이 두꺼", "눈이 높", "목이 마르", "마른하늘", "hair-trigger"]


def test_the_enumerated_lists_are_the_approved_ones():
    terms = look.TERMS
    assert terms["particles"] == APPROVED_PARTICLES
    assert terms["copulas"] == APPROVED_COPULAS
    assert terms["vowelCopulas"] == APPROVED_VOWEL_COPULAS
    assert terms["particleStacks"] == APPROVED_PARTICLE_STACKS
    assert terms["compoundSuffixes"] == APPROVED_COMPOUND_SUFFIXES
    assert terms["stemEndings"] == APPROVED_STEM_ENDINGS
    assert terms["enVerbBases"] == APPROVED_EN_VERB_BASES
    assert terms["enVerbContext"] == APPROVED_EN_VERB_CONTEXT
    exclusions = [e.get("ko", e.get("en")) for e in terms["lookExclusions"]]
    assert sorted(exclusions) == sorted(EXCLUSIONS_THAT_ACT_ALONE + EXCLUSIONS_THAT_ACT_ONLY_IN_CONTEXT)


@pytest.mark.parametrize("form", APPROVED_PARTICLES + APPROVED_PARTICLE_STACKS + APPROVED_COPULAS)
def test_each_listed_particle_stack_and_copula_ends_a_look_word(form):
    assert "identity" in look.look_of(f"그녀는 흑발{form} 소녀")["categories"], form
    assert look.look_of(f"그녀는 흑발{form}뷁 소녀")["stated"] is False, form  # more Hangul: another word


@pytest.mark.parametrize("form", APPROVED_VOWEL_COPULAS)
def test_each_vowel_copula_follows_only_a_vowel(form):
    assert "identity" in look.look_of(f"그는 대머리{form} 소년")["categories"], form
    assert look.look_of(f"그녀는 흑발{form} 소녀")["stated"] is False, form  # 흑발 ends in a consonant (B-1)


@pytest.mark.parametrize("ending", APPROVED_STEM_ENDINGS)
def test_each_stem_ending_follows_a_stem(ending):
    assert "build" in look.look_of(f"그녀는 날씬{ending} 소녀")["categories"], ending
    assert look.look_of(f"그녀는 날씬{ending}뷁 소녀")["stated"] is False, ending


@pytest.mark.parametrize(("text", "category"), [("단발머리 소녀", "identity"), ("정장차림의 남자", "outfit"), ("단발컷 소녀", "identity")])
def test_each_compound_suffix_joins_a_look_word(text, category):
    assert category in look.look_of(text)["categories"]
    assert look.look_of("단발성 출연")["stated"] is False  # not an approved suffix


@pytest.mark.parametrize(("base", "form"), [("mask", "masks"), ("coat", "coats"), ("cap", "caps"), ("cloak", "cloaks"), ("dress", "dressed"), ("hood", "hoods"), ("vest", "vests")])
def test_each_verb_base_form_before_a_verb_context_word_is_a_verb(base, form):
    assert look.look_of(f"he {form} his")["stated"] is False, form
    assert look.look_of(f"{form} on the hook")["categories"] == ["outfit"], form


@pytest.mark.parametrize("word", APPROVED_EN_VERB_CONTEXT)
def test_each_verb_context_word_makes_a_verb_base_form_a_verb(word):
    assert look.look_of(f"she masks {word}")["stated"] is False, word
    assert look.look_of("she wears masks")["categories"] == ["outfit"]


@pytest.mark.parametrize("phrase", EXCLUSIONS_THAT_ACT_ALONE)
def test_each_exclusion_that_acts_alone_removes_its_phrase(phrase):
    assert look.look_of(phrase)["stated"] is False, phrase
    assert any(rx.search(look.without_not_look(phrase)) for rx in look._LOOK.values()), phrase  # a look without it


def test_the_stem_ending_hago_is_not_only_the_particle_hago():
    """Review R10 (R10-1): 날씬하고 is reached by the ending 하고 and by the particle 하고; 날씬하고도 only by the ending
    (하고 + 도). 하면서도 is the same as 하면서 + 도, so removing it changes no answer (documented, not testable)."""
    assert look.look_of("그녀는 날씬하고도 우아하다")["categories"] == ["build"]


def test_the_exclusion_mok_i_mareu_acts_in_a_short_context():
    """Review R10 (R10-1): 목이 마르 (thirsty) acts before 고; the other in-context exclusions act only after a colour or
    size word (검은 머리가 좋다), the accepted R1-T-60 limitation, so they stay pinned by the list only. 마른하늘 changes
    no answer under the O-5 right boundary (documented)."""
    assert look.look_of("목이 마르고 배가 고프다")["stated"] is False
    assert any(rx.search(look.without_not_look("목이 마르고 배가 고프다")) for rx in look._LOOK.values())


@pytest.mark.parametrize("word", ["학교에", "서울로", "친구에게"])
def test_a_locative_and_two_spaces_still_rule_out_a_bare_mask(word):
    """The bare-가면 guards cover one and two spaces after 에, 로 and 에게 (B-5)."""
    assert look.look_of(f"{word}  가면.")["stated"] is False
    assert look.look_of("상징은  가면.")["categories"] == ["outfit"]


def test_the_mask_like_entry_needs_the_whole_word_gateun():
    """가면 같이 (together) is not 가면 같은 (like a mask)."""
    assert look.look_of("가면 같이 놀자")["stated"] is False
    assert look.look_of("가면 같은 무표정")["categories"] == ["outfit"]


# Owner decision R9-1 (2026-11-24): Option A′ without 했었다. The forms added to the lists; each is read in a sentence
# that states a look, and gives no look when the look word is swapped for a word that is not one (the control). The
# parametrized cases above add the rule frame (흑발{form} 소녀) and the more-Hangul control (흑발{form}뷁).
R9_1_PARTICLES = ["마저", "조차", "뿐", "부터", "한테", "밖에", "만큼", "이나", "이든"]
R9_1_COPULAS = ["이지만", "인데", "이라서", "이라", "이라는", "이던", "이면", "이에요", "이야", "이므로", "이니까", "이었지만", "이었는데", "이었음"]
R9_1_VOWEL_COPULAS = ["지만", "던", "면", "예요", "야", "므로", "니까", "였지만", "였는데", "였음", "나", "든"]
R9_1_STEM_ENDINGS = ["하지", "하진", "하나", "하니", "하네", "하다고", "하여서", "할까", "해도", "해졌음", "했는데", "했으나", "했음"]
R9_1_JALSAENG_ENDINGS = ["겼음", "겼었다", "기진", "기지", "겼네", "겼다는", "겼으나"]
# (form, a sentence that states a look, its category, the control sentence: no look by meaning either; review R11 O-1)
R9_1_PROSE = [
    ("마저", "그녀는 흉터마저 아름다웠다", "identity", "그녀는 목소리마저 아름다웠다"),
    ("조차", "그의 흉터조차 멋있어 보였다", "identity", "그의 실수조차 멋있어 보였다"),
    ("뿐", "그녀에게 남은 것은 흉터뿐.", "identity", "그녀에게 남은 것은 추억뿐."),
    ("부터", "그는 금발부터 시선을 끌었다", "identity", "그는 목소리부터 시선을 끌었다"),
    ("한테", "그 대머리한테 길을 물었다", "identity", "그 아저씨한테 길을 물었다"),
    ("밖에", "그의 팔에는 흉터밖에 없었다", "identity", "그의 방에는 책밖에 없었다"),
    ("만큼", "그녀의 흑발만큼 검은 밤이었다", "identity", "그녀의 마음만큼 검은 밤이었다"),
    ("이나", "그의 머리는 거의 백발이나 다름없었다", "identity", "그의 말은 거의 협박이나 다름없었다"),
    ("이든", "그녀는 백발이든 뭐든 개의치 않고 당당했다", "identity", "그녀는 가난이든 뭐든 개의치 않고 당당했다"),
    ("이지만", "그녀는 흑발이지만 성격은 밝다", "identity", "그녀는 학생이지만 성격은 밝다"),
    ("인데", "그녀는 금발인데 성격은 차갑다", "identity", "그녀는 학생인데 성격은 차갑다"),
    ("이라서", "그는 백발이라서 사람들이 자주 쳐다본다", "identity", "그는 선생이라서 사람들이 자주 쳐다본다"),
    ("이라", "그는 백발이라 사람들이 자주 쳐다본다", "identity", "그는 선생이라 사람들이 자주 쳐다본다"),
    ("이라는", "그녀가 금발이라는 소문이 돌았다", "identity", "그녀가 학생이라는 소문이 돌았다"),
    ("이던", "흑발이던 그녀가 회사를 그만두었다", "identity", "학생이던 그녀가 회사를 그만두었다"),
    ("이면", "백발이면 어때, 그녀는 여전히 당당하다", "identity", "평민이면 어때, 그녀는 여전히 당당하다"),
    ("이에요", "제 동생은 금발이에요.", "identity", "제 동생은 학생이에요."),
    ("이야", "내 동생은 금발이야.", "identity", "내 동생은 학생이야."),
    ("이므로", "그는 백발이므로 사람들이 자주 쳐다본다", "identity", "그는 반장이므로 사람들이 자주 쳐다본다"),
    ("이니까", "그는 백발이니까 금방 찾을 거야", "identity", "그는 반장이니까 금방 찾을 거야"),
    ("이었지만", "그녀는 원래 흑발이었지만 지금은 아니다", "identity", "그녀는 원래 학생이었지만 지금은 아니다"),
    ("이었는데", "그는 어릴 때 금발이었는데 지금은 어두워졌다", "identity", "그는 어릴 때 반장이었는데 지금은 조용해졌다"),
    ("이었음", "그는 그때 이미 백발이었음.", "identity", "그는 그때 이미 반장이었음."),
    ("지만", "그녀는 미녀지만 성격이 나쁘다", "face", "그녀는 의사지만 성격이 나쁘다"),
    ("던", "대머리던 그가 회사를 그만두었다", "identity", "가수던 그가 회사를 그만두었다"),
    ("면", "대머리면 어때, 그는 여전히 당당하다", "identity", "외톨이면 어때, 그는 여전히 당당하다"),
    ("예요", "우리 아빠는 대머리예요.", "identity", "우리 아빠는 의사예요."),
    ("야", "우리 아빠는 대머리야.", "identity", "우리 아빠는 의사야."),
    ("므로", "그는 대머리므로 사람들이 자주 쳐다본다", "identity", "그는 가수므로 사람들이 자주 쳐다본다"),
    ("니까", "그는 대머리니까 금방 찾을 거야", "identity", "그는 가수니까 금방 찾을 거야"),
    ("였지만", "그는 한때 대머리였지만 지금은 아니다", "identity", "그는 한때 가수였지만 지금은 아니다"),
    ("였는데", "그는 대머리였는데 아무도 몰랐다", "identity", "그는 가수였는데 아무도 몰랐다"),
    ("였음", "그는 그때 이미 대머리였음.", "identity", "그는 그때 이미 가수였음."),
    ("나", "그는 거의 대머리나 다름없었다", "identity", "그는 거의 가수나 다름없었다"),
    ("든", "그는 대머리든 뭐든 개의치 않고 당당했다", "identity", "그는 외톨이든 뭐든 개의치 않고 당당했다"),
    ("하지", "그녀는 날씬하지 않다", "build", "그녀는 조용하지 않다"),
    ("하진", "그는 날씬하진 않지만 성실했다", "build", "그는 조용하진 않지만 성실했다"),
    ("하나", "그녀는 날씬하나 힘이 세다", "build", "그녀는 조용하나 힘이 세다"),
    ("하니", "그는 창백하니 어디가 아픈 듯했다", "skin", "그는 조용하니 어디가 아픈 듯했다"),
    ("하네", "너 오늘 창백하네.", "skin", "너 오늘 조용하네."),
    ("하다고", "다들 그녀가 날씬하다고 했다", "build", "다들 그녀가 조용하다고 했다"),
    ("하여서", "그녀는 날씬하여서 옷맵시가 좋았다", "build", "그녀는 조용하여서 눈치가 빨랐다"),
    ("할까", "누가 그녀만큼 날씬할까.", "build", "누가 그녀만큼 조용할까."),
    ("해도", "그는 날씬해도 힘이 셌다", "build", "그는 조용해도 힘이 셌다"),
    ("해졌음", "그는 갑자기 창백해졌음.", "skin", "그는 갑자기 조용해졌음."),
    ("했는데", "그는 원래 날씬했는데 살이 쪘다", "build", "그는 원래 조용했는데 말이 많아졌다"),
    ("했으나", "그녀는 날씬했으나 힘이 셌다", "build", "그녀는 조용했으나 힘이 셌다"),
    ("했음", "그는 몹시 창백했음.", "skin", "그는 몹시 조용했음."),
    ("겼음", "그는 잘생겼음.", "face", "그는 문제가 생겼음."),
    ("겼었다", "그는 젊을 때 잘생겼었다", "face", "그는 젊을 때 문제가 생겼었다"),
    ("기진", "그는 잘생기진 않았지만 매력이 있었다", "face", "문제가 생기진 않았지만 걱정이 있었다"),
    ("기지", "그는 잘생기지 않았다", "face", "문제가 생기지 않았다"),
    ("겼네", "와, 진짜 잘생겼네.", "face", "와, 진짜 문제가 생겼네."),
    ("겼다는", "그가 잘생겼다는 소문이 돌았다", "face", "문제가 생겼다는 소문이 돌았다"),
    ("겼으나", "그는 잘생겼으나 성격이 나빴다", "face", "문제가 생겼으나 곧 풀렸다"),
]
# Left out by the owner: the stem ending 했었다 (곱슬했었다 is an R4 probe whose label awaits a separate review) and,
# after a vowel, 라, 라서 and 라는 (they would read the verb 모자라다 as 모자, a hat). By meaning these texts state a look;
# they are known misses, and adding one of the forms makes its case pass, which fails the run (strict).
R9_1_LEFT_OUT = [("곱슬했었다", "identity"), ("그는 원래 날씬했었다", "build"), ("그는 대머리라서 슬펐다", "identity"),
                 ("그녀는 미녀라 인기가 많았다", "face"), ("그가 대머리라는 소문이 돌았다", "identity")]


def test_the_r9_1_forms_are_the_approved_additions():
    assert APPROVED_PARTICLES[-9:] == R9_1_PARTICLES
    assert APPROVED_COPULAS[-14:] == R9_1_COPULAS
    assert APPROVED_VOWEL_COPULAS[-12:] == R9_1_VOWEL_COPULAS
    assert APPROVED_STEM_ENDINGS[-13:] == R9_1_STEM_ENDINGS
    jalsaeng = [e for e in look.TERMS["look"]["face"]["entries"] if e.get("ko") == "잘생"]
    assert len(jalsaeng) == 1
    assert jalsaeng[0]["endings"] == ["긴", "겼다", "겼고", "겼던", "겨서", "겼으며", "겼지만", "기고", "겨", "겼는데", "김", "긴데", "겼어"] + R9_1_JALSAENG_ENDINGS
    assert "했었다" not in look.TERMS["stemEndings"]
    assert not {"라", "라서", "라는"} & set(look.TERMS["vowelCopulas"])
    forms = R9_1_PARTICLES + R9_1_COPULAS + R9_1_VOWEL_COPULAS + R9_1_STEM_ENDINGS + R9_1_JALSAENG_ENDINGS
    assert [row[0] for row in R9_1_PROSE] == forms  # one sentence per added form


@pytest.mark.parametrize(("form", "text", "category", "control"), R9_1_PROSE, ids=[row[0] for row in R9_1_PROSE])
def test_each_r9_1_form_reads_a_look_in_prose_and_none_without_the_look_word(form, text, category, control):
    assert form in text
    assert look.look_of(text)["categories"] == [category], text
    assert look.look_of(control)["stated"] is False, control


@pytest.mark.parametrize("ending", R9_1_JALSAENG_ENDINGS)
def test_each_r9_1_jalsaeng_ending_needs_the_stem_and_the_end_of_the_word(ending):
    assert look.look_of(f"그는 잘생{ending} 사람")["categories"] == ["face"], ending
    assert look.look_of(f"그는 잘생{ending}뷁 사람")["stated"] is False, ending
    assert look.look_of(f"문제가 생{ending} 사람")["stated"] is False, ending  # 생기다 without 잘


@pytest.mark.parametrize("ending", R9_1_STEM_ENDINGS)
def test_each_r9_1_stem_ending_follows_only_a_look_stem(ending):
    assert look.look_of(f"그녀는 조용{ending} 소녀")["stated"] is False, ending  # 조용 is not a look stem


@pytest.mark.parametrize("form", R9_1_PARTICLES + R9_1_COPULAS)
def test_each_r9_1_particle_and_copula_needs_a_look_word_before_it(form):
    assert look.look_of(f"그녀는 학생{form} 소녀")["stated"] is False, form


@pytest.mark.parametrize("form", R9_1_VOWEL_COPULAS)
def test_each_r9_1_vowel_copula_needs_a_look_word_before_it(form):
    assert look.look_of(f"그는 가수{form} 소년")["stated"] is False, form


@pytest.mark.parametrize(("text", "category"), [("금발인데", "identity"), ("흑발이지만", "identity"), ("흉터조차", "identity"),
                                                ("날씬하지 않다", "build"), ("잘생겼었다", "face"), ("미녀지만", "face"),
                                                ("창백했음", "skin"), ("대머리였지만", "identity"), ("대머리예요", "identity")])
def test_the_owner_r9_1_examples_read_a_look(text, category):
    assert look.look_of(text)["categories"] == [category]


@pytest.mark.parametrize("text", ["돈이 모자라서 못 샀다", "모자라는 사람", "잠이 모자라 피곤하다", "일손이 모자랐다", "모자라던 잠"])
def test_the_verb_mojara_is_not_a_hat(text):
    assert look.look_of(text)["stated"] is False


@pytest.mark.parametrize("text", ["학교 가면같은 반 친구를 만났다", "시장 가면같은 가게가 많다"])
def test_gateun_is_not_a_particle(text):
    """같은 was never proposed as a particle: as one, it would read 가면같은 after a place (the verbal 가면) as a mask."""
    assert look.look_of(text)["stated"] is False


def test_the_redundant_r9_1_forms_read_as_before():
    """해도 is 해 + the particle 도 and 겼다는 is 겼다 + the particle 는: both forms were read before R9-1. Removing either
    from the lists changes no answer on natural text; only ungrammatical strings such as 날씬해도는 or 잘생겼다는가 would
    differ, so no grammatical case can tell them apart (documented, pinned by the list only; review R11 m-5). R9-1
    makes the older 하지만 the same as 하지 + the particle 만 in the same way."""
    assert look.look_of("그는 날씬해도 힘이 셌다")["categories"] == ["build"]
    assert look.look_of("그가 잘생겼다는 소문")["categories"] == ["face"]
    assert look.look_of("그녀는 날씬하지만 강하다")["categories"] == ["build"]


@pytest.mark.parametrize(("text", "category"), R9_1_LEFT_OUT)
@pytest.mark.xfail(strict=True, reason="known miss: owner decision R9-1 left out 했었다 and, after a vowel, 라, 라서 and 라는")
def test_the_forms_left_out_by_r9_1_stay_known_misses(text, category):
    assert category in look.look_of(text)["categories"]
