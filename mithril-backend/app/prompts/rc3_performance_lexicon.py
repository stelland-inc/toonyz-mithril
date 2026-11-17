"""RC3 performance lexicon (batch 4, intent rc3-performances-are-generic; design §5.3).

A closed vocabulary of nuances. Each maps to concrete face and body cues and to the cues that
tell it from its look-alikes ("NOT …"), because a video model follows physical description better
than an emotion word (Seedance 2.0 prompt guide: describe physical cues, not emotion words). The
staging pass picks nuances; code compiles the cues into the PERFORMANCE block, so the wording
reaches every frame and clip prompt verbatim.

Versioned with the staging-performance template (its hash includes this table).

Pure: no I/O.
"""

from __future__ import annotations

from typing import Any, NamedTuple


class Nuance(NamedTuple):
    family: str
    cues: str
    not_cues: str


LEXICON: dict[str, Nuance] = {
    # --- neutral attention -----------------------------------------------------------------
    "neutral.attentive": Nuance("neutral", "eyes on the speaker, small nods, mouth closed, face relaxed but engaged", "a blank stare, looking away"),
    "neutral.calm": Nuance("neutral", "relaxed brow, steady breathing, soft eyes, shoulders down", "a frozen or empty face"),
    # --- laugh -----------------------------------------------------------------------------
    "laugh.genuine": Nuance("laugh", "eyes crinkle and close, cheeks lift, mouth open wide, head tips back, shoulders shake", "a fixed stare, a tight mouth"),
    "laugh.sinister": Nuance("laugh", "eyes stay open and do not crinkle, steady stare at the target, chin lowered, mouth pulled wide and tight, slow controlled breaths of laughter, shoulders still", "eyes closing, head thrown back, shaking shoulders"),
    "laugh.nervous": Nuance("laugh", "short broken laugh, eyes darting, eyebrows raised and pinched, hand rubbing the neck or face, smile that keeps dropping", "a relaxed open laugh"),
    "laugh.sarcastic": Nuance("laugh", "one short exhale through the nose, one corner of the mouth up, eyebrow raised, eyes rolling or narrowed", "warm crinkled eyes"),
    "laugh.forced": Nuance("laugh", "mouth laughs but eyes stay flat, laugh starts and stops abruptly, body stiff", "crinkled eyes, loose shoulders"),
    "laugh.quiet_amusement": Nuance("laugh", "lips pressed to hold back a smile, eyes bright, small shake of the shoulders, glance down", "a loud open laugh"),
    "laugh.embarrassed": Nuance("laugh", "laugh behind a hand, cheeks flushed, eyes looking down or away, shoulders drawn in", "a confident open laugh"),
    "laugh.hysterical": Nuance("laugh", "uncontrolled laughter, tears in the eyes, bending over, gasping for breath, hands on knees or stomach", "a composed smile"),
    # --- smile -----------------------------------------------------------------------------
    "smile.warm": Nuance("smile", "soft closed-mouth smile, eyes crinkle gently, head tilts slightly, relaxed face", "a tight jaw, unmoving eyes"),
    "smile.joyful": Nuance("smile", "wide open smile showing teeth, raised cheeks, bright crinkled eyes, lifted chin", "a smile that stops at the mouth"),
    "smile.sinister": Nuance("smile", "slow smile with closed lips pulled to one side, eyes narrowed and fixed on the target, head lowered, no crinkle at the eyes", "soft warm eyes"),
    "smile.manipulative": Nuance("smile", "practised friendly smile, eyes watching the other person's reaction, head tilted, smile held a moment too long", "a spontaneous smile"),
    "smile.masking": Nuance("smile", "the mouth smiles but the eyes do not, brief glance away before and after, jaw tense, smile held a beat too long", "crinkled eyes, relaxed cheeks"),
    "smile.sarcastic": Nuance("smile", "lopsided smirk, one eyebrow up, eyes half-lidded", "an open friendly smile"),
    "smile.awkward": Nuance("smile", "stretched closed-lip smile, teeth clenched, eyebrows raised, eyes shifting", "a natural relaxed smile"),
    "smile.sad": Nuance("smile", "small smile with the inner eyebrows raised, eyes glistening, gaze lowered", "a bright happy smile"),
    "smile.relieved": Nuance("smile", "smile spreading after a long breath out, shoulders dropping, eyes closing briefly", "a tense held smile"),
    "smile.affectionate": Nuance("smile", "soft smile, eyes lingering on the other person, gentle tilt of the head, slight blush", "a smile aimed at no one"),
    # --- cry -------------------------------------------------------------------------------
    "cry.grief": Nuance("cry", "inner eyebrows raised, trembling chin, tears running, gaze down, shoulders curled, slow shaking breaths", "a smile breaking through"),
    "cry.pain": Nuance("cry", "eyes squeezed shut, grimace, teeth clenched or mouth open in a gasp, body curling toward the hurt, hand clutching it, tears secondary", "a trembling chin with a downcast gaze"),
    "cry.joy": Nuance("cry", "raised cheeks with a smile breaking through, hands to the mouth or chest, tears with open eyes looking at the cause", "a collapsed posture"),
    "cry.fake": Nuance("cry", "exaggerated sobbing sounds, hands over the face while peeking through the fingers, eyes dry, glances to check the effect", "real tears and a trembling chin"),
    "cry.frustration": Nuance("cry", "angry tears, clenched fists, jaw set, wiping the eyes roughly, sharp breaths", "a soft trembling face"),
    "cry.fear": Nuance("cry", "wide eyes full of tears, eyebrows raised, mouth open, shaking hands, shrinking back", "a slumped grieving posture"),
    "cry.silent": Nuance("cry", "tears roll down a still face, lips pressed together, no sound, steady gaze", "open-mouthed sobbing"),
    "cry.hysterical": Nuance("cry", "loud sobbing, gasping, face crumpled, body shaking, unable to speak", "a few quiet tears"),
    "cry.suppressed": Nuance("cry", "blinking fast, jaw tight, swallowing hard, looking up to hold the tears in", "tears falling freely"),
    # --- anger -----------------------------------------------------------------------------
    "anger.open": Nuance("anger", "eyebrows pulled down hard, eyes glaring, nostrils flared, teeth bared, leaning forward", "a calm still face"),
    "anger.suppressed": Nuance("anger", "jaw clenched, lips pressed thin, stare held, hands gripping tight, slow controlled breath", "shouting, wide gestures"),
    "anger.cold": Nuance("anger", "still face, flat eyes fixed on the target, quiet precise movement, no blinking", "a flushed shouting face"),
    # --- fear and surprise -----------------------------------------------------------------
    "fear.startle": Nuance("fear", "sudden flinch, eyes wide, eyebrows up, quick step back, hands up", "a slow creeping dread"),
    "fear.dread": Nuance("fear", "eyes wide and unblinking, eyebrows raised and pinched, shallow breathing, body rigid, edging away", "a sudden jump"),
    "fear.panic": Nuance("fear", "frantic eyes, fast breathing, hands shaking, looking in all directions, rushed movement", "a frozen calm"),
    "surprise.pleasant": Nuance("surprise", "eyebrows up, eyes wide, mouth opening into a smile, hands rising", "a fearful flinch"),
    "surprise.shock": Nuance("surprise", "eyes wide, jaw dropped, body frozen mid-movement, breath held", "a smile"),
    # --- cognition -------------------------------------------------------------------------
    "cognition.confusion": Nuance("cognition", "eyebrows knitted, head tilted, eyes searching, mouth slightly open", "a confident nod"),
    "cognition.disbelief": Nuance("cognition", "slow head shake, half-laugh of disbelief, eyes wide then narrowing, hand to the forehead", "simple confusion"),
    "cognition.suspicion": Nuance("cognition", "eyes narrowed, head drawn back, side glance, lips pressed, arms crossed", "an open trusting face"),
    "cognition.realisation": Nuance("cognition", "eyes widen as the thought lands, breath catches, stillness, face slowly changes", "a jump scare"),
    "cognition.thinking": Nuance("cognition", "gaze up or to the side, lips pursed, finger at the chin", "a blank stare"),
    # --- social ----------------------------------------------------------------------------
    "social.jealousy": Nuance("social", "tight smile at the other two, eyes following them, jaw set, fingers fidgeting", "a happy open smile"),
    "social.contempt": Nuance("social", "one corner of the lip raised, chin up, looking down the nose, half-lidded eyes", "a full grin"),
    "social.disgust": Nuance("social", "nose wrinkled, upper lip raised, head pulled back, hand raised to keep away", "a smile"),
    "social.guilt": Nuance("social", "eyes avoiding the other person, head bowed, shoulders hunched, hands fidgeting", "a proud raised chin"),
    "social.relief": Nuance("social", "long breath out, shoulders drop, eyes close briefly, hand to the chest", "a tense held breath"),
    "social.romantic_tension": Nuance("social", "eyes meeting then darting away, slight blush, breath held, small movements toward and away", "a casual friendly look"),
    "social.embarrassment": Nuance("social", "flushed cheeks, eyes down, hand hiding part of the face, shoulders drawn in", "a confident stance"),
    "social.determination": Nuance("social", "steady gaze forward, jaw set, chin up, firm upright posture", "a hesitant shifting look"),
    "social.longing": Nuance("social", "soft unfocused gaze toward the person or place, lips slightly parted, still body", "a busy distracted look"),
}

