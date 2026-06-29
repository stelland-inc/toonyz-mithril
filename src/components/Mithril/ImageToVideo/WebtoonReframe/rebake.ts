/**
 * Client-side re-bake of a contained webtoon panel at independent horizontal and
 * vertical sizes.
 *
 * The backend reframe output is the canonical "contain" image: the cleaned panel
 * art placed inside a portrait `targetWidth × targetHeight` frame (art at
 * `offsetX/offsetY` sized `scaledWidth × scaledHeight`, solid white everywhere
 * else). To let the user resize the art's width and height independently, we crop
 * that exact art rect out of the canonical image and re-paste it — centered and
 * stretched to the requested `wFrac × hFrac` of the frame — onto a fresh white
 * frame of the same size.
 *
 * Cropping always from the canonical (never from a prior re-bake) means resizing
 * is non-destructive: returning to the original size restores full quality with
 * no compounding resample loss.
 */
import type { WebtoonPlacement } from './types';

export interface RebakeResult {
  blob: Blob;
  placement: WebtoonPlacement;
  width: number;
  height: number;
}

/**
 * The canonical art's size as a fraction of the frame — the natural starting
 * point for the width/height resize controls.
 */
export function frameFractions(p: WebtoonPlacement): { wFrac: number; hFrac: number } {
  return {
    wFrac: Math.max(0, Math.min(1, p.scaledWidth / Math.max(1, p.targetWidth))),
    hFrac: Math.max(0, Math.min(1, p.scaledHeight / Math.max(1, p.targetHeight))),
  };
}

function loadImage(url: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    // The base URL is served same-origin via the S3 proxy, so this stays
    // untainted and the canvas can be exported with toBlob().
    img.crossOrigin = 'anonymous';
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load base image: ${url}`));
    img.src = url;
  });
}

/**
 * Re-bake `baseUrl` (the canonical contained image, described by `base`) so its
 * art occupies `wFrac` of the frame width and `hFrac` of the frame height
 * (each 0–1), centered, on a white background. Width and height are independent,
 * so the art may be stretched anisotropically.
 */
export async function rebakeContainedPanel(
  baseUrl: string,
  base: WebtoonPlacement,
  wFrac: number,
  hFrac: number
): Promise<RebakeResult> {
  const w = Math.max(0.05, Math.min(1, wFrac));
  const h = Math.max(0.05, Math.min(1, hFrac));
  const img = await loadImage(baseUrl);

  const targetW = Math.max(1, Math.round(base.targetWidth));
  const targetH = Math.max(1, Math.round(base.targetHeight));

  // New art size = requested fraction of each frame dimension, re-centered.
  const newScaledW = Math.max(1, Math.round(targetW * w));
  const newScaledH = Math.max(1, Math.round(targetH * h));
  const offsetX = Math.round((targetW - newScaledW) / 2);
  const offsetY = Math.round((targetH - newScaledH) / 2);

  const canvas = document.createElement('canvas');
  canvas.width = targetW;
  canvas.height = targetH;
  const ctx = canvas.getContext('2d');
  if (!ctx) throw new Error('2D canvas context unavailable');

  ctx.fillStyle = '#ffffff';
  ctx.fillRect(0, 0, targetW, targetH);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';

  // The canonical image may have been decoded at a native resolution that
  // differs from targetW/targetH; map the source art rect (in frame coordinates)
  // into the base image's actual pixel space.
  const srcScaleX = img.naturalWidth / targetW;
  const srcScaleY = img.naturalHeight / targetH;
  const sx = base.offsetX * srcScaleX;
  const sy = base.offsetY * srcScaleY;
  const sw = Math.max(1, base.scaledWidth * srcScaleX);
  const sh = Math.max(1, base.scaledHeight * srcScaleY);

  ctx.drawImage(img, sx, sy, sw, sh, offsetX, offsetY, newScaledW, newScaledH);

  const blob = await new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(
      (b) => (b ? resolve(b) : reject(new Error('canvas.toBlob produced no blob'))),
      'image/png'
    )
  );

  const placement: WebtoonPlacement = {
    targetWidth: targetW,
    targetHeight: targetH,
    offsetX,
    offsetY,
    scaledWidth: newScaledW,
    scaledHeight: newScaledH,
    origWidth: base.origWidth,
    origHeight: base.origHeight,
  };

  return { blob, placement, width: targetW, height: targetH };
}
