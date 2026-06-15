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

const TWO_PI = Math.PI * 2;

/**
 * Apply a deterministic displacement warp to a rendered SFX raster. Pure:
 * output depends only on src pixels + warp. Returns src unchanged for
 * type 'none'/zero amount. Inverse mapping (dest->source) guarantees no holes;
 * bilinear sampling keeps edges smooth. Supports arc/wave + radial bulge/ripple.
 */
export function warpRaster(
  src: HTMLCanvasElement,
  warp: SfxItem['warp'],
  opts: { padding?: number } = {}
): HTMLCanvasElement {
  if (warp.type === 'none' || warp.amount <= 0) return src;

  const sw = src.width;
  const sh = src.height;
  const srcCtx = src.getContext('2d', { willReadFrequently: true });
  if (!srcCtx) return src;
  const srcData = srcCtx.getImageData(0, 0, sw, sh).data;

  const pad = opts.padding ?? Math.ceil(
    warp.type === 'wave' ? warp.amount * sh * 0.25 + 2 :
    warp.type === 'arc'  ? warp.amount * sh * 0.4 + 2 :
    4
  );
  const dw = sw + pad * 2;
  const dh = sh + pad * 2;

  const out = document.createElement('canvas');
  out.width = dw;
  out.height = dh;
  const outCtx = out.getContext('2d');
  if (!outCtx) return src;
  const outImg = outCtx.createImageData(dw, dh);
  const outData = outImg.data;

  const cx = sw / 2;
  const cy = sh / 2;
  const maxR = Math.hypot(cx, cy) || 1;
  const freq = warp.frequency && warp.frequency > 0 ? warp.frequency : 1;
  const waveAmp = warp.amount * sh * 0.25;
  const waveK = (TWO_PI * freq) / sw;
  const arcAmp = warp.amount * sh * 0.4;
  const bulgeExp = 1 + warp.amount * 2; // >1 magnifies the center
  const rippleAmp = warp.amount * 0.12; // normalized-radius units

  for (let dy = 0; dy < dh; dy++) {
    for (let dx = 0; dx < dw; dx++) {
      const x = dx - pad;
      const y = dy - pad;
      let sx = x;
      let sy = y;
      switch (warp.type) {
        case 'wave':
          sy = y - waveAmp * Math.sin(waveK * x);
          break;
        case 'arc': {
          const nx = cx === 0 ? 0 : (x - cx) / cx;
          sy = y - arcAmp * (1 - nx * nx);
          break;
        }
        case 'bulge': {
          const ox = x - cx;
          const oy = y - cy;
          const r = Math.hypot(ox, oy);
          if (r > 0) {
            const rs = Math.pow(r / maxR, bulgeExp) * maxR;
            const k = rs / r;
            sx = cx + ox * k;
            sy = cy + oy * k;
          }
          break;
        }
        case 'ripple': {
          const ox = x - cx;
          const oy = y - cy;
          const r = Math.hypot(ox, oy);
          if (r > 0) {
            const rn = r / maxR;
            const rs = (rn + rippleAmp * Math.sin(freq * rn * TWO_PI)) * maxR;
            const k = rs / r;
            sx = cx + ox * k;
            sy = cy + oy * k;
          }
          break;
        }
      }
      sampleBilinear(srcData, sw, sh, sx, sy, outData, (dy * dw + dx) * 4);
    }
  }

  outCtx.putImageData(outImg, 0, 0);
  return out;
}

