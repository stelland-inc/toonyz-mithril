"""D-02 (M10, contract K-8): the offline benchmark harness ``scripts/rc3_benchmark``.

It reads recorded passes only and never makes a provider call; it scores only QA-S1; the draft must-stay list is never
an oracle; the same inputs give the same outputs; the run card is a template that approves nothing.
"""

from __future__ import annotations

import ast
import copy
import json
import socket
import sys
from pathlib import Path

import pytest

from scripts import rc3_benchmark
from scripts.rc3_benchmark import __main__ as cli
from scripts.rc3_benchmark import measures, run_card
from scripts.rc3_benchmark import score as bscore
from scripts.rc3_benchmark import slice as bslice
from tests.contracts.switch_matrix import offline_pass

PACKAGE = Path(rc3_benchmark.__file__).parent


@pytest.fixture(scope="module")
def recorded(tmp_path_factory):
    """One offline recorded pass of the slice (real handlers, faked providers), written once."""
    return offline_pass.write(tmp_path_factory.mktemp("pass") / "offline")


@pytest.fixture
def no_network(monkeypatch):
    attempts = []

    def refuse(*a, **k):
        attempts.append(a)
        raise OSError("benchmark test: no network")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    return attempts


# --- never a provider call ------------------------------------------------------------------------------------------


def test_the_package_imports_only_the_standard_library():
    allowed = set(sys.stdlib_module_names)
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:  # its own modules
                    continue
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in allowed, f"{path.name} imports {name}"


def test_there_is_no_paid_mode():
    """The command line has exactly the four offline commands; anything else is a usage error."""
    for command in ("paid", "run", "pass", "--paid"):
        with pytest.raises(SystemExit) as stop:
            cli.main([command])
        assert stop.value.code == 2


def test_a_dry_run_reads_files_only(recorded, tmp_path, no_network):
    for module in [m for m in sys.modules if m.startswith("scripts.rc3_benchmark")]:
        assert not any(sys.modules[module].__dict__.get(n) for n in ("httpx", "requests", "firestore"))
    summary = bscore.dry_run(recorded, tmp_path / "out")
    assert no_network == []
    assert summary["frames"] == 12 and summary["clips"] == 12 and summary["outsideSlice"] == 0
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["REPORT.md", "scoring_sheet.csv", "summary.json"]


# --- repeatable -----------------------------------------------------------------------------------------------------


