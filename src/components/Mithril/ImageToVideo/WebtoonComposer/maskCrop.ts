export type ShapeMode = 'rectangle' | 'ellipse' | 'polygon';

export interface RectShape {
  mode: 'rectangle';
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface EllipseShape {
  mode: 'ellipse';
  cx: number;
  cy: number;
  rx: number;
  ry: number;
}

export interface PolygonShape {
  mode: 'polygon';
  points: { x: number; y: number }[];
}

export type DrawShape = RectShape | EllipseShape | PolygonShape;

export interface CropResult {
  blob: Blob;
  bboxNatural: { x: number; y: number; w: number; h: number };
}

function buildPath(shape: DrawShape, scaleX: number, scaleY: number): Path2D {
  const path = new Path2D();
  if (shape.mode === 'rectangle') {
    path.rect(shape.x * scaleX, shape.y * scaleY, shape.w * scaleX, shape.h * scaleY);
  } else if (shape.mode === 'ellipse') {
    path.ellipse(
      shape.cx * scaleX,
      shape.cy * scaleY,
      shape.rx * scaleX,
      shape.ry * scaleY,
      0,
      0,
      Math.PI * 2
    );
  } else {
    if (shape.points.length === 0) return path;
    path.moveTo(shape.points[0].x * scaleX, shape.points[0].y * scaleY);
    for (let i = 1; i < shape.points.length; i++) {
      path.lineTo(shape.points[i].x * scaleX, shape.points[i].y * scaleY);
    }
    path.closePath();
  }
  return path;
}

function naturalBbox(
  shape: DrawShape,
  scaleX: number,
  scaleY: number,
  naturalW: number,
  naturalH: number
): { x: number; y: number; w: number; h: number } {
  let bx: number, by: number, bw: number, bh: number;
  if (shape.mode === 'rectangle') {
    bx = shape.x * scaleX;
    by = shape.y * scaleY;
    bw = shape.w * scaleX;
    bh = shape.h * scaleY;
  } else if (shape.mode === 'ellipse') {
    bx = (shape.cx - shape.rx) * scaleX;
    by = (shape.cy - shape.ry) * scaleY;
    bw = shape.rx * 2 * scaleX;
    bh = shape.ry * 2 * scaleY;
  } else {
    if (shape.points.length === 0) return { x: 0, y: 0, w: 0, h: 0 };
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (const pt of shape.points) {
      const px = pt.x * scaleX;
      const py = pt.y * scaleY;
      if (px < minX) minX = px;
      if (py < minY) minY = py;
      if (px > maxX) maxX = px;
      if (py > maxY) maxY = py;
    }
    bx = minX;
    by = minY;
    bw = maxX - minX;
    bh = maxY - minY;
  }
  const x = Math.max(0, Math.round(bx));
  const y = Math.max(0, Math.round(by));
  const w = Math.min(naturalW - x, Math.max(1, Math.round(bw)));
  const h = Math.min(naturalH - y, Math.max(1, Math.round(bh)));
  return { x, y, w, h };
}

export async function cropShape(
  pageImg: HTMLImageElement,
  shape: DrawShape,
  displayW: number,
  displayH: number
): Promise<CropResult> {
  const naturalW = pageImg.naturalWidth;
  const naturalH = pageImg.naturalHeight;
  const scaleX = naturalW / displayW;
  const scaleY = naturalH / displayH;

  const full = document.createElement('canvas');
  full.width = naturalW;
  full.height = naturalH;
  const ctx = full.getContext('2d');
  if (!ctx) throw new Error('Could not acquire 2D context');

  const path = buildPath(shape, scaleX, scaleY);
  ctx.save();
  ctx.clip(path);
  ctx.drawImage(pageImg, 0, 0, naturalW, naturalH);
  ctx.restore();

  const bbox = naturalBbox(shape, scaleX, scaleY, naturalW, naturalH);

  const crop = document.createElement('canvas');
  crop.width = bbox.w;
  crop.height = bbox.h;
  const cropCtx = crop.getContext('2d');
  if (!cropCtx) throw new Error('Could not acquire 2D context for crop');
  cropCtx.drawImage(full, -bbox.x, -bbox.y);

  const blob = await new Promise<Blob>((resolve, reject) => {
    crop.toBlob((b) => {
      if (b) resolve(b);
      else reject(new Error('toBlob returned null'));
    }, 'image/png');
  });

  return { blob, bboxNatural: bbox };
}
