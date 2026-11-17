"""Identity crops (audit P1.3, VIS-04): where the panels a frame needs are on one character sheet.

A Mithril-owned template. The whole sheet was the identity reference of every keyframe and clip,
and its printed labels, layout and many figures leaked into frames. One vision call finds three
panels by their boxes, and code cuts them onto grey. The same call reads the hair and eye colour,
so a child and an adult variant can be compared without a second call.
"""

from app.prompts.base import PromptTemplate

RC3_IDENTITY_CROP_TEXT = """You look at one character reference page for an illustrated episode and find three panels on it.

INPUT
- The user message is JSON: "name" is the character.
- The page is attached after the message. It shows one character several times: a row of views of the body, face close-ups with different expressions and mouth shapes, and full-body poses, sometimes under different lighting.

FIND (each as a box [ymin, xmin, ymax, xmax], whole numbers from 0 to 1000 across the page)
- face: the neutral, front-facing face close-up (no smile, mouth closed). If there is none, the calmest front-facing face.
- body: one standing, front-facing figure seen from head to feet, in plain daylight. Not a silhouette, not back-lit, not at night, not walking, running, sitting or jumping. If no full figure shows the head, the front view of the body.
- torso: the front view of the body framed from the neck down, if the page has one; otherwise an empty list.
Each box holds one figure only: tight around it, with no neighbouring panel and no printed words inside.

ALSO
- hair_colour and eye_colour: the colour words that fit the face close-up best.
- printed_text: true if any letters, words or numbers are printed anywhere on the page."""


def _render() -> str:
    return RC3_IDENTITY_CROP_TEXT


ACTIVE_RC3_IDENTITY_CROP_PROMPT = PromptTemplate(
    id="rc3_identity_crop",
    version="v1",
    model="gemini-3.5-flash-lite",
    _render=_render,
    _hash_extra=(RC3_IDENTITY_CROP_TEXT,),
)
