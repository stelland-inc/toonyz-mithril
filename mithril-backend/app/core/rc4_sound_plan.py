"""What is heard in every shot of an episode: which sounds the story asks for, when they are heard, and what leads (owner,
2026-12-31: "think of the sound effects too: a clap, a slammed door"; ``rc4_sound_plan_enabled``).

Before, only the music was read from the approved sound notes. Their sounds (a collision, footsteps, a bed sheet thrown back,
wind and birds) were left to the video model, which often leaves them out. Here:

- **Which.** The shot's approved sound note is read clause by clause for things that sound (``KINDS``: what they are called in
  Korean and English, and how they sound). What a person is told to do and that cannot be silent (claps, slams the door,
  knocks) counts too, where the note forgot it. A sound the note says is gone, or a word this file does not know, is no cue:
  nothing is guessed.
- **When.** The order of the note's words says roughly when, the finished clip says exactly: a blow or a door is heard where
  the clip's own sound jumps, or at the second its check gave. The sounds before a blow in the note end before it. A blow
  whose moment nobody saw or heard is not laid: at the wrong moment it is worse than none (demo clip 3-1: the note's words
  put the collision 1.5 s after the picture did). Nothing is laid where the picture stands still.
- **Is it there already?** A sound the clip has is made clear (``lift``), never laid twice. A clip that is silent there, or so
  faint that no gain helps, gets one made (``make``); at most ``MADE_IN_SHOT`` in a shot, the blow first: one main sound.
- **What leads** each moment: a voice, a sound, the music, or silence (``leads``), for the page and the mix: the music gives
  way to a blow as it does to a line.
- **The place** sounds as the notes of its shots say (wind and birds), not only as its name does.

Breaths, gasps and laughter belong to a character's own voice: they are listed, not made here. Pure: no I/O, no settings, no
model call. No fact of the story is added: only what an approved note or an approved action says sounds.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from app.core import rc4_music_sections as notes

VERSION = "rc4.sound_plan.v1"
HIT, BODY, RUN, VOICE = "hit", "body", "run", "voice"
# The loudest moment of each, LU from the film's loudness (the voices).
LEVEL = {HIT: -2.0, RUN: -10.0, BODY: -12.0}
LOUD, SOFT = 2.0, -4.0
LIFT_MAX = 12.0
ENOUGH = 6.0  # a sound of the clip this far under its level even when lifted is not there
FAINTEST_DB = -48.0  # below it nothing is heard
NEAR_SEC, CHECKED_NEAR_SEC, SPEECH_EDGE = 1.5, 1.0, 0.25
SHORTEST_SEC = 0.35
FAR = 1.5  # what a second away from where the words put it costs a jump, in tens of dB
HIT_SEC = 0.8
STRUCK_SEC = 0.2  # what is told after a blow is heard this long after it began
RUN_MAX_SEC, MADE_SEC = 5.0, 2.0
MADE_IN_SHOT, MADE_IN_CUT = 2, 12
STEP_SEC = 0.125  # of the picture's motion
STILL = 0.7  # mean change of a small grey picture from frame to frame
LEVEL_STEP_SEC = 0.02
NO_VOICE_DB = -19.0  # what the voices of a film measure, for one with none
EMPTY_SEC = 3.0
ASKED_MOST, PLACES_MOST = 3, 4
RAISED_HAND = 3.0  # how the music steps back for a blow, as under a line played this much over the others


@dataclass(frozen=True)
class Kind:
    name: str
    way: str
    words: str  # as a sound note names it
    prompt: str
    deed: str | None = None  # as an action names it; None: an action alone is no reason for a sound


# A question, an order, a rumour or a newspaper ends in the same syllable as a door.
_DOOR = (r"(?:현관문|유리문|철문|방문(?!객|자|한|하)|대문|교실문|출입문|병원문|회전문|"
         r"(?<![질소주의논신전본지작공반설영한원비심자가부학인천항례도내때입명훈선언과방])문(?!장|자|득|제|서|화|의|양|구|을\s*두))(?:짝)?(?:이|을|은|도)?")
_EN_DOOR = r"\b(?:door|gate|hatch)\b"
KINDS: tuple[Kind, ...] = (
    Kind("applause", RUN, r"박수갈채|박수\s*세례|갈채|(?:관객|청중|하객|사람들|모두)[^.,]{0,10}박수|\bapplause\b|\bapplaud\w*", "a group of people clapping in a room",
         r"(?:모두|다\s*같이|관객|사람들|청중|하객)[^.]{0,12}박수(?:를|치)|\bapplauds?\b"),
    Kind("clapping", RUN, r"박수\s*소리|박수를?\s*치|\bclapping\b", "one person clapping their hands", r"박수를?\s*(?:치|친|보내)|\b(?:is|starts|begins) clapping\b"),
    Kind("clap", HIT, r"손뼉|\bclaps?\b(?! of thunder)|\bclapped\b", "a single sharp hand clap",
         r"손뼉을?\s*(?:탁\s*|짝\s*)?(?:치|친|마주)|\bclaps?\b(?=\s+(?:(?:his|her|their) hands|once|twice))"),
    Kind("door_burst", HIT, rf"{_DOOR}[^.,]{{0,6}}(?:쾅|벌컥|왈칵|거칠게|세게)\s*열|{_EN_DOOR}[^.,]{{0,10}}\b(?:bursts?|flies|bangs?|slams?) open\b",
         "a door thrown open hard", rf"{_DOOR}\s*(?:벌컥|홱|확|세게|거칠게|왈칵)\s*(?:열|연|밀)|\b(?:flings?|throws?|bursts?) (?:the {_EN_DOOR} open|open the {_EN_DOOR})"),
    Kind("door_slam", HIT, rf"{_DOOR}[^.,]{{0,10}}(?:쾅|쿵|(?:거칠게|거세게|세게)\s*닫)|(?:쾅|쿵)[^.,]{{0,6}}{_DOOR}?[^.,]{{0,4}}닫|{_EN_DOOR}[^.,]{{0,16}}\bslam\w*|\bslam\w*[^.,]{{0,16}}{_EN_DOOR}",
         "a door slammed shut hard", rf"{_DOOR}[^.,]{{0,10}}(?:쾅|거칠게|거세게|세게|홱)[^.,]{{0,6}}닫|\bslams?\b[^.,]{{0,16}}{_EN_DOOR}"),
    Kind("door_blocked", HIT, rf"{_DOOR}[^.]{{0,14}}(?:걸리|걸려|막히|막혀|부딪|부딛|덜컹|덜컥(?!\s*열))|{_EN_DOOR}[^.,]{{0,24}}(?:\bhits?\b|\bstrikes?\b|\bjams?\b|\bcatches\b|\bbumps?\b)",
         "a heavy door knocking against something and stopping short"),
    Kind("door_close", HIT, rf"{_DOOR}[^.,]{{0,16}}(?:닫히|닫혀|닫힌|닫는|닫힐|찰칵|(?<!둔)탁(?!자|한))|{_EN_DOOR}[^.,]{{0,16}}(?:\bclos\w+|\bshuts?\b|\bclicks?\b)",
         "a door closing with a solid click", rf"{_DOOR}\s*(?:[가-힣]+\s+)?닫(?:는|고|아)|\b(?:closes?|shuts?) the {_EN_DOOR}"),
    Kind("lock", HIT, rf"도어[락록]|잠금장치|잠금음|자물쇠|걸쇠|{_DOOR}[^.,]{{0,8}}잠기|철컥|\bdeadbolt\b|\block (?:clicks?|turns?)|\blatch\b", "a door lock clicking"),
    Kind("door_open", BODY, rf"{_DOOR}[^.,]{{0,12}}(?:열리|열려|열린|여는)|{_EN_DOOR}[^.,]{{0,16}}(?:\bopen(?:s|ing)?\b|\bcreaks?\b|\bswing\w*)", "a door swinging open on its hinges",
         rf"{_DOOR}\s*활짝\s*(?:열|연)"),
    Kind("door_hinge", BODY, r"경첩|\bhinges?\b", "the hinges of a door turning slowly"),  # it opens or closes: the words do not say
    Kind("knock", HIT, r"노크|똑똑(?!\s*떨어)|두드리는\s*소리|\bknock(?:s|ing)?\b", "knuckles knocking on a door", r"문을?\s*(?:[가-힣]+\s+){0,2}두드리|노크(?:하|를)|\bknocks? on\b"),
    Kind("doorbell", HIT, r"초인종|\bdoorbell\b", "a doorbell ringing once", r"초인종을?\s*누르|\brings? the (?:door)?bell\b"),
    Kind("slap", HIT, r"찰싹|짝\s*소리|뺨을?\s*(?:때리|후려)|\bslap(?:s|ped)?\b[^.,]{0,16}\b(?:cheek|face)\b", "a sharp slap on a cheek",
         r"뺨을?\s*(?:때리|때린|후려|내리)|\bslaps?\b[^.,]{0,12}\b(?:cheek|face|him|her)\b"),
    Kind("punch", HIT, r"주먹[^.,]{0,10}(?:꽂|박히|때리|소리)|\bpunch(?:es)?\b", "a hard punch landing on a body", r"주먹을\s*[^.,]{0,14}(?:날리|날린|꽂|휘두)|주먹으로\s*[^.,]{0,10}(?:때리|때린|후려|가격)|\bpunch(?:es)?\b"),
    Kind("metal_clatter", HIT, r"(?:숟가락|젓가락|은검|(?<![가-힣])(?:단|장|목|보|쌍)?검(?!은|정|게|고)|칼(?!같)|열쇠|냄비|(?<![가-힣])쇠)[^.,]{0,20}(?:쨍그랑|떨어지)|\b(?:spoon|fork|knife|sword|keys?|metal)\b[^.,]{0,16}\bclatter\w*", "a metal object clattering on a hard floor"),
    Kind("glass_break", HIT, r"쨍그랑|유리[^.,]{0,10}(?:깨|박살)|(?:컵|잔(?!향|잔|디|해)|접시|화병)[이가]?\s*[^.,]{0,6}깨|\b(?:glass|window|plate|vase|cup)\b[^.,]{0,12}(?:\bshatter\w*|\bbreak(?:s|ing)\b)|\bshattering (?:glass|window)",
         "glass shattering on a hard floor", r"(?:유리|컵|잔(?!향|잔|디|해)|접시|화병)[을를이가]?\s*[^.,]{0,10}(?:깨뜨|깨트|박살|산산)|\bsmash(?:es)?\b[^.,]{0,14}\b(?:glass|cup|plate|vase|window)\b"),
    Kind("gunshot", HIT, r"총성|총소리|\bgunshots?\b", "a single gunshot", r"방아쇠를?\s*당기|\bfires? (?:the|his|her) (?:gun|pistol|rifle)\b"),
    Kind("explosion", HIT, r"폭발음|폭발\s*소리|폭음|\bexplo(?:sion|des)\b", "an explosion", r"폭발(?:하|한)"),
    Kind("thunder", HIT, r"(?:천둥|벼락)(?!\s*같|처럼)|\bthunder(?!ous)\w*", "a crack of thunder"),
    Kind("collide", HIT, r"(?:가슴|어깨|몸|이마|품)[^.,]{0,10}(?:쿵|부딪|부딛|충돌)|\b(?:bumps?|collid\w+|crash(?:es)?|runs?) into\b|\bbod(?:y|ies) (?:hit|collide)\w*",
         "a person bumping hard into someone, a dull thud of two bodies in clothes",
         r"(?:쿵|쾅|세게|정면으로)\s*(?:[가-힣]+\s+)?부딪|\b(?:bumps?|collides?|crash(?:es)?|runs?) (?:straight )?into (?:him|her|them|a|the)\b"),
    Kind("fall", HIT, r"털썩|(?:넘어지|쓰러지|주저앉)는\s*소리|바닥에\s*[^.,]{0,6}(?:쓰러지|주저앉)|\bfalls? to the (?:floor|ground)\b|\bcollaps\w+",
         "a person dropping down heavily, a soft dull thump", r"털썩|바닥에\s*[^.,]{0,6}(?:쓰러지|쓰러진|넘어지|나뒹)|\bcollapses?\b|\bfalls? to the (?:floor|ground)\b"),
    Kind("drop", HIT, r"떨어뜨리는|바닥에\s*(?:툭\s*)?떨어지|\bdrops?\b[^.,]{0,14}\b(?:floor|ground)\b|\bclatter\w*", "a small object dropped on the floor",
         r"(?<![눈길선개리물손깨턱입팔])(?:을|를)\s*(?:바닥에\s*)?(?:툭\s*)?떨어뜨|\bdrops? (?:his|her|the) \w+ (?:on|to|onto) the (?:floor|ground)\b"),
    Kind("table_hit", HIT, r"(?:책상|탁자|테이블|식탁)[을에]?\s*[^.,]{0,8}(?:내리치|내려치|쾅|(?<!둔)탁(?!한)|두드)|\b(?:slams?|bangs?|pounds?)\b[^.,]{0,16}\b(?:desk|table)\b",
         "a palm slammed on a wooden table", r"(?:책상|탁자|테이블|식탁)[을에]?\s*[^.,]{0,8}(?:내리치|내려치|쾅|탁\s*치)|\b(?:slams?|bangs?|pounds?)\b[^.,]{0,16}\b(?:desk|table)\b"),
    Kind("snap", HIT, r"손가락을?\s*(?:딱|튕)|\bsnaps? (?:his|her|their) fingers\b", "a finger snap", r"손가락을?\s*(?:딱\s*)?튕|\bsnaps? (?:his|her|their) fingers\b"),
    Kind("button", HIT, r"(?:버튼|스위치)[을를]?\s*(?:누르|딸깍|켜|끄)|딸깍|\b(?:button|switch) clicks?\b|\bclicks? (?:the|a) (?:button|switch)\b", "a small click"),
    Kind("sword", HIT, r"칼(?:날|집)?[^.,]{0,10}(?:부딪|뽑|챙)|챙강|검[이을]\s*[^.,]{0,8}(?:부딪|뽑)|\b(?:swords?|blades?)\b[^.,]{0,14}(?:\bclash\w*|\bdraw\w*|\bring\w*)", "a steel sword ringing",
         r"(?:칼|검)[을를]?\s*[^.,]{0,8}(?:뽑|휘두|내리치)|\b(?:draws?|swings?) (?:his|her|the) (?:sword|blade)\b"),
    Kind("brakes", HIT, r"급정거|급브레이크|타이어[^.,]{0,8}마찰|\b(?:tires?|tyres?|brakes?) (?:screech|squeal|skid)\w*", "tyres skidding to a sudden stop"),
    Kind("horn", HIT, r"경적|클랙슨|\b(?:car )?horns?\b(?=[^.,]{0,10}(?:blar|honk|sound))|\bhonk\w*", "a car horn honking once"),
    Kind("putdown", HIT, r"(?:잔|컵|그릇|접시)[을를이가]?\s*[^.,]{0,10}(?:내려놓|달그락|닿는)|달그락|\b(?:cup|glass|plate|mug|bowl)\b[^.,]{0,14}\b(?:clinks?|set down|down)\b|\bclinking\b", "a cup set down on a table"),
    Kind("knock_against", HIT, r"(?<!심장이\s)(?<!가슴이\s)쿵(?!쿵)|쾅|퍽|부딪히는|부딪치는|부딪혀|부딪쳐|충돌음|\bcollision\b|(?<!heart )(?<!pulse )\bth(?:ud|ump)\w*|\bclank\w*|\bclang\w*", "one dull knock of something heavy"),
    Kind("alarm", RUN, r"알람|모닝콜|\balarm\b(?!\s+in\s+(?:his|her|their|the voice))", "a smartphone alarm ringing, bright and insistent"),
    Kind("phone_ring", RUN, r"벨\s*소리|전화벨|\b(?:ringtone|phone rings?|ringing phone|telephone rings?)\b", "a telephone ringing"),
    Kind("phone_buzz", RUN, r"진동\s*(?:소리|음|이(?!\s*느껴))|\bphone\b[^.,]{0,14}\b(?:buzz|vibrat)\w*", "a smartphone vibrating on a table"),
    Kind("running", RUN, r"(?:뛰|달리|뛰어가|달려가)는\s*(?:발|소리)|뜀박질|\brunning (?:foot)?steps\b|\brunning feet\b", "fast running footsteps",
         r"(?:전력으로|급히|다급히|허겁지겁|황급히)\s*[^.,]{0,8}(?:달려|뛰어|달리|뛰)|\b(?:sprints?|runs?) (?:down|across|toward|through|out|away)\b"),
    Kind("footsteps", RUN, r"발소리|발자국\s*소리|발걸음(?:\s*소리)?|(?:구두|운동화|하이힐|굽|신발|부츠)[^.,]{0,8}(?:소리|또각|내딛)|또각|\bfootsteps?\b|\bfootfalls?\b|\b(?:shoe|boot)s?(?: ?steps?)\b|\bheels? click\w*",
         "a few footsteps on a hard floor"),
    Kind("bedding", BODY, r"이불|\b(?:blanket|sheets|duvet|bedding)\b(?=[^.,]{0,20}(?:rustl|thrown|flung|kick))", "cotton bedding thrown back and rustling",
         r"이불을?\s*(?:확|홱|걷어|젖히|박차)|\b(?:throws?|kicks?|flings?) (?:off|back) the (?:blanket|duvet|covers|sheets)\b"),
    Kind("bed_springs", BODY, r"스프링|\bbed ?springs?\b|\bmattress\b", "bed springs bouncing"),
    Kind("paper", BODY, r"(?:종이|책장|서류|편지|신문|봉투)[^.,]{0,10}(?:소리|넘기|넘어|구겨|찢|바스락|사각)|\b(?:paper|pages?|envelope)\b[^.,]{0,10}(?:rustl\w*|turn\w*|tear\w*|crumpl\w*)", "paper pages rustling",
         r"(?:종이|편지|서류|사진)[을를]\s*[^.,]{0,8}(?:찢|구겨|구기)|\b(?:tears?|crumples?) (?:up )?(?:the|a|his|her) (?:letter|paper|page|photo)\b"),
    Kind("phone_grip", BODY, r"휴대폰[^.]{0,16}(?:마찰음|쥐는)", "a hand pulling a phone out of a cloth pocket and gripping it"),
    Kind("bag", BODY, r"가방[^.,]{0,10}(?:소리|지퍼|끈)|지퍼|\bzipper\b|\bbag\b[^.,]{0,10}rustl\w*", "a backpack strap and zipper moving"),
    Kind("chair", BODY, r"의자[^.,]{0,10}(?:끌|소리|삐걱|밀)|\bchair\b[^.,]{0,14}(?:\bscrap\w*|\bcreak\w*|\bdrag\w*)", "a chair scraping on the floor",
         r"의자를?\s*[^.,]{0,8}(?:박차|끌어|밀치|넘어뜨)|\b(?:pushes|shoves|kicks) (?:back )?(?:the|his|her) chair\b"),
    Kind("cloth", BODY, r"옷(?:깃|자락|감|소매)?[^.,]{0,10}(?:스치|스침|스쳐|바스락|소리)|끌어안는\s*소리|천이?\s*스치|\b(?:cloth\w*|fabric|coat|sleeve|dress|jacket)\b[^.,]{0,12}(?:\brustl\w*|\bbrush\w*|\bswish\w*)|\brustl\w+ of (?:cloth\w*|fabric)\b",
         "clothes rustling as a person moves",
         r"(?:와락|꽉|꼭|확)\s*(?:[가-힣]+\s+)?(?:끌어안|껴안|안는|안아)|\b(?:pulls?|hugs?|embraces?)\b[^.,]{0,20}\b(?:tight\w*|into (?:his|her) arms)\b"),
    Kind("splash", BODY, r"첨벙|물보라|(?<!눈)물(?:이|을)?\s*[^.,]{0,6}(?:튀|쏟)|\bsplash\w*", "a splash of water",
         r"(?:(?<!눈)물|커피|음료|차)[을를]\s*[^.,]{0,8}(?:끼얹|쏟|뿌리)|\bsplash(?:es)?\b|\bthrows? (?:the )?water\b"),
    # A character's own voice makes these.
    Kind("gasp", VOICE, r"헉|헛숨|숨\s*(?:을\s*)?(?:짧게\s*)?(?:들이켜|들이켠|들이키|들이킴|들이쉬|삼키)|숨[^.,]{0,4}들이[켜킴키]|\bgasps?\b|\bsharp (?:breath|inhale)\b", ""),
    Kind("sigh", VOICE, r"한숨|\bsighs?\b", ""),
    Kind("breath", VOICE, r"숨소리|거친\s*숨|\bbreath(?:s|ing)?\b", ""),
    Kind("laugh", VOICE, r"웃음소리|웃음을?\s*터|\blaugh(?:s|ter|ing)?\b|\bgiggl\w*|\bchuckl\w*", ""),
    Kind("cry", VOICE, r"흐느끼|흐느낌|훌쩍|울음소리|\bsobs?\b|\bsobbing\b|\bweep\w*", ""),
)
_NAMED = tuple((kind, re.compile(kind.words, re.I), re.compile(kind.deed, re.I) if kind.deed else None) for kind in KINDS)

# What a place sounds of, in the words of its shots' notes.
PLACES = tuple((said, re.compile(words, re.I)) for said, words in (
    ("a light wind in the grass and trees", r"바람(?!둥이|피)(?!(?<=[는그] 바람)(?<![부치오드]는 바람)에(?:\s|$))|\bwind\b|\bbreeze\b"), ("distant birdsong", r"새소리|새들|지저귀|\bbirds?(?:ong)?\b|\bchirp\w*"),
    ("insects", r"풀벌레|매미|귀뚜라미|벌레\s*소리|\b(?:crickets?|cicadas?|insects?)\b"), ("steady rain", r"빗소리|비가\s*(?:내리|쏟)|빗방울|\brain(?:fall|drops?)?\b"),
    ("sea waves", r"파도|\bwaves\b"), ("a running stream", r"시냇물|계곡물|물\s*흐르는|\bstream\b(?! of)"),
    ("distant street traffic", r"차\s*소리|차량|자동차\s*(?:소리|소음)|도로\s*소음|도시(?:의)?\s*소음|거리\s*소음|\btraffic\b|\bcity (?:noise|hum)\b"),
    ("murmur of people", r"웅성|수군|인파|사람들(?:의)?\s*(?:말소리|소음|소리)|\bcrowd\b|\bchatter\b|\bmurmur\w*"),
    ("muffled life of an apartment corridor", r"복도(?:의)?\s*(?:생활\s*)?소음|\bhallway noise\b"), ("a quiet refrigerator hum", r"냉장고|\b(?:fridge|refrigerator)\b"),
    ("a clock ticking", r"시계\s*(?:초침|소리)|초침|째깍|\bclock ticks?\b|\bticking\b"), ("a crackling fire", r"모닥불|장작|\b(?:campfire|fireplace|crackling)\b"),
    ("a low hum of an air conditioner", r"에어컨|환풍기|\bair condition\w+|\bventilation\b"), ("a train passing", r"전철|지하철|기차|열차|\btrains?\b(?!\s+(?:hard|for|with|his|her|their|every|at)\b)|\bsubway\b"),
))
_GONE = re.compile(r"(?:이|가|도|은|는|을|를|마저)?\s*(?:완전히\s*|모두\s*|전혀\s*|뚝\s*|점차\s*|서서히\s*)?(?:없|사라|사그라|멎|멈추|멈춘|그치|그친|잦아든|잦아들|비워|걷히|끊기|끊긴|끊겨)|^\s*(?:stops?|fades?|dies|is gone|falls silent|vanish\w*|ceases?)\b", re.I)
_NOT = re.compile(
    r"\b(?:no(?! one\b)|without|not a|instead of|never)\s+(?:\w+\s+){0,2}$|"
    # The very next word is what does not happen, not what somebody fails to notice or to answer.
    r"(?:\b(?:not|never|nobody|no one|refuses? to|fails? to|cannot)|n['’]t)\s+(?:(?:even|ever|quite|really|once|yet)\s+)?"
    r"(?:(?:ring|sound|make|fire|slam|shut|close|let|set off)\s+(?:\w+\s+){0,2})?$", re.I)
_SOUNDING = (r"(?:울리|울려\s*퍼지|들리|들려오|나|나오|내|치|때리|닫|닫히|열|열리|터지|터뜨리|이어지|퍼지|부딪히|부딪치|깨지|떨어지|하|쏘|당기|두드리|누르|멎게\s*하)")
_DENIED = re.compile(  # said right after it: "does not ring", "it is no gunshot"
    rf"^(?:\s*(?:소리|음))?(?:가|이|은|는|도|를|을|조차|마저)?\s*(?:(?:더\s*이상|아직|전혀|결코|끝내|크게|다시|한\s*번도)\s*)?{_SOUNDING}?지(?:는|도|조차)?\s*(?:않|못|말)|"
    r"^(?:\s*소리)?(?:가|이|은|는)?\s*아니|"
    r"^\s*(?:does|do|did|has|will|can)(?:\s+not|n['’]t|\s+never)\s+(?:\w+ly\s+)?(?:ring|sound|slam|shut|close|open|come|go off|echo|break|fire|land|start|work|crash|rung|come)\b|"
    r"^\s*(?:is|are|was|were)(?:\s+not|n['’]t|\s+never)\s+(?:heard|there|audible|ringing|sounding|to be heard|a)\b", re.I)
_BUT_IT = re.compile(r"^\s*(?:소리)?\s*(?:외에|밖에|말고|뿐|만(?![가-힣]))")  # "nothing is heard but the rain"
_DENIED_IN = re.compile(r"\b(?:not|never)\b|n['’]t\b|지\s*않", re.I)
# "Is about to", "as if", "without a sound": not heard.
_ONLY_MEANT = re.compile(r"^(?:[으이히리]?려(?!\s*(?:오|온|나오|들))|[히는]?\s*듯|기\s*(?:전|직전)|기도\s*전)")
_WITHOUT = re.compile(r"(?:소리\s*없이|소리\s*내지\s*않고|조용히|살며시)[^.,]{0,14}$|\b(?:silently|soundlessly|without a sound|as if to|about to|tr(?:y|ies|ying) to|almost)\s+(?:\w+\s+){0,2}$", re.I)
_LOUD = re.compile(r"크게|쾅|쿵|세게|거칠게|날카롭|날카로운|묵직|강하게|요란|\bloud\w*|\bhard\b|\bsharp\w*|\bheav\w+|\bviolent\w*", re.I)
_SOFT = re.compile(r"작게|작은|희미|나지막|조용|가벼운|가볍게|살짝|멀리|\bfaint\w*|\bsoft\w*|\bquiet\w*|\blight(?:ly)?\b|\bdistant\b|\bgentl\w+", re.I)
# What the thing is made of, only where the text says so.
_OF = tuple((words, re.compile(found, re.I)) for words, found in (
    ("glass door", r"유리문|\bglass door"), ("steel door", r"철문|\b(?:steel|iron|metal) door"), ("sliding door", r"미닫이|\bsliding door"),
    ("car door", r"차\s*문|차문|\bcar door"), ("apartment front door", r"현관문|\bfront door"), ("heavy gate", r"대문|성문|\bgate\b"),
))


_EMBRACE = re.compile(r"안는|안아|껴안|끌어안|포옹|\bhugs?\b|\bembrac\w*|\binto (?:his|her) arms\b", re.I)


def _said(kind: Kind, text: str) -> str:
    """How the sound is asked for: the door the text names, and nothing it does not."""
    door = next((words for words, found in _OF if found.search(text)), None)
    own = kind.prompt.replace(" door", f" {door}", 1) if door and kind.name.startswith("door") else kind.prompt
    own += " in a quick embrace" if kind.name == "cloth" and _EMBRACE.search(text) else ""
    article = re.sub(r"\ba (?=apartment)", "an ", own)
    return f"{article}. A single clean sound effect, close and dry. No music, no voices."


def level_of(kind: Kind, text: str) -> float:
    """How loud it is asked for, LU from the voices."""
    return LEVEL.get(kind.way, 0.0) + (LOUD if _LOUD.search(text) else SOFT if kind.way != HIT and _SOFT.search(text) else 0.0)


def heard_in(text: str, *, deed: bool = False) -> list[tuple[Kind, int]]:
    """The things that sound in one clause, in its order: ``(kind, where)``. Of two that name the same words the first of
    ``KINDS`` counts."""
    text = text.replace("_", " ")  # "front_door"
    found: list[tuple[Kind, int, int]] = []
    for kind, words, action in _NAMED:
        pattern = action if deed else words
        for m in pattern.finditer(text) if pattern else ():
            before = text[:m.start()]
            if denied(text, m) or _ONLY_MEANT.match(text[m.end():]) or (_WITHOUT.search(before) if deed else _is_gone(text, m)):
                continue
            if any(m.start() < b and a < m.end() for _, a, b in found) or any(k is kind for k, _, _ in found):
                continue
            found.append((kind, m.start(), m.end()))
    return [(kind, at) for kind, at, _ in sorted(found, key=lambda x: x[1])]


def denied(text: str, m: re.Match[str]) -> bool:
    """What is named is said not to happen: "the bell does not ring", "nobody applauds", "it was no gunshot". A sound that does
    not stop is heard."""
    after = notes._GOES_ON.sub(" ", text[m.end():])
    return not _BUT_IT.match(after) and bool(
        _NOT.search(text[:m.start()]) or _DENIED.match(after) or _DENIED_IN.search(notes._GOES_ON.sub(" ", m.group())))


def _is_gone(text: str, m: re.Match[str]) -> bool:
    """"The alarm stops", "the birdsong has died down": said of the sound, not heard. One that is cut off was heard."""
    rest = re.sub(r"^\s*(?:소리|음)", "", notes._GOES_ON.sub(" ", text[m.end():]))
    return not _BUT_IT.match(rest) and bool(_GONE.match(rest) or re.match(r"[^.,]{0,12}(?:내지|나지|들리지)\s*않", rest))


_NOR = re.compile(r"^(?:\s*소리)?(?:도|이나|나)\s*(?:[가-힣]+\s*(?:소리)?(?:도|이나|나)\s*){0,3}없|"
                  r"^(?:\s*소리)?(?:와|과|하고)\s*(?:[가-힣]+\s*){1,3}?(?:소리|소음)(?:가|이|도|는)\s*(?:[가-힣]+\s*){0,1}(?:사라|멎|그치|그친|잦아)|^\s*(?:has|have|had)\s+(?:stopped|died|gone|faded)\b", re.I)


def places(texts: list[str]) -> list[str]:
    """What the notes of one place say it sounds of, in the order of the table."""
    told = [notes._NOT_THE_SCORE.sub(" ", t or "") for t in texts]
    return [said for said, words in PLACES if any(not (denied(t, m) or _is_gone(t, m) or _NOR.match(t[m.end():])) for t in told for m in words.finditer(t))]


def place_prompt(where: str, sounds: list[str]) -> str:
    return (f"Ambient background sound of {where}: {', '.join(sounds)}, steady and even. No music, no voices, no footsteps.")


# --- One shot ---------------------------------------------------------------------------------------------------------


def moves(motion: list[float] | None, a: float, b: float) -> bool | None:
    """Whether anything moves in the picture between two seconds; None: not measured."""
    if not motion:
        return None
    own = motion[max(int(a / STEP_SEC), 0):max(int(b / STEP_SEC) + 1, int(a / STEP_SEC) + 1)]
    return bool(own) and max(own) >= STILL


def _loudest(levels: list[float] | None, a: float, b: float, lines: list[tuple[float, float]]) -> float | None:
    """The loudest tenth of a second of the clip there, away from its lines; None: nothing to measure."""
    if not levels:
        return None
    own = [x for i, x in enumerate(levels) if a <= i * LEVEL_STEP_SEC <= b and not any(s - SPEECH_EDGE <= i * LEVEL_STEP_SEC <= e + SPEECH_EDGE for s, e in lines)]
    return max((sum(sorted(own[i:i + 5])[1:4]) / 3 for i in range(0, max(len(own) - 4, 1), 2)), default=None) if len(own) >= 5 else None


def shot(note: str, length: float, *, lines: list[tuple[float, float]] | None = None, deeds: list[dict[str, Any]] | None = None,
         sounds: list[tuple[float, float]] | None = None, levels: list[float] | None = None, motion: list[float] | None = None,
         events: list[dict[str, Any]] | None = None, asked: dict[str, float] | None = None) -> list[dict[str, Any]]:
    """The cues of one shot, in its seconds on screen: ``{kind, way, text, from, start, end, known, there, db, level, prompt}``.

    ``deeds``: its approved actions, ``{text, start, end}``. ``sounds``, ``levels``, ``motion``: where the finished clip's own sound
    jumps, its level every ``LEVEL_STEP_SEC``, and how much its picture changes every ``STEP_SEC`` (``rc4_clip_sounds``). ``events``: what the clip
    check timed, ``{verb, at, prompt}``. ``asked``: seconds a check gave for a cue by its kind.

    ``known``: a blow has its moment. ``there``: the clip has the sound."""
    lines = sorted(lines or [])
    read = notes.clauses(note)
    times = notes._times(read, length, lines)
    cues: list[dict[str, Any]] = []

    def add(kind: Kind, text: str, source: str, a: float, b: float) -> None:
        cues.append({"kind": kind.name, "way": kind.way, "text": text, "from": source, "start": a, "end": max(b, a),
                     "level": level_of(kind, text),
                     "prompt": _said(kind, f"{text} {note}") if kind.prompt else None})

    blows: list[str] = []  # what struck in the clause before
    for clause, (a, b) in zip(read, times, strict=True):
        found = heard_in(clause["text"])
        now = [kind.name for kind, _ in found if kind.way == HIT]
        for kind, _ in found:
            if kind.name == "knock_against" and (blows or len(now) > 1):
                continue  # how the blow just told sounds, not another one
            if kind.name == "door_hinge" and any(k.name == "door_open" for k, _ in found):
                continue  # one door
            last = next((c for c in reversed(cues) if c["kind"] == kind.name), None)
            if last and kind.way != HIT and a - last["end"] < 1.0:
                last["end"], last["level"] = max(b, last["end"]), max(last["level"], level_of(kind, clause["text"]))
                last["text"] += " " + clause["text"]
            else:
                add(kind, clause["text"], "note", a, b)
        blows = now
    for deed in deeds or []:
        for kind, _ in heard_in(deed["text"], deed=True):
            if not any(c["kind"] == kind.name or _same(c["kind"], kind.name) for c in cues):
                add(kind, deed["text"], "action", deed["start"], deed["end"])
    for event in events or []:
        if event.get("prompt") and not any(c["way"] != VOICE and c["start"] - 1.0 <= event["at"] <= c["end"] + 1.0 for c in cues):
            cues.append({"kind": event["verb"], "way": HIT if event["verb"] in ("close", "fall", "injure") else BODY, "text": event["prompt"], "from": "event",
                         "start": event["at"], "end": min(event["at"] + HIT_SEC, length), "level": LEVEL[HIT if event["verb"] in ("close", "fall", "injure") else BODY],
                         "prompt": f"{event['prompt']}. A single clean sound effect, close and dry. No music, no voices.", "timed": True})
    order = {id(c): i for i, c in enumerate(cues)}
    still = _still(note, read, length, lines, sounds)

    # The blows first: their moment is what the clip says, and the sounds told before one end before it.
    _place_hits([c for c in cues if c["way"] == HIT], length, lines, sounds or [], motion, asked or {})
    for cue in cues:
        if cue["way"] in (HIT, VOICE) or cue.get("timed"):
            continue
        hits = [c for c in cues if c["way"] == HIT and c["known"] and c["from"] == cue["from"] == "note"]
        until = min((c["start"] for c in hits if order[id(c)] > order[id(cue)]), default=length)
        since = max((c["start"] + STRUCK_SEC for c in hits if order[id(c)] < order[id(cue)]), default=0.0)
        shut = next((c["start"] for c in hits if order[id(c)] > order[id(cue)] and c["kind"] in ("door_close", "door_slam")), None)
        if cue["kind"] == "door_hinge" and shut is not None:  # the door turns just before it shuts
            cue["start"], cue["end"] = max(shut - NEAR_SEC, 0.0), shut
        asks = cue["end"] - cue["start"]
        cue["start"], cue["end"] = max(cue["start"], since), min(cue["end"], until)
        if cue["way"] == RUN and until < length and until - cue["end"] <= 1.0:
            cue["end"] = until  # an alarm rings until the button, steps run until the collision
        if cue["end"] - cue["start"] < SHORTEST_SEC:  # its place in the words lies past the blow, or is too short to hear
            cue["start"] = max(since, min(cue["start"], until - max(SHORTEST_SEC, min(asks, NEAR_SEC))))
            cue["end"] = min(max(cue["end"], cue["start"] + SHORTEST_SEC), until)
        cue["start"] = min(cue["start"], until)
        cue["end"] = max(cue["end"], cue["start"])
        if cue["way"] == BODY and motion:
            near = _moving_near(motion, cue["start"], cue["end"], since, until)
            if near:
                cue["start"], cue["end"] = near
            else:
                cue["still"] = True
        cue["known"] = cue["end"] - cue["start"] >= SHORTEST_SEC - 1e-6 and not cue.get("still")
    for cue in cues:
        if cue["way"] != VOICE and still:
            _hush(cue, still)
    for cue in cues:
        cue.setdefault("known", True)
        a, b = (cue["start"] - 0.1, cue["start"] + HIT_SEC) if cue["way"] == HIT else (cue["start"] - 0.2, cue["end"] + 0.2)
        cue["db"] = _loudest(levels, a, b, lines)
        cue["there"] = cue["db"] is not None and cue["db"] >= FAINTEST_DB
        cue["under"] = sum(max(0.0, min(e, cue["end"]) - max(s, cue["start"])) for s, e in lines) > (cue["end"] - cue["start"]) / 2
        cue["start"], cue["end"] = round(cue["start"], 3), round(min(cue["start"] + HIT_SEC, length) if cue["way"] == HIT else cue["end"], 3)
    return cues


_FAMILY = ({"door_slam", "door_close", "door_blocked", "door_burst", "door_open", "door_hinge", "lock"}, {"applause", "clapping", "clap"}, {"collide", "fall", "knock_against"}, {"alarm", "phone_ring", "phone_buzz"}, {"running", "footsteps"}, {"bedding", "bed_springs"},
           {"glass_break", "drop", "metal_clatter"})


def _same(a: str, b: str) -> bool:
    return any(a in family and b in family for family in _FAMILY)


def _place_hits(hits: list[dict[str, Any]], length: float, lines: list[tuple[float, float]], sounds: list[tuple[float, float]],
                motion: list[float] | None, asked: dict[str, float]) -> None:
    """When each blow is heard: at a jump of the clip's own sound, each blow its own and in the order they are told, the higher and
    the nearer to where the words (or the second a check gave) put it. A blow with a checked second and no jump is heard then; one
    with neither has no moment. Never at a voice's beginning, nor in a picture that stands still."""
    free = [(at, rise) for at, rise in sorted(sounds) if at < length and not any(s - SPEECH_EDGE <= at <= e + 0.1 for s, e in lines)
            and moves(motion, at - 0.25, at + 0.25) is not False]
    told = sorted(hits, key=lambda c: (c["from"] != "note", c["start"])) if any(c["from"] != "note" for c in hits) else hits
    seen = [asked[c["kind"]] if asked.get(c["kind"]) is not None else c["start"] if c.get("timed") else None for c in told]

    def worth(i: int, j: int) -> float:
        at, rise = free[j]
        a, b = (seen[i], seen[i]) if seen[i] is not None else (told[i]["start"], told[i]["end"])
        far = max(a - at, at - b, 0.0)
        return min(rise, 30.0) / 10 - FAR * far if far <= (NEAR_SEC if seen[i] is None else CHECKED_NEAR_SEC) else -1.0

    best: dict[tuple[int, int], tuple[float, list[int | None]]] = {}

    def pick(i: int, j: int) -> tuple[float, list[int | None]]:
        if i == len(told):
            return 0.0, []
        if (i, j) not in best:
            score, rest = pick(i + 1, j)
            found: tuple[float, list[int | None]] = (score, [None, *rest])
            for k in range(j, len(free)):
                if worth(i, k) > 0:
                    more, rest = pick(i + 1, k + 1)
                    if more + worth(i, k) > found[0]:
                        found = (more + worth(i, k), [k, *rest])
            best[i, j] = found
        return best[i, j]

    for cue, at, k in zip(told, seen, pick(0, 0)[1], strict=True):
        if k is not None:
            cue["start"], cue["known"] = free[k][0], True
        elif at is not None and 0 <= at < length and moves(motion, at - 0.5, at + 0.5) is not False:
            cue["start"], cue["known"] = at, True
        else:
            cue["known"] = False
        cue["end"] = min(cue["start"] + HIT_SEC, length)


