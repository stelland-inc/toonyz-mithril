"""RC4 SA-P4 P4-E E3d-3: ``scripts/rc4_continuity_calibrate.py`` (owner decisions D-1 to D-13 and E3-1 to E3-12).

The script runs in-process against ``tests/rc4_calibration_firestore``, an in-memory Firestore: ``get_db`` and the default
service factory refuse in every test, so no real client is ever built and nothing reaches a network. The directions are
real v4 directions (the P4-D-4c zone story) stored as the E3c job stores them under their own enforcement snapshots and
answered through ``answer_item``; the script verifies them with no v2 reader registered."""

from __future__ import annotations

import base64
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.services import firestore as fs
from scripts import rc4_continuity_calibrate as cli
from tests import rc4_calibration_firestore as fake
from tests import test_rc3_state_review_accept as acc
from tests import test_rc3_state_review_enforcement as enf

BACKEND = Path(__file__).resolve().parent.parent
PROJECT = "toonyz-mithril-sandbox"
RECORD = "rc3Calibration/continuityEnforcement"
LABELS, AGGREGATES = "continuityLabels", "continuityCalibration"
EARLY, AT, LATER = "2026-11-16T11:00:00+00:00", "2026-11-17T09:00:00+00:00", "2026-11-18T09:00:00+00:00"
REASON = "the owner checked these items again"
S1, S2 = cal.S1, cal.S2


# --- fixtures: real v4 directions, an in-memory Firestore, no real client ---------------------------------------------


@pytest.fixture(scope="module")
def zone():
    return enf._with_readers(lambda: acc._zone_story(acc.SOME))


def _answered(story, snap, minute, count=2):
    """A direction as the E3c job stores it under ``snap`` (None: staged before E3c, no snapshot), then answered through
    ``answer_item``: an accept of S03X's zone item and a keep of S04X's (the first ``count`` of them), at fixed times.
    ``(doc, stored answers)``."""
    plan = [("S03X", "accept_staged", f"2026-11-16T12:{minute:02d}:00+00:00"),
            ("S04X", "keep_inherited", f"2026-11-16T12:{minute:02d}:30+00:00")][:count]

    def build():
        doc = enf.staged_under(story, snap) if snap is not None else copy.deepcopy(story.doc)
        stored = []
        for scene_id, answer, at in plan:
            item = acc._item(doc, scene_id, "zone")
            record, fields = rs.answer_item(
                doc, scene_id=scene_id, item_id=item["id"], answer=answer, reason=acc.REASON, supersedes=None,
                direction_digest=acc.DIGEST, beats=story.beats, script_current=True, replaced=False,
                stored_answers=stored, by=acc.OWNER, at=at, ids={}, derived=story.derivation())
            doc, stored = {**doc, **fields}, [*stored, record]
        return doc, stored

    return enf._with_readers(build)


@pytest.fixture(scope="module")
def plain(zone):
    return _answered(zone, None, 0)


@pytest.fixture(scope="module")
def under_ok(zone):
    return _answered(zone, enf.snapshot(), 1)


@pytest.fixture(scope="module")
def active(zone):
    return _answered(zone, enf.snapshot({"CT23": S1}), 2)  # its CT23 items were demoted, then the owner answered them


@pytest.fixture(scope="module")
def partly(zone):
    """Staged under CT23 at S1 with only S03X answered: S04X's item is still demoted, so it reproduces only under the
    direction's own stages (one label: a demotion is never a label)."""
    return _answered(zone, enf.snapshot({"CT23": S1}), 3, count=1)


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    """No real client and no default service; the client's settings are the sandbox project with no service account; no
    v2 reader is registered while the script runs; and the variable the env file loads is given back afterwards."""
    def refused(*_args, **_kwargs):
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)
    monkeypatch.setattr(fs, "get_rc3_run_service", refused)
    monkeypatch.setattr(fs.settings, "firebase_project_id", PROJECT)
    monkeypatch.setattr(fs.settings, "firebase_service_account_json", "")
    monkeypatch.setenv("FIREBASE_PROJECT_ID", "before-the-test")
    monkeypatch.setattr(sg, "_V2_READERS", {})
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.transactional())


@pytest.fixture
def db():
    return fake.FakeFirestore()


def _store(db):
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    return service


@pytest.fixture
def store(db):
    return _store(db)


@pytest.fixture
def env(tmp_path):
    path = tmp_path / "sandbox.env"
    path.write_text(f"FIREBASE_PROJECT_ID={PROJECT}\n")
    return str(path)


def put(db, story, direction, project="p", run="r", direction_id="d"):
    doc, answers = direction
    db.put(f"projects/{project}/rc3Runs/{run}", story.run)
    db.put(f"projects/{project}/rc3Runs/{run}/directions/{direction_id}", doc)
    for answer in answers:
        db.put(f"projects/{project}/rc3Runs/{run}/directions/{direction_id}/stateAnswers/{answer['answerId']}", answer)


def ten(db, story, direction):
    """Ten copies of one answered direction: 20 labels, half of them accepts (CT23 is then eligible, OD-3)."""
    for n in range(10):
        put(db, story, direction, direction_id=f"d{n:02d}")


