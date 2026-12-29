"""The keyframe request of a place made from a place plan, said once (owner, 2026-12-19: fix the prompt first).

The requests of the 2026-12-19 paid test ran to 680-950 words and said the same thing three or four times, not always the
same way: "draw no door" beside "the front door remains closed", a start expression beside the storyboard's own, trousers
in a frame cut at the collar. Here every fact has one source and is written once, the most important first:

- SHOT: the size, the angle and where the frame cuts (the shot's spec and the solved camera);
- WHO: each person in frame: look and outfit (Step 3), what they hold, where they stand and which way they are turned
  (staging, worked out for this camera), and one expression (the Direction's);
- WHAT HAPPENS: the storyboard's own words, without what another part says already and without what this camera cannot
  see (``screened``; what was left out is recorded on the frame);
- PLACE: what is in the frame and where, from the plan; then LIGHT and the rules.

Pure: no I/O.
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.core import (
    rc3_input_images,
    rc3_shot_spec,
    rc3_step4_words,
    rc4_approved_picture,
    rc4_background,
    rc4_start_state,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_world_model as wm
from app.core.rc3_handoff_carry import AJAR_GLOSS

VERSION = "frame-prompt-v3"  # v2: what happens is said in the approved Direction's own words
MOST_WORDS = 480  # a request longer than this, the Direction's own words apart, is said to be long (``conflicts``)
CLOSE = ("ECU", "CU", "MCU", "MS")  # sizes that cut the legs off
FACE_ONLY = ("ECU", "CU")

_LOWER = (r"jeans|trousers|slacks|pants|shorts|skirt|leggings|stockings|socks|shoes?|sneakers|boots|heels|sandals|loafers|"
          r"slippers|바지|청바지|슬랙스|치마|신발|운동화|구두|양말|부츠")
_LEGS = re.compile(rf"\b(?:{_LOWER})\b|(?:바지|슬랙스|치마|신발|운동화|구두|양말|부츠)", re.I)
_OUTFIT_SPLIT = re.compile(rf",\s*(?:and\s+)?|\s+and\s+(?=[^,]*\b(?:{_LOWER})\b)", re.I)
_FEELING = re.compile(
    r"\bexpress\w*|\bface\b|\beyes?\b|\bgaz\w+|\bstar(?:es?|ing)\b|\bsmil\w+|\bglar\w+|\bfrown\w*|\bbrows?\b|\blips?\b|"
    r"\banger\b|\bangr\w+|\btension\b|\bfear\w*|\bshock\w*|\bstartled\b|\bstunned\b|\bconflicted\b|\bhesita\w+|\bcurio\w+|"
    r"\bsurpris\w+|\bresolute\b|\bdetermin\w+|\bchill\w*|\bsolemn\b|\bpiercing\b|\bcheerful\w*|\bemotion\w*|\bbreath\b|"
    r"표정|눈빛|미소|분노|놀란|두려", re.I)
_SIZE = re.compile(r"\b(?:close-?up|(?:medium|long|wide|full|medium long|extreme long)\s+shot)\b|클로즈업|미디엄\s*샷|롱\s*샷", re.I)
_LEAD = re.compile(r"^(?:an?|capture|frame|show|render|deliver|maintain|depict)\b", re.I)
_STYLE = re.compile(r"\s*\b(?:in|with|of|maintain(?:ing)?)?\s*(?:an?\s+)?(?:(?:crisp|clean|expressive|dramatic|high-tension|the)\s+)*"
                    r"(?:and\s+)?2D\s+(?:Korean\s+)?webtoon\s*(?:style|aesthetic|styling|clarity)?", re.I)
_DOOR = re.compile(r"\bdoors?\b|\bdoorway\b|\bthreshold\b|(?<!창)문(?:이|을|은|의|앞|틈)|현관", re.I)
_OPEN_WORDS = {"open": re.compile(r"\b(?:wide |fully )?open\b(?! only)", re.I), "ajar": re.compile(r"\bajar\b", re.I),
               "closed": re.compile(r"\b(?:closed|shut)\b", re.I)}
_SMALL = frozenset("a an the of in on at to and or with her his their its is are be by as from into for while over this that "
                   "near inside outside stands stand standing facing frame center centre left right both positioned visible "
                   "show seen screen camera capture render depict position looking one only background foreground view".split())
_WHERE = re.compile(r"^(?:in|on|at) the (?:cent(?:er|re)|middle|left|right|background|foreground|frame)\b[^,]*$", re.I)
_PERSON = re.compile(r"^an? [^,]*\b(?:girl|boy|man|woman|child|person)\b|^(?:wearing|dressed in|clad in)\b", re.I)
_SHOWS = re.compile(r"\bvisible\b|\bin view\b|^(?:show|depict|include)\b", re.I)
_ADJECTIVE = re.compile(r"\b(?:an?|his|her|their|its)\s+[\w-]+$", re.I)  # "a startled, conflicted expression" is one clause
_ADJECTIVE_SURE = re.compile(r"\b(?:intense|striking|gentle|sudden|deep|startled|soft|warm|cold|tense|quiet)$", re.I)
_DOES = re.compile(r"^(?:\w+ing|lies|stands|sits|kneels|leans|holds|walks|runs|is|are|has|both)\b", re.I)
_AIR = re.compile(r"\blight(?:ing|s)?\b|\bcontrast\b|\bmood\b|\batmospher\w+|\bshadows?\b|\bframing\b|조명|빛|그림자|분위기", re.I)
_NEW_CLAUSE = re.compile(r"^(?:\w+ing|and|as|while|with|her|his|their|the|which|who|an?|is|are)\b", re.I)
_HANDS = re.compile(r"\bh(?:olds?|olding|ands?)\b", re.I)
_SIDES = {"left": "on the left", "right": "on the right", "center": "in the centre"}
_DEPTHS = {"fore": "close to the camera", "back": "far back"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z가-힣][a-z가-힣'-]+", text.lower()) if w not in _SMALL}


def word_count(text: str) -> int:
    return len(text.split())


# --- one expression per shot ---------------------------------------------------------------------------------------


def as_drawn(direction_doc: dict[str, Any] | None) -> dict[str, Any] | None:
    """The direction with each person's expression as the shot's one picture shows it.

    The keyframe was drawn with the expression someone starts with, while the storyboard the person reads describes the
    shot's main one: "a sudden flinch" beside "glaring, full of anger" (S04_SH04). Where the Direction names what changes
    the expression on the way (``nuance_path``), the picture is the moment before it, as it was. Where it names nothing,
    nothing happens in between, and the picture shows the main expression; the clip then starts from it too."""
    graphs = (direction_doc or {}).get("sceneGraphs")
    if not isinstance(graphs, dict):
        return direction_doc

    def one(p: Any) -> Any:
        if not isinstance(p, dict) or p.get("nuance_path") or not p.get("nuance") or p.get("start_nuance") in (None, p["nuance"]):
            return p
        return {**p, "start_nuance": p["nuance"]}

    def scene(graph: Any) -> Any:
        if not isinstance(graph, dict):
            return graph
        inner = graph.get("scene")
        if isinstance(inner, dict):
            return {**graph, "scene": scene(inner)}
        return {**graph, "shots": [{**s, "performances": [one(p) for p in s["performances"]]}
                                   if isinstance(s, dict) and isinstance(s.get("performances"), list) else s
                                   for s in graph.get("shots") or []]} if graph.get("shots") else graph

    return {**direction_doc, "sceneGraphs": {
        k: {**e, "graph": scene(e["graph"])} if isinstance(e, dict) and e.get("graph") else e for k, e in graphs.items()}}


# --- who is in the frame -------------------------------------------------------------------------------------------


def on_a_detail(spec: dict[str, Any] | None) -> bool:
    """An extreme close-up of something that is no person in frame (a shoe in a door): no face, so no expression. A close-up
    too, where the approved words have it on such a thing and name no face (``rc4_shot_agreement.DETAIL``)."""
    f = (spec or {}).get("framing") or {}
    if f.get("detail") is True:
        return True
    toward = str(f.get("toward") or "")
    cast = (spec or {}).get("visibleCast") or []
    return str(f.get("size") or "").upper() == "ECU" and bool(toward) and not any(
        toward in (c.get("entityId"), c.get("name")) or str(c.get("name") or "\0") in toward for c in cast)


def outfit_seen(outfit: str, size: str) -> str:
    """The outfit's parts the frame shows: a frame cut above the legs was sent the trousers and the shoes."""
    if size not in CLOSE:
        return outfit.strip().rstrip(".")
    parts = [p.strip().rstrip(".") for p in _OUTFIT_SPLIT.split(outfit) if p and p.strip(" .")]
    return ", ".join(p for p in parts if not _LEGS.search(p))


def worn_low(outfit: str) -> str:
    """The outfit's parts a floor camera's close-up shows; all of it when it names none of them."""
    low = [p.strip().rstrip(".") for p in _OUTFIT_SPLIT.split(outfit) if p and _LEGS.search(p)]
    return ", ".join(low) or outfit


def turned(person: dict[str, Any], at: tuple[float, float] | None, camera: dict[str, Any], close: bool = False) -> str | None:
    """Which way someone is turned as this camera sees it: the door they face may not be in the frame at all."""
    if at is None:
        return None
    fx, fy = at[0] - person["x"], at[1] - person["y"]
    cx, cy = camera["x"] - person["x"], camera["y"] - person["y"]
    long, away = math.hypot(fx, fy), math.hypot(cx, cy)
    if long < 0.05 or away < 0.05:
        return None
    angle = math.degrees(math.acos(max(-1.0, min(1.0, (fx * cx + fy * cy) / (long * away)))))
    rx, ry = wm._right(camera["yaw"])
    side = "right" if fx * rx + fy * ry > 0 else "left"
    if angle < 25:
        return "facing the camera"
    if angle < 65:
        return f"turned three-quarters to the {side} of the frame, face clearly visible"
    if angle < 115 and not close:
        return f"in profile, facing the {side} of the frame"
    if close:  # a close shot is of the face, whatever the plan's nearest camera saw of it (S03_SH02: from behind)
        return f"turned to the {side} of the frame, face clearly visible"
    return f"seen three-quarters from behind, facing the {side} of the frame" if angle < 155 else "seen from behind"


# Owner, 2026-12-20: a comic draws a ringing phone with shake lines beside it; a clip opens on this picture, so the drawn
# lines stood still in the film. The clip's movement and sound tell it. What is really there (light, smoke, power) is drawn.
NO_EFFECT_MARKS = ("This is a frame of a film, not a comic page: what shakes, rings or moves is drawn as it is, with no shake, speed, "
                   "impact or focus lines around it, and no symbol for a feeling or a sound. Light, smoke, water or power that is "
                   "really in the scene is drawn.")


def _looks(look: str | None) -> dict[str, tuple[str, str]]:
    """``{name: (look, outfit)}`` from the LOOK block."""
    out: dict[str, tuple[str, str]] = {}
    name = None
    for line in (look or "").split("\n"):
        if line.startswith("LOOK"):
            continue
        if line.startswith("wearing ") and name:
            out[name] = (out[name][0], line[len("wearing "):])
        elif ": " in line:
            name, said = line.split(": ", 1)
            found = re.search(r"(?:^|; |\. )wearing (.+)$", said)
            out[name] = (said[:found.start()] if found else said, found.group(1) if found else "")
    return out