def _still(note: str, read: list[dict[str, Any]], length: float, lines: list[tuple[float, float]],
           sounds: list[tuple[float, float]] | None) -> list[tuple[float, float]]:
    """Where the note wants nothing at all to be heard, not only no music or a quieter room. A silence that is broken in the shot
    leaves the moment open: an approved action may be what breaks it."""
    if _BROKEN.search(note) or not any(c["stop"] and _NOTHING.search(c["text"]) for c in read):
        return []
    return [(g["start"], g["end"]) for g in notes.read_shot(note, length, lines, None, sounds)["silent"]]


_BROKEN = re.compile(r"(?:정적|침묵|적막|고요)(?:을|를)?\s*(?:깨|가르|뚫)|돌아오|돌아온|\bbreak(?:s|ing)? the (?:silence|quiet)\b|\bsilence (?:is |gets )?(?:broken|shattered|breaks)\b|"
                     r"\bbroken by\b|\breturns?\b|\bcomes? back\b", re.I)
_NOTHING = re.compile(r"모든\s*(?:[가-힣]+\s*)?(?:소리|소음|음향)|아무\s*소리도|\b(?:all|every) sounds?\b|\beverything (?:falls|goes) silent\b|\bcuts? to silence\b|"
                      r"(?:완전한|완벽한|깊은|무거운)\s*(?:[가-힣]+\s*)?(?:정적|침묵|적막)|무음|\b(?:complete|dead|total|utter|absolute) silence\b|\bno sounds?\b", re.I)


