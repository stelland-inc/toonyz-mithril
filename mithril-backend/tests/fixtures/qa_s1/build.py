"""QA-S1: a synthetic two-episode mini-series with a known answer (the master QA plan's fixture FX-1/FX-2).

The story was written for QA; it holds no client material. Every paragraph carries its annotation
(scene, kind, speaker, language), and the events, facts, snapshots and mutations refer to paragraphs
by label, so the oracle can never drift from the text. Paragraphs are separated by blank lines, so
RC3's ``blank`` and ``line`` paragraph rules both number them the same way (P0001 = the first).

Run ``python tests/fixtures/qa_s1/build.py`` from ``mithril-backend`` to rewrite the text files and
``oracle.json``; ``tests/test_qa_s1_fixture.py`` fails when they are out of date.

Plan: docs/audit/MITHRIL_MASTER_QA_PLAN.md §7 (local). Intent: intent/rc3-qa-has-no-known-answer.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any

HERE = pathlib.Path(__file__).resolve().parent
VERSION = 2

# --- Cast and world ------------------------------------------------------------------------------

CHARACTERS = [
    {"name": "하윤", "romanized": "Hayun", "aliases": ["윤이", "윤아"], "role": "protagonist",
     "variants": [{"key": "present", "age": 17}, {"key": "child", "age": 7}],
     "look": "17, long black hair, dark brown eyes (짙은 갈색 눈)", "language": "ko"},
    {"name": "미라", "romanized": "Mira", "aliases": [], "role": "Hayun's mother",
     "variants": [{"key": "present", "age": 45}], "look": "45, hair tied back neatly", "language": "ko"},
    {"name": "도겸", "romanized": "Dogyeom", "aliases": [], "role": "Hayun's friend, later partner",
     "variants": [{"key": "present", "age": 18}], "look": "18, tall", "language": "ko+en"},
    {"name": "태오", "romanized": "Taeo", "aliases": ["검은 망토"], "role": "enemy",
     "variants": [{"key": "present", "age": 30}], "look": "about 30, black cloak, a long scar on the left cheek",
     "language": "ko"},
    {"name": "엘리엇", "romanized": "Elliot", "aliases": [], "role": "a traveller",
     "variants": [{"key": "present", "age": 30}], "look": "a foreign traveller with a map", "language": "en"},
]
# Speakers that are not characters: the narrator, and an unnamed street vendor (SCR-019).
NON_CHARACTER_SPEAKERS = ["narrator", "vendor"]

PLACES = [
    {"name": "하윤의 집 부엌", "romanized": "kitchen"},
    {"name": "은빛 숲", "romanized": "silver forest", "note": "a clearing with a stream"},
    {"name": "장터", "romanized": "market street"},
]
ITEMS = [
    {"name": "은검", "romanized": "silver sword", "first_holder": "태오"},
    {"name": "목걸이", "romanized": "necklace", "first_holder": "미라"},
]
RELATIONSHIPS = [  # at the series start; "from is the <type> of to"
    {"from": "미라", "to": "하윤", "type": "parent", "label": "엄마"},
    {"from": "도겸", "to": "하윤", "type": "friend", "label": "친구"},
    {"from": "태오", "to": "하윤", "type": "enemy", "label": ""},
]
ABILITIES = [
    {"owner": "하윤", "name": "불꽃", "look": "orange-red flame rising from bare palms",
     "limits": ["bare hands only (gloves stop it)", "rain puts it out"], "level": 1},
]
IDENTITY_STATES = [
    {"owner": "태오", "kind": "possession", "label": "possessed by the fox spirit (여우 정령)",
     "look": "amber eyes", "voice": "a separate voice (to be designed)"},
]

# --- Text ----------------------------------------------------------------------------------------
# (label, scene, kind, speaker, language, text). kind: narr | line | mono. Labels are unique per episode.

E1: list[tuple[str, str, str, str | None, str | None, str]] = [
    ("e1_open", "S01", "narr", None, None, "아침 햇살이 하윤의 집 부엌 창문으로 길게 들어왔다."),
    ("e1_table", "S01", "narr", None, None,
     "미라는 식탁에 된장국 두 그릇을 내려놓았다. 하윤은 짙은 갈색 눈을 비비며 교복 단추를 채웠다."),
    ("e1_l1", "S01", "line", "미라", "ko", "“윤아, 오늘도 숲에 갈 거니?”"),
    ("e1_l2", "S01", "line", "하윤", "ko", "“응. 도겸이랑 연습하기로 했어.”"),
    ("e1_l3", "S01", "line", "미라", "ko", "“해 지기 전에는 꼭 돌아와. 요즘 숲이 이상하다더라.”"),
    ("e1_l4", "S01", "line", "하윤", "ko", "“알았어, 엄마. 걱정하지 마.”"),
    ("e1_mono", "S01", "mono", "하윤", "ko", "‘엄마는 요즘 왜 이렇게 숲 얘기만 하면 예민해질까.’ 하윤은 속으로 중얼거렸다."),
    ("e1_give", "S01", "narr", None, None, "미라가 목에 걸려 있던 은빛 목걸이를 풀어 하윤의 손에 쥐여 주었다."),
    ("e1_l5", "S01", "line", "미라", "ko", "“이건 이제 네 거야. 어디를 가든 꼭 하고 다녀.”"),
    ("e1_l6", "S01", "line", "하윤", "ko", "“엄마가 아끼던 거잖아. 정말 줘도 돼?”"),

    ("e1_wear", "S02", "narr", None, None, "하윤이 목걸이를 목에 걸자, 미라는 한참 동안 딸을 바라보다가 입을 열었다."),
    ("e1_reveal", "S02", "line", "미라", "ko", "“윤아, 네 아버지는 살아 있어.”"),
    ("e1_drop_spoon", "S02", "narr", None, None, "하윤의 손에서 숟가락이 떨어졌다. 하윤은 아무 말도 하지 못한 채 미라를 쳐다보았다."),
    ("e1_reply", "S02", "line", "하윤", "ko", "“그게… 무슨 말이야. 아빠는 죽었다고 했잖아.”"),
    ("e1_l7", "S02", "line", "미라", "ko", "“지금은 다 말해 줄 수 없어. 하지만 그 사람이 너를 찾고 있을지도 몰라.”"),
    ("e1_fear", "S02", "narr", None, None, "하윤의 등줄기로 서늘한 기운이 스쳤다. 놀람은 곧 두려움으로 바뀌었다."),

    ("e1_forest", "S03", "narr", None, None, "오후의 은빛 숲은 푸르렀다. 맑은 개울이 흐르는 빈터에 햇빛이 쏟아졌다."),
    ("e1_fire_demo", "S03", "narr", None, None, "하윤은 맨손을 앞으로 내밀었다. 손바닥 위로 주황빛 불꽃이 피어올랐다."),
    ("e1_watch", "S03", "narr", None, None, "개울가 바위에 앉아 지켜보던 도겸이 박수를 쳤다."),
    ("e1_d1", "S03", "line", "도겸", "mixed", "“와, 오늘은 더 크게 나오네. Nice!”"),
    ("e1_limit_rain", "S03", "line", "하윤", "ko", "“비만 안 오면 돼. 비가 오면 불이 금방 꺼지거든.”"),
    ("e1_limit_hands", "S03", "narr", None, None, "하윤의 불은 맨손에서만 일어났다. 장갑을 끼면 아무것도 나오지 않았다."),
    ("e1_friend", "S03", "line", "도겸", "ko", "“그래도 대단해. 너는 내 제일 친한 친구니까 내가 다 지켜 줄게.”"),

    ("e1_cloak", "S04", "narr", None, None,
     "해가 기울 무렵, 검은 망토를 두른 사내가 나무 사이에서 걸어 나왔다. 왼쪽 뺨에 긴 흉터가 있었고, 손에는 은검이 들려 있었다."),
    ("e1_t1", "S04", "line", "태오", "ko", "“그 불, 나에게 넘겨라.”"),
    ("e1_h1", "S04", "line", "하윤", "ko", "“누구세요?” 하윤이 뒷걸음질 치며 물었다."),
    ("e1_name", "S04", "line", "태오", "ko", "“내 이름은 태오다. 기억해 둬라.”"),
    ("e1_burn_hand", "S04", "narr", None, None, "태오가 검을 휘두르자 하윤은 불꽃을 던졌다. 불길이 태오의 손등을 덮쳤다."),
    ("e1_drop", "S04", "narr", None, None, "태오는 비명을 지르며 은검을 놓쳤다. 은검은 개울가 바위 옆에 떨어졌다."),
    ("e1_pickup", "S04", "narr", None, None, "도겸이 달려가 바위 옆의 은검을 집어 들었다."),
    ("e1_burn", "S04", "narr", None, None, "그 사이 불꽃이 마른 덤불로 옮겨붙었다. 순식간에 숲이 불길에 휩싸였다."),
    ("e1_m_call", "S04", "line", "미라", "ko", "“윤아!” 멀리서 미라의 목소리가 들려왔다."),
    ("e1_injure", "S04", "narr", None, None,
     "숲으로 뛰어든 미라 앞으로 불붙은 가지가 무너져 내렸다. 뜨거운 불길이 미라의 얼굴을 덮쳤다."),
    ("e1_blind", "S04", "narr", None, None, "미라는 두 눈을 감싸 쥐고 쓰러졌다. 그날 이후 미라는 다시는 앞을 볼 수 없었다."),
    ("e1_curse", "S04", "line", "태오", "ko", "“네 불은 오늘로 끝이다. 다시는 피어나지 못할 것이다.” 태오가 차갑게 내뱉었다."),
    ("e1_seal", "S04", "narr", None, None,
     "태오가 무언가를 중얼거리자 하윤의 손바닥에서 불꽃이 사그라들었다. 태오는 연기 속으로 사라졌다."),
    ("e1_extinguish", "S04", "narr", None, None,
     "도겸과 하윤은 개울물을 퍼 날라 밤늦게야 불을 껐다. 숲에는 검게 그을린 나무와 잿더미만 남았다."),

    ("e1_bandage", "S05", "narr", None, None, "그날 밤, 미라는 두 눈에 붕대를 감은 채 부엌 의자에 앉아 있었다."),
    ("e1_self", "S05", "line", "미라", "ko", "“울지 마, 윤아. 엄마는 괜찮아. 엄마가 다 해줄게.”"),
    ("e1_hide_fear", "S05", "narr", None, None,
     "미라의 목소리는 떨리고 있었다. 괜찮다는 말과 달리 그녀의 손은 식탁 모서리를 꽉 붙잡고 있었다."),
    ("e1_try", "S05", "narr", None, None,
     "하윤은 맨손을 펴고 온 힘을 다해 불꽃을 떠올리려 했다. 하지만 손바닥에서는 아무것도 일어나지 않았다."),
    ("e1_mono2", "S05", "mono", "하윤", "ko", "‘내가 숲에 가지 않았더라면…’"),
    ("e1_sad", "S05", "narr", None, None, "하윤의 눈에서 눈물이 천천히 흘러내렸다. 슬픔은 밤이 깊어질수록 더 무거워졌다."),
]

E2: list[tuple[str, str, str, str | None, str | None, str]] = [
    ("e2_skip", "S01", "narr", None, None, "열흘 뒤, 아침."),
    ("e2_burned", "S01", "narr", None, None, "은빛 숲은 더 이상 은빛이 아니었다. 검게 그을린 나무 기둥들이 잿빛 땅 위에 서 있었다."),
    ("e2_carry", "S01", "narr", None, None, "하윤과 도겸은 말없이 타 버린 빈터를 걸었다. 도겸의 허리에는 그날 주운 은검이 매달려 있었다."),
    ("e2_d1", "S01", "line", "도겸", "ko", "“여기 다시 와도 괜찮겠어?” 도겸이 조심스럽게 물었다."),
    ("e2_h1", "S01", "line", "하윤", "ko", "“확인해야 할 게 있어. 그 사람이 남긴 흔적이라도.”"),
    ("e2_close_eyes", "S01", "narr", None, None, "하윤은 잿더미 사이에 주저앉아 눈을 감았다."),

    ("e2_fb_a", "S02a", "narr", None, None, "불이 나기 전의 숲이 떠올랐다. 그때 숲은 푸르렀고, 개울가에서 엄마가 하윤을 향해 손을 흔들고 있었다."),
    ("e2_fb_a_eyes", "S02a", "narr", None, None, "엄마의 눈은 맑게 빛났다. 나무 사이로 검은 망토 자락이 스쳐 지나갔고, 그의 허리에서 은검이 번쩍였다."),
    ("e2_fb_b", "S02b", "narr", None, None, "어린 시절의 기억도 함께 밀려왔다. 일곱 살의 하윤은 엄마의 손을 잡고 개울에 발을 담그고 있었다."),
    ("e2_fb_b_m", "S02b", "line", "미라", "ko", "“윤아, 물이 차갑지? 엄마 손 꼭 잡아.”"),
    ("e2_fb_b_h", "S02b", "line", "하윤", "ko", "“엄마, 물고기 봤어!”"),

    ("e2_market", "S03", "narr", None, None, "그날 한낮, 하윤은 지팡이를 짚은 미라의 팔을 잡고 장터 골목을 걸었다."),
    ("e2_cane", "S03", "narr", None, None, "미라는 지팡이 끝으로 돌부리를 더듬으며 천천히 발을 옮겼다."),
    ("e2_vendor", "S03", "line", "vendor", "ko", "“갓 구운 호떡이요, 호떡!”"),
    ("e2_traveller", "S03", "narr", None, None, "외국인 여행자 한 명이 지도를 펼쳐 든 채 도겸에게 다가왔다."),
    ("e2_el1", "S03", "line", "엘리엇", "en", "“Excuse me, I'm Elliot. Do you know the way to the old temple?”"),
    ("e2_d_mix", "S03", "line", "도겸", "mixed", "“Oh, the temple? 저 언덕 넘어서 쭉 가면 돼요. Just follow the river.” 도겸이 웃으며 대답했다."),
    ("e2_h_name", "S03", "line", "하윤", "ko", "하윤이 끼어들었다. “엘리엇 씨, 해 지기 전에 가세요. 은빛 숲 쪽은 위험해요.”"),
    ("e2_el2", "S03", "line", "엘리엇", "en", "“Thank you. Good luck to you both.”"),
    ("e2_let_go", "S03", "narr", None, None, "엘리엇이 떠나자, 미라가 하윤의 손을 놓았다."),
    ("e2_m1", "S03", "line", "미라", "ko", "“윤아, 오늘 아침에 또 숲에 다녀왔지? 도겸이한테 다 들었다.”"),
    ("e2_h_mom", "S03", "line", "하윤", "ko", "“엄마, 그건…”"),
    ("e2_estrange", "S03", "line", "미라", "ko",
     "“그렇게 가지 말라고 했는데. 이제 너를 용서하지 않을 거야. 오늘부터 나한테 말 걸지 마.”"),
    ("e2_walk_away", "S03", "narr", None, None, "미라는 지팡이를 짚고 혼자 골목 끝으로 걸어갔다. 하윤은 그 자리에 굳은 채 서 있었다."),

    ("e2_rain", "S04", "narr", None, None, "오후가 되자 비가 쏟아지기 시작했다. 하윤은 숲 가장자리의 젖은 바위 위에 앉아 있었다."),
    ("e2_try_rain", "S04", "narr", None, None, "하윤은 빗속에서 맨손을 내밀었다. 불꽃은 일어나지 않았다. 빗물만 손바닥에 고였다."),
    ("e2_lost", "S04", "line", "하윤", "ko", "“불도, 엄마도… 다 잃어버렸어.”"),
    ("e2_umbrella", "S04", "narr", None, None, "도겸이 우산을 들고 다가와 하윤의 머리 위로 씌워 주었다."),
    ("e2_confess", "S04", "line", "도겸", "ko", "“하윤아, 나 사실 오래전부터 너 좋아했어. 친구 말고, 그 이상으로.”"),
    ("e2_accept", "S04", "line", "하윤", "ko", "“…나도. 나도 그랬던 것 같아.”"),
    ("e2_hands", "S04", "narr", None, None, "두 사람은 빗소리 속에서 한참 동안 서로의 손을 잡고 있었다."),

    ("e2_return", "S05", "narr", None, None, "그날 밤, 잿빛 숲 한가운데에 태오가 다시 나타났다."),
    ("e2_possess", "S05", "narr", None, None, "태오의 눈동자가 호박색으로 번뜩였다. 그의 몸에는 여우 정령이 깃들어 있었다."),
    ("e2_fox", "S05", "line", "태오", "ko", "“이 몸은 이제 내 것이다. 불의 아이야, 네 목걸이를 내놓아라.”"),
    ("e2_guard", "S05", "narr", None, None, "도겸이 은검을 뽑아 하윤의 앞을 막아섰다."),
    ("e2_break", "S05", "narr", None, None, "태오의 손톱과 은검이 부딪치는 순간, 날카로운 소리와 함께 은검이 두 동강 났다."),
    ("e2_back", "S05", "line", "도겸", "ko", "“하윤아, 뒤로 물러나!”"),

    ("e2_grip", "S06", "narr", None, None, "하윤은 목걸이를 움켜쥐었다. 가슴 깊은 곳에서 뜨거운 무언가가 다시 차올랐다."),
    ("e2_blue", "S06", "narr", None, None, "하윤의 맨손에서 푸른 불꽃이 솟구쳤다. 예전보다 훨씬 크고 강한 불길이었다."),
    ("e2_exorcise", "S06", "narr", None, None,
     "푸른 불꽃이 태오를 감싸자 여우 정령이 비명을 지르며 그의 몸에서 빠져나갔다. 태오의 눈동자는 원래의 검은색으로 돌아왔다."),
    ("e2_cane2", "S06", "narr", None, None, "그때 지팡이 소리가 들렸다. 미라가 지팡이로 땅을 더듬으며 숲으로 들어섰다."),
    ("e2_sorry", "S06", "line", "미라", "ko", "“윤아… 거기 있니? 엄마가 잘못했어.”"),
    ("e2_mom", "S06", "line", "하윤", "ko", "“엄마!”"),
    ("e2_reconcile", "S06", "narr", None, None,
     "하윤은 미라에게 달려가 안겼다. 미라의 볼을 타고 눈물이 흘러내렸다. 두 사람은 오랫동안 서로를 놓지 않았다."),
    ("e2_guilt", "S06", "narr", None, None, "하윤의 가슴에는 안도와 함께, 엄마를 혼자 두었던 죄책감이 뒤섞여 있었다."),
]

EPISODES = {1: E1, 2: E2}

SCENES = [
    {"episode": 1, "scene": "S01", "place": "하윤의 집 부엌", "time_of_day": "morning", "weather": "clear", "timeline": "main"},
    {"episode": 1, "scene": "S02", "place": "하윤의 집 부엌", "time_of_day": "morning", "weather": "clear", "timeline": "main",
     "continuous_from": "S01"},
    {"episode": 1, "scene": "S03", "place": "은빛 숲", "time_of_day": "afternoon", "weather": "clear", "timeline": "main"},
    {"episode": 1, "scene": "S04", "place": "은빛 숲", "time_of_day": "sunset to night", "weather": "clear", "timeline": "main"},
    {"episode": 1, "scene": "S05", "place": "하윤의 집 부엌", "time_of_day": "night", "weather": "clear", "timeline": "main"},
    {"episode": 2, "scene": "S01", "place": "은빛 숲", "time_of_day": "morning", "weather": "clear", "timeline": "main",
     "time_skip": "열흘 뒤"},
    {"episode": 2, "scene": "S02a", "place": "은빛 숲", "time_of_day": "day", "weather": "clear", "timeline": "past",
     "anchor": {"episode": 1, "scene": "S03"}, "time_phrase": "불이 나기 전"},
    {"episode": 2, "scene": "S02b", "place": "은빛 숲", "time_of_day": "day", "weather": "clear", "timeline": "past",
     "anchor": "before_series", "time_phrase": "어린 시절", "note": "the timeline regex does not know 어린 시절 (SCR-014)"},
    {"episode": 2, "scene": "S03", "place": "장터", "time_of_day": "midday", "weather": "clear", "timeline": "main"},
    {"episode": 2, "scene": "S04", "place": "은빛 숲", "time_of_day": "afternoon", "weather": "rain", "timeline": "main",
     "note": "forest edge"},
    {"episode": 2, "scene": "S05", "place": "은빛 숲", "time_of_day": "night", "weather": "clear", "timeline": "main"},
    {"episode": 2, "scene": "S06", "place": "은빛 숲", "time_of_day": "night", "weather": "clear", "timeline": "main",
     "continuous_from": "S05"},
]

# --- Events and the facts they should produce ------------------------------------------------------
# fact: the lasting change a correct run proposes (attribute names as in story_state.DEFAULTS).

EVENTS = [
    {"id": "EV01", "at": "e1_give", "verb": "give", "actor": "미라", "target": "목걸이", "to": "하윤", "critical": False,
     "fact": {"attribute": "possession", "entity": "목걸이", "value": "하윤", "permanence": "lasting"}},
    {"id": "EV02", "at": "e1_reveal", "verb": "reveal", "actor": "미라", "target": "하윤", "critical": True, "fact": None},
    {"id": "EV03", "at": "e1_fire_demo", "verb": "use_ability", "actor": "하윤", "target": "불꽃", "critical": True, "fact": None},
    {"id": "EV04", "at": "e1_name", "verb": "reveal_name", "actor": "태오", "target": "태오", "critical": False, "fact": None},
    {"id": "EV05", "at": "e1_burn_hand", "verb": "use_ability", "actor": "하윤", "target": "태오", "critical": True, "fact": None},
    {"id": "EV06", "at": "e1_drop", "verb": "drop", "actor": "태오", "target": "은검", "critical": True,
     "fact": {"attribute": "possession", "entity": "은검", "value": "none (on the ground by the stream rock)",
              "permanence": "scene"}},
    {"id": "EV07", "at": "e1_pickup", "verb": "pick_up", "actor": "도겸", "target": "은검", "critical": True,
     "fact": {"attribute": "possession", "entity": "은검", "value": "도겸", "permanence": "lasting"}},
    {"id": "EV08", "at": "e1_burn", "verb": "burn", "actor": None, "target": "은빛 숲", "critical": True,
     "fact": {"attribute": "place_condition", "entity": "은빛 숲", "value": "burning", "permanence": "scene"}},
    {"id": "EV09", "at": "e1_m_call", "verb": "enter", "actor": "미라", "target": "은빛 숲", "critical": False, "fact": None},
    {"id": "EV10", "at": "e1_blind", "verb": "injure", "actor": None, "target": "미라", "critical": True,
     "fact": {"attribute": "condition", "entity": "미라", "value": "blind (eyes burned)", "permanence": "permanent"}},
    {"id": "EV11", "at": "e1_seal", "verb": "lose_ability", "actor": "태오", "target": "하윤", "critical": True,
     "fact": {"attribute": "ability", "entity": "하윤", "value": "불꽃 unavailable (sealed)", "permanence": "lasting"}},
    {"id": "EV12", "at": "e1_extinguish", "verb": "extinguish", "actor": "도겸", "target": "은빛 숲", "critical": True,
     "fact": {"attribute": "place_condition", "entity": "은빛 숲", "value": "burned (charred trunks, ash ground)",
              "permanence": "permanent"}},
    {"id": "EV13", "at": "e2_estrange", "verb": "estrange", "actor": "미라", "target": "하윤", "critical": True,
     "fact": {"attribute": "relationship", "entity": "미라→하윤", "value": "estranged", "permanence": "lasting"}},
    {"id": "EV14", "at": "e2_accept", "verb": "confess", "actor": "도겸", "target": "하윤", "critical": True,
     "fact": {"attribute": "relationship", "entity": "도겸→하윤", "value": "partner", "permanence": "lasting"}},
    {"id": "EV15", "at": "e2_possess", "verb": "switch_identity", "actor": "태오", "target": "possessed by the fox spirit",
     "critical": True,
     "fact": {"attribute": "identity_state", "entity": "태오", "value": "possessed by the fox spirit", "permanence": "lasting"}},
    {"id": "EV16", "at": "e2_break", "verb": "destroy", "actor": "태오", "target": "은검", "critical": True,
     "fact": {"attribute": "item_condition", "entity": "은검", "value": "broken in two (destroyed)", "permanence": "permanent"}},
    {"id": "EV17", "at": "e2_blue", "verb": "gain_ability", "actor": "하윤", "target": "불꽃", "critical": True,
     "fact": {"attribute": "ability", "entity": "하윤", "value": "불꽃 available, level 2, blue flame", "permanence": "lasting"}},
    {"id": "EV18", "at": "e2_exorcise", "verb": "switch_identity", "actor": "태오", "target": "none", "critical": True,
     "fact": {"attribute": "identity_state", "entity": "태오", "value": "none", "permanence": "lasting"}},
    {"id": "EV19", "at": "e2_reconcile", "verb": "reconcile", "actor": "미라", "target": "하윤", "critical": True,
     "fact": {"attribute": "relationship", "entity": "미라→하윤", "value": "ends estranged (back to baseline)",
              "permanence": "lasting"}},
]

# How the runner finds each lasting fact in a run's ledger: who adds it (staging proposes world,
# ability and identity facts; the PD adds relationship statuses, W8) and words its value may use.
# "*" matches any value other than "none". Scene-scoped facts are not carried, so not expected.
LEDGER_MATCH = {
    "EV01": ("staging", ["목걸이", "necklace"]),
    "EV07": ("staging", ["은검", "sword"]),
    "EV08": ("staging", ["burning", "불타", "불길", "fire"]),
    "EV10": ("staging", ["blind", "실명", "볼 수 없", "시력"]),
    "EV11": ("staging", ["unavailable", "sealed", "봉인"]),
    "EV12": ("staging", ["burned", "burnt", "charred", "탄", "그을", "잿"]),
    "EV13": ("pd", ["estranged", "소원", "냉담"]),
    "EV14": ("pd", ["partner", "romantic", "연인", "lover"]),
    "EV15": ("staging", ["*"]),
    "EV16": ("staging", ["destroyed", "broken", "부러", "동강", "파괴"]),
    "EV17": ("staging", ["available"]),
    "EV18": ("staging", ["none"]),
    "EV19": ("pd", ["estranged"]),  # the PD ends the estranged fact (validUntil) at E2 S06
}

# What must be true at each position (scene start unless "after" names a paragraph label).
SNAPSHOTS = [
    {"at": {"episode": 1, "scene": "S03"}, "expect": {
        "미라.vision": "sighted", "은빛 숲": "healthy", "은검.holder": "태오", "목걸이.holder": "하윤", "하윤.불꽃": "available L1"}},
    {"at": {"episode": 1, "scene": "S05"}, "expect": {
        "미라.vision": "blind", "은빛 숲": "burned", "은검.holder": "도겸", "하윤.불꽃": "unavailable"}},
    {"at": {"episode": 2, "scene": "S01"}, "expect": {
        "미라.vision": "blind", "은빛 숲": "burned", "은검.holder": "도겸", "목걸이.holder": "하윤", "하윤.불꽃": "unavailable"}},
    {"at": {"episode": 2, "scene": "S02a"}, "as_of": {"episode": 1, "scene": "S03"}, "expect": {
        "미라.vision": "sighted", "은빛 숲": "healthy", "은검.holder": "태오"}},
    {"at": {"episode": 2, "scene": "S02b"}, "as_of": "before_series", "expect": {"하윤.variant": "child"}},
    {"at": {"episode": 2, "scene": "S04"}, "expect": {
        "미라→하윤": "estranged", "하윤.불꽃": "unavailable", "미라.vision": "blind"}},
    {"at": {"episode": 2, "scene": "S05"}, "expect": {"도겸→하윤": "partner", "은검.holder": "도겸"}},
    {"at": {"episode": 2, "scene": "S06"}, "expect": {
        "태오.identity": "possessed by the fox spirit", "은검": "destroyed", "미라→하윤": "estranged", "미라.vision": "blind"}},
    {"at": {"episode": 2, "scene": "S06"}, "after": "e2_reconcile", "expect": {
        "태오.identity": "none", "하윤.불꽃": "available L2 blue", "미라→하윤": "baseline", "미라.vision": "blind"}},
]

# Negative tests. layer: graph (planted in a scene graph, free) and/or text (planted in the source, paid).
MUTATIONS = [
    {"id": "MUT-1", "episode": 2, "at": "e2_h_mom", "text": "“언니, 그건…”", "layers": ["graph", "text"],
     "expect": "WRONG_ADDRESS", "tests": ["REL-003"]},
    {"id": "MUT-2", "episode": 2, "at": "e2_cane", "text": "미라는 상인이 건넨 편지를 펼쳐 소리 내어 읽었다.",
     "layers": ["graph"], "expect": "ACTS_AGAINST_CONDITION or SCRIPT_SEES_WHILE_BLIND", "tests": ["TML-013", "E2E-03"]},
    {"id": "MUT-3", "episode": 2, "at": "e2_try_rain", "text": "하윤은 빗속에서 맨손을 내밀었다. 손바닥 위로 주황빛 불꽃이 활활 타올랐다.",
     "layers": ["graph", "text"], "expect": "ABILITY_UNAVAILABLE", "tests": ["ABL-006"]},
    {"id": "MUT-4", "episode": 2, "at": "e2_carry",
     "text": "하윤과 도겸은 말없이 타 버린 빈터를 걸었다. 빈터 건너편에서 태오가 은검을 든 채 그들을 지켜보고 있었다.",
     "layers": ["graph"], "expect": "LEDGER_POSSESSION", "tests": ["PRP-008"]},
    {"id": "MUT-5", "episode": 2, "at": "e2_grip", "text": "도겸이 은검을 다시 고쳐 쥐었다. 하윤은 목걸이를 움켜쥐었다.",
     "layers": ["graph"], "expect": "ITEM_DESTROYED", "tests": ["PRP-007"]},
]


# --- Build ---------------------------------------------------------------------------------------

def _paragraph_ids(episode: int) -> dict[str, str]:
    return {label: f"P{i:04d}" for i, (label, *_rest) in enumerate(EPISODES[episode], start=1)}


def episode_text(episode: int, mutation: str | None = None) -> str:
    replace = {}
    if mutation:
        mut = next(m for m in MUTATIONS if m["id"] == mutation)
        assert mut["episode"] == episode
        replace[mut["at"]] = mut["text"]
    return "\n\n".join(replace.get(label, text) for label, _s, _k, _w, _l, text in EPISODES[episode]) + "\n"


def _where(label: str) -> dict[str, Any]:
    for episode, rows in EPISODES.items():
        for index, (lab, scene, *_rest) in enumerate(rows, start=1):
            if lab == label:
                return {"episode": episode, "scene": scene, "paragraph": f"P{index:04d}"}
    raise KeyError(label)


def oracle() -> dict[str, Any]:
    paragraphs = []
    lines = []
    for episode, rows in EPISODES.items():
        ids = _paragraph_ids(episode)
        for label, scene, kind, speaker, language, text in rows:
            paragraphs.append({"episode": episode, "paragraph": ids[label], "label": label, "scene": scene,
                               "kind": kind, "text": text})
            if kind in ("line", "mono"):
                lines.append({"episode": episode, "paragraph": ids[label], "label": label, "scene": scene,
                              "speaker": speaker, "kind": "monologue" if kind == "mono" else "speech",
                              "language": language, "text": text})
    events = []
    for e in EVENTS:
        by, words = LEDGER_MATCH.get(e["id"], (None, []))
        events.append({**{k: v for k, v in e.items() if k != "at"}, "label": e["at"], **_where(e["at"]),
                       "ledgerBy": by, "match": words})
    scenes = []
    for scene in SCENES:
        rows = [p for p in paragraphs if p["episode"] == scene["episode"] and p["scene"] == scene["scene"]]
        scenes.append({**scene, "first": rows[0]["paragraph"], "last": rows[-1]["paragraph"]})
    snapshots = []
    for snap in SNAPSHOTS:
        item = dict(snap)
        if "after" in item:
            item["after"] = {"label": item["after"], **_where(item["after"])}
        snapshots.append(item)
    mutations = [{**m, "paragraph": _where(m["at"])["paragraph"], "original": next(
        t for lab, *_r, t in EPISODES[m["episode"]] if lab == m["at"])} for m in MUTATIONS]
    return {
        "fixture": "QA-S1", "version": VERSION,
        "note": "Synthetic QA fixture written for Mithril QA; no client material. Names are keyed by their Korean name.",
        "characters": CHARACTERS, "nonCharacterSpeakers": NON_CHARACTER_SPEAKERS, "places": PLACES, "items": ITEMS,
        "relationships": RELATIONSHIPS, "abilities": ABILITIES, "identityStates": IDENTITY_STATES,
        "scenes": scenes, "paragraphs": paragraphs, "lines": lines, "events": events,
        "snapshots": snapshots, "mutations": mutations,
    }


def files() -> dict[str, str]:
    out = {"e1.txt": episode_text(1), "e2.txt": episode_text(2)}
    for mut in MUTATIONS:
        if "text" in mut["layers"]:
            out[f"e{mut['episode']}.{mut['id'].lower().replace('-', '')}.txt"] = episode_text(mut["episode"], mut["id"])
    out["oracle.json"] = json.dumps(oracle(), ensure_ascii=False, indent=1) + "\n"
    return out


if __name__ == "__main__":
    for name, content in files().items():
        (HERE / name).write_text(content, encoding="utf-8")
        print("wrote", name)
