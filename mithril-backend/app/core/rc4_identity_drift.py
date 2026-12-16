"""CC-10 (character consistency audit 2026-12-11, G-20): the shadow identity drift metric. Pure, no I/O.

After a keyframe is drawn, each person whose face crop was sent with it is looked for in the drawn picture with the
identity crop call (``rc3_identity_assets.crop_reply``, the sheet crops' own prompt), the face found is embedded with
``gemini-embedding-2`` (``character_embeddings.embed_character_image``, whole image) and compared with the embedding of
the face crop it was sent (``character_similarity._cosine_similarity``). The I/O is ``app/services/rc4_identity_drift``;
this module decides who is scored, builds the record the frame stores (``identityScore``) and the episode report
(``scripts/rc3_identity_drift_report.py``).

**Record only.** Nothing here blocks, redraws, holds or gates a frame. A number means nothing until it separates
known-good from known-bad frames (AUC >= 0.8 on owner-labelled pairs; the legacy CCIP path measured 0.526), and any use
of it as a gate needs the owner's word.

**Known limit.** The crop prompt is told the person's name, not shown their face, so in a frame with two or more people
it may box another person's face. Each record says how many people were drawn (``castSize``) and the report splits solo
frames from shared ones; read the shared ones with that in mind.
"""

from __future__ import annotations

import hashlib
import statistics
from typing import Any

from app.core.character_similarity import _cosine_similarity
from app.core.rc3_direction import CHARACTER_PREFIX

SCHEMA = "rc4.identity_drift.v1"
FIELD = "identityScore"

SCORED, UNSCORED = "scored", "unscored"

# Why a person was not scored (each is a record, never an error of the keyframe).
FACE_HIDDEN = "face_hidden"  # the source never shows this face (VIS-14)
NO_FACE_CROP = "no_face_crop_sent"  # drawn without a face crop (whole sheet, a frame-edge partner, held, dropped)
NO_API_KEY = "no_api_key"
CROP_FAILED = "crop_call_failed"  # every crop call attempt failed
NO_FACE_FOUND = "no_face_in_frame"  # the reply's face box is missing or is not a face (``rc3_identity.box_errors``)
REFERENCE_UNREADABLE = "reference_unreadable"  # the face crop that was sent could not be downloaded
EMBED_FAILED = "embed_failed"  # the drawn face could not be embedded
REFERENCE_EMBED_FAILED = "reference_embed_failed"  # the face crop that was sent could not be embedded
ERROR = "error"  # anything else (logged)
REASONS = (FACE_HIDDEN, NO_FACE_CROP, NO_API_KEY, CROP_FAILED, NO_FACE_FOUND, REFERENCE_UNREADABLE, EMBED_FAILED,
           REFERENCE_EMBED_FAILED, ERROR)

DIGITS = 4
BUCKETS = 10  # the report's histogram: [0.0, 0.1), [0.1, 0.2) ... [0.9, 1.0]


def enabled(settings: Any) -> bool:
    """On only with the identity crops (the face crops it compares with)."""
    return bool(getattr(settings, "rc4_identity_drift_enabled", False)
                and getattr(settings, "rc3_identity_assets_enabled", False))


def people(references: list[dict[str, Any]], chosen: dict[str, dict[str, Any]] | None,
           face_hidden: set[str] | frozenset[str], names: dict[str, str] | None) -> list[dict[str, Any]]:
    """Who this draw is scored for: each person ``identity_references`` chose pictures for (``chosen``: entity ID ->
    choice), in entity order, with the face crop sent for them (``faceRef``, from the references sent) or why they cannot
    be scored (``reason``)."""
    faces: dict[str, str] = {}
    for reference in references or []:
        asset_id = str(reference.get("assetId") or "")
        if reference.get("crop") == "face" and asset_id.startswith(CHARACTER_PREFIX) and reference.get("imageRef"):
            faces.setdefault(asset_id.removeprefix(CHARACTER_PREFIX), str(reference["imageRef"]))
    out: list[dict[str, Any]] = []
    for entity in sorted((chosen or {}).keys()):
        person = {"entityId": entity, "assetId": f"{CHARACTER_PREFIX}{entity}",
                  "name": (names or {}).get(entity) or entity}
        if entity in face_hidden:
            person["reason"] = FACE_HIDDEN
        elif entity not in faces:
            person["reason"] = NO_FACE_CROP
        else:
            person["faceRef"] = faces[entity]
        out.append(person)
    return out


