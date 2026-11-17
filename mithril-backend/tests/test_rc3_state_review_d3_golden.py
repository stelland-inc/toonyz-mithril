"""RC4 SA-P4 P4-D-4c (C7, R6): byte parity of the P4-D-3 answer path.

Captured at ``8edd7875`` (P4-D-4b), before P4-D-4c touched ``rc3_state_review``. Over every D-0/D-3 scenario
(``test_rc3_state_review._scenario``, an unmapped move whose repair failed, a rejected repair), for every review item of
a walked scene, it hashes what ``answer_item`` gives for:
- ``keep_inherited``, ``restage`` and ``accept_staged`` (no derived inputs);
- a change of mind on the item's answer;
- three refusals (a stale ``supersedes``, a short reason, an unknown item).

The output is the answer record and the direction's fields, or the refusal's code and status, or the mismatch's
message. P4-D-4c must give every one of them exactly, since an answer that neither accepts a staged value nor supersedes
one keeps the D-3 path (AS-17), and accepting without derived inputs stays 422 ``answer_not_supported``.

Offline and $0; synthetic fixtures only. Regenerate only from the accepted baseline:
    python -m tests.test_rc3_state_review_d3_golden --write
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

from app.core import rc3_state_review as rs
from tests.test_rc3_state_review import CHAINS, _rejected_s03, _review_s03, _scenario
from tests.test_rc3_state_v2_parity import FIX, _compare, _h

GOLDEN = FIX / "d3_answers_golden.json"
COUNT = 199  # every scenario, item, answer, change of mind and refusal
OWNER = {"uid": "owner-1", "role": "owner"}
REASON = "the owner's own reason"


def _doc(records: dict[str, Any], chain: list[dict[str, Any]]) -> dict[str, Any]:
    return {"status": "ready", "direction": {"shots": []}, "directionDigest": "dd", "scriptDigest": "s1",
            "checkErrors": rs.state_codes(records), "stateValidationSummary": rs.summary(records), "stateChain": chain,
            "sceneGraphs": records}


def _call(doc, beats, stored, scene_id, item_id, answer, *, supersedes=None, at, reason=REASON) -> Any:
    try:
        record, fields = rs.answer_item(doc, scene_id=scene_id, item_id=item_id, answer=answer, reason=reason,
                                        supersedes=supersedes, direction_digest="dd", beats=beats, script_current=True,
                                        replaced=False, stored_answers=stored, by=OWNER, at=at, ids={})
        return {"record": record, "fields": fields}
    except rs.StateReviewRefusedError as exc:
        return {"refused": exc.code, "status": exc.status}
    except rs.StateMismatchError as exc:
        return {"mismatch": str(exc)}


async def _sources() -> list[tuple[str, tuple]]:
    out = [(name, await _scenario(name)) for name in CHAINS]
    out.append(("unmapped move, repair failed", await _review_s03()))
    out.append(("rejected repair", await _rejected_s03()))
    return out


def d3_outputs() -> dict[str, str]:
    out: dict[str, str] = {}
    clock = iter(f"2026-11-16T12:{m:02d}:{x:02d}+00:00" for m in range(60) for x in range(60))
    for label, (script, records, chain, beats) in asyncio.run(_sources()):
        doc = _doc(records, chain)
        for scene_id in sorted(records):
            for item in (records[scene_id].get("stateValidation") or {}).get("reviewItems") or []:
                key = f"{label}:{scene_id}:{item['id']}"
                for answer in ("keep_inherited", "restage", "accept_staged"):
                    out[f"{key}:{answer}"] = _h(_call(doc, beats, [], scene_id, item["id"], answer, at=next(clock)))
                first = _call(doc, beats, [], scene_id, item["id"], "keep_inherited", at=next(clock))
                if "record" in first:
                    after = {**doc, **first["fields"]}
                    out[f"{key}:change of mind"] = _h(_call(after, beats, [first["record"]], scene_id, item["id"],
                                                            "restage", supersedes=first["record"]["answerId"],
                                                            at=next(clock)))
                    out[f"{key}:stale supersedes"] = _h(_call(after, beats, [first["record"]], scene_id, item["id"],
                                                              "restage", supersedes=None, at=next(clock)))
                out[f"{key}:short reason"] = _h(_call(doc, beats, [], scene_id, item["id"], "keep_inherited",
                                                      at=next(clock), reason="short"))
            out[f"{label}:{scene_id}:unknown item"] = _h(_call(doc, beats, [], scene_id, "no-such-item",
                                                               "keep_inherited", at=next(clock)))
    return out


def test_the_d3_answer_path_is_byte_identical_to_the_baseline():
    golden = json.loads(GOLDEN.read_text())
    _compare(golden, d3_outputs())
    assert len(golden) == COUNT


def test_the_baseline_is_not_vacuous():
    golden = json.loads(GOLDEN.read_text())
    assert len({v for k, v in golden.items() if k.endswith(":keep_inherited")}) > 5
    assert len({v for k, v in golden.items() if k.endswith(":change of mind")}) > 5


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(d3_outputs(), indent=1, sort_keys=True) + "\n")
        print(f"wrote {GOLDEN}")
