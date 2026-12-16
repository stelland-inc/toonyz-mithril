"""Pure checks for character source facts (#968): no genai, no credits, no I/O.

Three warn-only helpers, never gates:

- `find_transient_state_terms`: scene states and temporary injuries that must not sit
  in a character's lasting-look description (FR5/FR6).
- `lint_present_variant`: character entities whose present-day variant was named
  `_YOUNG` instead of `_PRESENT` (FR7).
- `check_gender_evidence`: a recorded `genderEvidence` quote is real, and shows the
  gender it claims (FR1/FR2).

Korean has no word boundaries, so short stems (피, 멍) are matched only when the
surrounding Hangul rules out words like 피부 (skin) or 멍청 (stupid).
"""

import re
from typing import Any

# A mark the text calls lasting is not a scene state. These phrases are removed from the
# text before the deny list runs, so "오래된 상처" or "old wound" is not flagged. Bare
# 흉터 / scar / 의수 / 실명 / eyepatch are not deny terms to begin with.
LASTING_MARK_ALLOWLIST: tuple[str, ...] = (
    "흉터",
    "scar",
    "의수",
    "prosthetic",
    "실명",
    "eyepatch",
    "오래된 상처",
    "old wound",
)

_HANGUL = "가-힣"
_PARTICLES = "가|를|이|에|와|도|는|은|을|의"

# (label, compiled pattern). The label is what callers see and count.
_TRANSIENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # 피 = blood. Not 피부 / 피곤 / 피로 (fatigue is its own term below) / 피어.
    ("피", re.compile(rf"(?<![{_HANGUL}])피(?:투성이|범벅)?(?:{_PARTICLES})?(?![{_HANGUL}])")),
    ("땀", re.compile(r"땀")),
    ("눈물", re.compile(r"눈물")),
    ("멍", re.compile(rf"(?<![{_HANGUL}])멍(?:이|을|도|은|는|자국)?(?![{_HANGUL}])")),
    ("상처", re.compile(r"상처")),
    ("흙투성이", re.compile(r"흙투성이")),
    # 찢어진 눈 / 찢어진 눈매 is an eye shape, not torn clothing.
    ("찢어진", re.compile(r"찢어진(?!\s*눈)")),
    ("깁스", re.compile(r"깁스")),
    ("입원", re.compile(r"입원")),
    ("초췌", re.compile(r"초췌")),
    ("술에 취", re.compile(r"술에\s*취")),
    ("피로", re.compile(r"피로|피곤")),
    ("sweat", re.compile(r"\bsweat(?:ing|y)?\b", re.IGNORECASE)),
    ("blood", re.compile(r"\bblood(?:y|stained)?\b", re.IGNORECASE)),
    ("bleeding", re.compile(r"\bbleeding\b", re.IGNORECASE)),
    ("wound", re.compile(r"\bwound(?:s|ed)?\b", re.IGNORECASE)),
    ("bruise", re.compile(r"\bbruis(?:e|es|ed)\b", re.IGNORECASE)),
    ("tears", re.compile(r"\b(?:tears|teary|tear-stained)\b", re.IGNORECASE)),
    ("torn", re.compile(r"\btorn\b", re.IGNORECASE)),
)

_ALLOWLIST_PATTERN = re.compile(
    "|".join(re.escape(p) for p in sorted(LASTING_MARK_ALLOWLIST, key=len, reverse=True)),
    re.IGNORECASE,
)


def find_transient_state_terms(text: str | None) -> list[str]:
    """Labels of transient-state terms in `text`, each once, in deny-list order.

    Lasting marks (흉터, scar, 의수 ...) are masked first and never reported.
    """
    if not text:
        return []
    masked = _ALLOWLIST_PATTERN.sub(" ", str(text))
    return [label for label, pattern in _TRANSIENT_PATTERNS if pattern.search(masked)]


def _is_character(entity: Any) -> bool:
    return isinstance(entity, dict) and str(entity.get("type") or "").upper() in ("", "CHARACTER")


def _variant_ids(entity: dict) -> list[str]:
    return [
        str(v["id"])
        for v in (entity.get("variants") or [])
        if isinstance(v, dict) and v.get("id")
    ]


def _has_suffix(variant_id: str, suffix: str) -> bool:
    return any(part == suffix for part in variant_id.upper().split("_"))


