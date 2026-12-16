"""D-01 (M0, extends S3-008): the combined-switch test.

The requests of the **driven stages** are built under the exact local switch set, then with each RC3 / RC4 switch
flipped, then with the known interactions flipped together. Driven: the text-stage requests as S3-008 builds them
(calls 01, 02, 03, 05, from its recorded inputs), and over the QA-S1 slice episode the keyframe draws and redraws with
the model calls on their way, the 06 video request, and the clip submits (silent, and voiced with native audio; see
``harness.VOICED_PINNED_FAILURES``). Not driven: sheet requests, the text-stage and direction-reading handlers,
dispatch gates above the handlers, speech alignment, music, sound bed, assembly. The switches no driven request reads
are declared in ``registry.NOT_REACHED`` (an empty footprint is "not reached", not "no effect").

Offline and $0: the providers (LLM, image, Seedance, TTS), S3 uploads, downloads and reads, the run and job services,
credits, Redis and ``get_db`` are recording fakes or refusals; httpx requests are recorded and refused before sending;
the socket layer refuses connections. Settings are built from the local switch set alone (no OS environment, no env
file).

What it proves:
- **Off = byte-identical for every part:** the baseline (the local set, so every new part off) matches the golden
  request by request. A new switch that is off by default must leave all of it unchanged.
- Each switch's **footprint** (the requests it changes, flipped alone) matches the golden, so a switch that starts to
  reach requests it did not reach before is caught.
- **Known interactions are flagged:** every flip that has to take another switch with it says so (``with``), every
  declared pair is recorded together, and a request that two new parts both change must be declared in the registry.
- Nothing is ever sent: no connection is attempted in any configuration.

Adding a switch: one line in ``tests/contracts/switch_matrix/registry.py``, then

    python -m tests.test_rc3_switch_matrix --write-new

which records only what is missing. ``--rewrite`` rewrites everything, baseline included: only for a deliberate,
recorded change of a request, never to make a failure pass.
"""

from __future__ import annotations

import hashlib
import json
import sys
from typing import Any

import pytest

from app.config import Settings
from tests.contracts.switch_matrix import matrix as mx
from tests.contracts.switch_matrix import harness
from tests.contracts.switch_matrix.registry import NOT_REACHED, SWITCHES


