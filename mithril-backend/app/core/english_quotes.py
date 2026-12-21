"""An English quote as the story prints it.

An English novel is printed with curly apostrophes and quotation marks and long dashes; a model copies "didn\u2019t" as "didn't".
``rc3_step3_facts.check_quote`` takes a quote only as it stands in the text, so a stated fact would become a guess. The
quote is written here with the text's own marks first; nothing else of it is forgiven, and ``check_quote`` still decides.
A quote with Korean in it is never changed. Pure.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_step3_facts as facts

_TYPED = str.maketrans({"\u2018": "'", "\u2019": "'", "\u02bc": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})
_KOREAN = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")


def as_printed(quote: Any, paragraph: Any, paragraphs: list[dict[str, str]]) -> Any:
    """``quote`` with the marks of the paragraph that holds it (the one named first); as given when none does."""
    if not isinstance(quote, str) or _KOREAN.search(quote) or not facts.plain(quote):
        return quote
    wanted = facts.plain(quote)
    texts = [(p["id"], facts.plain(p["text"])) for p in paragraphs]
    if any(wanted in text for _, text in texts):
        return quote
    typed = wanted.translate(_TYPED)
    for _, text in sorted(texts, key=lambda item: item[0] != paragraph):
        at = text.translate(_TYPED).find(typed)
        if at >= 0:
            return text[at:at + len(wanted)]
    return quote
