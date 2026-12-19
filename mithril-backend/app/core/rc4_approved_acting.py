"""The acting a person approved is what is asked for (Step 6 story audit, 2026-12-19; ``rc4_story_in_clips_enabled``).

Beside the Direction's own words the request carried a stock list of expressions (``rc3_performance_lexicon``): "disgust" is
"nose wrinkled, upper lip raised, head pulled back, hand raised to keep away", whatever the approved acting says the hands do.
A woman whose approved acting is an angry question raised her palm at the camera (paid test, shot 4-2); and where those words
only draw her brows together, the list's "nose wrinkled, upper lip raised, teeth bared" made a snarl of it. So for somebody
whose acting is written, the stock list is not sent: what they feel is named in a word, and how it shows comes from the
approved words. The check holds the face against the same words. And about one person's hair only one source is asked: the
approved record where it says it.

Pure: no I/O, no settings, no model call. No story, name or language is assumed.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_frame_prompt, rc3_step4_words, rc4_clip_story, rc4_start_state
from app.core import rc3_scene_graph as sg

HEAD = "PERFORMANCE"
BODY = ("The lines above name what each of them feels and where they look. How a face shows it and how strongly, and what bodies and hands "
        "do, comes only from the approved direction: a natural face that goes no further than its words.")
_TOO_MUCH = ("Answer no when it shows another feeling, or goes clearly beyond these words (a snarl, bared teeth or a grimace they do not ask for; "
             "a mouth open to speak is fine).")
_MORE_THAN_A_FACE = re.compile(
    r"\b(?:hands?|arms?|fists?|fingers?|shoulders?|chest|bod(?:y|ies)|head|neck|stomach|knees?|posture|movements?|steps?|"
    r"leaning|bending|edging|shrinking|flinch|freez\w*|frozen|shak\w+|nods?|gasp\w*|breath\w*|exhale|sob\w*|laughter|half-laugh|wiping|\w*blink\w*|"
    r"looking|gaze|glances?|stare|stillness|following|watching|fidgeting|unable)\b", re.I)
_A_FACE = re.compile(r"미간|눈썹|눈|입술|입을|입가|표정|얼굴|미소|웃|울|시선|목소리|말투|기세|볼|턱|"
                     r"\b(?:brows?|eyes?|eyebrows?|mouth|lips?|face|expression|smil\w*|frown\w*|scowl\w*|glar\w*|grin\w*|laugh\w*|cr(?:y|ies|ying|ied)|"
                     r"tears?|gaz\w+|voice|tone|jaw|cheeks?|eyelids?|eyelashes|chin|star(?:es?|ed|ing)|glanc\w+|smirk\w*|sneer\w*|"
                     r"giggl\w*|chuckl\w*|sob(?:s|bed|bing)?|weep(?:s|ing)?|wept|tearful\w*|pout\w*|grimac\w*|\w+-eyed|\w+-faced)\b", re.I)
_ASKED = re.compile(r"(?P<head>(?:.*\b)?does (?P<who>.+?) show )(?P<cues>.+)\?", re.I)


def face_only(cues: str) -> str:
    """The stock cues that speak of nothing but the face ("" for none)."""
    said = (c.strip().replace(" and unblinking", "") for c in cues.split(","))
    return ", ".join(c for c in said if c and not _MORE_THAN_A_FACE.search(c))


def acts(direction_doc: dict[str, Any] | None, shot_id: str) -> set[str]:
    """Whose acting the approved Direction writes for the shot (entity IDs)."""
    return {str(a.get("actor_ref")) for a in rc3_step4_words.shot_of(direction_doc, shot_id).get("acting") or []
            if isinstance(a, dict) and str(a.get("instruction") or "").strip()}


def _names(direction_doc: dict[str, Any] | None, shot_id: str) -> set[str]:
    written = acts(direction_doc, shot_id)
    return {str(n) for e, n in sg.names_for_shot(direction_doc, shot_id).items() if e in written} if written else set()


def felt(direction_doc: dict[str, Any] | None, shot_id: str, first: bool = False) -> dict[str, str]:
    """``{entity ID: what they feel, in plain words, in its order}``: "disgust, then realisation, then cold anger".
    ``first``: only what they feel when the shot opens."""
    for entry in ((direction_doc or {}).get("sceneGraphs") or {}).values():
        graph = (entry or {}).get("graph") or {}
        for shot in (graph.get("scene") or graph).get("shots") or []:
            if shot.get("shot_id") == shot_id:
                return {str(p.get("entity_id")): said for p in shot.get("performances") or [] if (said := _in_order(p, first))}
    return {}


def _in_order(p: dict[str, Any], first: bool) -> str:
    main = p.get("nuance")
    path = [s.get("nuance") for s in p.get("nuance_path") or [] if isinstance(s, dict)]
    steps = [p.get("start_nuance") or main, *([] if first else path), *([] if first else [p.get("end_nuance") or main])]
    words = [rc3_frame_prompt._feeling(str(s)) for s in steps if s]
    return ", then ".join(w for k, w in enumerate(words) if k == 0 or w != words[k - 1])


def as_approved(performance: str | None, direction_doc: dict[str, Any] | None, shot_id: str, first: bool = False) -> str | None:
    """The PERFORMANCE block, for somebody whose acting is written, with what they feel and where they look in place of the
    stock list's cues (of the face only, where no feeling is known). ``first``: the picture the shot opens on."""
    names = _names(direction_doc, shot_id)
    if not performance or not names:
        return performance
    called = sg.names_for_shot(direction_doc, shot_id)
    feelings = {str(called[e]): said for e, said in felt(direction_doc, shot_id, first).items() if e in called}
    out, changed = [], False
    for line in performance.split("\n"):
        who, colon, said = line.partition(": ")
        if not colon or who not in names or sg.HIDDEN_FACE_CUE in said:
            out.append(line)
            continue
        cut = re.search(r"; looking at |\. (?:Over the shot|Intent|Not )|\.$", said)
        cues, rest = (said[:cut.start()], said[cut.start():]) if cut else (said, "")
        rest = re.sub(r" Not [^.]*\.$", "", rest)  # what the stock list says it is not
        face = feelings.get(who) or face_only(re.sub(r", (?:then|shifting to) ", ", ", re.sub(r" \([^()]*\)", "", cues)))
        new = f"{who}: {face}{rest}" if face else f"{who}: {rest.removeprefix('; ').removeprefix('. ')}"
        changed = changed or new != line
        out.append(new)
    return "\n".join([*out, BODY] if changed else out)