def _hush(cue: dict[str, Any], still: list[tuple[float, float]]) -> None:
    """A silence the note asks for is not filled. What the note itself names in it is heard ("in dead silence only his steps"), what
    it named before ends there; an action is no reason for a sound in it."""
    for a, b in still:
        if cue["from"] == "note":
            if cue["way"] != HIT and cue["start"] < a - SHORTEST_SEC and cue["end"] > a:
                cue["end"] = a
        elif cue["way"] == HIT or cue.get("timed"):
            cue["hushed"] = cue.get("hushed") or a - 1e-6 <= cue["start"] < b
        else:
            before, after = (cue["start"], min(cue["end"], a)), (max(cue["start"], b), cue["end"])
            cue["start"], cue["end"] = max(before, after, key=lambda x: x[1] - x[0])
            if cue["end"] - cue["start"] < SHORTEST_SEC:
                cue["hushed"], cue["end"] = True, max(cue["start"], cue["end"])


def _moving_near(motion: list[float], a: float, b: float, since: float, until: float) -> tuple[float, float] | None:
    """The stretch of the most movement in ``a``..``b``, else the nearest one at most ``NEAR_SEC`` from it."""
    runs: list[list[float]] = []  # start, end, how much
    for i, x in enumerate(motion):
        at = i * STEP_SEC
        if x >= STILL and since - 1e-6 <= at < until:
            if runs and at - runs[-1][1] < STEP_SEC / 2 + 1e-6:
                runs[-1][1], runs[-1][2] = at + STEP_SEC, runs[-1][2] + x
            else:
                runs.append([at, at + STEP_SEC, x])
    near = [(round(max(s - b + SHORTEST_SEC, a - e + SHORTEST_SEC, 0.0), 2), -x, s, min(e, until)) for s, e, x in runs if e - s >= SHORTEST_SEC]
    found = min((n for n in near if n[0] <= NEAR_SEC), default=None)
    return (found[2], found[3]) if found else None


