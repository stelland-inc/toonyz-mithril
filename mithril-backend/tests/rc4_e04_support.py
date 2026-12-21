"""E-04 (S3-206, S3-110): the test world shared by the off-baseline and the on tests.

**Material (P6): QA-S1 only.** The Step 3 records are the A-19 tests' QA-S1 episode 1 (하윤, 미라, 도겸, the necklace),
changed and approved through the Step 3 store itself (``tests.test_rc3_step3_package.Episode``). The run's stored text
is the A-19 tests' four synthetic QA-S1 lines. The two staging scenes with replies are SC-2's harness scenes
(``tests/fixtures/rc4_e1``: synthetic structural clones, pseudo-words). Nothing blocked by P6 is read.

**What the records hold**, so that every rule of E-04 has something to refuse:

- 하윤 (main): an approved version with a shared hair colour, an age-state outfit (a school uniform), two behaviour facts
  (personality, speech), a raincoat outfit state that applies by moments at P0002, and a *suggestion* for personality
  (never sent). Every approved fact has a Korean and an English text; only English may be sent (Question B, CD-47).
- 미라 (supporting): an approved version (personality, an apron), then a *pending* change (a speech fact) that is never
  approved (never sent).
- 도겸 (supporting): a designed personality that is never approved (never sent).
- the necklace: nothing.

The roles (main, supporting) come from the glossary and are on the records; they are never sent (Q7).

Offline and $0: the store is the store's in-memory client, built once in its own thread (the store runs its own loop).
"""

from __future__ import annotations

import concurrent.futures
import copy
from typing import Any

from app.core import rc3_script
from app.core import rc3_step3_facts as facts

PROJECT_ID = "p1"  # the Step 3 store's test project (``projects/p1``)
USER = "u1"
SOURCE_KEY = "rc3/qa-s1/e04/source.txt"
# The A-19 tests' QA-S1 lines (``tests.test_rc3_step3_package.TEXT``), one paragraph per line: P0001 .. P0004.
TEXT = ["하윤이 교복을 입고 학교에 갔다.", "하윤은 비옷을 입었다.", "사람들이 광장에 모였다.", "얼굴이 그림자에 가렸다."]
SOURCE_TEXT = "\n".join(TEXT)
PLACE = "L_HOST_STUDIO_APARTMENT"

# Texts that must never reach a request.
SUGGESTED_EN, PENDING_EN, UNAPPROVED_EN = "SUGGESTED_SHY_TRAIT", "PENDING_MIRA_SPEECH", "UNAPPROVED_DOGYEOM_TRAIT"
KOREAN_FACTS = ("흑발", "교복", "노란 비옷", "조용하고 고집이 세다", "짧고 담백하게 말한다", "다정하고 수다스럽다", "초록 앞치마")


def both(ko: str, en: str | None = None) -> dict[str, str]:
    return {"ko": ko, **({"en": en} if en else {})}


def design(where: str, ko: str, en: str | None = None) -> dict[str, Any]:
    return {"op": "design", "where": where, "text": both(ko, en)}


def suggest(where: str, ko: str, en: str | None = None) -> dict[str, Any]:
    return {"op": "suggest", "where": where, "text": both(ko, en)}


def moment(n: int) -> dict[str, str]:
    return {"paragraph": f"P{n:04d}", "fingerprint": facts.paragraph_fingerprint(TEXT[n - 1])}


def paragraphs() -> list[dict[str, str]]:
    return rc3_script.split_paragraphs(SOURCE_TEXT, rc3_script.PARAGRAPH_SPLIT_LINE)


_WORLDS: dict[str, Any] = {}