@pytest.fixture(scope="module")
def golden() -> dict[str, Any]:
    return json.loads(mx.GOLDEN_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def current() -> dict[str, Any]:
    return mx.compute()


# --- the registry -------------------------------------------------------------------------------------------------


def test_every_switch_of_settings_has_a_registry_line():
    missing = sorted(set(mx.discovered()) - {s.name for s in SWITCHES})
    assert missing == [], f"add one line per switch to tests/contracts/switch_matrix/registry.py: {missing}"


def test_every_registry_line_names_a_real_switch_once():
    names = [s.name for s in SWITCHES]
    assert len(names) == len(set(names)), "a switch is registered twice"
    unknown = sorted(set(names) - set(mx.discovered()))
    assert unknown == [], f"registry lines for switches Settings does not have: {unknown}"
    for s in SWITCHES:
        assert s.stream, s.name
        assert set(s.needs) | set(s.interacts) <= set(names), f"{s.name} names an unregistered switch"


def test_every_new_part_is_off_by_default():
    """A new part (any stream but ``existing``) must be off unless turned on: the baseline is its off state."""
    for s in SWITCHES:
        if s.stream != "existing":
            assert Settings.model_fields[s.name].default is False, s.name


# --- the local switch set -----------------------------------------------------------------------------------------


def test_the_local_switch_set_holds_only_switch_lines():
    env = mx.LOCAL["env"]
    assert env and all(k.endswith("_ENABLED") or k == "RC3_QUALITY_PROFILE" for k in env)
    assert all(v in ("true", "false") for k, v in env.items() if k != "RC3_QUALITY_PROFILE")


def test_the_local_switch_set_builds_valid_settings():
    settings = mx.resolved(mx.local_values())
    assert settings.rc3_quality_profile == mx.LOCAL["env"]["RC3_QUALITY_PROFILE"]
    ignored = sorted(k for k in mx.LOCAL["env"] if k.lower() not in Settings.model_fields)
    assert ignored == mx.LOCAL["notSettingsFields"]


def test_a_switch_set_explicitly_off_resolves_exactly_as_the_local_set():
    """Off = off: writing every locally-off switch as an explicit ``false`` changes no setting, so no request."""
    base = mx.resolved(mx.local_values())
    explicit = dict(mx.local_values())
    for s in SWITCHES:
        if not getattr(base, s.name):
            explicit[s.name] = False
    again = mx.resolved(explicit)
    assert {n: getattr(again, n) for n in Settings.model_fields} == {n: getattr(base, n) for n in Settings.model_fields}


# --- the matrix ---------------------------------------------------------------------------------------------------


def test_no_configuration_attempts_a_connection(current):
    assert current["networkAttempts"] == []


def test_the_baseline_is_byte_identical_to_the_golden(current, golden):
    """Off = byte-identical for every part, under the exact local switch set."""
    assert sorted(current["baseline"]) == sorted(golden["baseline"]), "the set of requests changed"
    changed = sorted(n for n in golden["baseline"] if current["baseline"][n] != golden["baseline"][n])
    assert changed == [], f"requests changed with every new part off: {changed}"


def test_the_baseline_reaches_every_stage(current):
    names = current["baseline"]
    for prefix in ("text.system.", "text.user.01.", "text.user.03.", "text.user.05.",
                   "frame.draw.", "frame.redraw.", "video_request.", "clip.silent_draft.", "clip.voiced."):
        assert any(n.startswith(prefix) for n in names), prefix
    assert sum(n.endswith(".image") for n in names) == 24, "every keyframe draw and redraw sends an image request"
    assert sum(n.endswith(".video") and ".silent_draft." in n for n in names) == 12, "every silent clip is submitted"


def test_every_registered_switch_has_a_recorded_footprint(golden):
    missing = sorted({s.name for s in SWITCHES} - set(golden["flips"]))
    assert missing == [], f"record the new switches: python -m tests.test_rc3_switch_matrix --write-new ({missing})"


@pytest.mark.parametrize("name", [s.name for s in SWITCHES])
def test_each_switch_changes_exactly_its_recorded_requests(name, current, golden):
    if name not in golden["flips"]:
        pytest.skip("not recorded yet (see test_every_registered_switch_has_a_recorded_footprint)")
    assert current["flips"][name] == golden["flips"][name]


def test_every_declared_combination_is_recorded(current, golden):
    assert sorted(current["combinations"]) == sorted(golden["combinations"]), (
        "run python -m tests.test_rc3_switch_matrix --write-new")
    for key, entry in current["combinations"].items():
        assert entry == golden["combinations"][key], key


def test_requests_two_new_parts_both_change_are_declared_interactions(current):
    """A request that two new parts change, where together it differs from each alone, is an interaction: it must be
    declared (``interacts``) on one of the two lines, so it is tested as a pair."""
    declared = set(mx.pairs())
    news = mx.new_parts()
    undeclared = []
    for i, a in enumerate(news):
        for b in news[i + 1:]:
            shared = set(current["flips"][a]["changed"]) & set(current["flips"][b]["changed"])
            if shared and tuple(sorted((a, b))) not in declared:
                undeclared.append((a, b, sorted(shared)[:3]))
    assert undeclared == [], f"declare these interactions in the registry: {undeclared}"


def test_the_switches_no_driven_request_reaches_are_declared(golden):
    """Review M-3: an empty footprint is "not reached", not "no effect"; each one is declared in the registry."""
    empty = {name for name, entry in golden["flips"].items() if not entry["changed"]}
    assert sorted(empty - NOT_REACHED) == [], "declare these in registry.NOT_REACHED (no driven request reads them)"
    assert sorted(NOT_REACHED - empty) == [], "these are reached now: remove them from registry.NOT_REACHED"


def test_the_voiced_dialogue_shots_are_pinned_as_their_known_failure(current):
    """Review M-2: the speaking shots stop after their TTS request (no speech alignment here); exactly these, and
    their TTS request is pinned."""
    import json as _json

    assert sum(n.startswith("clip.voiced.") and n.endswith(".outcome") for n in current["baseline"]) == 12
    baseline = mx.Matrix()
    requests = harness.requests_under(baseline.base_settings, baseline.guard)
    stopped = sorted(
        name.split(".")[2] for name, text in requests.items()
        if name.startswith("clip.voiced.") and name.endswith(".outcome") and harness.VOICED_PINNED_ERROR in text
    )
    assert stopped == list(harness.VOICED_PINNED_FAILURES)
    for shot in harness.VOICED_PINNED_FAILURES:
        tts = [n for n in requests if n.startswith(f"clip.voiced.{shot}.") and n.endswith(".tts")]
        assert tts, f"{shot}: its TTS request is not pinned"
        assert _json.loads(requests[tts[0]])["text"] == {
            "SH002": "“윤아, 오늘도 숲에 갈 거니?”", "SH005": "“그 불, 나에게 넘겨라.”", "SH006": "“누구세요?”"}[shot]
    assert baseline.guard.attempts == []


def test_the_shell_environment_does_not_reach_the_matrix(monkeypatch):
    """Review M-2: exported variables are ignored; the baseline is built from the local switch set alone."""
    clean = mx.Matrix().baseline
    monkeypatch.setenv("VIDEOS_BUCKET", "reviewer-probe-bucket")
    monkeypatch.setenv("RC3_SCENE_GRAPH_ENABLED", "false")
    monkeypatch.setenv("RC3_QUALITY_PROFILE", "legacy")
    dirty = mx.Matrix()
    assert dirty.baseline == clean and dirty.guard.attempts == []


def test_a_module_holding_another_settings_object_gets_the_same_configuration(monkeypatch):
    """Phase gate 59ad1dc2 (-n 4, seed 0): a handler module imported while an earlier test had cleared the settings
    cache holds its own ``Settings`` object. The matrix must configure that one too, or the handler sees no key and
    stops before its request. Here every handler gets a stray object; the baseline must not move."""
    from app.config import Settings as _Settings
    from app.workers.handlers import (
        rc3_clip_generation,
        rc3_frame_generation,
        rc3_video_request_generation,
        rc3_visual_qa_check,
    )

    clean = mx.Matrix().baseline
    for module in (rc3_frame_generation, rc3_clip_generation, rc3_video_request_generation, rc3_visual_qa_check):
        monkeypatch.setattr(module, "settings", _Settings(_env_file=None))
    stray = mx.Matrix()
    assert stray.baseline == clean and stray.guard.attempts == []


def test_a_rebound_client_error_in_dialogue_mux_changes_nothing(monkeypatch, golden):
    """Phase gate bb22064f (-n 4): in a shared worker an earlier test leaves ``dialogue_mux.ClientError`` bound to
    another class, so a "no such key" from the S3 fake was not caught and the voiced lines failed. The TTS cache read
    is faked above the S3 client; with the class rebound, the baseline must not move."""
    from app.core import dialogue_mux

    clean = mx.Matrix().baseline
    monkeypatch.setattr(dialogue_mux, "ClientError", type("OtherClientError", (Exception,), {}))
    rebound = mx.Matrix()
    assert rebound.baseline == clean and rebound.guard.attempts == []
    # Phase gate 065b7995: the native-audio path (always on, so in the baseline) reads the TTS cache through the S3
    # client directly.
    assert rebound.baseline == golden["baseline"] and rebound.guard.attempts == []


def test_no_external_program_runs(monkeypatch, golden):
    """Phase gate bb22064f (Python 3.11 container, where ffmpeg is installed): the matrix treats every external
    program as not installed, on every machine. With ffmpeg "installed", the two paths that run it (clip checks, and
    native audio in the baseline) must still match the golden, and no program may start."""
    import asyncio
    import subprocess

    ran = []
    monkeypatch.setattr("shutil.which", lambda name, *a, **k: f"/usr/bin/{name}")
    real_exec = asyncio.create_subprocess_exec

    async def spy(*a, **k):
        ran.append(a[:1])
        return await real_exec(*a, **k)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: ran.append(a[:1]))
    m = mx.Matrix()
    assert m.baseline == golden["baseline"]  # native audio is always on, so its path is in the baseline
    assert m.run(["rc3_clip_checks_enabled"]) == golden["flips"]["rc3_clip_checks_enabled"]
    assert ran == [] and m.guard.attempts == []