# --- The cut ----------------------------------------------------------------------------------------------------------


def decide(cues: list[dict[str, Any]], full_db: float) -> None:
    """What is done for each cue of the cut, written into it (``do``): ``lift`` a sound the clip has, ``make`` one it does not,
    ``voice`` (a character's own), ``unsure`` (a blow whose moment is not known), ``crowded`` (it does not fit), ``covered`` (a voice is over it: whether the clip has it cannot be told, and it would hardly be
    heard), ``carried`` (the sound made for the shot before goes on through it), ``same`` (another sound of its kind is heard then), ``left``
    (enough are made), ``hushed`` (the note wants silence there).
    ``full_db``: the level of the clips' own voices, which their sounds are held against."""
    made = 0
    since = carry_over(cues, full_db)
    rank = {HIT: 0, RUN: 1, BODY: 2}
    per_shot: dict[int, int] = {}
    for cue in sorted((c for c in cues if c["way"] != VOICE), key=lambda c: (c["index"], rank[c["way"]], c["from"] != "note", c["start"])):
        first = since.get(id(cue))
        if first and first["do"] != "make":  # the first is not made after all: each is a sound of its own again
            first["end"], cue["carried"] = min(first["end"], first.pop("own_end", first["end"])), False
        missing = full_db + cue["level"] - (cue["db"] if cue["db"] is not None else -120.0)
        if cue.get("hushed"):
            cue["do"] = "hushed"
        elif not cue["known"]:
            cue["do"] = "unsure" if cue["way"] == HIT else "crowded"
        elif cue.get("carried"):
            cue["do"] = "carried"
        elif cue.get("under"):
            cue["do"] = "covered"
        elif any(c.get("do") in ("make", "lift", "carried") and c["index"] == cue["index"] and _same(c["kind"], cue["kind"]) and c["start"] < cue["end"]
                 and c["end"] > cue["start"] for c in cues):
            cue["do"] = "same"
        elif cue["there"] and not cue.get("carries") and missing <= LIFT_MAX + ENOUGH:
            cue["do"], cue["liftDb"] = "lift", round(max(0.0, min(missing, LIFT_MAX)), 1)
        elif per_shot.get(cue["index"], 0) >= MADE_IN_SHOT or made >= MADE_IN_CUT:
            cue["do"] = "left"
        else:
            cue["do"], made = "make", made + 1
            per_shot[cue["index"]] = per_shot.get(cue["index"], 0) + 1
    for cue in cues:
        cue.setdefault("do", "voice")
        cue.pop("own_end", None)


