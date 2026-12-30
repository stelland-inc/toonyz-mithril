"""Research of the clip text 2026-12-30 (``rc4_clip_sleeve_words_enabled``): a short sleeve worn under a garment that has
sleeves is not named in a clip's text.

Told of "an ivory cardigan over a white short-sleeved t-shirt", the video model drew the short sleeve on top of the cardigan
as the arm went up (clip 3-7: 3 of 3 with the word, 0 of 6 without it). The first picture shows what is worn; the word tells
only of what it does not show. Nothing is said in its place: a sentence about the sleeve kept the arm down.

Only the words sent for the video change (its LOOK and STAGING clothes), never an approved fact, a picture's text or a check.
Left as they are: an outer garment without whole sleeves (vest, apron, cloak), one draped or tied on, one this list does not
know, and every clip whose own words take a garment off, roll a sleeve or change clothes: there the short sleeve is seen.

Pure: no I/O, no settings."""

from __future__ import annotations

import re

_SHORT = r"(?:short|half|cap|elbow|three-quarter)[- ](?:length[- ])?sleeved?|sleeveless|strapless"
_SHORT_KO = r"반팔|반소매|민소매|칠부\s?소매"
_COATS = r"(?:over|trench|rain|pea|lab|frock)?coat|jacket|blazer|cardigan|hoodie|sweatshirt|sweater|jumper|pullover|parka|puffer|windbreaker|robe"
_COATS_KO = (r"가디건|카디건|(?<!마스)코트|외투|재킷|자켓|쟈켓|블레이저|점퍼|잠바|야상|패딩|파카|후드\s?집업|후드티|스웨터|맨투맨|가운|로브|"
             r"두루마기|도포")
_SLEEVED = re.compile(rf"\b(?:{_COATS})s?\b|{_COATS_KO}", re.I)
# an outer garment said so has no whole sleeve over the arm
_NO_SLEEVE = re.compile(
    rf"\b(?:vest|waistcoat|gilet|apron|cape|cloak|shawl|poncho|{_SHORT}|(?:short|half|cap)[- ]sleeves|drap\w+|slung|thrown|"
    r"shoulders?|tied|rolled|pushed|missing)\b|조끼|베스트|앞치마|망토|걸친|걸쳐|두른|묶은|걷|" + _SHORT_KO, re.I)
_PART = r"[^,;.\n]*"
# (outer, inner) in the order they are said
_LAYERS = tuple(re.compile(p, re.I) for p in (
    rf"(?P<outer>{_PART}?)\s+(?:worn\s+)?over\s+(?P<inner>{_PART})",
    rf"(?P<inner>{_PART}?)\s+(?:worn\s+)?(?:under|underneath|beneath)\s+(?P<outer>{_PART})",
    rf"(?P<inner>{_PART}?)\s*위에\s*(?P<outer>{_PART})",
    rf"(?P<outer>{_PART}?)\s*(?:안에|속에)\s*(?P<inner>{_PART})"))
_HUNG = re.compile(r"(?:her|his|their|one|the|an?)\s+(?:\w+\s+)?(?:shoulders?|arms?)\b", re.I)  # "over her shoulders"
_WORD = re.compile(rf"\b(?:(?P<a>an?)\s+)?(?:{_SHORT})\s+(?=(?P<next>\w+))", re.I)
_WITH = re.compile(r"\s+with\s+(?:short|half|cap)\s+sleeves\b", re.I)
_WORD_KO = re.compile(rf"(?:{_SHORT_KO})(?:\s+(?=[가-힣])(?!위|안|속|차림|과\s|와\s)|(?=티|셔츠|블라우스|니트|원피스))")

_WORN = rf"(?:{_COATS}|clothes|top|layer|it|them)\b"
_WORN_KO = rf"(?:{_COATS_KO}|겉옷|윗옷|상의|옷|소매)"
_TAKE = (r"\b(?:tak(?:e|es|ing|en)|took|pull(?:s|ed|ing)?|slip(?:s|ped|ping)?|slid(?:es?|ing)|shrug(?:s|ged|ging)?|strip(?:s|ped)?|"
         r"peel(?:s|ed|ing)?|tears?|tore)\s+")
_FEW = r"(?:[\w']+\s+){0,3}?"
_UNDRESSES = re.compile("|".join((
    rf"{_TAKE}{_FEW}{_WORN}\s+off\b", rf"{_TAKE}off\s+{_FEW}{_WORN}", rf"\bremov(?:es?|ed|ing)\s+{_FEW}{_WORN}",
    r"\boff\s+(?:her|his|their|one|the)\s+shoulders?\b", r"\bundress\w*", r"\bis now wearing\b",
    r"\bsleeves?\s+(?:[\w']+\s+){0,2}up\b", r"\bsleeves?\s+(?:rolled|pushed|shoved|hiked|bunched)\b",
    r"\b(?:roll|push|shov|hik)(?:e?s|ed|ing)?\s+(?:up\s+)?(?:[\w']+\s+){0,2}sleeves?\b",
    rf"{_WORN_KO}[^.。,\n]{{0,12}}?(?:벗(?!어나)|걷어|걷[고은]|흘러내|풀어\s?헤|갈아입)")), re.I)


def undresses(words: str) -> bool:
    """Whether a clip's words take a garment off, roll a sleeve or change clothes. "It" counts as a garment: unsure is yes."""
    return bool(_UNDRESSES.search(words))


def _article(m: re.Match[str]) -> str:
    """What is left of "a short-sleeved " before the next word: its article, fitted to that word."""
    if not m["a"]:
        return ""
    vowel = re.match(r"[aeiou](?!ni|se)", m["next"], re.I)
    return f"{m['a'][0]}{'n' if vowel else ''} "


def _plain(inner: str) -> str:
    return _WORD_KO.sub("", _WITH.sub("", _WORD.sub(_article, inner)))


def outfit(worn: str) -> str:
    """The words of an outfit without the short sleeve of what is worn under a garment with sleeves."""
    for layers in _LAYERS:
        for m in reversed(list(layers.finditer(worn))):
            if _SLEEVED.search(m["outer"]) and not _NO_SLEEVE.search(m["outer"]) and not _HUNG.match(m["inner"]):
                start, end = m.span("inner")
                worn = worn[:start] + _plain(m["inner"]) + worn[end:]
    return worn


def clothes(text: str | None, words: str) -> str | None:
    """A LOOK or STAGING text with that done to everything it says is worn; ``words``: all the clip has been told so far."""
    if not text or undresses(f"{words}\n{text}"):
        return text
    return re.sub(r"(?<=\bwearing ).+", lambda m: outfit(m[0]), text)
