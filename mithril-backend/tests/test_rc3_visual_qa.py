"""Batch 6, intent rc3-frames-and-clips-are-not-checked-against-the-plan: warn-only vision checks."""

import pytest

from app.core import rc3_visual_qa as qa
from app.prompts.rc3_performance_lexicon import describe
from app.prompts.rc3_visual_qa import ACTIVE_RC3_VISUAL_QA_PROMPT
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_visual_qa_check as check
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_staging import open_door, staging_reply

PANIC = {
    "entity_id": "P1", "role": "actor", "intent": "get out", "nuance": "fear.panic",
    "start_nuance": "cognition.realisation", "end_nuance": "fear.panic", "intensity": 4, "gaze": "", "reacts_to": None,
}
PUT_DOWN = {"verb": "put_down", "actor": "P1", "target": "bag", "to": "alley", "outfit": None, "source_refs": []}


def graph():
    """Mira (P1) holds a bag at screen left; Eunho (P2) is in the alley but out of frame."""
    g = staging_reply(
        "SC1", ("SH1", "SH2"), events={"SH1": [open_door()], "SH2": [PUT_DOWN]},
        in_frame=[{"entity_id": "P1", "screen": "left", "depth": "mid"}],
    )
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Eunho", "present": True, "zone": "alley", "posture": "standing",
         "facing": "", "holding": [], "outfit": "school uniform", "condition": ""}
    )
    g["scene"]["entry"]["props"] = [
        {"prop_id": "bag", "description": "a school bag", "holder": "P1", "zone": None, "condition": ""}
    ]
    g["scene"]["shots"][0]["performances"] = [PANIC]
    return g


def doc(g=None, digest="dd"):
    return {"directionDigest": "dd", "sceneGraphDigest": digest,
            "sceneGraphs": {"SC1": {"graph": g or graph(), "violations": [], "error": None}}}


def rows(items):
    return [(i["id"], i["kind"], i["severity"], i["question"], i["expect"]) for i in items]


# --- questions -----------------------------------------------------------------------------


def test_keyframe_questions_come_from_the_state_at_the_start_of_the_shot():
    items = qa.keyframe_checklist(doc(), "SH1")
    assert rows(items) == [
        ("q1", "crowd", "hard", "Count every person in the image, including the background and anyone partly "
         "visible. Are there exactly 1 person?", "yes"),
        ("q2", "cast", "hard", "Is Mira visible?", "yes"),
        ("q3", "screen", "soft", "Is Mira on the left half of the image?", "yes"),
        ("q4", "outfit", "soft", "Is Mira wearing grey hoodie, black jeans?", "yes"),
        ("q5", "holding", "soft", "Is Mira holding a school bag?", "yes"),
        ("q6", "absent", "soft", "Is Eunho visible?", "no"),
        ("q7", "opening", "soft", "Is a rusted back door closed?", "yes"),
        ("q8", "expression", "soft", f"Does Mira show {describe('cognition.realisation', 4)}?", "yes"),
        ("q9", "text", "hard", f"Is there any {qa._LETTERING}?", "no"),
    ]
    assert items[0]["correction"] == "redraw the keyframe with nobody else in the frame"


def test_clip_questions_come_from_the_change_across_the_shot():
    items = qa.clip_checklist(doc(), "SH1")
    assert [(i["kind"], i["question"], i["expect"]) for i in items] == [
        ("cut", "Does the clip cut to a different camera angle or shot partway through?", "no"),
        ("crowd", "Does anyone appear other than Mira?", "no"),
        ("cast", "Is Mira visible in the clip?", "yes"),
        ("outfit", "Does Mira wear grey hoodie, black jeans throughout the clip?", "yes"),
        ("holding", "At the end of the clip, is Mira holding a school bag?", "yes"),
        ("opening", "At the end of the clip, is a rusted back door open?", "yes"),
        ("expression", f"By the end of the clip, does Mira show {describe('fear.panic', 4)}?", "yes"),
        ("mouth", "Does anyone's mouth move as if speaking?", "no"),
        ("text", f"Does any {qa._LETTERING} appear?", "no"),
    ]
    put_down = {i["kind"]: i for i in qa.clip_checklist(doc(), "SH2")}["holding"]
    assert (put_down["expect"], put_down["correction"]) == (
        "no", "regenerate; Mira no longer holds a school bag at the end"
    )