def test_the_request_record_changes_no_request():
    """Stream C C-04 (K-5): the request record is written just before each call, fail-open, and never changes the
    request. With it on, every request of the driven stages has the same text in the same order; the only additions
    are the record writes themselves (refused here, at ``get_db``)."""
    import re

    def by_job(requests):
        out = {}
        for name, text in sorted(requests.items()):
            m = re.match(r"(.*)\.call(\d+)\.(\w+)$", name)
            if m and m.group(3) != "firestore_refused":
                out.setdefault(m.group(1), []).append((int(m.group(2)), m.group(3), text))
        return {job: [(kind, text) for _, kind, text in sorted(calls)] for job, calls in out.items()}

    m = mx.Matrix()
    off = harness.requests_under(m.base_settings, m.guard)
    on_values, _ = mx.flip_values(["rc4_request_record_enabled"], m.base_values, m.base_settings)
    on = harness.requests_under(mx.resolved(on_values), m.guard)
    assert by_job(on) == by_job(off)
    writes = sum(n.endswith(".firestore_refused") for n in on) - sum(n.endswith(".firestore_refused") for n in off)
    assert writes > 0, "the switch wrote no record: the test no longer reaches it"
    assert m.guard.attempts == []


def test_a_png_is_digested_by_its_pixels_other_bytes_by_their_bytes():
    """L5-15: the same pixels compressed otherwise (another zlib, another level) digest the same; another picture, a
    JPEG and bytes that only start like a PNG are told apart by what they are."""
    import io

    from PIL import Image

    def png(colour, **kw):
        out = io.BytesIO()
        Image.new("RGB", (16, 9), colour).save(out, format="PNG", **kw)
        return out.getvalue()

    a, b = png((10, 20, 30)), png((10, 20, 30), compress_level=1)
    assert a != b and harness._digest_bytes(a) == harness._digest_bytes(b)
    assert harness._digest_bytes(a).startswith("png:")
    assert harness._digest_bytes(png((10, 20, 31))) != harness._digest_bytes(a)
    rgba = io.BytesIO()
    Image.new("RGBA", (16, 9), (10, 20, 30, 255)).save(rgba, format="PNG")
    assert harness._digest_bytes(rgba.getvalue()) != harness._digest_bytes(a)  # the mode counts
    wide = io.BytesIO()
    Image.new("RGB", (9, 16), (10, 20, 30)).save(wide, format="PNG")
    assert harness._digest_bytes(wide.getvalue()) != harness._digest_bytes(a)  # the size counts
    jpeg = io.BytesIO()
    Image.new("RGB", (16, 9), (10, 20, 30)).save(jpeg, format="JPEG")
    assert harness._digest_bytes(jpeg.getvalue()) == "sha256:" + hashlib.sha256(jpeg.getvalue()).hexdigest()
    stub = harness.PNG_SIGNATURE + b"not a picture"
    assert harness._digest_bytes(stub) == "sha256:" + hashlib.sha256(stub).hexdigest()
    assert harness._digest_bytes(b"") == "sha256:" + hashlib.sha256(b"").hexdigest()


