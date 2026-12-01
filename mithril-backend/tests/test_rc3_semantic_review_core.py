"""#1059 step 3 - the semantic review's pure module."""

from datetime import UTC, datetime, timedelta

import pytest

from app.core import rc3_fidelity
from app.core import rc3_semantic_review as core
from app.core.rc3_script import build_editorial_contract

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
TEXT = "그녀는 소리쳤다.\n\n도와줘!"
PARAGRAPHS = [{"id": "P0001", "text": "그녀는 소리쳤다."}, {"id": "P0002", "text": "도와줘!"}]
STORY = {"entities": [{"entity_id": "P1"}], "locations": [{"location_id": "L1"}], "events": [{"event_id": "E1"}]}
FINDING = {
    "artifact_id": "script", "location": "S01_B01", "observation": "o", "severity": "major",
    "repair_stage": "script", "suggested_fix": "f",
}


def run(**extra):
    return {
        "status": "ready", "brief": {"purpose": "series_regular"}, "storyPack": STORY, "script": {"scenes": []},
        "views": {"story": "STORY VIEW", "screenplay": "S", "scriptDigest": "d2"}, **extra,
    }


def review(**extra):
    return {"id": "r1", "status": "done", "replyStatus": "ready", "scriptDigest": "d1", "findings": [FINDING],
            "createdAt": NOW, **extra}


def contract(**extra):
    stamp = rc3_fidelity.stamp({"sourceRevision": "rev", "textDigest": rc3_fidelity.text_digest(TEXT)})
    return {
        **stamp, "digest": "cd", "version": 1, "dialoguePolicy": "keep",
        "lockedLines": [{"text": "도와줘!", "speakerName": "나린", "sourceRef": "P0002"}],
        "requiredMoments": [{"sourceRefs": ["P0001"], "description": "외침"}], **extra,
    }


def test_the_payload_has_only_the_checkpoint_a_inputs():
    payload = core.build_payload(run(), PARAGRAPHS, None, None)
    assert set(payload) == {"brief", "source", "StoryPack", "editorial_contract", "script", "story_view"}
    assert "direction" not in payload and "previous_findings" not in payload
    assert payload["source"] == PARAGRAPHS
    assert payload["story_view"] == "STORY VIEW"


def test_a_chosen_contract_is_sent_and_a_skipped_or_absent_one_is_not():
    story = {"sourceRevision": "rev", "textDigest": rc3_fidelity.text_digest(TEXT)}
    chosen, skipped = rc3_fidelity.select_contract(contract(), story)
    sent = core.build_payload(run(), PARAGRAPHS, chosen, None)["editorial_contract"]
    assert skipped is None
    assert sent["locked_dialogue"] == [{"text": "도와줘!", "speaker": "나린", "source_ref": "P0002"}]
    assert sent["must_keep_source_refs"] == [{"source_refs": ["P0001"], "moment": "외침"}]
    assert sent["dialogue_policy"] == "keep"
    assert sent["required_events"] == []

    chosen, skipped = rc3_fidelity.select_contract(contract(sourceRevision="other"), story)
    assert skipped["skipped"] == "story_changed"
    plain = build_editorial_contract(PARAGRAPHS, STORY)
    assert core.build_payload(run(), PARAGRAPHS, chosen, None)["editorial_contract"] == plain
    assert core.build_payload(run(), PARAGRAPHS, None, None)["editorial_contract"] == plain


def test_previous_findings_are_those_of_the_newest_other_version():
    older = review(id="r0", scriptDigest="d0", createdAt=NOW - timedelta(days=1))
    newer = review(id="r1")
    assert core.previous_review([newer, older], "d2")["id"] == "r1"
    payload = core.build_payload(run(), PARAGRAPHS, None, newer)
    assert payload["previous_findings"] == [FINDING]


@pytest.mark.parametrize(
    "docs",
    [
        [],
        [review(scriptDigest="d2")],  # the same version
        [review(findings=[])],  # nothing was found
        [review(status="failed")],
        [review(status="running", findings=[])],
        [review(replyStatus="blocked", findings=[])],
        # The newest finished one had no findings: an older one's are not brought back.
        [review(id="r0", createdAt=NOW - timedelta(days=1)), review(id="r1", findings=[])],
    ],
)
def test_no_previous_findings(docs):
    assert core.previous_review(docs, "d2") is None


def test_reply_fields():
    fields = core.reply_fields(
        {"status": "ready", "payload": {"findings": [FINDING], "unverified_items": ["direction"]}, "issues": []}
    )
    assert fields["status"] == "done" and fields["replyStatus"] == "ready"
    assert fields["findings"] == [FINDING] and fields["unverifiedItems"] == ["direction"]


def test_a_blocked_reply_keeps_its_issues_and_no_findings():
    issue = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}
    fields = core.reply_fields({"status": "blocked", "payload": None, "issues": [issue]})
    assert fields["status"] == "done" and fields["replyStatus"] == "blocked"
    assert fields["findings"] == [] and fields["issues"] == [issue]


@pytest.mark.parametrize(
    "doc, digest, docs, code",
    [
        (None, "d2", [], core.RUN_NOT_FOUND),
        (run(status="blocked"), "d2", [], core.RUN_NOT_READY),
        (run(), "d1", [], core.SCRIPT_CHANGED),
        (run(views=None), "d2", [], core.SCRIPT_CHANGED),
        (run(), "d2", [review(status="running", scriptDigest="d2")], core.REVIEW_RUNNING),
        (run(), "d2", [review(status="running", scriptDigest="d2", createdAt=None)], core.REVIEW_RUNNING),
        (run(), "d2", [], None),
        (run(), "d2", [review(scriptDigest="d2")], None),  # a finished one may be run again
        (run(), "d2", [review(status="running", scriptDigest="d1")], None),
        (run(), "d2", [review(status="running", scriptDigest="d2", createdAt=NOW - timedelta(hours=3))], None),
    ],
)
def test_manual_start(doc, digest, docs, code):
    assert core.start_refusal(doc, digest, docs, NOW) == code


ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}
PAYLOAD = {"findings": [FINDING], "unverified_items": []}


def reply(status="review", payload=PAYLOAD, issues=()):
    return {"status": status, "payload": payload, "issues": list(issues)}


@pytest.mark.parametrize("status", ["ready", "review"])
@pytest.mark.parametrize("issues", [(), (ISSUE,)])
def test_issue_counts_do_not_reject_a_review(status, issues):
    assert core.reply_errors(reply(status, issues=issues)) == []


def test_a_blocked_reply_with_an_issue_is_accepted():
    assert core.reply_errors(reply("blocked", None, [ISSUE])) == []


@pytest.mark.parametrize(
    "bad, error",
    [
        (reply("blocked", PAYLOAD, [ISSUE]), "SCHEMA:$.payload"),
        (reply("blocked", None), "SCHEMA:$.issues"),
        (reply("review", None, [ISSUE]), "SCHEMA:$.payload"),
        (reply("ready", None), "SCHEMA:$.payload"),
        (reply("other"), "SCHEMA:$.status"),
        (reply(payload={"findings": [FINDING]}), "SCHEMA:$.payload"),
        (reply(payload={**PAYLOAD, "findings": [{**FINDING, "severity": "huge"}]}), "SCHEMA:$.payload"),
        (reply(issues=[{"code": "C"}]), "SCHEMA:$.issues[0]"),
        ({"status": "ready", "payload": PAYLOAD}, "SCHEMA:$"),
        (None, "SCHEMA:$"),
    ],
)
def test_other_schema_failures_still_reject(bad, error):
    assert error in core.reply_errors(bad)
