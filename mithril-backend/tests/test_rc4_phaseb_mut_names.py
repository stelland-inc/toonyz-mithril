"""Phase B mutation survivors, CC-11 record names (``app/core/rc4_record_names.py``, ``app/services/rc4_record_names.py``).

Each test closes survivors of the phase-end campaign on ef6ecdf8a (classification in
``docs/audit/character-identity-2026-12-11/phaseB/survivors/names.md``):

- every age category reaches its own English word (the AGE_WORDS keys and values);
- ``aged`` ignores a script ID that is not a string, even when the job's words hold such a key;
- the service's ``enabled`` reads the settings it is given, and a missing switch reads as off;
- the service logs a failed read once, with its exact message and the traceback.

Invented data, offline, $0.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.config import get_settings
from app.core import rc4_record_names as N  # noqa: N812 - the module under test
from app.services import rc4_record_names as service
from app.services import rc4_render_pins
from tests import test_rc4_cc11_record_names as _cc11

SWITCH = _cc11.SWITCH
entry = _cc11.entry
link = _cc11.link
package = _cc11.package


# --- names-core ---------------------------------------------------------------------------------------------------------


def test_every_age_category_gets_its_own_word():
    """Kills the AGE_WORDS key mutants ('young_child', 'teenager', 'middle_aged', 'elderly') and value mutants
    ('teenager', 'middle-aged', 'elderly'): each category of one person reaches exactly its word."""
    categories = {"C_SMALL": "young_child", "C_PRE": "pre_teen", "C_TEEN": "teenager", "C_YOUNG": "young_adult",
                  "C_MID": "middle_aged", "C_OLD": "elderly"}
    states = {sid.lower(): {"kind": "age", "ageCategory": cat, "modifies": None} for sid, cat in categories.items()}
    lookup = {sid: link(sid.lower()) for sid in categories}
    assert N.age_words(package({"chr_narin": entry(states=states)}, lookup)) == {
        "C_SMALL": "child", "C_PRE": "child", "C_TEEN": "teenager", "C_YOUNG": "young adult",
        "C_MID": "middle-aged", "C_OLD": "elderly"}


@pytest.mark.parametrize("category,word", [("young_child", "child"), ("teenager", "teenager"),
                                           ("middle_aged", "middle-aged"), ("elderly", "elderly")])
def test_each_age_against_a_young_adult_is_two_ages(category, word):
    """The same survivors, one category at a time: the category and a young adult are two ages."""
    states = {"one": {"kind": "age", "ageCategory": category, "modifies": None},
              "two": {"kind": "age", "ageCategory": "young_adult", "modifies": None}}
    lookup = {"C_ONE": link("one"), "C_TWO": link("two")}
    assert N.age_words(package({"chr_narin": entry(states=states)}, lookup)) == {"C_ONE": word, "C_TWO": "young adult"}


def test_aged_ignores_a_script_id_that_is_not_a_string():
    """Kills L92 ``IfExp test -> True``: a non-string script ID never takes a word, even one the job's words hold, and an
    unhashable one does not raise."""
    with N.use({1: "child", "C_A": "child"}):  # type: ignore[dict-item] - a malformed job word on purpose
        assert N.aged(1, "Narin") == "Narin"
        assert N.aged(["C_A"], "Narin") == "Narin"
        assert N.aged("C_A", "Narin") == "Narin (child)"


# --- names-service ------------------------------------------------------------------------------------------------------


def test_enabled_reads_the_settings_it_is_given(monkeypatch):
    """Kills L21 ``IfExp test -> False``: given settings win over the server's."""
    monkeypatch.setattr(get_settings(), SWITCH, False)
    assert service.enabled(SimpleNamespace(**{SWITCH: True})) is True
    assert service.enabled() is False
    monkeypatch.setattr(get_settings(), SWITCH, True)
    assert service.enabled(SimpleNamespace(**{SWITCH: False})) is False
    assert service.enabled() is True


def test_enabled_without_the_switch_is_off():
    """Kills L21 constant ``False -> True``: settings that lack the switch read as off."""
    assert service.enabled(SimpleNamespace()) is False


class _Logger:
    def __init__(self):
        self.warnings: list[tuple[tuple, dict]] = []

    def warning(self, *args, **kwargs):
        self.warnings.append((args, kwargs))


@pytest.mark.asyncio
async def test_a_failed_read_is_logged_once_with_the_traceback(monkeypatch):
    """Kills L32 ``call dropped``, both message constants and ``exc_info`` ``True -> False``."""
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        raise RuntimeError("down")

    fake = _Logger()
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(service, "logger", fake)
    assert await service.words_for_run(object(), "p", "run_7") == {}
    assert fake.warnings == [(("[RC4-NAMES] the age words of run run_7 could not be read",), {"exc_info": True})]


@pytest.mark.asyncio
async def test_a_good_read_logs_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, True)

    async def package_for(*a):
        return package(), None

    fake = _Logger()
    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(service, "logger", fake)
    assert await service.words_for_run(object(), "p", "r") == N.age_words(package())
    assert fake.warnings == []
