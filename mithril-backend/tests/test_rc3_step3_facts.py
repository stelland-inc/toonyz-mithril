"""Step 3 M1 (S3-101): the fact model. Each rule of the Step 3 proposal's sections 4.3 and 5.3, and M1's two fact criteria:

- a design fact written by a model is refused;
- a story fact without a findable quote is stored as a suggestion.

The story texts are the recorded ones of S3-008 (``rc3_step3_regression/recorded_2026-11-20.json``), read only.
"""

from __future__ import annotations

import copy
import json
import random
import unicodedata
from pathlib import Path

import pytest

from app.core import rc3_bible_bindings
from app.core import rc3_step3_facts as facts
from app.core.rc3_step3_facts import FactError

RECORDED = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_step3_regression" / "recorded_2026-11-20.json").read_text(encoding="utf-8")
)
STORY = RECORDED["run1"]["paragraphs"]
EP = "ep1"
AT = "2026-11-25T09:00:00Z"
LATER = "2026-11-25T10:00:00Z"
OWNER = "owner:u1"
MODEL = "model:proposal"
READ = "read:sheet.png"
SCRIPT = "script:m1_from_glossary"

GREY = {"ko": "은발에 가까운 아름다운 회색 머리", "en": "grey hair, close to silver"}
GREY_QUOTE = "은발에 가까운 아름다운 회색 머리"
BLACK = {"ko": "검은 머리", "en": "black hair"}
SHORT_STORY = [
    {"id": "P0001", "text": "미라는 검은 머리를\n묶었다."},
    {"id": "P0002", "text": "창밖에 비가 왔다. 미라의 갈색 머리가 젖었다."},
    {"id": "P0003", "text": "창밖에 비가 왔다."},
]


def code(call, *args, **kwargs) -> str:
    with pytest.raises(FactError) as caught:
        call(*args, **kwargs)
    return caught.value.code


def story_fact(text=None, quote="검은 머리", paragraph="P0001", by=MODEL, paragraphs=None):
    return facts.source(text or BLACK, quote=quote, paragraph=paragraph, episode=EP,
                        paragraphs=paragraphs or SHORT_STORY, by=by, at=AT)


def brown_fact():
    return story_fact({"ko": "갈색 머리", "en": "brown hair"}, "갈색 머리", "P0002")


# --- who writes ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("by", "kind"),
    [
        (OWNER, "owner"), (MODEL, "model"), (READ, "read"), (SCRIPT, "script"), ("model:a:b", "model"),
        ("owner:", "unknown"), ("owner: ", "unknown"), ("owner", "unknown"), ("u1", "unknown"), ("Owner:u1", "unknown"),
        ("admin:u1", "unknown"), ("owner:\ud800", "unknown"), ("owner:\u200b", "unknown"), ("", "unknown"), (None, "unknown"), (7, "unknown"), (["owner:u1"], "unknown"),
    ],
)
def test_who_wrote_a_fact(by, kind):
    assert facts.writer_kind(by) == kind


def test_a_writer_is_a_string_and_nothing_that_only_reads_like_one():
    class Looks:
        def __str__(self):
            return OWNER

    assert facts.writer_kind(Looks()) == "unknown"
    assert code(facts.design, BLACK, by=Looks(), at=AT) == "DESIGN_BY_PERSON"


def test_the_owner_is_written_as_the_rooms_owner_rule_writes_them():
    assert facts.writer_kind(rc3_bible_bindings.owner_actor("u1")) == facts.OWNER
    assert rc3_bible_bindings.owner_actor("u1") == OWNER


@pytest.mark.parametrize("by", [MODEL, READ, SCRIPT, "u1", "owner:", None])
def test_a_design_fact_by_anything_but_a_person_is_refused(by):
    """M1's free acceptance: a design fact written by a model is refused."""
    assert code(facts.design, BLACK, by=by, at=AT) == "DESIGN_BY_PERSON"


def test_a_design_fact_says_who_and_when_and_what_suggested_it():
    fact = facts.design(BLACK, by=OWNER, at=AT, suggested_by=MODEL)
    assert (fact["origin"], fact["text"], fact["by"], fact["at"], fact["suggestedBy"]) == (
        "design", BLACK, OWNER, AT, MODEL)
    assert facts.design(BLACK, by=OWNER, at=AT)["suggestedBy"] is None
    assert code(facts.design, BLACK, by=OWNER, at=AT, suggested_by="someone") == "WRITER"


@pytest.mark.parametrize("by", [OWNER, MODEL, READ, SCRIPT])
def test_every_known_writer_may_suggest(by):
    fact = facts.suggested(BLACK, by=by, at=AT)
    assert (fact["origin"], fact["by"], fact["unverified"]) == ("suggested", by, None)


@pytest.mark.parametrize("by", ["u1", "", None, "model:"])
def test_a_suggestion_says_what_suggested_it(by):
    assert code(facts.suggested, BLACK, by=by, at=AT) == "WRITER"


@pytest.mark.parametrize("by", [READ, SCRIPT])
def test_a_picture_read_and_a_script_never_write_a_story_fact(by):
    """Even with a quote that is in the text: a value read from a picture, or made from old data, is a suggestion."""
    assert code(story_fact, by=by) == "SUGGESTION_ONLY"


@pytest.mark.parametrize("at", ["2026-11-25T09:00:00Z", "2026-11-25T18:00:00+09:00", "2026-11-25T09:00:00.123456+00:00"])
def test_a_moment_is_written_with_its_time_zone(at):
    assert facts.is_time(at) and facts.suggested(BLACK, by=MODEL, at=at)["at"] == at
    for odd in (f"{at} ", f"{at}\n", f"{at}:30", f" {at}", at.replace("T", " "), at.replace("-", "", 2)):
        assert not facts.is_time(odd), odd


@pytest.mark.parametrize("at", ["", "  ", None, 5, "yesterday", "2026-11-25", "2026-11-25T09:00:00", ["2026"],
                                "2026-11-25\ud80010:00:00+00:00", "2026-11-25 09:00:00Z", "20261125T090000Z", "2026-W48-3T09:00:00Z",
                                "2026-13-25T09:00:00Z", "2026-11-25T09:00:00Z\n", "２026-11-25T09:00:00Z"])
def test_a_fact_says_when(at):
    assert code(facts.design, BLACK, by=OWNER, at=at) == "AT"
    assert code(facts.suggested, BLACK, by=MODEL, at=at) == "AT"
    assert code(facts.source, BLACK, quote="검은 머리", paragraph="P0001", episode=EP, paragraphs=SHORT_STORY, by=MODEL,
                at=at) == "AT"


@pytest.mark.parametrize("text", [None, {}, "검은 머리", {"ko": " "}, {"ko": "", "en": ""}, {"ko": 1}, {"jp": "黒"},
                                  {"ko": "검은", "jp": "黒"}, {"ko": "검은", "en": None}, {"ko": "\ud83d"},
                                  {"ko": "\u200b"}, {"ko": "\u3164 \u2800"}, {"ko": "\x00"}, {"ko": "검은", "en": "\u200b"}])
def test_a_fact_has_a_text_in_korean_or_english(text):
    assert code(facts.suggested, text, by=MODEL, at=AT) == "TEXT"


def test_a_blank_language_is_left_out_and_ends_are_trimmed():
    assert facts.suggested({"ko": " 검은 머리 ", "en": " "}, by=MODEL, at=AT)["text"] == {"ko": "검은 머리"}
    assert facts.suggested({"en": "black hair"}, by=MODEL, at=AT)["text"] == {"en": "black hair"}


