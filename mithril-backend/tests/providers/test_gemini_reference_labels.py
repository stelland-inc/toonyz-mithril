"""Gemini names each reference image to the model when labels are provided."""

from app.providers.image.base import ImageGenerateRequest
from app.providers.image.gemini import named_references, reference_intro


def _request(**kwargs) -> ImageGenerateRequest:
    return ImageGenerateRequest(prompt="[C_hero] runs", reference_images=[b"a", b"b"], **kwargs)


def test_labels_apply_only_when_complete():
    assert named_references(_request(reference_labels=["Character: Hero", "Background 1-3"]))
    assert not named_references(_request())  # no labels -> old generic caption
    assert not named_references(_request(reference_labels=["Character: Hero"]))  # misaligned -> ignored
    assert not named_references(_request(reference_labels=["", " "]))  # all empty


def test_intro_line_names_the_image():
    assert reference_intro(0, "Character: Hero") == "Reference image 1 — Character: Hero:"
    assert reference_intro(2, "") == "Reference image 3 — reference:"
