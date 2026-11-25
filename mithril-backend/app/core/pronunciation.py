"""Audio V3 (intent rc3-names-and-languages-drift): the series pronunciation lexicon, pure part.

One document per series (``series/{s}/pronunciation/lexicon``) or project without a series:

``{"terms": [{term, lang, alias, ipa, source}], "version", "provider": {"elevenlabs":
{"dictionaryId", "versionId", "syncedVersion", "rules"}}}``

**Rules for the provider.** One rule per term. An alias wins over IPA: aliases work on every model,
while phoneme rules are ignored by multilingual_v2 and Korean IPA on eleven_v3 is unverified
(audit §9). A Hangul term matches without word boundaries, because Korean attaches particles to
names (수완이, 수완은); a Latin term keeps them.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import speech_language

LANGUAGES = ("ko", "en", "ja", "zh")
MAX_TERMS = 500
MAX_TERM_CHARS = 100
MAX_ALIAS_CHARS = 200
SEED_TYPES = ("CHARACTER", "LOCATION", "ITEM")
_HANGUL = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힣]")


class Refused(Exception):  # noqa: N818 - named like Rc3ReviewRefused
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _key(term: dict[str, Any]) -> tuple[str, str]:
    return (str(term.get("term") or "").strip().lower(), str(term.get("lang") or ""))


def clean_terms(terms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The PD's terms, trimmed and checked; refused when one is malformed or repeated."""
    if len(terms) > MAX_TERMS:
        raise Refused("too_many_terms", f"At most {MAX_TERMS} terms")
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for raw in terms:
        term = str(raw.get("term") or "").strip()
        alias = str(raw.get("alias") or "").strip() or None
        ipa = str(raw.get("ipa") or "").strip() or None
        lang = str(raw.get("lang") or "").strip().lower() or (speech_language.segment_language(term) or "ko")
        if not term or len(term) > MAX_TERM_CHARS:
            raise Refused("bad_term", f"A term must be 1-{MAX_TERM_CHARS} characters")
        if lang not in LANGUAGES:
            raise Refused("bad_language", f"{term}: the language must be one of {', '.join(LANGUAGES)}")
        if any(v and len(v) > MAX_ALIAS_CHARS for v in (alias, ipa)):
            raise Refused("bad_alias", f"{term}: an alias or IPA is at most {MAX_ALIAS_CHARS} characters")
        entry = {"term": term, "lang": lang, "alias": alias, "ipa": ipa, "source": raw.get("source") or "pd"}
        if _key(entry) in seen:
            raise Refused("duplicate_term", f"{term} is listed twice")
        seen.add(_key(entry))
        out.append(entry)
    return out


def seed_terms(glossary: Any, terms: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """(terms, added): the glossary's names that are not terms yet, with no alias. The PD fills in
    the ones that need one; a term without alias or IPA changes nothing."""
    seen = {_key(t) for t in terms}
    out = list(terms)
    added = 0
    for entity in glossary if isinstance(glossary, list) else []:
        if not isinstance(entity, dict) or str(entity.get("type") or "").upper() not in SEED_TYPES:
            continue
        name = str(entity.get("name") or "").strip()
        if not name or len(name) > MAX_TERM_CHARS:
            continue
        entry = {"term": name, "lang": speech_language.segment_language(name) or "ko", "alias": None, "ipa": None,
                 "source": "glossary"}
        if _key(entry) not in seen:
            seen.add(_key(entry))
            out.append(entry)
            added += 1
    return out, added


def rules(terms: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The provider's rules, one per term that has an alias or IPA, longest term first (the
    provider applies the first match)."""
    out = []
    for term in sorted(terms, key=lambda t: -len(t.get("term") or "")):
        text = term.get("term")
        boundaries = not _HANGUL.search(text or "")
        if term.get("alias"):
            out.append({"type": "alias", "string_to_replace": text, "alias": term["alias"],
                        "case_sensitive": True, "word_boundaries": boundaries})
        elif term.get("ipa"):
            out.append({"type": "phoneme", "string_to_replace": text, "phoneme": term["ipa"], "alphabet": "ipa",
                        "case_sensitive": True, "word_boundaries": boundaries})
    return out


def with_terms(lexicon: dict[str, Any] | None, terms: list[dict[str, Any]], *, by: str, at: str) -> dict[str, Any]:
    """The lexicon with new terms: a new version (the provider copy is now behind)."""
    lexicon = lexicon or {}
    return {
        **lexicon,
        "terms": terms,
        "version": int(lexicon.get("version") or 0) + 1,
        "updatedBy": by,
        "updatedAt": at,
    }


def provider_state(lexicon: dict[str, Any] | None) -> dict[str, Any]:
    return ((lexicon or {}).get("provider") or {}).get("elevenlabs") or {}


def with_sync(lexicon: dict[str, Any], *, dictionary_id: str, version_id: str, synced_version: int,
              synced_rules: list[dict[str, Any]], by: str, at: str) -> dict[str, Any]:
    return {
        **lexicon,
        "provider": {
            **(lexicon.get("provider") or {}),
            "elevenlabs": {
                "dictionaryId": dictionary_id,
                "versionId": version_id,
                "syncedVersion": synced_version,
                "rulesCount": len(synced_rules),
                "syncedBy": by,
                "syncedAt": at,
            },
        },
    }


def locators(lexicon: dict[str, Any] | None) -> list[dict[str, str]]:
    """The TTS request's ``pronunciation_dictionary_locators``: the last synced version (what the
    provider holds), or [] before the first sync or when it had no rules."""
    state = provider_state(lexicon)
    if not (state.get("dictionaryId") and state.get("versionId") and state.get("rulesCount")):
        return []
    return [{"pronunciation_dictionary_id": state["dictionaryId"], "version_id": state["versionId"]}]