def carry_over(cues: list[dict[str, Any]], full_db: float = NO_VOICE_DB) -> dict[int, dict[str, Any]]:
    """An alarm that begins before the cut and rings on in the next shot, or the next few, is one sound: made once, over all of
    them. A clip that already plays it as loud as it is asked for needs none (a second one over it would double it); a softer
    sound there may be anything. By the ``id`` of each cue it goes on through: the one that is made."""
    since: dict[int, dict[str, Any]] = {}
    for cue in sorted((c for c in cues if c["way"] == RUN and c["known"] and not c["there"] and not c.get("hushed")), key=lambda c: c["start"]):
        if id(cue) in since:
            continue
        cue["own_end"], index = cue["end"], cue["index"]
        while own := next((c for c in cues if c["index"] == index + 1 and c["way"] == RUN and c["known"] and not c.get("hushed") and not c.get("under")
                           and not (c["there"] and c["db"] >= full_db + c["level"]) and c["start"] - cue["end"] <= 0.5 and c["in"] <= 0.5 and c["kind"] == cue["kind"]
                           and c["end"] - cue["start"] <= RUN_MAX_SEC), None):
            cue["end"], cue["carries"], own["carried"], since[id(own)], index = own["end"], True, True, cue, index + 1
    return since


def deeds(shot_doc: dict[str, Any], kinds: dict[str, str], length: float, lines: list[tuple[float, float]]) -> list[dict[str, Any]]:
    """The approved actions of a shot, each where its beat is on screen: spread between the lines around it."""
    beats = shot_doc.get("primary_beat_ids") or []
    out = []
    for act in shot_doc.get("acting") or []:
        if not isinstance(act, dict) or not act.get("instruction"):
            continue
        at = notes._lands(act["beat_id"], shot_doc, kinds, length, lines, []) if act.get("beat_id") in beats else None
        a, b = at or (0.0, length)
        out.append({"text": str(act["instruction"]), "start": a, "end": b})
    return out