def test_not_known_holds_nothing():
    assert facts.unknown() == {
        "text": None, "origin": "unknown", "evidence": None, "by": None, "at": None, "suggestedBy": None,
        "unverified": None, "override": None, "others": [],
    }


# --- the quote -----------------------------------------------------------------------------------


def test_a_story_fact_carries_the_quote_found_in_the_recorded_text():
    fact = facts.source(GREY, quote=GREY_QUOTE, paragraph="P0006", episode=EP, paragraphs=STORY, by=MODEL, at=AT)
    paragraph = next(p for p in STORY if p["id"] == "P0006")
    assert fact["origin"] == "source" and fact["unverified"] is None
    assert fact["evidence"] == {
        "episode": EP, "paragraph": "P0006", "quote": GREY_QUOTE,
        "fingerprint": facts.paragraph_fingerprint(paragraph["text"]),
    }


def test_a_story_fact_without_a_findable_quote_is_stored_as_a_suggestion():
    """M1's free acceptance. The phrase is the recorded glossary's description of 은호, which shortens the story's
    sentence ("은발에 가까운 아름다운 회색 머리가"), so it is not a quote of the story."""
    claim = "은발에 가까운 회색 머리"
    assert not any(claim in p["text"] for p in STORY)
    fact = facts.source({"ko": claim}, quote=claim, paragraph="P0006", episode=EP, paragraphs=STORY, by=MODEL, at=AT)
    assert fact["origin"] == "suggested" and fact["evidence"] is None
    assert fact["text"] == {"ko": claim} and fact["by"] == MODEL
    assert fact["unverified"] == {"code": "QUOTE_NOT_FOUND", "episode": EP, "paragraph": "P0006", "quote": claim}
    assert facts.value(fact) is None


def test_the_owners_own_quote_is_checked_too():
    assert story_fact(by=OWNER)["origin"] == "source"
    assert story_fact(quote="금발", by=OWNER)["origin"] == "suggested"


@pytest.mark.parametrize("quote", ["", "  \n ", None, 12, ["검은 머리"], ".", "…", "\u200b", "\ud83d", "\u3164", "\u115f"])
def test_no_quote_is_no_story_fact(quote):
    fact = story_fact(quote=quote)
    assert fact["origin"] == "suggested" and fact["unverified"]["code"] == "QUOTE_MISSING"
    assert fact["unverified"]["quote"] in ("", quote) and facts.errors(fact) == []
    shown = [{"id": "P0001", "text": f"a {quote}"}]
    assert facts.check_quote(quote, "P0001", EP, shown if quote != "\ud83d" else SHORT_STORY) == (None, "QUOTE_MISSING")


@pytest.mark.parametrize("paragraph", [None, 4, ["P0001"], "P0001, P0002", "P0001-P0009", "1"])
def test_a_claim_with_no_readable_paragraph_is_stored_without_one(paragraph):
    fact = story_fact(quote="금발", paragraph=paragraph)
    assert fact["unverified"]["paragraph"] == "" and facts.errors(fact) == []


def test_a_quote_is_stored_without_the_spaces_around_it():
    assert story_fact(quote=" 검은 머리\n")["evidence"]["quote"] == "검은 머리"
    assert story_fact(quote=" 금발\n")["unverified"]["quote"] == "금발"


def test_the_quote_keeps_the_paragraph_it_claims_when_it_is_there():
    evidence, why = facts.check_quote("창밖에 비가 왔다.", "P0003", EP, SHORT_STORY)
    assert why is None and evidence["paragraph"] == "P0003"


def test_a_quote_from_exactly_one_other_paragraph_is_kept_with_that_paragraph():
    for claimed in ("P0001", "P9999", "", None):
        evidence, why = facts.check_quote("갈색 머리", claimed, EP, SHORT_STORY)
        assert why is None and evidence["paragraph"] == "P0002"
        assert evidence["fingerprint"] == facts.paragraph_fingerprint(SHORT_STORY[1]["text"])


def test_a_quote_in_several_other_paragraphs_is_not_guessed():
    assert facts.check_quote("창밖에 비가 왔다.", "P0001", EP, SHORT_STORY) == (None, "QUOTE_PARAGRAPH_UNCLEAR")
    fact = story_fact({"ko": "비"}, quote="창밖에 비가 왔다.", paragraph="P0001")
    assert fact["unverified"]["code"] == "QUOTE_PARAGRAPH_UNCLEAR" and facts.errors(fact) == []


def test_spaces_line_breaks_and_the_unicode_form_do_not_hide_a_quote():
    for quote in ("검은 머리를 묶었다.", " 검은  머리를\n묶었다. ", unicodedata.normalize("NFD", "검은 머리를 묶었다.")):
        evidence, why = facts.check_quote(quote, "P0001", EP, SHORT_STORY)
        assert why is None and evidence["paragraph"] == "P0001"
    decomposed = [{"id": "P0001", "text": unicodedata.normalize("NFD", SHORT_STORY[0]["text"])}]
    assert facts.check_quote("검은 머리를 묶었다.", "P0001", EP, decomposed)[0]["paragraph"] == "P0001"


@pytest.mark.parametrize("quote", ["검은머리를 묶었다.", "검은 머리를 묶었다!", "검은 머리를 묶는다.", "묶었다. 창밖에"])
def test_nothing_else_is_forgiven(quote):
    """A word joined or changed, other punctuation, and a quote that runs over two paragraphs are not in the text."""
    assert facts.check_quote(quote, "P0001", EP, SHORT_STORY) == (None, "QUOTE_NOT_FOUND")


def test_only_the_text_given_is_looked_at():
    """The recorded text has Step 1's IDs written into it, so words with a name in them are found only as they stand
    there. Which text an episode's is, is the caller's (an open decision of the M1 plan)."""
    assert facts.check_quote("C_NARIN_CHILD의 원피스가", "P0004", EP, STORY)[1] is None
    assert facts.check_quote("나린의 원피스가", "P0004", EP, STORY) == (None, "QUOTE_NOT_FOUND")
    assert facts.check_quote("검은 머리", "P0001", EP, []) == (None, "QUOTE_NOT_FOUND")


@pytest.mark.parametrize(
    "paragraphs",
    [[{"text": "검은 머리"}], [{"id": "P0001"}], [{"id": "P0001", "text": None}], [{"id": 1, "text": "검은 머리"}], ["검은 머리"],
     [{"id": "1", "text": "검은 머리"}], [{"id": "P0001", "text": "a"}, {"id": "P0001", "text": "b"}], [None],
     [{"id": ["P0001"], "text": "a"}], [{"id": "P0001x", "text": "a"}],
     [{"id": "P" + "9" * 5000, "text": "a"}], [{"id": "P0001", "text": "a\ud83d"}], None, 3, {"P0001": "a"}])
def test_a_text_that_is_no_list_of_numbered_paragraphs_is_refused(paragraphs):
    """So a reference is never made to a paragraph that cannot be found again."""
    assert code(facts.check_quote, "검은 머리", "P0001", EP, paragraphs) == "PARAGRAPHS"


def test_a_story_fact_names_its_episode():
    for episode in ("", " ", None, "ep1,ep2", "ep 1", ["ep1"], "ep1\n"):
        assert code(facts.source, BLACK, quote="검은 머리", paragraph="P0001", episode=episode, paragraphs=SHORT_STORY,
                    by=MODEL, at=AT) == "EPISODE"


def test_a_paragraph_is_known_by_its_words():
    a = facts.paragraph_fingerprint("미라는 검은 머리를\n묶었다.")
    assert len(a) == 64 and a == facts.paragraph_fingerprint(unicodedata.normalize("NFD", " 미라는 검은  머리를 묶었다.\n"))
    assert a != facts.paragraph_fingerprint("미라는 갈색 머리를 묶었다.")