def opening_words(direction_doc: dict[str, Any] | None, shot_id: str) -> dict[str, str]:
    """``{entity ID: the first thing the approved acting says of them}``, for the face of the picture the shot opens on. Not
    where it says nothing of a face or a voice, nor where it already takes out a thing or brings the person in: the picture
    is the moment before."""
    out: dict[str, str] = {}
    late = {p["id"] for p in rc4_clip_story.later(direction_doc, shot_id, None)["people"]}
    things = rc4_clip_story.names_of_items(direction_doc, shot_id)
    for act in rc3_step4_words.shot_of(direction_doc, shot_id).get("acting") or []:
        who, said = (str(act.get("actor_ref")), rc4_clip_story._clean(act.get("instruction"))) if isinstance(act, dict) else ("", "")
        if said and who not in out:
            out[who] = "" if who in late or not _A_FACE.search(said) or rc4_clip_story._taken_out(said, things) else said
    return {who: said for who, said in out.items() if said}


def questions(items: list[dict[str, Any]] | None, direction_doc: dict[str, Any] | None, shot_id: str,
              first: bool = False) -> list[dict[str, Any]]:
    """The check's questions as the picture was asked for: a face is held against the approved acting (the first words of it
    for a picture, the last for how a clip ends), so one that goes beyond it is found too; and hair once, as the approved
    record has it (words read off an older sheet made the check order the other colour). ``first``: for the picture the
    shot opens on, where somebody who wakes in the shot still has their eyes closed."""
    names = _names(direction_doc, shot_id)
    record = [str(it.get("question")) for it in items or [] if it.get("kind") == "record_hair"]
    who_is = {str(n): e for e, n in sg.names_for_shot(direction_doc, shot_id).items()} if names else {}
    words: dict[str, list[str]] = {}
    for a in rc3_step4_words.shot_of(direction_doc, shot_id).get("acting") or []:
        if isinstance(a, dict) and rc4_clip_story._clean(a.get("instruction")):
            words.setdefault(str(a.get("actor_ref")), []).append(rc4_clip_story._clean(a["instruction"]))
    out = []
    for it in items or []:
        asked = str(it.get("question"))
        if it.get("kind") == "identity" and (hair := re.search(r"\bIs (.+?)'s hair the same colour", asked)) and any(
                q.startswith(f"Does {hair.group(1)}'s hair look like this") for q in record):
            continue
        m = _ASKED.fullmatch(asked) if it.get("kind") == "expression" else None
        if m and m["who"] in names and first and rc4_start_state.starts_asleep(rc3_step4_words.shot_of(direction_doc, shot_id)):
            # the first picture is before they wake: the acting's first words open the eyes
            it = {**it, "question": f"Are {m['who']}'s eyes closed?", "correction": f"Draw {m['who']} with both eyes closed."}
        elif m and m["who"] in names:
            it = _asked(it, m, who_is, words)
        out.append(it)
    return out


def _asked(item: dict[str, Any], m: re.Match[str], who_is: dict[str, Any], words: dict[str, list[str]]) -> dict[str, Any]:
    said = words[str(who_is[m["who"]])]
    ends = m["head"].lower().startswith("by the end")
    acted = said[-1] if ends else said[0]
    nuance = re.search(r"(?:should read as|contrast cues for) ([\w.]+)", str(item.get("correction")))
    feeling = f" ({rc3_frame_prompt._feeling(nuance.group(1))})" if nuance else ""
    return {**item, "question": f"{'By the end of the clip, does' if ends else 'Does'} {m['who']}'s face fit how the approved direction acts it: "
                                f"“{acted}”{feeling}? {_TOO_MUCH}",
            "correction": f"{m['who']}'s face as the approved words have it, natural and no stronger: “{acted}”{feeling}"}