def _write(only_new: bool) -> None:
    old = json.loads(mx.GOLDEN_PATH.read_text(encoding="utf-8")) if mx.GOLDEN_PATH.exists() else None
    new = mx.compute(old, only_new=only_new)
    if new["networkAttempts"]:
        raise SystemExit(f"refused: a configuration attempted a connection {new['networkAttempts'][:3]}")
    if only_new and old is not None and new["baseline"] != old["baseline"]:
        changed = sorted(n for n in set(old["baseline"]) | set(new["baseline"])
                         if old["baseline"].get(n) != new["baseline"].get(n))
        raise SystemExit(f"refused: the baseline changed ({len(changed)} requests, e.g. {changed[:5]}). A new part must "
                         "leave every request unchanged while off; --rewrite only for a recorded, deliberate change.")
    mx.GOLDEN_PATH.write_text(json.dumps(new, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    added = sorted(set(new["flips"]) - set((old or {}).get("flips") or {}))
    print(f"wrote {mx.GOLDEN_PATH.name}: {len(new['baseline'])} requests, {len(new['flips'])} switches "
          f"({len(added)} new), {len(new['combinations'])} combinations")


if __name__ == "__main__":
    import logging

    logging.disable(logging.CRITICAL)
    if "--write-new" in sys.argv:
        _write(only_new=True)
    elif "--rewrite" in sys.argv:
        _write(only_new=False)
    else:
        raise SystemExit("usage: python -m tests.test_rc3_switch_matrix --write-new | --rewrite")