# --- the owner reviews a suggestion --------------------------------------------------------------


def test_an_accepted_suggestion_is_the_owners_design_and_says_what_suggested_it():
    first = facts.suggested(BLACK, by=MODEL, at=AT)
    fact = facts.accept(first, by=OWNER, at=LATER)
    assert {**fact, "others": []} == facts.design(BLACK, by=OWNER, at=LATER, suggested_by=MODEL)
    (kept,) = fact["others"]
    assert (kept["kind"], kept["by"], kept["at"], kept["settled"]) == ("accepted", OWNER, LATER, True)
    assert (kept["value"]["text"], kept["value"]["by"], kept["value"]["at"]) == (BLACK, MODEL, AT)
    assert facts.value(fact) == BLACK


def test_an_edited_suggestion_is_the_owners_text_and_the_first_text_is_kept():
    first = facts.suggested(BLACK, by=MODEL, at=AT)
    fact = facts.accept(first, by=OWNER, at=LATER, text={"ko": "짙은 갈색 머리"})
    assert fact["origin"] == "design" and fact["text"] == {"ko": "짙은 갈색 머리"} and fact["suggestedBy"] == MODEL
    (kept,) = fact["others"]
    assert (kept["kind"], kept["by"], kept["at"], kept["settled"]) == ("edited", OWNER, LATER, True)
    assert kept["value"]["text"] == BLACK and kept["value"]["by"] == MODEL
    assert facts.accept(first, by=OWNER, at=LATER, text=dict(BLACK))["others"][0]["kind"] == "accepted"


@pytest.mark.parametrize(
    ("suggestion", "words"),
    [({"ko": "검은 머리"}, {"ko": "검은 머리", "en": "jet-black hair"}), (BLACK, {"ko": "검은 머리"}),
     (BLACK, {"ko": "검은  머리", "en": "black hair"})])
def test_what_the_owner_writes_is_what_is_stored(suggestion, words):
    """N1 of the review: a text that says the same in the language they share was replaced by the model's."""
    fact = facts.accept(facts.suggested(suggestion, by=MODEL, at=AT), by=OWNER, at=LATER, text=words)
    assert fact["text"] == words and fact["others"][0]["kind"] == "edited"
    assert fact["others"][0]["value"]["text"] == suggestion


def test_an_unverified_claim_can_be_accepted_as_a_design_but_never_as_a_story_fact():
    claimed = story_fact(quote="금발")
    fact = facts.accept(claimed, by=OWNER, at=LATER)
    assert fact["origin"] == "design" and fact["unverified"] is None and fact["evidence"] is None
    # That the quote was not in the story is still there after it was approved.
    assert fact["others"][0]["value"]["unverified"] == claimed["unverified"]


def test_a_rejected_suggestion_is_kept_and_not_used():
    fact = facts.reject(facts.suggested(BLACK, by=MODEL, at=AT), by=OWNER, at=LATER, reason="다른 인물")
    assert (fact["origin"], fact["text"]) == ("unknown", None) and facts.value(fact) is None
    (kept,) = fact["others"]
    assert (kept["kind"], kept["value"]["text"], kept["by"], kept["reason"]) == ("rejected", BLACK, OWNER, "다른 인물")
    assert facts.errors(fact) == []


def test_a_review_says_when_and_its_reason_may_be_left_out():
    waiting = facts.suggested(BLACK, by=MODEL, at=AT)
    for reason in ("\ud800", 3, ["x"]):
        assert code(facts.reject, waiting, by=OWNER, at=LATER, reason=reason) == "REASON"
        conflict = facts.add_statement(story_fact(), brown_fact())
        assert code(facts.choose, conflict, None, by=OWNER, at=LATER, reason=reason) == "REASON"
    assert code(facts.accept, waiting, by=OWNER, at="") == "AT"
    assert code(facts.reject, waiting, by=OWNER, at=" ") == "AT"
    assert facts.reject(waiting, by=OWNER, at=LATER, reason=None)["others"][0]["reason"] == ""
    conflict = facts.add_statement(story_fact(), brown_fact())
    assert facts.choose(conflict, None, by=OWNER, at=LATER, reason=None)["others"][0]["reason"] == ""


@pytest.mark.parametrize("by", [MODEL, READ, SCRIPT, "u1", None])
def test_only_the_owner_accepts_or_rejects(by):
    waiting = facts.suggested(BLACK, by=MODEL, at=AT)
    assert code(facts.accept, waiting, by=by, at=LATER) == "DESIGN_BY_PERSON"
    assert code(facts.reject, waiting, by=by, at=LATER) == "REVIEW_BY_PERSON"


def test_only_a_suggestion_is_accepted_or_rejected():
    for fact in (story_fact(), facts.design(BLACK, by=OWNER, at=AT), facts.unknown()):
        assert code(facts.accept, fact, by=OWNER, at=LATER) == "NOT_A_SUGGESTION"
        assert code(facts.reject, fact, by=OWNER, at=LATER) == "NOT_A_SUGGESTION"


# --- an override ---------------------------------------------------------------------------------


def test_an_override_stays_beside_the_story_fact():
    """The owner's rule of 2026-11-22: a story fact is never overwritten or erased."""
    story = story_fact()
    fact = facts.override(story, {"ko": "은발"}, by=OWNER, at=LATER, reason=" 시리즈 설정 ")
    assert {k: fact[k] for k in story if k != "override"} == {k: story[k] for k in story if k != "override"}
    assert fact["override"] == {"text": {"ko": "은발"}, "by": OWNER, "at": LATER, "reason": "시리즈 설정"}
    assert facts.value(fact) == {"ko": "은발"} and facts.differs_from_story(fact)
    assert facts.value(story) == BLACK and not facts.differs_from_story(story)


def test_a_second_override_keeps_the_first():
    fact = facts.override(story_fact(), {"ko": "은발"}, by=OWNER, at=LATER, reason="a")
    fact = facts.override(fact, {"ko": "금발"}, by=OWNER, at="2026-11-25T11:00:00Z", reason="b")
    assert fact["override"]["text"] == {"ko": "금발"} and fact["text"] == BLACK
    assert [(o["kind"], o["value"]["text"], o["value"]["reason"]) for o in fact["others"]] == [
        ("override", {"ko": "은발"}, "a")]
    assert facts.errors(fact) == []


@pytest.mark.parametrize("reason", ["", "  ", None, 3])
def test_an_override_needs_a_reason(reason):
    assert code(facts.override, story_fact(), {"ko": "은발"}, by=OWNER, at=LATER, reason=reason) == (
        "OVERRIDE_NEEDS_REASON")


@pytest.mark.parametrize("by", [MODEL, READ, SCRIPT, "u1", None])
def test_only_the_owner_decides_differently_from_the_story(by):
    assert code(facts.override, story_fact(), {"ko": "은발"}, by=by, at=LATER, reason="r") == "OVERRIDE_BY_PERSON"


def test_only_a_story_fact_is_overridden_and_only_by_something_else():
    for fact in (facts.suggested(BLACK, by=MODEL, at=AT), facts.design(BLACK, by=OWNER, at=AT), facts.unknown()):
        assert code(facts.override, fact, {"ko": "은발"}, by=OWNER, at=LATER, reason="r") == "OVERRIDE_NEEDS_STORY_FACT"
    same = {"ko": " 검은  머리 ", "en": "black hair"}
    assert code(facts.override, story_fact(), same, by=OWNER, at=LATER, reason="r") == "OVERRIDE_SAME_AS_STORY"
    assert code(facts.override, story_fact(), {"ko": "은발"}, by=OWNER, at="", reason="r") == "AT"
    assert code(facts.override, story_fact(), {"ko": " "}, by=OWNER, at=LATER, reason="r") == "TEXT"