def test_a_spoken_clip_asks_for_the_speakers_mouth_and_every_other_mouth_closed():
    two = graph()
    two["scene"]["shots"][0]["in_frame"].append({"entity_id": "P2", "screen": "right", "depth": "mid"})
    mouths = [(i["question"], i["expect"]) for i in qa.clip_checklist(doc(two), "SH1", speaker="P1") if i["kind"] == "mouth"]
    assert mouths == [
        ("Does Mira's mouth move as if speaking?", "yes"),
        ("Does Eunho's mouth move as if speaking?", "no"),
    ]


def test_an_empty_shot_asks_for_nobody_and_no_graph_asks_nothing():
    empty = graph()
    empty["scene"]["shots"][1]["in_frame"] = []
    empty["scene"]["shots"][1]["events"] = []
    assert rows(qa.keyframe_checklist(doc(empty), "SH2"))[0][3].startswith("Is the image free of people")
    assert qa.keyframe_checklist(doc(digest="old"), "SH1") is None
    assert qa.clip_checklist(doc(), "SH9") is None
    assert qa.cast_names(doc(), "SH1") == {"P1": "Mira", "P2": "Eunho"}


# --- judging, payload, schema --------------------------------------------------------------


def test_judge_explains_each_mismatch_and_leaves_unsure_alone():
    items = qa.keyframe_checklist(doc(), "SH1")
    reply = {"answers": [
        {"id": "q1", "answer": "no", "seen": "two people: a girl at left and a man in the background"},
        {"id": "q2", "answer": "yes", "seen": "Mira at left"},
        {"id": "q3", "answer": "yes", "seen": ""},
        {"id": "q4", "answer": "no", "seen": ""},
        {"id": "q7", "answer": "unsure", "seen": "no door in view"},
        {"id": "q8", "answer": "maybe", "seen": ""},
    ]}
    verdict = qa.judge(items, reply)
    assert (verdict["level"], verdict["asked"], verdict["passed"], verdict["unsure"], verdict["unanswered"]) == (
        "hard", 9, 2, 1, 4
    )
    assert verdict["findings"] == [
        {"id": "q1", "kind": "crowd", "severity": "hard", "question": items[0]["question"], "expected": "yes",
         "seen": "two people: a girl at left and a man in the background",
         "correction": "redraw the keyframe with nobody else in the frame"},
        {"id": "q4", "kind": "outfit", "severity": "soft", "question": items[3]["question"], "expected": "yes",
         "seen": "no", "correction": "redraw with Mira in grey hoodie, black jeans; use a sheet that shows this outfit"},
    ]
    passed = {"answers": [{"id": i["id"], "answer": i["expect"], "seen": ""} for i in items]}
    assert qa.judge(items, passed)["level"] == "ok"
    assert qa.judge(items, None)["unanswered"] == 9


def test_payload_never_shows_the_expected_answers():
    items = qa.keyframe_checklist(doc(), "SH1")
    sent = qa.payload("keyframe", items, ["Mira", "Eunho"])
    assert sent["references"] == [{"image": 1, "name": "Mira"}, {"image": 2, "name": "Eunho"}]
    assert sent["checked"] == "attachment 3"
    assert all(set(q) == {"id", "question"} for q in sent["questions"])
    assert qa.reply_errors({"answers": [{"id": "q1", "answer": "yes", "seen": "a girl"}]}) == []
    assert qa.reply_errors({"answers": [{"id": "q1", "answer": "maybe", "seen": ""}]})
    assert "unsure" in ACTIVE_RC3_VISUAL_QA_PROMPT.render()


