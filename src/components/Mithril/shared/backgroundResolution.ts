// Frame -> background set resolution, keyed by the storyboard location number.
//
// A frame's `backgroundId` is an "<locationNumber>-<angleIndex>" slot (e.g.
// "3-1"), where the location number is assigned by the storyboard LLM. The
// background sheet doc carries that number in `locationNumber`; its `id` is a
// random Firestore doc id and its `name` is user-renameable, so neither can be
// the resolution key (#768 / B5-b).
//
// Sheets written before `locationNumber` existed fall back to parsing the
// generated "Background N" name — that is the field the old call sites read,
// so legacy projects resolve exactly as they did. Renaming such a sheet still
// breaks it; renaming any sheet created after this change does not.

export interface BackgroundSlot {
  locationNumber: string;
  angleIndex: number;
}

export function parseBackgroundSlot(backgroundId: string): BackgroundSlot | null {
  const match = backgroundId.match(/^(\d+)-(\d+)$/);
  if (!match) return null;
  return { locationNumber: match[1], angleIndex: parseInt(match[2], 10) - 1 };
}

interface BackgroundLike {
  name: string;
  partIndex?: number;
  locationNumber?: string;
}

/**
 * The storyboard location number this sheet answers to, or "" when it has
 * none (analysis-derived sheets are named after the place, not "Background N",
 * and never carried a number).
 */
export function getBackgroundLocationNumber(bg: BackgroundLike): string {
  if (bg.locationNumber) return bg.locationNumber;
  return bg.name.match(/background\s+(\d+)/i)?.[1] ?? "";
}

/**
 * Slot label for the asset lists ("3-1"). Falls back to the sheet's position
 * in the sorted list when it has no location number, matching what the UI
 * showed before.
 */
export function getBackgroundSlotNumber(bg: BackgroundLike, fallbackIndex: number): string {
  return getBackgroundLocationNumber(bg) || String(fallbackIndex + 1);
}

/**
 * Backgrounds matching a frame's backgroundId slot, sorted so the
 * preferred part's background comes first (reused backgrounds from
 * other parts stay available as fallbacks).
 */
export function resolveBackgroundForFrame<T extends BackgroundLike>(
  frameBackgroundId: string,
  backgrounds: T[],
  preferredPartIndex = 0
): T[] {
  const slot = parseBackgroundSlot(frameBackgroundId);
  if (!slot) return [];
  return backgrounds
    .filter((bg) => getBackgroundLocationNumber(bg) === slot.locationNumber)
    .sort((a, b) => {
      const aPriority = (a.partIndex ?? 0) === preferredPartIndex ? 0 : 1;
      const bPriority = (b.partIndex ?? 0) === preferredPartIndex ? 0 : 1;
      if (aPriority !== bPriority) return aPriority - bPriority;
      return (a.partIndex ?? 0) - (b.partIndex ?? 0);
    });
}

interface BackgroundWithAngles {
  masterImageRef?: string;
  angles: { angle: string; imageRef: string }[];
}

/**
 * Reference image for a frame's background slot: the requested angle's image when it
 * exists, otherwise the location's master image. Angle views are optional, so a slot
 * pointing at an angle that was never generated must not silently drop the background.
 */
export function pickBackgroundReference(
  bg: BackgroundWithAngles | undefined,
  angleIndex: number
): { imageRef: string; isMasterFallback: boolean } | null {
  if (!bg) return null;
  const angleRef = bg.angles?.[angleIndex]?.imageRef;
  if (angleRef) return { imageRef: angleRef, isMasterFallback: false };
  if (bg.masterImageRef) return { imageRef: bg.masterImageRef, isMasterFallback: true };
  return null;
}


/**
 * Angle list for asset panels. Background sheets are master-only now, so a sheet
 * with a master image but no generated angle image is presented as ONE asset (the
 * master); sheets that still carry angle images (legacy multi-angle) are returned
 * unchanged.
 */
export function anglesWithMasterFallback(
  angles: { angle: string; imageRef: string }[] | undefined,
  masterImageRef: string | undefined,
  masterLabel: string
): { angle: string; imageRef: string }[] {
  const list = angles ?? [];
  if (masterImageRef && !list.some((a) => !!a.imageRef)) {
    return [{ angle: masterLabel, imageRef: masterImageRef }];
  }
  return list;
}

interface FrameBackgroundSource {
  name: string;
  partIndex?: number;
  locationNumber?: string;
  masterImageRef?: string;
  angles: { angle: string; imageRef: string }[];
}

/**
 * The background image a frame refers to, with the name it is known by: a locally uploaded background with
 * that id first, then the storyboard slot's sheet (requested angle, else the location master), then a raw
 * angle name typed by hand. Null when none has an image. Same lookup the scene-image stages used inline.
 */
export function resolveFrameBackgroundRef(
  backgroundId: string,
  partIndex: number,
  localBackgrounds: { id: string; name: string; imageUrl?: string | null }[],
  backgrounds: FrameBackgroundSource[],
): { url: string; name: string } | null {
  if (!backgroundId) return null;
  const local = localBackgrounds.find((a) => a.id === backgroundId);
  if (local?.imageUrl) return { url: local.imageUrl, name: local.name };

  const slot = parseBackgroundSlot(backgroundId);
  if (slot) {
    const candidates = resolveBackgroundForFrame(backgroundId, backgrounds, partIndex);
    const matched = candidates.find((bg) => !!bg.angles[slot.angleIndex]?.imageRef) ?? candidates[0];
    const url = matched?.angles?.[slot.angleIndex]?.imageRef || matched?.masterImageRef || '';
    return url ? { url, name: matched.name } : null;
  }
  for (const bg of backgrounds) {
    const angle = bg.angles.find((a) => a.angle === backgroundId);
    if (angle?.imageRef) return { url: angle.imageRef, name: bg.name };
  }
  return null;
}
