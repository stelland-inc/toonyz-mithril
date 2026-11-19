"""RC3 room sets for prompts 05 and 06 (W-1 of ROOM_BIBLE_ARCHITECTURE_RECOMMENDATION, owner 2026-11-19).

The storyboard writer (05) and the video request writer (06) were given only the background's one-line description
("… one single bed …, a small desk, …, one small window, the front door visible"), never the room's fixed
elements, so they placed furniture themselves. On 사방신 ep.1 (direction #7, shot_05) 05 wrote "her smartphone … on a
small desk next to the bed" for a camera facing the bed wall, and the keyframe drew a desk the room has on the
opposite wall (GLOBAL_ROOM_CONTINUITY_TRACE, C; ROOT_CAUSE_MATRIX C1).

``room_sets`` gives each place the names of its fixed elements, from the same place record the keyframe's SET block
reads, so the prose, the SET block and the place check name one set. ``RC3_ROOM_RULES`` is Mithril's block for the 05
and 06 system text, appended after the language block like the neighbour and place-ID blocks, in Korean like the
package (the package files stay byte-identical): name only those elements, never say where one stands (the camera
step places them), and add no other furniture, window or door.

Pure: no I/O.
"""

from __future__ import annotations

from typing import Any

_HEADER = "## 방의 고정 요소 (room_sets)"

_LINES = (
    "- 입력의 room_sets는 장소(location_ref)마다 그 방에 실제로 있는 고정 요소(가구, 창문, 문, 에어컨 등)의 이름을 준다.",
    "- 고정 요소가 어디에 있는지 쓰지 않는다. 어느 벽에 있는지, 무엇의 옆이나 앞이나 아래에 있는지 쓰지 않는다. "
    "고정 요소의 위치는 카메라 단계가 정한다.",
    "- room_sets에 없는 가구, 창문, 문을 새로 넣지 않는다. 소품을 놓을 자리가 필요하면 room_sets에 있는 요소의 이름만 "
    "쓴다(예: room_sets에 nightstand가 있을 때만 'on the nightstand').",
    "- room_sets에 없는 장소는 지금처럼 쓴다.",
)

RC3_ROOM_RULES: str = _HEADER + "\n" + "\n".join(_LINES)


def room_sets(asset_sources: dict[str, dict[str, Any]] | None,
              records: dict[str, dict[str, Any] | None]) -> dict[str, dict[str, Any]]:
    """``{location_ref: {"name", "fixed_elements"}}`` for every background of ``asset_sources`` whose place record
    (``records``, by background doc id) lists elements. Names only, each once, in the record's order; a background
    with no record, or a record with no elements, is left out (05 and 06 then write that place as before)."""
    out: dict[str, dict[str, Any]] = {}
    for asset_id, source in (asset_sources or {}).items():
        if not isinstance(source, dict) or not str(asset_id).startswith("BG:"):
            continue
        record = records.get(str(source.get("docId") or "")) or {}
        names: list[str] = []
        for element in record.get("elements") or []:
            name = " ".join(str((element or {}).get("element") or "").split())
            if name and name not in names:
                names.append(name)
        if names:
            out[str(asset_id).split(":", 1)[1]] = {"name": source.get("name"), "fixed_elements": names}
    return out
