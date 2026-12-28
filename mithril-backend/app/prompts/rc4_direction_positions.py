"""What directing (03) and its editor are told of ``positions`` (spatial ownership, stage 3; ``rc4_direction_positions_enabled``, off).

Until now where somebody should be had to be read out of free sentences. With the switch on, each shot ends with the same
positions as data: who is where and how the doors are, in its first picture and at its end. The words stay; the data says
nothing they do not say, and leaves empty what they leave open. The block is appended last and the reply schema grows by one
field per shot; ``app.core.rc4_direction_positions`` takes it off the reply before the package check, so every later step
sees the shot it always saw. Off: neither the template nor the schema is touched, byte for byte. Pure: no I/O.
"""

from __future__ import annotations

import copy
from typing import Any

from app.prompts.base import PromptTemplate

VERSION = "positions-v1"

FIELD = "positions"
SEEN = ("yes", "partly", "later", "no")
SIDES = ("left", "center", "right")
DEPTHS = ("fore", "mid", "back")
DOOR_STATES = ("open", "ajar", "moving", "closed")
POSTURES = ("standing", "sitting", "kneeling", "lying")

RC4_DIRECTION_POSITIONS_RULES = "\n".join((
    "## 인물과 문의 위치를 자료로도 쓴다 (positions)",
    "- 샷마다 다른 글을 모두 쓴 다음, 맨 끝에 `positions`를 쓴다. 새로 정하는 것이 아니다. 그 샷의 entry_state, composition, focus, "
    "camera_movement, acting, audio_intent, exit_state에 이미 쓴 위치를 그대로 옮긴 자료이며, 글과 다르게 쓰지 않는다. purpose는 보지 않는다. "
    "이 자료 때문에 다른 글을 바꾸거나 덧붙이지 않는다.",
    "- 모든 값은 문자열이다. 글이 말하지 않는 값, 글이 두 가지로 읽히는 값은 빈 문자열 \"\"로 둔다. 짐작해서 채우지 않는다. 비워 두는 것이 "
    "틀리게 쓰는 것보다 낫다. 쓸 인물이나 문이 없으면 빈 배열이다. 정해진 영어 값과 ID는 다른 글의 언어와 상관없이 그대로 쓴다.",
    "- start는 이 샷의 첫 화면, 곧 entry_state의 순간이다. 이 샷에서 나중에 일어나는 일은 start에 쓰지 않는다. composition이 그보다 나중의 "
    "모습(동작이 끝난 뒤의 자리)을 그리면 그 자리는 start에 옮기지 않는다. end는 이 샷이 끝나는 순간, 곧 exit_state의 순간이다. 다음 샷의 첫 "
    "화면이 아니다.",
    "- people에는 이 샷에 있거나, 보이거나, 들어오거나, 목소리가 들리는 인물을 한 번씩 쓴다. 글이 이곳에 없다고 말하는 인물도 쓴다. 이름만 "
    "불리는 인물은 쓰지 않는다. who는 acting의 actor_ref와 같은 인물 ID다. start에 쓴 인물은 end에도 쓴다. exit_state가 다시 말하지 않아도 이 "
    "샷에서 바뀌지 않은 값은 start의 값을 그대로 쓰고, 바뀌었는데 어떻게 끝났는지 알 수 없으면 비운다. 문도 같되, 끝의 상태를 알 수 없는 "
    "문은 end에서 뺀다.",
    "- here: 그 순간 그 인물이 이 장면의 장소에 있으면 \"yes\". 그 장소의 문 바로 바깥에 있는 인물, 이미 들어오고 있는 인물, 아직 보이는 채로 "
    "멀어지는 인물도 \"yes\"다. 아직 오지 않은 인물, 떠나서 더는 보이지 않는 인물, 사라진 인물, 전화나 기억 속의 목소리는 \"no\"다. 떠났는지 "
    "문 바깥에 남았는지 글로 알 수 없는 인물, 꿈이나 기억을 밖에서 지켜보는 인물(카메라의 시선)은 비운다.",
    "- seen(start에만): 첫 화면에서 그 인물이 보이면 \"yes\", 손이나 발, 어깨처럼 몸의 일부만 보이거나 화면 가장자리에 걸리면 \"partly\", 첫 "
    "화면에는 없고 이 샷 동안 화면에 들어오면(일부만이라도) \"later\", 이 샷 내내 화면에 없으면 \"no\". entry_state에 모습이 쓰인 인물은 첫 "
    "화면에 보이는 것이다. \"no\"는 글이 그렇게 말할 때만 쓴다(화면 밖, 목소리만, 닫힌 문 너머, 카메라의 시선). 부르거나 바라보는 상대로만 "
    "나오면 비운다.",
    "- side, depth(start에만): 보는 사람이 볼 때 화면의 어느 쪽인지(left, center, right)와 앞뒤(fore 전경, mid 중경, back 후경). 첫 화면에 보이지 "
    "않으면 비운다. 화면을 가로질러 움직이는 방향, 바라보는 방향, 방의 왼쪽 벽과 오른쪽 벽은 side가 아니다. 다른 인물이나 물건의 자리로 "
    "미루어 쓰지 않는다.",
    "- place: 그 인물이 있는 방. place_plan에 그 방이 있으면 room_id를 그대로 쓰고, 없으면 그곳의 짧은 이름을 쓴다(\"복도\", \"거실\"). 향하는 "
    "곳이나 바라보는 곳이 아니라 지금 있는 곳이다. 글에 방 이름이 없어도 이 장면이 방 하나에서만 벌어지면 그 방을 쓰고, 방이 둘 이상이면 "
    "비운다.",
    "- doorway: 그 인물이 문턱이나 문틀 한가운데에 서 있거나 문턱을 넘고 있는 그 순간에만 그 문. place_plan에 그 문이 있으면 opening_id, "
    "없으면 문의 짧은 이름이다. 이때 place에는 그 인물이 온 쪽의 방을 쓴다. 문 앞이나 문 옆에 서 있거나, 문을 잡고 있거나, 발만 문틈에 넣고 "
    "있으면 비운다.",
    "- posture: standing, sitting, kneeling, lying 가운데 맞는 것. 걷거나 뛰는 인물은 standing이다. 어느 것도 아니면 글의 자세를 짧게 그대로 "
    "쓴다(\"벽에 기댐\", \"쪼그려 앉음\"). 자세가 아니라 동작이면 비운다.",
    "- doors: 글로 상태를 알 수 있는 문만. door는 doorway와 같은 방법으로 부른다. state는 moving(그 순간 열리거나 닫히는 중), open(반쯤이나 그보다 "
    "더 열려 있음. 사람이 그 문으로 지나가고 있거나 그 문을 통해 안팎이 보이면 open이다), ajar(틈만 조금 열려 있음), closed 중 하나다. 문이 "
    "움직이는 중이면 사람이 지나가도 moving이다. 이 샷에서 문이 열리거나 닫히면 start와 end의 state가 다르다.",
))


