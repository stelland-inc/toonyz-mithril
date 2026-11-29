"""E-02 (D9, the 03 part): with ``rc4_direction_source_paragraphs_enabled`` off, every Direction request is
byte-identical to the base code line's.

The golden (``fixtures/rc4_direction_source/off_requests.json``) was written by this file on the base commit
``59a9518d``, before the switch existed: SHA-256 of every provider call 03 makes (user text, system text, schema,
every keyword), for three runs under three template states. Off must still give exactly those bytes, read no source
text and write nothing new to the direction doc.

Regenerate only on purpose (never to make a change pass):  ``python -m tests.test_rc4_direction_source_off --write``
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

from tests import rc4_direction_source_cases as cases

GOLDEN_PATH = Path(__file__).parent / "fixtures" / "rc4_direction_source" / "off_requests.json"
CASES = [(name, state) for name in cases.RUNS for state in cases.TEMPLATE_STATES]


def _key(name: str, state: str, n: int) -> str:
    return f"{name}.{state}.call{n:02d}"


async def _requests(monkeypatch, name: str, state: str) -> tuple[dict[str, str], list[str], list[dict]]:
    got = await cases.capture(monkeypatch, name, state, source_on=False)
    return {_key(name, state, n): cases.digest(cases.sent(c)) for n, c in enumerate(got.calls)}, got.reads, got.writes


@pytest.mark.asyncio
@pytest.mark.parametrize(("name", "state"), CASES)
async def test_off_sends_the_base_requests(monkeypatch, name, state):
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["requests"]
    digests, reads, writes = await _requests(monkeypatch, name, state)

    assert digests, "03 made no provider call"
    assert digests == {k: v for k, v in golden.items() if k.startswith(f"{name}.{state}.")}
    # Off reads no source text and stores nothing new.
    assert reads == []
    assert not any("sourceParagraphs" in w for w in writes)


def _write() -> None:
    out: dict[str, str] = {}

    class _Patch:
        """A minimal ``monkeypatch`` for the writer, undone after each case."""

        def __init__(self) -> None:
            self.undo: list[tuple[object, str, object]] = []

        def setattr(self, target, attr, value):
            self.undo.append((target, attr, getattr(target, attr)))
            setattr(target, attr, value)

        def close(self):
            for target, attr, value in reversed(self.undo):
                setattr(target, attr, value)

    for name, state in CASES:
        patch = _Patch()
        try:
            digests, _, _ = asyncio.run(_requests(patch, name, state))
        finally:
            patch.close()
        out.update(digests)
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN_PATH.write_text(json.dumps({
        "_comment": "E-02 off: SHA-256 of every 03 provider call, written on the base commit before the switch existed. "
                    "Written by tests/test_rc4_direction_source_off.py --write; never edit by hand.",
        "requests": dict(sorted(out.items())),
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        _write()
    else:
        raise SystemExit("usage: python -m tests.test_rc4_direction_source_off --write")