def test_the_same_pass_scores_byte_identically(recorded, tmp_path):
    bscore.dry_run(recorded, tmp_path / "a")
    bscore.dry_run(recorded, tmp_path / "b")
    for name in ("REPORT.md", "scoring_sheet.csv", "summary.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name
    summary = json.loads((tmp_path / "a" / "summary.json").read_text(encoding="utf-8"))
    assert set(summary["inputs"]) == {"manifest.json", "frames.json", "clips.json"}
    assert summary["slice"]["fixture"] == bslice.definition()["fixture"]


def test_two_offline_passes_are_the_same_pass(tmp_path):
    a = offline_pass.write(tmp_path / "a")
    b = offline_pass.write(tmp_path / "b")
    for name in ("manifest.json", "frames.json", "clips.json"):
        assert (a / name).read_bytes() == (b / name).read_bytes(), name


def test_compare_reports_only_changed_measures(recorded, tmp_path):
    first = bscore.dry_run(recorded, tmp_path / "a")
    assert bscore.compare(first, first)["differences"] == {}
    other = copy.deepcopy(first)
    other["pass"] = "other"
    other["measures"]["C-REF"]["values"] = {"fail": 12}
    diff = bscore.compare(first, other)["differences"]
    assert list(diff) == ["C-REF"] and diff["C-REF"]["other"] == {"fail": 12}
    other["slice"] = {**other["slice"], "id": "another"}
    with pytest.raises(bscore.PassRefused):
        bscore.compare(first, other)


# --- authorized material and the slice -------------------------------------------------------------------------------


def test_the_slice_is_d11s():
    d = bslice.definition()
    assert d["material"] == "QA-S1" and d["id"] == "D11-QA-S1-v1"
    assert [(s["key"], s["place"], s["timeOfDay"]) for s in d["scenes"]] == [
        ("E1 S01", "하윤의 집 부엌", "morning"), ("E1 S05", "하윤의 집 부엌", "night"),
        ("E1 S04", "은빛 숲", "sunset to night")]
    assert d["scarred"]["name"] == "태오" and "scar on the left cheek" in d["scarred"]["look"]
    assert d["expectedShots"] == 12


def _copy(recorded, tmp_path, **manifest):
    folder = tmp_path / "pass"
    folder.mkdir()
    for name in ("frames.json", "clips.json"):
        (folder / name).write_bytes((recorded / name).read_bytes())
    data = json.loads((recorded / "manifest.json").read_text(encoding="utf-8"))
    data.update(manifest)
    data = {k: v for k, v in data.items() if v is not None}
    (folder / "manifest.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return folder


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"material": "사방신의 수호자"}, "only QA-S1 is authorized"),
        ({"material": "QA-S2"}, "only QA-S1 is authorized"),
        ({"material": None}, "only QA-S1 is authorized"),
        ({"sourceDigest": "0" * 64}, "sourceDigest"),
        ({"sourceDigest": None}, "sourceDigest"),
        ({"slice": "another"}, "slice"),
        ({"sceneMap": {"E1_S01": "E2 S01"}}, "sceneMap"),
        ({"sceneMap": {}}, "sceneMap"),
        ({"schema": "v0"}, "schema"),
        ({"pass": ""}, "pass ID"),
    ],
)
def test_a_pass_outside_the_rules_is_refused_and_nothing_is_written(recorded, tmp_path, change, message):
    folder = _copy(recorded, tmp_path, **change)
    with pytest.raises(bscore.PassRefused, match=message):
        bscore.dry_run(folder, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    assert cli.main(["dry-run", "--pass", str(folder), "--out", str(tmp_path / "out2")]) == 2
    assert not (tmp_path / "out2").exists()


def test_documents_outside_the_slice_are_left_out(recorded, tmp_path):
    folder = _copy(recorded, tmp_path, sceneMap={"E1_S01": "E1 S01"})
    summary = bscore.dry_run(folder, tmp_path / "out")
    assert summary["frames"] == 4 and summary["clips"] == 4 and summary["outsideSlice"] == 16


# --- measurable versus not measurable (D11 condition 2) ---------------------------------------------------------------


def test_the_catalogue_keeps_d11s_classes_and_gaps():
    by_id = {m["id"]: m for m in measures.catalogue()}
    assert {m["outcome"] for m in measures.MEASURES} == {"C", "B", "S"}
    assert all(m["measurable"] == "yes" for m in measures.MEASURES if m["outcome"] in ("C", "B"))
    assert all(m["measurable"] == "partly" for m in measures.MEASURES if m["outcome"] == "S")
    assert {g["what"] for g in measures.GAPS} == {
        "hidden faces", "outfit changes at cited moments", "movement and physical contact", "age states",
        "crowds or groups", "object-by-object room descriptions"}
    assert all(g["measurable"] == "no" and g["kind"] == "gap" for g in measures.GAPS)
    assert by_id["B-MUST-STAY"]["kind"] == "blocked"
    assert len(by_id) == len(measures.catalogue())


def test_every_measure_appears_on_the_sheet_and_gaps_are_never_scored(recorded, tmp_path):
    summary = bscore.dry_run(recorded, tmp_path / "out")
    assert set(summary["measures"]) == {m["id"] for m in measures.catalogue()}
    for gap in measures.GAPS:
        assert summary["measures"][gap["id"]]["values"] == {"not measurable": 1}
    sheet = (tmp_path / "out" / "scoring_sheet.csv").read_text(encoding="utf-8").splitlines()
    assert sheet[0].split(",") == bscore.COLUMNS
    rows = list(__import__("csv").DictReader(sheet))
    assert all(r["ownerScore"] == "" for r in rows), "the harness never fills the owner's score"
    assert all(r["value"] in ("pass", "fail", "not recorded", "", "blocked", "not measurable") for r in rows)


def test_owner_rows_on_a_synthetic_pass_say_there_is_nothing_to_look_at(recorded, tmp_path):
    summary = bscore.dry_run(recorded, tmp_path / "out")
    for m in measures.MEASURES:
        if m["kind"] == "owner":
            assert set(summary["measures"][m["id"]]["values"]) == {"not recorded"}, m["id"]
    real = _copy(recorded, tmp_path, synthetic=False)
    rows = bscore.rows_for(bscore.load_pass(real), bscore.must_stay_list())
    owner = [r for r in rows if r["kind"] == "owner"]
    assert owner and all(r["value"] == "" and r["ownerScore"] == "" for r in owner)
    # The vision model's answer is shown beside the owner's column (here the fake reply's schema error), never as a
    # score.
    assert any(r["modelAnswer"].startswith(("uncalibrated model", "check error")) for r in owner)
    assert bscore._model_answer({"visualQa": {"level": "hard", "findings": [{"kind": "crowd"}]}}) == (
        "uncalibrated model: level=hard; findings: crowd")


# --- the must-stay list is an input, never an oracle while draft -------------------------------------------------------


def test_the_shipped_list_is_a_draft_and_blocks_its_measure(recorded, tmp_path):
    listed = bscore.must_stay_list()
    assert listed["status"] == "draft" and listed["approved"] is False
    assert listed["approvedBy"] is None and listed["approvedAt"] is None
    assert "NOT AN ORACLE" in listed["_comment"]
    summary = bscore.dry_run(recorded, tmp_path / "out")
    assert summary["measures"]["B-MUST-STAY"]["values"] == {"blocked": 1}
    assert summary["mustStay"] == {"status": "draft", "approved": False, "sha256": listed["sha256"]}


@pytest.mark.parametrize("approval", [
    {"status": "approved"},
    {"status": "approved", "approvedBy": "owner"},
    {"status": "draft", "approvedBy": "owner", "approvedAt": "2026-12-01"},
    {"status": "Approved", "approvedBy": "owner", "approvedAt": "2026-12-01"},
])
def test_only_a_complete_owner_approval_unblocks_it(recorded, tmp_path, approval):
    data = json.loads(bscore.MUST_STAY.read_text(encoding="utf-8"))
    data.update(approval)
    path = tmp_path / "list.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert bscore.must_stay_list(path)["approved"] is False
    assert bscore.dry_run(recorded, tmp_path / "out", path)["measures"]["B-MUST-STAY"]["values"] == {"blocked": 1}


def test_an_approved_list_becomes_owner_rows_never_automatic_scores(recorded, tmp_path):
    data = json.loads(bscore.MUST_STAY.read_text(encoding="utf-8"))
    data.update({"status": "approved", "approvedBy": "owner", "approvedAt": "2026-12-01"})
    path = tmp_path / "list.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    rows = [r for r in bscore.rows_for(bscore.load_pass(recorded), bscore.must_stay_list(path))
            if r["measure"] == "B-MUST-STAY"]
    # 8 kitchen keyframes (E1 S01, E1 S05) x 3 objects, each for the owner to score.
    assert len(rows) == 24 and all(r["kind"] == "owner" and r["value"] == "" for r in rows)