# --- two story statements ------------------------------------------------------------------------


def test_two_story_statements_that_disagree_wait_for_the_owner_and_neither_is_used():
    fact = facts.add_statement(story_fact(), brown_fact())
    (waiting,) = facts.open_conflicts(fact)
    assert waiting["value"]["text"]["en"] == "brown hair" and waiting["value"]["evidence"]["paragraph"] == "P0002"
    assert fact["text"] == BLACK and facts.value(fact) is None
    assert facts.errors(fact) == []


def test_the_very_same_statement_adds_nothing():
    fact = facts.add_statement(story_fact(), brown_fact())
    assert facts.add_statement(fact, brown_fact()) == fact
    assert facts.add_statement(story_fact(), story_fact()) == story_fact()


def test_what_is_said_again_on_other_evidence_is_kept_and_is_no_conflict():
    """A second quote of the same fact is what is left when the first one leaves the story (question E)."""
    again = facts.source(BLACK, quote="검은 머리", paragraph="P0001", episode="ep2", paragraphs=SHORT_STORY, by=MODEL, at=LATER)
    fact = facts.add_statement(story_fact(), again)
    (kept,) = fact["others"]
    assert (kept["kind"], kept["settled"], kept["by"]) == ("repeats", True, MODEL)
    assert kept["value"]["evidence"]["episode"] == "ep2"
    assert facts.value(fact) == BLACK and facts.open_conflicts(fact) == [] and facts.errors(fact) == []
    assert facts.add_statement(fact, again) == fact
    waiting = facts.add_statement(story_fact(), brown_fact())
    brown_again = facts.source(brown_fact()["text"], quote="갈색 머리", paragraph="P0002", episode="ep2",
                               paragraphs=SHORT_STORY, by=MODEL, at=LATER)
    assert [o["kind"] for o in facts.add_statement(waiting, brown_again)["others"]] == ["disagrees", "repeats"]


@pytest.mark.parametrize("other", [{"ko": "회색 머리", "en": "black hair"}, {"ko": "검은 머리", "en": "dark brown hair"}])
def test_texts_that_match_in_one_language_and_not_in_the_other_are_a_conflict(other):
    """A translation that happens to match hides no contradiction, and one that does not is not decided here."""
    fact = facts.add_statement(story_fact(), story_fact(other))
    assert [o["value"]["text"] for o in facts.open_conflicts(fact)] == [other] and facts.value(fact) is None


def test_a_second_statement_brings_no_history_that_would_be_lost():
    for second in (facts.override(brown_fact(), {"ko": "은발"}, by=OWNER, at=LATER, reason="r"),
                   facts.add_statement(brown_fact(), story_fact())):
        assert code(facts.add_statement, story_fact(), second) == "NOT_PLAIN"


def test_texts_with_no_language_in_common_are_the_owners_to_compare():
    fact = facts.add_statement(story_fact({"ko": "검은 머리"}), story_fact({"en": "black hair"}))
    assert len(facts.open_conflicts(fact)) == 1


def test_the_owner_chooses_which_statement_holds_and_the_other_is_kept():
    fact = facts.add_statement(story_fact(), brown_fact())
    brown = facts.choose(fact, brown_fact()["text"], by=OWNER, at=LATER, reason="2화")
    assert facts.value(brown) == brown_fact()["text"] and brown["evidence"]["paragraph"] == "P0002"
    (kept,) = brown["others"]
    assert kept["value"]["text"] == BLACK and kept["value"]["evidence"]["paragraph"] == "P0001"
    assert (kept["settled"], kept["by"], kept["at"], kept["reason"]) == (True, OWNER, LATER, "2화")
    assert kept["earlier"] == []
    assert facts.errors(brown) == [] and facts.open_conflicts(brown) == []

    for stays in (None, BLACK):
        black = facts.choose(fact, stays, by=OWNER, at=LATER)
        assert facts.value(black) == BLACK and facts.open_conflicts(black) == []
        assert black["others"][0]["value"]["text"]["en"] == "brown hair" and facts.errors(black) == []


def test_a_settled_statement_is_raised_again_only_on_new_evidence():
    settled = facts.choose(facts.add_statement(story_fact(), brown_fact()), None, by=OWNER, at=LATER)
    assert facts.add_statement(settled, brown_fact()) == settled
    later = facts.source(brown_fact()["text"], quote="갈색 머리", paragraph="P0002", episode="ep5",
                         paragraphs=SHORT_STORY, by=MODEL, at=LATER)
    raised = facts.add_statement(settled, later)
    assert [o["settled"] for o in raised["others"]] == [True, False] and facts.value(raised) is None
    assert raised["others"][1]["value"]["evidence"]["episode"] == "ep5"
    brown = facts.choose(raised, brown_fact()["text"], by=OWNER, at=LATER)
    assert facts.value(brown) == brown_fact()["text"] and facts.errors(brown) == []
    assert sorted(o["kind"] for o in brown["others"]) == ["disagrees", "repeats"]
    assert {o["value"]["evidence"]["episode"] for o in brown["others"]} | {brown["evidence"]["episode"]} == {"ep1", "ep5"}
    assert [o["value"]["text"] for o in brown["others"] if o["kind"] == "disagrees"] == [BLACK]
    assert [o["earlier"] for o in brown["others"] if o["kind"] == "repeats"] == [[]]  # it was decided now for the first time
    both = facts.choose(raised, None, by=OWNER, at=LATER, reason="1화")  # and settled against, with the first one
    again = facts.choose(both, brown_fact()["text"], by=OWNER, at="2026-11-25T11:00:00Z", reason="2화")
    (kept,) = [o for o in again["others"] if o["kind"] == "repeats"]
    assert kept["earlier"] == [{"by": OWNER, "at": LATER, "reason": "1화"}]
    assert (kept["by"], kept["at"], kept["reason"]) == (OWNER, "2026-11-25T11:00:00Z", "2화")
    assert facts.errors(again) == []


def test_the_owner_can_go_back_to_a_statement_they_settled_against():
    settled = facts.choose(facts.add_statement(story_fact(), brown_fact()), None, by=OWNER, at=LATER)
    brown = facts.choose(settled, {"ko": "갈색 머리"}, by=OWNER, at=LATER, reason="2화")
    assert facts.value(brown) == brown_fact()["text"] and brown["others"][0]["value"]["text"] == BLACK
    assert (brown["others"][0]["by"], brown["others"][0]["reason"]) == (OWNER, "2화")
    assert brown["others"][0]["earlier"] == [{"by": OWNER, "at": LATER, "reason": ""}]  # the first decision stays (9.3)
    back = facts.choose(brown, BLACK, by=OWNER, at="2026-11-25T11:00:00Z", reason=None)
    assert back["text"] == BLACK and back["others"][0]["reason"] == ""
    assert [d["reason"] for d in back["others"][0]["earlier"]] == ["", "2화"] and facts.errors(back) == []