def run_cli(store, env, command, *extra, source="sandbox", project=PROJECT, at=AT):
    """The script's ``main``; ``store`` None leaves the default service factory, which refuses here."""
    argv = [command, "--env-file", env, "--source", source, "--confirm-project", project, *extra]
    return cli.main(argv, service=None if store is None else (lambda: store), now=lambda: at,
                    operator=lambda: "operator-1")


def save(revision):
    return ("--save", "--expect-revision", str(revision), "--owner-uid", "owner-1")


RETURN = ("--rule", "CT23", "--reason", REASON)


def spy(store, monkeypatch):
    calls = []
    for name in ("sync_continuity_labels", "sync_continuity_aggregates", "save_continuity_enforcement"):
        original = getattr(store, name)

        async def wrapped(*args, _name=name, _original=original, **kwargs):
            calls.append(_name)
            return await _original(*args, **kwargs)

        monkeypatch.setattr(store, name, wrapped)
    return calls


# --- E3-8, E3-9, D-9, E3-4, E3-6, E3-12: arguments and guards, all before a client exists --------------------------------


def test_the_script_s_constants_are_the_approved_ones():
    assert cli.SOURCES == cal.SOURCES
    assert cli.SAVE_PROJECTS == frozenset({"toonyz-mithril-sandbox"})
    assert (cli.OK, cli.REFUSED, cli.CONFLICT, cli.PARTIAL) == (0, 1, 2, 3)


BASE = ["--env-file", "x.env", "--source", "sandbox", "--confirm-project", PROJECT]


@pytest.mark.parametrize("argv", [
    [], ["report"], ["unknown"],
    ["report", "--env-file", "x.env", "--source", "sandbox"],
    ["report", "--env-file", "x.env", "--source", "staging", "--confirm-project", PROJECT],
    ["report", *BASE, "--save"],
    ["rebuild", *BASE, "--expect-revision", "-1"],
    ["rebuild", *BASE, "--expect-revision", "one"],
    ["return-to-s2", *BASE, "--rule", "CT23"],
])
def test_a_usage_error_is_a_refusal_never_argparse_s_2(argv, capsys):
    with pytest.raises(SystemExit) as stopped:
        cli.main(argv)
    assert stopped.value.code == cli.REFUSED


@pytest.mark.parametrize("command, extra, why", [
    ("rebuild", ("--save", "--owner-uid", "owner-1"), "--save needs --expect-revision"),
    ("rebuild", ("--save", "--expect-revision", "0"), "--save needs --owner-uid"),
    ("rebuild", ("--save", "--expect-revision", "0", "--owner-uid", "  "), "--owner-uid is empty"),
    ("return-to-s2", (*RETURN, "--save", "--owner-uid", "owner-1"), "--save needs --expect-revision"),
    ("return-to-s2", (*RETURN, "--save", "--expect-revision", "1"), "--save needs --owner-uid"),
])
def test_a_save_needs_the_expected_revision_and_the_owner(env, command, extra, why, capsys):
    assert run_cli(None, env, command, *extra) == cli.REFUSED
    assert why in capsys.readouterr().err


@pytest.mark.parametrize("source, why", [("synthetic", "a synthetic source is never saved"),
                                         ("production", "production saves are not authorized")])
@pytest.mark.parametrize("command, extra", [("rebuild", ()), ("return-to-s2", RETURN)])
def test_synthetic_and_production_saves_are_refused(env, source, why, command, extra, capsys):
    assert run_cli(None, env, command, *extra, *save(0), source=source) == cli.REFUSED
    assert why in capsys.readouterr().err


@pytest.mark.parametrize("source", ["synthetic", "production"])
def test_a_dry_run_reads_any_source_and_only_production_and_sandbox_labels_count(zone, plain, env, db, store, source,
                                                                                 capsys):
    put(db, zone, plain)
    assert run_cli(store, env, "rebuild", source=source) == cli.OK
    out = capsys.readouterr().out
    assert f"labels: 2 ({', '.join(f'{s} {2 if s == source else 0}' for s in cal.SOURCES)})" in out
    assert ("  CT23: 1/2 (50.0%) accepted" if source == "production" else "  CT23: 0/0 accepted") in out
    assert db.writes == 0


def test_only_an_approved_project_is_ever_saved_to(tmp_path, db, store, monkeypatch, capsys):
    other = tmp_path / "other.env"
    other.write_text("FIREBASE_PROJECT_ID=another-project\n")
    monkeypatch.setattr(fs.settings, "firebase_project_id", "another-project")
    assert run_cli(None, str(other), "rebuild", *save(0), project="another-project") == cli.REFUSED
    assert "saves are not approved for project another-project" in capsys.readouterr().err
    assert run_cli(store, str(other), "rebuild", project="another-project") == cli.OK  # a dry run: reads only
    assert db.writes == 0