def test_image_mime_from_the_bytes():
    assert qa.image_mime(b"\x89PNG\r\n\x1a\n...") == "image/png"
    assert qa.image_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert qa.image_mime(b"\xff\xd8\xff\xe0") == "image/jpeg"


# --- calibration ---------------------------------------------------------------------------


def test_kappa_matches_a_worked_example_and_readiness_needs_fifty_items():
    pairs = [("pass", "pass")] * 20 + [("fail", "fail")] * 15 + [("pass", "fail")] * 5 + [("fail", "pass")] * 10
    assert qa.cohen_kappa(pairs) == pytest.approx(0.4)
    assert qa.cohen_kappa([]) is None
    assert qa.cohen_kappa([("pass", "pass")] * 3) == 1.0

    labelled = [{"kind": "crowd", "model": m, "pd": p} for m, p in pairs]
    labelled += [{"kind": "text", "model": "pass", "pd": "pass"}] * 30 + [{"kind": "text", "model": "fail", "pd": "fail"}] * 20
    labelled += [{"kind": "cast", "model": "pass", "pd": ""}]
    assert qa.score_rows(labelled) == {
        "crowd": {"n": 50, "kappa": 0.4, "ready": False},
        "text": {"n": 50, "kappa": 1.0, "ready": True},
    }


def test_calibration_rows_keep_answered_items_with_an_empty_pd_column():
    items = qa.keyframe_checklist(doc(), "SH1")[:3]
    stored = {"items": items, "answers": [
        {"id": "q1", "answer": "no", "seen": "two people"},
        {"id": "q2", "answer": "yes", "seen": "Mira"},
        {"id": "q3", "answer": "unsure", "seen": ""},
    ]}
    out = qa.calibration_rows("keyframe", "SH1", stored)
    assert [(r["id"], r["kind"], r["answer"], r["model"], r["pd"]) for r in out] == [
        ("q1", "crowd", "no", "fail", ""), ("q2", "cast", "yes", "pass", ""),
    ]
    assert qa.calibration_rows("clip", "SH1", None) == []


# --- the call ------------------------------------------------------------------------------


class Vision:
    """A fake Gemini that answers every question with its expected answer, or raises."""

    def __init__(self, answers=None, exc=None):
        self.answers, self.exc, self.calls = answers, exc, []

    async def generate_structured(self, model, prompt, schema, **kwargs):
        self.calls.append((model, prompt, kwargs))
        if self.exc:
            raise self.exc
        return {"answers": self.answers}, Usage(2000, 300, 2300)


@pytest.fixture
def calls(monkeypatch):
    uploaded = {}

    async def fake_upload(key, payload, **_):
        uploaded[key] = payload

    class Credits:
        rows = []

        async def record_credit(self, **kwargs):
            self.rows.append(kwargs)

    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: Credits())
    monkeypatch.setattr(check.settings, "gemini_api_key", "key")
    return uploaded


def answering(items, **changed):
    return [{"id": i["id"], "answer": changed.get(i["id"], i["expect"]), "seen": "seen"} for i in items]


