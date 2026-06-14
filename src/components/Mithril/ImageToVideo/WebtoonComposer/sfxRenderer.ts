import type { SfxItem } from './types';

const LINE_HEIGHT_FACTOR = 1.2;

const clamp01 = (n: number): number => Math.min(1, Math.max(0, n));

/** Linear gradient across the text block, centered on the origin, by angle. */
function buildSfxGradient(
  ctx: CanvasRenderingContext2D,
  g: SfxItem['gradient'],
  width: number,
  height: number
): CanvasGradient {
  const rad = (g.angle * Math.PI) / 180;
  const hx = (Math.cos(rad) * width) / 2;
  const hy = (Math.sin(rad) * height) / 2;
  const grad = ctx.createLinearGradient(-hx, -hy, hx, hy);
  grad.addColorStop(0, g.from);
  grad.addColorStop(1, g.to);
  return grad;
}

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
 *  transform and saved ctx. Draw order back->front: outer glow -> motion blur ->
 *  extrude -> stroke -> fill. Each effect pass is scoped with save()/restore() so
 *  globalAlpha/shadow* never bleed into stroke/fill. With all effect flags off the
 *  output is byte-identical to the PR2 baseline (stroke-then-fill only). */
export function paintEditableSfx(ctx: CanvasRenderingContext2D, sfx: SfxItem): void {
  ctx.font = sfxFontString(sfx);
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.lineJoin = 'round';

  const { lines, lineHeight, width, height } = measureSfxText(sfx, ctx);
  const startOffY = -(height / 2) + lineHeight / 2;
  const lineY = (i: number): number => startOffY + i * lineHeight;

  // Pass 1: outer glow (behind everything).
  if (sfx.outerGlow.enabled && sfx.outerGlow.blur > 0) {
    ctx.save();
    ctx.globalAlpha = clamp01(sfx.outerGlow.opacity);
    ctx.shadowColor = sfx.outerGlow.color;
    ctx.shadowBlur = sfx.outerGlow.blur;
    ctx.fillStyle = sfx.outerGlow.color;
    for (let i = 0; i < lines.length; i++) {
      ctx.fillText(lines[i], 0, lineY(i));
      ctx.fillText(lines[i], 0, lineY(i)); // double-stamp deepens the glow
    }
    ctx.restore();
  }

  // Pass 2: motion-blur smear (symmetric decaying trail behind crisp text).
  if (sfx.motionBlur.enabled && sfx.motionBlur.distance > 0) {
    const rad = (sfx.motionBlur.angle * Math.PI) / 180;
    const dx = Math.cos(rad);
    const dy = Math.sin(rad);
    const steps = Math.min(24, Math.max(1, Math.round(sfx.motionBlur.distance)));
    ctx.save();
    ctx.fillStyle = sfx.color;
    for (let s = 1; s <= steps; s++) {
      const t = s / steps;
      const ox = dx * sfx.motionBlur.distance * t;
      const oy = dy * sfx.motionBlur.distance * t;
      ctx.globalAlpha = clamp01(sfx.motionBlur.opacity) * (1 - t);
      for (let i = 0; i < lines.length; i++) {
        ctx.fillText(lines[i], ox, lineY(i) + oy);
        ctx.fillText(lines[i], -ox, lineY(i) - oy);
      }
    }
    ctx.restore();
  }

  // Pass 3: extrude (faux-3D body, deep -> shallow, behind the front face).
  if (sfx.extrude?.enabled && sfx.extrude.depth > 0) {
    const rad = (sfx.extrude.angle * Math.PI) / 180;
    const dx = Math.cos(rad);
    const dy = Math.sin(rad);
    ctx.save();
    ctx.fillStyle = sfx.extrude.color;
    for (let d = Math.round(sfx.extrude.depth); d >= 1; d--) {
      for (let i = 0; i < lines.length; i++) {
        ctx.fillText(lines[i], dx * d, lineY(i) + dy * d);
      }
    }
    ctx.restore();
  }

  // Pass 4+5: stroke then fill, interleaved per line (matches PR2 baseline exactly).
  ctx.fillStyle = sfx.gradient.enabled
    ? buildSfxGradient(ctx, sfx.gradient, width, height)
    : sfx.color;
  for (let i = 0; i < lines.length; i++) {
    const y = lineY(i);
    if (sfx.strokeWidth > 0) {
      ctx.strokeStyle = sfx.strokeColor;
      ctx.lineWidth = sfx.strokeWidth * 2;
      ctx.strokeText(lines[i], 0, y);
    }
    ctx.fillText(lines[i], 0, y);
  }
}
