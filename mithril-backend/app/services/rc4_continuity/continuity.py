"""Story continuity from the narrative plan (``rc4_continuity_checks_enabled``). Pure; warnings only, never a gate.

What Direction (03) and its editor are told (``context``):
- **knowledge**: per character, each fact and the beat (and script scenes) where they first learn it;
- **emotions**: per on-screen beat, its emotional impact, how it moves from the beat before, and what causes it;
- **transitions**: per pair of consecutive script scenes, why the second follows the first (a causal dependency, a
  pay-off, a thread picked up again, or a step in the structure);
- **setups**: what is planted and where it is paid off.

What is checked (``check_script`` before 03, ``check_direction`` after it; each warning has plain Korean and English):
- ``KNOWLEDGE_BEFORE_LEARNED``: a character's spoken line (script) or acting note (direction) in a scene that the story
  places wholly before the beat where they learn a fact, and that uses that fact's distinctive words.
- ``PAYOFF_BEFORE_SETUP`` / ``PAYOFF_SETUP_MISSING``: a pay-off whose setup comes later in the story, or is neither on
  screen nor carried by a kept beat.
- ``EMOTION_WITHOUT_CAUSE``: an on-screen beat jumps from low to high impact with no cause on screen (no dependency, no
  knowledge change in it or the beat before).
- ``TRANSITION_WITHOUT_REASON``: a scene, past the setup, whose beats link to nothing earlier.

**Limits of the knowledge check, on purpose conservative.** It matches words, not meaning:
- a fact's distinctive words are its words of four letters or more (Latin) or two syllables or more (Hangul, after
  common particles are stripped; a Hangul word is matched by its start, so a noun with another particle matches, but a
  conjugated verb usually does not), minus stop words (English function words and common verbs; Korean pronouns,
  common adverbs and conjunctions, and the forms of 있다 / 없다 / 하다 / 되다 / 같다), character names, words of facts
  the character already learnt (up to and including the scene's own beats), and words of the events they have been
  part of;
- a line counts only when it uses at least two of them (one, when the fact has a single distinctive word), and at least
  one of the words it uses is a *strong* one: a Latin word of five letters or more, or a Hangul noun (a word that
  carried a particle in the fact, or a bare word of three syllables or more that does not end like a predicate);
- a scene counts only when every plan beat in it comes before the learning beat; a scene with no plan beat, or one that
  contains the learning beat, is never flagged.
So a paraphrase ("she wanted it sold" for "Ama proposed the sale") is missed, a translation across languages is missed,
and a line that names the words while denying them ("I never heard of any sale") is flagged. It is advice for the
person reviewing Direction, never a check error.
"""

from __future__ import annotations

import re
from typing import Any

from app.services.rc4_continuity import story
from app.services.rc4_continuity.story import OnScreenBeat

VERSION = "rc4.continuity.v1"
WARNING = "warning"

KNOWLEDGE_BEFORE_LEARNED = "KNOWLEDGE_BEFORE_LEARNED"
PAYOFF_BEFORE_SETUP = "PAYOFF_BEFORE_SETUP"
PAYOFF_SETUP_MISSING = "PAYOFF_SETUP_MISSING"
EMOTION_WITHOUT_CAUSE = "EMOTION_WITHOUT_CAUSE"
TRANSITION_WITHOUT_REASON = "TRANSITION_WITHOUT_REASON"

