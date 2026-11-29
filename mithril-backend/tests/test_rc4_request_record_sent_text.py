"""C-04, review M-1: the keyframe record digests every text part Gemini receives.

``gemini.sent_text(request)`` must equal, part for part, the text parts ``generate_image`` hands the SDK (captured
through the fake SDK of ``test_image_reference_roles``), for every header mode, with and without a style prompt, style
anchors, identity anchors, negatives, an edit source and a layout page. ``generate_image`` itself is unchanged
(the parts-capture tests of #967 still pass). Offline, $0.
"""

from __future__ import annotations

import itertools

import pytest

from app.providers.image import gemini
from app.providers.image.base import ImageGenerateRequest
from tests.test_image_reference_roles import PNG, capture_parts, texts


def _request(**kw):
    base = dict(prompt="C_A at the window", style_prompt="2D anime", reference_images=[PNG, PNG],
                reference_labels=["Character: A", "Background: B"])
    return ImageGenerateRequest(**{**base, **kw})


CASES = {
    "named": dict(),
    "prop": dict(reference_labels=[]),
    "pose": dict(subject_is_character=True),
    "roles": dict(reference_roles=["sheet", "background"], reference_roles_always=True),
    "roles-continuity": dict(reference_roles=["sheet", "continuity"], reference_roles_always=True),
    "none": dict(reference_images=[], reference_labels=[]),
    "unstyled": dict(style_prompt=None),
    "anchors": dict(anchor_images=[PNG], identity_anchor_images=[PNG], negative_reference_images=[PNG]),
    "edit-layout": dict(edit_image=PNG, layout_page_image=PNG),
}


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("gate", [False, True])
def test_sent_text_is_exactly_the_text_parts_gemini_receives(monkeypatch, case, gate):
    request = _request(**CASES[case])
    parts = capture_parts(monkeypatch, request, gate=gate)
    assert gemini.sent_text(request).split(gemini.SENT_TEXT_SEPARATOR) == texts(parts)


def test_the_header_mode_names_the_header_that_is_sent(monkeypatch):
    words = {"roles": "REFERENCE IMAGES —", "pose": "POSE REFERENCE IMAGES", "named": "NAMED REFERENCE IMAGES",
             "prop": "PROP REFERENCE IMAGES"}
    for case in ("named", "prop", "pose", "roles", "none"):
        request = _request(**CASES[case])
        capture_parts(monkeypatch, request, gate=False)  # the same settings stand-in role_references reads
        mode = gemini.reference_header(request)
        assert mode == (None if case == "none" else case)
        if mode:
            assert words[mode] in gemini.sent_text(request)


def test_a_style_prompt_or_header_change_is_a_different_text(monkeypatch):
    capture_parts(monkeypatch, _request(), gate=False)
    a, b = gemini.sent_text(_request()), gemini.sent_text(_request(style_prompt="ink"))
    c = gemini.sent_text(_request(reference_roles=["sheet", "background"], reference_roles_always=True))
    assert len({a, b, c}) == 3


def test_templates_and_separator():
    capture = _request(style_prompt=None)
    out = gemini.text_templates(capture)
    assert out["imagePrompt"] == "image_generation:v1" and out["referenceRoles"] == "image_reference_roles:v5"
    assert out["styled"] is False and gemini.text_templates(_request())["styled"] is True
    assert gemini.SENT_TEXT_SEPARATOR == "\x1e"
    for case in CASES.values():
        r = _request(**case)
        assert all(gemini.SENT_TEXT_SEPARATOR not in t for t in (r.prompt, r.style_prompt or ""))


def test_sent_text_logs_nothing(caplog):
    import logging

    with caplog.at_level(logging.DEBUG):
        for case in itertools.islice(CASES.values(), 3):
            gemini.sent_text(_request(**case))
    assert not [r for r in caplog.records if r.name.startswith("app.providers.image.gemini")]