# --- the automatic measures on hand-made documents ----------------------------------------------------------------------


def _frame(shot="SH1", scene="E1_S04", refs=None, prompt="", url="https://x/f.png", binding="ok", staging="sent"):
    return {"shotId": shot, "imageUrl": url, "sentPrompt": prompt,
            "references": refs if refs is not None else [{"assetId": "CHAR:T", "imageRef": "t.png"},
                                                         {"assetId": "BG:F", "imageRef": "f.png"}],
            "envTrace": {"staging": {"sceneId": scene, "status": staging}, "binding": {"status": binding, "code": "X"},
                         "backgrounds": [{"assetId": "BG:F", "picture": {"imageRef": "f.png", "view": None}}]}}


def _clip(shot="SH1", scene="E1_S04", start="https://x/f.png", sent=None, prompt="", checks=None):
    sent = sent if sent is not None else [{"assetId": "CHAR:T", "imageRef": "t.png"}, {"assetId": "BG:F", "imageRef": "f.png"}]
    out = {"shotId": shot, "sentPrompt": prompt,
           "envTrace": {"staging": {"sceneId": scene, "status": "sent"},
                        "references": {"sent": [{"kind": "start", "imageRef": start}, *sent]}}}
    if checks is not None:
        out["clipChecks"] = checks
    return out