_IMPACT = {"low": 1, "medium": 2, "high": 3}
_LATIN = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
_HANGUL = re.compile(r"[가-힣]+")
_STOP = frozenset("""
about after again against also among another because been before being below between both came cannot could does doing
down during each even ever every from further have having here hers herself himself into itself just know knows knew
learn learns learned like made make many more most much must never only other ought ours over same says said shall
should some such than that their theirs them themselves then there these they this those through under until upon very
want wants were what when where which while whom whose will with without would your yours really still away
always maybe perhaps already something nothing anything everything someone anyone everyone nobody thing things going
gonna come comes coming goes went gone take takes took tell tells told think thinks thought feel feels felt look looks
looked keep keeps kept give gives gave need needs okay yeah sure well these those ourselves yourself myself
""".split())
# Korean words that carry no fact (after particles are stripped): pronouns, demonstratives, common adverbs and
# conjunctions, time words.
_HANGUL_STOP = frozenset("""
우리 저희 너희 그녀 그들 당신 자기 이것 그것 저것 이거 그거 저거 여기 거기 저기 지금 이제 아직 벌써 정말 진짜 너무 아주 매우
다시 이미 모두 다들 그냥 조금 많이 항상 언제 어디 무엇 누구 어떻게 그리고 하지만 그런데 그래서 그러나 그래도 또한 오늘 내일
어제 계속 함께 같이 혼자 먼저 나중 결국 사실 자꾸 제발 무슨 어떤 이런 그런 저런 우린 그게 이게 뭐가 뭔가 왜냐하면 아마
""".split())
# The forms of 있다 / 없다 / 같다 begin with these syllables; 하다 / 되다 forms are listed whole (하늘, 한국 are nouns).
_HANGUL_VERB_PREFIX = ("있", "없", "같")
_HANGUL_VERB_FORMS = frozenset("""
하다 해 해요 했다 했어 했어요 하는 하고 합니다 한다 해서 하면 하지 하자 할게 할까 했지 되다 돼 돼요 됐다 됐어 된다 되는 되고
됩니다 되면 되지 아니다 아니야 아니에요 그렇다 그래 그래요 그랬다
""".split())
_PREDICATE_ENDINGS = ("다", "요", "죠", "까", "네", "어", "아", "지", "고", "서", "면")
_CONTRACTED = ("n't", "'re", "'ve", "'ll", "'d", "'m")
# Endings stripped from a Hangul word before comparing (longest first).
_PARTICLES = tuple(sorted("""
에게서 으로써 으로서 이라고 라고 에서는 에게는 이었다 였다 했다 한다 하는 이다 에서 에게 한테 께서 부터 까지 으로 로서 처럼 보다
라는 이란 은 는 이 가 을 를 에 의 로 와 과 도 만 랑 야
""".split(), key=len, reverse=True))


def _stem_latin(word: str) -> str:
    word = word.lower().removesuffix("'s")
    for suffix in ("ing", "ed", "es", "s"):
        if len(word) - len(suffix) >= 4 and word.endswith(suffix):
            return word[: -len(suffix)]
    return word


def _stem_hangul(word: str) -> str:
    # A one-syllable stem (봄에 -> 봄) is too common to carry a fact; ``keywords`` drops it after stripping.
    for particle in _PARTICLES:
        if len(word) > len(particle) and word.endswith(particle):
            return word[: -len(particle)]
    return word


def _hangul_stop(word: str, stem: str) -> bool:
    return (stem in _HANGUL_STOP or word in _HANGUL_STOP or word in _HANGUL_VERB_FORMS or stem in _HANGUL_VERB_FORMS
            or word.startswith(_HANGUL_VERB_PREFIX))


def weighted_keywords(text: str) -> dict[str, bool]:
    """Each word that can carry a fact, and whether it is *strong* (see the module doc)."""
    out: dict[str, bool] = {}
    for w in _LATIN.findall((text or "").replace("’", "'")):
        if w.lower().endswith(_CONTRACTED):
            continue  # "doesn't", "they're": no fact in them
        if len(w) >= 4 and w.lower() not in _STOP:
            stem = _stem_latin(w)
            out[stem] = out.get(stem, False) or len(w) >= 5
    for w in _HANGUL.findall(text or ""):
        stem = _stem_hangul(w)
        if len(stem) < 2 or _hangul_stop(w, stem):
            continue
        noun = stem != w or (len(stem) >= 3 and not stem.endswith(_PREDICATE_ENDINGS))
        out[stem] = out.get(stem, False) or noun
    return out


def keywords(text: str) -> set[str]:
    """Words that can carry a fact: Latin words of 4+ letters (stemmed, no stop words), Hangul words of 2+ syllables
    (particles stripped, no stop words)."""
    return set(weighted_keywords(text))


def _uses(line_words: set[str], word: str) -> bool:
    if _HANGUL.fullmatch(word):
        return any(w.startswith(word) for w in line_words)
    return word in line_words


# --------------------------------------------------------------------------------------------- timeline


def knowledge_timeline(beats: list[OnScreenBeat], plan: Any) -> list[dict[str, Any]]:
    """Every fact a character learns, in story order: who, what, in which beat and script scenes, on screen or not.

    Dropped beats count too (a carried beat's knowledge still happens in the story), at their own story position.
    """
    shown = {b.beat_id: b for b in beats}
    carried = story.carried_ids(plan)
    out = []
    for index, beat in enumerate(story.plan_beats(plan)):
        bid = story._attr(beat, "beat_id")
        for change in story._attr(beat, "knowledge_changes") or []:
            on = shown.get(bid)
            out.append({
                "characterId": story._attr(change, "character_id"),
                "learns": story._attr(change, "learns") or "",
                "beatId": bid,
                "index": index,
                "sceneIds": list(on.scene_ids) if on else [],
                "onScreen": on is not None,
                "carriedBy": carried.get(bid),
            })
    return out