def test_a_project_scopes_a_dry_run_only(zone, plain, env, db, store, capsys):
    put(db, zone, plain, project="p1")
    put(db, zone, plain, project="p2")
    assert run_cli(None, env, "rebuild", "--project", "p1", *save(0)) == cli.REFUSED
    assert "--project scopes a dry run only" in capsys.readouterr().err
    assert run_cli(store, env, "rebuild", "--project", "p1") == cli.OK
    out = capsys.readouterr().out
    assert "directions of project p1: 1 v4, 1 verified, 0 without labels, 0 unverified" in out
    assert "labels: 2 " in out and "(and no --project)" in out and db.writes == 0


@pytest.mark.parametrize("content, why", [
    (None, "not found"),
    ("OTHER=1\n", "names no FIREBASE_PROJECT_ID"),
    ("FIREBASE_PROJECT_ID=\n", "names no FIREBASE_PROJECT_ID"),
    ("FIREBASE_PROJECT_ID=another-project\n", f"--confirm-project {PROJECT} is not the env file's project "
                                              f"(another-project)"),
])
def test_the_env_file_must_name_the_confirmed_project_or_it_is_never_loaded(tmp_path, content, why, capsys):
    path = tmp_path / "x.env"
    if content is not None:
        path.write_text(content)
    assert run_cli(None, str(path), "report") == cli.REFUSED
    assert why in capsys.readouterr().err
    assert os.environ["FIREBASE_PROJECT_ID"] == "before-the-test"


@pytest.mark.parametrize("configured", ["another-project", ""])
def test_the_client_must_be_configured_for_the_confirmed_project(env, monkeypatch, configured, capsys):
    monkeypatch.setattr(fs.settings, "firebase_project_id", configured)
    assert run_cli(None, env, "report") == cli.REFUSED
    assert f"configured for {configured or '(no project)'}, not {PROJECT}" in capsys.readouterr().err


SECRET = "-----BEGIN PRIVATE KEY-----not-a-real-key"


def _account(**fields):
    return json.dumps({"type": "service_account", "private_key": SECRET, **fields})


@pytest.mark.parametrize("value, code", [
    (_account(project_id=PROJECT), cli.OK),
    (base64.b64encode(_account(project_id=PROJECT).encode()).decode(), cli.OK),
    (_account(project_id="another-project"), cli.REFUSED),
    (_account(), cli.REFUSED),
    ("not a service account", cli.REFUSED),
])
def test_a_configured_service_account_must_be_for_the_confirmed_project(env, db, monkeypatch, value, code, capsys):
    monkeypatch.setattr(fs.settings, "firebase_service_account_json", value)
    assert run_cli(_store(db) if code == cli.OK else None, env, "report") == code
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err and "not-a-real-key" not in captured.out + captured.err


@pytest.mark.parametrize("rule, reason, why", [
    ("CT99", REASON, "CT99 is not a demotable rule"),
    (sorted(cal.NEVER_ACCEPTABLE)[0], REASON, "is not a demotable rule"),
    (sorted(cal.DEMOTION_EXCLUDED)[0], REASON, "is not a demotable rule"),
    ("CT23", " too short ", f"a reason of at least {cal.MIN_REASON} characters"),
])
def test_a_return_needs_a_demotable_rule_and_a_reason(env, rule, reason, why, capsys):
    assert run_cli(None, env, "return-to-s2", "--rule", rule, "--reason", reason) == cli.REFUSED
    assert why in capsys.readouterr().err


DRIVER = r'''
import json
import sys

sys.path.insert(0, sys.argv[1])
from scripts import rc4_continuity_calibrate as cli


def loaded():
    return sorted(m for m in sys.modules if m == "app" or m.startswith("app."))


before = loaded()


def service():
    from app.services import firestore as fs
    from tests import rc4_calibration_firestore as fake

    def refused(*_args, **_kwargs):
        raise AssertionError("a real Firestore client was asked for")

    fs.get_db = refused
    runs = fs.Rc3RunService.__new__(fs.Rc3RunService)
    runs.db = fake.FakeFirestore()
    return runs


argv = ["report", "--env-file", sys.argv[2], "--source", "sandbox", "--confirm-project", sys.argv[3]]
code = cli.main(argv, service=service, now=lambda: "2026-11-17T09:00:00+00:00", operator=lambda: "operator-1")
out = {"code": code, "before": before, "after": loaded()}
if code == 0:
    from app.services import firestore as fs

    out["client"] = fs.settings.firebase_project_id
print(json.dumps(out))
'''


def _driver(tmp_path, in_file, confirm):
    path = tmp_path / "sandbox.env"
    path.write_text(f"FIREBASE_PROJECT_ID={in_file}\n")
    clean = {k: v for k, v in os.environ.items() if not k.startswith("FIREBASE_")}
    done = subprocess.run([sys.executable, "-c", DRIVER, str(BACKEND), str(path), confirm], cwd=tmp_path, env=clean,
                          capture_output=True, text=True, timeout=300)
    assert done.stdout.strip(), done.stderr
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_the_env_file_is_loaded_before_any_app_module_is_imported(tmp_path):
    """In a fresh process: loading the script imports no app module, a refused env file leaves none imported, and the
    settings the client would use are the env file's (they are read only after it is loaded)."""
    loaded = _driver(tmp_path, PROJECT, PROJECT)
    assert (loaded["code"], loaded["before"], loaded["client"]) == (cli.OK, [], PROJECT)
    assert "app.services.firestore" in loaded["after"]
    refused = _driver(tmp_path, "another-project", PROJECT)
    assert (refused["code"], refused["before"], refused["after"]) == (cli.REFUSED, [], [])


