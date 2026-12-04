"""Write ``switch_off_snapshot.json``: the source checks' result for every QA-S1 case, made by the code BEFORE F1-02.

Run it against a ``git archive`` copy of the base commit, never against the worktree::

    git archive fb8451c8 mithril-backend/app | tar -x -C <scratch>
    python -B -I tests/fixtures/rc3_adaptation_rules/make_switch_off_snapshot.py <scratch>/mithril-backend

``tests/test_rc3_adaptation_rules.py`` then checks that today's code, called as the callers call it with the switch
off (no keyword arguments), returns exactly this, case for case.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main(app_root: str) -> None:
    sys.path.insert(0, str(Path(app_root).resolve()))
    from app.core import rc3_source_checks  # the base commit's

    spec = importlib.util.spec_from_file_location("qa_s1_e1", HERE / "qa_s1_e1.py")
    fx = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fx)
    source = Path(rc3_source_checks.__file__).read_bytes()
    out = {
        "madeWith": {"module": "app/core/rc3_source_checks.py", "sha256": hashlib.sha256(source).hexdigest()},
        "cases": {},
    }
    for name in fx.CASES:
        for tagged in (False, True):
            story_pack, script, paragraphs, glossary, brief = fx.case(name, tagged=tagged)
            result = rc3_source_checks.check(story_pack, script, paragraphs, glossary, brief)
            out["cases"][f"{name}{'/tagged' if tagged else ''}"] = rc3_source_checks.stamp(result, "digest", glossary)
    (HERE / "switch_off_snapshot.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main(sys.argv[1])
