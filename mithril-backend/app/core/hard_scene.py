"""Hard-scene tagging core (#971): text identity, quote validation and the level rule.

An LLM tags a clip's final video prompt with generation-risk codes and an exact quote for
each. This module is everything around that call that must not depend on the model:

- `normalize` / `text_hash` key an assessment to the exact text the video model receives.
- `effective_da_text` ports the TS assembler (`assembleSeedanceVariantPrompt`) so the backend
  hashes the same text the browser submits. A shared fixture holds the two together.
- `evidence_segments` and `validate` accept a tag only when its quote sits in the action text.
- `grade` applies the PM doc's level rule (policy v0.1) to validated codes.

Pure functions only: no genai, no Firestore, no clock. Warn-only: nothing here changes a prompt.
"""

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field

from app.core.direction_beats import ALWAYS_AVOID, format_seconds

VARIANTS: tuple[str, ...] = ("A", "B", "C", "D")

# Doc §2. D is never a tag: it is derived from a location path, which a clip does not have.
TAG_CODES: frozenset[str] = frozenset({"A2", "A1", "B", "C", "E", "F"})
LEVEL2_CODES: frozenset[str] = frozenset({"A2", "B", "C", "D"})
LEVEL1_CODES: frozenset[str] = frozenset({"A1", "E", "F"})

POLICY_M1 = "0.1-m1"  # D reported as "not checked"; the other codes are graded
POLICY_STRICT = "0.1"  # the doc as written: no location path withholds the level

MIN_QUOTE_CHARS = 8
MAX_QUOTE_CHARS = 200
MAX_REVIEW_REASONS = 3
MAX_REVIEW_REASON_CHARS = 200
MAX_TEXTS_PER_CLIP = 4
MAX_DOC_BYTES = 6 * 1024

# Withheld reasons. The UI maps each to a plain-language sentence and a next step.
NO_TEXT = "no_text"
CALL_FAILED = "call_failed"
INVALID_RESPONSE = "invalid_response"
BLOCKED = "blocked"
UNBACKED_EVIDENCE = "unbacked_evidence"
NEEDS_REVIEW = "needs_review"
CODE_CONFLICT = "code_conflict"
NO_LOCATION_PATH = "no_location_path"


# --- text identity -----------------------------------------------------------------------------


def normalize(text: str) -> str:
    """NFC, CRLF/CR to LF, trimmed. The CRLF step is the #713 lockfile lesson."""
    return unicodedata.normalize("NFC", text or "").replace("\r\n", "\n").replace("\r", "\n").strip()


def text_hash(text: str) -> str:
    """SHA-256 hex of the normalized text. Detects change; it is not a security control."""
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


# --- effective prompt (port of assembleSeedancePrompt.ts) ----------------------------------------


def _js(value: object) -> str:
    """A template-literal slot: the TS assembler interpolates a missing field as "undefined".

    Kept on purpose. The hash must match what the browser submits, and the browser submits that.
    """
    return "undefined" if value is None else str(value)