def _look_words(look: str, size: str) -> str:
    """A person's look, the hair first (the bangs were forgotten at the end of the line), no build in a close frame."""
    parts = [p.strip().rstrip(".") for p in look.split("; ") if p.strip(" .")]
    if size in CLOSE[:3]:
        parts = [p for p in parts if not p.startswith("build ")]
    hair = [p for p in parts if p.startswith("hair")]
    return "; ".join(_said_once(p) for p in [*hair, *(p for p in parts if p not in hair)])


def _said_once(part: str) -> str:
    """A look's part without the name of a field its own words say: "eyes large, round warm chestnut-brown eyes", "age about 21
    years old". Every fact stays; a long request is where the model forgets the last of them."""
    for field, says in (("hair colour", None), ("hairstyle", r"\bhair\b"), ("eyes", r"\beyes?\b"), ("face", r"\bface\b|\beye(?:brow|lash)"),
                        ("skin", r"\bskin\b"), ("build", r"."), ("age", r"\byears?\b")):
        if part.startswith(f"{field} "):
            said = part[len(field) + 1:].strip()
            if not says:
                return said if re.search(r"\bhair\b", said) else f"{said} hair"
            return said if re.search(says, said, re.I) else part
    return part


def _staged(staging: str | None) -> dict[str, Any]:
    """What only STAGING knows, read from its lines: each person's pose and state, what else lies there, the light."""
    people: dict[str, str] = {}
    out: dict[str, Any] = {"people": people, "light": "", "also": "", "held": [], "other": []}
    for line in (staging or "").split("\n"):
        if line.startswith("In frame: "):
            body = re.sub(r",?\s*wearing .*?(?=, holding |\.?$)", "", line[len("In frame: "):])
            body = re.sub(r", holding .*$", "", body)
            # what the plan says for this camera, or the spec: the side, the depth, the zone's name, what they face
            body = re.sub(r" (?:in the center|at screen left|at screen right)(?=,|\.|$)", ",", body).strip(" .")
            name, *rest = (x.strip() for x in body.split(",") if x.strip())
            people[name] = ", ".join(x.rstrip(".") for x in rest if not re.match(
                r"in the (?:middle ground|foreground|background)|on the (?:in|out)side of|facing |(?:in|out)side ", x))
        elif line.startswith("Place: "):
            # "Either side of the door: Narin in …; Eunho in …; morning, …": the light comes after the last place
            parts = line.split("; ")
            out["light"] = "; ".join(parts[1:] if not line.startswith("Place: Either side") else parts[-1:]).strip().rstrip(".") \
                if len(parts) > 1 else ""
        elif line.startswith("Also in the place: "):
            out["also"] = line[len("Also in the place: "):].strip().rstrip(".")
        elif re.search(r"\b(?:blocked|held|kept from closing)\b.* by ", line):
            plain = re.fullmatch(r"(.+?) is \w+ ?(?:\([^)]*\))? at the start, (?:blocked|held) by ([^,;]+?)\.", line.strip())
            out["held"].append(f"{plain.group(2)} keeps the {plain.group(1)} from closing." if plain else line.strip())
        elif line.strip() and not re.match(r"STAGING|Not in frame|Nobody else|No one|Through the |.* is (?:open|closed|ajar)\b", line):
            out["other"].append(line.strip())
    return out


def by_the_door(staging: str | None, record: dict[str, Any]) -> str | None:
    """``staging`` with a spot at a door said so that nobody is put in the door: "in the plank door of the mill side of the stream, across
    the door from the plank door of the mill side of the mill" (``rc3_place_plan``'s name for the spot) becomes "in the stream, beside the
    plank door of the mill"."""
    doors = "|".join(re.escape(str(o["label"])) for o in sorted(record.get("openings") or [], key=lambda o: -len(str(o.get("label") or ""))) if o.get("label"))
    rooms = "|".join(re.escape(str(r["label"])) for r in sorted(record.get("rooms") or [], key=lambda r: -len(str(r.get("label") or ""))) if r.get("label"))
    if not staging or not doors or not rooms:
        return staging
    spot = rf"(?:the )?({doors}) side of (?:the )?({rooms})"
    return re.sub(rf"\b(in|at) {spot}(?:, across [^,;.]*? from {spot})?", lambda m: f"{m[1]} {wm._the(m[3])}, beside the {m[2]}", staging, flags=re.I)


_WINDOW = re.compile(
    r"\s*,?\s*(?:(?:streaming|filtering|pouring|coming|falling|shining|spilling|entering)\s+)?(?:(?:in|down)\s+)?(through|from)\s+"
    r"((?:the\s+)?(?:[\w'-]+\s+){0,3}?windows?(?:\s+and\s+(?:the\s+)?(?:[\w'-]+\s+){0,3}?windows?)*)"
    r"(?:\s+(?:of|in|inside)\s+the\s+[^,;]*?(?=\s+and\s|,|;|$))?", re.I)


def light_in_frame(light: str, record: dict[str, Any], plan: dict[str, Any]) -> str:
    """The light without a window this picture does not show: "morning sunlight streaming through the east window" had a
    window drawn where the camera sees none. The light itself stays."""
    seen = {it["id"] for it in plan["view"]["items"]}
    things = [*((o["openingId"], o) for o in record.get("openings") or []), *((o["objectId"], o) for o in record.get("objects") or [])]
    shown = [f"{o.get('label')} {key}".lower().replace("_", " ") for key, o in things if key in seen]  # a window is either

    def kept(m: re.Match[str]) -> str:
        names = [n for n in re.split(r"\s+and\s+", m.group(2))
                 if any(re.sub(r"^the\s+|s$", "", n.strip().lower()) in s for s in shown)]
        if len(names) == len(re.split(r"\s+and\s+", m.group(2))):
            return m.group(0)
        return f" {m.group(1)} {' and '.join(names)}" if names else ""

    return re.sub(r"\s+,", ",", _WINDOW.sub(kept, light)).strip(" ,")


def _light_once(light: str) -> str:
    """ "morning, bright morning sunlight": the time of day said once."""
    when, _, rest = light.partition(", ")
    return rest if rest and re.search(rf"\b{re.escape(when)}\b", rest, re.I) else light


def _acting(performance: str | None) -> dict[str, str]:
    """``{name: cues and gaze}`` from the PERFORMANCE block: no intent (a still shows no "over the shot") and no "not"."""
    out = {}
    for line in (performance or "").split("\n"):
        if ": " in line and not line.startswith("PERFORMANCE"):
            name, said = line.split(": ", 1)
            out[name] = re.split(r"\. (?:Over the shot|Intent|Not )", said)[0].strip().rstrip(".")
    return out


# What a feeling's cues have the arms or the whole body do: the approved opening tells that. "arms crossed" stood beside "arms at their
# sides", and "hand to the chest" was drawn though nobody had approved it (paid test 5D-4, 2026-12-29)
_LIMBS = re.compile(r"\b(?:arms?|hands?|fists?|fingers?|knees?|wiping|leaning|bending|curling|edging|shrinking|step back|movements?|looking in all)\b", re.I)
_CUES = re.compile(r"([^:]+: (?:barely|slightly|clearly|strongly|overwhelmingly) )([^;.]+)(.*)")


def face_only(performance: str | None) -> str | None:
    """PERFORMANCE without what ``_LIMBS`` finds in the cues of a feeling (``rc3_performance_lexicon``); a feeling with no other cue keeps them."""
    lines = []
    for line in (performance or "").split("\n"):
        if m := _CUES.fullmatch(line):
            line = f"{m[1]}{', '.join(x for x in m[2].split(', ') if not _LIMBS.search(x)) or m[2]}{m[3]}"
        lines.append(line)
    return "\n".join(lines) if performance else performance


def by_name(text: str | None, names: dict[str, str]) -> str | None:
    """``text`` with the doors called what the place calls them (``rc4_approved_picture.doors_by_name``), all at once: a name just given is
    not read again. "Gripping the handle of the lane door"; what somebody looks at is found by its bare name (``_gaze``)."""
    if not text or not names:
        return text
    known = {said.lower(): name for said, name in names.items()}
    ways = "|".join(re.escape(said) for said in sorted(names, key=len, reverse=True))
    return re.sub(rf"((?:looking at|facing|\bthe|\ban?) )?(?<!\w)({ways})(?!\w| of\b)",
                  lambda m: f"{m[1]}{known[m[2].lower()]}" if m[1] else wm._the(known[m[2].lower()]), text, flags=re.I)


NEW_HAIR = "hair now: "
ACTED = "The face is acted as these approved words say, natural and no stronger (what is done or said in them comes later): "


def now_is(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, str]:
    """``{entity ID: what is different about them when the shot opens}``: a wound, wet clothes, hair cut short during the
    story. Read from the walked staging itself. STAGING's line holds them after the clothes, and reading the clothes out of
    that line took them along, so a hurt person was drawn unhurt."""
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        return {}
    shots = sg._scene(graph).get("shots") or []
    state = sg.walk(graph)[0][next(i for i, s in enumerate(shots) if s.get("shot_id") == shot_id)]
    out = {}
    for entity, c in (state.get("characters") or {}).items():
        parts = [str(p.get("text") or "") for p in c.get("conditions") or [] if isinstance(p, dict)] or [str(c.get("condition") or "")]
        said = [p.strip().rstrip(".") for p in parts if p.strip() and not sg.is_neutral_condition(p)]
        if c.get("appearance"):
            said.append(f"{NEW_HAIR}{str(c['appearance']).strip().rstrip('.')}")
        if said:
            out[str(entity)] = "; ".join(dict.fromkeys(said))
    return out


def _gaze(acting: str, plan: dict[str, Any], spec: dict[str, Any], way: str | None) -> str:
    """The cues with a gaze this picture can show: naming a person or a door outside it had them drawn."""
    cues, _, at = acting.partition("; looking at ")
    if not at:
        return acting
    if at in ("down", "up", "away"):
        return f"{cues}; looking {at}"
    shown = {str(c.get("name")) for c in spec.get("visibleCast") or []} | {it["label"] for it in plan["view"]["items"]
                                                                           if it["kind"] != "person"}
    held = {str(p.get("description") or "").rstrip(".") for p in spec.get("props") or []}
    if at in shown or at in held:
        return acting
    return f"{cues}; looking " + ("straight toward the camera" if way == "facing the camera" else "out of the frame")