def seconds(cue: dict[str, Any]) -> float:
    """How long a sound is made: as long as it goes on, on half seconds."""
    own = cue["end"] - cue["start"]
    return min(RUN_MAX_SEC, max(1.0, -(-own * 2 // 1) / 2)) if cue["way"] == RUN else MADE_SEC


def made(cue: dict[str, Any]) -> dict[str, Any]:
    """How a made sound is laid: ``fade_out`` is short where it is cut off (an alarm at the button)."""
    own = seconds(cue)
    length = own if cue["way"] == HIT else min(own, cue["end"] - cue["start"])
    return {"prompt": cue["prompt"], "seconds": own, "start": cue["start"], "length": round(length, 3), "level": cue["level"], "kind": cue["kind"],
            "fade": 0.005 if cue["way"] == HIT else 0.08, "fade_out": 0.4 if cue["way"] == HIT else 0.05 if cue["way"] == RUN else 0.25}


def to_make(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [made(c) for c in plan["cues"] if c["do"] == "make"]


def blows(plan: dict[str, Any]) -> list[tuple[float, float, float]]:
    """Where the music steps back for a blow, as ``rc4_final_mix.music_steps`` takes its lines."""
    return [(c["start"], c["end"], RAISED_HAND) for c in plan["cues"] if c["way"] == HIT and c["do"] in ("make", "lift")]


def leads(cues: list[dict[str, Any]], lines: list[tuple[float, float]], music: list[tuple[float, float]], total: float) -> list[dict[str, Any]]:
    """What leads every moment of the cut: a voice, else a sound, else the music, else silence. ``[{start, end, lead}]``."""
    heard = [c for c in cues if c.get("do") in ("lift", "make") and (c["way"] == HIT or c["way"] == RUN or c["end"] - c["start"] >= SHORTEST_SEC)]
    marks = sorted({0.0, total, *(x for w in (*lines, *music) for x in w[:2]), *(x for c in heard for x in (c["start"], c["end"]))})
    out: list[dict[str, Any]] = []
    for a, b in zip(marks, marks[1:], strict=False):
        if b - a < 1e-6 or b > total + 1e-6:
            continue
        mid = (a + b) / 2

        def on(windows: Any, t: float = mid) -> bool:
            return any(x[0] <= t < x[1] for x in windows)

        lead = "voice" if on(lines) else "sound" if on([(c["start"], c["end"]) for c in heard]) else "music" if on(music) else "silence"
        if out and out[-1]["lead"] == lead:
            out[-1]["end"] = round(b, 2)
        else:
            out.append({"start": round(a, 2), "end": round(b, 2), "lead": lead})
    return out


def questions(direction_doc: dict[str, Any] | None, shot_id: str) -> list[dict[str, str]]:
    """The blows a shot is to sound of, for the check that watches its finished clip: ``{kind, what}``."""
    doc = next((s for s in ((direction_doc or {}).get("direction") or {}).get("shots") or [] if isinstance(s, dict) and s.get("shot_id") == shot_id), None)
    cues = shot(doc.get("audio_intent") or "", 10.0, deeds=deeds(doc, {}, 10.0, [])) if doc else []
    named = {kind.name: kind for kind in KINDS}
    return [{"kind": c["kind"], "what": named[c["kind"]].prompt} for c in cues if c["way"] == HIT][:ASKED_MOST]


def places_of(direction_doc: dict[str, Any] | None, scenes: list[dict[str, Any]]) -> dict[str, str]:
    """What each place of the episode is asked for as a sound, by the key of its bed (``rc3_sound_plan``), where its shots' notes
    say what it sounds of."""
    said = {s.get("shot_id"): s.get("audio_intent") or "" for s in ((direction_doc or {}).get("direction") or {}).get("shots") or [] if isinstance(s, dict)}
    texts: dict[str, list[str]] = {}
    where: dict[str, str] = {}
    for scene in scenes:
        own = scene["ambience"]
        texts.setdefault(own["key"], []).extend(said.get(shot_id, "") for shot_id in scene["shot_ids"])
        where[own["key"]] = f"{own['place']}, {own['time']}" if own.get("time") else own["place"]
    return {key: place_prompt(where[key], sounds) for key, own in texts.items() if (sounds := places(own)[:PLACES_MOST])}


def _together(shot_ids: list[str], durations: list[float], lines: list[list[tuple[float, float]]], heard: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The clips of the cut, one clip split in two (or more) as the one shot it is."""
    out: list[dict[str, Any]] = []
    for i, (shot_id, length) in enumerate(zip(shot_ids, durations, strict=True)):
        own = heard[i] if i < len(heard) else {}
        said = [(max(a, 0.0), min(b, length)) for a, b in lines[i] if a < length]
        at = out[-1]["length"] if out and out[-1]["shot"] == shot_id else 0.0
        if not at:
            out.append({"shot": shot_id, "length": 0.0, "lines": [], "sounds": [], "levels": [], "motion": [], "happened": [], "asked": {}, "muted": False})
        now = out[-1]
        now["length"] += length
        now["lines"] += [(a + at, b + at) for a, b in said]
        now["sounds"] += [(t + at, rise) for t, rise in own.get("sounds") or [] if 0 <= t < length]
        now["happened"] += [{**e, "at": e["at"] + at} for e in own.get("happened") or [] if 0 <= e["at"] < length]
        now["asked"].update({kind: t + at for kind, t in (own.get("asked") or {}).items() if 0 <= t < length})
        for name, step, still in (("levels", LEVEL_STEP_SEC, -120.0), ("motion", STEP_SEC, STILL)):
            if own.get(name) or now[name]:
                now[name] += [still] * (round(at / step) - len(now[name])) + list(own.get(name) or [])
        now["muted"] = now["muted"] or bool(own.get("muted"))
    return out


def plan(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None, shot_ids: list[str], durations: list[float],
         lines: list[list[tuple[float, float]]], heard: list[dict[str, Any]], music: list[tuple[float, float]]) -> dict[str, Any]:
    """The sound plan of a cut: ``{cues, leads, empty}``, in its seconds. ``heard[i]``: ``{sounds, levels, motion, happened, asked, muted}``
    of that clip as the film plays it, in its seconds on screen; nothing is laid in a clip a person muted. ``music``: where music
    plays. ``empty``: silences longer than ``EMPTY_SEC``, for the person who listens."""
    shots = {s.get("shot_id"): s for s in ((direction_doc or {}).get("direction") or {}).get("shots") or [] if isinstance(s, dict)}
    kinds = {b.get("beat_id"): b.get("kind") for s in (script or {}).get("scenes") or [] if isinstance(s, dict)
             for b in s.get("beats") or [] if isinstance(b, dict)}
    clips = _together(shot_ids, durations, lines, heard)
    cues: list[dict[str, Any]] = []
    spoken: list[tuple[float, float]] = []
    voices: list[float] = []
    t = 0.0
    for i, own in enumerate(clips):
        doc, length = shots.get(own["shot"]), own["length"]
        spoken += [(t + a, t + b) for a, b in own["lines"]]
        voices += [x for a, b in own["lines"] for x in own["levels"][int(a / LEVEL_STEP_SEC):int(b / LEVEL_STEP_SEC)]]
        if doc is not None and not own["muted"]:
            for cue in shot(doc.get("audio_intent") or "", length, lines=own["lines"], deeds=deeds(doc, kinds, length, own["lines"]),
                            sounds=own["sounds"], levels=own["levels"], motion=own["motion"], events=own["happened"], asked=own["asked"]):
                cues.append({**cue, "shot": own["shot"], "index": i, "start": round(t + cue["start"], 3), "end": round(t + cue["end"], 3), "in": cue["start"]})
        t += length
    decide(cues, 10 * math.log10(sum(10 ** (x / 10) for x in voices) / len(voices)) if voices else NO_VOICE_DB)
    told = leads(cues, spoken, music, t)
    return {"version": VERSION, "cues": cues, "leads": told,
            "empty": [{"start": x["start"], "end": x["end"]} for x in told if x["lead"] == "silence" and x["end"] - x["start"] >= EMPTY_SEC]}


def report(found: dict[str, Any]) -> dict[str, Any]:
    """What a cut records of its sound plan."""
    return {"version": found["version"], "leads": found["leads"], "empty": found["empty"], "cues": [
        {"shotId": c["shot"], "kind": c["kind"], "way": c["way"], "text": c["text"][:200], "from": c["from"], "startSec": c["start"], "endSec": c["end"],
         "do": c["do"], **({"liftDb": c["liftDb"]} if "liftDb" in c else {}), "clipDb": round(c["db"], 1) if c["db"] is not None else None}
        for c in found["cues"][:80]]}