# --- report (read only, E3-5) ---------------------------------------------------------------------------------------------


def test_a_report_with_no_record_reads_only_the_record(env, db, store, capsys):
    assert run_cli(store, env, "report") == cli.OK
    out = capsys.readouterr().out
    assert "record: none (a v4 direction job stores an ok snapshot with no rule at S1)" in out
    assert "a v4 direction staged now would store: ok, at S1: none" in out and "history: 0 latest, newest first" in out
    assert (db.reads, db.writes) == (1, 0)
    assert os.environ["FIREBASE_PROJECT_ID"] == PROJECT  # the env file is loaded over the process environment


def test_a_report_shows_the_record_what_a_job_would_store_and_the_history_newest_first(zone, plain, env, db, store,
                                                                                       capsys):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    first_record = db.get(RECORD)
    assert run_cli(store, env, "return-to-s2", *RETURN, *save(1), at=LATER) == cli.OK
    capsys.readouterr()
    writes = db.writes
    assert run_cli(store, env, "report", "--history", "5") == cli.OK
    record, first = db.get(RECORD), db.get(f"{RECORD}/history/000001")
    assert capsys.readouterr().out.splitlines() == [
        "rc4_continuity_calibrate report: read only",
        f"project {PROJECT} (confirmed), source sandbox",
        f"at {AT}, operator operator-1",
        "owner uid -, asserted by the operator, not authenticated (PE-13)",
        f"record: revision 2, updated {LATER}, digest {cal.record_digest(record)}",
        f"  CT23 S2 since {LATER} by owner-1 via script, counting from {LATER}; evidence 10/20 (50.0%); {REASON}",
        "a v4 direction staged now would store: ok, at S1: none",
        "history: 2 latest, newest first",
        f"  revision 2 at {LATER}: return-to-s2 by owner-1 via script, operator operator-1",
        f"    CT23 S1 -> S2, reason: {REASON}",
        f"    labels -, previous record {cal.record_digest(first_record)}",
        f"  revision 1 at {AT}: rebuild by owner-1 via script, operator operator-1",
        "    CT23 S2 -> S1, evidence 10/20 (50.0%)",
        f"    labels {first['labelsDigest']}, previous record -",
    ]
    assert db.writes == writes


@pytest.mark.parametrize("stored, job", [
    # Not the store's shape (D-8), though E3c's snapshot reads its stages (C-4): a job would still stage under CT23.
    ({"version": 1, "rules": {"CT23": {"stage": S1}}}, "ok, at S1: CT23"),
    # A stage E3c cannot read either: a job would stage under nothing (C-3).
    ({"version": 1, "revision": 1, "updatedAt": AT, "rules": {"CT23": {"stage": "S3"}}}, "unavailable, at S1: none"),
])
def test_a_report_on_an_invalid_record_refuses_and_shows_what_a_job_would_store_from_it(env, db, store, stored, job,
                                                                                       capsys):
    db.put(RECORD, stored)
    assert run_cli(store, env, "report") == cli.REFUSED
    captured = capsys.readouterr()
    assert "record: INVALID" in captured.out and "never builds on it or replaces it (D-8)" in captured.out
    assert f"a v4 direction staged now would store: {job}\n" in captured.out
    assert "refused: the stored enforcement record is invalid" in captured.err and db.writes == 0


# --- rebuild: the dry run -------------------------------------------------------------------------------------------------


def test_a_dry_run_writes_nothing_and_shows_what_a_save_would_do(zone, plain, env, db, store, capsys):
    ten(db, zone, plain)
    before = copy.deepcopy(db.docs)
    assert run_cli(store, env, "rebuild") == cli.OK
    out = capsys.readouterr().out
    assert db.writes == 0 and db.docs == before
    assert "directions: 10 v4, 10 verified, 0 without labels, 0 unverified" in out
    assert "  CT23: 10/20 (50.0%) accepted, ready for S1" in out
    assert "changes: revision 0 -> 1\n  CT23 S2 -> S1, evidence 10/20 (50.0%)\n" in out
    assert "dry run: nothing written. To save: --save --expect-revision 0 --owner-uid UID\n" in out


def test_a_dry_run_checks_an_expected_revision_when_one_is_given(zone, plain, env, db, store, capsys):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", "--expect-revision", "3") == cli.CONFLICT
    assert "at revision 0, not --expect-revision 3" in capsys.readouterr().err
    assert run_cli(store, env, "rebuild", "--expect-revision", "0") == cli.OK