def who_lines(spec: dict[str, Any], plan: dict[str, Any], *, look: str | None, staging: str | None,
              performance: str | None, looks_at: dict[str, tuple[float, float]], feelings: dict[str, str],
              words: dict[str, Any] | None = None, beyond_door: dict[str, str] | None = None,
              now: dict[str, str] | None = None, acted: dict[str, str] | None = None,
              nearer: dict[str, str] | None = None, touching: bool | None = None,
              doorways: dict[str, str] | None = None, hands: bool | None = None, arms: set[str] | None = None) -> list[str]:
    """``hands``: whether a hand shows in a close-up (None: read from the words here). ``arms``: who of them holds somebody (None: all).
    ``nearer``: ``door_is_nearer``. ``words``: the Direction's shot, when its own words are sent: what they say of touch and shut eyes is not said
    otherwise here. ``now``: ``now_is``. ``acted``: the approved words a face is acted by
    (``rc4_approved_acting.opening_words``), beside what it feels. ``touching``: ``compile_frame``. ``doorways``: ``wm.doorway_lines``."""
    held_close, asleep = rc3_step4_words.touching(words) if touching is None else touching, rc3_step4_words.eyes_shut(words)
    size = str((spec.get("framing") or {}).get("size") or "").upper()
    looks, staged, acting, detail = _looks(look), _staged(staging), _acting(performance), on_a_detail(spec)
    out = []
    for c in spec.get("visibleCast") or []:
        name, entity = str(c.get("name")), c.get("entityId")
        where = ", ".join(x for x in (_SIDES.get(c.get("side") or ""), _DEPTHS.get(c.get("depth") or "")) if x)
        says = [f"- {name}" + (f", {where}" if where else "") + "."]
        if standing := (doorways or {}).get(str(entity)):
            says.append(f"{name} is {standing}.")
        said, wears = looks.get(name, ("", ""))
        state = (now or {}).get(str(entity)) or ""
        if NEW_HAIR in state:  # the hair it had before is not the hair it has
            said = "; ".join(p for p in said.split("; ") if not re.match(r"hair", p.strip()))
        if c.get("faceHidden"):  # what this picture may not show is not described
            said = "; ".join(p for p in said.split("; ") if not re.match(r"(?:eyes?|face|eyebrows?|lips?|nose)\b", p.strip(), re.I))
        alone = len(spec.get("visibleCast") or []) == 1
        sleeping = alone and not detail and not c.get("faceHidden") and rc4_start_state.starts_asleep(words)
        if sleeping:  # the shape and the colour of eyes nobody sees would ask for them open
            said = "; ".join(p for p in said.split("; ") if not re.match(r"(?:eyes?|eye colou?r|iris(?:es)?)\b", p.strip(), re.I))
        if said and not detail:
            says.append(f"Look: {_look_words(said, size)}.")
        if state := "; ".join(x for x in state.split("; ") if not (detail and x.startswith(NEW_HAIR))):
            says.append(f"Now, whatever their picture shows: {state}.")
        label = (c.get("outfit") or {}).get("label")
        outfit = outfit_seen(str(label or wears), "" if detail else size)
        if detail and plan.get("floor"):  # a floor camera's close-up shows no cardigan: told of one, it was drawn up to the waist
            outfit = worn_low(outfit)
        if outfit:
            says.append(f"Wearing {outfit}.")
        if size not in FACE_ONLY or (not detail and (rc3_step4_words.hands_shown(words) if hands is None else hands)):
            held = [(str(p["description"]).strip().rstrip("."), str(p.get(AS_STAGED) or p["description"]).strip().rstrip("."))
                    for p in spec.get("props") or [] if p.get("heldBy") == entity and p.get("description")]
            worn = re.search(r"wearing .*?(?=, holding |\.?$)", next(
                (x for x in (staging or "").split("\n") if x.startswith(f"In frame: {name} ")), ""))
            carried = [p for p, staged_as in held if worn and staged_as in worn.group(0)]
            hands = [p for p, staged_as in held if not (worn and staged_as in worn.group(0))]
            if hands:
                says.append(f"In hand: {', '.join(hands)}.")
            if carried and size not in FACE_ONLY:
                says.append(f"Also on {name}: {', '.join(carried)}.")
        placed = (plan.get("placed") or {}).get(entity)
        way = None if detail or not placed or placed.get("lying") else turned(
            placed, looks_at.get(entity), plan["camera"], size in CLOSE[:3] or bool(c.get("faceShown")) or rc3_step4_words.both_faces(words))
        if c.get("fromBehind") and not detail:  # the words have the camera behind them (``rc4_unseen_face.from_behind``)
            way = "seen from behind: the back of the head and the shoulders toward the camera, no part of the face in sight"
        elif way and c.get("faceHidden"):  # "never shown" and "clearly visible" stood in one request (S01_SH02)
            way = re.sub(r", face clearly visible$", "", way)
        posed = staged["people"].get(name, "")
        for said_already in state.split("; "):  # said above
            posed = posed.replace(said_already.replace(NEW_HAIR, "hair: "), "") if said_already else posed
        pose = ", ".join(x for x in (", ".join(p.strip() for p in posed.split(",") if p.strip()), way) if x)
        far = ""
        if words and placed and (beyond_door or {}).get(placed.get("room")) and entity != (plan.get("inDoorway") or {}).get("entityId") \
                and entity not in (doorways or {}):
            far = beyond_door[placed["room"]]  # a face in the room behind the gap
            if not alone and not detail:  # she was drawn out in the corridor, before the open leaf (shot 3-3, 2026-12-20)
                far += f"{(nearer or {}).get(placed['room'], '').replace(NAME, name)}"
            pose += f"{', ' if pose else ''}{far}"
        if pose and not (held_close and len(spec.get("visibleCast") or []) > 1 and (arms is None or str(entity) in arms)):
            says.append(f"{wm._cap(pose)}.")
        elif far and plan.get("doorSeen"):  # in his arms across the doorway, she was drawn out in the corridor (3-4, 2026-12-20)
            says.append(f"{wm._cap(far)}.")
        if sleeping:
            says.append("Eyes closed in this picture: they open later, if at all.")
        elif acting.get(name) and not detail and not c.get("fromBehind") and not (asleep and alone):
            feeling = feelings.get(str(entity) or "")
            if acting[name].partition("; looking at ")[0] == feeling:  # the feeling is what is said: once
                feeling = ""
            says.append(f"Expression{f' ({feeling})' if feeling else ''}: {_gaze(acting[name], plan, spec, way)}.")
            if (acted or {}).get(str(entity)):
                says.append(f"{ACTED}“{acted[str(entity)]}”")
        out.append(" ".join(says))
    return out


def feelings_of(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, str]:
    """``{entity ID: the starting expression in one plain word}``, beside its cues."""
    for entry in ((direction_doc or {}).get("sceneGraphs") or {}).values():
        graph = (entry or {}).get("graph") or {}
        for shot in (graph.get("scene") or graph).get("shots") or []:
            if shot.get("shot_id") == shot_id:
                return {str(p.get("entity_id")): _feeling(str(p.get("start_nuance") or p.get("nuance")))
                        for p in shot.get("performances") or [] if p.get("start_nuance") or p.get("nuance")}
    return {}


def _feeling(nuance: str) -> str:
    """``smile.warm`` as "warm smile", ``fear.dread`` as "dread"."""
    family, _, kind = nuance.partition(".")
    kind = kind.replace("_", " ")
    return f"{kind} {family}" if family in ("smile", "laugh", "cry", "anger") and kind else kind or family


# --- the storyboard's own words ------------------------------------------------------------------------------------


_PART = re.compile(r"\b(?:shoe|boot|sneaker|heel|foot|feet|toe|hand|finger|fist|wrist|palm|arm|knee|leg|sleeve|hem|eye|lip)s?\b", re.I)
_EMPTY = re.compile(r"(?:with|in) (?:[\w-]+ ){0,3}(?:contrast|framing|composition|focus)$", re.I)  # "with dramatic framing"


def screened(prose: str, *, spec: dict[str, Any], record: dict[str, Any], plan: dict[str, Any], said: str,
             acting: bool) -> tuple[str, list[dict[str, str]]]:
    """``(what the storyboard's words add, what was left out and why)``. ``said``: what the request says already.

    Left out, clause by clause: what this camera does not see (``not_in_frame``), a door told in another state than the
    plan's (``door_state``), another expression than the Direction's (``expression``), the size and angle
    (``camera``), a hand in a frame filled by a face (``cut``), a piece that means nothing alone (``fragment``) and what is
    said already (``said``)."""
    seen = {it["label"] for it in plan["view"]["items"] if it["kind"] != "person"}
    entered = wm.in_doorway(record, plan)
    doors = [o for o in record.get("openings") or [] if o.get("kind") == "door" and o.get("label")]
    shown = [] if entered else [o for o in doors if o["label"] in seen]
    states = {(plan.get("doors") or {}).get(o["openingId"]) for o in shown}
    unseen = [str(o["label"]) for o in [*doors, *(record.get("objects") or [])]
              if o.get("label") and (o["label"] not in seen or (entered and o in doors))]
    here = {str(c.get("name")) for c in spec.get("visibleCast") or []}
    absent = [str(p["name"]) for p in (plan.get("placed") or {}).values() if p.get("name") and p["name"] not in here]
    known, removed, kept = _words(said), [], []

    def drop(text: str, why: str) -> None:
        removed.append({"text": text.strip(), "why": why})

    def off(text: str) -> str | None:
        bare = text
        for name in sorted(seen, key=len, reverse=True):  # "the Wardrobe Door" is no door
            bare = bare.replace(name, " ") if not _DOOR.search(name) else bare
        if any(n in text for n in unseen) or any(n in text for n in absent) or (_DOOR.search(bare) and not shown):
            return "not_in_frame"
        if shown and _DOOR.search(bare) and any(p.search(bare) for s, p in _OPEN_WORDS.items() if s not in states):
            return "door_state"
        return None

    size = str((spec.get("framing") or {}).get("size") or "").upper()
    people = sorted(here, key=len, reverse=True)  # "Young Narin" before "Narin"

    def why_not(clause: str) -> str | None:
        if (gone := off(clause)) is not None:
            return gone
        if acting and _FEELING.search(clause):
            return "expression"
        if size in FACE_ONLY and not on_a_detail(spec) and _HANDS.search(clause):
            return "cut"  # a face that fills the frame shows no hand
        if on_a_detail(spec) and _PART.search(clause):
            return None  # the one thing this picture is of ("his black leather shoe stands outside the door")
        if _EMPTY.match(clause.strip()):
            return "fragment"
        if _PERSON.search(clause) or _SHOWS.search(clause) or re.fullmatch(
                r"(?:the )?(?:[\w' ]+ )?door is (?:\w+ )?(?:open|ajar|closed|shut)", clause.strip(), re.I):
            return "said"
        if len(_words(clause) - known) < 2:
            return "said"
        # A piece of a sentence that says what nobody does (a dress, a skin tone, "as she listens") means nothing alone
        # and was read as someone else's. Words in another language are kept whole.
        bare = re.sub(r"^(?:and|while|show|frame|position)\s+", "", clause.strip(), flags=re.I)
        if re.search(r"[a-z]", clause, re.I) and not (_DOES.search(bare) or _AIR.search(bare) or bare.lower().startswith("do not ")
                                                      or any(re.match(rf"{re.escape(n)}\b", bare) for n in people)
                                                      or re.search(r"\b(?:lies|stands|sits|rests|hangs|falls|is|are)\b", bare)
                                                      and not re.match(r"(?:as|before|after|when|which|who|with)\b", bare, re.I)):
            return "fragment"
        return None

    for sentence in re.split(r"(?<=[.!?。;])\s+|\n+", prose or ""):
        sentence = re.sub(r"^(?:render|deliver|maintain)\s+(?:in\s+)?", "", _STYLE.sub("", sentence).strip(), flags=re.I).strip(" .!;")
        if len(sentence) < 4 or _WHERE.search(sentence):
            continue
        raw = re.split(r",\s+|\s+(?=while\b|as (?:she|he|they)\b)|\s+(?=with (?:her|his|their|an?)\b)", sentence)
        clauses: list[str] = []
        for part in raw:
            if clauses and _ADJECTIVE.search(clauses[-1]) and (
                    _ADJECTIVE_SURE.search(clauses[-1]) or not _NEW_CLAUSE.search(part)):
                clauses[-1] += f", {part}"
            else:
                clauses.append(part)
        if len(clauses) > 1 and _WHERE.search(clauses[0]):
            clauses = clauses[1:]
        if sentence.lower().startswith("do not "):
            clauses = clauses[:1]
        first = clauses[0]
        if _SIZE.search(first) and _LEAD.search(first):
            drop(sentence, "camera")
            continue
        if (gone := off(first)) is not None:
            drop(sentence, gone)
            continue
        keep, reasons = [], []
        for clause in clauses:
            reason = why_not(clause) if clause.strip() not in here else "said"
            if reason:
                reasons.append((clause, reason))
            else:
                keep.append(re.sub(r"^(?:and|while|show|frame|focus on)\s+", "", clause.strip(), flags=re.I))
        for clause, reason in reasons:
            drop(clause, reason)
        if not keep:
            continue
        words = ", ".join(keep)
        who = min((n for n in people if n in sentence), key=sentence.index, default=None)
        if who and who not in words and not words.lower().startswith("both ") and _DOES.search(words) and not _AIR.search(words):
            words = f"{who} {words}" if re.match(r"(?:lies|stands|sits|kneels|leans|holds|walks|runs|is|has)\b", words) \
                else f"{who}, {words}"
        kept.append(wm._cap(words) + ".")
        known |= _words(words)
    return " ".join(kept), removed