def embedding_key(face_ref: str, model: str) -> str:
    """The reference embedding cache key: one face crop picture, one embedding model."""
    return hashlib.sha1(f"emb|{model}|{face_ref}".encode()).hexdigest()[:32]


def score(drawn: list[float], reference: list[float]) -> float:
    """Cosine similarity of the drawn face and the face crop it was sent, clipped to [0, 1]."""
    return round(_cosine_similarity(list(drawn), list(reference)), DIGITS)


def scored(person: dict[str, Any], value: float, box: list[int] | None = None) -> dict[str, Any]:
    out = {**person, "status": SCORED, "score": value}
    if box is not None:
        out["box"] = list(box)
    out.pop("reason", None)
    return out


def unscored(person: dict[str, Any], reason: str) -> dict[str, Any]:
    return {**person, "status": UNSCORED, "reason": reason}


def record(image_key: str, rows: list[dict[str, Any]], *, model: str, crop_model: str, crop_prompt: str,
           crop_calls: int, embed_calls: int, cache_hits: int, scored_at: str) -> dict[str, Any]:
    """The frame's ``identityScore``: tied to the picture it scored (``imageKey``). ``people`` is a list, so a merge
    write replaces the whole of an earlier draw's (a map would keep its keys)."""
    return {
        "schema": SCHEMA,
        "imageKey": image_key,
        "people": rows,
        "castSize": len(rows),  # everyone drawn from a character sheet here, scored or not
        "model": model,
        "cropModel": crop_model,
        "cropPromptVersion": crop_prompt,
        "cropCalls": crop_calls,
        "embedCalls": embed_calls,
        "cacheHits": cache_hits,
        "scoredAt": scored_at,
    }


def current(frame: dict[str, Any] | None) -> dict[str, Any] | None:
    """The frame's identity score when it is the score of the picture the frame shows now; else None."""
    rec = (frame or {}).get(FIELD)
    if not isinstance(rec, dict) or not rec.get("imageKey") or rec.get("imageKey") != (frame or {}).get("imageKey"):
        return None
    return rec


# --- the episode report -------------------------------------------------------------------------------------------------


def _summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0}
    ordered = sorted(values)

    def at(share: float) -> float:
        return ordered[min(len(ordered) - 1, int(share * (len(ordered) - 1) + 0.5))]

    return {
        "count": len(values),
        "min": round(ordered[0], DIGITS),
        "p10": round(at(0.1), DIGITS),
        "median": round(statistics.median(ordered), DIGITS),
        "mean": round(statistics.fmean(ordered), DIGITS),
        "p90": round(at(0.9), DIGITS),
        "max": round(ordered[-1], DIGITS),
    }


def _histogram(values: list[float]) -> list[int]:
    counts = [0] * BUCKETS
    for v in values:
        counts[min(BUCKETS - 1, max(0, int(v * BUCKETS)))] += 1
    return counts