@pytest.mark.asyncio
async def test_run_check_attaches_sheets_then_the_target_and_records_the_call(calls, monkeypatch):
    items = qa.keyframe_checklist(doc(), "SH1")
    vision = Vision(answering(items, q9="yes"))
    monkeypatch.setattr(check, "get_llm_provider", lambda provider_id: vision)
    job = clip_tests.SimpleNamespace(id="frame-1", project_id="p1", user_id="u1", type="rc3_frame")

    result = await check.run_check(
        job=job, media="keyframe", items=items, target=(b"\x89PNG\r\n\x1a\nframe", "image/png"),
        sheets=[("Mira", b"\xff\xd8sheet")], s3_prefix="rc3/p1/r1/qa", file_name="keyframe_SH1_frame-1.json",
    )

    model, prompt, kwargs = vision.calls[0]
    assert model == "gemini-3.5-flash-lite" and kwargs["system_instruction"] == ACTIVE_RC3_VISUAL_QA_PROMPT.render()
    parts = prompt[0]["parts"]
    assert [p["inline_data"]["mime_type"] for p in parts[1:]] == ["image/jpeg", "image/png"]
    assert parts[2]["inline_data"]["data"] == b"\x89PNG\r\n\x1a\nframe"
    assert '"checked": "attachment 2"' in parts[0]["text"] and '"expect"' not in parts[0]["text"]
    assert result["level"] == "hard" and [f["kind"] for f in result["findings"]] == ["text"]
    assert (result["media"], result["promptVersion"], result["error"]) == ("keyframe", "v1", None)
    assert result["callKey"] == "rc3/p1/r1/qa/keyframe_SH1_frame-1.json" and result["costUsd"] > 0
    recorded = calls["rc3/p1/r1/qa/keyframe_SH1_frame-1.json"]["request"]
    assert recorded["media"] == [{"mimeType": "image/jpeg", "bytes": 7}, {"mimeType": "image/png", "bytes": 13}]


def test_call_cost_counts_gemini_thinking_at_the_output_rate():
    usage = {"inputTokens": 2000, "outputTokens": 300, "thinkingTokens": 1200, "totalTokens": 3500}
    fields = check._call_fields([{"s3Key": "k", "usage": usage}], "gemini-2.5-flash")
    assert fields["costUsd"] == pytest.approx((2000 * 0.30 + (300 + 1200) * 2.50) / 1_000_000)


def test_call_cost_of_a_call_recorded_without_thinking_is_unchanged():
    usage = {"inputTokens": 2000, "outputTokens": 300, "totalTokens": 2300}
    fields = check._call_fields([{"s3Key": "k", "usage": usage}], "gemini-2.5-flash")
    assert fields["costUsd"] == pytest.approx((2000 * 0.30 + 300 * 2.50) / 1_000_000)


@pytest.mark.asyncio
async def test_a_failed_or_oversized_check_is_an_error_not_a_failure(calls, monkeypatch):
    items = qa.clip_checklist(doc(), "SH1")
    monkeypatch.setattr(check, "get_llm_provider", lambda provider_id: Vision(exc=RuntimeError("quota")))
    job = clip_tests.SimpleNamespace(id="clip-1", project_id="p1", user_id="u1", type="rc3_clip")
    result = await check.run_check(
        job=job, media="clip", items=items, target=(b"mp4", "video/mp4"), sheets=[],
        s3_prefix="rc3/p1/r1/qa", file_name="clip.json",
    )
    assert result["level"] is None and "quota" in result["error"] and result["callKey"] == "rc3/p1/r1/qa/clip.json"

    huge = await check.run_check(
        job=job, media="clip", items=items, target=(b"0" * (qa.MAX_INLINE_BYTES + 1), "video/mp4"), sheets=[],
        s3_prefix="rc3/p1/r1/qa", file_name="clip.json",
    )
    assert huge["error"].startswith("too large to check inline")


@pytest.mark.asyncio
async def test_media_needs_the_gemini_provider(calls):
    async def update(fields):
        return None

    with pytest.raises(rc3_calls.RunStoppedError, match="needs the gemini or openai provider"):
        await rc3_calls.call_stage(
            rc3_calls.CallRecorder("rc3/p1/x", update), provider=Vision([]), provider_id="anthropic",
            model="m", api_key="k", template=ACTIVE_RC3_VISUAL_QA_PROMPT, stage="rc3_visual_qa",
            schema_name="visual_qa", file_name="f.json", payload={}, schema=qa.reply_schema(),
            validator=qa.reply_errors, media=[(b"x", "image/png")],
        )