# --- the place ------------------------------------------------------------------------------------------------------


def _spot(box: dict[str, Any]) -> str:
    """Where a thing is across the frame, and that the frame cuts it, never "in the bottom of the frame"."""
    u = min(max(box["uc"], 0.0), 1.0)
    across = ("at the far left" if u < 0.15 else "on the left" if u < 0.4 else "in the middle" if u <= 0.6 else
              "on the right" if u <= 0.85 else "at the far right")
    cut = [w for w, out in (("left", box["u0"] < -0.02), ("right", box["u1"] > 1.02)) if out]
    low = " and low" if box["v0"] > 0.6 else " and high" if box["v1"] < 0.35 else ""
    return across + low + (f", cut by the {' and '.join(cut)} edge" if cut else "")


def _door_look(record: dict[str, Any], o: dict[str, Any]) -> str:
    """How a door looks in words: the colour its pictures show (the plan said "dark grey steel", both pictures were drawn
    and approved light), else the plan's own words."""
    drawn = next((d["colour"] for p in record.get("pictures") or []
                  if (d := (p.get("doors") or {}).get(o.get("openingId")) or {}).get("colour")), None)
    return f"{drawn} door and frame" if drawn else str(o.get("look") or "").rstrip(".")


def behind_doors(record: dict[str, Any], plan: dict[str, Any]) -> dict[str, str]:
    """``{room: words}`` for who stands in a room this camera sees through a door that shows in the frame."""
    if wm.in_doorway(record, plan):
        return {}
    rooms, cam = wm._rooms(record), plan["camera"]["room"]
    out = {far: f"on the far side of the {it['label']}, in {wm._the(str((rooms.get(far) or {}).get('label') or far))}, "
                "seen through its opening"
           for it in plan["view"]["items"] if it["kind"] == "opening" and it["state"] != "closed" and cam in it["rooms"]
           for far in it["rooms"] if far != cam}
    # so near the door that its frame is out of the picture: whoever stands beyond it is beyond it all the same
    return {**{gap["room"]: f"on the far side of the {gap['label']}, in {wm._the(gap['roomLabel'])}, seen through its opening"
               for gap in plan.get("gaps") or []}, **out}


NAME = "{name}"


def door_is_nearer(record: dict[str, Any], plan: dict[str, Any]) -> dict[str, str]:
    """``{room: words}``: what of the door stands between this camera and somebody in the room beyond it, beside somebody who
    stands on the camera's side. "Seen through its opening" alone leaves both on one side."""
    cam, out = plan["camera"]["room"], {}
    for o in record.get("openings") or []:
        far = next((r for r in o.get("rooms") or [] if r != cam), None)
        state = (plan.get("doors") or {}).get(o["openingId"])
        if cam not in (o.get("rooms") or []) or not far or o.get("kind") == "window" or state == "closed":
            continue
        leaf = o.get("kind") == "door" and o.get("swingInto") == cam
        out[far] = f": its frame is nearer to the camera than {NAME}" + (
            f", and {NAME} stands behind it, not on this side in front of its leaf" if leaf else "")
    return out


def in_pictures(record: dict[str, Any], ids: set[str]) -> set[str]:
    """The things that show in a room picture sent with this request: it says how they look."""
    return {x for p in record.get("pictures") or [] if p.get("pose") and any(
        a.endswith(f":{p['pictureId']}") or a == p.get("assetId") for a in ids)
        for x in wm.picture_view(record, p, 16 / 9)}


def _leaf_behind(record: dict[str, Any], plan: dict[str, Any], o: dict[str, Any]) -> bool:
    """Whether the open leaf stands farther from the camera than everyone in the frame: seen from beside the door, two
    people in its doorway have it behind them, and "toward the camera" would put it in front."""
    leaf, cam = wm.door_leaf(o, record, "open"), plan["camera"]
    people = [p for it in plan["view"]["items"] if it["kind"] == "person" and (p := (plan.get("placed") or {}).get(it["id"]))]
    if not leaf or not people or not plan.get("inDoorway"):
        return False
    (ax, ay), (bx, by) = leaf
    return math.hypot((ax + bx) / 2 - cam["x"], (ay + by) / 2 - cam["y"]) > max(
        math.hypot(p["x"] - cam["x"], p["y"] - cam["y"]) for p in people)


def _half_leaf(record: dict[str, Any], o: dict[str, Any], room: str, edge: str, free: str) -> str:
    """A half open door as this camera sees it: turned on its hinges, and never flat in its frame with a gap beside it. Which
    way it swung is said first and as it looks: told only of its free end, it was drawn into the wrong room (3-9, 2026-12-20)."""
    here = o.get("swingInto") == room
    way = "nearer to" if here else "farther from"
    into = next((wm._the(str(r["label"])) for r in record.get("rooms") or [] if r["roomId"] == o.get("swingInto") and r.get("label")), "the next room")
    looks = (f"swung toward the camera into {into}, its whole leaf on this side of the wall and in front of the doorway's frame: the free "
             "edge is drawn taller than the hinge edge" if here else
             f"swung away from the camera into {into}, its whole leaf beyond the wall and behind the doorway's frame, which covers its hinge edge; "
             "none of it comes into this room. The free edge is drawn shorter than the hinge edge: the leaf's top slants down and its bottom up toward it")
    return (f". It stands half open, {looks}. From the hinges at the {edge} side of the doorway its leaf is turned about halfway, its free end, with the "
            f"handle, {way} the camera than its hinges, so it shows foreshortened and never flat in its frame; the way through is at the {free}")


def _open_leaf(record: dict[str, Any], plan: dict[str, Any], o: dict[str, Any], leaf: dict[str, Any], pictured: bool) -> str:
    """An open leaf as this camera sees it: where it is fixed, where it stretches, and so where its handle is."""
    edge, way = leaf["edge"], leaf["way"]
    if leaf.get("runsBack") and not leaf["edgeOn"] and wm.planned(record):
        # "across part of the opening" had it drawn flat in the doorway, with a gap beside it no door can leave (shot 3-5)
        free = "right" if edge == "left" else "left"
        far = next((wm._thing(r["label"]) for r in record.get("rooms") or [] if r["roomId"] == o.get("swingInto") and r.get("label")), "the next room")
        line = (f". It stands open, swung away from the camera into {far}: from the hinges at the {edge} side of the doorway its leaf runs "
                f"back, away from the camera, so it shows only as a narrow slanted strip at that side (about {max(5, round(leaf['wide'] * 20) * 5)}% "
                f"of the picture's width), its free end farther off than its hinges and its bottom edge running back over the floor beyond "
                f"the threshold. No leaf stands across the doorway: from that strip to its {free} side it is open")
        return line + (", its open leaf behind the people" if _leaf_behind(record, plan, o) else "") + (
            ". Its picture shows it closed" if pictured else "")
    if leaf["edgeOn"]:
        line = (f". It stands open and is seen almost edge-on: no more than a narrow upright edge at the {edge} side of the "
                "doorway, so its face and handle hardly show")
    else:
        line = (f". It stands open: its leaf is fixed by the hinges to the {edge} side of the doorway and stretches to the {way} "
                f"from there, {'clear of' if way == edge else 'across part of'} the opening, with its handle at the {way}, free end of the "
                "leaf and none by the hinges")
    if _leaf_behind(record, plan, o):
        line += ", its open leaf behind the people"
    elif o.get("swingInto") and not (plan.get("inDoorway") or plan.get("floor")):
        line += ", swung " + ("toward" if o["swingInto"] == plan["camera"]["room"] else "away from") + " the camera"
    return line + (". Its picture shows it closed" if pictured else "")


_PARTS = ((0.2, "a fifth"), (0.25, "a quarter"), (1 / 3, "a third"), (0.5, "half"), (2 / 3, "two thirds"))
LOW_FRAME = 0.8  # metres at the doorway: a floor camera's frame that ends lower shows no handle and no knee
TALLER_M = 0.12  # as the check's own question (``wm.qa_questions``)