def episode_report(frames: list[tuple[str, dict[str, Any] | None]]) -> dict[str, Any]:
    """The score distribution of one episode and each person's drift across its shots.

    ``frames``: ``(shot ID, frame doc)`` in the episode's shot order. A frame with no score, or with the score of a
    picture it no longer shows (a redraw or a restore), is counted and left out of the numbers.
    """
    all_scores: list[float] = []
    solo: list[float] = []
    shared: list[float] = []
    reasons: dict[str, int] = {}
    by_person: dict[str, dict[str, Any]] = {}
    no_score: list[str] = []
    not_current: list[str] = []
    for shot_id, frame in frames:
        if not (frame or {}).get(FIELD):
            no_score.append(shot_id)
            continue
        rec = current(frame)
        if rec is None:
            not_current.append(shot_id)
            continue
        size = int(rec.get("castSize") or 0)
        for row in rec.get("people") or []:
            entity = str(row.get("entityId") or "")
            person = by_person.setdefault(entity, {"entityId": entity, "name": row.get("name") or entity,
                                                   "shots": [], "unscored": []})
            if row.get("status") == SCORED and isinstance(row.get("score"), int | float):
                value = float(row["score"])
                all_scores.append(value)
                (solo if size <= 1 else shared).append(value)
                person["shots"].append({"shotId": shot_id, "score": round(value, DIGITS), "castSize": size})
            else:
                reason = str(row.get("reason") or ERROR)
                reasons[reason] = reasons.get(reason, 0) + 1
                person["unscored"].append({"shotId": shot_id, "reason": reason})
    people_out = []
    for entity in sorted(by_person):
        person = by_person[entity]
        values = [s["score"] for s in person["shots"]]
        drift: dict[str, Any] = {"summary": _summary(values)}
        if len(values) >= 2:
            drops = [(values[i - 1] - values[i], person["shots"][i - 1]["shotId"], person["shots"][i]["shotId"])
                     for i in range(1, len(values))]
            worst = max(drops, key=lambda d: d[0])
            drift.update(
                firstToLast=round(values[-1] - values[0], DIGITS),
                largestDrop={"by": round(worst[0], DIGITS), "from": worst[1], "to": worst[2]},
                stdev=round(statistics.pstdev(values), DIGITS),
            )
        people_out.append({**person, "drift": drift})
    return {
        "schema": f"{SCHEMA}.report",
        "frames": len(frames),
        "scoredFrames": len(frames) - len(no_score) - len(not_current),
        "noScore": no_score,
        "notCurrent": not_current,
        "distribution": {**_summary(all_scores), "histogram": _histogram(all_scores)},
        "solo": _summary(solo),
        "shared": _summary(shared),
        "unscored": dict(sorted(reasons.items())),
        "people": people_out,
    }


# --- calibration: does the score separate known-good from known-bad? ------------------------------------------------------

AUC_READY = 0.8  # the audit's bar (T-15) before any use of the score as a gate, which still needs the owner's word


def labelled(frames: list[tuple[str, dict[str, Any] | None]],
             labels: dict[tuple[str, str], bool]) -> list[tuple[float, bool]]:
    """``(score, good)`` for each scored person the owner labelled: ``labels`` maps ``(shot ID, entity ID)`` to True
    (the right person, looking as approved) or False (another person, or drifted). Scores of older pictures are left out."""
    out: list[tuple[float, bool]] = []
    for shot_id, frame in frames:
        rec = current(frame)
        for row in (rec or {}).get("people") or []:
            key = (shot_id, str(row.get("entityId") or ""))
            if row.get("status") == SCORED and isinstance(row.get("score"), int | float) and key in labels:
                out.append((float(row["score"]), bool(labels[key])))
    return out


def auc(pairs: list[tuple[float, bool]]) -> float | None:
    """The chance that a good item scores above a bad one (ties count half); None without both kinds."""
    good = [s for s, ok in pairs if ok]
    bad = [s for s, ok in pairs if not ok]
    if not good or not bad:
        return None
    wins = sum(1.0 if g > b else 0.5 if g == b else 0.0 for g in good for b in bad)
    return round(wins / (len(good) * len(bad)), DIGITS)


def offline_inputs(frame: dict[str, Any]) -> dict[str, Any] | None:
    """What ``score_frame`` needs, read back from a drawn frame doc (``references`` and ``identityRefs`` are written when
    it is drawn with the identity crops on); None for a frame that cannot be scored offline."""
    if not frame.get("imageUrl") or not frame.get("imageKey") or not isinstance(frame.get("identityRefs"), dict):
        return None
    chosen = frame["identityRefs"]
    hidden = {e for e, c in chosen.items() if isinstance(c, dict) and str(c.get("reason") or "").startswith(FACE_HIDDEN)}
    return {"references": list(frame.get("references") or []), "chosen": chosen, "face_hidden": hidden}
