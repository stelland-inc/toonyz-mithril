"""S3-007 (owner decisions O-7..O-10, 2026-11-23): shared pieces for the route tests of sheet image pinning.

Every refusing route goes through ``changed_sheets``. With both switches on, a direction marked ``sheetPinImage`` is
refused when its pinned image is no longer on the sheet (a new address), and is not refused for a cache-busting
``?t=`` (O-7); an unmarked direction is never refused for its image (O-8, forward only).
"""

import copy

import pytest

from app.config import get_settings
from app.core import rc3_direction

ADDRESS = "https://cdn/a.png"
NEW_ADDRESS = "https://cdn/a-2.png"
CACHE_BUST = ADDRESS + "?t=1763712000000"

# A prop sheet whose description and stamp never change in these tests, so only the image can.
IMAGE_PIN = {
    "assetSources": {"CHAR:A": {"sheetType": "prop", "docId": "p1", "imageRef": ADDRESS}},
    "sheetPin": {"CHAR:A": {"description": "tall", "drawnAt": None}},
}
MARKED = {**IMAGE_PIN, rc3_direction.SHEET_PIN_IMAGE_MARK: True}

# (the direction's sheet fields, the sheet's address now, refused)
ROUTE_CASES = [
    pytest.param(MARKED, NEW_ADDRESS, True, id="marked-new-address-refused"),
    pytest.param(MARKED, CACHE_BUST, False, id="marked-cache-bust-passes"),
    pytest.param(IMAGE_PIN, NEW_ADDRESS, False, id="unmarked-new-address-passes"),
]


def pin(direction_fields: dict) -> dict:
    return copy.deepcopy(direction_fields)


def enforce(monkeypatch) -> None:
    """Both switches on (O-10: enforcement counts only with the foundation switch)."""
    settings = get_settings()
    monkeypatch.setattr(settings, "rc3_step3_foundation_enabled", True)
    monkeypatch.setattr(settings, "rc3_step3_sheet_pin_enforcement_enabled", True)


def image_docs(target, address: str):
    """Give a fake run service the three sheet lists: prop ``p1`` with the pinned description and ``address``."""

    async def characters(project_id):
        return [{"id": "p1", "description": "tall", "designSheetImageRef": address}]

    async def empty(project_id):
        return []

    target.list_character_props = characters
    target.list_object_props = empty
    target.list_backgrounds = empty
    return target
