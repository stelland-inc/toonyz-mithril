"""Where the deployed-rules tests get their rules (``tests/deployed_rules.py``): a live export when
``RC3_FIRESTORE_RULES_FILE`` names one, otherwise the pinned snapshot outside the repository, whose hash is checked.

These tests use made-up rules files in a temporary folder, never the real snapshot, so they run anywhere. The real
snapshot is read, and its hash checked, by the emulator tests that use it."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from tests import deployed_rules as D

MADE_UP = b"rules_version = '2';\n// a made-up rules file for these tests\n"


@pytest.fixture
def pinned(monkeypatch, tmp_path):
    """A made-up snapshot with its pin, and no variable set."""
    monkeypatch.delenv(D.RULES_ENV, raising=False)
    snapshot = tmp_path / "pinned.rules"
    snapshot.write_bytes(MADE_UP)
    monkeypatch.setattr(D, "SNAPSHOT", snapshot)
    monkeypatch.setattr(D, "SNAPSHOT_SHA256", hashlib.sha256(MADE_UP).hexdigest())
    return snapshot


def test_the_snapshot_is_outside_the_repository_and_named_after_its_pin():
    # Named after its pin: sandbox-live-<date>-<revision>-<hash8>.rules since r4 (runbook R4-R-I5); R1's was sandbox-R1-<hash8>.
    assert re.fullmatch(rf"sandbox-(live-\d{{4}}-\d{{2}}-\d{{2}}-r\d+|R1)-{D.SNAPSHOT_SHA256[:8]}\.rules", D.SNAPSHOT.name)
    assert D.SNAPSHOT.parent.parent == Path.home() / ".mithril"
    checkout = Path(D.__file__).resolve().parents[2]  # tests/ -> mithril-backend/ -> the checkout
    assert checkout not in D.SNAPSHOT.parents


def test_the_pinned_snapshot_is_used_and_named(pinned):
    rules, source = D.deployed_rules()
    assert rules == MADE_UP.decode("utf-8")
    assert source == f"the pinned snapshot {pinned}, {D.SNAPSHOT_IS} (sha256 {D.SNAPSHOT_SHA256})"


def test_a_snapshot_that_is_not_the_pinned_one_fails(pinned):
    pinned.write_bytes(MADE_UP + b"\n")
    with pytest.raises(pytest.fail.Exception, match="not the pinned"):
        D.deployed_rules()


def test_no_rules_at_all_fails_and_never_skips(pinned):
    pinned.unlink()
    with pytest.raises(pytest.fail.Exception, match="no deployed rules at .*set RC3_FIRESTORE_RULES_FILE"):
        D.deployed_rules()


def test_a_named_export_wins_over_the_snapshot_and_is_named(pinned, monkeypatch, tmp_path):
    export = tmp_path / "live.rules"
    export.write_text("rules_version = '2';\n", encoding="utf-8")
    monkeypatch.setenv(D.RULES_ENV, str(export))
    rules, source = D.deployed_rules()
    digest = hashlib.sha256(export.read_bytes()).hexdigest()
    assert rules == "rules_version = '2';\n"
    assert source == f"{D.RULES_ENV}={export} (sha256 {digest})"


def test_a_named_export_that_is_missing_fails(pinned, monkeypatch, tmp_path):
    monkeypatch.setenv(D.RULES_ENV, str(tmp_path / "absent.rules"))
    with pytest.raises(pytest.fail.Exception, match="no deployed rules at"):
        D.deployed_rules()


def test_the_source_is_shown_past_the_capture_and_kept_in_the_report(capsys):
    kept = []
    line = "(a test of report_source itself, not a rules source)"
    D.report_source(line, lambda name, value: kept.append((name, value)), capsys)
    assert kept == [("deployed_rules_source", line)]
    assert capsys.readouterr().out == ""  # printed with the capture disabled, so not captured


def test_the_proposed_rules_are_reported_under_their_own_name(capsys):
    kept = []
    D.report_source("(a proposed source)", lambda name, value: kept.append((name, value)), capsys, "proposed rules")
    assert kept == [("proposed_rules_source", "(a proposed source)")]
