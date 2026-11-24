"""RC3 voice sample script: keys only, no network (#1033 step 4)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

import rc3_voice_samples as rs  # noqa: E402

from app.core import rc3_voices  # noqa: E402


def test_one_key_per_listed_voice_narrator_included():
    keys = rs.sample_keys()
    assert len(keys) == 13
    assert [k for _, k in keys] == [f"rc3/voice-samples/{v['id']}.mp3" for v in rc3_voices.load_voices()]
    assert len({k for _, k in keys}) == 13