def test_the_output_is_the_same_on_every_run(zone, plain, active, env, capsys):
    outputs = []
    for _ in range(2):
        db = fake.FakeFirestore()
        put(db, zone, active, direction_id="d2")  # arranged out of path order
        put(db, zone, plain, direction_id="d1")
        assert run_cli(_store(db), env, "rebuild") == cli.OK
        outputs.append(capsys.readouterr().out)
    assert outputs[0] == outputs[1]
    assert outputs[0].splitlines() == [
        "rc4_continuity_calibrate rebuild: dry run",
        f"project {PROJECT} (confirmed), source sandbox",
        f"at {AT}, operator operator-1",
        "owner uid -, asserted by the operator, not authenticated (PE-13)",
        "record: none (a v4 direction job stores an ok snapshot with no rule at S1)",
        "directions: 2 v4, 2 verified, 0 without labels, 0 unverified",
        "labels: 4 (production 0, sandbox 4, synthetic 0)",
        "rules: 1",
        "  CT23: 2/4 (50.0%) accepted, ready for -",
        "changes: none (no stage changes; the record is not written)",
        "dry run: nothing written. To save: --save --expect-revision 0 --owner-uid UID",
    ]


# --- D-2, E3-10, E3-11: verification under each direction's own snapshot ------------------------------------------------


def test_each_direction_is_verified_under_its_own_snapshot_with_its_own_answers(zone, plain, under_ok, active, partly,
                                                                               env, db, store, capsys):
    put(db, zone, plain, direction_id="d1")
    put(db, zone, under_ok, direction_id="d2")
    put(db, zone, active, direction_id="d3")
    put(db, zone, partly, direction_id="d4")
    assert run_cli(store, env, "rebuild") == cli.OK
    out = capsys.readouterr().out
    assert "directions: 4 v4, 4 verified, 0 without labels, 0 unverified" in out
    assert "labels: 7 (production 0, sandbox 7, synthetic 0)" in out
    for doc, stored in (active, partly):
        swapped = {**doc, rs.ENFORCEMENT_KEY: under_ok[0][rs.ENFORCEMENT_KEY]}
        assert cli.verify(swapped, zone.run, stored) == "not_reproduced"
    assert acc._item(partly[0], "S04X", "zone")["demoted"]["rules"] == ["CT23"]


def _answer_item_reproduces(story, doc, stored):
    """Whether ``answer_item`` gets past its reproduction check on ``doc``: another answer to S03X's zone item, which
    supersedes the stored one."""
    def call():
        item = acc._item(doc, "S03X", "zone")
        try:
            tip = rs.answer_tips(stored).get(item["id"])
            rs.answer_item(doc, scene_id="S03X", item_id=item["id"], answer="restage", reason=acc.REASON,
                           supersedes=(tip or {}).get("answerId"), direction_digest=acc.DIGEST, beats=story.beats,
                           script_current=True, replaced=False, stored_answers=stored, by=acc.OWNER,
                           at="2026-11-16T15:00:00+00:00", ids={}, derived=story.derivation())
        except (rs.StateMismatchError, rs.StateReviewRefusedError):
            return False
        return True

    return enf._with_readers(call)


def _tamper(doc, stored, other, how):
    if how == "a scene's validation changed":
        doc["sceneGraphs"]["S04X"]["stateValidation"]["status"] = "tampered"
    elif how == "an answer missing":
        stored = stored[1:]
    elif how == "a state code added":
        doc["checkErrors"] = [*doc["checkErrors"], "STATE_REVIEW:S03X:CT23"]
    elif how == "the summary changed":
        doc["stateValidationSummary"] = {**doc["stateValidationSummary"], "status": "tampered"}
    elif how == "another direction's snapshot":
        doc[rs.ENFORCEMENT_KEY] = copy.deepcopy(other[rs.ENFORCEMENT_KEY])
    return doc, stored


@pytest.mark.parametrize("name", ["plain", "under_ok", "active", "partly"])
@pytest.mark.parametrize("how", ["as stored", "a scene's validation changed", "an answer missing", "a state code added",
                                 "the summary changed", "another direction's snapshot"])
def test_the_script_verifies_exactly_what_answer_item_reproduces(zone, plain, under_ok, active, partly, name, how):
    directions = {"plain": plain, "under_ok": under_ok, "active": active, "partly": partly}
    other = (under_ok if name in ("active", "partly") else active)[0]
    doc, stored = _tamper(copy.deepcopy(directions[name][0]), copy.deepcopy(directions[name][1]), other, how)
    verified = cli.verify(doc, zone.run, stored) is None
    assert verified is (how == "as stored")
    assert _answer_item_reproduces(zone, doc, stored) is verified


@pytest.mark.parametrize("change, reason", [
    ("the run missing", "run_missing"),
    ("no chain", "no_state_chain"),
    ("no digest", "no_direction_digest"),
    ("an invalid snapshot", "enforcement_invalid"),
    ("two latest answers for one item", "replay_refused (S03X: item"),
    ("an answer missing", "not_reproduced"),
    ("the script changed", "not_reproduced (the script changed after it was staged; the beats it was staged with are "
                           "not stored)"),
])
def test_why_a_direction_is_unverified(zone, under_ok, change, reason):
    doc, stored = copy.deepcopy(under_ok)
    run = copy.deepcopy(zone.run)
    if change == "the run missing":
        run = None
    elif change == "no chain":
        doc["stateChain"] = []
    elif change == "no digest":
        doc.pop("directionDigest")
    elif change == "an invalid snapshot":
        doc[rs.ENFORCEMENT_KEY] = {**doc[rs.ENFORCEMENT_KEY], "status": "maybe"}
    elif change == "two latest answers for one item":
        stored = [*stored, {**stored[0], "answerId": "a-fork"}]
    elif change == "an answer missing":
        stored = stored[:1]
    else:
        stored, run = stored[:1], {**run, "views": {"scriptDigest": "s2"}}  # the direction was staged on s1
    assert cli.verify(doc, run, stored).startswith(reason)
    if change == "an answer missing":
        assert cli.verify(doc, run, stored) == reason  # a current script adds nothing to the reason


