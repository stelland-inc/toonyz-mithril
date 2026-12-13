"""Phase B mutation survivors, CC-7 record voices (``app/core/rc4_record_voice.py``, ``app/services/rc4_record_voice.py``).

Campaign on ef6ecdf8a with ``tests/test_rc4_cc7_record_voices.py`` only; each test below names the survivors it kills.
Offline and $0: invented records, the package reader faked.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.core import rc4_record_voice as V  # noqa: N812 - the module under test
from app.services import rc4_record_voice as service
from app.services import rc4_render_pins
from tests.test_rc4_cc7_record_voices import SWITCH, entry, package

# --- core ---------------------------------------------------------------------------------------------------------------


def test_the_schema_name_is_pinned():
    # voice-core L32 constant 'rc4.record_voice.v1'.
    assert V.SCHEMA == "rc4.record_voice.v1"


@pytest.mark.parametrize("age", [12, {"en": "child"}, ["pre_teen"], True])
def test_an_age_category_that_is_not_text_is_none(age):
    # voice-core L62 IfExp test -> True (a non-text age passed through) and L62 constant None ('' instead of None).
    states = {"age_adult": {"kind": "age", "ageCategory": age, "modifies": None},
              "suit": {"kind": "outfit", "ageCategory": None, "modifies": "age_adult"}}
    pkg = package({"chr_narin": entry(states=states)})
    assert V.speaker_facts(pkg, "C_NARIN")["ageCategory"] is None
    assert V.speaker_facts(pkg, "C_NARIN_SUIT")["ageCategory"] is None


def test_an_age_state_composes_no_base_layer():
    # voice-core L55 IfExp test -> True and L55 constant None: an ID on an age state (no ``modifies``) must compose only
    # shared → its own state; a mutant composes a "states.None" layer, whose facts would then override the shared gender.
    facts = {"shared.gender": {"en": "female"}, "states.None.gender": {"en": "male"}}
    states = {"age_adult": {"kind": "age", "ageCategory": "young_adult", "modifies": None},
              "None": {"kind": "age", "ageCategory": "senior", "modifies": None}}
    pkg = package({"chr_narin": entry(facts=facts, states=states)},
                  {"C_NARIN": {"recordKey": "chr_narin", "stateKey": "age_adult", "approved": True}})
    got = V.speaker_facts(pkg, "C_NARIN")
    assert got["gender"] == "female" and got["ageCategory"] == "young_adult"


# --- service: the switch -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("server", [False, True])
def test_enabled_reads_the_given_settings_not_the_servers(monkeypatch, server):
    # voice-service L23 IfExp test -> False (the given settings ignored) and L23 constant False (a missing switch is on).
    monkeypatch.setattr(get_settings(), SWITCH, server)
    assert service.enabled(SimpleNamespace(**{SWITCH: True})) is True
    assert service.enabled(SimpleNamespace(**{SWITCH: False})) is False
    assert service.enabled(SimpleNamespace()) is False
    assert service.enabled() is server


# --- service: what is logged ---------------------------------------------------------------------------------------------


def _records(caplog):
    return [r for r in caplog.records if r.name == service.logger.name]


@pytest.mark.asyncio
async def test_no_package_is_logged_with_the_reason(monkeypatch, caplog):
    # voice-service L36 If test -> False, L36 constant None, L37 call dropped and L37's three string constants.
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        return None, "NOT_OPTED_IN"

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    with caplog.at_level(logging.INFO, logger=service.logger.name):
        assert await service.facts_for(object(), "p", "run-7") == {}
    got = _records(caplog)
    assert [(r.levelno, r.getMessage()) for r in got] == [
        (logging.INFO, "[RC4-VOICE] no Step 3 package for run run-7 (NOT_OPTED_IN); voices from today's sources")]


@pytest.mark.asyncio
async def test_a_package_read_that_raises_is_logged_with_its_traceback(monkeypatch, caplog):
    # voice-service L34 call dropped, L34's two string constants and L34 constant True (exc_info).
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        raise RuntimeError("down")

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    with caplog.at_level(logging.INFO, logger=service.logger.name):
        assert await service.facts_for(object(), "p", "run-7") == {}
    got = _records(caplog)
    assert [(r.levelno, r.getMessage()) for r in got] == [
        (logging.WARNING, "[RC4-VOICE] the Step 3 package of run run-7 could not be read")]
    assert got[0].exc_info is not None and got[0].exc_info[0] is RuntimeError


@pytest.mark.asyncio
async def test_a_package_unreadable_for_voices_is_logged_with_its_traceback(monkeypatch, caplog):
    # voice-service L42 call dropped, L42's two string constants and L42 constant True (exc_info).
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        return {"lookup": {"C_A": {"recordKey": "k", "stateKey": "s", "approved": True}},
                "entries": {"k": {"kind": "person", "states": "not-a-map"}}}, None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    with caplog.at_level(logging.INFO, logger=service.logger.name):
        assert await service.facts_for(object(), "p", "run-7") == {}
    got = _records(caplog)
    assert [(r.levelno, r.getMessage()) for r in got] == [
        (logging.WARNING, "[RC4-VOICE] the Step 3 package of run run-7 could not be read for voices")]
    assert got[0].exc_info is not None and got[0].exc_info[0] is AttributeError


@pytest.mark.asyncio
async def test_a_readable_package_logs_nothing(monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        return package(), None

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    with caplog.at_level(logging.INFO, logger=service.logger.name):
        assert await service.facts_for(object(), "p", "run-7") == V.facts_of(package())
    assert _records(caplog) == []
