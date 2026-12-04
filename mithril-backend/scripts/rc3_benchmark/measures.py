"""The D11 measures (condition 2): what QA-S1 can measure, how, and what it cannot.

``kind``:
- ``auto``: computed in code from the recorded documents (requests, references, traces). $0, repeatable.
- ``owner``: needs a person looking at the picture or clip; the sheet has an empty ``ownerScore`` column. A vision
  model's answer is shown beside it only as ``modelAnswer`` (uncalibrated: no kind is calibrated yet, D-03 / S3-408).
- ``blocked``: measurable on QA-S1 once an owner input exists (the approved must-stay list); reported, never scored.
- ``gap``: not measurable on QA-S1 at all; listed so it is never mistaken for a pass.

``measurable`` follows D11: C and B measurable for the listed items, S only partly.
"""

from __future__ import annotations

MEASURES: tuple[dict[str, str], ...] = (
    # --- C: characters ---------------------------------------------------------------------------------------------
    {"id": "C-REF", "outcome": "C", "measurable": "yes", "kind": "auto",
     "what": "Each clip's references are its keyframe's references, and its start image is the keyframe",
     "source": "D11 c.2 (clip / keyframe reference consistency); D3 S3-409 condition 6"},
    {"id": "C-SCAR-REQ", "outcome": "C", "measurable": "yes", "kind": "auto",
     "what": "Every keyframe and clip request with the scarred enemy in frame states the scar",
     "source": "D11 c.2 (the scar correction)"},
    {"id": "C-LOOK-REQ", "outcome": "C", "measurable": "yes", "kind": "auto",
     "what": "Every keyframe request names each in-frame character's look (LOOK block)",
     "source": "D11 c.2 (hair, outfit)"},
    {"id": "C-SCAR-IMG", "outcome": "C", "measurable": "yes", "kind": "owner",
     "what": "The scar is on the enemy's left cheek in the picture", "source": "D11 c.2"},
    {"id": "C-HAIR-IMG", "outcome": "C", "measurable": "yes", "kind": "owner",
     "what": "Each character's hair matches their sheet", "source": "D11 c.2"},
    {"id": "C-OUTFIT-IMG", "outcome": "C", "measurable": "yes", "kind": "owner",
     "what": "Each character's outfit matches their sheet", "source": "D11 c.2"},
    # --- B: backgrounds --------------------------------------------------------------------------------------------
    {"id": "B-BIND", "outcome": "B", "measurable": "yes", "kind": "auto",
     "what": "Each shot is drawn on its scene's own background (binding ok)", "source": "D11 c.2 (wall-facing references)"},
    {"id": "B-WALL", "outcome": "B", "measurable": "yes", "kind": "auto",
     "what": "Each room shot uses the picture of the wall it faces (recorded view equals the solved wall)",
     "source": "D11 c.2 (wall-facing references)"},
    {"id": "B-KITCHEN-SAME", "outcome": "B", "measurable": "yes", "kind": "auto",
     "what": "The morning and night kitchen shots use the same kitchen background", "source": "D11 c.2"},
    {"id": "B-KITCHEN-IMG", "outcome": "B", "measurable": "yes", "kind": "owner",
     "what": "The morning and night kitchen are the same room under different light", "source": "D11 c.2"},
    {"id": "B-MUST-STAY", "outcome": "B", "measurable": "yes", "kind": "blocked",
     "what": "Each approved must-stay object is on its wall in every room shot that views it",
     "source": "D11 c.2, c.3 (owner-approved list, option ii)"},
    # --- S: scenes (partly measurable) -----------------------------------------------------------------------------
    {"id": "S-STAGING", "outcome": "S", "measurable": "partly", "kind": "auto",
     "what": "Every keyframe and clip was sent its shot's staging", "source": "D11 c.2 (S partly measurable)"},
    {"id": "S-CLIP-CHECKS", "outcome": "S", "measurable": "partly", "kind": "auto",
     "what": "Clip checks found no in-clip cut, fade to black or opening unlike the keyframe (warn-only, D3)",
     "source": "D11 c.2; D3 clip checks"},
    {"id": "S-FLOW-IMG", "outcome": "S", "measurable": "partly", "kind": "owner",
     "what": "Consecutive shots of a scene read as one continuous, natural scene", "source": "D11 c.2"},
)

# D11 condition 2: explicit measurement gaps until suitable authorized material exists.
GAPS: tuple[dict[str, str], ...] = tuple(
    {"id": gid, "outcome": outcome, "measurable": "no", "kind": "gap", "what": what, "source": "D11 c.2 (explicit gap)"}
    for gid, outcome, what in (
        ("GAP-HIDDEN-FACE", "C", "hidden faces"),
        ("GAP-OUTFIT-CHANGE", "C", "outfit changes at cited moments"),
        ("GAP-MOVEMENT", "S", "movement and physical contact"),
        ("GAP-AGE", "C", "age states"),
        ("GAP-CROWD", "S", "crowds or groups"),
        ("GAP-ROOM-OBJECTS", "B", "object-by-object room descriptions"),
    )
)


def catalogue() -> list[dict[str, str]]:
    return [*MEASURES, *GAPS]