NUANCES: tuple[str, ...] = tuple(LEXICON)

INTENSITY = {1: "barely", 2: "slightly", 3: "clearly", 4: "strongly", 5: "overwhelmingly"}


def known_path(path: Any) -> list[dict[str, Any]]:
    """W5 ``nuance_path`` steps whose nuance is in the lexicon, with ``at`` held to 0..1.

    The staging schema sends a step's nuance as a plain string and ``at`` without bounds: the
    full-gate schema with a 51-value enum there was refused by Gemini as having too many states
    (QA Q1, 2026-11-14). So the lexicon is enforced here instead, before a path is described or
    voiced; ``check_performance`` reports what was dropped.
    """
    out = []
    for step in path or []:
        if not isinstance(step, dict) or step.get("nuance") not in LEXICON:
            continue
        at = step.get("at")
        at = min(max(float(at), 0.0), 1.0) if isinstance(at, (int, float)) and not isinstance(at, bool) else None
        out.append({**step, "at": at})
    return out


def lexicon_text() -> str:
    """The table as text, for the template hash (changing a cue changes the template)."""
    return "\n".join(f"{k}|{v.family}|{v.cues}|{v.not_cues}" for k, v in LEXICON.items())


def describe(nuance: str, intensity: int | None = None) -> str:
    """The cues of one nuance, weighted by intensity; the nuance name when it is unknown."""
    entry = LEXICON.get(nuance)
    if entry is None:
        return nuance
    weight = INTENSITY.get(intensity or 0)
    return f"{weight} {entry.cues}" if weight else entry.cues


