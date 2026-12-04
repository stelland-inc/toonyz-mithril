"""Step 3 M1 (S3-101): what the phase-end mutation run of ``rc3_step3_versions`` found no test for.

Each test pins one promise of the module that the tests of ``test_rc3_step3_versions`` did not tell apart from a changed
module. The helpers are that file's, read only: it is not changed (M1-1 to M1-4 stay as they were accepted).
"""

from __future__ import annotations

import collections

import pytest

from app.core import rc3_step3_versions as versions
from tests.test_rc3_step3_versions import (
    MODEL,
    OWNERS,
    SCRIPT,
    T,
    Episode,
    Record,
    add_rule,
    add_state,
    approved_record,
    code,
    design,
    link,
    narin,
    op,
    refused,
    state,
    suggest,
    use,
    with_id,
)


def test_a_new_record_that_is_no_document_is_refused_even_when_it_reads_as_a_record():
    """``create`` refuses a content that cannot be stored, also when every check of a record would take it."""
    content = collections.OrderedDict(narin())  # reads as a record, and is no document
    assert code(versions.create, content, by=SCRIPT, at=T[0], reason="r") == "CONTENT"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf"), {"a": [float("nan")]}])
def test_the_digest_is_of_documents_only(value):
    """No document holds NaN or infinity, so no digest names one."""
    with pytest.raises(ValueError):
        versions.digest(value)


def test_what_is_no_history_says_so():
    """``SHAPE`` when it is no history at all, ``LOG`` when its log is none, each as the first word."""
    for junk in (None, {}, "x", {"head": None, "versions": {}, "decisions": []}):
        assert versions.seal_errors(junk) == versions.history_errors(junk) == ["SHAPE"]
    record = Record()
    for decisions in ([], "x", {}):
        found = versions.seal_errors({**record.history, "decisions": decisions})
        assert len(found) == 1 and found[0].split(":")[0] == "LOG", found
        assert versions.history_errors({**record.history, "decisions": decisions})[0].split(":")[0] == "LOG"


def test_the_entry_that_is_wrong_is_named_by_its_number_in_the_log():
    """The number said is the entry's own ``n``: the first entry is 1."""
    record = approved_record()
    entries = record.history["decisions"]
    for index in (0, 1):
        no_entry = [*entries[:index], {**entries[index], "x": 1}, *entries[index + 1:]]
        found = versions.seal_errors({**record.history, "decisions": no_entry})
        assert len(found) == 1 and found[0].startswith(f"LOG: entry {index + 1} "), found
    out_of_order = [entries[0], {**entries[1], "previous": None}]
    found = versions.seal_errors({**record.history, "decisions": out_of_order})
    assert len(found) == 1 and found[0].startswith("ORDER: entry 2:"), found


def test_a_link_that_is_no_document_is_a_link_that_is_none():
    """A link with a field name that is no word reads as a link that merely does not fit; it is no document, and so
    no link at all: nothing counts by it, and no change is made while it is given."""
    record = approved_record()
    strange = link(stateMoments={1: []})
    assert versions.for_episode(record.history, strange, from_series=False) is None
    record.links = use(strange)
    assert code(record.change, design("shared.eyes", "x")) == "LINKS"
    record.links = use()
    record.change(design("shared.eyes", "x"))
    record.links = use(strange)
    assert code(record.discard) == "LINKS"


def test_what_makes_a_link_none_is_named():
    """``SHAPE`` for what is no document, ``STATE_KEY`` for an ID whose state is named by no word."""
    record = approved_record()
    for key, said in ((1.5, "SHAPE"), (3, "STATE_KEY"), (True, "STATE_KEY")):
        broken = link(ids=[{**link()["ids"][0], "stateKey": key}])
        record.links = use(broken)
        assert said in refused(record.change, design("shared.eyes", "x")).split("LINKS: ", 1)[1], key
        assert said in refused(Episode(record, link_=broken).confirm).split("LINK: ", 1)[1], key
    record.links = []
    shapeless = link(ids=[{**link()["ids"][0], "stateKey": 1.5}])
    assert refused(Episode(record, link_=shapeless).confirm) == "LINK: SHAPE"


def test_a_change_or_discard_that_takes_from_a_link_is_refused_as_link():
    record = approved_record()
    record.change(add_state("st_old"))
    record.links = use(with_id("C_OLD", "st_old"))
    assert code(record.discard) == "LINK"
    record.links = []
    record.discard()
    record.change(add_rule(), op("kind", kind="placeholder"))
    record.links = use(link(visibilityMoments={"vis_1": []}))
    assert code(record.change, op("ruleIs", ruleKey="vis_1", scope="always")) == "LINK"


def test_a_series_record_counts_for_no_episode_when_none_is_named():
    """``for_episode`` without ``episode`` counts nothing of a series record, whatever log it is given."""
    record = approved_record()
    episode = Episode(record)
    episode.confirm()
    unnamed = [{**episode.log[0], "episode": ""}]
    assert versions.for_episode(record.history, episode.link, from_series=True, log=unnamed, owners=OWNERS) is None
    assert versions.for_episode(record.history, episode.link, from_series=True, log=episode.log, owners=OWNERS) is None
    assert episode.counts() is not None  # the same link and log count for the episode they are of


def test_a_suggestion_may_say_in_a_new_item_what_a_disagreeing_story_statement_says():
    """What may not be suggested again in another place is what stands there, and what was decided there (rejected,
    accepted, edited). A story statement that disagrees with what stands, and was not decided, is neither."""
    record = Record()
    record.change(state("shared.marks[+]", "검은 머리"), by=MODEL)
    record.change(state("shared.marks[0]", "갈색 머리", quote="갈색 머리"), by=MODEL)
    assert [o["kind"] for o in record.fact("shared.marks[0]")["others"]] == ["disagrees"]
    record.change(suggest("shared.marks[+]", "갈색 머리"), by=MODEL)
    assert record.fact("shared.marks[1]")["origin"] == "suggested"
    assert code(record.change, suggest("shared.marks[+]", "검은 머리"), by=MODEL) == "ALREADY_SAID"  # what stands
