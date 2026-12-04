"""S3-008 (Step 3 M0): with the Step 3 switch off, the requests built for the recorded runs stay byte-identical.

The inputs are recorded: the 2026-11-20 live audit runs of 사방신 ep.1 (``recorded_2026-11-20.json``, calls 01,
02, 03 and 05 and the sheet cards) and the two stored runs of the same episode in ``rc3_source_checks``. From
them this test builds, with this branch's code and default settings, every request the backend makes from Step 1
and Step 2 data and from Step 3's sheets:

- the system text, the schema and the user text of calls 01, 02, 03 and 05, exactly as ``call_stage`` sends
  them (``template.render()`` and ``json.dumps(payload, ensure_ascii=False)``);
- the items each paragraph tags (``sourceItemRefs``, which the sheets step reads);
- the Direction snapshot of the sheet cards (``build_assets``: assets, sources and the sheet pin).

Each one's SHA-256 is compared with ``golden_backend.json``. The goldens were written by this test from the code
as it was before M0 (``RC3_STEP3_WRITE_GOLDEN=1``). A mismatch means a change reached a request with the switch
off: fix the change, never the golden. Regenerate only for a deliberate, recorded change of a request.

One such change so far: the merge of sandbox's PD prompt edits (commit 0721261f, owner decision of 2026-11-24) moved
``system.01``, ``system.01.canon``, ``system.02`` and ``system.02.canon``; the other 46 entries are as before M0. So
calls 01 and 02 are no longer byte-identical to before M0; M0 itself still changes no request.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.core import rc3_direction, rc3_fidelity, rc3_script, rc3_storyboard
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT,
    ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT,
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
    ACTIVE_RC3_STORYBOARD_PROMPT,
    ACTIVE_RC3_STORYBOARD_ROOM_PROMPT,
    direction_template,
)

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = json.loads((FIXTURES / "rc3_step3_regression" / "recorded_2026-11-20.json").read_text(encoding="utf-8"))
GOLDEN_PATH = FIXTURES / "rc3_step3_regression" / "golden_backend.json"
STORED_RUNS = {
    "storedA": json.loads((FIXTURES / "rc3_source_checks" / "sabangsin_paid_check.json").read_text(encoding="utf-8")),
    "storedB": json.loads(
        (FIXTURES / "rc3_source_checks" / "sabangsin_runtime_444b36b9.json").read_text(encoding="utf-8")
    ),
}
WRITE = os.environ.get("RC3_STEP3_WRITE_GOLDEN") == "1"


def _sent(value: Any) -> str:
    """The exact text ``call_stage`` sends for a payload (and the form schemas and records are compared in)."""
    return json.dumps(value, ensure_ascii=False)


def _entities_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Glossary entities rebuilt from the rows call 01 was sent: consecutive rows of one name and type are the
    variants of one entity. The live run kept only the rows, not the glossary document."""
    entities: list[dict[str, Any]] = []
    for row in rows:
        variant = {"id": row["id"], "description": row.get("description", "")}
        if "gender" in row:
            variant["gender"] = row["gender"]
        last = entities[-1] if entities else None
        if last and last["name"] == row.get("name") and last["type"] == row.get("type"):
            last["variants"].append(variant)
        else:
            entities.append({"name": row.get("name"), "type": row.get("type"), "variants": [variant]})
    return entities


def _story_payload(brief: dict[str, Any], paragraphs: list[dict[str, str]], glossary: Any) -> dict[str, Any]:
    return {"brief": brief, "source_bundle": rc3_script.build_source_bundle(paragraphs, glossary), "previous_state": None}


def _script_payload(brief: dict[str, Any], paragraphs: list[dict[str, str]], story_pack: dict[str, Any]) -> dict[str, Any]:
    return {
        "brief": brief,
        "StoryPack": story_pack,
        "editorial_contract": {
            **rc3_script.build_editorial_contract(paragraphs, story_pack),
            **rc3_fidelity.editorial_inputs(None),
        },
        "source": paragraphs,
        "timing_feedback": None,
    }


def _cards_as_docs() -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """The recorded sheet cards as the prop and background docs ``build_assets`` reads, each drawn once."""
    props, backgrounds, items = [], [], []
    for n, card in enumerate(RECORDED["cards"]):
        image = f"https://example.invalid/sheets/{card['id']}.png"
        if card["kind"] == "background":
            backgrounds.append(
                {
                    "id": f"bg{n}",
                    "name": card["label"],
                    "description": card["description"],
                    "matchedLocationId": card["id"],
                    "angles": [{"angle": "medium", "imageRef": image, "sheetDrawnAt": 1000 + n}],
                }
            )
        else:
            category = "object" if card["kind"] == "item" else "character"
            if category == "object":
                items.append(card["id"])
            props.append(
                {
                    "id": f"p{n}",
                    "name": card["id"],
                    "category": category,
                    "description": card["description"],
                    "designSheetImageRef": image,
                    "sheetDrawnAt": 1000 + n,
                }
            )
    return props, backgrounds, items