/** Bilinear RGBA sample; writes transparent for out-of-bounds coords. */
function sampleBilinear(
  src: Uint8ClampedArray, sw: number, sh: number,
  x: number, y: number, dst: Uint8ClampedArray, o: number
): void {
  if (x < 0 || y < 0 || x > sw - 1 || y > sh - 1) {
    dst[o] = dst[o + 1] = dst[o + 2] = dst[o + 3] = 0;
    return;
  }
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const x1 = Math.min(x0 + 1, sw - 1);
  const y1 = Math.min(y0 + 1, sh - 1);
  const fx = x - x0;
  const fy = y - y0;
  const i00 = (y0 * sw + x0) * 4;
  const i10 = (y0 * sw + x1) * 4;
  const i01 = (y1 * sw + x0) * 4;
  const i11 = (y1 * sw + x1) * 4;
  for (let c = 0; c < 4; c++) {
    const top = src[i00 + c] * (1 - fx) + src[i10 + c] * fx;
    const bot = src[i01 + c] * (1 - fx) + src[i11 + c] * fx;
    dst[o + c] = (top * (1 - fy) + bot * fy) | 0;
  }
}

export interface OffscreenSfxResult { canvas: HTMLCanvasElement; width: number; height: number; }

/**
 * Render an editable SFX (with effects) to its own padded transparent offscreen
 * canvas. Padding scales with effect insets so glow/stroke/blur/extrude aren't
 * clipped. CALLER MUST ensure the SFX font is loaded first (see ensureSfxFont /
 * the existing preloadSfxFonts) or measurement falls back to the wrong font.
 */
export function renderSfxToOffscreen(
  sfx: SfxItem,
  opts: { padding?: number; scale?: number } = {}
): OffscreenSfxResult {
  const scale = opts.scale ?? 1;
  const probe = document.createElement('canvas').getContext('2d');
  if (!probe) throw new Error('Failed to acquire 2D context for SFX measure');
  const metrics = measureSfxText(sfx, probe);

  const strokeInset = sfx.strokeWidth > 0 ? sfx.strokeWidth : 0;
  const glowInset = sfx.outerGlow.enabled ? sfx.outerGlow.blur + 2 : 0;
  const blurInset = sfx.motionBlur.enabled ? sfx.motionBlur.distance : 0;
  const extrudeInset = sfx.extrude?.enabled ? sfx.extrude.depth : 0;
  const inset = strokeInset + Math.max(glowInset, blurInset, extrudeInset);
  const pad = opts.padding ?? Math.ceil(inset + 4);

  const w = Math.max(1, Math.ceil(metrics.width + pad * 2));
  const h = Math.max(1, Math.ceil(metrics.height + pad * 2));

  const canvas = document.createElement('canvas');
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  const ctx = canvas.getContext('2d', { willReadFrequently: true });
  if (!ctx) throw new Error('Failed to acquire 2D context for SFX raster');

  if (scale !== 1) ctx.scale(scale, scale);
  ctx.translate(w / 2, h / 2);
  paintEditableSfx(ctx, sfx);

  return { canvas, width: canvas.width, height: canvas.height };
}

/** Ensure the SFX font is loaded before measuring/rendering. No-op in SSR. */
export async function ensureSfxFont(sfx: Pick<SfxItem, 'fontSize' | 'fontFamily'>): Promise<void> {
  if (typeof document === 'undefined' || !('fonts' in document)) return;
  try { await document.fonts.load(sfxFontString(sfx)); } catch { /* ignore */ }
}

/** Hash of ONLY pixel-affecting fields. Excludes width/height/rotation/skew/
 *  position so resize/drag/rotate don't re-render the raster. */
export function sfxRasterHash(sfx: SfxItem): string {
  const g = sfx.gradient, og = sfx.outerGlow, mb = sfx.motionBlur, ex = sfx.extrude, w = sfx.warp;
  return JSON.stringify([
    sfx.text, sfx.fontFamily, sfx.fontSize, sfx.color, sfx.strokeColor, sfx.strokeWidth,
    g.enabled && [g.from, g.to, g.angle],
    og.enabled && [og.color, og.blur, og.opacity],
    mb.enabled && [mb.angle, mb.distance, mb.opacity],
    ex?.enabled && [ex.color, ex.depth, ex.angle],
    [w.type, w.amount, w.frequency ?? 1],
  ]);
}

