"""Place record and people check (audit P1.4, VIS-02/15/16): two short vision reads of a place image.

Mithril-owned templates. The record lists what a place is made of, by wall, with no screen positions.
Cards with positions locked every shot to the background's composition. The people check counts
anyone drawn into a background or plate: an English-only, name-blind text guard let people through.
"""

from app.prompts.base import PromptTemplate

RC3_PLACE_RECORD_TEXT = """You look at one empty background picture of a place in an illustrated episode and list its fixed elements, so other pictures of the same place, seen from other directions, keep them.

INPUT
- The user message is JSON: "name" is the place; "notes" is the designer's description, which may be in Korean.
- The picture is attached after the message.

WRITE
- elements: each door, window, large piece of furniture and fixed fixture (a fireplace, a counter, shelving built in). For each:
  - element: one or two English words ("door", "bed", "window", "desk").
  - identity: what it looks like, in short English: material, colour, design, glass, handles, patterns. Never where it is in the picture, never left, right, near or far.
  - wall: far for the wall the picture faces, left or right for the side walls. An element on the floor away from the walls goes with the wall it is closest to.
- light: the time of day and the light sources, in a few words.
- Only what the picture shows. No people, no mood, no story."""

RC3_PEOPLE_CHECK_TEXT = """You check one background picture that must show an empty place.

INPUT
- The user message is JSON: "elements" lists the place's fixed elements by name (it may be empty).
- The picture is attached after the message.

REPLY
- people: count every person or human figure in it: anyone partly visible, far away, in shadow, as a silhouette, or seen through a window or door. Pictures, posters, statues and mannequins do not count.
- where: a few words on where they are, or empty.
- counts: for each listed element, how many of it the picture shows (0 when it is not in view), as {element, count} with the element named exactly as listed."""


def _record() -> str:
    return RC3_PLACE_RECORD_TEXT


def _people() -> str:
    return RC3_PEOPLE_CHECK_TEXT


ACTIVE_RC3_PLACE_RECORD_PROMPT = PromptTemplate(
    id="rc3_place_record",
    version="v1",
    model="gemini-3.5-flash-lite",
    _render=_record,
    _hash_extra=(RC3_PLACE_RECORD_TEXT,),
)

ACTIVE_RC3_PEOPLE_CHECK_PROMPT = PromptTemplate(
    id="rc3_people_check",
    version="v2",
    model="gemini-3.5-flash-lite",
    _render=_people,
    _hash_extra=(RC3_PEOPLE_CHECK_TEXT,),
)