@pytest.mark.parametrize("field, bad, code", [("stateRefinements", "yes", "refinements_invalid"),
                                              ("statePeople", {}, "people_invalid"),
                                              pytest.param("stateBoundary", "yes", "boundary_invalid",
                                                           marks=pytest.mark.xfail(strict=True,
                                                                                   reason="PV12b: not built yet"))])
def test_a_malformed_stored_mark_is_unverified_with_its_code_never_a_crash(zone, plain, field, bad, code):
    """PV12-F2b review F2bR-6 (and PV12-F2's line): the pre-check turns replay's refusal into the script's code."""
    doc, stored = copy.deepcopy(plain)
    for record in doc["sceneGraphs"].values():
        if record.get("graph"):
            record[field] = copy.deepcopy(bad)
    assert cli.verify(doc, zone.run, stored) == code


def test_verification_needs_no_registered_reader(zone, plain, under_ok, active, partly):
    assert sg._V2_READERS == {}
    for doc, stored in (plain, under_ok, active, partly):
        assert cli.verify(doc, zone.run, stored) is None
    assert sg._V2_READERS == {}


def test_a_direction_that_gives_no_label_is_not_verified_and_its_answers_are_not_read(zone, plain, env, db, store,
                                                                                    monkeypatch, capsys):
    put(db, zone, (copy.deepcopy(zone.doc), []), direction_id="d0")  # staged, never answered
    put(db, zone, plain, direction_id="d1")
    asked = []
    original = cli._answers

    async def answers(runs, project_id, run_id, direction_id):
        asked.append(direction_id)
        return await original(runs, project_id, run_id, direction_id)

    monkeypatch.setattr(cli, "_answers", answers)
    assert run_cli(store, env, "rebuild") == cli.OK
    assert asked == ["d1"] and "directions: 2 v4, 1 verified, 1 without labels, 0 unverified" in capsys.readouterr().out


def test_an_unknown_verification_error_aborts_before_any_write(zone, plain, env, db, store, monkeypatch, capsys):
    ten(db, zone, plain)

    def broken(*_args, **_kwargs):
        raise RuntimeError("an engine bug")

    monkeypatch.setattr(rs, "replay", broken)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.REFUSED
    assert "failed: RuntimeError: an engine bug. Nothing was written." in capsys.readouterr().err
    assert db.writes == 0


# --- rebuild --save: D-5, D-7, D-10, D-11, E3-3, E3-7 ------------------------------------------------------------------------


def test_a_first_save_writes_the_labels_then_the_aggregates_then_revision_1_with_its_history(zone, plain, env, db, store,
                                                                                            monkeypatch, capsys):
    ten(db, zone, plain)
    calls = spy(store, monkeypatch)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    assert calls == ["sync_continuity_labels", "sync_continuity_aggregates", "save_continuity_enforcement"]
    labels = db.under(LABELS)
    assert len(labels) == 20 and {doc["source"] for doc in labels.values()} == {"sandbox"}
    record, history = db.get(RECORD), db.get(f"{RECORD}/history/000001")
    assert record == cal.calibrate(None, list(labels.values()), at=AT, owner_uid="owner-1", operator="operator-1")[0]
    assert record["revision"] == 1 and record["rules"]["CT23"]["stage"] == S1
    assert history["by"] == {"uid": "owner-1", "via": "script"} and history["operator"] == "operator-1"
    assert history["command"] == "rebuild" and history["labelsDigest"] == cal.labels_digest(labels.values())
    assert db.under(AGGREGATES) == cal.aggregates(labels.values(), record)
    assert rs.staging_enforcement(record, AT)[1] == {"CT23": S1}  # what the next v4 direction job stages under
    out = capsys.readouterr().out
    assert "owner uid owner-1, asserted by the operator, not authenticated (PE-13)" in out
    assert "saved continuityLabels: 20 put, 0 deleted, 0 unchanged" in out
    assert "saved rc3Calibration/continuityEnforcement: revision 1, history/000001" in out


def test_a_second_identical_save_writes_nothing(zone, plain, env, db, store, capsys):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    writes, docs = db.writes, copy.deepcopy(db.docs)
    assert run_cli(store, env, "rebuild", *save(1), at=LATER) == cli.OK
    assert db.writes == writes and db.docs == docs
    out = capsys.readouterr().out
    assert "saved continuityLabels: 0 put, 0 deleted, 20 unchanged" in out
    assert "record: no stage change; nothing written" in out