interface CachedRaster { hash: string; canvas: HTMLCanvasElement; }
const rasterCache = new Map<string, CachedRaster>();

/** Memoized render->warp->cache for a warped SFX. Re-renders only when a
 *  pixel-affecting field changes. Caller ensures the font is loaded first. */
export function getSfxRaster(sfx: SfxItem): HTMLCanvasElement {
  const hash = sfxRasterHash(sfx);
  const cached = rasterCache.get(sfx.id);
  if (cached && cached.hash === hash) return cached.canvas;
  const base = renderSfxToOffscreen(sfx);
  const canvas = (sfx.warp.type === 'none' || sfx.warp.amount <= 0)
    ? base.canvas
    : warpRaster(base.canvas, sfx.warp);
  rasterCache.set(sfx.id, { hash, canvas });
  return canvas;
}

/** Draw-box (composed-strip px) for a warped SFX. Uses explicit width/height
 *  when set (user-resized); else the raster's natural size; else a text-based
 *  fallback. raster dims come from getSfxRaster(sfx).width/height. */
export function resolveWarpedSfxBox(
  sfx: Pick<SfxItem, 'width' | 'height' | 'fontSize'>,
  raster?: { width: number; height: number }
): { width: number; height: number } {
  if (typeof sfx.width === 'number' && typeof sfx.height === 'number') {
    return { width: sfx.width, height: sfx.height };
  }
  if (raster) return { width: raster.width, height: raster.height };
  const h = sfx.fontSize * 1.5;
  return { width: h * 2, height: h };
}

/** Inline style for the live-text SFX preview span (renderMode 'text' only).
 *  CSS approximations: gradient via background-clip:text, glow+extrude via
 *  text-shadow. Motion-blur has no CSS equivalent (see the 'preview approximate'
 *  badge). Typed loosely to avoid a React import here; cast to CSSProperties at
 *  the call site. */
export function buildSfxPreviewStyle(
  sfx: SfxItem,
  previewScale: number
): Record<string, string | number> {
  const style: Record<string, string | number> = {
    fontFamily: `"${sfx.fontFamily}", sans-serif`,
    fontSize: sfx.fontSize * previewScale,
    fontWeight: 'bold',
    WebkitTextStroke: `${sfx.strokeWidth * previewScale}px ${sfx.strokeColor}`,
    transform: `rotate(${sfx.rotation}deg) skewX(${sfx.skewX}deg)`,
    whiteSpace: 'pre',
    lineHeight: 1.2,
  };
  if (sfx.gradient.enabled) {
    style.background = `linear-gradient(${sfx.gradient.angle + 90}deg, ${sfx.gradient.from}, ${sfx.gradient.to})`;
    style.WebkitBackgroundClip = 'text';
    style.backgroundClip = 'text';
    style.WebkitTextFillColor = 'transparent';
    style.color = 'transparent';
  } else {
    style.color = sfx.color;
  }
  const shadows: string[] = [];
  if (sfx.outerGlow.enabled) shadows.push(`0 0 ${sfx.outerGlow.blur * previewScale}px ${sfx.outerGlow.color}`);
  if (sfx.extrude?.enabled) {
    const rad = (sfx.extrude.angle * Math.PI) / 180;
    const dx = Math.cos(rad) * sfx.extrude.depth * previewScale;
    const dy = Math.sin(rad) * sfx.extrude.depth * previewScale;
    shadows.push(`${dx}px ${dy}px 0 ${sfx.extrude.color}`);
  }
  if (shadows.length) style.textShadow = shadows.join(', ');
  return style;
}

/** Evict one item's cached raster (call on delete). */
export function invalidateSfxRaster(id: string): void { rasterCache.delete(id); }

/** Clear all cached rasters (call on project/session change + unmount). */
export function clearSfxRasterCache(): void { rasterCache.clear(); }
