"""English words the story readers share: an English project, or an English novel, read as carefully as a Korean one.

The RC3 readers were written for Korean. Two kinds of English reach them:
- a Korean novel in an English project: English sentences with names (and quoted lines) as the novel writes them
  ("나린 opens her eyes");
- an English novel: everything in English, where an apostrophe is a letter of the word ("didn't") as often as a
  quotation mark, a first name stands alone ("Elena" for "Elena Cross"), and "not" comes before its verb.

Pure: no I/O. Nothing here reads a text whose letters are mostly Korean (``is_english``), so a Korean text is read
exactly as before.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

_LATIN = re.compile(r"[A-Za-z]")
_HANGUL = re.compile(r"[가-힣]")
_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*|[가-힣]+|\d+")

# An apostrophe inside a word ("didn't", "Elena’s") or after a plural ("the boys' room"), never an opening quote.
APOSTROPHE = re.compile(r"(?<=[A-Za-z])['’](?=[A-Za-z])")

ARTICLES = frozenset({"the", "a", "an"})
# Words that join a name but never stand for it ("The House of Glass", "Anna and the King").
FUNCTION_WORDS = ARTICLES | {"of", "and", "in", "on", "at", "by", "to", "for", "from", "with", "or", "no", "de", "la", "le",
                             "von", "van", "der", "du", "da"}
# A title before a name: it does not name the person by itself.
HONORIFICS = frozenset({"mr", "mrs", "ms", "miss", "mister", "madam", "madame", "sir", "dr", "prof", "st", "jr", "sr"})
TITLES = HONORIFICS | frozenset({
    "lady", "lord", "king", "queen", "prince", "princess", "duke", "duchess", "count", "countess", "baron", "baroness",
    "captain", "doctor", "professor", "officer", "detective", "inspector", "sergeant", "general", "colonel", "major",
    "lieutenant", "father", "mother", "brother", "sister", "uncle", "aunt", "auntie", "grandfather", "grandmother",
    "master", "teacher", "nurse", "manager", "director", "president", "chairman", "chief", "agent", "saint",
})
# A first word that only describes somebody ("Old Woman", "Night Watchman").
DESCRIBING = ARTICLES | frozenset({
    "old", "young", "little", "big", "tall", "small", "short", "fat", "thin", "elder", "older", "younger", "masked",
    "hooded", "strange", "mysterious", "unknown", "nameless", "first", "second", "third", "head", "night", "day", "student",
    "store", "shop", "police", "security", "office", "school", "taxi", "bus", "train", "station", "hotel", "red", "blue",
    "black", "white", "green", "golden", "silver", "dark", "male", "female", "another", "other",
})
# A last word that says what somebody is, not what they are called ("Convenience Store Clerk", "Narin's Mother").
ROLES = frozenset({
    "man", "woman", "boy", "girl", "lady", "guy", "child", "kid", "baby", "person", "stranger", "figure", "people", "men",
    "women", "boys", "girls", "children", "clerk", "guard", "guards", "watchman", "worker", "staff", "officer", "driver",
    "teacher", "student", "students", "nurse", "doctor", "soldier", "soldiers", "knight", "knights", "neighbor",
    "neighbour", "friend", "owner", "manager", "boss", "landlord", "landlady", "maid", "butler", "cook", "chef", "waiter",
    "waitress", "receptionist", "assistant", "secretary", "reporter", "announcer", "customer", "passenger", "villager",
    "villagers", "ghost", "monster", "mother", "mom", "mum", "father", "dad", "brother", "sister", "son", "daughter",
    "grandmother", "grandma", "grandfather", "grandpa", "husband", "wife", "uncle", "aunt", "cousin", "twin",
})

# Common words, left out when two sentences are compared by the words that carry their meaning.
STOP = frozenset(
    "the a an and or but if then than so as at by for from in into of off on onto out over to up down with without is am are "
    "was were be been being do does did done have has had having will would shall should can could may might must not no "
    "it its this that these those there here i me my mine we us our ours you your yours he him his she her hers they them "
    "their theirs who whom whose which what when where why how all any some such just very too also only oh ah well".split())

# "No" said of something. All but a few stand right before what they negate.
NEGATION = re.compile(
    r"\b(?:not|never|no|none|nobody|nothing|nowhere|neither|nor|cannot|without|hardly|barely|scarcely)\b|n['’]t\b", re.I)
# A "no" said on its own before the line goes on ("No, that was me." / "Nope! I'm fine.").
INTERJECTION = re.compile(r"(?:^|(?<=[.!?…~,]))[\s“\"'‘]*(?:no|nope|nah)\s*(?:[,.!?…~]+|$)", re.I)

# "Mr. Cross" is one sentence.
NOT_AN_END = "".join(f"(?<!{a}\\.)" for a in ("Mr", "Mrs", "Ms", "Dr", "St", "Jr", "Sr", "Prof", "Capt", "Lt", "Sgt", "Gen",
                                              "Col", "No"))


def is_english(text: str | None) -> bool:
    """Whether the text is written in English: more of its words are Latin than Korean."""
    words = _WORD.findall(text or "")
    latin = sum(1 for w in words if _LATIN.match(w))
    return latin > sum(1 for w in words if _HANGUL.match(w))


def words(text: str | None) -> list[str]:
    """The text's words in lower case, "n't" kept as its own word so "can" and "can't" share one."""
    out: list[str] = []
    for word in _WORD.findall(text or ""):
        w = word.lower().replace("’", "'")
        if w.endswith("n't") and len(w) > 3:
            out += [{"ca": "can", "wo": "will", "sha": "shall"}.get(w[:-3], w[:-3]), "not"]
        elif w == "cannot":
            out += ["can", "not"]
        else:
            out.append(w)
    return out