def test_labels_no_longer_derived_are_removed_and_a_demoted_rule_stays_demoted(zone, plain, env, db, store):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    db.docs.pop(("projects", "p", "rc3Runs", "r", "directions", "d09"))  # a direction deleted since
    assert run_cli(store, env, "rebuild", *save(1)) == cli.OK
    labels = db.under(LABELS)
    assert len(labels) == 18 and "d09" not in {doc["directionId"] for doc in labels.values()}
    assert db.under(AGGREGATES)["CT23"]["labelled"] == 18
    assert db.get(RECORD)["revision"] == 1 and db.get(RECORD)["rules"]["CT23"]["stage"] == S1  # OD-3 rule 7


def test_an_unverified_direction_refuses_a_save_unless_allowed_and_then_its_labels_are_removed(zone, plain, env, db,
                                                                                             store, capsys):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    tampered = copy.deepcopy(plain[0])
    tampered["stateValidationSummary"]["status"] = "tampered"
    db.put("projects/p/rc3Runs/r/directions/d03", tampered)
    capsys.readouterr()
    writes = db.writes
    assert run_cli(store, env, "rebuild", *save(1)) == cli.REFUSED
    captured = capsys.readouterr()
    assert "  unverified: projects/p/rc3Runs/r/directions/d03: not_reproduced\n" in captured.out
    assert "1 direction(s) could not be verified" in captured.err and db.writes == writes
    assert run_cli(store, env, "rebuild", *save(1), "--allow-unverified") == cli.OK
    labels = db.under(LABELS)
    assert len(labels) == 18 and "d03" not in {doc["directionId"] for doc in labels.values()}


@pytest.mark.parametrize("expect", ["1", "7"])
def test_a_stale_expected_revision_is_a_conflict_before_the_scan_and_before_any_write(zone, plain, env, db, store,
                                                                                     expect, capsys):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", "--save", "--expect-revision", expect, "--owner-uid", "owner-1") == \
        cli.CONFLICT
    assert f"not --expect-revision {expect}; nothing was written" in capsys.readouterr().err
    assert (db.reads, db.writes) == (1, 0)


INVALID = {"version": 1, "revision": 1, "rules": {"CT23": {"stage": S1}}}  # not the store's shape (D-8)


@pytest.mark.parametrize("argv", [("rebuild",), ("rebuild", *save(1)), ("return-to-s2", *RETURN),
                                  ("return-to-s2", *RETURN, *save(1))])
def test_an_invalid_stored_record_is_always_refused_and_never_replaced(zone, plain, env, db, store, argv, capsys):
    ten(db, zone, plain)
    db.put(RECORD, INVALID)
    assert run_cli(store, env, *argv) == cli.REFUSED
    assert "the stored enforcement record is invalid" in capsys.readouterr().err
    assert db.get(RECORD) == INVALID and db.writes == 0


def test_a_failed_label_batch_writes_nothing_and_a_failed_aggregate_batch_is_partial_until_a_rerun(zone, plain, env, db,
                                                                                                  store, capsys):
    ten(db, zone, plain)
    db.fail_at_commit = 1  # the labels' only batch
    assert run_cli(store, env, "rebuild", *save(0)) == cli.REFUSED
    assert "failed: ContinuityWriteError" in capsys.readouterr().err and db.writes == 0
    db.fail_at_commit = 3  # this time the labels commit (2) and the aggregates fail (3)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.PARTIAL
    err = capsys.readouterr().err
    assert "partial: ContinuityWriteError" in err and "20 label or aggregate write(s) landed" in err
    assert "it is still at revision 0). Run again with the same arguments to complete it." in err
    assert len(db.under(LABELS)) == 20 and db.under(AGGREGATES) == {} and db.get(RECORD) is None
    db.fail_at_commit = None
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    assert db.get(RECORD)["revision"] == 1 and len(db.under(AGGREGATES)) == 1


def test_a_label_batch_that_fails_after_another_one_committed_is_partial(zone, plain, env, db, store, capsys):
    for n in range(201):  # 402 labels: two batches of at most 400
        put(db, zone, plain, direction_id=f"d{n:03d}")
    db.fail_at_commit = 2
    assert run_cli(store, env, "rebuild", *save(0)) == cli.PARTIAL
    assert "400 label or aggregate write(s) landed" in capsys.readouterr().err
    assert len(db.under(LABELS)) == 400 and db.get(RECORD) is None
    db.fail_at_commit = None
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    assert len(db.under(LABELS)) == 402 and db.get(RECORD)["revision"] == 1


def test_a_change_that_comes_first_is_partial_after_writes_and_a_conflict_without_them(zone, plain, env, db, store,
                                                                                       monkeypatch, capsys):
    ten(db, zone, plain)
    other = {"version": 1, "revision": 1, "updatedAt": AT, "rules": {}}
    original = store.sync_continuity_aggregates

    async def then_another_change(aggregates):
        done = await original(aggregates)
        db.put(RECORD, other)  # another operator's change lands between the aggregates and the transaction
        return done

    monkeypatch.setattr(store, "sync_continuity_aggregates", then_another_change)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.PARTIAL
    err = capsys.readouterr().err
    assert "partial: ContinuityConflictError" in err and "another change came first" in err
    assert db.get(RECORD) == other and len(db.under(LABELS)) == 20
    db.docs.pop(tuple(RECORD.split("/")))
    assert run_cli(store, env, "rebuild", *save(0)) == cli.CONFLICT  # the labels and aggregates are current: no write
    assert "conflict: ContinuityConflictError" in capsys.readouterr().err


