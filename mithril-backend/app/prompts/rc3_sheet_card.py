"""The sheet card (intent rc3-keyframes-drift-from-their-sheets): fixed facts read from one sheet image.

A Mithril-owned template, not part of the RC3 package. QA Q2's keyframes changed a character's hair
and costume, and the flat's door, from shot to shot: the sheets went to the image model as pictures,
but the text named only hair (partly in Korean) and nothing about the costume or the room. A vision
model reads each character sheet or background image once and writes, in short English, what an
illustrator must keep; the card leads every keyframe prompt that uses the image and its checks.
"""

from app.prompts.base import PromptTemplate

RC3_SHEET_CARD_TEXT = """You read one design reference image for an illustrated episode and write the fixed visual facts an illustrator must keep when drawing it in every panel.

INPUT
- The user message is JSON: "kind" is character or background; "name" is what the story calls it; "notes" is the designer's own description, which may be in Korean.
- The image is attached after the message. A character sheet shows one character from several sides, with faces and poses; a background shows one place, empty.

WRITE
- Short English phrases, concrete and visual: colours, materials, shapes, lengths and positions. No story, mood or personality.
- Only what the image shows. Where the notes add a fixed fact the image does not contradict (such as eye colour), you may use it.
- For a character: hair (colour, length, style, fringe), eyes (colour), face (shape and anything distinctive), build, costume (the main outfit, garment by garment, with colours, patterns and trims), accessories (or "none").
- For a background: door (colour, material, glass, handle, where it is), windows (how many, frame, where), furniture (each large piece with its colour and where it stands: left wall, right wall, back wall, centre), walls_floor (colours and materials), layout (one sentence placing the main pieces relative to the door, as if standing inside facing it).
- Leave a field empty only when the image gives nothing for it."""


def _render() -> str:
    return RC3_SHEET_CARD_TEXT


ACTIVE_RC3_SHEET_CARD_PROMPT = PromptTemplate(
    id="rc3_sheet_card",
    version="v1",
    model="gemini-3.5-flash-lite",
    _render=_render,
    _hash_extra=(RC3_SHEET_CARD_TEXT,),
)
