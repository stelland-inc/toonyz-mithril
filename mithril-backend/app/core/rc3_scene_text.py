"""RC3 on-screen text (#1037): find written lines in the script, carry them to shots, draw a card.

Pure except ``render_card`` (Pillow). No model call, no credits, no Firestore.

A *scene text* entry is ``{id, beatId, itemId, text, source}``. ``find`` builds the list from the
script (D2), ``shots_for`` says which shots show an entry (D5), ``shot_texts`` is the D9 record
a frame or clip is made with, ``render_card`` draws the exact words (D6), ``matches`` is the
read-back compare (D8).
"""

from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from typing import Any

from app.core import rc3_direction
from app.prompts.rc3 import contracts

ITEM_ID_PREFIX = rc3_direction.ITEM_ID_PREFIX
ITEM_ASSET_PREFIX = "ITEM:"

# Open quote -> close quote. A span is quoted text followed within a few characters by a
# "written" verb. Speech quotes are not followed by these verbs, so they do not match.
_QUOTES = {"'": "'", '"': '"', "‘": "’", "“": "”", "「": "」"}
_VERBS = "적혀|적힌|적혔|적어|쓰여|쓰인|쓰였|새겨|새긴"
_GAP = r".{0,6}?"
_SPAN = re.compile(
    "|".join(
        f"{re.escape(o)}([^{re.escape(o + c)}]+?){re.escape(c)}(?:이?라고|라는)?{_GAP}(?:{_VERBS})"
        for o, c in _QUOTES.items()
    )
)

# English, where the verb comes before the words as often as after ("The sign reads 'No Entry'", "a note that says “Back
# soon”", "with the words “Closed” painted on the glass", "'R.I.P.' is carved into the stone"). "Says" and "reads" are
# also what a person does, so they count only with a written thing as their subject. A straight single quote is an
# apostrophe inside a word ("didn't", "the boys' room" opens nothing). Nothing here matches a Korean sentence.
_Q_EN = (r"(?:(?<!\w)'(?=\S)(?P<{0}1>(?:[^'\n]|(?<=\w)'(?=\w)){{1,200}}?)(?<=\S)'(?!\w)|\"(?P<{0}2>[^\"\n]{{1,200}}?)\"|"
         r"(?<!\w)‘(?P<{0}3>(?:[^‘’\n]|(?<=\w)’(?=\w)){{1,200}}?)’(?!\w)|“(?P<{0}4>[^“”\n]{{1,200}}?)”)")
_THING_EN = (r"(?:signs?|signboards?|signposts?|notes?|notices?|letters?|postcards?|cards?|posters?|banners?|placards?|plaques?|"
             r"labels?|stickers?|tags?|nameplates?|name\s+tags?|headlines?|captions?|inscriptions?|screens?|displays?|monitors?|"
             r"billboards?|(?<!voice\s)messages?|texts?|emails?|e-mails?|notifications?|memos?|tickets?|receipts?|envelopes?|"
             r"covers?|pages?|scrolls?|graffiti|lettering|writing|handwriting|words?|diary|notebook|document|contract|certificate|"
             r"calendar|whiteboard|blackboard|chalkboard|tombstone|gravestone|headstone|engraving|subject\s+line|text\s+message)")
_WROTE_EN = (r"(?:written|handwritten|carved|engraved|etched|inscribed|printed|scrawled|scribbled|painted|stamped|stitched|"
             r"embroidered|embossed|stencil(?:l)?ed|spray-painted|typed|chalked)")
_SOFT_EN = r"(?:(?:\w+ly|still|just|only|now|once|also|freshly|boldly)\s+){0,2}"
_ASIDE_EN = (r"(?:\s+(?:on|in|at|above|below|beside|by|from|over|under|to|of|across|near|behind|inside|outside|into|onto)\s+"
             r"(?:(?:the|a|an|her|his|their|its|this|that)\s+)?[\w'’-]+(?:\s+(?!and\b|but\b|then\b|who\b)[\w'’-]+){0,2}?)?")
