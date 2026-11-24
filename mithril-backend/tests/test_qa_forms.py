"""Master QA plan INF-4 (intent rc3-qa-has-no-known-answer): PD review forms and their scoring."""

import json

import pytest

from app.core import qa_forms
from scripts import qa_forms as cli

SPEC = {
    "formId": "Q2-identity", "title": "Who is this?", "seed": 7,
    "items": [
        {"id": "f1", "test": "CHR-003", "type": "choice", "question": "Who is this?",
         "media": [{"kind": "image", "src": "crops/f1.png"}], "options": ["하윤", "미라", "도겸", "태오"], "expected": "하윤"},
        {"id": "f2", "test": "CHR-003", "type": "choice", "question": "Who is this?",
         "media": [{"kind": "image", "src": "crops/f2.png"}], "options": ["하윤", "미라", "도겸", "태오"], "expected": "태오"},
        {"id": "f3", "test": "REL-007", "type": "yesno", "question": "Mother and daughter, not a couple?"},
        {"id": "f4", "test": "VOI-003", "type": "abx", "question": "Which of A or B is the same person as X?",
         "media": [{"kind": "audio", "src": "a.mp3", "label": "A"}, {"kind": "audio", "src": "b.mp3", "label": "B"},
                   {"kind": "audio", "src": "x.mp3", "label": "X"}], "expected": "B"},
        {"id": "f5", "test": "VOI-006", "type": "order", "question": "Order the takes from flat to sudden change",
         "media": [{"kind": "audio", "src": "1.mp3", "label": "take 1"}, {"kind": "audio", "src": "2.mp3", "label": "take 2"},
                   {"kind": "audio", "src": "3.mp3", "label": "take 3"}],
         "options": ["flat", "gradual", "sudden"], "expected": ["flat", "gradual", "sudden"]},
        {"id": "f6", "test": "AUD-001", "type": "mark", "question": "Mark when the sword hits the ground",
         "media": [{"kind": "video", "src": "drop.mp4"}], "expected": 2.4, "tolerance": 0.25},
        {"id": "f7", "test": "VID-007", "type": "rating", "scale": 5, "question": "Artifacts (5 = none)"},
        {"id": "f8", "test": "VID-007", "type": "text", "question": "Notes"},
    ],
}


def test_the_form_carries_no_answers_and_the_key_carries_them_all():
    form, key = qa_forms.split(SPEC)
    page = qa_forms.render(form)
    assert '"expected"' not in page and "tolerance" not in page
    assert key["items"]["f2"] == {"type": "choice", "test": "CHR-003", "expected": "태오", "tolerance": 0.25}
    assert key["items"]["f5"]["expected"] == ["flat", "gradual", "sudden"]
    assert {i["id"] for i in form["items"]} == {f"f{n}" for n in range(1, 9)}
    assert next(i for i in form["items"] if i["id"] == "f3")["options"] == ["yes", "no", "unsure"]
    with pytest.raises(ValueError):
        qa_forms.render({"items": [SPEC["items"][0]]})  # the spec itself must never be rendered


def test_shuffling_is_seeded_and_can_be_turned_off():
    first, _ = qa_forms.split(SPEC)
    again, _ = qa_forms.split(SPEC)
    assert [i["id"] for i in first["items"]] == [i["id"] for i in again["items"]]
    plain, _ = qa_forms.split({**SPEC, "shuffle": False})
    assert [i["id"] for i in plain["items"]] == [f"f{n}" for n in range(1, 9)]
    assert next(i for i in plain["items"] if i["id"] == "f1")["options"] == ["하윤", "미라", "도겸", "태오"]


def test_markup_from_the_spec_is_escaped():
    form, _ = qa_forms.split({"formId": "x", "items": [
        {"id": "a", "type": "text", "question": "<script>alert(1)</script>"}]})
    page = qa_forms.render(form)
    assert "<script>alert(1)</script>" not in page.split('id="form-data"')[0]
    assert "<\\/script>" in page  # the embedded data cannot close its own script tag


def test_scoring_per_item_and_per_test():
    _, key = qa_forms.split(SPEC)
    answers = {"formId": "Q2-identity", "reviewer": "PD", "submittedAt": "2026-11-15T10:00:00Z", "answers": {
        "f1": "하윤", "f2": "도겸", "f3": "yes", "f4": "B", "f5": ["flat", "sudden", "gradual"], "f6": 2.6,
        "f7": 4, "f8": "a hand melts in the last second"}}
    result = qa_forms.score(key, answers)
    assert result["tests"]["CHR-003"] == {"items": 2, "answered": 2, "accuracy": 0.5, "correct": "1/2"}
    assert result["tests"]["REL-007"] == {"items": 1, "answered": 1, "yesShare": 1.0}
    assert result["tests"]["VOI-003"]["accuracy"] == 1.0
    assert result["tests"]["VOI-006"]["accuracy"] == 0.0
    assert result["tests"]["AUD-001"]["accuracy"] == 1.0  # 0.2 s off, within 0.25
    assert result["tests"]["VID-007"] == {"items": 2, "answered": 2, "meanRating": 4.0, "minRating": 4,
                                          "notes": ["a hand melts in the last second"]}
    unanswered = qa_forms.score(key, {"answers": {}})
    assert unanswered["tests"]["CHR-003"] == {"items": 2, "answered": 0}


def test_the_cli_makes_and_scores(tmp_path):
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")
    page, key = tmp_path / "form.html", tmp_path / "key.json"
    assert cli.main(["make", str(spec), "--out", str(page), "--key", str(key)]) == 0
    assert "Download answers" in page.read_text(encoding="utf-8")
    answers = tmp_path / "answers.json"
    answers.write_text(json.dumps({"answers": {"f1": "하윤"}}, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "scores.json"
    assert cli.main(["score", str(answers), str(key), "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["tests"]["CHR-003"]["correct"] == "1/1"
