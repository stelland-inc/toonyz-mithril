"""SA-P4 P4-C-0: a stamped scene-state failure is ``permanent`` by its type, whatever its text says.

``StampedGraphError`` (no v2 reader registered, an unreadable or tampered stamp, a malformed state, a scene the
engine did not walk) fails the same way on every retry. Its text can name ROOM_UNAVAILABLE, which the text
heuristics read as "unavailable" and so as transient: ``classify`` checks the exception type first, so neither the
text nor a status code can change the class. Every other classification is unchanged. ``state_unavailable`` is the
runtime error code for these failures, defined once, in app/runtime/errors.py.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.runtime import errors

# Messages the engine raises (app/core/rc3_scene_graph.py, app/core/rc3_state_v2.py).
STAMPED_MESSAGES = [
    "walk: a stamped (v2) graph needs its v2 reader, which is registered in P4",
    "not an rc4.1 stamp: no v2 reader applies",
    "the stamp has no complete reader context (missing entry, walk)",
    "the stamp's release 'rc9' is not one the engine knows",
    "shot spec: a ENGINE_ERROR scene has no verified shot states",
    "shot spec: a ROOM_UNAVAILABLE scene has no verified shot states",
    "initial_state: a ROOM_UNAVAILABLE scene with nothing inherited has no verified entry",
    "names_for_shot: character 'c1' is malformed",
    "audio events: no current scene graph holds shot 'SH004'",
    "",
]

# Words and codes every text heuristic of ``classify`` reads as worth retrying, or as rate limiting or policy.
OVERRIDING_TEXT = [
    "ROOM_UNAVAILABLE", "unavailable", "timeout", "timed out", "temporarily", "Service Unavailable",
    "503 Service Unavailable", "504 Gateway Timeout", "status 500 internal error", "bad gateway",
    "connection reset by peer", "Server disconnected without sending a response.", "Empty response from Gemini API",
    "Could not connect to the endpoint URL", "broken pipe", "429 Too Many Requests", "RESOURCE_EXHAUSTED",
    "rate limit", "rejected by content moderation", "safety", "blocked by",
]


class _StampedSubclass(sg.StampedGraphError):
    """A narrower stamped failure: still the type, so still permanent."""


class _StampedTimeoutError(sg.StampedGraphError, TimeoutError):
    """Also a ``TimeoutError``: the stamped type check runs before the timeout check."""


class _StampedConnectionError(sg.StampedGraphError, ConnectionError):
    """Also a ``ConnectionError``: the stamped type check runs before the connection check."""


class StampedGraphError(RuntimeError):
    """A look-alike: the same class name, not the engine's type. The text heuristics classify it as before."""


def _with_status(exc: BaseException, status: int) -> BaseException:
    exc.status_code = status  # type: ignore[attr-defined]
    return exc


# --- 1. stamped failures are permanent ---------------------------------------------------------------------------


@pytest.mark.parametrize("message", STAMPED_MESSAGES)
def test_every_stamped_graph_error_is_permanent(message):
    exc = sg.StampedGraphError(message)
    assert errors.classify(exc) == errors.PERMANENT
    assert errors.retryable(exc) is False


def test_the_errors_the_engine_raises_are_permanent():
    with pytest.raises(sg.StampedGraphError) as unregistered:
        sg._v2("p4c0_never_registered", {})
    with pytest.raises(sg.StampedGraphError) as unwalked:
        rc3_state_v2._require_walked({"passthrough": "ENGINE_ERROR"}, "shot spec")
    for raised in (unregistered.value, unwalked.value):
        assert errors.classify(raised) == errors.PERMANENT


def test_rc3_state_v2_raises_the_same_type():
    assert rc3_state_v2.StampedGraphError is sg.StampedGraphError
    assert errors.classify(rc3_state_v2.StampedGraphError("ROOM_UNAVAILABLE")) == errors.PERMANENT


# --- 2. ROOM_UNAVAILABLE: the regression -------------------------------------------------------------------------


def test_room_unavailable_is_permanent_not_transient():
    """The latent bug P4-C-0 fixes: the message names ROOM_UNAVAILABLE, the text heuristic reads "unavailable" as
    transient, and the job would be retried for a scene that can never be read. Without the type check (or with it
    after the text heuristics) this fails."""
    with pytest.raises(sg.StampedGraphError) as raised:
        rc3_state_v2._require_walked({"passthrough": "ROOM_UNAVAILABLE"}, "shot spec")
    assert "ROOM_UNAVAILABLE" in str(raised.value)
    assert errors.classify(raised.value) == errors.PERMANENT
    assert errors.retryable(raised.value) is False
    # The same text on any other type is still read by the heuristics, as before.
    assert errors.classify(RuntimeError(str(raised.value))) == errors.TRANSIENT


