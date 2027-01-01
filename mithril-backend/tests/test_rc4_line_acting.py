"""rc4_line_acting (owner, 2026-12-31): each line is voiced as its own approved acting note says. Off: byte-identical."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc4_line_acting as la
from app.workers.handlers import rc3_lipsync, rc4_voice_after
from tests import test_rc4_mouth_voice as mouths
from tests.test_rc3_clip_stamped_state import _voice_stubs
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_transitions import doc_for

pytestmark = pytest.mark.rc4_audio


@pytest.mark.parametrize(("note", "read"), [
    ("입술을 살짝 벌린 채 낮은 목소리로 조용히 중얼거린다.", {"manners": ["low voice"], "loudness": "mutter"}),
    ("차분하고 확고한 어조로 천천히 입을 연다.", {"feelings": ["calm", "firm"], "pace": "slow"}),
    ("목소리가 살짝 떨리면서도 턱을 당기고 날카롭게 소리친다.",
     {"manners": ["voice trembling slightly", "sharply"], "loudness": "shout"}),
    ("숨을 몰아쉬며 따지듯 빠른 말투로 쏘아붙인다.",
     {"feelings": ["indignant"], "manners": ["sharply"], "pace": "fast", "breath": True}),
    ('Rests her hand over the fist and speaks softly: "Shout it!"', {"loudness": "soft"}),
    ("Lift your gaze to Winifred and say quietly, firmly: \"We open at six.\"", {"feelings": ["firm"], "loudness": "soft"}),
    ("Lunges off the steps, shouting hoarsely.", {"manners": ["hoarse"], "loudness": "shout"}),
])
def test_a_note_is_read_in_korean_and_english(note, read):
    assert la.read_note(note) == [read]


@pytest.mark.parametrize("note", [
    None, "", "plays the moment as the text says",
    "천천히 돌아서며 부드럽게 손을 내민다.",                    # the body is slow and gentle, not the voice
    "떨리는 손으로 문을 잡고 말한다.",                          # the hand trembles
    "\"차분하게 속삭여!\"라고 말한다.",                         # the words of the line itself
    "비명을 삼키며 물러선다.",                                  # a scream held back
])
def test_what_is_not_about_the_voice_is_left_out(note):
    assert la.read_note(note) == []


def test_what_a_note_denies_is_left_out():
    assert la.read_note("동요 없이 목소리를 높이지 않고 단호하게 말한다.") == [{"feelings": ["firm"]}]
    assert la.read_note("Says it firmly, without shouting.") == [{"feelings": ["firm"]}]


@pytest.mark.parametrize("note,read", [
    ("화가에게 부드럽게 말한다", {"feelings": ["gently"]}), ("화가 풀린 목소리로 말한다", None), ("화가 잔뜩 난 목소리로 말한다", {"feelings": ["angry"]}),
    ("숨이 가라앉은 뒤 차분히 말한다", {"feelings": ["calm"]}), ("거친 숨을 고르고 차분한 목소리로 말한다", {"feelings": ["calm"]}),
    ("숨이 차서 말한다", {"breath": True}), ("Speaks even louder.", {"loudness": "loud"}), ("Speaks in an even voice.", {"feelings": ["calm"]}),
    ("슬픔에 잠긴 목소리로 말한다", {"feelings": ["sad"]}), ("잠긴 목소리로 말한다", {"manners": ["hoarse"]}), ("화난 듯 끝까지 말한다", {"feelings": ["angry"]}),
    ("안전한 곳으로 빠르게 달려간다", None), ("양말을 천천히 벗는다", None), ("컵을 천천히 건네며 웃는다", None),
    ("Speaks in a sad voice.", {"feelings": ["sad"]}), ("놀란 목소리로 묻는다", {"feelings": ["surprised"]}), ("걱정스러운 목소리로 묻는다", {"feelings": ["worried"]}),
    ("Asks in a weary voice.", {"feelings": ["tired"]}), ("불안정한 목소리로 말한다", None),
    ("바깥에서 성난 목소리가 들리자 재빨리 엎드린다", None)])  # somebody else's voice
def test_a_word_is_read_for_what_it_says_there(note, read):
    # Independent review, 2027-01-01.
    assert la.read_note(note) == ([read] if read else [])


def test_a_stutter_stays_in_one_piece():
    assert la.segments_of("무, 무슨 짓이에요?!", True) == ["무, 무슨 짓이에요?!"]
    assert len(la.segments_of("이거 놔요! 신고할 거예요!", True)) == 2


# --- a whole take ---------------------------------------------------------------------------------------------------


def _doc(acting=(), beats=("B1", "B2"), shots=None, **performance):
    graph = staging_reply("SC1", ("SH1", "SH2", "SH3", "SH4"))
    for shot in graph["scene"]["shots"]:
        shot["performances"] = [{"entity_id": who, "role": "speaker", "nuance": "anger.open", "intensity": 4,
                                 "line": {"loudness": "loud", "pace": "fast"}, **performance} for who in ("P1", "P2")]
        shot.update(copy.deepcopy((shots or {}).get(shot["shot_id"], {})))
    doc = doc_for(graph)
    doc["direction"] = {**(doc.get("direction") or {}), "shots": [
        {"shot_id": s, "primary_beat_ids": list(beats),
         "acting": [{"actor_ref": who, "beat_id": beat, "instruction": text} for who, beat, text in acting]}
        for s in ("SH1", "SH2", "SH3", "SH4")]}
    return doc


LINES = [{"id": "B1", "text": "Are you mad?"}, {"id": "B2", "text": "Wait. A dream?"}]
NOTES = (("P1", "B1", "숨을 몰아쉬며 따지듯 빠른 말투로 쏘아붙인다."), ("P1", "B2", "낮은 목소리로 조용히 중얼거린다."),
         ("P2", "B1", "나지막하고 다정한 목소리로 속삭인다."))


def _said(doc, lines=LINES, shot="SH1", who="P1", directions=None):
    facts = la.line_facts(doc, lines, [shot], who, directions)
    return la.compile_lines(facts, voice_id="v", model="m")


def test_each_line_of_a_take_follows_its_own_note():
    said = _said(_doc(NOTES))
    first, second = said.spoken.split("Are you mad?")
    assert first == "[indignant][sharply][out of breath] "
    assert "[muttering]" in second and "loudly" not in said.spoken
    assert "speed" not in (said.voice_settings or {})  # a fast and a slower line in one take: the voice's own speed
    assert said.key.startswith("acting1:")
    assert [s["lineId"] for s in said.segments][0] == "B1" and {s["lineId"] for s in said.segments} == {"B1", "B2"}


def test_the_persons_own_setting_for_a_line_wins_over_the_note():
    said = _said(_doc(NOTES), directions={"B2": {"tag": "sad", "loudness": "shout"}})
    assert "[sad][shouting]" in said.spoken and "muttering" not in said.spoken and "[indignant]" in said.spoken


def test_a_line_without_a_note_keeps_the_staging():
    said = _said(_doc())
    assert "[loudly]" in said.spoken and "angry" in said.spoken


def test_out_of_breath_ends_and_a_calm_line_is_never_out_of_breath():
    pushed = {"SH1": {"events": [{"verb": "push", "actor": "P1", "target": "P2"}]}}
    doc = _doc(shots=pushed)
    assert la.breathless(doc, "SH2", "P1") == la.breathless(doc, "SH3", "P1") == "event:SH1:push"
    assert la.breathless(doc, "SH1", "P1") is None and la.breathless(doc, "SH4", "P1") is None
    assert la.breathless(doc, "SH2", "P2") is None  # the one pushed did nothing
    assert "out of breath" in _said(doc, shot="SH2").spoken
    calm = _doc((("P1", "B1", "차분한 어조로 말한다."), ("P1", "B2", "차분한 어조로 말한다.")), shots=pushed)
    assert "out of breath" not in _said(calm, shot="SH2").spoken


# --- where a line is voiced -----------------------------------------------------------------------------------------


def _on(monkeypatch):
    for name in ("rc3_voice_performance_enabled", "rc3_performance_enabled", "rc3_scene_graph_enabled"):
        monkeypatch.setattr(rc3_lipsync.get_settings(), name, True)
    monkeypatch.setattr(sg, "_V2_READERS", {})


@pytest.fixture
def voiced(monkeypatch):
    """``voice_layer`` with a recorded v3 request; the switch as asked."""
    sent: list = []
    _voice_stubs(monkeypatch, [])
    settings = rc3_lipsync.get_settings()

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **k):
        sent.append((tag, k.get("delivery")))
        return rc3_lipsync.LineAudio(audio=b"a", words=[{"text": text, "start": 0.0, "end": 1.0}])

    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    _on(monkeypatch)

    async def say(on, plan_doc=None):
        monkeypatch.setattr(settings, "rc4_line_acting_enabled", on)
        line = {"speaker": "P2", "text": "I missed you.", "shotId": "SH1", "lineId": "B1"}
        return await rc3_lipsync.voice_layer("p", line, _doc(NOTES), {"job_id": "J", "shot_ids": ["SH1"]}, plan_doc=plan_doc)

    return say, sent


@pytest.mark.asyncio
async def test_the_second_speaker_is_directed_by_their_own_note_and_it_is_recorded(voiced):
    say, sent = voiced
    off, on = await say(False), await say(True)
    assert "directed" not in off and not sent[0][0].startswith("acting1:") and "loudly" in sent[0][1].spoken
    assert "[tender][whispers]" in sent[1][1].spoken and on["directed"]["spoken"] == sent[1][1].spoken
    await say(True, {"lineDirection": {"B1": {"tag": "sad"}}, "dialogueDelivery": {"J": "bored"}})
    assert sent[2][1].spoken.startswith("[sad]") and "bored" not in sent[2][1].spoken


@pytest.mark.asyncio
async def test_two_mouths_in_one_shot_keep_the_record_of_the_second(monkeypatch, tmp_path):
    lines = {"lines": [mouths._line("C_A"), {**mouths._line("C_B"), "text": "나도"}], "main": [0], "layers": [1]}
    seen = []

    async def voice_layer(project_id, line, direction_doc, plan_job, **kw):
        seen.append(kw.get("plan_doc"))
        return {"audio": b"b", "words": mouths._w(("나도", 0.1, 0.5)), "voiceId": "voice-b", "directed": {"spoken": "[tender] 나도"}}

    monkeypatch.setattr(rc4_voice_after.rc3_lipsync, "voice_layer", voice_layer)
    monkeypatch.setattr(rc4_voice_after.get_settings(), "rc4_mouth_voice_enabled", True)
    _, voices = await rc4_voice_after.chain_mouths(mouths.PREPARED, lines, "p", {}, {}, str(tmp_path), mouths._Media(),
                                                   plan_doc={"lineDirection": {}})
    assert seen == [{"lineDirection": {}}]
    assert voices[1] == {"speaker": "C_B", "voiceId": "voice-b", "directed": {"spoken": "[tender] 나도"}}


@pytest.mark.asyncio
@pytest.mark.parametrize("one_take", [True, False])
async def test_the_clip_uses_the_very_take_that_was_measured(monkeypatch, one_take):
    # Review 2027-01-01: measured by its lines' notes and voiced without them, the line was paid for twice.
    settings, asked = rc3_lipsync.get_settings(), []
    _on(monkeypatch)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(settings, "rc4_line_acting_enabled", True)
    monkeypatch.setattr(settings, "rc3_voice_delivery_enabled", one_take)

    async def none(*a, **k):
        return None

    async def voice(*a, **k):
        return "v"

    async def choose(*a, **k):
        return "v", None

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **k):
        asked.append(tag)
        return rc3_lipsync.LineAudio(audio=b"a", words=[{"text": text, "start": 0.0, "end": 1.0}])

    text = "Are you mad? Wait. A dream?"
    monkeypatch.setattr(rc3_lipsync, "find_line", lambda *a: ({"text": text, "speaker": "P1", "beats": LINES}, None))
    for name, made in {"speaker_gender": none, "listed_voice": voice, "choose_voice": choose, "v3_line": v3_line, "reference_url": voice,
                       "take_reference_url": voice}.items():
        monkeypatch.setattr(rc3_lipsync, name, made)
    job, doc = {"job_id": "J", "shot_ids": ["SH1"]}, _doc(NOTES)
    await rc3_lipsync.measure_lines(project_id="p", plan_jobs=[job], direction_doc=doc, script={})
    await rc3_lipsync._prepare_rc4(project_id="p", plan_doc={}, plan_job=job, direction_doc=doc, script={}, duration_sec=8.0, tmpdir="/tmp", media=None)
    assert len(asked) == 2 and len(set(asked)) == 1 and asked[0].startswith("acting1:")


def test_the_first_speakers_take_uses_every_lines_note_only_when_on(monkeypatch):
    settings = rc3_lipsync.get_settings()
    _on(monkeypatch)
    args = (_doc(NOTES), {"job_id": "J", "shot_ids": ["SH1"]}, "P1", "Are you mad? Wait. A dream?", "v", None)
    monkeypatch.setattr(settings, "rc4_line_acting_enabled", False)
    plain = rc3_lipsync.line_delivery(*args, perf2=True)
    assert rc3_lipsync.line_delivery(*args, perf2=True, beats=LINES, plan_doc={}) == plain
    monkeypatch.setattr(settings, "rc4_line_acting_enabled", True)
    assert "[muttering]" in rc3_lipsync.line_delivery(*args, perf2=True, beats=LINES, plan_doc={}).spoken


@pytest.mark.parametrize(("note", "feeling"), [
    ("대화를 이어가듯 차분하게 말한다", ["calm"]), ("화가 잔뜩 묻어난 목소리로 쏘아붙인다", ["angry"]), ("단호하게 대사를 건넨다", ["firm"]),
    ("In a surprisingly calm voice he answers", ["calm"]), ("걱정 말라며 다정하게 말한다", ["tender"]), ("깜짝 놀란 아이를 달래며 부드럽게 말한다", ["gently"]),
    ("걱정하는 듯한 심각하고 차분한 목소리로 말한다", ["calm", "solemn"]), ("깜짝 놀라 말한다", ["surprised"]), ("수화기 너머로 다급한 목소리가 들린다", ["urgent"]),
    ("Hearing his name he whispers angrily", ["angry"]),
])
def test_the_feeling_is_the_speaker_s_own(note, feeling):
    assert la.read_note(note)[0]["feelings"] == feeling


def test_words_about_something_else_are_no_feeling():
    assert la.read_note("바깥에서 들린 성난 목소리에 천천히 말한다") == [{"pace": "slow"}]
    assert la.read_note("화가가 말한다") == [] and la.read_note("양말을 신는다") == []
