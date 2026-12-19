"""Names that only say what somebody or some place is, in English: the twin of ``character_registry``'s Korean lists.

"Mother", "The Doctor" and "the kitchen" name a position or a kind of place, not one person or place: two episodes' mothers
are not the same mother, so these are never joined across a series and never matched to a record by name alone. A name with
an owner or a name in front ("Elena's mother", "Dr. Cross", "Harlan Hospital") is not bare and is read as before. A name
with any Korean in it is never read here. Pure.
"""

from __future__ import annotations

import re
import unicodedata

ROLES = frozenset({
    "mother", "mom", "mum", "mommy", "mama", "father", "dad", "daddy", "papa", "grandmother", "grandma", "granny",
    "grandfather", "grandpa", "teacher", "professor", "boss", "ceo", "president", "director", "manager", "team leader",
    "employee", "clerk", "shop clerk", "store clerk", "cashier", "driver", "taxi driver", "bus driver", "knight", "doctor",
    "nurse", "police", "police officer", "policeman", "policewoman", "officer", "cop", "detective", "student", "child", "kid",
    "baby", "boy", "little boy", "girl", "little girl", "man", "woman", "lady", "old man", "old woman", "old lady", "young man",
    "young woman", "customer", "guest", "passerby", "passer-by", "stranger", "friend", "sister", "older sister", "big sister",
    "younger sister", "little sister", "brother", "older brother", "big brother", "younger brother", "little brother",
    "waiter", "waitress", "guard", "security guard", "soldier", "maid", "butler", "receptionist", "neighbor", "neighbour",
})

PLACES = frozenset({
    # home
    "home", "house", "room", "living room", "kitchen", "bedroom", "master bedroom", "bathroom", "restroom", "toilet",
    "front door", "entrance", "yard", "courtyard", "rooftop", "roof", "veranda", "balcony", "apartment", "flat", "studio",
    "studio apartment", "studio flat", "rooftop room",
    # food and shops
    "cafe", "café", "coffee shop", "restaurant", "diner", "bar", "pub", "convenience store", "supermarket", "market", "shop",
    "store", "bakery",
    # work, school, care
    "company", "office", "meeting room", "conference room", "school", "classroom", "lecture hall", "library", "hospital",
    "hospital room", "ward", "emergency room", "police station", "gym",
    # buildings and inside
    "hallway", "corridor", "stairs", "staircase", "stairwell", "elevator", "lift", "lobby", "parking lot", "car park", "hotel",
    "hotel room", "church", "cathedral",
    # outside and transit
    "street", "road", "path", "alley", "alleyway", "park", "square", "plaza", "beach", "sea", "river", "mountain", "forest",
    "woods", "airport", "station", "train station", "bus stop", "bus", "taxi", "car", "inside the car", "subway",
    "subway station",
})


def _bare(name: str | None) -> str:
    words = " ".join(unicodedata.normalize("NFC", name or "").split()).casefold()
    return re.sub(r"^(?:the|a|an)\s+", "", words)


def is_role(name: str | None) -> bool:
    return _bare(name) in ROLES


def is_place(name: str | None) -> bool:
    return _bare(name) in PLACES
