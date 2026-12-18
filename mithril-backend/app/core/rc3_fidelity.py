"""The fidelity contract: what must survive adaptation, anchored on the source (audit P1.1).

STY-01/08/09: `required_events` and `locked_dialogue` were always empty, so every 02 run could drop
different moments and reword any line, and `check_script` still passed. The package's own locks
cannot carry across reruns: they name a `beat_id` and 01's event ids, and the model re-mints both
every run. This contract is anchored on what does not change for the same source text — its line
paragraphs (P0001…):

- **locked lines**: a quoted line of the source that must appear in the script word for word (after
  quote and spacing normalisation), with its speaker when the PD names one;
- **required moments**: source paragraphs that at least one beat must cite;
- **dialogue policy**: ``verbatim_default`` makes a dialogue line with no source quote behind it
  (``invented``) a check error; ``light_edit`` and ``free`` only record it.

Every dialogue beat also gets a verbatim record: ``verbatim``, ``trimmed`` (a part of one quote),
``merged`` (several quotes), ``paraphrased``, ``invented``, or ``unquoted`` (its cited paragraphs
quote nothing, e.g. indirect speech).

Audit F2: a contract is stored per part only, so after the PD applies another story it would still be
read for the new one. A contract is therefore stamped with the story it was made from
(``sourceRevision`` and ``textDigest``, the run's own fields), and ``select_contract`` is the one rule
the script run, the script edit route and the contract route use to decide whether it applies.

Pure logic: no Firestore, no settings.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

POLICIES = ("verbatim_default", "light_edit", "free")

LOCKED_LINE_MISSING = "LOCKED_LINE_MISSING"
LOCKED_LINE_CHANGED = "LOCKED_LINE_CHANGED"
REQUIRED_MOMENT_MISSING = "REQUIRED_MOMENT_MISSING"
DIALOGUE_INVENTED = "DIALOGUE_INVENTED"
CODES = (LOCKED_LINE_MISSING, LOCKED_LINE_CHANGED, REQUIRED_MOMENT_MISSING, DIALOGUE_INVENTED)

_QUOTE = re.compile(r"[“\"「『]([^“”\"「」『』\n]{1,400})[”\"」』]")
_NOISE = re.compile(r"[\s\"'“”‘’「」『』.,!?…·~\-—–:;()\[\]]+")

SAME, CLOSE, PARAPHRASE = 0.97, 0.85, 0.6

MAX_POINT_CHARS = 300  # a must-have point's text
MAX_POINT_PARAGRAPHS = 50  # broad suggestions already reach 19 (#1147 D6)

EMPTY_TEXT, TEXT_TOO_LONG, NO_KNOWN_PARAGRAPH, TOO_MANY_PARAGRAPHS = (
    "empty_text", "text_too_long", "no_known_paragraph", "too_many_paragraphs")


def normalise(text: str | None) -> str:
    """Comparable form: NFC, no spaces, quotes or punctuation, lower case."""
    return _NOISE.sub("", unicodedata.normalize("NFC", text or "")).lower()


def ratio(a: str, b: str) -> float:
    a, b = normalise(a), normalise(b)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def quoted_spans(paragraphs: list[dict[str, str]]) -> list[dict[str, str]]:
    """Every quoted line of the source, in order: ``[{sourceRef, text}]``."""
    out = []
    for paragraph in paragraphs:
        for match in _QUOTE.finditer(paragraph.get("text") or ""):
            text = match.group(1).strip()
            if normalise(text):
                out.append({"sourceRef": paragraph["id"], "text": text})
    return out


def candidates(paragraphs: list[dict[str, str]], story_pack: dict[str, Any] | None) -> dict[str, Any]:
    """What the PD can pick from: every quoted line, 01's events as moments (by their sources), and the paragraphs a
    must-have point can cite (#1147)."""
    lines = [{"lineId": f"L{index + 1:03d}", **span} for index, span in enumerate(quoted_spans(paragraphs))]
    moments = []
    for event in (story_pack or {}).get("events") or []:
        refs = list(dict.fromkeys(r for r in event.get("source_refs") or [] if isinstance(r, str)))
        if not refs:
            continue
        description = " → ".join(x for x in (event.get("cause"), event.get("result")) if x)
        moments.append({"momentId": f"M-{refs[0]}-{len(moments) + 1}", "sourceRefs": refs,
                        "description": description[:300]})
    return {"lines": lines, "moments": moments,
            "paragraphs": [{"id": p["id"], "text": p.get("text") or ""} for p in paragraphs]}


def clean_contract(raw: dict[str, Any], paragraph_ids: set[str] | None = None) -> dict[str, Any]:
    """The stored shape, from what the page sent. Unknown source refs are dropped when ids are known."""
    def known(ref: Any) -> bool:
        return isinstance(ref, str) and (paragraph_ids is None or ref in paragraph_ids)

    lines = []
    for line in raw.get("lockedLines") or []:
        text = str(line.get("text") or "").strip()
        if not normalise(text):
            continue
        lines.append({
            "lineId": str(line.get("lineId") or f"L{len(lines) + 1:03d}")[:20],
            "text": text[:400],
            "speakerName": (str(line.get("speakerName")).strip()[:80] or None) if line.get("speakerName") else None,
            "sourceRef": line.get("sourceRef") if known(line.get("sourceRef")) else None,
        })
    moments = []
    for moment in raw.get("requiredMoments") or []:
        refs = list(dict.fromkeys(r for r in moment.get("sourceRefs") or [] if known(r)))
        if refs:
            moments.append({
                "momentId": str(moment.get("momentId") or f"M{len(moments) + 1:03d}")[:40],
                "sourceRefs": refs[:MAX_POINT_PARAGRAPHS],
                "description": str(moment.get("description") or "").strip()[:MAX_POINT_CHARS],
            })
    policy = raw.get("dialoguePolicy") if raw.get("dialoguePolicy") in POLICIES else "light_edit"
    contract = {"lockedLines": lines, "requiredMoments": moments, "dialoguePolicy": policy}
    contract["digest"] = hashlib.sha256(json.dumps(contract, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return contract


def invalid_points(raw: dict[str, Any], paragraph_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """The must-have points ``clean_contract`` would change or drop, as ``[{index, momentId, reason}]`` (#1147 D6).

    ``reason`` is one of ``empty_text``, ``text_too_long`` (over 300 characters), ``no_known_paragraph`` (none, or none
    that the run has) and ``too_many_paragraphs`` (over 50). The caller refuses the save, so a point never vanishes
    silently. When the run's paragraphs are not known, only the paragraphs' number is judged."""
    found = []
    for index, moment in enumerate(raw.get("requiredMoments") or []):
        refs = [r for r in moment.get("sourceRefs") or [] if isinstance(r, str)]
        known = [r for r in refs if paragraph_ids is None or r in paragraph_ids]
        text = str(moment.get("description") or "").strip()
        if not normalise(text):
            reason = EMPTY_TEXT
        elif len(text) > MAX_POINT_CHARS:
            reason = TEXT_TOO_LONG
        elif not known:
            reason = NO_KNOWN_PARAGRAPH
        elif len(set(known)) > MAX_POINT_PARAGRAPHS:
            reason = TOO_MANY_PARAGRAPHS
        else:
            continue
        found.append({"index": index, "momentId": moment.get("momentId"), "reason": reason})
    return found


_QUOTE_PAIRS = {"“": "”", "\"": "\"", "「": "」", "『": "』"}
_NOISE_CHARS = set(" \t\r\n\"'“”‘’「」『』.,!?…·~-—–:;()[]")


def _norm(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFC", text) if c not in _NOISE_CHARS).lower()


_SOURCE_ID = re.compile(r"(?<![A-Za-z0-9_])[A-Z]_[A-Z0-9_]*[A-Z0-9]")


def writes_ids(text: str | None) -> bool:
    """Whether the source names its characters and places by glossary ID (``C_LEON_PRESENT``)."""
    return bool(_SOURCE_ID.search(text or ""))


def _with_names(text: str, names: dict[str, str]) -> list[str]:
    """The text with each known ID written as its name, in the forms a line can use: the whole name, its first word
    and its last (“엘리사 오베른” is also “엘리사”). An unknown ID stays."""
    if not names or not writes_ids(text):
        return [text]
    forms = (lambda n: n, lambda n: n.split()[0], lambda n: n.split()[-1])
    return list(dict.fromkeys(
        _SOURCE_ID.sub(lambda m: form(names[m[0]]) if (names.get(m[0]) or "").strip() else m[0], text)  # noqa: B023
        for form in forms))


def source_quotes(paragraphs: list[dict[str, str]]) -> str:
    """The source's own quoted lines, normalised and joined. The paragraphs are joined first and the quotes read after,
    because a quote can run over several paragraphs (a line break inside a quote is a cut of the source, not its end).
    A quote ends at its own closing mark, so one inside it (“그 『책』을…”) is part of it."""
    joined = "".join(p.get("text") or "" for p in paragraphs)
    out, start, close = [], 0, None
    for i, ch in enumerate(joined):
        if close is None:
            start, close = i + 1, _QUOTE_PAIRS.get(ch)
        elif ch == close:
            out.append(_norm(joined[start:i]))
            close = None
    return "|".join(out)


def _sentences(text: str) -> list[str]:
    """Cut at sentence ends and ellipses, with the spaces kept. A breath of a few characters is left out."""
    return [s for s in re.split(r"[.!?…。]+", unicodedata.normalize("NFC", text)) if len(_norm(s)) >= 3]


def _stem(word: str) -> str:
    """The start of a word, so another ending or particle is still the same word (“부끄러워” and “부끄러운데”)."""
    return word[:2] if "가" <= word[0] <= "힣" else word[:4]


def _adds_words(sentence: str, quotes: str) -> bool:
    """Whether a sentence says what the source's dialogue does not: two of its words, or half of them, are nowhere in it.
    A line that only shortens, joins or rewords the source's dialogue keeps its words."""
    words = [w for w in map(_norm, sentence.split()) if w]
    new = sum(_stem(w) not in quotes for w in words)
    return new >= 2 or 2 * new >= len(words)


def made_up_lines(
    script: dict[str, Any] | None, paragraphs: list[dict[str, str]], names: dict[str, str] | None = None
) -> list[dict[str, str]]:
    """The spoken lines of a script that say what the source's own quotes do not: ``[{beat_id, text}]`` (#1147 D13, R12).

    A sentence is the source's own when it is inside one quote of the source, whole or cut, also over several paragraphs.
    One that only rewords the source's dialogue is not listed either (``_adds_words``): most adapted lines do, and a
    warning on each would hide the made-up ones. The words are compared, not the meaning, so a line made up from words
    the source's dialogue uses elsewhere is not found. A sentence of a few characters is skipped. Voice-over is not spoken, so it is never
    listed. Unlike ``DIALOGUE_INVENTED``, a beat whose cited paragraphs have no quote is judged too. Advice only.

    ``names`` (ID to name) is for a source that writes IDs: the script says “레온” where it has ``C_LEON_PRESENT``."""
    joined = "".join(p.get("text") or "" for p in paragraphs)
    quotes = [q for text in _with_names(joined, names or {}) for q in source_quotes([{"text": text}]).split("|")]
    every = "|".join(quotes)
    found = []
    for beat in _beats(script):
        if beat.get("kind") != "dialogue" or beat.get("delivery") != "spoken":
            continue
        if any(not any(_norm(s) in q for q in quotes) and _adds_words(s, every) for s in _sentences(beat.get("text") or "")):
            found.append({"beat_id": beat.get("beat_id", ""), "text": beat.get("text", "")})
    return found


def _beats(script: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for scene in (script or {}).get("scenes") or [] for b in scene.get("beats") or []]


def verbatim_record(script: dict[str, Any], paragraphs: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """For every dialogue beat, how its words relate to the quotes of the paragraphs it cites."""
    spans_by_ref: dict[str, list[str]] = {}
    for span in quoted_spans(paragraphs):
        spans_by_ref.setdefault(span["sourceRef"], []).append(span["text"])
    record: dict[str, dict[str, Any]] = {}
    for beat in _beats(script):
        if beat.get("kind") != "dialogue":
            continue
        spans = [s for ref in beat.get("source_refs") or [] for s in spans_by_ref.get(ref, [])]
        text = beat.get("text") or ""
        mine = normalise(text)
        if not spans:
            record[beat["beat_id"]] = {"class": "unquoted", "similarity": None}
            continue
        best = max(spans, key=lambda s: ratio(text, s))
        score = ratio(text, best)
        inside = [s for s in spans if normalise(s) and normalise(s) in mine]
        if score >= SAME:
            kind = "verbatim"
        elif len(inside) >= 2:
            kind = "merged"
        elif mine and mine in normalise(best):
            kind = "trimmed"
        elif score >= PARAPHRASE:
            kind = "paraphrased"
        else:
            kind = "invented"
        record[beat["beat_id"]] = {"class": kind, "similarity": round(score, 3), "source": best[:200]}
    return record


def check(script: dict[str, Any], paragraphs: list[dict[str, str]], contract: dict[str, Any] | None,
          names: dict[str, str] | None = None) -> tuple[list[str], dict[str, list[str]]]:
    """The contract's check codes for a script, and where each one sits (line, moment or beat ids)."""
    if not contract:
        return [], {}
    names = names or {}
    beats = _beats(script)
    dialogue = [b for b in beats if b.get("kind") == "dialogue"]
    refs: dict[str, list[str]] = {}

    for line in contract.get("lockedLines") or []:
        want = normalise(line["text"])
        exact = [b for b in dialogue if want and want in normalise(b.get("text"))]
        if line.get("speakerName"):
            exact = [b for b in exact
                     if line["speakerName"] in {names.get(a, a) for a in b.get("actor_refs") or []}]
        if exact:
            continue
        near = any(ratio(line["text"], b.get("text") or "") >= PARAPHRASE for b in dialogue)
        refs.setdefault(LOCKED_LINE_CHANGED if near else LOCKED_LINE_MISSING, []).append(line["lineId"])

    cited = {ref for b in beats for ref in b.get("source_refs") or []}
    for moment in contract.get("requiredMoments") or []:
        if not cited & set(moment.get("sourceRefs") or []):
            refs.setdefault(REQUIRED_MOMENT_MISSING, []).append(moment["momentId"])

    if contract.get("dialoguePolicy") == "verbatim_default":
        invented = [beat_id for beat_id, r in verbatim_record(script, paragraphs).items() if r["class"] == "invented"]
        if invented:
            refs[DIALOGUE_INVENTED] = invented
    return sorted(refs), refs


def restore_locked_lines(
    script: dict[str, Any], paragraphs: list[dict[str, str]], contract: dict[str, Any] | None,
    names: dict[str, str] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A locked line the model changed goes back into its beat, word for word from the source.

    Sandbox QA 2026-11-15: with three lines locked, the model still trimmed one ("…약속해! 꼭이다? 꼭!"
    dropped) and merged another with the next line. The beat that carries a changed line is the
    dialogue beat citing its paragraph, else the closest paraphrase. Its text becomes the source's
    quoted words for every paragraph it cites, in source order, so a merged beat keeps both lines.

    Not restored:
    - a line no beat comes close to (``LOCKED_LINE_MISSING``): placing it is the PD's edit;
    - a line with a named speaker whose beat has another speaker.

    Returns a copy of the script and ``[{beatId, lineIds, from, to}]``.
    """
    import copy

    if not contract or not contract.get("lockedLines"):
        return script, []
    names = names or {}
    fixed = copy.deepcopy(script)
    dialogue = [b for b in _beats(fixed) if b.get("kind") == "dialogue"]
    order = {p["id"]: i for i, p in enumerate(paragraphs)}
    quotes: dict[str, list[str]] = {}
    for q in quoted_spans(paragraphs):
        quotes.setdefault(q["sourceRef"], []).append(q["text"])
    repairs: dict[str, dict[str, Any]] = {}
    for line in contract["lockedLines"]:
        want = normalise(line["text"])
        if not want or any(want in normalise(b.get("text")) for b in dialogue):
            continue
        # Only a changed line (some beat comes close, as ``check`` judges it); a missing one is the PD's.
        near = [b for b in dialogue if ratio(line["text"], b.get("text") or "") >= PARAPHRASE]
        if not near:
            continue
        beat = next((b for b in near if line.get("sourceRef") in (b.get("source_refs") or [])), None) or max(
            near, key=lambda b: ratio(line["text"], b.get("text") or ""))
        if line.get("speakerName") and line["speakerName"] not in {names.get(a, a) for a in beat.get("actor_refs") or []}:
            continue
        refs = [r for r in beat.get("source_refs") or [] if quotes.get(r)]
        if line.get("sourceRef") and line["sourceRef"] not in refs and quotes.get(line["sourceRef"]):
            refs.append(line["sourceRef"])
        parts = [text for ref in sorted(set(refs), key=lambda r: order.get(r, 10**9)) for text in quotes[ref]]
        new = " ".join(parts) if parts else line["text"]
        if want not in normalise(new) or normalise(new) == normalise(beat.get("text")):
            continue
        entry = repairs.setdefault(beat.get("beat_id"), {"beatId": beat.get("beat_id"), "lineIds": [],
                                                         "from": beat.get("text"), "to": new})
        entry["lineIds"].append(line["lineId"])
        beat["text"] = new
    return fixed, list(repairs.values())


def has_must_have_points(contract: dict[str, Any] | None) -> bool:
    """Whether 02 gets ``must_keep_source_refs`` from this contract, and so needs the rule that explains it (#1147)."""
    return bool((contract or {}).get("requiredMoments"))


def editorial_inputs(contract: dict[str, Any] | None) -> dict[str, Any]:
    """What 02 reads in ``editorial_contract``: the locked lines, and the moments to keep."""
    if not contract:
        return {}
    return {
        "locked_dialogue": [
            {"text": line["text"], "speaker": line.get("speakerName"), "source_ref": line.get("sourceRef")}
            for line in contract.get("lockedLines") or []
        ],
        "must_keep_source_refs": [
            {"source_refs": m["sourceRefs"], "moment": m.get("description") or ""}
            for m in contract.get("requiredMoments") or []
        ],
        "dialogue_policy": contract.get("dialoguePolicy"),
    }


# --- audit F2: which story a contract belongs to -----------------------------------------------------

STORY_CHANGED = "story_changed"  # stamped for another applied story (``sourceRevision`` differs)
PART_CHANGED = "part_changed"  # same story, but the part's text differs (``textDigest`` differs)
UNVERIFIED = "unverified"  # made before stamping: which story it belongs to cannot be known, so it is never used
STORY_UNKNOWN = "story_unknown"  # the run's story could not be read, so nothing can be matched
SKIP_REASONS = (STORY_CHANGED, PART_CHANGED, UNVERIFIED, STORY_UNKNOWN)


def text_digest(text: str) -> str:
    """The digest of a part's text, as the script submit records it (``source.textDigest``)."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def run_story(run: dict[str, Any] | None, text: str) -> dict[str, Any] | None:
    """The story a run was written from: the applied revision stamped on it, and the digest of its own text.

    The digest is computed from the run's stored text (``source.s3Key``), the same bytes every caller reads. None when
    the run could not be read.
    """
    if run is None:
        return None
    return {"sourceRevision": (run.get("source") or {}).get("sourceRevision"), "textDigest": text_digest(text)}


def stamp(story: dict[str, Any] | None) -> dict[str, Any]:
    """The fields a contract is stored with to name its story; nothing when the story is unknown (then the contract
    is treated like one made before stamping, and never used)."""
    if not story or not story.get("textDigest"):
        return {}
    return {"sourceRevision": story.get("sourceRevision"), "textDigest": story["textDigest"]}


def select_contract(
    contract: dict[str, Any] | None, story: dict[str, Any] | None
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """``(contract to use, skip record)`` for a run's story. At most one of the two is set.

    - A stamped contract applies only when both its ``sourceRevision`` and its ``textDigest`` equal the run's.
    - A contract made before stamping never applies (fail closed): its locked lines could be checked against the text,
      but not whether its must-have scenes still mean the same thing. Saving it again stamps it.
    - Otherwise nothing of it is used: not its lines, moments or dialogue policy, and no check runs against it. The
      skip record is ``{skipped, contractVersion, contractDigest}``, written as the run's ``fidelity``.
    """
    if not contract:
        return None, None
    reason: str | None = None
    if story is None:
        reason = STORY_UNKNOWN
    elif "textDigest" not in contract:
        reason = UNVERIFIED
    elif contract.get("sourceRevision") != story.get("sourceRevision"):
        reason = STORY_CHANGED
    elif not contract.get("textDigest") or contract.get("textDigest") != story.get("textDigest"):
        reason = PART_CHANGED
    if reason is None:
        return contract, None
    return None, {"skipped": reason, "contractVersion": contract.get("version"), "contractDigest": contract.get("digest")}


def run_fidelity(
    script: dict[str, Any], paragraphs: list[dict[str, str]], contract: dict[str, Any] | None,
    skipped: dict[str, Any] | None, names: dict[str, str] | None = None,
) -> tuple[list[str], dict[str, list[str]], dict[str, Any] | None]:
    """``(codes, where, record)`` for a script, from ``select_contract``'s result: the check against a contract that
    applies, or the skip record. ``record`` is the run's ``fidelity`` field (None: no contract at all)."""
    if contract is not None:
        codes, where = check(script, paragraphs, contract, names)
        return codes, where, {
            "contractDigest": contract.get("digest"),
            "contractVersion": contract.get("version"),
            "codes": codes,
            "verbatim": verbatim_record(script, paragraphs),
        }
    return [], {}, skipped