_SPAN_EN = tuple(re.compile(p, re.I) for p in (
    # the written thing says it
    rf"(?<!\w)(?P<thing>{_THING_EN}){_ASIDE_EN}\s*,?\s+(?:(?:that|which)\s+)?{_SOFT_EN}"
    r"(?P<verb>reads?|reading|says?|saying|spells?|spelling(?:\s+out)?|shows?|showing|displays?|displaying|bears?|bearing)\s*[,:]?\s*"
    r"(?:(?:the|a)\s+(?:words?|letters|name|title|message|inscription|line|text)\s*[,:]?\s*)?" + _Q_EN.format("a"),
    # it carries the words
    rf"(?<!\w)(?:{_THING_EN}|\w+)\s+(?:with|bearing|bears|carrying)\s+the\s+(?:words?|letters|inscription|message|line)\s*[,:]?\s*"
    + _Q_EN.format("b") + r"(?=\s+(?:on|" + _WROTE_EN + r")\b)",
    # the words, then how they are written
    _Q_EN.format("c") + r"\s*,?\s*(?:(?:is|are|was|were|has\s+been|have\s+been|had\s+been|appears?|stands?)\s+)?" + _SOFT_EN
    + _WROTE_EN + r"\b",
    # how they are written, then the words
    rf"\b{_WROTE_EN}\b{_ASIDE_EN}\s*(?:,\s*|:\s*|\s(?:is|are|with)\s+)?\s*(?:the\s+(?:words?|letters|name|message)\s*[,:]?\s*)?"
    + _Q_EN.format("d"),
))
# "The man on the screen says": the thing only says where the speaker is.
_PLACE_OF_SPEAKER = re.compile(r"\b(?:on|in|from|behind|at|near|by|with|holding|beside|under|to|over|reading|through|of)\s+"
                               r"(?:(?:the|a|an|her|his|their|its|this|that)\s+)?(?:[\w'’-]+\s+){0,2}$", re.I)
_SAID_ALOUD = re.compile(r"^(?:say|read$|reads$|show|display|bear)", re.I)

CARD_SIZE = (1024, 768)
PAPER = (245, 240, 226)
INK = (35, 32, 30)
FONT_PATH = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "NotoSansKR-Variable.ttf"

_DROP = re.compile(r"[\s\W_]+", re.UNICODE)


def normalize(text: str) -> str:
    """Drop spaces and punctuation; case folded (D8 compare)."""
    return _DROP.sub("", text or "").casefold()


def matches(expected: str, seen: str) -> bool:
    """Exact after ``normalize``."""
    return bool(normalize(expected)) and normalize(expected) == normalize(seen)


def _lines(script: dict[str, Any]) -> list[tuple[dict[str, Any], str]]:
    """Every (beat, quoted text) pair the finder matches, in script order."""
    found: list[tuple[dict[str, Any], str]] = []
    for beat in contracts.beats(script) if script else []:
        text = beat.get("text") or ""
        spans = [(m.start(k), m.group(k)) for m in _SPAN.finditer(text) for k in range(1, len(_QUOTES) + 1) if m.group(k)]
        known = {at for at, _said in spans}
        spans += [(at, said) for at, said in _written_en(text) if at not in known]
        found += [(beat, said.strip()) for _at, said in sorted(spans) if said.strip()]
    return found


def _written_en(text: str) -> list[tuple[int, str]]:
    """``[(position, words)]`` of each written line an English sentence quotes, each once."""
    out: dict[int, str] = {}
    for pattern in _SPAN_EN:
        at = 0
        while m := pattern.search(text, at):
            at = m.start() + 1  # a match that is refused may hide the next one
            groups = m.groupdict()
            key = next(k for k, v in groups.items() if v and k[-1].isdigit())
            if groups.get("thing") and _SAID_ALOUD.match(groups["verb"]) and _PLACE_OF_SPEAKER.search(text[:m.start("thing")]):
                continue
            if not any(a <= m.start(key) < a + len(said) for a, said in out.items()):
                out[m.start(key)] = groups[key]
    return list(out.items())