def test_a_contradiction_behind_a_statement_of_one_language_is_raised():
    """N3: two Korean texts that contradict each other, both translated as the English one that is held."""
    held = story_fact({"en": "grey hair"})
    fact = facts.add_statement(held, story_fact({"ko": "은발", "en": "grey hair"}))
    assert [o["kind"] for o in fact["others"]] == ["repeats"]
    fact = facts.add_statement(fact, story_fact({"ko": "회색 머리", "en": "grey hair"}))
    assert [o["kind"] for o in fact["others"]] == ["repeats", "disagrees"] and facts.value(fact) is None
    assert facts.choose(fact, {"ko": "회색 머리"}, by=OWNER, at=LATER)["text"]["ko"] == "회색 머리"
    more = facts.add_statement(fact, story_fact({"ko": "잿빛 머리", "en": "grey hair"}))
    for shown in (None, {"en": "grey hair"}):
        assert facts.choose(more, shown, by=OWNER, at=LATER)["text"] == {"en": "grey hair"}
    waiting = facts.add_statement(story_fact(), story_fact({"en": "grey hair"}))
    for ko, kinds in (("은발", ["disagrees", "repeats"]), ("회색 머리", ["disagrees", "repeats", "disagrees"])):
        waiting = facts.add_statement(waiting, story_fact({"ko": ko, "en": "grey hair"}))
        assert [o["kind"] for o in waiting["others"]] == kinds


def test_each_decision_is_in_the_name_of_who_made_it():
    """Choosing again, by somebody else and at another time: the new decision is theirs, and the old one stays its maker's."""
    other, last = "owner:u2", "2026-11-25T12:00:00Z"
    settled = facts.choose(facts.add_statement(story_fact(), brown_fact()), None, by=OWNER, at=LATER, reason="  1화 ")
    assert settled["others"][0]["reason"] == "1화"
    again = facts.source(brown_fact()["text"], quote="갈색 머리", paragraph="P0002", episode="ep2", paragraphs=SHORT_STORY,
                         by=MODEL, at=LATER)
    both = facts.choose(facts.add_statement(settled, again), None, by=OWNER, at=LATER, reason="2화")
    brown = facts.choose(both, brown_fact()["text"], by=other, at=last, reason="3화")
    first, second = brown["others"]
    assert (first["kind"], first["value"]["text"], second["kind"]) == ("disagrees", BLACK, "repeats")
    for kept, reason in ((first, "1화"), (second, "2화")):
        assert (kept["by"], kept["at"], kept["reason"]) == (other, last, "3화")
        assert kept["earlier"] == [{"by": OWNER, "at": LATER, "reason": reason}]
    assert facts.errors(brown) == []


def test_the_very_words_of_a_statement_choose_that_statement():
    """Third look of the review: the one shown says the same in English, and was kept instead."""
    fact = facts.add_statement(story_fact({"en": "grey hair"}), story_fact({"ko": "은발", "en": "grey hair"}))
    fact = facts.add_statement(fact, story_fact({"ko": "회색 머리", "en": "grey hair"}))
    chosen = facts.choose(fact, {"ko": "회색 머리", "en": "grey hair"}, by=OWNER, at=LATER)
    assert chosen["text"] == {"ko": "회색 머리", "en": "grey hair"}
    assert [(o["kind"], o["value"]["text"]) for o in chosen["others"]] == [
        ("repeats", {"ko": "은발", "en": "grey hair"}), ("disagrees", {"en": "grey hair"})]
    assert facts.choose(chosen, {"en": "grey hair"}, by=OWNER, at=LATER)["text"] == {"en": "grey hair"}
    black = facts.add_statement(story_fact({"ko": "은발"}), story_fact({"en": "black"}))
    for words in ({"ko": "검은", "en": "black"}, {"ko": "갈색", "en": "black"}):
        black = facts.add_statement(black, story_fact(words))
    english = facts.choose(black, {"en": "black"}, by=OWNER, at=LATER)
    assert english["text"] == {"en": "black"}
    again = facts.choose(english, {"ko": "갈색", "en": "black"}, by=OWNER, at=LATER)  # and can be reopened
    assert again["text"] == {"ko": "갈색", "en": "black"} and facts.errors(again) == []


def test_a_statement_is_kept_beside_an_override_that_was_replaced():
    fact = facts.override(story_fact(), brown_fact()["text"], by=OWNER, at=LATER, reason="a")
    fact = facts.override(fact, {"ko": "금발"}, by=OWNER, at=LATER, reason="b")
    assert [o["kind"] for o in facts.add_statement(fact, brown_fact())["others"]] == ["override", "disagrees"]
    # An override is the owner's, and says nothing about what the story's own statements repeat.
    grey = facts.add_statement(story_fact(), story_fact({"en": "grey hair"}))
    for words in ({"ko": "은발", "en": "grey hair"}, {"ko": "금발"}):
        grey = facts.override(grey, words, by=OWNER, at=LATER, reason="r")
    grey = facts.add_statement(grey, story_fact({"ko": "회색 머리", "en": "grey hair"}))
    assert [o["kind"] for o in grey["others"]] == ["disagrees", "override", "repeats"]


def test_each_statement_is_compared_with_what_it_could_repeat():
    def again(fact, episode):
        return facts.source(fact["text"], quote=fact["evidence"]["quote"], paragraph=fact["evidence"]["paragraph"],
                            episode=episode, paragraphs=SHORT_STORY, by=MODEL, at=LATER)

    fact = facts.add_statement(story_fact(), brown_fact())
    for second in (again(brown_fact(), "ep2"), again(story_fact(), "ep2"), again(story_fact(), "ep3"),
                   again(brown_fact(), "ep3"), story_fact({"en": "black hair"})):
        fact = facts.add_statement(fact, second)
    assert [o["kind"] for o in fact["others"]] == ["disagrees"] + ["repeats"] * 5
    english = facts.add_statement(story_fact({"en": "grey hair"}), story_fact({"ko": "은발", "en": "grey hair"}))
    english = facts.add_statement(english, again(story_fact({"en": "grey hair"}), "ep2"))
    assert [o["kind"] for o in english["others"]] == ["repeats", "repeats"]


def test_a_choice_that_fits_several_statements_is_refused():
    fact = facts.add_statement(story_fact(), story_fact({"ko": "갈색 머리", "en": "brown hair"}))
    fact = facts.add_statement(fact, story_fact({"ko": "갈색 머리", "en": "auburn hair"}))
    assert code(facts.choose, fact, {"ko": "갈색 머리"}, by=OWNER, at=LATER) == "SEVERAL_STATEMENTS"
    chosen = facts.choose(fact, {"en": "auburn hair"}, by=OWNER, at=LATER)
    assert chosen["text"]["en"] == "auburn hair" and len(chosen["others"]) == 2
    dark = facts.add_statement(story_fact(), story_fact({"ko": "검은 머리", "en": "dark brown hair"}))
    assert code(facts.choose, dark, {"ko": "검은 머리"}, by=OWNER, at=LATER) == "SEVERAL_STATEMENTS"
    assert facts.choose(dark, None, by=OWNER, at=LATER, reason=None)["text"] == BLACK
    assert facts.choose(dark, None, by=OWNER, at=LATER, reason=None)["others"][0]["reason"] == ""
    assert facts.choose(dark, BLACK, by=OWNER, at=LATER)["text"] == BLACK


def test_choosing_is_the_owners_and_only_between_the_storys_statements():
    fact = facts.add_statement(story_fact(), brown_fact())
    for by in (MODEL, READ, SCRIPT, "u1", None):
        assert code(facts.choose, fact, None, by=by, at=LATER) == "REVIEW_BY_PERSON"
    assert code(facts.choose, fact, {"ko": "은발"}, by=OWNER, at=LATER) == "NOT_A_STATEMENT"
    for junk in ("검은 머리", {}, {"ko": " "}, 3):
        assert code(facts.choose, fact, junk, by=OWNER, at=LATER) == "TEXT"
    assert code(facts.choose, fact, None, by=OWNER, at="") == "AT"
    assert code(facts.choose, story_fact(), None, by=OWNER, at=LATER) == "NO_CONFLICT"
    settled = facts.choose(fact, None, by=OWNER, at=LATER)
    for same in (None, BLACK):
        assert code(facts.choose, settled, same, by=OWNER, at=LATER) == "NO_CONFLICT"


