"""Step 4 text checks: the two-pictures detector (advice only), the brief's text policy, cut-off text.

The shot texts are copied from the four Option A replies and the recorded 2026-11-20 production reply
(docs/audit/step4-direction-testing), so each finding stays pinned to the case that showed it. The detector was tuned on
those texts; on later plans it named none of the cuts blind evaluators saw (STEP4_FINAL_QUALITY_REPORT.md), so it is
advice and never a check error. Pure: no provider, no Firestore.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_direction, rc3_workflow
from app.core import rc3_direction_reading as rd

NARIN, EUNHO = "C_NARIN_PRESENT", "C_EUNHO_PRESENT"
SCRIPT = {"scenes": [{"scene_id": "S03_ENCOUNTER", "beats": [
    {"beat_id": "S03_B05", "kind": "dialogue", "actor_refs": [EUNHO], "text": "약속대로 돌아왔어. 널 내 신부로 맞으려고."},
    {"beat_id": "S03_B06", "kind": "reaction", "actor_refs": [NARIN], "text": "나린이 충격으로 하얗게 굳어버린다."},
]}]}
BRIEF = {"text_policy": {"overlays": [], "scene_text": []}}


def _shot(shot_id, beats, composition, camera, focus="인물의 얼굴.", acting=None, audio="은호의 대사만 들린다."):
    return {
        "shot_id": shot_id, "scene_id": "S03_ENCOUNTER", "primary_beat_ids": list(beats), "purpose": "공개한다.",
        "entry_state": "문 앞.", "exit_state": "문 앞.", "camera_movement": camera, "focus": focus,
        "composition": composition, "acting": acting or [], "audio_intent": audio, "asset_ids": [], "preset_refs": [],
    }


# ON-2's s03_03: the reveal plan copied into one clip (two framings under a fixed camera).
ON_2_S03_03 = _shot(
    "s03_03", ["S03_B05", "S03_B06"],
    "먼저 은호를 살짝 아래에서 위로 올려다보는 샷. 그는 부드럽게 미소 짓고 있다. 이어서, 눈을 동그랗게 뜨고 입을 살짝 "
    "벌린 채 완전히 굳어버린 나린의 얼굴을 정면에서 잡는다.",
    "고정된 카메라. 은호의 샷과 나린의 샷을 번갈아 보여준다.",
    "먼저 은호의 얼굴에, 다음 컷에서는 나린의 얼굴에 초점을 맞춘다.",
    acting=[{"actor_ref": EUNHO, "beat_id": "S03_B05", "instruction": "부드럽게 미소 지으며 말한다."},
            {"actor_ref": NARIN, "beat_id": "S03_B06", "instruction": "완전히 굳는다."}],
)
# ON-1's S03_SH10: the reveal in one over-the-shoulder framing, the listener's reaction in the same frame.
ON_1_S03_SH10 = _shot(
    "S03_SH10", ["S03_B05", "S03_B06"],
    "은호의 어깨 너머로 나린의 얼굴을 보여주는 샷. 은호가 대사를 하는 동안, 넋을 놓고 있던 나린의 표정이 점차 믿을 수 "
    "없다는 충격과 경악으로 변해간다. 눈이 최대로 커지고, 입이 벌어진 채로 굳어버린다.",
    "고정된 카메라.",
    "은호의 대사에 반응하는 나린의 얼굴.",
    acting=[{"actor_ref": EUNHO, "beat_id": "S03_B05", "instruction": "차분하게 말한다."},
            {"actor_ref": NARIN, "beat_id": "S03_B06", "instruction": "표정이 충격으로 굳는다."}],
)


# --------------------------------------------------------------------------- two pictures in one clip (advice only)

# (composition, camera, focus) the old detector missed in Option A (OFF-2), plus phrasings with the same meaning.
MISSED = {
    "에 이어 (OFF-2 SH05)": (
        "클로즈업. 어린 나린이 고개를 끄덕이는 모습에 이어, 두 아이의 작은 손이 화면을 채우고 새끼손가락을 굳게 거는 "
        "모습을 보여준다. 배경으로 햇살이 반짝인다.", "고정.", "단단히 걸린 두 아이의 새끼손가락."),
    "2인 샷 then close-up, fixed (OFF-2 SH11)": (
        "두 사람을 함께 담는 2인 샷. 백은호가 말을 이어가고, '자격'이라는 단어가 나오는 순간 나린의 얼굴을 "
        "클로즈업한다. 그녀의 눈이 커지며 흔들리는 모습을 보여준다.", "고정.",
        "백은호의 입에서 '자격'이라는 단어가 나올 때, 나린의 눈을 클로즈업한다."),
    "교차시킨다 (OFF-2 SH12)": (
        "로우 앵글 샷. 나린이 정신을 차리고 문을 세게 닫으려 한다.",
        "카메라를 낮춰 문틈으로 들어온 발과 이를 보고 겁에 질린 나린의 얼굴을 빠르게 교차시킨다.",
        "문을 닫으려는 나린의 손과, 문틈을 막는 백은호의 발."),
    "a framing change with no cut word": (
        "은호의 얼굴을 보여준 뒤 나린의 얼굴을 클로즈업으로 잡는다.", "고정된 카메라.", "나린의 얼굴."),
    "the picture moves to another subject, fixed camera": (
        "은호가 말한다. 화면이 은호에게서 나린에게로 넘어간다.", "고정.", "두 사람."),
    "a fixed two-shot that ends on a close-up": (
        "투샷으로 시작해 나린의 클로즈업으로 끝난다.", "고정된 카메라.", "나린."),
    "an inserted reaction shot": (
        "은호가 말하고, 나린의 반응 샷을 붙인다.", "고정.", "두 사람."),
    "an insert cut": (
        "책상 위 시계의 인서트 컷과 나린의 얼굴.", "고정.", "시계."),
}
# Shots that are one framing and must stay unflagged.
ONE_FRAMING = {
    "push-in that ends on a close-up": (
        "미디엄 샷에서 시작해 카메라가 천천히 다가가 나린의 얼굴을 클로즈업으로 담는다.", "천천히 푸시 인.", "나린의 눈."),
    "ON-1 S03_SH10 over-the-shoulder": (ON_1_S03_SH10["composition"], "고정된 카메라.", ON_1_S03_SH10["focus"]),
    "ON-1 S03_SH09 POV tilt": (
        "나린의 시점 샷(POV). 부딪힌 가슴팍에서부터 짜증스럽게 고개를 들어 올리면, 완벽한 조각상 같은 은호의 얼굴이 "
        "화면에 가득 찬다.", "나린이 고개를 드는 움직임을 따라 아래에서 위로 느리게 틸트 업(Tilt up)한다.",
        "나린의 시선을 따라 드러나는 은호의 얼굴."),
    "ON-2 s03_02 rack focus during a tilt": (
        "나린의 1인칭 시점. 문이 열리자마자 눈앞의 단단한 가슴팍에 부딪힌다. 짜증스럽게 고개를 들면, 시선 끝에 "
        "비현실적으로 잘생긴 은호의 얼굴이 들어온다.",
        "문을 활짝 열자마자 앞으로 부딪히며 흔들린 후, 천천히 위로 틸트 업하여 은호의 얼굴을 확인한다.",
        "처음에는 문손잡이에, 부딪힌 후에는 은호의 가슴팍에, 틸트 업 하면서 그의 얼굴로 초점이 이동한다."),
    "ON-1 S04_SH12 extreme close-up": (
        "나린의 눈을 화면 가득 담는다. '자격'이라는 단어가 들리는 순간 그녀의 동공이 크게 확장된다.", "고정된 카메라.",
        "크게 뜨이는 나린의 눈."),
    "OFF-2 SH13 close-up": (
        "클로즈업. 문틈 사이로 보이는 백은호의 얼굴. 이전의 부드러운 표정은 사라진다.", "고정.", "경고를 하는 백은호의 진지한 눈빛."),
    "crossing glances are not a cross-cut": (
        "미디엄 샷. 두 사람의 시선이 교차하며 정적이 흐른다.", "고정.", "두 사람의 눈."),
    "an intersection is not a cross-cut": (
        "와이드 샷. 교차로에서 나린이 신호를 기다린다.", "고정.", "나린."),
    "continuing to speak is not 'then'": (
        "미디엄 샷. 백은호가 말을 이어간다.", "고정.", "백은호."),
    "one size, fixed": ("미디엄 샷. 나린이 문 앞에 서 있다.", "고정.", "나린."),
}


@pytest.mark.parametrize("composition, camera, focus", list(MISSED.values()), ids=list(MISSED))
def test_the_phrasings_option_a_showed_are_caught(composition, camera, focus):
    shot = {"shot_id": "X", "composition": composition, "camera_movement": camera, "focus": focus}
    assert rd.framing_break(shot)


@pytest.mark.parametrize("composition, camera, focus", list(ONE_FRAMING.values()), ids=list(ONE_FRAMING))
def test_one_framing_stays_unflagged(composition, camera, focus):
    shot = {"shot_id": "X", "composition": composition, "camera_movement": camera, "focus": focus}
    assert not rd.framing_break(shot)


def test_the_on_2_reveal_shot_is_still_caught_as_advice_and_never_as_a_check_error():
    assert rd.framing_breaks({"shots": [ON_2_S03_03, ON_1_S03_SH10]}) == ["s03_03"]
    assert rd.shot_rule_codes({"shots": [ON_2_S03_03]}, BRIEF, SCRIPT) == []


# Sentences the first version wrongly flagged (found by attacking it, 2026-11-25).
@pytest.mark.parametrize(
    "composition",
    [
        "미디엄 샷. 나린이 문을 연다. 이어서 은호가 나린의 손목을 잡는다.",
        "와이드 샷. 구름이 걷힌 이후 햇살이 마당을 비춘다.",
        "풀 샷. 은호가 돌아선다. 카메라는 그의 등을 클로즈업에 가깝게 담지 않고 거리를 둔다.",
        "클로즈업. 편지를 쥔 손. 감정이 분노로 전환된다.",
        "미디엄 샷. 두 사람의 대화가 번갈아 이어진다.",
        "미디엄 샷. 나린과 은호의 시선이 번갈아 문을 향한다.",
        "와이드 샷. 다음 컷을 예고하는 정적.",
        "클로즈업. 끝난 뒤의 침묵 속에서 나린이 은호의 손을 잡아 준다.",
    ],
)
def test_ordinary_action_is_not_two_pictures(composition):
    assert not rd.framing_break({"composition": composition, "camera_movement": "고정.", "focus": "두 사람"})


@pytest.mark.parametrize(
    "composition, camera",
    [
        ("먼저 시계를 보여주고, 나린의 얼굴로 넘어간다.", "고정."),
        ("화면 분할로 은호와 나린을 동시에 보여준다.", "고정."),
        ("은호의 클로즈업 후 나린의 리액션 컷.", "고정."),
        ("은호 쪽에서 나린 쪽으로 컷한다.", "고정."),
        ("샷/리버스 샷으로 대화를 담는다.", "고정."),
        ("짧은 장면들을 빠르게 나열한다.", "핸드헬드."),
        ("옷을 입고 세수하고 가방을 챙기는 모습을 속도감 있게 이어 붙인다.", "빠른 편집."),
    ],
)
def test_more_phrasings_of_two_pictures_are_named(composition, camera):
    assert rd.framing_break({"composition": composition, "camera_movement": camera, "focus": "두 사람"})


# --------------------------------------------------------------------------- F3: the text policy

OFF_1_SHOT_01 = (
    "정적인 와이드 샷. 검은 배경 중앙에 청룡, 백호, 주작, 현무의 수묵화 이미지가 하나씩 나타났다가 사라진다. 화면 하단에 "
    "명조체 자막으로 “태초에 4방을 수호하는 방위신이 있었으나, 그들의 싸움으로 세상이 피폐해졌다.”라는 문장이 나타난다."
)
ON_1_S01_SH01 = (
    "검은 배경 중앙에 수묵화 스타일의 사방신이 차례로 나타났다가 사라진다. 화면 하단에 “태초에 4방을 수호하는 방위신이 "
    "있었으나, 그들의 싸움으로 세상이 피폐해졌다.”라는 텍스트가 명조체로 나타난다."
)
OFF_1_SHOT_02 = (
    "하이 앵글 샷. 상제의 손이 나타난다. 화면 하단에 “이에 상제가 백년에 한 번 '사방신의 수호자'를 탄생시켰으니, 그 "
    "수호자를 차지하는 가문이 사방신의 우두머리가 될 것이다.”라는 문장이 나타난다."
)
PROD_S01_SH01 = "와이드 샷. 사방신의 수묵화가 번진다. 나레이션(화면 문구로 처리)."
TEXT_SCRIPT = {"scenes": [{"scene_id": "S01", "beats": [
    {"beat_id": "S01_B02", "actor_refs": [], "text": "“태초에 4방을 수호하는 방위신이 있었으나, 그들의 싸움으로 세상이 피폐해졌다.”"},
    {"beat_id": "S01_B05", "actor_refs": [], "text": "문에는 '출입 금지'라고 적힌 팻말이 걸려 있다."},
]}]}


def _text_shot(composition, *, audio="음악.", acting=None):
    return {"shot_id": "T1", "scene_id": "S01", "primary_beat_ids": [], "purpose": "보여준다.", "entry_state": "a.",
            "exit_state": "b.", "camera_movement": "고정.", "focus": "화면 중앙.", "composition": composition,
            "acting": acting or [], "audio_intent": audio}


def _breaks(composition, policy=None, **kwargs):
    brief = {"text_policy": policy if policy is not None else {"overlays": [], "scene_text": []}}
    return rd.text_policy_breaks({"shots": [_text_shot(composition, **kwargs)]}, brief, TEXT_SCRIPT)


@pytest.mark.parametrize(
    "composition",
    [OFF_1_SHOT_01, ON_1_S01_SH01, OFF_1_SHOT_02, PROD_S01_SH01,
     "은호의 머리 위에 말풍선이 뜬다.", "문이 닫히며 '쾅'이라는 효과음 글자가 크게 나타난다.",
     "검은 화면에 제목 카드: 사방신.", "A title card reads the episode name.", "Subtitles show the narration."],
    ids=["OFF-1 subtitle", "ON-1 text", "OFF-1 sentence appears", "PROD on-screen phrase", "speech bubble",
         "sound-effect lettering", "title card", "English title card", "English subtitles"],
)
def test_text_over_the_picture_breaks_an_empty_overlay_policy(composition):
    assert _breaks(composition) == ["T1"]


@pytest.mark.parametrize(
    "composition",
    ["와이드 샷. 사방신의 수묵화가 번진다. 자막 없이 그림과 음악으로만 전달한다.",
     "미디엄 샷. '자격'이라는 단어가 나오는 순간 나린의 눈이 흔들린다.",
     "와이드 샷. 검은 화면 위로 수묵화 이미지가 차례로 나타났다 사라진다.",
     "클로즈업. 문에 걸린 '출입 금지'라고 적힌 팻말.",
     "Wide shot, no captions, only music."],
    ids=["no subtitles", "a spoken word in quotes", "images appear (not text)", "written text from the script",
         "English no captions"],
)
def test_allowed_or_unrelated_text_is_not_flagged(composition):
    assert _breaks(composition) == []


def test_written_words_the_script_does_not_have_break_the_policy_unless_allowed():
    composition = "와이드 샷. '위험'이라고 적힌 간판이 흔들린다."
    assert _breaks(composition) == ["T1"]
    assert _breaks(composition, {"overlays": [], "scene_text": [{"text": "위험"}]}) == []
    assert _breaks(composition, {"overlays": [], "scene_text": ["위험"]}) == []


def test_allowed_overlays_allow_their_own_words_only():
    policy = {"overlays": [{"text": "며칠 뒤"}], "scene_text": []}
    assert _breaks("와이드 샷. 화면 하단에 '며칠 뒤' 자막.", policy) == []
    assert _breaks("와이드 샷. 화면 하단에 '다음 날' 자막.", policy) == ["T1"]
    assert _breaks("와이드 샷. 시간 경과를 알리는 자막.", policy) == []  # no words named: the PD reads it


def test_every_text_field_and_acting_is_read():
    assert _breaks("미디엄 샷.", audio="텍스트가 나타날 때 미세한 효과음.") == ["T1"]
    acting = [{"actor_ref": "P1", "beat_id": "B1", "instruction": "자막으로 속마음이 뜬다."}]
    assert _breaks("미디엄 샷.", acting=acting) == ["T1"]


def test_no_text_policy_means_no_check():
    direction = {"shots": [_text_shot(OFF_1_SHOT_01)]}
    assert rd.text_policy_breaks(direction, {}, TEXT_SCRIPT) == []
    assert rd.text_policy_breaks(direction, None, TEXT_SCRIPT) == []


def test_the_text_policy_is_a_check_error_of_a_marked_direction_only(monkeypatch):
    monkeypatch.setattr(rc3_direction.contracts, "check_direction", lambda *_a, **_k: [])
    direction = {"shots": [_text_shot(OFF_1_SHOT_01)]}
    brief = {"text_policy": {"overlays": [], "scene_text": []}}
    assert rc3_direction.run_check_direction(direction, TEXT_SCRIPT, []) == []
    assert rc3_direction.run_check_direction(direction, TEXT_SCRIPT, [], shot_rules=True, brief=brief) == [
        "SHOT_TEXT_POLICY:T1"
    ]


def test_the_text_policy_code_can_be_edited_overridden_or_rerun():
    assert rc3_workflow.repairs_for("SHOT_TEXT_POLICY:T1") == (rc3_workflow.EDIT, rc3_workflow.OVERRIDE, rc3_workflow.RERUN)
    assert rc3_workflow.overridable("SHOT_TEXT_POLICY:T1")


@pytest.mark.parametrize(
    "composition",
    ["와이드 샷. 텍스트나 자막은 사용하지 않는다.", "와이드 샷. 자막은 사용하지 말 것.", "클로즈업. 휴대폰 화면의 텍스트 메시지.",
     "미디엄 샷. 글자가 보이지 않는 간판.", "디지털 시계가 07:58을 표시한다."],
)
def test_denied_or_in_story_text_is_not_flagged(composition):
    assert _breaks(composition) == []


@pytest.mark.parametrize(
    "composition",
    ["검은 화면에 흰 글씨로 '태초에…'", "타이틀 로고가 떠오른다.", "화면 중앙에 “태초에 방위신이 있었으나”가 나타난다.",
     "내레이션 문장이 화면에 새겨진다.", "시간을 알리는 표기가 뜬다."],
)
def test_more_ways_to_write_on_the_picture_are_flagged(composition):
    assert _breaks(composition) == ["T1"]


def test_shot_rule_codes_order_text_then_budget():
    shots = [{**_text_shot(OFF_1_SHOT_01), "shot_id": "A"}, {**_text_shot("미디엄 샷. 다음 컷은 나린의 얼굴."), "shot_id": "B"}]
    brief = {"target_duration_sec": 60, "text_policy": {"overlays": [], "scene_text": []}}
    assert rd.shot_rule_codes({"shots": shots}, brief, TEXT_SCRIPT) == ["SHOT_TEXT_POLICY:A", "SHOT_BUDGET"]


# --------------------------------------------------------------------------- F4: cut-off text (advice only)


@pytest.mark.parametrize(
    "text",
    ["꿈속 어린 은호의 ", "꿈속 어린 은호의", "배경 음악과 효과음,", "“태초에 4방을 수호하는", "은호의 목소리가 울리며 하고",
     "Soft music and"],
    ids=["ON-1 S04_SH12 as written", "dangling genitive", "trailing comma", "unclosed quote", "dangling connective",
         "English dangling and"],
)
def test_cut_off_text_is_recognized(text):
    assert rd.looks_cut_off(text)


@pytest.mark.parametrize(
    "text",
    ["고정.", "고정된 카메라", "음향 효과", "눈빛에 살의.", "크게 뜨이는 나린의 눈.", "정적", "“약속대로 돌아왔어.”", "", None,
     "(짧은 시간 경과) 나린이 달려간다."],
)
def test_short_or_complete_text_is_not_cut_off(text):
    assert not rd.looks_cut_off(text)


def test_cut_off_advice_names_the_shot_and_fields():
    shot = _shot("S04_SH12", ["S03_B06"], "나린의 눈을 화면 가득 담는다.", "고정된 카메라.", audio="꿈속 어린 은호의 ",
                 acting=[{"actor_ref": NARIN, "beat_id": "S03_B06", "instruction": "눈을 크게 뜨며"}])
    assert rd.cut_off_advice({"shots": [shot, ON_1_S03_SH10]}) == [
        {"code": "TEXT_CUT_OFF", "ref": "S04_SH12", "detail": ["audio_intent", "acting"]}
    ]


def test_cut_off_text_is_never_a_check_error():
    shot = _shot("s03_05", ["S03_B05"], "오버 더 숄더. 나린의 얼굴.", "고정.", audio="꿈속 어린 은호의 ")
    assert rd.cut_off_advice({"shots": [shot]}) == [{"code": "TEXT_CUT_OFF", "ref": "s03_05", "detail": ["audio_intent"]}]
    assert rd.shot_rule_codes({"shots": [shot]}, BRIEF, SCRIPT) == []


def test_a_pd_edit_without_final_punctuation_is_never_refused_for_it():
    # The edit route recomputes run_check_direction only; cut-off text is not part of it.
    shot = copy.deepcopy(ON_1_S03_SH10)
    shot["camera_movement"] = "고정된 카메라"
    assert rd.shot_rule_codes({"shots": [shot]}, BRIEF, SCRIPT) == []
