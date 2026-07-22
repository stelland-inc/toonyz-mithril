"""BG angle distance-band table (#628/#629).

Single source of truth for the per-slot distance band + anchor-object frame-height
ratio baked into the angle prompts (src/components/Mithril/BgSheetGenerator/index.tsx,
src/app/api/generate_bg_sheet/plan-prompts/route.ts). The copy-detector and
anchor-ratio checks in #629 key off this table so the gate and the prompt template
never drift apart.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class DepthBand:
    slot: str          # N-1 .. N-9
    band: str          # near | mid | far
    ratio: float | None  # target anchor-object frame-height fraction, None when no dominant object
    # Copy-detection phash similarity ceiling for this slot. N-1 is a slight closeup
    # of the same framing as the master, so it is legitimately near-identical -> high
    # threshold. Far/macro slots redraw the most -> low threshold. PD baseline 0.92.
    copy_threshold: float


# Keyed by BACKGROUND_ANGLES order (src/components/Mithril/BgSheetGenerator/index.tsx),
# which is also the N-1..N-9 order used by plan-prompts/route.ts.
BG_DEPTH_BANDS: dict[str, DepthBand] = {
    "Front View":        DepthBand("N-1", "mid", 0.35, copy_threshold=0.97),
    "Worm View":         DepthBand("N-2", "near", 0.50, copy_threshold=0.90),
    "Character A View":  DepthBand("N-3", "mid", 0.40, copy_threshold=0.90),
    "Character B View":  DepthBand("N-4", "mid", 0.40, copy_threshold=0.90),
    "Rear View":         DepthBand("N-5", "mid", 0.30, copy_threshold=0.90),
    "Bird's Eye View":   DepthBand("N-6", "far", None, copy_threshold=0.85),
    "Over-Shoulder A":   DepthBand("N-7", "mid", 0.40, copy_threshold=0.90),
    "Over-Shoulder B":   DepthBand("N-8", "mid", 0.40, copy_threshold=0.90),
    "Floor Close-up":    DepthBand("N-9", "near", None, copy_threshold=0.85),
}

# +/- tolerance around the target ratio before the anchor-ratio check flags off-band.
ANCHOR_RATIO_TOLERANCE = 0.12


def get_depth_band(angle: str) -> DepthBand | None:
    """Look up the depth band for a BG angle. None for unknown/legacy angle strings
    (e.g. storyboard angle IDs) -- callers should fail-open, not fail-closed."""
    return BG_DEPTH_BANDS.get(angle)