def _rows(frames, clips):
    data = {"manifest": {"pass": "p", "sceneMap": {"E1_S04": "E1 S04", "E1_S01": "E1 S01", "E1_S05": "E1 S05"},
                         "cast": {"T": "태오"}, "synthetic": True, "material": "QA-S1"},
            "frames": frames, "clips": clips, "inputs": {}}
    return bscore.rows_for(data, bscore.must_stay_list())


def _values(rows, measure):
    return [(r["shot"], r["subject"], r["value"]) for r in rows if r["measure"] == measure]


def test_clip_references_must_equal_the_keyframes_and_start_from_it():
    assert _values(_rows([_frame()], [_clip()]), "C-REF") == [("SH1", "", "pass")]
    dropped = _rows([_frame()], [_clip(sent=[{"assetId": "BG:F", "imageRef": "f.png"}])])
    assert _values(dropped, "C-REF") == [("SH1", "", "fail")]
    assert "keyframe only: ['CHAR:T']" in next(r["detail"] for r in dropped if r["measure"] == "C-REF")
    other_picture = _rows([_frame()], [_clip(sent=[{"assetId": "CHAR:T", "imageRef": "old.png"},
                                                   {"assetId": "BG:F", "imageRef": "f.png"}])])
    assert _values(other_picture, "C-REF") == [("SH1", "", "fail")]
    assert _values(_rows([_frame()], [_clip(start="https://x/other.png")]), "C-REF") == [("SH1", "", "fail")]
    assert _values(_rows([_frame()], []), "C-REF") == [("SH1", "", "not recorded")]


def test_the_scar_and_the_look_must_be_in_the_request():
    rows = _rows([_frame(prompt="LOOK (keep exactly):\n태오: a long scar on the left cheek.\n\nNEXT")],
                 [_clip(prompt="태오 walks in.")])
    assert _values(rows, "C-SCAR-REQ") == [("SH1", "태오 (keyframe)", "pass"), ("SH1", "태오 (clip)", "fail")]
    assert _values(rows, "C-LOOK-REQ") == [("SH1", "태오", "pass")]
    korean = _rows([_frame(prompt="왼쪽 뺨에 긴 흉터")], [])
    assert _values(korean, "C-SCAR-REQ") == [("SH1", "태오 (keyframe)", "pass")]
    assert _values(korean, "C-LOOK-REQ") == [("SH1", "태오", "fail")]
    # The name outside the LOOK block does not count.
    outside = _rows([_frame(prompt="태오 stands.\nLOOK:\nsomeone: hair.\n\n태오")], [])
    assert _values(outside, "C-LOOK-REQ") == [("SH1", "태오", "fail")]
    # Nobody scarred in frame: no scar row.
    assert _values(_rows([_frame(refs=[{"assetId": "CHAR:M", "imageRef": "m.png"}])], []), "C-SCAR-REQ") == []


def test_binding_staging_and_clip_checks_are_read_from_the_trace():
    rows = _rows([_frame(binding="mismatch", staging="dropped")], [_clip(checks={"flags": ["in_clip_cut"]})])
    assert _values(rows, "B-BIND") == [("SH1", "", "fail")]
    assert _values(rows, "S-STAGING") == [("SH1", "keyframe", "fail"), ("SH1", "clip", "pass")]
    assert _values(rows, "S-CLIP-CHECKS") == [("SH1", "", "fail")]
    assert _values(_rows([_frame()], [_clip(checks={"flags": []})]), "S-CLIP-CHECKS") == [("SH1", "", "pass")]
    assert _values(_rows([_frame()], [_clip()]), "S-CLIP-CHECKS") == [("SH1", "", "not recorded")]