def sizes_seen(plan: dict[str, Any], shown: set[Any]) -> list[str]:
    """How big two standing people are beside each other in this picture: who stands far behind is said to be small, and
    of two near each other the taller one is named. A boy of nine, planned six metres behind a grown woman, was drawn
    beside her and as tall as she (shot 1-4, 2026-12-20). Only a height the record or the person's card gives is used."""
    cam = plan["camera"]
    items = [it["id"] for it in plan["view"]["items"] if it["kind"] == "person" and it["id"] in shown]
    people = [p for e in items if (p := (plan.get("placed") or {}).get(e)) and not p.get("lying") and p.get("posture") in (None, "standing")]
    out = []
    for i, a in enumerate(people):
        for b in people[i + 1:]:
            near, far = sorted((a, b), key=lambda p: math.hypot(p["x"] - cam["x"], p["y"] - cam["y"]))
            d = [max(0.3, math.hypot(p["x"] - cam["x"], p["y"] - cam["y"])) for p in (near, far)]
            ratio = (far["height"] / d[1]) / (near["height"] / d[0])
            if math.hypot(a["x"] - b["x"], a["y"] - b["y"]) > wm.TALK_RANGE and ratio < 0.75:
                part = min(_PARTS, key=lambda x: abs(x[0] - ratio))[1]
                out.append(f"{far['name']} stands about {d[1] - d[0]:.0f} m farther from the camera than {near['name']}, not beside "
                           f"{near['name']}: the whole figure is small, about {part} of {near['name']}'s size in the picture, and is "
                           f"not cut where {near['name']} is.")
                continue
            tall, short = sorted((a, b), key=lambda p: -p["height"])
            sure = all(p.get("heightKnown", True) for p in (a, b))  # then SCALE says it in heads already
            if not sure and tall["height"] - short["height"] >= TALLER_M and all(
                    p.get("heightKnown", True) or p["height"] != wm.STANDARD_HEIGHT for p in (a, b)):
                out.append(f"{tall['name']} is clearly taller than {short['name']}.")
    return out


def _cut_words(plan: dict[str, Any]) -> str:
    """Why a face is above the picture: where the camera is, and never a bigger body."""
    cut = [plan["placed"][e] for e in plan["cutAbove"] if e in plan["placed"]]
    names = " and ".join(str(p["name"]) for p in cut)
    rest = [p for it in plan["view"]["items"] if it["kind"] == "person" and it["id"] not in plan["cutAbove"] and (p := plan["placed"].get(it["id"]))]
    words = (f" The camera is level at about {plan['camera']['z']:.1f} m above the floor, chest height, so the top edge of the picture passes at "
             f"{names}'s chin: the head is above the picture because of where the camera is, not because {names} is bigger.")
    beside = next((p for p in rest if p["top"] >= max(c["top"] for c in cut) * 0.82 - 0.03), None)
    return words + (f" {names}'s shoulders are about as high as the top of {beside['name']}'s head, no higher." if beside else "")


def _apart(line: str) -> str:
    """``wm.people_lines`` said shortly: the distance, the door between them, and that nobody stands deep in a room."""
    line = line.replace(", within talking distance", "")
    return re.sub(r", on either side of (the [^:]+): .*; neither stands deep in a room\.$", r" on either side of \1, neither deep in a room.", line)


# Owner, 2026-12-19: the camera's angle changes how the picture is taken, never the plan or where anything stands.
FIXED_PLACE = ("The place is the same in every picture: only the camera moves, and its walls, doors, windows and furniture keep "
               "their spots, sizes and the way they face.")
FRONT_AREA = 0.01  # of the picture: smaller, and which way it faces hardly shows


NOT_DRAWN = "- In the room's picture but out of sight from here, so not drawn: "


AS_STAGED = "descriptionStaged"