#: stage 5 (``rc4_picture_from_approved_enabled``): one value more, in the first picture only
CAMERA_PLACE, CAMERA_VERSION = "camera_place", "camera-v1"
RC4_CAMERA_PLACE_RULE = (
    "- camera_place(start 안에 people, doors와 나란히 하나만): 첫 화면을 찍는 카메라가 서 있는 방. place와 같은 방법으로 부른다. 문 너머를 들여다보거나 "
    "내다보는 화면이면 보이는 방이 아니라 카메라가 있는 쪽의 방이다. 카메라가 있는 방을 글로 알 수 없으면 비운다. 이 장면이 방 하나에서만 벌어지면 "
    "그 방을 쓴다.")


def _obj(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "properties": properties, "required": list(properties)}


def _moment(first: bool, camera: bool = False) -> dict[str, Any]:
    # Plain strings, no enum and no null: Gemini has refused schemas for having too many states, and a refusal would cost the
    # whole Direction. The code settles the values (``app.core.rc4_direction_positions``).
    text = {"type": "string"}
    keys = ("who", "here", *(("seen", "side", "depth") if first else ()), "place", "doorway", "posture")
    return _obj({"people": {"type": "array", "items": _obj(dict.fromkeys(keys, text))},
                 "doors": {"type": "array", "items": _obj({"door": text, "state": text})},
                 **({CAMERA_PLACE: text} if camera else {})})


POSITIONS_SCHEMA: dict[str, Any] = _obj({"start": _moment(True), "end": _moment(False)})
POSITIONS_SCHEMA_WITH_CAMERA: dict[str, Any] = _obj({"start": _moment(True, camera=True), "end": _moment(False)})


def rules(camera: bool = False) -> str:
    return f"{RC4_DIRECTION_POSITIONS_RULES}\n{RC4_CAMERA_PLACE_RULE}" if camera else RC4_DIRECTION_POSITIONS_RULES


def with_field(schema: dict[str, Any], camera: bool = False) -> dict[str, Any]:
    """A copy of a direction reply schema (03's or its editor's) with ``positions`` last in every shot, so the data is
    written after the words it repeats."""
    schema = copy.deepcopy(schema)
    shot = schema["$defs"]["payload"]["properties"]["shots"]["items"]
    shot["properties"][FIELD] = copy.deepcopy(POSITIONS_SCHEMA_WITH_CAMERA if camera else POSITIONS_SCHEMA)
    shot["required"] = [*shot["required"], FIELD]
    return schema


def names_only(place_view: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The place plan as the editor needs it to name rooms and doors: their IDs and names, not what stands there. The editor
    was never sent the plan, and is not to rewrite shots by it."""
    return [{**{k: v for k, v in place.items() if k not in ("rooms", "openings")},
             "rooms": [{k: r[k] for k in ("room_id", "name") if k in r} for r in place.get("rooms") or []],
             "openings": [{k: o[k] for k in ("opening_id", "name", "joins") if k in o} for o in place.get("openings") or []]}
            for place in place_view]


_CACHE: dict[tuple[str, str, bool], PromptTemplate] = {}


def with_positions(base: PromptTemplate, camera: bool = False) -> PromptTemplate:
    """A 03 or editor template with the block, last."""
    key = (base.id, base.version, camera)
    if key not in _CACHE:
        _CACHE[key] = _with_camera(base) if camera else PromptTemplate(
            id=f"{base.id}_positions", version=f"{base.version}.{VERSION}", model=base.model,
            _render=lambda: base.render() + "\n\n" + RC4_DIRECTION_POSITIONS_RULES,
            _hash_extra=(base.content_hash, RC4_DIRECTION_POSITIONS_RULES))
    return _CACHE[key]


def _with_camera(base: PromptTemplate) -> PromptTemplate:
    return PromptTemplate(
        id=f"{base.id}_positions", version=f"{base.version}.{VERSION}.{CAMERA_VERSION}", model=base.model,
        _render=lambda: base.render() + "\n\n" + rules(camera=True), _hash_extra=(base.content_hash, rules(camera=True)))