def test_an_override_is_used_while_statements_disagree_and_stays_when_one_is_chosen():
    fact = facts.override(story_fact(), {"ko": "은발"}, by=OWNER, at=LATER, reason="r")
    fact = facts.add_statement(fact, brown_fact())
    assert facts.value(fact) == {"ko": "은발"}
    chosen = facts.choose(fact, brown_fact()["text"], by=OWNER, at=LATER)
    assert chosen["text"] == brown_fact()["text"] and facts.value(chosen) == {"ko": "은발"}
    assert facts.differs_from_story(chosen) and facts.errors(chosen) == []


def test_an_override_the_chosen_statement_agrees_with_no_longer_differs_from_the_story():
    fact = facts.override(story_fact(), brown_fact()["text"], by=OWNER, at=LATER, reason="r")
    assert facts.differs_from_story(fact)
    chosen = facts.choose(facts.add_statement(fact, brown_fact()), brown_fact()["text"], by=OWNER, at=LATER)
    assert not facts.differs_from_story(chosen)


def test_a_refusal_names_its_rule_and_says_why():
    with pytest.raises(FactError, match="^NO_CONFLICT: no story statements disagree$"):
        facts.choose(story_fact(), None, by=OWNER, at=LATER)


def test_a_withdrawn_override_is_kept_with_why():
    fact = facts.override(story_fact(), {"ko": "은발"}, by=OWNER, at=LATER, reason="a")
    back = facts.withdraw_override(fact, by=OWNER, at=LATER, reason=" 원작대로 ")
    assert back["override"] is None and facts.value(back) == BLACK and not facts.differs_from_story(back)
    (kept,) = back["others"]
    assert (kept["kind"], kept["value"]["reason"], kept["reason"]) == ("override", "a", "원작대로")
    assert facts.errors(back) == []
    assert code(facts.withdraw_override, story_fact(), by=OWNER, at=LATER, reason="r") == "NO_OVERRIDE"
    assert code(facts.withdraw_override, fact, by=MODEL, at=LATER, reason="r") == "OVERRIDE_BY_PERSON"
    assert code(facts.withdraw_override, fact, by=OWNER, at="", reason="r") == "AT"
    assert code(facts.withdraw_override, fact, by=OWNER, at=LATER, reason=" ") == "OVERRIDE_NEEDS_REASON"


def test_a_field_that_is_not_known_is_filled_and_keeps_what_was_rejected():
    rejected = facts.reject(facts.suggested(BLACK, by=MODEL, at=AT), by=OWNER, at=LATER)
    for new in (story_fact(), facts.design({"ko": "은발"}, by=OWNER, at=LATER), facts.suggested({"ko": "은발"}, by=MODEL, at=AT),
                facts.design(BLACK, by=OWNER, at=LATER), story_fact(quote="금발", text={"ko": "금발"})):
        fact = facts.fill(rejected, new)
        assert {**fact, "others": []} == new and fact["others"] == rejected["others"]
        assert facts.errors(fact) == []
    assert facts.fill(facts.unknown(), story_fact()) == story_fact()


def test_what_was_rejected_is_not_suggested_again():
    rejected = facts.reject(facts.suggested(BLACK, by=MODEL, at=AT), by=OWNER, at=LATER)
    for text in (BLACK, {"ko": "검은  머리"}, {"ko": "검은 머리", "en": "jet-black hair"}, {"ko": "흑발", "en": "black hair"}):
        assert code(facts.fill, rejected, facts.suggested(text, by=MODEL, at=AT)) == "ALREADY_REJECTED"
    twice = facts.reject(facts.fill(rejected, facts.suggested({"ko": "은발"}, by=MODEL, at=AT)), by=OWNER, at=LATER)
    for text in (BLACK, {"ko": "은발"}):
        assert code(facts.fill, twice, facts.suggested(text, by=MODEL, at=AT)) == "ALREADY_REJECTED"
    assert facts.fill(twice, facts.suggested({"ko": "금발"}, by=MODEL, at=AT))["text"] == {"ko": "금발"}


def test_only_a_field_that_is_not_known_is_filled_and_only_with_a_plain_value():
    for fact in (story_fact(), facts.suggested(BLACK, by=MODEL, at=AT), facts.design(BLACK, by=OWNER, at=AT)):
        assert code(facts.fill, fact, story_fact()) == "NOT_UNKNOWN"
    assert code(facts.fill, facts.unknown(), facts.unknown()) == "NOT_UNKNOWN"
    for new in (facts.override(story_fact(), {"ko": "은발"}, by=OWNER, at=LATER, reason="r"),
                facts.add_statement(story_fact(), brown_fact()),
                facts.accept(facts.suggested(BLACK, by=MODEL, at=AT), by=OWNER, at=LATER)):
        assert code(facts.fill, facts.unknown(), new) == "NOT_PLAIN"


def test_the_owner_changes_their_own_design_and_keeps_what_it_began_as():
    began = facts.accept(facts.suggested(BLACK, by=MODEL, at=AT), by=OWNER, at=LATER)
    fact = facts.redesign(began, {"ko": "은발"}, by=OWNER, at="2026-11-25T11:00:00Z")
    assert (fact["text"], fact["suggestedBy"], fact["at"]) == ({"ko": "은발"}, MODEL, "2026-11-25T11:00:00Z")
    assert fact["others"] == began["others"] and facts.errors(fact) == []
    assert code(facts.redesign, began, BLACK, by=MODEL, at=LATER) == "DESIGN_BY_PERSON"
    for other in (story_fact(), facts.suggested(BLACK, by=MODEL, at=AT), facts.unknown()):
        assert code(facts.redesign, other, BLACK, by=OWNER, at=LATER) == "NOT_A_DESIGN"


def test_only_story_facts_can_disagree():
    suggestion = facts.suggested(BLACK, by=MODEL, at=AT)
    assert code(facts.add_statement, story_fact(), suggestion) == "NOT_STORY_STATEMENTS"
    assert code(facts.add_statement, suggestion, story_fact()) == "NOT_STORY_STATEMENTS"


# --- what a later step may use -------------------------------------------------------------------


def test_only_a_story_fact_and_a_design_are_canon():
    assert [facts.is_canon(f) for f in (story_fact(), facts.design(BLACK, by=OWNER, at=AT),
                                        facts.suggested(BLACK, by=MODEL, at=AT), facts.unknown(), None)] == [
        True, True, False, False, False]
    assert facts.value(facts.suggested(BLACK, by=MODEL, at=AT)) is None
    assert facts.value(facts.unknown()) is None and facts.value(None) is None
    assert not facts.differs_from_story(None)


# --- the stored shape ----------------------------------------------------------------------------


def every_fact():
    conflict = facts.add_statement(story_fact(), brown_fact())
    waiting = facts.suggested(BLACK, by=SCRIPT, at=AT)
    overridden = facts.override(story_fact(), {"ko": "은발"}, by=OWNER, at=LATER, reason="r")
    return {
        "unknown": facts.unknown(),
        "suggested": waiting,
        "unverified": story_fact(quote="금발"),
        "source": story_fact(),
        "design": facts.design(BLACK, by=OWNER, at=AT),
        "accepted": facts.accept(waiting, by=OWNER, at=LATER),
        "edited": facts.accept(waiting, by=OWNER, at=LATER, text={"en": "brown"}),
        "rejected": facts.reject(waiting, by=OWNER, at=LATER),
        "override": overridden,
        "override twice": facts.override(overridden, {"ko": "금발"}, by=OWNER, at=LATER, reason="r2"),
        "conflict": conflict,
        "chosen": facts.choose(conflict, brown_fact()["text"], by=OWNER, at=LATER),
        "repeated": facts.add_statement(story_fact(), story_fact(by=OWNER, quote="검은")),
        "withdrawn": facts.withdraw_override(overridden, by=OWNER, at=LATER, reason="r3"),
        "filled": facts.fill(facts.reject(waiting, by=OWNER, at=LATER), story_fact()),
        "back": facts.choose(facts.choose(conflict, None, by=OWNER, at=LATER), {"ko": "갈색 머리"}, by=OWNER, at=LATER),
    }