def held_now(spec: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    """The shot with what somebody holds called without the furniture it lay on before (``rc4_clip_story.off_its_place``). ``AS_STAGED``: its
    name in the staging line, by which held and worn are told apart ("coat" is in "wearing a long coat")."""
    from app.core import rc4_clip_story  # noqa: PLC0415 - it reads this module

    places = [str(o.get("label") or "") for o in record.get("objects") or []]
    return {**spec, "props": [{**p, "description": said, AS_STAGED: raw} if p.get("heldBy") and (raw := str(p.get("description") or "").strip().rstrip("."))
                              and (said := rc4_clip_story.off_its_place(raw, places)) != raw else p for p in spec.get("props") or []]}


def as_it_is(spec: dict[str, Any], record: dict[str, Any], became: dict[str, dict[str, str]], *texts: str | None) -> tuple[Any, ...]:
    """``(shot, place, *texts)`` with every thing of ``became`` described without what is no longer true of it: "looking at narrow
    flat-bottomed boat on a rope" when the rope was slipped a shot ago."""
    def of(thing: Any, said: Any) -> str:
        what = became.get(str(thing))
        return rc4_approved_picture.without_told(str(said or ""), what["told"]) if what and said else str(said or "")

    names, props = {}, []
    for p in spec.get("props") or []:
        said, name = str(p.get("description") or "").strip().rstrip("."), of(p.get("entityId"), p.get("description"))
        if name and str(p.get("entityId")) in became and name != said:
            names[said], p = name, {**p, "description": name}
        props.append(p)
    ways = "|".join(re.escape(x) for x in sorted(names, key=len, reverse=True))
    # the whole name of a thing and no part of another's: not the "lamp" of "desk lamp", nor of "lamp oil"
    whole = rf"((?:^|holding |looking at |facing |, |; | (?:and|the|an?|for|to|at|on|in|into|with|from|by|near|beside|under|behind|towards?) ))({ways})(?=$|[,;.\n]| and | \()"
    objects = [{**o, "look": of(o["objectId"], o.get("look"))} if str(o.get("objectId")) in became and o.get("look") else o for o in record.get("objects") or []]
    return {**spec, "props": props}, {**record, "objects": objects} if became else record, \
        *(re.sub(whole, lambda m: m[1] + names[m[2]], t, flags=re.M) if t and names else t for t in texts)


def _names(words: str, name: str) -> bool:
    """Whether ``words`` speak of the thing ``name``: "the opened trumpet case". Not where it is a verb, "they watch the door", or a part of
    another thing's name, "the map chest"; a Korean word has its ending on it."""
    if not name.isascii():
        return re.search(rf"(?<!\w){re.escape(name)}", words) is not None
    return re.search(rf"(?<!\w)(?:the|an?|his|her|their|its|this|that|\w+'s)\s+(?:[\w-]+\s+){{0,3}}?{re.escape(name)}(?=\s*(?:$|[,.;:!?)“”\"]|\n)|\s+(?:and|or|is|are|was|has|"
                     r"lies|stands|sits|rests|hangs|on|in|at|by|to|of|with|under|over|beside|behind|near|from|against|across|between|before|while|as|still)(?!\w))",
                     words, re.I) is not None


def _became(spec: dict[str, Any], record: dict[str, Any], plan: dict[str, Any], became: dict[str, dict[str, str]], words: dict[str, Any] | None,
            at_hand: set[str], named: set[str] | None) -> list[str]:
    """What the story has made of the things the place's own lines do not tell of: what somebody in the picture has in their hands, what shows
    through a doorway, and what the approved words of the picture name. Nothing else is brought into it."""
    labels = {str(o["objectId"]): str(o.get("label") or "") for o in record.get("objects") or []}
    through = {str(t["id"]) for gap in plan.get("gaps") or [] for t in rc4_background.told(gap, named)}
    cast = {str(c.get("entityId")) for c in spec.get("visibleCast") or []}
    opening = str((words or {}).get("entry_state") or "")
    out = []
    for key, what in became.items():
        if key in labels:
            name = labels[key] if key in at_hand or key in through else ""
        else:
            p = next((p for p in spec.get("props") or [] if str(p.get("entityId")) == key), {})
            name = str(p.get("description") or "").strip().rstrip(".")
            if str(p.get("heldBy")) not in cast and not any(_names(opening, x) for x in what.get("called") or []):
                name = ""
        if name and what["now"]:
            out.append(f"{wm._cap(wm._thing(name) if not re.match(r'(?:an?|the) ', name, re.I) else name)}, where it shows. {what['now']}")
    return out


def _only_its_light(light: str, place: list[str], record: dict[str, Any]) -> str:
    """What to add to the light where it names a thing that ``place`` (``place_lines``) says is not drawn: "lit by a hanging lamp" had the
    lamp drawn in a picture whose camera does not reach it (paid test 5D-3, 2026-12-29). The light stays, whatever it says of the lamp.
    Nothing of a name that another thing of the picture has too, as "lamp" is in "desk lamp"."""
    gone = f", {', '.join(line[len(NOT_DRAWN):].rstrip('.') for line in place if line.startswith(NOT_DRAWN))}, "
    shown = "\n".join(line for line in place if "so not drawn" not in line)
    named = []
    for label in sorted({str(o.get("label") or "").strip() for o in [*(record.get("objects") or []), *(record.get("openings") or [])]}, key=lambda x: (-len(x), x)):
        said = _by_name(label)
        if not said:
            continue
        away = f", {label}, " in gone
        gone = gone.replace(f", {label}, ", ", ")
        if away and re.search(said, light, re.I) and not re.search(said, shown, re.I):
            named.append(label)
        light = re.sub(said, " ", light, flags=re.I)  # "boxing ring" does not name a "ring" too
    return f" Named here, but out of this camera's view, so not drawn: {', '.join(wm._the(n) for n in named)}. The light itself stays as said." if named else ""


def _by_name(label: str) -> str | None:
    if re.search(r"[가-힣]", label):  # one syllable is part of too many other words
        return rf"(?<![가-힣]){re.escape(label)}(?=(?:이|가|은|는|을|를|의|에|에서|와|과|로|으로|도|만)?(?![가-힣]))" if len(label) > 1 else None
    return rf"(?<!\w){re.escape(label)}(?!\w)" if label else None


def _pictured_too(record: dict[str, Any], plan: dict[str, Any], whole: set[str], at_hand: set[str] | frozenset[str],
                  in_hands: list[str] | None = None) -> list[str]:
    """What the whole picture of a room shows, and this picture is not to: the thing marked for it (``wm.LEFT_OUT``) and what is clearly
    outside this frame. The request was silent on a fallen rack, the room's picture was not, and it was drawn (paid test 5D-2, 2026-12-28).
    Not what is called the same as something that does show, or that somebody has with them (``in_hands``)."""
    things = [o for o in record.get("objects") or [] if o.get("room") in whole and o.get("label") and not o.get("doorOf")]
    kept = {it["id"] for it in plan["view"]["items"]} | set(at_hand)
    called = {it.get("label") for it in plan["view"]["items"]} | {o["label"] for o in things if o["objectId"] in at_hand}
    away = [o for o in things if o.get(wm.LEFT_OUT)] + wm.out_of_sight(record, plan)
    return [o["label"] for o in away if o in things and o["objectId"] not in kept and o["label"] not in called and not _with_them(o["label"], in_hands)]


def _with_them(label: str, in_hands: list[str] | None) -> bool:
    """Whether somebody has a thing of this name with them: a request that has it in her hand cannot say it is not drawn."""
    from app.core import rc4_clip_story  # noqa: PLC0415 - it reads this module

    return any(rc4_clip_story.same_thing(label, said) for said in in_hands or [])


def place_lines(record: dict[str, Any], plan: dict[str, Any], pictured: set[str], whole: set[str],
                named: set[str] | None = None, at_hand: set[str] | frozenset[str] = frozenset(), from_approved: bool = False,
                in_hands: list[str] | None = None, opening: set[str] | frozenset[str] = frozenset(),
                became: dict[str, dict[str, str]] | None = None) -> list[str]:
    """What is in the frame and where. ``opening``: the things the approved opening names. ``from_approved``, ``in_hands`` (stage 5): ``_pictured_too``. ``pictured``: the things
    whose own picture goes with this request (it shows how they look, so no words say it again); ``whole``: the rooms whose picture does, and so their walls and floor."""
    rooms, cam, seen = wm._rooms(record), plan["camera"], plan["view"]
    entered = wm.in_doorway(record, plan)
    room = rooms.get(entered or cam["room"]) or {}
    name = wm._the(str(room.get("label") or cam["room"]))
    # Where two rooms show, both are told their own walls and floor: told of the far one only, the picture gave the wall on
    # this side of the door the paper of the room beyond (paid test 2026-12-19, shot 4-2).
    two = bool(plan.get("gaps")) and not entered
    made = "" if room.get("roomId") in whole and not two else str(room.get("finishes") or "").strip().rstrip(".")
    outdoor = room.get("kind") == "outdoor"
    out = [f"{wm._cap(name)}{f' ({made})' if made else ''}. {FIXED_PLACE}"]
    objects = {o["objectId"]: o for o in record.get("objects") or []}
    beyond = [] if entered else wm.beyond(record, plan)
    through = {t["id"] for b in beyond for t in b["seen"]}
    doors, gaps = False, {}
    if entered:
        edge = next((_door_look(record, o) for o in record.get("openings") or []
                     if _door_look(record, o) and {entered, cam["room"]} <= set(o.get("rooms") or [])), "")
        out.append("The camera stands in its open doorway, so the doorway is not in the picture: this room's walls and floor "
                   "are behind and beside everyone." + (f" If an edge of the doorway shows after all, it is: {edge}." if edge else ""))
    for it in seen["items"]:
        if it["kind"] == "person" or it.get("doorOf") or it["id"] in through:
            continue
        if it["kind"] == "object":
            if it.get("room") != (entered or cam["room"]):
                continue
            look = str((objects.get(it["id"]) or {}).get("look") or "").rstrip(".")
            now = (became or {}).get(it["id"]) or {}
            front = wm.front_words(record, objects.get(it["id"]) or {}, wm.pose_of(cam)) if it["box"]["area"] >= FRONT_AREA else ""
            if it["id"] in at_hand:
                continue  # said with whoever has it in their hands
            if (hidden := (plan.get("hiddenBy") or {}).get(it["id"])) and it["id"] in opening:
                continue
            if hidden:
                out.append(f"- {it['label']}: behind {hidden[0]} from here, so not drawn.")
                continue
            far = wm.far_behind(plan, it) if wm.planned(record) else None
            # its size in numbers: from one and the same camera "small" was a fifth of the picture and then a fifteenth (1-1, 1-4)
            wide = it["box"]["u1"] - it["box"]["u0"]
            far = (f", small, about {max(1, round(it['box']['depth'])):.0f} m from the camera and well behind {far}"
                   + (f", about {max(5, round(wide * 20) * 5)}% of the picture's width" if 0 <= it["box"]["u0"] and it["box"]["u1"] <= 1 else "")) if far else ""
            # no more than this: "only its left part shows, at her outline" had it drawn big and cut by the picture's edge
            partly = (plan.get("partlyBehind") or {}).get(it["id"])
            far += f", partly hidden by {partly[0]}" if partly else ""
            out.append(f"- {it['label']}, {_spot(it['box'])}{far}" + (f": {look}" if look and it["id"] not in pictured else "")
                       + (f". {wm._cap(front)}" if front else "") + "." + (f" {now['now']}" if now.get("now") else ""))
        elif not entered:
            o = wm._opening_for(record, it["id"]) or {}
            doors = doors or o.get("kind") == "door"
            look = "as in its picture, on both faces" if it["id"] in pictured else _door_look(record, o)
            state = "half open" if it["state"] == "ajar" and o.get("ajarAngle") else it["state"]
            line = f"- {it['label']}, {_spot(it['box'])}, {state}" + (f": {look}" if look else "")
            leaf = wm.leaf_seen(record, o, wm.pose_of(cam), it["state"], plan.get("aspect") or 16 / 9) \
                if o.get("kind") == "door" and it["state"] != "closed" else None
            hinge = re.search(rf"{wm.HINGED} (left|right) edge", wm.door_words(record, o, wm.pose_of(cam), seen["cameraRoom"]))
            if leaf and (it["state"] == "open" or leaf["way"] == leaf["edge"]):
                if it["state"] == "ajar":
                    gaps[it["id"]] = "right" if leaf["edge"] == "left" else "left"
                line += _open_leaf(record, plan, o, leaf, it["id"] in pictured)
            elif hinge and o.get("kind") == "door":
                edge = hinge.group(1)
                free = "right" if edge == "left" else "left"
                if it["state"] == "ajar":
                    gaps[it["id"]] = free
                line += (". It stands open and its leaf is outside the picture: only the empty doorway shows" if it["state"] == "open" else
                         f". Hinges on the {edge}, handle on the {free}" if it["state"] != "ajar" else
                         _half_leaf(record, o, seen["cameraRoom"], edge, free) if o.get("ajarAngle") else
                         f". Its leaf covers the {edge} part of the doorway, with the handle at the leaf's {free} edge; the "
                         f"narrow opening is at the {free}")
            if (hand := plan.get("doorHand") or {}).get("id") == it["id"]:
                from app.core import rc4_door_in_picture  # noqa: PLC0415 - it reads the world model

                line += f". {rc4_door_in_picture.hand_words(hand)}"
            out.append(line + ".")
    out.extend(f"- The {d['label']} is about {d['height']:.1f} m high, taller than everybody here: {d['who']}, {'even ' if from_approved else ''}standing in it, would not reach its top."
               for d in wm.beside_a_door(record, plan)[:1])
    out.extend(f"- {wm.lying_line(how)}" for how in ([] if entered else wm.lying_seen(record, plan)))
    if square := [wm._thing(o["label"]) for o in wm.square(record, plan)[:3]]:
        out.append(f"- {wm._cap(' and '.join(square) if len(square) < 3 else f'{square[0]}, {square[1]} and {square[2]}')} "
                   f"stand{'s' if len(square) == 1 else ''} straight along the wall, not turned in the room: the edges run the same "
                   "way as the wall and as the line where the wall meets the floor.")
    told = None if entered else plan.get("gaps")  # all that really shows through each doorway (``rc4_background``)
    if told is not None:
        out.extend(rc4_background.lines(record, plan, pictured, named, lambda o: _door_look(record, o)))
        doors = doors or bool(told)
        shown = {t["label"] for gap in told for t in rc4_background.told(gap, named)}
    for b in beyond if told is None else []:
        far = rooms.get(b.get("room")) or next((r for r in rooms.values() if r.get("label") == b["roomLabel"]), {})
        made = "" if far.get("roomId") in whole else str(far.get("finishes") or "").strip().rstrip(".")
        # An ajar door's leaf hides all but the strip at its free edge.
        free = gaps.get(b["openingId"])
        things = "; ".join(wm._seen_words({**t, "look": None} if t["id"] in pictured or t.get("edgeOn") else t) for t in b["seen"]
                           if not free or t["where"] == free or t["id"] in (named or ()))
        things = things.replace(", facing the camera", "")
        out.append(f"- Through the {b['label']}, and only there, {'a narrow strip' if free else 'part'} of {wm._the(b['roomLabel'])} shows"
                   f"{f' ({made})' if made else ''}: {things or ('the open ground there' if from_approved and far.get('kind') == 'outdoor' else 'bare walls and floor')}.")
    hidden = [h for b in beyond if b.get("room") in whole for h in b["hidden"]]
    gone = list(dict.fromkeys([*hidden, *((plan.get("behind") or []) if cam["room"] in whole else [])]))
    if told is not None:
        gone = [g for g in gone if g not in shown]
    if at_hand:
        held = {str(o.get("label") or "") for o in record.get("objects") or [] if o["objectId"] in at_hand}
        gone = [g for g in gone if g not in held]
    # what a picture sent with this shows of this room and this camera does not
    gone += [o["label"] for o in wm.out_of_sight(record, plan) if o["objectId"] in pictured and o["label"] not in gone]
    if from_approved:
        shown_there = {t["label"] for gap in plan.get("gaps") or [] for t in rc4_background.told(gap, named)}
        more = _pictured_too(record, plan, whole, at_hand, in_hands)
        theirs = {str(o.get("label")) for o in [*(record.get("objects") or []), *(record.get("openings") or [])]
                  if (o.get("objectId") or o.get("openingId")) in opening}
        gone = [g for g in dict.fromkeys([*gone, *(g for g in more if g not in shown_there)]) if not _with_them(g, in_hands) and g not in theirs]
        # an approved door this camera does not reach was not spoken of at all, and was drawn, shut or open as it came (paid test 5D-4)
        ways = {*(plan.get("inDoorways") or {}).values(), (plan.get("inDoorway") or {}).get("openingId"), *(g.get("openingId") for g in plan.get("gaps") or [])}
        away = [] if entered else [o for o in record.get("openings") or [] if o.get("kind") == "door" and cam["room"] in (o.get("rooms") or [])
                                   and o["openingId"] not in {it["id"] for it in seen["items"]} | through | set(at_hand) | set(opening) | ways
                                   and (plan.get("doors") or {}).get(o["openingId"]) in ("open", "closed", "ajar") and not _with_them(str(o["label"]), in_hands)]
        gone = [g for g in gone if g not in {o["label"] for o in away}]
        out.extend(f"- {wm._cap(wm._the(o['label']))} is out of this camera's view, so not drawn; should any of it show after all, it is "
                   f"{'half open' if plan['doors'][o['openingId']] == 'ajar' and o.get('ajarAngle') else plan['doors'][o['openingId']]}." for o in away)
    if gone:
        out.append(f"{NOT_DRAWN}{', '.join(gone)}.")
    for room_id in plan["references"]["missing"]:
        there = rooms.get(room_id) or {}
        out.append(f"- {wm._cap(wm._the(str(there.get('label') or room_id)))} has no picture: keep it plain.")
    out.extend(f"- The {label} is closed; nothing beyond it shows." for label in wm.closed_beyond(record, plan))
    missing = [k for k in opening if k not in {it["id"] for it in seen["items"]} | through | set(at_hand)]
    out.append(("- Apart from what is named here and what the approved words above have in the picture, " + (
                "nothing else stands there: no building, sign or object of your own." if outdoor else "the walls are plain.")) if missing else
               "- Nothing else stands there: no building, sign or object of your own." if outdoor else
               rc4_background.closing(bool(doors or at_hand)) if told or at_hand else
               f"- Other walls are plain: no {'other ' if doors else ''}door, window or furniture.")
    return out


# --- the request ----------------------------------------------------------------------------------------------------


def own_words(storyboard_doc: dict[str, Any] | None, frame: dict[str, Any]) -> list[str]:
    """The sentences the person wrote into this frame on the storyboard page and that are still in it. Theirs are sent
    word for word, never screened away; only the AI's own prose is."""
    out: list[str] = []
    for record in (storyboard_doc or {}).get("edits") or []:
        if record.get("kind") != "edit" or record.get("shotId") != frame.get("shot_id"):
            continue
        before = set(_sentences(record.get("before")))
        now = _sentences(frame.get(str(record.get("field"))))
        out += [s for s in _sentences(record.get("after")) if s not in before and s in now and s not in out]
    return out


def _sentences(text: Any) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?。])\s+|\n+", str(text or "")) if s.strip()]