def _stem(word: str) -> str:
    word = word.removesuffix("'s")
    for end in ("ing", "ied", "ies", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3:
            word = word[:-len(end)] + ("y" if end in ("ied", "ies") else "")
            break
    return word[:-1] if len(word) > 3 and (word.endswith("e") or word[-1] == word[-2]) else word


def content(text: str | None) -> list[str]:
    """The words that carry the meaning, without their endings; every word when a line has only common ones."""
    every = words(text)
    kept = [w for w in every if w not in STOP and not w.endswith(("'ll", "'re", "'ve", "'d", "'m"))]
    return [_stem(w) for w in (kept or every)]


def closeness(a: str | None, b: str | None) -> float:
    """How alike two English sentences are, word by word: two unrelated ones share hardly a word in order, while their
    letters always look a third alike."""
    x, y = words(a), words(b)
    return SequenceMatcher(None, x, y, autojunk=False).ratio() if x and y else 0.0


def says_no(text: str | None) -> bool:
    return bool(NEGATION.search(INTERJECTION.sub(" ", text or "")))


def in_order(part: list[str], whole: list[str]) -> bool:
    rest = iter(whole)
    return all(w in rest for w in part)


def describes(name: str) -> bool:
    """The name says what somebody is ("Old Woman", "Narin's Mother", "Store Clerk"), so a story writes it small."""
    parts = (name or "").split()
    return len(parts) > 1 and (
        any(re.search(r"['’]s?$", p) for p in parts[:-1]) or any(p.lower() in DESCRIBING for p in parts[:-1])
        or parts[-1].lower() in ROLES)


def first_name(name: str) -> str | None:
    """The word of a several-word name a story uses alone ("Elena" for "Elena Cross"); None for "Captain Harlan",
    "Old Woman" or "Narin's Mother"."""
    parts = (name or "").split()
    if len(parts) < 2 or describes(name) or parts[0].lower().strip(".") in TITLES | FUNCTION_WORDS:
        return None
    return parts[0] if all(re.fullmatch(r"[A-Z][A-Za-z.'’\-]+", p) or p.lower() in FUNCTION_WORDS for p in parts) else None


# --- where in the picture ------------------------------------------------------------------------------------------------

_PICTURE = r"(?:frame|screen|picture|shot|image|composition)"
_GROUND = r"(?:foreground|middle[ -]ground|mid-?ground|background)"
# "on the left of the frame", "in the right middle ground", "in the foreground on the right", "frame left". Not a side of
# something in the picture ("on the left wall", "in her right hand", "in the middle of the meadow", "to the right").
SIDE = re.compile(
    rf"\b(?:(?:on|at|in)\s+(?:the\s+)?(?:far\s+|extreme\s+|lower\s+|upper\s+)?(?:(?P<d1>{_GROUND})[\s,]+(?:on\s+the\s+|to\s+the\s+)?)?"
    rf"(?P<a>left|right|cent(?:er|re)|middle(?!\s+ground))(?:\s+(?P<d2>{_GROUND}))?(?:-hand)?(?:\s+(?:side|half|third|part|edge(?=\s*(?:[.,;]|$|of\s+the\s+{_PICTURE}))))?(?:\s+of\s+the\s+{_PICTURE})?"
    rf"|{_PICTURE}[- ](?P<b>left|right|cent(?:er|re))|(?:fill|tak|occup|hold|dominat)(?:s|es|e|ies|y|ing|ying)?\s+(?:up\s+)?(?:the\s+)?(?:whole\s+)?(?P<c>left|right|cent(?:er|re))(?:-hand)?"
    rf"(?:\s+(?:side|half|third|part))?(?:\s+of\s+the\s+{_PICTURE})?"
    rf"|to\s+the\s+(?P<e>left|right)\s+of\s+the\s+{_PICTURE}"
    rf"|the\s+(?P<f>left|right|cent(?:er|re))(?:-hand)?(?:\s+(?:side|half|third|part))?(?:\s+of\s+the\s+{_PICTURE})?\s+is\s+(?:filled|taken\s+up|occupied)\s+by)\b"
    r"(?!\s+(?:of|side|half|third|part|wall|edge|corner|shoulder|hand|arm|foot|feet|leg|eye|cheek|ear|knee|palm|fist|fingers?|thumb|thigh|hip|door|window|"
    r"bank|lane|pocket|sleeve|profile)\b)", re.I)
_LEADS = re.compile(r"(?:^|[,;:—–-]|\b(?:and|while|but|with|then|where|so|as))\s*(?:(?:just|still|far|behind|beyond|also|further|farther|back|only)\s+)*$", re.I)
_FIGURE_WORDS = (r"(?:faces?|profiles?|figures?|silhouettes?|outlines?|shoulders?|back|head|body|upper\s+body|front|side|chest|eyes|hair|three-quarter\s+(?:face|side|view)|"
                 r"expression|portrait)")
# Between a side that opens a phrase and whom it places: "In the left foreground are the shoulder and the back of the head of ..."
_TO_NEXT = re.compile(
    rf"^[\s,]*(?:(?:inside|outside|beyond|behind|before|in|on|at|by|near|under|against|beside|through|across|within)\b(?:(?!\b(?:is|are|stands?|and|with)\b)[^.;])*?[\s,])?"
    rf"(?:(?:is|are|we\s+see|sits?|stands?|lies|waits?|kneels?|appears?)\s+)?(?:(?:the|a|an|only|both|present-day|young|little|old|older|grown-up|adult|[\w-]+ly)\s+)*"
    rf"(?:{_FIGURE_WORDS}\b(?:\s+and\s+the\s+{_FIGURE_WORDS})?(?:\s+of\s+the\s+head)?\s+of\s+(?:the\s+|present-day\s+|young\s+)*)?$", re.I)
# The same for a thing: what merely stands near somebody ("on the right, before the tree, the boy") is not placed.
_THING_NEXT = re.compile(r"^[\s,]*(?:(?:is|are|stands?|we\s+see)\s+)?(?:(?:the|a|an|[\w-]+)\s+){0,4}$", re.I)
_A_PLACE = re.compile(r"\b(?:inside|outside|beyond|behind|before|in|on|at|by|near|under|against|beside|through|across|with|from|of)\b", re.I)
# Between somebody and the side that follows them: "Baek Eunho, who stands right in front of the door on the right".
_FROM_LAST = re.compile(
    r"^(?:['’]s\s+(?:[\w'’-]+\s+){0,8}?)?[\s,]*(?:(?:who|whose\s+[\w-]+)\s+)?(?:(?:is|are|still|now|just|already|alone|only)\s+)*"
    r"(?:(?:seen|shown|visible|placed|positioned|frozen|alone|stands?|standing|stood|sits?|sitting|seated|lies|lying|waits?|waiting|stays?|remains?|kneels?|kneeling|"
    r"leans?|leaning|crouch(?:es|ing)|appears?|facing|turned|inside|outside|by|beside|near|behind|before|in|at|against|under|right|across|beyond)\b(?:(?!\band\b)[^.;,])*)?$", re.I)


def sides(text: str) -> list[dict[str, object]]:
    """Each side of the picture an English sentence names: ``{start, end, side, depth, leads}``. ``leads``: the side opens
    its phrase, so it places whom comes next ("on the right the boy ..."); else whom stands before it ("the boy on the
    right")."""
    out: list[dict[str, object]] = []
    for m in SIDE.finditer(text):
        ground = (m.group("d1") or m.group("d2") or "").lower()
        before = text[:m.start()]
        if not ground and re.search(r"\bbehind\s*$", before, re.I):
            ground = "back"
        word = (m.group("a") or m.group("b") or m.group("c") or m.group("e") or m.group("f")).lower()
        out.append({"start": m.start(), "end": m.end(), "side": word if word in ("left", "right") else "center",
                    "depth": "fore" if ground.startswith("fore") else "back" if ground.startswith("back") else "mid" if ground else "",
                    "leads": bool(m.group("f")) or (not m.group("c") and bool(_LEADS.search(before)))})
    return out


def on_a_side(text: str, named: list[tuple[int, int, str]], things: bool = False) -> list[tuple[str, str, str]]:
    """``[(key, side, depth)]`` of the people (or things) ``named`` in an English sentence, in the order of its sides."""
    out: list[tuple[str, str, str]] = []
    found = sides(text)
    for i, side in enumerate(found):
        start, end = int(side["start"]), int(side["end"])  # type: ignore[call-overload]
        until = int(found[i + 1]["start"]) if i + 1 < len(found) else len(text)  # type: ignore[call-overload]
        since = int(found[i - 1]["end"]) if i else 0  # type: ignore[call-overload]
        after = next((x for x in named if end <= x[0] < until), None)
        before = next((x for x in reversed(named) if since <= x[0] and x[1] <= start), None)
        if side["leads"]:
            gap = text[end:after[0]] if after else ""
            fits = _THING_NEXT.match(gap) and not _A_PLACE.search(gap) if things else _TO_NEXT.match(gap)
            who = after if after and fits else None
            if not who and before and re.fullmatch(r",\s*(?:(?:still|just|now|alone|sitting|standing|seated)\s+)?", text[before[1]:start]):
                who = before  # "Elena, on the right side of the frame, turns ..."
        else:
            who = before if before and _FROM_LAST.match(text[before[1]:start]) else None
        if who:
            out.append((who[2], str(side["side"]), str(side["depth"])))
    return out
