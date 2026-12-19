"""RC3 neighbour states for prompt 06 (batch 2, intent rc3-clips-ignore-the-shot-before).

Prompt 06 is told to express each job's "start and end state, before/after connection" from
``job_context``. Mithril calls 06 once for every job of a plan, so it builds one context over all
shots and the package's ``make_context`` sets ``previous_state`` and ``next_state`` to null (the span
starts at the first shot and ends at the last). 06 then writes every provider prompt as a
standalone description and repeats actions the shot before already finished: in the 2026-11-13
batch 1 run the shot after the door was opened began "As she opens the door…".

``neighbour_states`` gives 06 the per-job neighbours the package meant it to have, from the approved
direction: the previous shot's ``exit_state`` and ``composition`` and the next shot's
``entry_state``, with ``same_scene`` so a scene change is not treated as a continuation. The
states are the direction's own prose; the structured scene state is a later batch.

``RC3_NEIGHBOUR_RULES`` is Mithril's own block for the 06 system text, appended after the language
block like the one-framing block for 03, in Korean like the package (the package files stay
byte-identical).

Pure: no I/O.
"""

from __future__ import annotations

from typing import Any

_HEADER = "## 앞뒤 샷과 이어지게 쓰기 (neighbour_states)"

_LINES = (
    "- 입력의 neighbour_states는 job마다 직전 샷의 exit_state·composition, 이번 샷의 entry_state·"
    "exit_state, 다음 샷의 entry_state를 준다. same_scene이 false면 장면이 바뀐다.",
    "- 같은 장면이면 provider_prompt는 직전 샷이 끝난 상태에서 시작한다. 인물의 위치와 자세, 옷차림, "
    "손에 든 물건, 문처럼 상태가 있는 물체를 그대로 이어받는다.",
    "- 직전 샷에서 이미 끝난 행동(예: 문을 연다)을 다시 시작하지 않는다. 이번 샷의 행동만 쓰고 "
    "exit_state에서 끝낸다.",
    "- 직전 샷에 없던 인물이나 물건이 이유 없이 나타나거나, 있던 것이 사라지게 쓰지 않는다. 등장과 "
    "퇴장은 이번 샷의 행동일 때만 쓴다.",
)

RC3_NEIGHBOUR_RULES: str = _HEADER + "\n" + "\n".join(_LINES)


def _side(shot: dict[str, Any] | None, scene_id: Any, *fields: str, goes_on: bool = False) -> dict[str, Any] | None:
    if shot is None:
        return None
    side: dict[str, Any] = {"shot_id": shot.get("shot_id")}
    for name in fields:
        side[name] = shot.get(name)
    side["same_scene"] = shot.get("scene_id") == scene_id or goes_on
    return side


def neighbour_states(
    plan: dict[str, Any], direction: dict[str, Any], going_on: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """One entry per plan job, in plan order: the job's own states and its neighbours'.

    ``going_on`` (``rc4_clip_joins.going_on``): shots that go straight on from the one before although their scene number
    changes; the two then count as one scene here. None: the scene number decides, as before.

    A job's first shot looks back to the shot before it in direction order, its last shot looks
    ahead to the shot after; jobs are contiguous runs of shots (``make_context`` refuses others).
    """
    shots = list(direction.get("shots") or [])
    index = {shot.get("shot_id"): i for i, shot in enumerate(shots)}
    out: list[dict[str, Any]] = []
    for job in plan.get("jobs") or []:
        ids = [sid for sid in job.get("shot_ids") or [] if sid in index]
        if not ids:
            continue
        first, last = index[ids[0]], index[ids[-1]]
        head, tail = shots[first], shots[last]
        before = shots[first - 1] if first > 0 else None
        after = shots[last + 1] if last + 1 < len(shots) else None
        out.append(
            {
                "job_id": job.get("job_id"),
                "shot_ids": ids,
                "entry_state": head.get("entry_state"),
                "exit_state": tail.get("exit_state"),
                "previous": _side(before, head.get("scene_id"), "exit_state", "composition",
                                  goes_on=before is not None and (going_on or {}).get(ids[0]) == before.get("shot_id")),
                "next": _side(after, tail.get("scene_id"), "entry_state",
                              goes_on=after is not None and (going_on or {}).get(after.get("shot_id")) == ids[-1]),
            }
        )
    return out