@pytest.mark.parametrize("name", sorted(every_fact()))
def test_every_fact_the_model_makes_has_a_valid_shape_and_can_be_stored(name):
    fact = every_fact()[name]
    assert facts.errors(fact) == []
    assert json.loads(json.dumps(fact, ensure_ascii=False)) == fact


def broken():
    """One field of a valid fact changed by hand, and the code that names it."""
    made = every_fact()
    claim = made["unverified"]["unverified"]
    evidence = made["source"]["evidence"]
    beside = made["override"]["override"]
    waiting = made["conflict"]["others"][0]
    old = made["rejected"]["others"][0]
    return [
        ("source", {"origin": "seen"}, "ORIGIN"),
        ("source", {"origin": None}, "ORIGIN"),
        ("source", {"origin": ["source"]}, "ORIGIN"),
        ("design", {"by": MODEL}, "DESIGN_BY_PERSON"),
        ("design", {"by": READ}, "DESIGN_BY_PERSON"),
        ("suggested", {"origin": "design"}, "DESIGN_BY_PERSON"),
        ("suggested", {"by": "u1"}, "WRITER"),
        ("suggested", {"at": " "}, "AT"),
        ("suggested", {"text": {"ko": " "}}, "TEXT"),
        ("suggested", {"text": {"ko": "a", "jp": "b"}}, "TEXT"),
        ("suggested", {"text": None}, "TEXT"),
        ("suggested", {"origin": "source"}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": None}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "quote": " "}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "paragraph": ["P0001", "P0002"]}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "paragraphs": ["P0001"]}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {k: v for k, v in evidence.items() if k != "episode"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"by": READ}, "SUGGESTION_ONLY"),
        ("source", {"by": SCRIPT}, "SUGGESTION_ONLY"),
        ("design", {"evidence": evidence}, "EVIDENCE_ONLY_ON_STORY_FACT"),
        ("unknown", {"evidence": evidence}, "EVIDENCE_ONLY_ON_STORY_FACT"),
        ("unknown", {"text": BLACK}, "UNKNOWN_HAS_VALUE"),
        ("unknown", {"by": OWNER}, "UNKNOWN_HAS_VALUE"),
        ("unknown", {"at": AT}, "UNKNOWN_HAS_VALUE"),
        ("design", {"suggestedBy": "someone"}, "SUGGESTED_BY"),
        ("source", {"suggestedBy": MODEL}, "SUGGESTED_BY"),
        ("suggested", {"suggestedBy": MODEL}, "SUGGESTED_BY"),
        ("source", {"unverified": claim}, "UNVERIFIED"),
        ("unverified", {"unverified": {**claim, "code": "FINE"}}, "UNVERIFIED"),
        ("unverified", {"unverified": {**claim, "episode": ""}}, "UNVERIFIED"),
        ("unverified", {"unverified": {**claim, "quote": None}}, "UNVERIFIED"),
        ("unverified", {"unverified": {**claim, "paragraph": ["P0001"]}}, "UNVERIFIED"),
        ("unverified", {"unverified": {"code": "QUOTE_NOT_FOUND"}}, "UNVERIFIED"),
        ("design", {"override": beside}, "OVERRIDE"),
        ("suggested", {"override": beside}, "OVERRIDE"),
        ("override", {"override": {**beside, "by": MODEL}}, "OVERRIDE"),
        ("override", {"override": {**beside, "reason": " "}}, "OVERRIDE"),
        ("override", {"override": {**beside, "at": None}}, "OVERRIDE"),
        ("override", {"override": {**beside, "text": {}}}, "OVERRIDE"),
        ("override", {"override": {**beside, "scene": "S1"}}, "OVERRIDE"),
        ("source", {"others": None}, "OTHERS"),
        ("source", {"others": {}}, "OTHERS"),
        ("source", {"others": ["x"]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "kind": "other"}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "settled": "no"}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "settled": True}]}, "OTHERS"),  # settled by the model that wrote it
        ("conflict", {"others": [{**waiting, "by": "u1"}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "at": ""}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "reason": None}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "note": "x"}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "value": old["value"]}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "value": {**waiting["value"], "evidence": None}}]}, "OTHERS"),
        ("conflict", {"others": [{**waiting, "value": {**waiting["value"], "others": []}}]}, "OTHERS"),
        ("rejected", {"others": [{**old, "kind": "noise"}]}, "OTHERS"),
        ("rejected", {"others": [{**old, "kind": ["rejected"]}]}, "OTHERS"),
        ("rejected", {"others": [{**old, "settled": 1}]}, "OTHERS"),
        ("unverified", {"unverified": "QUOTE_NOT_FOUND"}, "UNVERIFIED"),
        ("rejected", {"others": [{**old, "settled": False}]}, "OTHERS"),
        ("rejected", {"others": [{**old, "by": MODEL}]}, "OTHERS"),
        ("rejected", {"others": [{**old, "value": waiting["value"]}]}, "OTHERS"),
        ("rejected", {"others": [{**old, "value": None}]}, "OTHERS"),
        ("override twice", {"others": [{**made["override twice"]["others"][0], "value": {}}]}, "OTHERS"),
        ("design", {"others": [waiting]}, "STORY_ONLY_ON_STORY_FACT"),
        ("design", {"others": [made["chosen"]["others"][0]]}, "STORY_ONLY_ON_STORY_FACT"),
        ("unknown", {"others": made["override twice"]["others"]}, "STORY_ONLY_ON_STORY_FACT"),
        ("suggested", {"others": made["repeated"]["others"]}, "STORY_ONLY_ON_STORY_FACT"),
        ("repeated", {"others": [{**made["repeated"]["others"][0], "settled": False}]}, "OTHERS"),
        ("repeated", {"others": [{**made["repeated"]["others"][0], "by": "u1"}]}, "OTHERS"),
        ("source", {"evidence": {**evidence, "paragraph": "P0001,P0002"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "paragraph": "P0001-P0009"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "paragraph": "P0000"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "paragraph": "P٠٠٠١"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "episode": "ep1,ep2"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "episode": ["ep1"]}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "fingerprint": "none"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"evidence": {**evidence, "fingerprint": evidence["fingerprint"] + "0"}}, "SOURCE_NEEDS_QUOTE"),
        ("source", {"at": "yesterday"}, "AT"),
        ("source", {"at": "2026-11-25T09:00:00"}, "AT"),  # no time zone
        ("override", {"override": {**beside, "at": "2026-11-25"}}, "OVERRIDE"),
        ("conflict", {"others": [{**waiting, "at": "later"}]}, "OTHERS"),
        ("suggested", {"text": {"ko": "\ud83d"}}, "TEXT"),
        ("suggested", {"text": {"ko": "\u200b\u3164"}}, "TEXT"),
        ("unverified", {"unverified": {**claim, "episode": "ep1 ep2"}}, "UNVERIFIED"),
        ("unverified", {"unverified": {**claim, "episode": ["ep1"]}}, "UNVERIFIED"),
        ("unverified", {"unverified": {**claim, "paragraph": "P0001,P0002"}}, "UNVERIFIED"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": None}]}, "OTHERS"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": ["x"]}]}, "OTHERS"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": [3]}]}, "OTHERS"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": [{"by": MODEL, "at": AT, "reason": ""}]}]}, "OTHERS"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": [{"by": OWNER, "at": "x", "reason": ""}]}]}, "OTHERS"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": [{"by": OWNER, "at": AT}]}]}, "OTHERS"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": [{"by": OWNER, "at": AT, "reason": None}]}]}, "OTHERS"),
        ("suggested", {"text": {"ko": "a\ud83d"}}, "TEXT"),
        ("rejected", {"others": [{**old, "reason": "\ud800"}]}, "OTHERS"),
        ("chosen", {"others": [{**made["chosen"]["others"][0], "earlier": [{"by": OWNER, "at": AT, "reason": "\ud800"}]}]},
         "OTHERS"),
        ("unverified", {"unverified": {**claim, "quote": "\ud83d"}}, "UNVERIFIED"),
    ]


