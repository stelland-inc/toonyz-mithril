"""RC4 E2-6 (V-5): the Bible view check, one short vision read of a room view against the room's layout.

Mithril-owned template. The layout says which objects stand against the wall the view faces and how many of each;
the read counts them in the picture and names any large object the room's layout does not have. The findings
(``rc3_bible_views.check_findings``) come from the counts, not from the model's opinion.
"""

from app.prompts.base import PromptTemplate

RC3_BIBLE_VIEW_CHECK_TEXT = """You check one picture of a room against the room's layout.

INPUT
- The user message is JSON: "wall" is the wall of the room the picture is meant to face (N, E, S or W); "expected" lists the objects the layout puts against that wall, each with how many of it there should be; "otherWalls" names the objects that stand against the room's other walls.
- The picture is attached after the message.

REPLY
- counts: for each expected object, how many of it the picture shows (0 when it is not in view), as {element, count} with the element named exactly as listed.
- extra: each door, window, large piece of furniture or fixed fixture the picture shows that is neither an expected object nor one of the other walls' objects, as {element, kind}: element in one or two English words, kind one of door, window, furniture, fixture. Small props, decor, light and shadows are not extra.
- people: count every person or human figure in the picture, anyone partly visible, far away or in shadow. Pictures, posters, statues and mannequins do not count.
- Only what the picture shows."""


def _render() -> str:
    return RC3_BIBLE_VIEW_CHECK_TEXT


ACTIVE_RC3_BIBLE_VIEW_CHECK_PROMPT = PromptTemplate(
    id="rc3_bible_view_check",
    version="v1",
    model="gemini-3.5-flash-lite",
    _render=_render,
    _hash_extra=(RC3_BIBLE_VIEW_CHECK_TEXT,),
)
