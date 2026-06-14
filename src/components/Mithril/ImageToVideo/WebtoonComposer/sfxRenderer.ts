import type { SfxItem } from './types';

const LINE_HEIGHT_FACTOR = 1.2;

/** Canonical font string for an SFX item (single source for DOM + canvas). */
export function sfxFontString(sfx: Pick<SfxItem, 'fontSize' | 'fontFamily'>): string {
  return `bold ${sfx.fontSize}px "${sfx.fontFamily}", sans-serif`;
}

export interface SfxTextMetrics {
  width: number;
  height: number;
  lines: string[];
  lineHeight: number;
}

/** Measure text bounds. Uses real measureText when a ctx is given; otherwise
 *  approximates width from the longest line length. */
export function measureSfxText(
  sfx: Pick<SfxItem, 'text' | 'fontSize' | 'fontFamily'>,
  ctx?: CanvasRenderingContext2D
): SfxTextMetrics {
  const lines = sfx.text.split('\n');
  const lineHeight = sfx.fontSize * LINE_HEIGHT_FACTOR;
  let width: number;
  if (ctx) {
    const prevFont = ctx.font;
    ctx.font = sfxFontString(sfx);
    width = lines.reduce((m, l) => Math.max(m, ctx.measureText(l).width), 0);
    ctx.font = prevFont;
  } else {
    const longest = lines.reduce((m, l) => Math.max(m, l.length), 0);
    width = longest * sfx.fontSize * 0.8;
  }
  return { width, height: lines.length * lineHeight, lines, lineHeight };
}

/** Apply the shared SFX transform (translate -> rotate -> skewX) to ctx.
 *  Caller owns save()/restore() and passes an already slice-adjusted y. */
export function applySfxTransform(
  ctx: CanvasRenderingContext2D,
  t: { x: number; y: number; rotation: number; skewX: number }
): void {
  ctx.translate(t.x, t.y);
  ctx.rotate((t.rotation * Math.PI) / 180);
  ctx.transform(1, 0, Math.tan((t.skewX * Math.PI) / 180), 1, 0, 0);
}

/** Paint an editable SFX centered on the current origin. Caller has applied the
 *  transform and saved ctx. BASELINE ONLY — stroke then fill, matching the
 *  pre-refactor inline loop exactly. (Effect passes land in PR3.) */
export function paintEditableSfx(ctx: CanvasRenderingContext2D, sfx: SfxItem): void {
  ctx.font = sfxFontString(sfx);
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';

  const lines = sfx.text.split('\n');
  const lineH = sfx.fontSize * LINE_HEIGHT_FACTOR;
  const totalH = lines.length * lineH;
  const startOffY = -(totalH / 2) + lineH / 2;

  for (let i = 0; i < lines.length; i++) {
    const ly = startOffY + i * lineH;
    if (sfx.strokeWidth > 0) {
      ctx.strokeStyle = sfx.strokeColor;
      ctx.lineWidth = sfx.strokeWidth * 2;
      ctx.strokeText(lines[i], 0, ly);
    }
    ctx.fillStyle = sfx.color;
    ctx.fillText(lines[i], 0, ly);
  }
}