def test_the_aggregates_are_computed_under_the_record_the_save_proposes(zone, plain, env, db, store):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    assert run_cli(store, env, "return-to-s2", *RETURN, *save(1), at=EARLY) == cli.OK  # a window before every answer
    returned = db.get(RECORD)
    assert run_cli(store, env, "rebuild", *save(2), at=LATER) == cli.OK  # the same labels demote it again
    record, labels = db.get(RECORD), list(db.under(LABELS).values())
    assert record["revision"] == 3 and record["rules"]["CT23"]["stage"] == S1 and "countFrom" not in record["rules"]["CT23"]
    assert db.under(AGGREGATES) == cal.aggregates(labels, record)
    assert db.under(AGGREGATES)["CT23"]["countFrom"] is None
    assert cal.aggregates(labels, returned)["CT23"]["countFrom"] == EARLY  # what the record before the save would give


# --- return-to-s2: OD-3 rule 7, D-4, E3-12 ------------------------------------------------------------------------------------


def test_a_return_writes_only_the_record_and_its_history_and_opens_a_counting_window(zone, plain, env, db, store, capsys):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    labels, aggregates, writes = db.under(LABELS), db.under(AGGREGATES), db.writes
    assert run_cli(store, env, "return-to-s2", *RETURN, "--expect-revision", "1", at=LATER) == cli.OK  # a dry run
    out = capsys.readouterr().out
    assert db.writes == writes and f"  CT23 S1 -> S2, reason: {REASON}, counting from {LATER}" in out
    assert "aggregates: unchanged now; the next rebuild shows the window (E3-12)" in out
    assert run_cli(store, env, "return-to-s2", *RETURN, *save(1), at=LATER) == cli.OK
    assert db.writes == writes + 2  # the record and history/000002, nothing else
    record, history = db.get(RECORD), db.get(f"{RECORD}/history/000002")
    assert record["revision"] == 2 and record["rules"]["CT23"] == {
        "stage": S2, "since": LATER, "countFrom": LATER, "by": {"uid": "owner-1", "via": "script"}, "reason": REASON,
        "evidence": {"labelled": 20, "accepted": 10, "rate": 0.5}}
    assert (history["command"], history["by"]["uid"], history["operator"]) == ("return-to-s2", "owner-1", "operator-1")
    assert db.under(LABELS) == labels and db.under(AGGREGATES) == aggregates
    assert run_cli(store, env, "rebuild", *save(2), at=LATER) == cli.OK  # no answer after the window: it stays at S2
    assert db.get(RECORD)["revision"] == 2
    assert (db.under(AGGREGATES)["CT23"]["labelled"], db.under(AGGREGATES)["CT23"]["countFrom"]) == (0, LATER)


def test_a_return_is_refused_with_no_record_or_a_rule_not_at_s1_and_is_a_conflict_on_a_stale_revision(zone, plain, env, db,
                                                                                                    store, capsys):
    assert run_cli(store, env, "return-to-s2", *RETURN) == cli.REFUSED
    assert "there is no enforcement record" in capsys.readouterr().err
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    other = next(rule for rule in sorted(cal.DEMOTABLE) if rule != "CT23")
    assert run_cli(store, env, "return-to-s2", "--rule", other, "--reason", REASON, *save(1)) == cli.REFUSED
    assert f"{other} is not at S1" in capsys.readouterr().err
    writes = db.writes
    assert run_cli(store, env, "return-to-s2", *RETURN, *save(0)) == cli.CONFLICT
    assert "at revision 1, not --expect-revision 0" in capsys.readouterr().err and db.writes == writes


def test_a_return_that_meets_another_change_in_its_transaction_is_a_conflict_with_nothing_written(zone, plain, env, db,
                                                                                                store, monkeypatch,
                                                                                                capsys):
    ten(db, zone, plain)
    assert run_cli(store, env, "rebuild", *save(0)) == cli.OK
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.transactional(
        attempts=2, between=lambda: db.put(RECORD, {**db.get(RECORD), "revision": 5})))
    record, writes = db.get(RECORD), db.writes
    assert run_cli(store, env, "return-to-s2", *RETURN, *save(1)) == cli.CONFLICT
    assert "conflict: ContinuityConflictError" in capsys.readouterr().err
    assert db.get(RECORD) == {**record, "revision": 5} and db.writes == writes  # only the test's own (uncounted) change


def test_the_store_under_test_is_the_in_memory_fake(store):
    assert isinstance(store.db, fake.FakeFirestore)
    with pytest.raises(AssertionError, match="real Firestore client"):
        fs.get_db()
    with pytest.raises(AssertionError, match="real Firestore client"):
        cli._service()