def _trim(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _has_beats(da: dict) -> bool:
    beats = da.get("beats")
    return isinstance(beats, list) and len(beats) > 0


def _beat_prompt(da: dict) -> str:
    setting = _trim(da.get("staticDescription")).rstrip(".,")
    lines = [f"{setting}, one continuous shot." if setting else "One continuous shot."]
    for beat in da["beats"]:
        action = _trim(beat.get("action"))
        if da.get("beatTimestamps"):
            lines.append(f"[{format_seconds(round(float(beat.get('t') or 0), 2))}s] {action}")
        else:
            lines.append(action)
    for label, key in (("Camera", "cameraMove"), ("Light", "lightingNotes"), ("Style", "styleMood")):
        value = _trim(da.get(key))
        if value:
            lines.append(f"{label}: {value}")
    if da.get("archetypeCategory") == "dialogue" and da.get("audioNotes"):
        lines.append(f"Audio: {da['audioNotes']}")
    avoid = da.get("avoid")
    items = avoid if isinstance(avoid, list) and avoid else list(ALWAYS_AVOID)
    lines.append(f"Avoid: {', '.join(items)}")
    return "\n".join(lines)


def effective_da_text(da: dict, variant: str) -> str:
    """The prompt Direction Analysis authors for one variant, as `assembleSeedanceVariantPrompt` builds it.

    This is the text the video model receives for a clip the PD has not edited. Beat clips share
    one prompt across variants; legacy clips have one per variant.
    """
    if variant not in VARIANTS:
        raise ValueError(f"variant must be one of {VARIANTS}, got {variant!r}")
    if _has_beats(da):
        return _beat_prompt(da)
    merged = " ".join(d for d in (da.get(f"dynamicDescription{v}") for v in VARIANTS) if d)
    dynamic = _trim(da.get(f"dynamicDescription{variant}")) or merged
    if da.get("narrativeAction"):
        parts = [
            f"Action: {_js(da.get('narrativeAction'))}",
            f"Camera: {dynamic}",
            f"Setting: {_js(da.get('staticDescription'))}",
            f"Style & Mood: {_js(da.get('styleMood'))}",
        ]
    else:
        parts = [
            f"Style & Mood: {_js(da.get('styleMood'))}",
            f"Dynamic Description: {dynamic}",
            f"Static Description: {_js(da.get('staticDescription'))}",
        ]
    if da.get("archetypeCategory") == "dialogue" and da.get("audioNotes"):
        parts.append(f"Audio: {da['audioNotes']}")
    return " ".join(parts)


def effective_texts(da: dict) -> dict[str, str]:
    """Distinct normalized effective texts for a clip, keyed by hash: 1 for a beat clip, up to 4 legacy."""
    out: dict[str, str] = {}
    for variant in VARIANTS:
        text = normalize(effective_da_text(da, variant))
        if text:
            out.setdefault(text_hash(text), text)
    return out


# --- evidence segments ---------------------------------------------------------------------------

_BEAT_TAIL = re.compile(r"^(Camera|Light|Style|Audio|Avoid): ")
# "<setting>, one continuous shot." (the setting may itself span lines) or the bare header.
_BEAT_HEADER = re.compile(r"(?s)(?:One continuous shot\.|.*?, one continuous shot\.)(?:\n|$)")


def evidence_segments(text: str) -> list[tuple[int, int]]:
    """Character ranges of normalized `text` a quote may come from.

    Beat clip: the setting line and the beat lines. Legacy with `narrativeAction`: `Action:` and
    `Setting:`. Legacy without: `Dynamic Description:` and `Static Description:`. The `Camera:`,
    `Light:`, `Style:`, `Audio:` and `Avoid:` lines hold camera terms and negations the PM doc says
    not to tag. An unrecognised format returns [] so nothing validates.
    """
    header = _BEAT_HEADER.match(text)
    if header:
        end = header.end()
        for line in text[end:].split("\n"):
            if _BEAT_TAIL.match(line):
                break
            end += len(line) + 1
        return [(0, min(end, len(text)))]
    if text.startswith("Action: "):
        return _legacy_segments(text, [("Action: ", True), (" Camera: ", False), (" Setting: ", True), (" Style & Mood: ", False)])
    if text.startswith("Style & Mood: "):
        return _legacy_segments(
            text, [("Style & Mood: ", False), (" Dynamic Description: ", True), (" Static Description: ", True), (" Audio: ", False)]
        )
    return []


def _legacy_segments(text: str, markers: list[tuple[str, bool]]) -> list[tuple[int, int]]:
    """Walk the `Label: value` markers in order; keep the values of the labels flagged as evidence."""
    positions: list[tuple[int, int, bool]] = []
    cursor = 0
    for marker, keep in markers:
        at = text.find(marker, cursor)
        if at < 0:
            if marker.strip() == "Audio:":
                continue
            return []
        positions.append((at, at + len(marker), keep))
        cursor = at + len(marker)
    # An Audio marker after the last labelled value ends that value.
    ends = [p[0] for p in positions[1:]] + [len(text)]
    return [(start, end) for (_, start, keep), end in zip(positions, ends) if keep and end > start]


# --- validation ----------------------------------------------------------------------------------


@dataclass
class Evidence:
    code: str
    quote: str


@dataclass
class Validated:
    ok: bool
    codes: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    reason: str | None = None  # withheld reason when not ok


def _withheld(reason: str, review_reasons: list[str] | None = None) -> Validated:
    return Validated(ok=False, reason=reason, review_reasons=review_reasons or [])


def _clean_reasons(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    items = [r.strip()[:MAX_REVIEW_REASON_CHARS] for r in raw if isinstance(r, str) and r.strip()]
    return items[:MAX_REVIEW_REASONS]


def validate(item: object, text: str) -> Validated:
    """Check one model response item against the text it tagged (R3).

    Any problem withholds the clip text; a response is never trimmed down to a lower level. Repeated
    codes are counted once (doc §3). Returns codes in a stable order with one evidence quote per code.
    """
    if not isinstance(item, dict):
        return _withheld(INVALID_RESPONSE)
    raw_codes, raw_evidence = item.get("codes"), item.get("evidence")
    if not isinstance(raw_codes, list) or not isinstance(raw_evidence, list):
        return _withheld(INVALID_RESPONSE)
    reasons = _clean_reasons(item.get("review_reasons"))
    needs_review = item.get("needs_review")
    if not isinstance(needs_review, bool):
        return _withheld(INVALID_RESPONSE)
    if needs_review:
        return _withheld(NEEDS_REVIEW, reasons)
    if any(not isinstance(c, str) or c not in TAG_CODES for c in raw_codes):
        return _withheld(INVALID_RESPONSE)
    codes = sorted(set(raw_codes))

    body = normalize(text)
    segments = evidence_segments(body)
    seen: dict[str, Evidence] = {}
    quotes_by_code: dict[str, set[str]] = {}
    for ev in raw_evidence:
        if not isinstance(ev, dict) or not isinstance(ev.get("code"), str) or not isinstance(ev.get("quote"), str):
            return _withheld(INVALID_RESPONSE)
        code, quote = ev["code"], normalize(ev["quote"])
        if code not in codes:
            return _withheld(UNBACKED_EVIDENCE)
        if not MIN_QUOTE_CHARS <= len(quote) <= MAX_QUOTE_CHARS or not _in_segments(body, quote, segments):
            return _withheld(UNBACKED_EVIDENCE)
        quotes_by_code.setdefault(code, set()).add(quote)
        seen.setdefault(code, Evidence(code, quote))
    if any(code not in seen for code in codes):
        return _withheld(UNBACKED_EVIDENCE)
    if quotes_by_code.get("A1", set()) & quotes_by_code.get("A2", set()):
        return _withheld(CODE_CONFLICT)
    return Validated(ok=True, codes=codes, evidence=[seen[c] for c in codes])


def _in_segments(body: str, quote: str, segments: list[tuple[int, int]]) -> bool:
    """True when some occurrence of `quote` lies wholly inside one evidence segment."""
    at = body.find(quote)
    while at >= 0:
        if any(start <= at and at + len(quote) <= end for start, end in segments):
            return True
        at = body.find(quote, at + 1)
    return False


def parse_response(raw: object, keys: list[str]) -> dict[str, object | None]:
    """Map `clip_key` to its item. A key the model skipped, repeated or mangled maps to None.

    Accepts the parsed `{"results": [...]}` object, a bare list, or a JSON string of either.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return dict.fromkeys(keys)
    if isinstance(raw, dict):
        raw = raw.get("results")
    if not isinstance(raw, list):
        return dict.fromkeys(keys)
    by_key: dict[str, list[object]] = {}
    for item in raw:
        if isinstance(item, dict) and isinstance(item.get("clip_key"), str):
            by_key.setdefault(item["clip_key"], []).append(item)
    return {k: (by_key[k][0] if len(by_key.get(k, [])) == 1 else None) for k in keys}


# --- grading -------------------------------------------------------------------------------------


@dataclass
class Grade:
    level: int | None
    codes: list[str]
    d_checked: bool
    reason: str | None = None  # set when level is None


def grade(codes: list[str], policy: str = POLICY_M1, location_path: list[str] | None = None) -> Grade:
    """Doc `grade()` for validated codes (R2, R7).

    `0.1-m1` (a clip has no location path): D is not checked, the other codes are graded.
    `0.1` (the doc as written): without a location path the level is withheld; with one, a change
    in it adds D. Level 2 is any of A2/B/C/D or two different codes among A1/E/F; level 1 is exactly
    one of A1/E/F; level 0 means a sufficient input and no code.
    """
    if policy not in (POLICY_M1, POLICY_STRICT):
        raise ValueError(f"unknown policy {policy!r}")
    if not set(codes) <= TAG_CODES:
        return Grade(None, [], False, INVALID_RESPONSE)
    found = set(codes)
    d_checked = False
    if policy == POLICY_STRICT:
        path = location_path or []
        if not path or any(not isinstance(p, str) or not p.strip() for p in path):
            return Grade(None, [], False, NO_LOCATION_PATH)
        d_checked = True
        if any(a != b for a, b in zip(path, path[1:])):
            found.add("D")
    if found & LEVEL2_CODES or len(found & LEVEL1_CODES) >= 2:
        level = 2
    elif found & LEVEL1_CODES:
        level = 1
    else:
        level = 0
    return Grade(level, sorted(found), d_checked)


# --- stored shape --------------------------------------------------------------------------------


@dataclass
class TextAssessment:
    status: str  # "assessed" | "withheld"
    level: int | None = None
    codes: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    withheld_reason: str | None = None
    review_reasons: list[str] = field(default_factory=list)

    @classmethod
    def withheld(cls, reason: str, review_reasons: list[str] | None = None) -> "TextAssessment":
        return cls(status="withheld", withheld_reason=reason, review_reasons=review_reasons or [])

    @classmethod
    def from_result(cls, validated: Validated, graded: Grade) -> "TextAssessment":
        if not validated.ok:
            return cls.withheld(validated.reason or INVALID_RESPONSE, validated.review_reasons)
        if graded.level is None:
            return cls.withheld(graded.reason or INVALID_RESPONSE)
        return cls(status="assessed", level=graded.level, codes=graded.codes, evidence=validated.evidence)

    def to_doc(self) -> dict:
        doc: dict = {
            "status": self.status,
            "level": self.level,
            "codes": list(self.codes),
            "evidence": [{"code": e.code, "quote": e.quote} for e in self.evidence],
            "reviewReasons": list(self.review_reasons),
        }
        if self.withheld_reason:
            doc["withheldReason"] = self.withheld_reason
        return doc


@dataclass
class HardSceneAssessment:
    policy_version: str
    prompt_version: str
    model: str
    assessed_at: str  # ISO-8601, supplied by the caller so this module stays clock-free
    da_job_id: str
    by_text: dict[str, TextAssessment]

    def to_doc(self) -> dict:
        """The `directionAnalysis.hardScene` value. Raises if it would exceed the N7 size cap."""
        if len(self.by_text) > MAX_TEXTS_PER_CLIP:
            raise ValueError(f"hardScene holds at most {MAX_TEXTS_PER_CLIP} texts, got {len(self.by_text)}")
        doc = {
            "policyVersion": self.policy_version,
            "promptVersion": self.prompt_version,
            "model": self.model,
            "assessedAt": self.assessed_at,
            "daJobId": self.da_job_id,
            # D needs a location path a clip does not have; strict `0.1` is the only policy that checks it.
            "dChecked": self.policy_version == POLICY_STRICT,
            "byText": {h: a.to_doc() for h, a in self.by_text.items()},
        }
        size = len(json.dumps(doc, ensure_ascii=False).encode("utf-8"))
        if size > MAX_DOC_BYTES:
            raise ValueError(f"hardScene is {size} bytes, over the {MAX_DOC_BYTES} cap")
        return doc


_CLIP_FLAG_CODES: tuple[str, ...] = ("A1", "A2", "B", "C", "D", "E", "F")


def parse_clip_difficulty_flags(raw: object) -> dict | None:
    """Stage 4 `difficulty_flags` -> `{"level", "codes"}`, or None when absent or unusable.

    The model tags a clip at adaptation time (no quote, no text hash), so this is a hint,
    not a #971 assessment. The level is recomputed from the codes with the doc's rule
    (any level-2 code, or two level-1 codes, is level 2), never taken from the model.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("codes"), list):
        return None
    found = {str(c).strip().upper() for c in raw["codes"]}
    codes = [c for c in _CLIP_FLAG_CODES if c in found]
    if not codes:
        return None
    level = 2 if (found & LEVEL2_CODES or len(found & LEVEL1_CODES) >= 2) else 1
    return {"level": level, "codes": codes}