def _known_words(character: str, position: int, timeline: list[dict[str, Any]], beats: list[OnScreenBeat],
                 names: set[str]) -> set[str]:
    words = set(names)
    for item in timeline:
        # A fact learnt in the scene's own beats (index == position) is known there too, as its events are.
        if item["characterId"] == character and item["index"] <= position:
            words |= keywords(item["learns"])
    for beat in beats:
        if beat.index <= position and character in beat.characters:
            words |= keywords(beat.event)
    return words


def _name_words(plan: Any) -> set[str]:
    words: set[str] = set()
    for person in story._attr(plan, "characters") or []:
        for value in (story._attr(person, "id"), story._attr(person, "name")):
            words |= keywords(value or "") | {(value or "").lower()}
    return words


def _knowledge_hits(character: str, text: str, scene_last: int, timeline: list[dict[str, Any]],
                    beats: list[OnScreenBeat], names: set[str]) -> list[dict[str, Any]]:
    line = keywords(text)
    hits = []
    for item in timeline:
        if item["characterId"] != character or item["index"] <= scene_last:
            continue
        weights = weighted_keywords(item["learns"])
        novel = set(weights) - _known_words(character, scene_last, timeline, beats, names)
        if not novel:
            continue
        used = sorted(w for w in novel if _uses(line, w))
        need = 2 if len(novel) >= 2 else 1
        if len(used) >= need and any(weights[w] for w in used):
            hits.append({**item, "words": used})
    return hits


def _message(code: str, **kw: Any) -> dict[str, str]:
    """Plain words for the person reviewing Direction (Korean and English)."""
    if code == KNOWLEDGE_BEFORE_LEARNED:
        return {"ko": f"{kw['name']}이(가) 아직 알지 못하는 사실을 아는 것처럼 보입니다: “{kw['fact']}” "
                      f"(장면 {kw['scene']}). 이 사실은 뒤에서 처음 알게 됩니다.",
                "en": f"{kw['name']} seems to know something they only learn later: “{kw['fact']}” (scene {kw['scene']})."}
    if code == PAYOFF_BEFORE_SETUP:
        return {"ko": f"앞에서 심어 두어야 할 일이 뒤에 나옵니다: “{kw['setup']}”가 “{kw['payoff']}”보다 늦습니다.",
                "en": f"A pay-off comes before its setup: “{kw['setup']}” comes after “{kw['payoff']}”."}
    if code == PAYOFF_SETUP_MISSING:
        return {"ko": f"“{kw['payoff']}”가 거두는 앞의 일 “{kw['setup']}”가 영상에 없습니다.",
                "en": f"“{kw['payoff']}” pays off “{kw['setup']}”, which is not in the video."}
    if code == EMOTION_WITHOUT_CAUSE:
        return {"ko": f"감정이 갑자기 커집니다: “{kw['event']}” 앞에 그 원인이 보이지 않습니다.",
                "en": f"The emotion jumps with no visible cause before “{kw['event']}”."}
    if code == TRANSITION_WITHOUT_REASON:
        return {"ko": f"장면 {kw['scene']}이(가) 앞 장면들과 이어지는 이유가 보이지 않습니다.",
                "en": f"Scene {kw['scene']} does not follow from anything before it."}
    return {"ko": code, "en": code}


def _warning(code: str, ref: str | None, detail: dict[str, Any], **kw: Any) -> dict[str, Any]:
    return {"code": code, "level": WARNING, "ref": ref, "detail": detail, "message": _message(code, **kw)}


def _scene_number(script: dict[str, Any] | None) -> dict[str, int]:
    return {s["scene_id"]: i + 1 for i, s in enumerate(story.script_scenes(script))}


# --------------------------------------------------------------------------------------------- checks