def world(name: str = "main") -> Any:
    """The QA-S1 Step 3 episode with E-04's records (the module's text), built once per name, in its own thread.

    ``main``: as described above. ``none``: the episode as resolved, nothing approved. GD-2 (coordinator decision
    CD-76 b), each with an approved gender (C4): ``female``: ``main`` with 하윤's gender on the person (``shared``) and
    미라's on her age state; ``gender_only``: 하윤 and 미라 approved with a gender and behaviour facts only, no look
    fact; ``gender_costume``: 하윤 approved with a gender, her uniform and ``main``'s raincoat state only."""
    if name not in _WORLDS:
        from tests.test_rc3_step3_package import Episode

        def make() -> Any:
            e = Episode()
            if name == "none":
                return e
            if name in ("gender_only", "gender_costume"):
                age, mira = e.age("C_HAYUN"), e.age("C_MIRA")
                hayun = [design("shared.gender", "여성", "female"),
                         design("behaviour.personality[+]", "조용하고 고집이 세다", "quiet and stubborn")]
                if name == "gender_costume":
                    hayun += [design(f"states.{age}.outfit", "교복", "a navy school uniform"),
                              {"op": "addState", "stateKey": "st_rain", "kind": "outfit", "label": both("비옷"),
                               "ageCategory": None, "modifies": age, "appearance": {}, "appliesTo": "moments",
                               "sheet": None},
                              design("states.st_rain.outfit", "노란 비옷", "a yellow raincoat")]
                e.change("C_HAYUN", *hayun)
                e.approve("C_HAYUN")
                if name == "gender_costume":
                    e.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})
                    return e
                e.change("C_MIRA", design(f"states.{mira}.gender", "여성", "female"),
                         design("behaviour.personality[+]", "다정하고 수다스럽다", "warm and talkative"))
                e.approve("C_MIRA")
                return e
            age = e.age("C_HAYUN")
            e.change("C_HAYUN",
                     design("shared.hairColour", "흑발", "black"),
                     design(f"states.{age}.outfit", "교복", "a navy school uniform"),
                     design("behaviour.personality[+]", "조용하고 고집이 세다", "quiet and stubborn"),
                     design("behaviour.speech[+]", "짧고 담백하게 말한다", "speaks in short, plain sentences"),
                     suggest("behaviour.personality[+]", "수줍음", SUGGESTED_EN),
                     {"op": "addState", "stateKey": "st_rain", "kind": "outfit", "label": both("비옷"),
                      "ageCategory": None, "modifies": age, "appearance": {}, "appliesTo": "moments", "sheet": None},
                     design("states.st_rain.outfit", "노란 비옷", "a yellow raincoat"),
                     *([design("shared.gender", "여성", "female")] if name == "female" else []))
            e.approve("C_HAYUN")
            e.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})
            mira = e.age("C_MIRA")
            e.change("C_MIRA", design("behaviour.personality[+]", "다정하고 수다스럽다", "warm and talkative"),
                     design(f"states.{mira}.outfit", "초록 앞치마", "a green apron"),
                     *([design(f"states.{mira}.gender", "여성", "female")] if name == "female" else []))
            e.approve("C_MIRA")
            e.change("C_MIRA", design("behaviour.speech[+]", "보류", PENDING_EN))  # pending: never approved
            e.change("C_DOGYEOM", design("behaviour.personality[+]", "미승인", UNAPPROVED_EN))  # never approved
            return e

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            _WORLDS[name] = pool.submit(make).result()
    return _WORLDS[name]


class Store:
    """The Step 3 store as a handler is given it: a recorder around the world's store (or a refusal)."""

    def __init__(self, inner: Any = None, error: Exception | None = None) -> None:
        self.inner, self.error, self.calls = inner, error, []

    async def read_for_package(self, root):
        self.calls.append(root)
        if self.error is not None:
            raise self.error
        return await self.inner.store.read_for_package(root)


def beat(beat_id: str, kind: str, actors: list[str], text: str, refs: list[str]) -> dict[str, Any]:
    return {"beat_id": beat_id, "kind": kind, "actor_refs": list(actors), "text": text, "source_refs": list(refs)}


# Two scenes of the QA-S1 people: 하윤 in her uniform with 미라 (P0001), then 하윤 in the raincoat with 도겸 (P0002).
E4_S1 = {"scene_id": "E4_S1", "location_ref": PLACE, "time_context": "아침", "source_refs": ["P0001"], "beats": [
    beat("E4_B01", "action", ["C_HAYUN"], "하윤이 교복을 입고 들어온다.", ["P0001"]),
    beat("E4_B02", "dialogue", ["C_MIRA", "C_HAYUN"], "미라가 하윤에게 인사한다.", ["P0001"]),
]}
E4_S2 = {"scene_id": "E4_S2", "location_ref": PLACE, "time_context": "직후", "source_refs": ["P0002"], "beats": [
    beat("E4_B03", "action", ["C_HAYUN"], "하윤이 비옷을 입는다.", ["P0002"]),
    beat("E4_B04", "reaction", ["C_DOGYEOM", "I_NECKLACE"], "도겸이 목걸이를 본다.", ["P0002"]),
]}
E4_SCENES = {x["scene_id"]: x for x in (E4_S1, E4_S2)}


def planned(shot_id: str, scene: dict[str, Any], beat_ids: list[str], composition: str) -> dict[str, Any]:
    acting = [{"beat_id": b["beat_id"], "actor_ref": b["actor_refs"][0], "note": "a held look"}
              for b in scene["beats"] if b["beat_id"] in beat_ids]
    return {"shot_id": shot_id, "scene_id": scene["scene_id"], "primary_beat_ids": list(beat_ids),
            "composition": composition, "camera_movement": "static", "focus": "face", "entry_state": None,
            "exit_state": None, "acting": acting, "asset_ids": []}


E4_SHOTS = {
    "E4_S1": [planned("SH401", E4_S1, ["E4_B01"], "MS"), planned("SH402", E4_S1, ["E4_B02"], "CU")],
    "E4_S2": [planned("SH411", E4_S2, ["E4_B03"], "WS"), planned("SH412", E4_S2, ["E4_B04"], "CU")],
}


def source() -> dict[str, Any]:
    return {"s3Key": SOURCE_KEY, "paragraphSplit": rc3_script.PARAGRAPH_SPLIT_LINE, "paragraphCount": len(TEXT)}


def copy_of(value: Any) -> Any:
    return copy.deepcopy(value)
