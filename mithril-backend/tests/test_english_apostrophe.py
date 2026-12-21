"""A model writes "Narin’s" as often as "Narin's": the two are the same word to every reader of Steps 3 to 6."""

import pytest

from app.core import (
    rc3_background_inventory,
    rc3_handoff_carry,
    rc3_state_v2,
    rc3_step45_consistency,
    rc4_shot_agreement,
    rc4_shot_contract,
    rc4_unseen_face,
)

PEOPLE = {
    "N": {"names": ["나린", "Narin"], "cast": True, "young": False, "shared": []},
    "M": {"names": ["마커스", "Marcus"], "cast": True, "young": False, "shared": []},
}


def _shot(text):
    return {"entry_state": text, "composition": text, "camera_movement": "", "focus": "", "acting": []}


READERS = {
    "outside": rc3_handoff_carry.places_outside,
    "hints": rc3_handoff_carry.hints_outside,
    "plain": rc3_state_v2._plain,
    "bare": lambda t: rc3_background_inventory._OWNER.match(t) is not None,
    "placed": lambda t: rc4_shot_agreement.placed(_shot(t), PEOPLE),
    "shown": lambda t: rc4_shot_agreement.shown(_shot(t), PEOPLE),
    "hidden": lambda t: rc4_unseen_face.said(_shot(t), PEOPLE),
    "embrace": lambda t: bool(rc4_shot_contract._EMBRACE.search(t)),
}
TEXTS = [
    "outside Narin's front door", "outside of 나린's apartment", "inside Narin's flat, in the hall", "beyond Narin's windows",
    "just outside the door of Narin's study", "Narin's desk", "나린's bag", "the host's shoulder bag",
    "Narin's face is hidden by shadow", "Marcus's face is out of frame", "나린's figure on the left of the frame",
    "Over Marcus's shoulder, Narin on the right side of the frame", "They stand in each other's arms",
    "Narin isn't in the frame", "Narin's hand on the left of the frame",
]


@pytest.mark.parametrize("reader", READERS)
@pytest.mark.parametrize("text", TEXTS)
def test_both_apostrophes_are_one(reader, text):
    read = READERS[reader]
    # a reader may quote the words it read: the quote keeps its own mark
    assert repr(read(text.replace("'", "’"))).replace("’", "'").replace('"', "'") == repr(read(text)).replace('"', "'")


def test_the_straight_one_is_read_as_before():
    assert rc3_handoff_carry.places_outside("outside Narin's front door")
    assert not rc3_handoff_carry.places_outside("inside Narin's flat, in the hall")
    assert rc3_state_v2._plain("The host's shoulder bag.") == "shoulder bag"
    assert rc3_state_v2._the("Narin’s front door") == "Narin’s front door"
    assert [hug for hug in (rc3_step45_consistency._EN_HUG_NOT_PERSON.match(t) for t in (" one's knees", " one’s knees")) if hug]