# --- the handlers --------------------------------------------------------------------------


def _vision(monkeypatch, media_items, **changed):
    vision = Vision()

    async def generate_structured(model, prompt, schema, **kwargs):
        vision.calls.append((model, prompt, kwargs))
        return {"answers": answering(media_items, **changed)}, Usage(2000, 300, 2300)

    vision.generate_structured = generate_structured
    monkeypatch.setattr(check, "get_llm_provider", lambda provider_id: vision)
    return vision


@pytest.mark.asyncio
async def test_a_drawn_keyframe_is_checked_with_the_gate_and_left_alone_without(env, calls, monkeypatch):  # noqa: F811
    env.runs.direction.update(doc())
    vision = _vision(monkeypatch, qa.keyframe_checklist(doc(), "SH1"), q2="no")
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_enabled", True)

    result = await frame_handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed" and env.runs.frame["status"] == "done"
    checked = env.runs.frame["visualQa"]
    assert checked["level"] == "hard" and [f["id"] for f in checked["findings"]] == ["q2"]
    parts = vision.calls[0][1][0]["parts"]
    assert len(parts) == 3  # text, Mira's sheet (the background is not a character), the frame

    monkeypatch.setattr(frame_handler.settings, "rc3_visual_qa_enabled", False)
    env.runs.frame.pop("visualQa")
    await frame_handler.process_rc3_frame("frame-1")
    assert "visualQa" not in env.runs.frame and len(vision.calls) == 1


@pytest.mark.asyncio
async def test_a_clip_is_checked_before_it_is_done_and_a_failed_check_keeps_it_done(calls, monkeypatch):
    state = clip_tests.env.__wrapped__(monkeypatch)
    state.runs.direction.update(doc())
    downloads = []

    async def fake_download(url):
        downloads.append(url)
        return b"\x89PNG\r\n\x1a\nsheet"

    monkeypatch.setattr(clip_handler, "download_image", fake_download)
    monkeypatch.setattr(clip_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc3_visual_qa_enabled", True)
    vision = _vision(monkeypatch, qa.clip_checklist(doc(), "SH1"), q2="yes")

    await clip_handler.process_rc3_clip(state.job.id)

    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["visualQa"]["media"] == "clip"
    assert [f["kind"] for f in clip["visualQa"]["findings"]] == ["crowd"]
    assert vision.calls[0][1][0]["parts"][-1]["inline_data"]["mime_type"] == "video/mp4"
    assert len(downloads) == 1  # only Mira's sheet

    monkeypatch.setattr(check, "get_llm_provider", lambda provider_id: Vision(exc=RuntimeError("down")))
    state.runs.clips["SH1"].update({"status": "queued"})
    await clip_handler.process_rc3_clip(state.job.id)
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done" and "down" in clip["visualQa"]["error"]


def test_calibration_script_exports_answered_rows_and_scores_a_labelled_csv(tmp_path, capsys):
    from scripts import rc3_visual_qa_calibrate as script

    items = qa.keyframe_checklist(doc(), "SH1")
    stored = {"items": items, "answers": answering(items, q1="no")}
    rows = script.rows_from([{"shotId": "SH1", "visualQa": stored}, {"shotId": "SH2"}], [])
    assert len(rows) == len(items) and rows[0]["model"] == "fail"

    path = tmp_path / "labels.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = script.csv.DictWriter(f, fieldnames=script.COLUMNS)
        writer.writeheader()
        writer.writerows({**r, "pd": "fail" if r["id"] == "q1" else "pass"} for r in rows)
    assert script.score(str(path)) == 0
    table = capsys.readouterr().out.splitlines()
    assert table[0].split() == ["kind", "n", "kappa", "ready"]
    assert {line.split()[0] for line in table[1:]} == {i["kind"] for i in items}
    assert all(line.split()[-1] == "no" for line in table[1:])  # under 50 items each