def compile_frame(*, spec: dict[str, Any], record: dict[str, Any], plan: dict[str, Any], prose: str, look: str | None,
                  staging: str | None, performance: str | None, angle: str | None, looks_at: dict[str, tuple[float, float]],
                  feelings: dict[str, str], references: list[dict[str, Any]], guide_sent: bool, constraints: str | None = None,
                  moment: str | None = None, more: list[str | None] | None = None, no_lettering: bool = True,
                  own: list[str] | None = None, words: dict[str, Any] | None = None, nobody_yet: bool = False,
                  now: dict[str, str] | None = None, acted: dict[str, str] | None = None,
                  touching: bool | None = None, wins: str | None = None,
                  contacts: list[dict[str, str]] | None = None, door_names: dict[str, str] | None = None,
                  became: dict[str, dict[str, str]] | None = None, pictures: dict[str, Any] | None = None) -> dict[str, Any]:
    """``{text, removed, words}``: the whole request of one keyframe of a planned place. ``own``: ``own_words``.
    ``words``: the approved Direction's shot (``rc3_step4_words``). What happens is then said in its words, and the
    storyboard model's retelling of them is not sent. ``nobody_yet``: the only person of the shot comes in later
    (``rc4_clip_story.later``), so no part of them is in the frame. ``now``: ``now_is``.
    ``acted``: ``who_lines``. ``touching``, ``wins`` (stage 5, ``rc4_approved_picture``; None: read from the words, as before):
    whether the approved staging has two people in each other's arms, and on what the Direction's words win. ``contacts`` (stage 5
    too): what the people touch of the place (``rc4_approved_picture.contacts``). ``door_names``: ``by_name``.
    ``became``: what the story has made of a thing (``rc4_approved_picture.become``). ``pictures``: the numbers of the pictures sent with it
    (``rc3_input_images.numbers``), said beside what each shows; None: not said, as before."""
    if became:
        plan = {**plan, "gaps": [{**gap, "things": [{**t, "look": rc4_approved_picture.without_told(str(t.get("look") or ""), became[str(t["id"])]["told"])}
                                                    if str(t["id"]) in became and t.get("look") else t for t in gap["things"]]} for gap in plan["gaps"]]} \
            if plan.get("gaps") else plan
        spec, record, staging, performance = as_it_is(spec, record, became, staging, performance)
    if contacts is not None:
        as_held = held_now(spec, record)
        for was, now_said in zip(spec.get("props") or [], as_held["props"], strict=True):
            if was != now_said:  # somebody who looks at it
                performance = (performance or "").replace(f"looking at {str(was['description']).strip().rstrip('.')}", f"looking at {now_said['description']}")
        spec = as_held
        staging, performance = by_name(staging, door_names or {}), by_name(performance, door_names or {})
        if rc3_step4_words.has_words(words):
            performance = face_only(performance)
    words = words if rc3_step4_words.has_words(words) else None
    staging = by_the_door(staging, record) if contacts is not None else staging
    naming = rc3_step4_words.without_measures(words) if contacts is not None else words
    held_close = rc3_step4_words.touching(words) if touching is None else touching
    embraced = {frozenset(map(str, pair)) for pair in plan.get("pairs") or []} if contacts is not None and held_close else set()  # who holds whom
    # new way: "sharp focus on the tag in his hands" is a picture with his hands in it, whatever its size is called
    hands = rc3_step4_words.hands_shown(words, focus=contacts is not None)
    for sentence in own or []:
        prose = prose.replace(sentence, " ")
    f = spec.get("framing") or {}
    size, detail, cast = str(f.get("size") or "").upper(), on_a_detail(spec), spec.get("visibleCast") or []
    head = ", ".join(x for x in (rc3_shot_spec.SIZE_WORDS.get(f.get("size") or "", ""),
                                 rc3_shot_spec.ANGLE_WORDS.get(f.get("angle") or "", "")) if x)
    on = wm._opening_for(record, f.get("toward")) or {}
    toward = rc3_shot_spec._toward_words(spec, f.get("toward")) or (wm._the(on["label"]) if on.get("label") else None)
    shot = f"SHOT: {head}{f' on {toward}' if toward else ''}."
    if detail and not (nobody_yet and not cast):
        shot += " Only the part of the person that the action below names is in the frame; no face."
    elif cast and wm.SIZE_CUT.get(size):
        cut = wm.SIZE_CUT[size]
        if size in FACE_ONLY and hands:  # "only the tip of the hand holding the phone"
            cut = re.sub(r", with no chest, hands or legs in it$", "", cut)
        if size in FACE_ONLY and len(cast) > 1:  # a two-shot: one face cannot fill the frame beside the other
            cut = cut.replace("the face fills most of the frame height", "both faces are large in the frame")
        shot += f" {wm._cap(cut)}."
    if size in ("MLS", "LS") and cast and _roomy(plan, cast):
        shot += " The lens is wide, so the room shows on both sides and the figure is in it nearly from head to toe."
    if plan.get("cutAbove"):
        shot = shot.replace(rc3_shot_spec.ANGLE_WORDS["eye"], "level camera", 1) + _cut_words(plan)
    if plan.get("floor"):
        angle = None
        shot += f" The camera is at floor height, about {plan['camera']['z']:.1f} m above the floor, level, square to the doorway."
        if detail:
            shot += _low_frame(record, plan, on)
    shot += f" Only {' and '.join(str(c['name']) for c in cast)} {'is' if len(cast) == 1 else 'are'} in the picture." \
        if cast else " Nobody is in the picture."
    if angle and str(f.get("angle") or "") in ("low", "high") and f"a {f['angle']} angle" not in angle:
        angle = None  # the plan's nearest camera looks the other way: the Direction's angle is the one that is said
    if angle:
        shot += " " + re.sub(r"^CAMERA ANGLE: a", "A", angle)
    ids = {str(r.get("assetId") or "") for r in references}
    pictured = {o for o in [*(x["objectId"] for x in record.get("objects") or []),
                            *(x["openingId"] for x in record.get("openings") or [])] if any(a.endswith(f":{o}") for a in ids)}
    # the rooms a whole picture of is sent: its own sheet, or a picture of the record (its id names the place first, so
    # "…:L_FLAT:X_HALL:back" is the hall's and not the flat's)
    whole = {str(p["room"]) for p in record.get("pictures") or [] if any(a.endswith(f":{p['pictureId']}") for a in ids)} \
        | {a[3:] for a in ids if a.startswith("BG:")}
    pictured |= in_pictures(record, ids)
    who = who_lines(spec, plan, look=look, staging=staging, performance=performance, looks_at=looks_at, feelings=feelings,
                    words=words, beyond_door=behind_doors(record, plan), now=now, acted=acted,
                    nearer=door_is_nearer(record, plan), touching=touching, doorways=wm.doorway_lines(record, plan), hands=hands,
                    arms={e for pair in embraced for e in pair} if embraced else None)
    at_hand = at_their_hands(record, plan, contacts or [], {str(c["name"]) for c in cast}, set(rc3_step4_words.named(naming, record)) if words else None,
                             pictured | {str(o["objectId"]) for o in record.get("objects") or [] if o.get("room") in whole})
    held_ids = {c["id"] for c in at_hand}
    # new way: what the approved opening has in the picture is never said to be out of it, whatever the planned camera reaches
    opening = {k for k, v in rc3_step4_words.named(naming, record).items() if v["first"]} if words and contacts is not None else set()
    place = place_lines(record, plan, pictured, whole, opening=opening, named=set(rc3_step4_words.named(naming, record)) if words else None, at_hand=held_ids,
                        from_approved=contacts is not None, in_hands=[str(p.get("description") or "") for p in spec.get("props") or [] if p.get("heldBy")],
                        became=became)
    staged = _staged(staging)
    staged["light"] = _light_once(light_in_frame(staged["light"], record, plan))
    held = [x for x in staged["held"] if any(str(c["name"]) in x for c in cast) and not wm.in_doorway(record, plan)
            and any(it["kind"] == "opening" for it in plan["view"]["items"])]
    shown = {c.get("entityId") for c in cast}  # how far apart two people stand says something only where both are in the picture
    both = {**plan, "placed": {k: p for k, p in (plan.get("placed") or {}).items() if k in shown}}
    if embraced and len(cast) > 2:  # only those two are in each other's arms: the others stand where they stand (review H1)
        held_close = False
    apart = [_apart(x) for x in wm.people_lines(record, both, embraced)] if len(cast) > 1 and not held_close else []
    sizes = [x for x in plan.get("scale") or [] if len(cast) > 1 and not x.startswith("The ")]
    if words and len(cast) > 1 and not detail and not held_close:
        sizes += sizes_seen(plan, shown)
    if words:
        told = rc3_step4_words.lines(words, unseen_names(naming, record, plan, held_ids | opening), opening_last=contacts is not None) + _other_side(words, record, plan)
        told += [c["line"] for c in at_hand]
        told += _became(spec, record, plan, became or {}, words, held_ids, set(rc3_step4_words.named(naming, record)))
        text, removed, staged["other"], staged["also"] = "", [{"text": prose.strip(), "why": "direction"}], [], ""
    else:
        told = []
        text, removed = screened(prose, spec=spec, record=record, plan=plan,
                                 said="\n".join([shot, *who, *place, *held, *staged["other"], staged["also"], staged["light"]]),
                                 acting=bool(performance) or detail)
    rules = ["How people, things and rooms look comes from the pictures; where they stand and how big they are from this text"
             + (" and the layout guide." if guide_sent else ".")]
    if no_lettering:
        rules.append("No lettering, numbers, arrows or speech bubbles.")
    blocks = [
        moment, constraints, shot,
        "\n".join(["WHO (keep exactly):", *who, *(f"- {x}" for x in [*apart, *sizes])]) if who else None,
        "\n".join([f"WHAT HAPPENS (the approved direction, word for word; {wins or 'on pose, hands, touch and expression it wins'}):", *told, *held]) if told else
        "\n".join(x for x in (f"WHAT HAPPENS: {text}" if text else "", *held, *staged["other"],
                              f"Also there: {staged['also']}." if staged["also"] else "") if x) or None,
        "\n".join(["PLACE: " + place[0], *place[1:]]),
        f"LIGHT: {staged['light']}." + (_only_its_light(staged["light"], place, record) if contacts is not None else "") if staged["light"] else None,
        f"ASKED FOR THIS PICTURE ({wins or 'these words win over any line above'}): " + " ".join(own) if own else None,
        *(more or []),
        " ".join(rules)]
    request = half_open("\n\n".join(b.strip() for b in blocks if b and b.strip()), record)
    words_sent = word_count(request)
    if pictures:
        request = rc3_input_images.cite(request, pictures, spec=spec, record=record, plan=plan)
    return {"text": request, "removed": removed, "words": words_sent, "version": VERSION}