def built_requests() -> dict[str, str]:
    """Every request the backend builds from the recorded inputs, by name, as the exact text it sends."""
    out: dict[str, str] = {}

    out["system.01"] = ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.render()
    out["system.01.canon"] = ACTIVE_RC3_STORY_UNDERSTANDING_CANON_PROMPT.render()
    out["system.02"] = ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT.render()
    out["system.02.canon"] = ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT.render()
    for one_framing in (False, True):
        for budget in (False, True):
            out[f"system.03.oneFraming={one_framing}.budget={budget}"] = direction_template(one_framing, budget).render()
    out["system.05"] = ACTIVE_RC3_STORYBOARD_PROMPT.render()
    out["system.05.room"] = ACTIVE_RC3_STORYBOARD_ROOM_PROMPT.render()
    for stage in ("story", "adaptation", "direction", "storyboard"):
        out[f"schema.{stage}.gemini"] = _sent(rc3_script.gemini_schema(stage))
        out[f"schema.{stage}.full"] = _sent(rc3_script.full_schema(stage))

    # The live runs: what 01 and 02 were given, rebuilt by this branch's builders.
    for name in ("run1", "run2"):
        run = RECORDED[name]
        glossary = _entities_from_rows(run["glossaryRowsAsSent"])
        out[f"user.01.live.{name}"] = _sent(_story_payload(run["brief"], run["paragraphs"], glossary))
        out[f"user.02.live.{name}"] = _sent(_script_payload(run["brief"], run["paragraphs"], run["storyPack"]))
        for include_names in (False, True):
            out[f"sourceItemRefs.live.{name}.names={include_names}"] = _sent(
                rc3_script.item_refs_by_paragraph(run["paragraphs"], glossary, include_names=include_names)
            )

    # The stored runs: the raw glossary (with role, age category and tags), split both ways.
    brief = RECORDED["run1"]["brief"]
    for name, stored in STORED_RUNS.items():
        for mode in (rc3_script.PARAGRAPH_SPLIT_BLANK, rc3_script.PARAGRAPH_SPLIT_LINE):
            paragraphs = rc3_script.split_paragraphs(stored["text"], mode)
            out[f"paragraphs.{name}.{mode}"] = _sent(paragraphs)
            out[f"user.01.{name}.{mode}"] = _sent(_story_payload(brief, paragraphs, stored["glossary"]))
            out[f"user.02.{name}.{mode}"] = _sent(_script_payload(brief, paragraphs, stored["storyPack"]))
            for include_names in (False, True):
                out[f"sourceItemRefs.{name}.{mode}.names={include_names}"] = _sent(
                    rc3_script.item_refs_by_paragraph(paragraphs, stored["glossary"], include_names=include_names)
                )

    # Direction (03) and storyboard (05) of live run 2.
    run2 = RECORDED["run2"]
    run_doc = {
        "brief": run2["brief"],
        "script": run2["scriptAsStored"],
        "views": {"story": run2["storyView"]},
        "storyPack": run2["storyPack"],
    }
    out["user.03.live.run2"] = _sent(rc3_direction.direction_payload(run_doc))
    for n, sb in enumerate(run2["storyboardInputs"]):
        direction_doc = {"direction": sb["direction"], "assets": sb["assets"]}
        out[f"user.05.live.run2.{n}"] = _sent(rc3_storyboard.storyboard_payload(run_doc, direction_doc, sb["providerProfile"]))

    # Step 3 -> Direction: the snapshot of the recorded cards.
    props, backgrounds, items = _cards_as_docs()
    out["buildAssets.live.cards"] = _sent(rc3_direction.build_assets(props, backgrounds, items))
    return out


def _digest(text: str) -> dict[str, Any]:
    data = text.encode("utf-8")
    return {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def test_the_step3_switch_is_off_by_default():
    """The regression below is the switch-off behaviour. It runs with default settings, so the switch must
    default to off (S3-001)."""
    assert Settings.model_fields["rc3_step3_foundation_enabled"].default is False


def test_requests_built_for_the_recorded_runs_are_byte_identical():
    current = {name: _digest(text) for name, text in sorted(built_requests().items())}
    if WRITE:
        GOLDEN_PATH.write_text(
            json.dumps(
                {
                    "_comment": (
                        "S3-008: SHA-256 and size of every request built from the recorded runs, written by "
                        "tests/test_rc3_step3_regression.py from the code before M0. Never edit by hand."
                    ),
                    "requests": current,
                },
                ensure_ascii=False,
                indent=1,
            )
            + "\n",
            encoding="utf-8",
        )
        pytest.skip("golden written")
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["requests"]
    assert sorted(current) == sorted(golden), "the set of recorded requests changed"
    changed = [name for name in golden if current[name] != golden[name]]
    assert changed == [], f"requests changed with the Step 3 switch off: {changed}"


def test_the_live_glossary_rows_rebuild_exactly_as_they_were_sent():
    """The live run kept rows, not the glossary: rebuilding entities from them must give the rows back, or the
    01 goldens above would test something other than what was sent."""
    for name in ("run1", "run2"):
        rows = RECORDED[name]["glossaryRowsAsSent"]
        assert rc3_script.source_glossary_rows(_entities_from_rows(rows)) == rows