def lint_present_variant(entities: list[dict] | None) -> list[str]:
    """Names of character entities with a `_YOUNG` variant and no `_PRESENT*` variant.

    Under the #968 rule a present-day character is `C_NAME_PRESENT` at any age, so a
    `_YOUNG` with no `_PRESENT` beside it is the old naming. Warn-only: a real
    flashback-only character can trip it, and the audit reports the count, not a verdict.
    """
    flagged: list[str] = []
    for entity in entities or []:
        if not _is_character(entity):
            continue
        ids = _variant_ids(entity)
        has_young = any(_has_suffix(i, "YOUNG") for i in ids)
        has_present = any(_has_suffix(i, "PRESENT") for i in ids)
        if has_young and not has_present:
            flagged.append(str(entity.get("name") or ""))
    return flagged


# 그녀석 ("that guy") is 그 + 녀석, not the pronoun 그녀.
_SHE = re.compile(r"그녀(?!석)")
_FEMALE_CUE = re.compile(
    rf"그녀(?!석)|아가씨|공주|황후|영애|(?<![{_HANGUL}])(?:언니|누나)(?:님|은|이|가|을|를|의|에게|도)?(?![{_HANGUL}])"
)
# 그 counts only as a personal pronoun (그는/그가/...), never 그 + noun ("그 사람").
_MALE_CUE = re.compile(
    rf"왕자|공자|도련님"
    rf"|(?<![{_HANGUL}])(?:오빠|형)(?:님|은|이|가|을|를|의|에게|도)?(?![{_HANGUL}])"
    rf"|(?<![{_HANGUL}])그(?:는|가|의|를|에게|도|만|와|로)(?![{_HANGUL}])"
)

# #1122 D7: the cues the English glossary prompts name. Read only for a project that writes in English. "Miss" and the
# short titles keep their capital: "I miss you" is not a title.
_SHE_EN = re.compile(r"\b(?:she|her|hers|herself)\b", re.IGNORECASE)
_FEMALE_CUE_EN = re.compile(r"\b(?i:she|her|hers|herself|lady|princess|queen)\b|\b(?:Ms|Mrs|Miss)\b")
_MALE_CUE_EN = re.compile(r"\b(?i:he|him|his|himself|lord|prince|king)\b|\bMr\b")

MAX_EVIDENCE_CHARS = 40


def _squash(value: str) -> str:
    return "".join(value.split())


def has_gender_cue(evidence: str | None, gender: str | None, *, english: bool = False) -> bool:
    """True when `evidence` itself holds an FR2 cue for `gender`, without looking at the source.

    A first-person pronoun (나는) or a neutral job title (김 검사님, 박사) is not a cue. 그녀
    outranks 그: a quote holding 그녀 is never male evidence, and a quote mixing kinship terms
    of both genders is female evidence only when it holds 그녀.

    ``english`` (#1122) also reads the English cues, with "she" outranking "he" the same way.
    """
    if gender not in ("female", "male"):
        return False
    quote = (evidence or "").strip()
    if not quote:
        return False
    female = bool(_FEMALE_CUE.search(quote))
    male = bool(_MALE_CUE.search(quote))
    she = bool(_SHE.search(quote))
    if english:
        female = female or bool(_FEMALE_CUE_EN.search(quote))
        male = male or bool(_MALE_CUE_EN.search(quote))
        she = she or bool(_SHE_EN.search(quote))
    if gender == "female":
        return female and (not male or she)
    return male and not female


def check_gender_evidence(evidence: str | None, gender: str | None, source_text: str | None) -> bool:
    """True when `evidence` is a verbatim source quote that shows `gender`.

    Fails on: unknown/empty gender, empty or over-long evidence, a quote that is not in
    the source (whitespace ignored), or a quote with no FR2 cue for the gender. 그녀
    outranks 그, so a quote holding 그녀 is never male evidence; a quote mixing kinship
    terms of both genders is female evidence only when it holds 그녀.
    """
    if gender not in ("female", "male"):
        return False
    quote = (evidence or "").strip()
    if not quote or len(quote) > MAX_EVIDENCE_CHARS:
        return False
    if _squash(quote) not in _squash(source_text or ""):
        return False
    return has_gender_cue(quote, gender)