def half_open(text: str, record: dict[str, Any]) -> str:
    """The request without "only a narrow gap" for a door its own words have half open."""
    if not any(o.get("ajarAngle") for o in record.get("openings") or []):
        return text
    return text.replace(AJAR_GLOSS, "half open").replace("a narrow strip of", "part of")


def _other_side(words: dict[str, Any], record: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """Where the words have the door come from the side its hinges are not on in the approved place, seen from here: the place
    is right, and the words went to the picture beside it, so the door was drawn to fit neither (shot 3-5, 2026-12-20)."""
    side = rc3_step4_words.leaf_side(words)
    doors = [o for it in plan["view"]["items"] if it["kind"] == "opening" and (o := wm._opening_for(record, it["id"])) and o.get("kind") == "door"]
    edge = wm.hinge_edge(doors[0], wm.pose_of(plan["camera"])) if side and len(doors) == 1 else None
    if not edge or edge == side:
        return []
    return [f"These words have the door come from the {side}. In this place, seen from here, the {doors[0].get('label')} hangs on its {edge} side "
            f"and closes toward its {side} side: draw it so."]


def _low_frame(record: dict[str, Any], plan: dict[str, Any], on: dict[str, Any]) -> str:
    """How high the picture reaches at the doorway a floor camera looks at: a close-up of a threshold and of shoes was
    drawn up to the door's handle and her waist (shot 3-5, 2026-12-20)."""
    cam = plan["camera"]
    if not on.get("span"):
        return ""
    x, y = wm._centre({"box": [*on["span"][0], *on["span"][1]]})
    up = math.radians(float(cam.get("pitch") or 0.0) + wm._vfov(cam["hfov"], plan.get("aspect") or 16 / 9) / 2)
    top = cam["z"] + math.hypot(x - cam["x"], y - cam["y"]) * math.tan(up)
    if top >= LOW_FRAME:
        return ""
    return (f" The picture reaches only about {max(1, round(top * 10)) * 10} cm up at the {on.get('label')}: the threshold, the bottom edge of the "
            "door and, of anyone, the shoes and the lowest part of the legs fill it. Handles, hands and anything higher are above its "
            "top edge.")


def _roomy(plan: dict[str, Any], cast: list[dict[str, Any]]) -> bool:
    """Whether this camera's lens shows much more than its shot size names (``wm.NAMED_LENSES``)."""
    cam, people = plan["camera"], [p for c in cast if (p := (plan.get("placed") or {}).get(c.get("entityId")))]
    far = min((math.hypot(p["x"] - cam["x"], p["y"] - cam["y"]) for p in people), default=0.0)
    return cam["hfov"] > 75 and 2 * far * math.tan(math.radians(wm._vfov(cam["hfov"], 16 / 9)) / 2) > 2.0


def at_their_hands(record: dict[str, Any], plan: dict[str, Any], contacts: list[dict[str, str]], cast: set[str],
                   named: set[str] | None = None, pictured: set[str] | frozenset[str] = frozenset()) -> list[dict[str, str]]:
    """``[{"id", "line"}]``: the things and doors of the place somebody of this picture touches while the plan does not show them. The
    place's drawing has them metres away, or behind the very person; the request then said "grips the red wheel" and "leave the red
    wheel out" at once, and a second wheel was drawn (paid test 5D, 2026-12-28). ``pictured``: the things a picture sent with the request
    shows; it still put the wheel on its wall as well in one of two (5D-2)."""
    hidden = set(plan.get("hiddenBy") or {})
    seen = {it["id"] for it in plan["view"]["items"]} | {t["id"] for gap in plan.get("gaps") or [] for t in rc4_background.told(gap, named)}
    labels = {**{o["objectId"]: o.get("label") for o in record.get("objects") or []},
              **{o["openingId"]: o.get("label") for o in record.get("openings") or []}}
    out: dict[str, dict[str, str]] = {}
    for c in contacts:
        label = str(labels.get(c["id"]) or "")
        if not label or c["name"] not in cast or (c["id"] in seen and c["id"] not in hidden):
            continue
        thing = wm._thing(label)
        said = f"{c['name']}: {c['how'] or 'touching'} {thing}."
        if c["id"] in out:
            out[c["id"]]["line"] = f"{said} {out[c['id']]['line']}"
        else:
            alone = sum(str(x or "") == label for x in labels.values()) == 1
            out[c["id"]] = {"id": c["id"], "line": f"{said} {f'That is the only {label} of this picture: it' if alone else 'It'} is right there at "
                                                   f"{c['name']}, drawn once where the frame shows that part{', and nowhere else' if alone else ''}."}
    fixed = {str(o["objectId"]) for o in record.get("objects") or []}
    for key, c in out.items():
        if key in pictured and key in fixed and "nowhere else" in c["line"]:
            c["line"] += " It is the same one the room's picture shows: not copied from there a second time."
    return list(out.values())


def unseen_names(words: dict[str, Any] | None, record: dict[str, Any], plan: dict[str, Any],
                 at_hand: set[str] | frozenset[str] = frozenset()) -> list[str]:
    """The things of the approved place the Direction's words name and this camera does not see. ``at_hand``: ``at_their_hands``."""
    seen = {it["id"] for it in plan["view"]["items"]} | set(at_hand)
    entered = wm.in_doorway(record, plan)
    if words and wm.planned(record):  # what the place lines have showing through a doorway is in the picture as well
        told = set(rc3_step4_words.named(words, record))
        seen |= {t["id"] for gap in plan.get("gaps") or [] for t in rc4_background.told(gap, told)}
    things = [*((o["objectId"], o) for o in record.get("objects") or []), *((o["openingId"], o) for o in record.get("openings") or [])]
    # what the focus names counts too: "the desk beside the bed, shown as the camera draws back" was drawn at once (shot 2-1)
    wanted = {**rc3_step4_words.named({"entry_state": (words or {}).get("focus")}, record), **rc3_step4_words.named(words, record)}
    held = {str(o.get("label") or key) for key, o in things if key in at_hand}  # nor what is called the same
    return [wm._the(name) for key, o in things
            if key in wanted and key not in seen and (name := str(o.get("label") or key)) not in held and not (entered and o.get("openingId"))]


def for_cut(references: list[dict[str, Any]], spec: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The references without a person's picture the frame cannot use: head to toe for a frame filled by a face, the face
    for a close shot of something else. Only where another picture of the same person stays."""
    size = str(((spec or {}).get("framing") or {}).get("size") or "").upper()
    useless = "face" if on_a_detail(spec) else "body" if size in FACE_ONLY else None
    crops: dict[str, set[str]] = {}
    for r in references:
        crops.setdefault(str(r.get("assetId")), set()).add(str(r.get("crop")))
    return [r for r in references if r.get("crop") != useless or not useless or len(crops[str(r.get("assetId"))]) < 2]


# --- what would be paid for in vain --------------------------------------------------------------------------------

BEHIND_DOOR = "FRAME_HELD_BEHIND_DOOR"  # someone in the frame stands behind a closed door from this camera
DOOR_PICTURE = "FRAME_HELD_DOOR_PICTURE"  # the door's picture has its handle on the side where the plan has its hinges
HOLD_WORDS = {
    BEHIND_DOOR: "{who} is behind the closed {door} in this shot, so no picture can show it. In Direction, let the shot start "
                 "with the door open, or show only one side of it. Nothing was drawn or charged.",
    DOOR_PICTURE: "The {door} opens on one side in the place plan and on the other side in its picture. Draw the place's "
                  "picture again, or turn the door in the plan. Nothing was drawn or charged.",
}


def conflicts(*, spec: dict[str, Any], record: dict[str, Any], plan: dict[str, Any], text: str,
              angle: str | None = None) -> list[dict[str, Any]]:
    """What in this request cannot be true together, before anything is paid: ``{code, hold, ...}``. ``hold``: no wording
    can help, only the person (the Direction, the place's picture). The others are what ``compile_frame`` keeps out of
    the words; one that comes back is recorded on the frame, never sent in silence."""
    out: list[dict[str, Any]] = []
    cam, placed, doors = plan["camera"], plan.get("placed") or {}, plan.get("doors") or {}
    entered = wm.in_doorway(record, plan)
    shown = [] if entered else [it for it in plan["view"]["items"] if it["kind"] == "opening"]
    openings = {o["openingId"]: o for o in record.get("openings") or []}
    for c in spec.get("visibleCast") or []:
        person = placed.get(c.get("entityId"))
        if not person or person["room"] == cam["room"]:
            continue
        between = [o for o in openings.values() if person["room"] in o["rooms"]]
        if between and all(o.get("kind") == "door" and doors.get(o["openingId"], "closed") == "closed" for o in between):
            out.append({"code": BEHIND_DOOR, "hold": True, "who": c.get("name"), "door": between[0].get("label") or "door"})
    for it in shown:
        o = openings.get(it["id"]) or {}
        if o.get("kind") == "door" and o.get("hinge") and any(
                (p.get("doors") or {}).get(it["id"], {}).get("agrees") is False and not p.get("lookOnly")
                for p in record.get("pictures") or []):
            out.append({"code": DOOR_PICTURE, "hold": True, "door": it["label"]})
    parts = dict(re.findall(r"(?ms)^(WHO|WHAT HAPPENS)[^:\n]*:(.*?)(?=\n\n|\Z)", text))
    happens = parts.get("WHAT HAPPENS", "")
    if "word for word" not in text and not any(
            (openings.get(it["id"]) or {}).get("kind") == "door" for it in shown) and _DOOR.search(happens):
        out.append({"code": "door_not_in_frame", "hold": False})
    if str((spec.get("framing") or {}).get("size") or "").upper() in CLOSE and not on_a_detail(spec) and any(
            _LEGS.search(x) for x in re.findall(r"Wearing ([^.]*)\.", parts.get("WHO", ""))):
        out.append({"code": "clothes_below_the_cut", "hold": False})
    wanted = str((spec.get("framing") or {}).get("angle") or "")
    if angle and wanted in ("low", "high") and f"a {wanted} angle" not in angle:
        out.append({"code": "camera_angle", "hold": False, "wanted": wanted})
    long = word_count(re.sub(r"“[^”]*”", " ", text))
    if long > MOST_WORDS:
        out.append({"code": "long", "hold": False, "words": long})
    return out


def hold_message(found: list[dict[str, Any]]) -> str | None:
    first = next((c for c in found if c["hold"]), None)
    return f"{first['code']}: {HOLD_WORDS[first['code']].format(**{'who': '', 'door': '', **first})}" if first else None


# --- an outfit the approved picture shows already ------------------------------------------------------------------

SAME_OUTFIT = 0.8


def outfit_shown(label: Any, approved: Any) -> bool:
    """Whether the outfit staging dresses someone in is the one their approved picture wears: "she got dressed" hid that
    picture as if she had changed, and her light-blue jeans were drawn brown (S04_SH04)."""
    a, b = _words(str(label or "")), _words(str(approved or ""))
    return bool(a) and bool(b) and len(a & b) / len(a) >= SAME_OUTFIT and len(a & b) / len(b) >= SAME_OUTFIT
