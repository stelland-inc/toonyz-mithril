"""CC-13: with CC-13 off, the clip submits equal the **base's**, except the one case the conflict fix changes on purpose.

``fixtures/rc4_cc13_off_baseline.json`` holds, per scenario, the SHA-256 of every Seedance submit the clip handler sent
and of the submit JSON stored beside the clip, on the base commit ``2c330bcea`` (integration/rc4-redesign before CC-13).
It was written by running this same file there with ``RC4_CC13_BASELINE_WRITE=<path>``. On the head,
``rc4_first_frame_voiced_enabled`` is off (its default) and every scenario must hash the same, except:

- **first-frame mode on, a voiced shot with voice references** (an ElevenLabs key and a known speaker): the base sent
  the keyframe as first frame *and* the voice references, which the provider refuses (``ValueError`` in
  ``providers/seedance.py``; this harness's fake provider accepts anything, so the base completed here). The head sends
  that shot in the reference mode with its references (``frameModeReason: reference_audio``). Those scenarios are
  listed in ``CHANGED`` and must differ; ``test_rc4_cc13_first_frame_voice`` asserts what the head sends.

Scenarios: first-frame mode off/on × the shot's lines (none, one speaker, two speakers, a narrator line) × the
ElevenLabs key set or not. The fake voice references follow the real rule (none without a key or a known speaker).
Offline, $0, no provider call.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
from pathlib import Path

import pytest

GOLDEN = Path(__file__).parent / "fixtures" / "rc4_cc13_off_baseline.json"
WRITE = os.environ.get("RC4_CC13_BASELINE_WRITE")
BASE = "2c330bcea"
FOUND = {
    "none": {"mode": None, "reason": None, "speaker": None, "lines": []},
    "single": {"mode": "lipsync", "speaker": "C_A", "reason": None,
               "lines": [{"beat_id": "B2", "text": "도와줘!", "speaker": "C_A"}]},
    "multi": {"mode": "mux", "speaker": None, "reason": "multi_speaker",
              "lines": [{"beat_id": "B1", "text": "누구야", "speaker": "C_A"},
                        {"beat_id": "B2", "text": "나야", "speaker": "C_B"}]},
    "narrator": {"mode": "mux", "speaker": None, "reason": "unknown_speaker",
                 "lines": [{"beat_id": "B1", "text": "누구야", "speaker": "C_A"},
                           {"beat_id": "B2", "text": "밤이었다", "speaker": None}]},
}
CASES = list(itertools.product([False, True], list(FOUND), [False, True]))
# The conflict fix: first-frame mode, a known speaker and a key (references would be sent).
CHANGED = {f"clip f1 {lines} k1" for lines in ("single", "multi", "narrator")}
OUT: dict[str, str] = {}


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=repr).encode()).hexdigest()


def _stored(state) -> dict:
    """The JSON stored beside the clip, without the word error rate each native report names since 2026-12-19 (Steps 6-7
    audit, gap 12): a check of what was heard, not a part of what was sent."""
    out = json.loads(json.dumps(state.json, ensure_ascii=False, default=repr))
    for report in out.values():
        for attempt in (report.get("attempts") or []) if isinstance(report, dict) else []:
            attempt.pop("cer", None)
    return out


def native_env(monkeypatch, found: dict, *, key: bool):
    """The clip handler's harness with native lines ``found`` and fake voice references that follow the real rule:
    one per known speaker, none without an ElevenLabs key. Returns ``(state, reference_calls)``."""
    from app.workers.handlers import rc3_clip_generation as handler
    from app.workers.handlers import rc3_native_audio as rc3_native
    from tests import test_rc3_clip_handler as ct
    from tests import test_rc3_clip_lipsync as lt

    state = lt.lip.__wrapped__(ct.env.__wrapped__(monkeypatch), monkeypatch)
    for frame in state.runs.frames:  # drawn with the shot's character, so first-frame mode keeps it
        frame["references"] = [{"assetId": "CHAR:P1"}, {"assetId": "BG:L1"}]
        frame["inputReferences"] = None
    monkeypatch.setattr(handler.rc3_dialogue, "shot_lines", lambda *a, **k: found)
    monkeypatch.setattr(handler.settings, "elevenlabs_api_key", "el" if key else "")

    class Media:
        async def video_duration(self, path):
            return 5.0

        async def extract_wav(self, media_path, wav_path):
            with open(wav_path, "wb") as f:
                f.write(b"wav")

        async def run_ffmpeg(self, args, label):
            return None

        async def audio_stream(self, path):
            return None

    monkeypatch.setattr(handler, "FfmpegMedia", lambda: Media())

    async def transcribe(audio, filename):
        return [{"text": "w", "start": 0.0, "end": 0.4}]

    calls: list[dict] = []

    async def prepare_references(**kwargs):
        calls.append(kwargs)
        if not kwargs["api_key"]:
            return []
        speakers = dict.fromkeys(x["speaker"] for x in kwargs["found"]["lines"] if x["speaker"])
        return [rc3_native.SpeakerReference(s, f"voice-{s}", kwargs["labels"][s], f"https://cdn/ref-{s}.mp3")
                for s in speakers]

    monkeypatch.setattr(handler, "_transcribe", transcribe)
    monkeypatch.setattr(handler.rc3_native, "prepare_references", prepare_references)
    return state, calls


@pytest.mark.asyncio
@pytest.mark.parametrize("first,lines,key", CASES)
async def test_clip_submits_equal_the_base(monkeypatch, first, lines, key):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    state, _ = native_env(monkeypatch, FOUND[lines], key=key)
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", first)
    if hasattr(handler.settings, "rc4_first_frame_voiced_enabled"):  # the head's CC-13 switch, off
        monkeypatch.setattr(handler.settings, "rc4_first_frame_voiced_enabled", False)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"
    name = f"clip f{first:d} {lines} k{key:d}"
    digest = _hash({"submits": [s.model_dump(mode="json") for inst in ct.FakeSeedance.instances for s, _ in inst.submits],
                    "json": _stored(state)})
    if WRITE:
        OUT[name] = digest
        return
    golden = json.loads(GOLDEN.read_text())["requests"][name]
    if name in CHANGED:
        assert digest != golden, f"{name}: the conflict fix must change this submit"
    else:
        assert digest == golden, f"{name}: the submit differs from the base's"


def test_zz_the_baseline_covers_every_scenario():
    names = {f"clip f{a:d} {b} k{c:d}" for a, b, c in CASES}
    if WRITE:
        assert set(OUT) == names
        Path(WRITE).write_text(json.dumps({"base": BASE, "requests": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE and set(golden["requests"]) == names and len(names) == 16
    assert CHANGED <= names