# --- 3. no text, status code or second base changes the class ----------------------------------------------------


@pytest.mark.parametrize("text", OVERRIDING_TEXT)
def test_overriding_text_does_not_change_the_class(text):
    for exc in (sg.StampedGraphError(text), sg.StampedGraphError(f"shot spec: {text} scene"), _StampedSubclass(text)):
        assert errors.classify(exc) == errors.PERMANENT, exc
        assert errors.retryable(exc) is False


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_a_status_code_does_not_change_the_class(status):
    exc = _with_status(sg.StampedGraphError("ROOM_UNAVAILABLE"), status)
    assert errors.status_code(exc) == status
    assert errors.classify(exc) == errors.PERMANENT


@pytest.mark.parametrize("cls", [_StampedSubclass, _StampedTimeoutError, _StampedConnectionError])
def test_the_type_check_comes_first_and_covers_subclasses(cls):
    exc = cls("timed out: ROOM_UNAVAILABLE")
    assert errors.classify(exc) == errors.PERMANENT
    assert errors.retryable(exc) is False


def test_the_type_check_names_the_engines_type():
    """The check matches the engine's class by module and name over the class hierarchy (no import, so the runtime
    module stays free of the scene-graph engine). A rename or move of the class must fail here."""
    assert errors._STAMPED_GRAPH_ERROR == (sg.StampedGraphError.__module__, sg.StampedGraphError.__qualname__)
    assert errors._is_stamped_graph_error(sg.StampedGraphError("x"))
    assert errors._is_stamped_graph_error(_StampedTimeoutError("x"))
    assert not errors._is_stamped_graph_error(StampedGraphError("x"))
    assert not errors._is_stamped_graph_error(RuntimeError("StampedGraphError: ROOM_UNAVAILABLE"))


# --- 4 and 5. every other classification is unchanged ------------------------------------------------------------


@pytest.mark.parametrize("exc,cls", [
    # transient
    (RuntimeError("504 Gateway Timeout"), errors.TRANSIENT),
    (RuntimeError("Server disconnected without sending a response."), errors.TRANSIENT),
    (ConnectionError("reset"), errors.TRANSIENT),
    (TimeoutError(), errors.TRANSIENT),
    (ValueError("Empty response from Gemini API"), errors.TRANSIENT),
    (RuntimeError("Could not connect to the endpoint URL: https://bucket.s3.amazonaws.com"), errors.TRANSIENT),
    (RuntimeError("503 Service Unavailable"), errors.TRANSIENT),
    (_with_status(RuntimeError("upstream"), 502), errors.TRANSIENT),
    (RuntimeError("ROOM_UNAVAILABLE"), errors.TRANSIENT),
    (RuntimeError("shot spec: a ROOM_UNAVAILABLE scene has no verified shot states"), errors.TRANSIENT),
    (StampedGraphError("shot spec: a ROOM_UNAVAILABLE scene has no verified shot states"), errors.TRANSIENT),
    (RuntimeError("StampedGraphError: the room is temporarily unavailable"), errors.TRANSIENT),
    # rate limited
    (RuntimeError("429 Too Many Requests"), errors.RATE_LIMITED),
    (RuntimeError("RESOURCE_EXHAUSTED"), errors.RATE_LIMITED),
    (_with_status(RuntimeError("slow down"), 429), errors.RATE_LIMITED),
    # permanent
    (RuntimeError("401 Unauthorized"), errors.PERMANENT),
    (RuntimeError("API key not valid"), errors.PERMANENT),
    (ValueError("bad shape"), errors.PERMANENT),
    (RuntimeError("model not found"), errors.PERMANENT),
    (_with_status(RuntimeError("no"), 403), errors.PERMANENT),
    (StampedGraphError("the stamp's release 'rc9' is not one the engine knows"), errors.PERMANENT),
    (KeyError("walk"), errors.PERMANENT),
    # policy
    (RuntimeError("The request was rejected by content moderation"), errors.POLICY),
    (RuntimeError("blocked by safety filters"), errors.POLICY),
])
def test_other_classifications_are_unchanged(exc, cls):
    assert errors.classify(exc) == cls
    assert errors.retryable(exc) is (cls in (errors.TRANSIENT, errors.RATE_LIMITED))


# --- the error code ----------------------------------------------------------------------------------------------


def test_state_unavailable_is_defined_once_in_runtime_errors():
    assert errors.STATE_UNAVAILABLE == "state_unavailable"
    backend = Path(errors.__file__).resolve().parents[2]
    literal = re.compile(r"""(["'])state_unavailable\1""")
    found = {str(path.relative_to(backend)): len(literal.findall(path.read_text(encoding="utf-8")))
             for path in sorted((backend / "app").rglob("*.py"))}
    assert {path: count for path, count in found.items() if count} == {"app/runtime/errors.py": 1}
