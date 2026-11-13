"""Batch 12, intent rc3-sheets-are-orphaned-when-an-id-changes: sheets linked to renamed IDs."""

from app.core import rc3_direction


def test_a_sheet_stands_for_its_own_id_and_every_linked_alias():
    props = [
        {"id": "p1", "name": "C_NARIN", "category": "character", "designSheetImageRef": "https://cdn/n.png",
         "rc3Aliases": ["C_NARIN_PRESENT", "C_NARIN", ""]},
        {"id": "p2", "name": "I_OLD_BAG", "category": "object", "designSheetImageRef": "https://cdn/b.png",
         "rc3Aliases": ["I_BAG"]},
    ]
    backgrounds = [
        {"id": "b1", "name": "dream", "matchedLocationId": "L_NEW_DREAMSCAPE", "rc3Aliases": ["L_NEW_DREAM_FIELD"],
         "angles": [{"angle": "medium", "imageRef": "https://cdn/d.png"}]},
    ]
    out = rc3_direction.build_assets(props, backgrounds, items=["I_BAG"])
    sources = out["assetSources"]
    assert sources["CHAR:C_NARIN"]["docId"] == sources["CHAR:C_NARIN_PRESENT"]["docId"] == "p1"
    assert sources["ITEM:I_BAG"]["docId"] == "p2" and "ITEM:I_OLD_BAG" not in sources  # not reached
    assert sources["BG:L_NEW_DREAM_FIELD"]["docId"] == sources["BG:L_NEW_DREAMSCAPE"]["docId"] == "b1"
    assert out["unlinked"] == [] and out["unused"] == []


def test_without_aliases_the_assets_are_unchanged():
    props = [{"id": "p1", "name": "C_NARIN", "category": "character", "designSheetImageRef": "https://cdn/n.png"}]
    out = rc3_direction.build_assets(props, [])
    assert [a["asset_id"] for a in out["assets"]] == ["CHAR:C_NARIN"]
