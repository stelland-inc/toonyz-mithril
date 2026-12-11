"""Where the proposed-rules tests get their rules (``tests/candidate_rules.py``): a named file when
``RC3_FIRESTORE_RULES_CANDIDATE_FILE`` is set, otherwise the pinned revision (``r4`` by default, ``r3`` on request) outside
the repository, whose hash is checked.

These tests use made-up rules files in a temporary folder, never the real candidates, so they run anywhere. The real
candidates are read, and their hashes checked, by the emulator tests that use them."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from tests import candidate_rules as C

MADE_UP = b"rules_version = '2';\n// a made-up rules file for these tests\n"


@pytest.fixture
def pinned(monkeypatch, tmp_path):
    """Made-up r3 and r4 candidates with their pins, and no variable set."""
    monkeypatch.delenv(C.CANDIDATE_ENV, raising=False)
    monkeypatch.delenv(C.REVISION_ENV, raising=False)
    monkeypatch.setattr(C, "CANDIDATES_DIR", tmp_path)
    revisions = {}
    for revision, (name, _pin, what) in C.REVISIONS.items():
        body = MADE_UP + revision.encode()
        (tmp_path / name).write_bytes(body)
        revisions[revision] = (name, hashlib.sha256(body).hexdigest(), what)
    monkeypatch.setattr(C, "REVISIONS", revisions)
    return tmp_path


def test_the_candidates_are_outside_the_repository_and_r4_is_the_default():
    assert C.DEFAULT_REVISION == "r4"
    assert set(C.REVISIONS) == {"r3", "r4"}
    assert C.CANDIDATES_DIR == Path.home() / ".mithril" / "rules-candidates"
    checkout = Path(C.__file__).resolve().parents[2]  # tests/ -> mithril-backend/ -> the checkout
    assert checkout not in C.CANDIDATES_DIR.parents
    for revision, (name, pin, _what) in C.REVISIONS.items():
        assert name == f"sandbox-{revision}.rules"
        assert len(pin) == 64 and int(pin, 16) >= 0


def test_r3_keeps_its_reviewed_pin():
    assert C.REVISIONS["r3"][1] == "f9a0fbcc557c8bb901aa12a680598524c2b1bc1aece62e2fbb7cd8a9bb4d8f94"


def test_the_default_pinned_candidate_is_r4_and_named(pinned):
    rules, source = C.candidate_rules()
    name, pin, what = C.REVISIONS["r4"]
    assert rules == (MADE_UP + b"r4").decode()
    assert source == f"the pinned candidate {pinned / name}, {what} (sha256 {pin})"


def test_r3_can_be_chosen(pinned, monkeypatch):
    monkeypatch.setenv(C.REVISION_ENV, "r3")
    rules, source = C.candidate_rules()
    assert rules == (MADE_UP + b"r3").decode()
    assert "sandbox-r3.rules" in source


def test_an_unknown_revision_fails(pinned, monkeypatch):
    monkeypatch.setenv(C.REVISION_ENV, "r9")
    with pytest.raises(pytest.fail.Exception, match="not a pinned revision"):
        C.candidate_rules()


def test_a_candidate_that_is_not_the_pinned_one_fails(pinned):
    (pinned / "sandbox-r4.rules").write_bytes(MADE_UP + b"r4 changed")
    with pytest.raises(pytest.fail.Exception, match="not the pinned"):
        C.candidate_rules()


def test_no_candidate_at_all_fails_and_never_skips(pinned):
    (pinned / "sandbox-r4.rules").unlink()
    with pytest.raises(pytest.fail.Exception, match="no proposed rules at .*set RC3_FIRESTORE_RULES_CANDIDATE_FILE"):
        C.candidate_rules()


def test_a_named_file_wins_over_the_pinned_candidate_and_is_named(pinned, monkeypatch, tmp_path):
    named = tmp_path / "mutant.rules"
    named.write_text("rules_version = '2';\n", encoding="utf-8")
    monkeypatch.setenv(C.CANDIDATE_ENV, str(named))
    rules, source = C.candidate_rules()
    assert rules == "rules_version = '2';\n"
    assert source == f"{C.CANDIDATE_ENV}={named} (sha256 {hashlib.sha256(named.read_bytes()).hexdigest()})"


def test_a_named_file_that_is_missing_fails(pinned, monkeypatch, tmp_path):
    monkeypatch.setenv(C.CANDIDATE_ENV, str(tmp_path / "absent.rules"))
    with pytest.raises(pytest.fail.Exception, match="no proposed rules at"):
        C.candidate_rules()
