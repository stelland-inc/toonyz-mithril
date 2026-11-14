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
    """What the PD can pick from: every quoted line, and 01's events as moments (by their sources)."""
    lines = [{"lineId": f"L{index + 1:03d}", **span} for index, span in enumerate(quoted_spans(paragraphs))]
    moments = []
    for event in (story_pack or {}).get("events") or []:
        refs = [r for r in event.get("source_refs") or [] if isinstance(r, str)]
        if not refs:
            continue
        description = " → ".join(x for x in (event.get("cause"), event.get("result")) if x)
        moments.append({"momentId": f"M-{refs[0]}-{len(moments) + 1}", "sourceRefs": refs,
                        "description": description[:300]})
    return {"lines": lines, "moments": moments}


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
        refs = [r for r in moment.get("sourceRefs") or [] if known(r)]
        if refs:
            moments.append({
                "momentId": str(moment.get("momentId") or f"M{len(moments) + 1:03d}")[:40],
                "sourceRefs": refs[:20],
                "description": str(moment.get("description") or "")[:300],
            })
    policy = raw.get("dialoguePolicy") if raw.get("dialoguePolicy") in POLICIES else "light_edit"
    contract = {"lockedLines": lines, "requiredMoments": moments, "dialoguePolicy": policy}
    contract["digest"] = hashlib.sha256(json.dumps(contract, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return contract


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