class Reader:
    """One plan read against one script: the on-screen beats, their scenes and the knowledge timeline."""

    def __init__(self, plan: Any, script: dict[str, Any] | None, story_pack: dict[str, Any] | None = None,
                 beat_scenes: dict[str, list[str]] | None = None, target_sec: Any = None) -> None:
        self.plan = plan
        self.script = script
        self.beats = story.on_screen_beats(plan, target_sec)
        self.mapped_by = story.map_beats(plan, self.beats, script, beat_scenes)
        self.positions = story.scene_positions(self.beats)
        self.timeline = knowledge_timeline(self.beats, plan)
        self.refs = story.character_refs(plan, story_pack)
        self.names = story.character_names(plan)
        self.name_words = _name_words(plan)
        self.numbers = _scene_number(script)

    @property
    def usable(self) -> bool:
        """False for a plan with no beat on screen: nothing to tell 03 and nothing to check."""
        return bool(self.beats) and bool(story.script_scenes(self.script))

    def _person(self, ref: str | None) -> str | None:
        return self.refs.get((ref or "").casefold())

    def _knowledge(self, character: str, text: str, scene_id: str, ref: str, source: str) -> list[dict[str, Any]]:
        position = self.positions.get(scene_id)
        if position is None:
            return []
        hits = _knowledge_hits(character, text, position[1], self.timeline, self.beats, self.name_words)
        return [_warning(KNOWLEDGE_BEFORE_LEARNED, ref, {
            "characterId": character, "name": self.names.get(character, character), "fact": h["learns"],
            "learnedIn": h["beatId"], "learnedInSceneIds": list(h["sceneIds"]), "sceneId": scene_id,
            "words": h["words"], "source": source,
        }, name=self.names.get(character, character), fact=h["learns"], scene=self.numbers.get(scene_id, scene_id))
            for h in hits]

    def check_script(self) -> list[dict[str, Any]]:
        """Spoken lines that know too early, then the plan's own pay-offs, emotions and transitions."""
        out: list[dict[str, Any]] = []
        for scene in story.script_scenes(self.script):
            for beat in scene.get("beats") or []:
                if beat.get("kind") != "dialogue":
                    continue
                for ref in beat.get("actor_refs") or []:
                    who = self._person(ref)
                    if who:
                        out += self._knowledge(who, beat.get("text") or "", scene["scene_id"], beat.get("beat_id"),
                                               "script")
        return out + self.check_payoffs() + self.check_emotions() + [
            w for t in self.transitions() for w in t.pop("_warnings", [])]

    def check_direction(self, direction: dict[str, Any] | None) -> list[dict[str, Any]]:
        """Acting notes that play a fact before the character learns it."""
        out: list[dict[str, Any]] = []
        for shot in (direction or {}).get("shots") or []:
            for acting in shot.get("acting") or []:
                who = self._person(acting.get("actor_ref")) if isinstance(acting, dict) else None
                if who:
                    out += self._knowledge(who, acting.get("instruction") or "", shot.get("scene_id"),
                                           shot.get("shot_id"), "direction")
        return out

    def check_payoffs(self) -> list[dict[str, Any]]:
        out = []
        raw = {story._attr(b, "beat_id"): (i, b) for i, b in enumerate(story.plan_beats(self.plan))}
        shown = {b.beat_id for b in self.beats}
        carried = story.carried_ids(self.plan)
        for beat in self.beats:
            for target in beat.pays_off:
                if target not in raw:
                    continue  # validate_plan names unknown ids; nothing to say here
                index, setup = raw[target]
                words = {"setup": story._attr(setup, "event") or target, "payoff": beat.event}
                # The events too, so the page words the sentence itself; the scenes say where the pay-off is.
                detail = {"setup": target, "payoff": beat.beat_id, "setupEvent": words["setup"],
                          "payoffEvent": words["payoff"], "sceneIds": list(beat.scene_ids)}
                if index > beat.index:
                    out.append(_warning(PAYOFF_BEFORE_SETUP, beat.beat_id, detail, **words))
                elif target not in shown and target not in carried:
                    out.append(_warning(PAYOFF_SETUP_MISSING, beat.beat_id, detail, **words))
        return out

    def emotions(self) -> list[dict[str, Any]]:
        """Per on-screen beat: impact, shift from the beat before, and its causes (dependencies, knowledge)."""
        lookup = {b.beat_id: b for b in self.beats}
        out = []
        previous: OnScreenBeat | None = None
        for beat in self.beats:
            level, before = _IMPACT.get(beat.impact, 2), _IMPACT.get(previous.impact, 2) if previous else None
            causes = [lookup[d].event for d in beat.causal_dependencies if d in lookup]
            causes += [f"{self.names.get(who, who)} learns: {fact}" for who, fact in beat.knowledge_changes]
            out.append({
                "beatId": beat.beat_id, "sceneIds": beat.scene_ids, "impact": beat.impact,
                "shift": "starts" if before is None else
                ("rises" if level > before else "falls" if level < before else "holds"),
                "characters": [self.names.get(c, c) for c in beat.characters],
                "cause": causes,
                "_jump": before is not None and level - before >= 2,
                "_supported": bool(beat.causal_dependencies or beat.knowledge_changes
                                   or (previous and previous.knowledge_changes)),
            })
            previous = beat
        return out

    def check_emotions(self) -> list[dict[str, Any]]:
        lookup = {b.beat_id: b for b in self.beats}
        return [_warning(EMOTION_WITHOUT_CAUSE, e["beatId"], {
            "beatId": e["beatId"], "event": lookup[e["beatId"]].event, "sceneIds": list(e["sceneIds"])},
            event=lookup[e["beatId"]].event)
                for e in self.emotions() if e["_jump"] and not e["_supported"]]

    def transitions(self) -> list[dict[str, Any]]:
        """Per consecutive pair of script scenes: why the second follows the first."""
        scenes = story.script_scenes(self.script)
        in_scene: dict[str, list[OnScreenBeat]] = {}
        for beat in self.beats:
            for sid in beat.scene_ids:
                in_scene.setdefault(sid, []).append(beat)
        lookup = {b.beat_id: b for b in self.beats}
        out = []
        seen: set[str] = set()
        for a, b in zip(scenes, scenes[1:], strict=False):
            seen |= {x.beat_id for x in in_scene.get(a["scene_id"], [])}
            before = {x.beat_id for x in in_scene.get(a["scene_id"], [])}
            now = [x for x in in_scene.get(b["scene_id"], []) if x.beat_id not in before]
            item: dict[str, Any] = {"from": a["scene_id"], "to": b["scene_id"], "kind": "unknown", "reason": None}
            if now:
                cause = next(((x, d) for x in now for d in x.causal_dependencies if d in before), None)
                payoff = next(((x, d) for x in now for d in x.pays_off if d in before), None)
                thread = next(((x, d) for x in now for d in [*x.causal_dependencies, *x.pays_off] if d in seen), None)
                if cause:
                    item.update(kind="cause", reason=f"{cause[0].event} follows from: {lookup[cause[1]].event}")
                elif payoff:
                    item.update(kind="payoff", reason=f"{payoff[0].event} pays off: {lookup[payoff[1]].event}")
                elif thread:
                    item.update(kind="thread", reason=f"{thread[0].event} picks up: {lookup[thread[1]].event}")
                else:
                    last = in_scene.get(a["scene_id"], [None])[-1]
                    item.update(kind="structure", reason=(
                        f"the story moves from {last.role.replace('_', ' ')} to {now[0].role.replace('_', ' ')}"
                        if last else f"the story moves to {now[0].role.replace('_', ' ')}"))
                    if all(x.role != "setup" and not x.causal_dependencies and not x.pays_off for x in now):
                        item["_warnings"] = [_warning(TRANSITION_WITHOUT_REASON, b["scene_id"], {
                            "from": a["scene_id"], "to": b["scene_id"]}, scene=self.numbers.get(b["scene_id"]))]
            out.append(item)
        return out

    def setups(self) -> list[dict[str, Any]]:
        lookup = {b.beat_id: b for b in self.beats}
        return [{"setup": t, "payoff": b.beat_id, "setupEvent": lookup[t].event, "payoffEvent": b.event,
                 "sceneIds": {"setup": lookup[t].scene_ids, "payoff": b.scene_ids}}
                for b in self.beats for t in b.pays_off if t in lookup]

    def context(self) -> dict[str, Any]:
        """What 03 and its editor read as ``story_continuity`` (snake_case, the plan's words)."""
        return {
            "knowledge": [{"character": self.names.get(k["characterId"], k["characterId"]),
                           "character_id": k["characterId"], "learns": k["learns"], "beat_id": k["beatId"],
                           "scene_ids": k["sceneIds"], "on_screen": k["onScreen"]} for k in self.timeline],
            "emotions": [{"beat_id": e["beatId"], "scene_ids": e["sceneIds"], "impact": e["impact"],
                          "shift": e["shift"], "characters": e["characters"], "cause": e["cause"]}
                         for e in self.emotions()],
            "transitions": [{"from_scene": t["from"], "to_scene": t["to"], "kind": t["kind"], "reason": t["reason"]}
                            for t in self.transitions()],
            "setups": [{"setup": s["setupEvent"], "payoff": s["payoffEvent"], "setup_scene_ids": s["sceneIds"]["setup"],
                        "payoff_scene_ids": s["sceneIds"]["payoff"]} for s in self.setups()],
        }

    def record(self, warnings: list[dict[str, Any]]) -> dict[str, Any]:
        """The ``continuity`` field stored on the direction doc."""
        return {
            "version": VERSION,
            "mappedBy": self.mapped_by,
            "warnings": warnings,
            "knowledge": [{k: v for k, v in item.items() if k != "index"} for item in self.timeline],
            "transitions": [{k: v for k, v in t.items() if not k.startswith("_")} for t in self.transitions()],
            "emotions": [{k: v for k, v in e.items() if not k.startswith("_")} for e in self.emotions()],
            "limits": "Word match only: paraphrases are missed; a denial that names the fact is flagged.",
        }