def contrast(nuance: str) -> str | None:
    entry = LEXICON.get(nuance)
    return entry.not_cues if entry else None


# Batch 7 (intent rc3-episodes-are-silent-between-lines): the ElevenLabs v3 audio tag for a line
# spoken in a nuance, used when the PD set no delivery tag. Short, plain words the model reads.
TTS_TAGS: dict[str, str | None] = {
    "neutral.attentive": None,
    "neutral.calm": "calm",
    "laugh.genuine": "laughing",
    "laugh.sinister": "menacing",
    "laugh.nervous": "nervous laugh",
    "laugh.sarcastic": "sarcastic",
    "laugh.forced": "forced laugh",
    "laugh.quiet_amusement": "chuckles",
    "laugh.embarrassed": "embarrassed",
    "laugh.hysterical": "hysterical",
    "smile.warm": "warmly",
    "smile.joyful": "happy",
    "smile.sinister": "menacing",
    "smile.manipulative": "sweetly",
    "smile.masking": "forced cheer",
    "smile.sarcastic": "sarcastic",
    "smile.awkward": "awkward",
    "smile.sad": "wistful",
    "smile.relieved": "relieved",
    "smile.affectionate": "tender",
    "cry.grief": "crying",
    "cry.pain": "pained",
    "cry.joy": "tearful joy",
    "cry.fake": "fake crying",
    "cry.frustration": "frustrated",
    "cry.fear": "terrified",
    "cry.silent": "tearful",
    "cry.hysterical": "sobbing",
    "cry.suppressed": "holding back tears",
    "anger.open": "angry",
    "anger.suppressed": "through gritted teeth",
    "anger.cold": "cold",
    "fear.startle": "startled",
    "fear.dread": "fearful",
    "fear.panic": "panicked",
    "surprise.pleasant": "pleasantly surprised",
    "surprise.shock": "shocked",
    "cognition.confusion": "confused",
    "cognition.disbelief": "disbelieving",
    "cognition.suspicion": "suspicious",
    "cognition.realisation": "realizing",
    "cognition.thinking": "thoughtful",
    "social.jealousy": "jealous",
    "social.contempt": "contemptuous",
    "social.disgust": "disgusted",
    "social.guilt": "guilty",
    "social.relief": "relieved",
    "social.romantic_tension": "flustered",
    "social.embarrassment": "embarrassed",
    "social.determination": "determined",
    "social.longing": "longing",
}


def tts_tag(nuance: str | None, intensity: int | None) -> str | None:
    """The v3 tag word for a nuance, or None (unknown, neutral, or barely shown: intensity 1)."""
    if not nuance or (intensity is not None and intensity <= 1):
        return None
    return TTS_TAGS.get(nuance)