@pytest.mark.parametrize(("name", "change", "expected"), broken())
def test_a_stored_fact_that_breaks_a_rule_is_named(name, change, expected):
    assert expected in facts.errors({**every_fact()[name], **change})


@pytest.mark.parametrize("extra", [{"paragraphs": ["P0001"]}, {"appliesTo": "P0001"}, {"scene": "S1"}, {"moment": True}])
def test_a_fact_has_no_applies_only_here(extra):
    """Section 5.3: a moment is a scene state; section 9.2: a list of paragraphs is the episode link's."""
    assert facts.errors({**story_fact(), **extra}) == ["FIELDS"]


def test_a_missing_field_and_anything_that_is_not_a_fact_are_named_and_never_raise():
    for key in facts.unknown():
        fact = story_fact()
        del fact[key]
        assert facts.errors(fact) == ["FIELDS"]
    for junk in (None, "x", 3, [], [1], {}, {1: 2}, {"origin": "source"}, set()):
        assert facts.errors(junk) in (["NOT_AN_OBJECT"], ["FIELDS"])
    for fact in every_fact().values():
        for key in fact:
            for junk in (None, "x", 3, 1.5, True, [], [[]], [None], {}, {"a": 1}, {1: {}}, object()):
                assert isinstance(facts.errors({**fact, key: junk}), list)
        for other in fact["others"]:
            for key in other:
                for junk in (None, "x", 3, [], {}, {1: {}}, object()):
                    assert isinstance(facts.errors({**fact, "others": [{**other, key: junk}]}), list)


@pytest.mark.parametrize(
    "change",
    [
        lambda f: facts.accept(f, by=OWNER, at=AT),
        lambda f: facts.reject(f, by=OWNER, at=AT),
        lambda f: facts.override(f, BLACK, by=OWNER, at=AT, reason="r"),
        lambda f: facts.add_statement(f, story_fact()),
        lambda f: facts.add_statement(story_fact(), f),
        lambda f: facts.choose(f, None, by=OWNER, at=AT),
        lambda f: facts.fill(f, story_fact()),
        lambda f: facts.fill(facts.unknown(), f),
        lambda f: facts.redesign(f, BLACK, by=OWNER, at=AT),
        lambda f: facts.withdraw_override(f, by=OWNER, at=AT, reason="r"),
    ],
)
def test_no_change_builds_on_a_broken_fact(change):
    assert code(change, {**facts.design(BLACK, by=OWNER, at=AT), "by": MODEL}) == "SHAPE"
    assert code(change, None) == "SHAPE"


def test_no_change_touches_the_fact_it_was_given():
    made = every_fact()
    story, waiting, conflict, overridden = made["source"], made["suggested"], made["conflict"], made["override"]
    second, text = brown_fact(), {"ko": "금발"}
    before = copy.deepcopy((story, waiting, conflict, overridden, second, text, made))
    results = [
        facts.accept(waiting, by=OWNER, at=LATER, text=text),
        facts.reject(waiting, by=OWNER, at=LATER),
        facts.override(story, text, by=OWNER, at=LATER, reason="r"),
        facts.override(overridden, text, by=OWNER, at=LATER, reason="r"),
        facts.add_statement(story, second),
        facts.choose(conflict, second["text"], by=OWNER, at=LATER),
        facts.accept(waiting, by=OWNER, at=LATER),
        facts.fill(made["rejected"], second),
        facts.redesign(made["edited"], text, by=OWNER, at=LATER),
        facts.withdraw_override(overridden, by=OWNER, at=LATER, reason="r"),
    ]
    for result in results:  # changing a result reaches nothing it was made from
        result["others"].append("x")
        for key in ("text", "evidence", "override"):
            if isinstance(result[key], dict):
                result[key]["x"] = "x"
        for other in result["others"][:-1]:
            other["value"]["x"] = "x"
    facts.value(conflict)
    for fact in (story, overridden):
        taken = facts.value(fact)
        taken["ko"] = "x"
    facts.open_conflicts(conflict)[0]["value"]["text"]["ko"] = "x"
    assert (story, waiting, conflict, overridden, second, text, made) == before


def test_nothing_once_said_is_lost_by_any_run_of_changes():
    """The owner's rule of 2026-11-22, over random sequences: every story statement, every override and every suggestion
    the owner decided about can still be found in the fact."""
    rng = random.Random(11)
    texts = [{"ko": a, "en": b} for a in ("검은 머리", "갈색 머리") for b in ("black", "brown")] + [{"ko": "검은 머리"}, {"en": "brown"}]
    for _ in range(400):
        fact, said = facts.unknown(), []
        for _ in range(12):
            text, episode = rng.choice(texts), rng.choice(["ep1", "ep2"])
            made = facts.source(text, quote="검은 머리", paragraph="P0001", episode=episode, paragraphs=SHORT_STORY,
                                by=rng.choice([MODEL, OWNER]), at=AT)
            change = rng.choice([
                lambda: facts.fill(fact, made), lambda: facts.fill(fact, facts.suggested(text, by=SCRIPT, at=AT)),
                lambda: facts.fill(fact, story_fact(quote="금발")), lambda: facts.add_statement(fact, made),
                lambda: facts.accept(fact, by=OWNER, at=LATER, text=rng.choice([None, text])),
                lambda: facts.reject(fact, by=OWNER, at=LATER), lambda: facts.redesign(fact, text, by=OWNER, at=LATER),
                lambda: facts.override(fact, text, by=OWNER, at=LATER, reason=f"r{len(said)}"),
                lambda: facts.withdraw_override(fact, by=OWNER, at=LATER, reason="w"),
                lambda: facts.choose(fact, rng.choice([None, text]), by=OWNER, at=LATER)])
            before = copy.deepcopy(fact)
            try:
                fact = change()
            except FactError:
                assert fact == before
                continue
            assert facts.errors(fact) == []
            found = [(fact["text"], fact["evidence"])] + [
                (o["value"]["text"], o["value"].get("evidence")) for o in fact["others"]]
            if before["origin"] == "unknown" and fact["origin"] == "source":
                said.append((fact["text"], fact["evidence"]))
            elif fact["others"] != before["others"] and fact["others"][-1]["kind"] in ("disagrees", "repeats") and (
                    len(fact["others"]) > len(before["others"])):
                said.append((fact["others"][-1]["value"]["text"], fact["others"][-1]["value"]["evidence"]))
            if before["override"] and before["override"] != fact["override"]:
                said.append((before["override"]["text"], None))
            if before["origin"] == "suggested":
                said.append((before["text"], None))
            assert all(x in found for x in said)