def test_the_wall_measure_needs_a_solved_wall_and_a_recorded_view():
    frame = _frame()
    assert _values(_rows([frame], []), "B-WALL") == [("SH1", "", "not recorded")]
    frame["roomSet"] = {"faced": "north"}
    frame["envTrace"]["backgrounds"][0]["picture"]["view"] = "north"
    assert _values(_rows([frame], []), "B-WALL") == [("SH1", "north", "pass")]
    frame["envTrace"]["backgrounds"][0]["picture"]["view"] = "east"
    assert _values(_rows([frame], []), "B-WALL") == [("SH1", "north", "fail")]


def test_morning_and_night_kitchen_must_share_the_background():
    same = _rows([_frame("SH1", "E1_S01"), _frame("SH2", "E1_S05")], [])
    assert _values(same, "B-KITCHEN-SAME") == [("", "", "pass")]
    night = _frame("SH2", "E1_S05")
    night["envTrace"]["backgrounds"] = [{"assetId": "BG:OTHER", "picture": {"imageRef": "o.png"}}]
    assert _values(_rows([_frame("SH1", "E1_S01"), night], []), "B-KITCHEN-SAME") == [("", "", "fail")]
    assert _values(_rows([_frame("SH1", "E1_S01")], []), "B-KITCHEN-SAME") == [("", "", "not recorded")]


# --- the run card ------------------------------------------------------------------------------------------------------


def test_the_run_card_has_every_d2_field_and_approves_nothing(tmp_path):
    text = run_card.card("baseline-1")
    for field in ("Purpose and the acceptance criterion", "Authorized test material", "opted-in project",
                  "Models per step", "Steps run", "Number of calls", "Images", "Video duration",
                  "Estimated cost and its price basis", "Hard spending cap", "Expected evidence and where it is stored",
                  "Stop rule", "Reconciliation", "Owner approval of this card"):
        assert field in text, field
    assert "Not approved. Authorizes nothing." in text
    for line in text.splitlines():
        if line.startswith(("| Hard spending cap", "| Owner approval", "| Approved on")):
            assert line.endswith("NOT GIVEN (owner only) |"), line
    assert "$" not in text, "no cost is filled in"
    assert cli.main(["run-card", "--pass-id", "baseline-1", "--out", str(tmp_path / "card.md")]) == 0
    assert (tmp_path / "card.md").read_text(encoding="utf-8") == text


def test_the_committed_template_is_the_generated_one():
    assert (PACKAGE / "RUN_CARD_TEMPLATE.md").read_text(encoding="utf-8") == run_card.card()


def test_the_command_line_prints_the_slice_and_scores(recorded, tmp_path, capsys, no_network):
    assert cli.main(["slice"]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == "D11-QA-S1-v1"
    assert cli.main(["dry-run", "--pass", str(recorded), "--out", str(tmp_path / "o")]) == 0
    s = tmp_path / "o" / "summary.json"
    assert cli.main(["compare", str(s), str(s)]) == 0
    assert json.loads(capsys.readouterr().out.split("\n", 1)[1])["differences"] == {}
    assert no_network == []


# --- review M-1: the scar is a word, not a substring ---------------------------------------------------------------


@pytest.mark.parametrize("prompt", [
    "태오 runs. Not a jump scare.", "LOOK (keep exactly):\n태오: grey scarf.", "태오 looks scared.",
    "태오 in a scarlet cloak.", "a scarecrow", "SCARF", "unscarred",
])
def test_words_that_only_contain_scar_never_pass(prompt):
    assert bscore.mentions_scar(prompt) is False
    rows = _rows([_frame(prompt=prompt)], [_clip(prompt=prompt)])
    assert [v for _, _, v in _values(rows, "C-SCAR-REQ")] == ["fail", "fail"]


@pytest.mark.parametrize("prompt", [
    "태오: a long scar on the left cheek.", "Scar on the left cheek.", "two scars", "(scar)", "scar.", "왼쪽 뺨에 긴 흉터",
])
def test_the_scar_itself_passes(prompt):
    assert bscore.mentions_scar(prompt) is True