def item_for(
    beat: dict[str, Any],
    item_refs: dict[str, list[str]] | None = None,
    script: dict[str, Any] | None = None,
    shot_asset_ids: list[str] | None = None,
) -> str:
    """The item a beat's written line is on (D3), or ``""`` when none can be told.

    1. the ``I_…`` ref in the beat's ``actor_refs``;
    2. the beat's single item reached through ``sourceItemRefs``;
    3. the single ``ITEM:`` asset of the beat's shot, when ``shot_asset_ids`` is given.
    """
    for ref in beat.get("actor_refs") or []:
        if rc3_direction.is_item_ref(ref):
            return str(ref)
    if script is not None and item_refs:
        reached = rc3_direction.beat_items(script, item_refs).get(beat.get("beat_id"), [])
        if len(reached) == 1:
            return reached[0]
    if shot_asset_ids is not None:
        items = [a for a in shot_asset_ids if a.startswith(ITEM_ASSET_PREFIX)]
        if len(items) == 1:
            return items[0][len(ITEM_ASSET_PREFIX):]
    return ""


def find(script: dict[str, Any], item_refs: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """Scene text entries for the script (D2, D3). One per match; ids ``ST1``, ``ST2``…"""
    out = []
    for n, (beat, text) in enumerate(_lines(script), start=1):
        out.append(
            {
                "id": f"ST{n}",
                "beatId": beat.get("beat_id"),
                "itemId": item_for(beat, item_refs, script),
                "text": text,
                "source": "auto",
            }
        )
    return out


def shots_for(entry: dict[str, Any], direction: dict[str, Any]) -> list[str]:
    """Shot ids that show ``entry``: their ``primary_beat_ids`` contain its ``beatId`` (D5)."""
    return [
        s.get("shot_id")
        for s in (direction or {}).get("shots") or []
        if entry.get("beatId") in (s.get("primary_beat_ids") or [])
    ]


def shot_texts(
    shot: dict[str, Any],
    entries: list[dict[str, Any]] | None,
    script: dict[str, Any] | None = None,
    item_refs: dict[str, list[str]] | None = None,
) -> dict[str, str]:
    """``{itemId: text}`` a shot shows now (D5, D9). Entries with no item or no text are skipped.

    An entry with no item takes the shot's single ``ITEM:`` asset, as ``item_for`` rule 3.
    Two entries on the same item in one shot join with a newline, in entry order.
    """
    beats = {b.get("beat_id"): b for b in contracts.beats(script)} if script else {}
    out: dict[str, str] = {}
    for entry in entries or []:
        text = (entry.get("text") or "").strip()
        if not text or entry.get("beatId") not in (shot.get("primary_beat_ids") or []):
            continue
        item = entry.get("itemId") or item_for(
            beats.get(entry.get("beatId")) or {}, item_refs, script, shot.get("asset_ids") or []
        )
        if not item:
            continue
        out[item] = f"{out[item]}\n{text}" if item in out else text
    return out


def texts_by_shot(
    direction: dict[str, Any],
    entries: list[dict[str, Any]] | None,
    script: dict[str, Any] | None = None,
    item_refs: dict[str, list[str]] | None = None,
) -> dict[str, dict[str, str]]:
    """``{shotId: {itemId: text}}`` for every shot of the direction (D5, D9); ``{}`` for no text."""
    return {
        s.get("shot_id"): shot_texts(s, entries, script, item_refs)
        for s in (direction or {}).get("shots") or []
    }


def current(recorded: dict[str, str] | None, now: dict[str, str] | None) -> bool:
    """D9: what a frame or clip was made with equals what its shot shows now.

    An old doc with no record reads as ``{}``, so turning the gate on stales only shots that now
    carry text.
    """
    return (recorded or {}) == (now or {})


def item_name(names: dict[str, str] | list[dict[str, Any]] | None, item_id: str) -> str | None:
    """The readable name of ``item_id`` from reference rows (``assetId``/``name``) or ``{assetId: name}``.

    Matches on the entity, so an item sheet carrying a ``CHAR:`` tag (known tag bug) is still found.
    A name that is only the ID itself is not a readable name.
    """
    rows = (
        [{"assetId": k, "name": v} for k, v in names.items()]
        if isinstance(names, dict)
        else list(names or [])
    )
    for row in rows:
        if str(row.get("assetId") or "").endswith(f":{item_id}"):
            name = (row.get("name") or "").strip()
            if name and name != item_id:
                return name
    return None


def card_line(n: int, name: str | None, text: str) -> str:
    """D7 clip roster line; English, Hangul only inside the quotes."""
    what = name or "the item"
    return f"Image {n}: the words written on {what}. Show exactly '{text}' on it; add no other writing."


def frame_sentence(name: str | None, text: str) -> str:
    """One fixed sentence added to the text sent to the image model (not stored as ``prompt``)."""
    what = name or "the paper note"
    return f"The words written on {what} read exactly '{text}'; no other writing on it."


def card_label(name: str | None, text: str) -> str:
    """Label of the card among a frame's reference images."""
    what = name or "the item"
    return f"the words written on {what} (show exactly '{text}')"


READ_FRACTIONS = (0.15, 0.50, 0.85)


def read_timestamps(duration: float) -> list[float]:
    """Seconds into the clip at 15 / 50 / 85 % (D8); ``[]`` for a clip with no length."""
    return [round(duration * f, 3) for f in READ_FRACTIONS] if duration and duration > 0 else []


def check_result(expected: list[str], frames: list[dict[str, Any]]) -> dict[str, Any]:
    """D8 verdict from what the reader saw. ``frames``: ``[{at, seen: [text, ...]}]``.

    ``ok`` when every expected text appears exactly (``matches``) in at least one frame and no
    frame shows writing that is none of the expected texts. Text may appear mid-shot, so one
    frame is enough; any other writing in any frame fails.
    """
    seen_all = [text for frame in frames for text in (frame.get("seen") or []) if normalize(text)]
    found_all = all(any(matches(e, s) for s in seen_all) for e in expected)
    stray = any(not any(matches(e, s) for e in expected) for s in seen_all)
    return {"expected": list(expected), "frames": frames, "ok": bool(expected) and found_all and not stray}


def card_key(text: str) -> str:
    """Same text, same file name (D6)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _wrap(draw: Any, text: str, font: Any, width: int) -> list[str]:
    """Wrap at spaces; a single word wider than the card breaks by character."""
    lines: list[str] = []
    for paragraph in text.split(chr(10)):
        line = ""
        for word in paragraph.split(" "):
            candidate = f"{line} {word}" if line else word
            if draw.textlength(candidate, font=font) <= width:
                line = candidate
                continue
            if line:
                lines.append(line)
                line = ""
            for ch in word:
                if line and draw.textlength(line + ch, font=font) > width:
                    lines.append(line)
                    line = ""
                line += ch
        lines.append(line)
    return lines


def _font(size: int) -> Any:
    from PIL import ImageFont

    font = ImageFont.truetype(str(FONT_PATH), size)
    try:  # variable font: default axis is Thin; ink on paper wants a solid weight
        font.set_variation_by_axes([600])
    except (OSError, AttributeError):
        pass
    return font


def render_card(text: str) -> bytes:
    """PNG of ``text`` on plain paper, Noto Sans KR, centered, wrapped (D6)."""
    from PIL import Image, ImageDraw

    image = Image.new("RGB", CARD_SIZE, PAPER)
    draw = ImageDraw.Draw(image)
    margin = 96
    width = CARD_SIZE[0] - 2 * margin
    size = 72
    while True:
        font = _font(size)
        lines = _wrap(draw, text, font, width)
        line_h = int(size * 1.4)
        if (len(lines) * line_h <= CARD_SIZE[1] - 2 * margin) or size <= 28:
            break
        size -= 4
    top = (CARD_SIZE[1] - len(lines) * line_h) // 2
    for i, line in enumerate(lines):
        w = draw.textlength(line, font=font)
        draw.text(((CARD_SIZE[0] - w) / 2, top + i * line_h), line, font=font, fill=INK)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()
