"use client";

import React, { useCallback, useEffect, useRef, useState } from 'react';
import type { OriginalPageBubble } from './types';
import { cropShape } from './maskCrop';
import type { DrawShape, ShapeMode } from './maskCrop';

type ResizeHandle = 'n' | 's' | 'e' | 'w' | 'nw' | 'ne' | 'sw' | 'se';
type DragMode = 'draw' | 'move' | 'resize';
type Bounds = { x: number; y: number; w: number; h: number };
type CanvasCursor = 'crosshair' | 'move' | 'default' | 'ew-resize' | 'ns-resize' | 'nwse-resize' | 'nesw-resize';

const HANDLE_SIZE = 8;
const HANDLE_HIT_RADIUS = 8;
const MIN_SHAPE_SIZE = 8;

interface BubbleMaskEditorProps {
  pageSrc: string;
  bubble: OriginalPageBubble;
  onSave: (blob: Blob, bboxNatural: { x: number; y: number; w: number; h: number }) => Promise<void>;
  onCancel: () => void;
}

export default function BubbleMaskEditor({
  pageSrc,
  bubble,
  onSave,
  onCancel,
}: BubbleMaskEditorProps) {
  const imgRef = useRef<HTMLImageElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  const [mode, setMode] = useState<ShapeMode>('rectangle');
  const [shape, setShape] = useState<DrawShape | null>(null);
  const [saving, setSaving] = useState(false);

  const [displaySize, setDisplaySize] = useState<{ w: number; h: number } | null>(null);

  const anchorRef = useRef<{ x: number; y: number } | null>(null);
  const isDraggingRef = useRef(false);
  // 'draw' = creating a new shape; 'move' = translating; 'resize' = dragging a handle
  const dragModeRef = useRef<DragMode>('draw');
  // snapshot of shape at the start of a move drag
  const moveShapeRef = useRef<DrawShape | null>(null);
  const resizeShapeRef = useRef<DrawShape | null>(null);
  const resizeHandleRef = useRef<ResizeHandle | null>(null);

  const [polygonPts, setPolygonPts] = useState<{ x: number; y: number }[]>([]);
  const [polyDraft, setPolyDraft] = useState<{ x: number; y: number } | null>(null);

  const getRelativePos = useCallback((e: React.MouseEvent | MouseEvent): { x: number; y: number } => {
    const canvas = canvasRef.current;
    if (!canvas) return { x: 0, y: 0 };
    const rect = canvas.getBoundingClientRect();
    return {
      x: e.clientX - rect.left,
      y: e.clientY - rect.top,
    };
  }, []);

  const getShapeBounds = useCallback((s: DrawShape): Bounds | null => {
    if (s.mode === 'rectangle') {
      return { x: s.x, y: s.y, w: s.w, h: s.h };
    }
    if (s.mode === 'ellipse') {
      return { x: s.cx - s.rx, y: s.cy - s.ry, w: s.rx * 2, h: s.ry * 2 };
    }
    return null;
  }, []);

  const getHandlePoints = useCallback((bounds: Bounds): Record<ResizeHandle, { x: number; y: number }> => {
    const { x, y, w, h } = bounds;
    const cx = x + w / 2;
    const cy = y + h / 2;
    return {
      nw: { x, y },
      n: { x: cx, y },
      ne: { x: x + w, y },
      e: { x: x + w, y: cy },
      se: { x: x + w, y: y + h },
      s: { x: cx, y: y + h },
      sw: { x, y: y + h },
      w: { x, y: cy },
    };
  }, []);

  const getResizeHandle = useCallback(
    (pos: { x: number; y: number }, s: DrawShape): ResizeHandle | null => {
      const bounds = getShapeBounds(s);
      if (!bounds) return null;
      const handles = getHandlePoints(bounds);
      const ordered: ResizeHandle[] = ['nw', 'ne', 'se', 'sw', 'n', 'e', 's', 'w'];
      for (const handle of ordered) {
        const pt = handles[handle];
        if (Math.abs(pos.x - pt.x) <= HANDLE_HIT_RADIUS && Math.abs(pos.y - pt.y) <= HANDLE_HIT_RADIUS) {
          return handle;
        }
      }
      return null;
    },
    [getHandlePoints, getShapeBounds]
  );

  const cursorForHandle = useCallback((handle: ResizeHandle | null): CanvasCursor => {
    if (handle === 'e' || handle === 'w') return 'ew-resize';
    if (handle === 'n' || handle === 's') return 'ns-resize';
    if (handle === 'nw' || handle === 'se') return 'nwse-resize';
    if (handle === 'ne' || handle === 'sw') return 'nesw-resize';
    return 'default';
  }, []);

  const resizeBounds = useCallback(
    (bounds: Bounds, handle: ResizeHandle, pos: { x: number; y: number }): Bounds => {
      let left = bounds.x;
      let top = bounds.y;
      let right = bounds.x + bounds.w;
      let bottom = bounds.y + bounds.h;

      if (handle.includes('w')) left = Math.min(pos.x, right - MIN_SHAPE_SIZE);
      if (handle.includes('e')) right = Math.max(pos.x, left + MIN_SHAPE_SIZE);
      if (handle.includes('n')) top = Math.min(pos.y, bottom - MIN_SHAPE_SIZE);
      if (handle.includes('s')) bottom = Math.max(pos.y, top + MIN_SHAPE_SIZE);

      return { x: left, y: top, w: right - left, h: bottom - top };
    },
    []
  );

  const shapeFromBounds = useCallback((base: DrawShape, bounds: Bounds): DrawShape => {
    if (base.mode === 'rectangle') {
      return { mode: 'rectangle', ...bounds };
    }
    if (base.mode === 'ellipse') {
      return {
        mode: 'ellipse',
        cx: bounds.x + bounds.w / 2,
        cy: bounds.y + bounds.h / 2,
        rx: bounds.w / 2,
        ry: bounds.h / 2,
      };
    }
    return base;
  }, []);

  const onImgLoad = useCallback(() => {
    const img = imgRef.current;
    if (!img) return;
    const dw = img.clientWidth;
    const dh = img.clientHeight;
    setDisplaySize({ w: dw, h: dh });

    const { bboxOnPage } = bubble;
    const nw = img.naturalWidth;
    const nh = img.naturalHeight;
    if (nw > 0 && nh > 0) {
      const displayX = (bboxOnPage.x / nw) * dw;
      const displayY = (bboxOnPage.y / nh) * dh;
      const displayBW = (bboxOnPage.w / nw) * dw;
      const displayBH = (bboxOnPage.h / nh) * dh;
      setShape({ mode: 'rectangle', x: displayX, y: displayY, w: displayBW, h: displayBH });
    }
  }, [bubble]);

  useEffect(() => {
    setShape(null);
    setPolygonPts([]);
    setPolyDraft(null);
    anchorRef.current = null;
    isDraggingRef.current = false;
    dragModeRef.current = 'draw';
    moveShapeRef.current = null;
    resizeShapeRef.current = null;
    resizeHandleRef.current = null;
  }, [mode]);

  useEffect(() => {
    const canvas = canvasRef.current;
    const img = imgRef.current;
    if (!canvas || !img || !displaySize) return;

    canvas.width = displaySize.w;
    canvas.height = displaySize.h;

    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    const drawClipShape = (s: DrawShape | null, pts: { x: number; y: number }[], draft: { x: number; y: number } | null) => {
      let path: Path2D | null = null;

      if (s) {
        path = new Path2D();
        if (s.mode === 'rectangle') {
          path.rect(s.x, s.y, s.w, s.h);
        } else if (s.mode === 'ellipse') {
          path.ellipse(s.cx, s.cy, s.rx, s.ry, 0, 0, Math.PI * 2);
        } else if (s.mode === 'polygon' && s.points.length >= 2) {
          path.moveTo(s.points[0].x, s.points[0].y);
          for (let i = 1; i < s.points.length; i++) {
            path.lineTo(s.points[i].x, s.points[i].y);
          }
          path.closePath();
        }
      }

      ctx.fillStyle = 'rgba(0,0,0,0.45)';
      ctx.fillRect(0, 0, canvas.width, canvas.height);

      if (path) {
        ctx.globalCompositeOperation = 'destination-out';
        ctx.fill(path);
        ctx.globalCompositeOperation = 'source-over';

        ctx.strokeStyle = '#3b82f6';
        ctx.lineWidth = 2;
        ctx.stroke(path);

        const bounds = s ? getShapeBounds(s) : null;
        if (bounds) {
          const handles = getHandlePoints(bounds);
          ctx.setLineDash([4, 3]);
          ctx.strokeStyle = 'rgba(59, 130, 246, 0.75)';
          ctx.strokeRect(bounds.x, bounds.y, bounds.w, bounds.h);
          ctx.setLineDash([]);

          ctx.fillStyle = '#3b82f6';
          ctx.strokeStyle = '#ffffff';
          ctx.lineWidth = 1.5;
          for (const pt of Object.values(handles)) {
            ctx.beginPath();
            ctx.rect(pt.x - HANDLE_SIZE / 2, pt.y - HANDLE_SIZE / 2, HANDLE_SIZE, HANDLE_SIZE);
            ctx.fill();
            ctx.stroke();
          }
        }
      }

      if (pts.length > 0) {
        ctx.globalCompositeOperation = 'source-over';
        ctx.strokeStyle = '#3b82f6';
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(pts[0].x, pts[0].y);
        for (let i = 1; i < pts.length; i++) {
          ctx.lineTo(pts[i].x, pts[i].y);
        }
        if (draft) {
          ctx.lineTo(draft.x, draft.y);
        }
        ctx.stroke();

        for (const pt of pts) {
          ctx.beginPath();
          ctx.arc(pt.x, pt.y, 4, 0, Math.PI * 2);
          ctx.fillStyle = '#3b82f6';
          ctx.fill();
        }
      }
    };

    drawClipShape(shape, polygonPts, polyDraft);
  }, [shape, polygonPts, polyDraft, displaySize, getHandlePoints, getShapeBounds]);

  const isInsideShape = useCallback((pos: { x: number; y: number }, s: DrawShape): boolean => {
    if (s.mode === 'rectangle') {
      return pos.x >= s.x && pos.x <= s.x + s.w && pos.y >= s.y && pos.y <= s.y + s.h;
    }
    if (s.mode === 'ellipse') {
      if (s.rx === 0 || s.ry === 0) return false;
      const nx = (pos.x - s.cx) / s.rx;
      const ny = (pos.y - s.cy) / s.ry;
      return nx * nx + ny * ny <= 1;
    }
    if (s.mode === 'polygon' && s.points.length >= 3) {
      // ray-casting point-in-polygon
      let inside = false;
      const pts = s.points;
      for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
        const xi = pts[i].x, yi = pts[i].y;
        const xj = pts[j].x, yj = pts[j].y;
        const intersect = yi > pos.y !== yj > pos.y && pos.x < ((xj - xi) * (pos.y - yi)) / (yj - yi) + xi;
        if (intersect) inside = !inside;
      }
      return inside;
    }
    return false;
  }, []);

  const [cursorStyle, setCursorStyle] = useState<CanvasCursor>('crosshair');

  const onPointerDown = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    if (mode === 'polygon') return;
    e.preventDefault();
    (e.target as Element).setPointerCapture(e.pointerId);
    const pos = getRelativePos(e);
    anchorRef.current = pos;
    isDraggingRef.current = true;

    const resizeHandle = shape ? getResizeHandle(pos, shape) : null;
    if (shape && resizeHandle) {
      dragModeRef.current = 'resize';
      resizeHandleRef.current = resizeHandle;
      resizeShapeRef.current = shape;
      moveShapeRef.current = null;
    } else if (shape && isInsideShape(pos, shape)) {
      dragModeRef.current = 'move';
      moveShapeRef.current = shape;
      resizeShapeRef.current = null;
      resizeHandleRef.current = null;
    } else {
      dragModeRef.current = 'draw';
      moveShapeRef.current = null;
      resizeShapeRef.current = null;
      resizeHandleRef.current = null;
      if (mode === 'rectangle') {
        setShape({ mode: 'rectangle', x: pos.x, y: pos.y, w: 0, h: 0 });
      } else {
        setShape({ mode: 'ellipse', cx: pos.x, cy: pos.y, rx: 0, ry: 0 });
      }
    }
  }, [mode, getRelativePos, shape, getResizeHandle, isInsideShape]);

  const onPointerMove = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    if (mode === 'polygon') return;
    const pos = getRelativePos(e);

    // update cursor on hover even when not dragging
    if (!isDraggingRef.current) {
      const resizeHandle = shape ? getResizeHandle(pos, shape) : null;
      if (resizeHandle) {
        setCursorStyle(cursorForHandle(resizeHandle));
      } else {
        setCursorStyle(shape && isInsideShape(pos, shape) ? 'move' : 'crosshair');
      }
      return;
    }

    if (!anchorRef.current) return;
    const anchor = anchorRef.current;

    if (dragModeRef.current === 'resize' && resizeShapeRef.current && resizeHandleRef.current) {
      const base = resizeShapeRef.current;
      const bounds = getShapeBounds(base);
      if (bounds) {
        setShape(shapeFromBounds(base, resizeBounds(bounds, resizeHandleRef.current, pos)));
      }
    } else if (dragModeRef.current === 'move' && moveShapeRef.current) {
      const dx = pos.x - anchor.x;
      const dy = pos.y - anchor.y;
      const base = moveShapeRef.current;
      if (base.mode === 'rectangle') {
        setShape({ mode: 'rectangle', x: base.x + dx, y: base.y + dy, w: base.w, h: base.h });
      } else if (base.mode === 'ellipse') {
        setShape({ mode: 'ellipse', cx: base.cx + dx, cy: base.cy + dy, rx: base.rx, ry: base.ry });
      } else if (base.mode === 'polygon') {
        setShape({ mode: 'polygon', points: base.points.map((p) => ({ x: p.x + dx, y: p.y + dy })) });
      }
    } else {
      if (mode === 'rectangle') {
        const x = Math.min(anchor.x, pos.x);
        const y = Math.min(anchor.y, pos.y);
        const w = Math.abs(pos.x - anchor.x);
        const h = Math.abs(pos.y - anchor.y);
        setShape({ mode: 'rectangle', x, y, w, h });
      } else {
        const cx = (anchor.x + pos.x) / 2;
        const cy = (anchor.y + pos.y) / 2;
        const rx = Math.abs(pos.x - anchor.x) / 2;
        const ry = Math.abs(pos.y - anchor.y) / 2;
        setShape({ mode: 'ellipse', cx, cy, rx, ry });
      }
    }
  }, [mode, getRelativePos, shape, getResizeHandle, cursorForHandle, isInsideShape, getShapeBounds, shapeFromBounds, resizeBounds]);

  const onPointerUp = useCallback((e: React.PointerEvent<HTMLCanvasElement>) => {
    if (mode === 'polygon') return;
    isDraggingRef.current = false;
    dragModeRef.current = 'draw';
    moveShapeRef.current = null;
    resizeShapeRef.current = null;
    resizeHandleRef.current = null;
    try { (e.target as Element).releasePointerCapture(e.pointerId); } catch { /* ignore */ }
  }, [mode]);

  const polyMoveRef = useRef<{ startPos: { x: number; y: number }; baseShape: DrawShape } | null>(null);

  const onCanvasClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (mode !== 'polygon') return;
    // if we're moving a closed polygon, don't add new points on click-end
    if (polyMoveRef.current) return;
    // if a closed polygon shape already exists and the click is inside it, skip adding a point
    if (shape && shape.mode === 'polygon' && isInsideShape(getRelativePos(e), shape)) return;
    const pos = getRelativePos(e);
    setPolygonPts((prev) => [...prev, pos]);
  }, [mode, getRelativePos, shape, isInsideShape]);

  const onCanvasMouseMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (mode !== 'polygon') return;
    const pos = getRelativePos(e);

    // handle moving a closed polygon
    if (polyMoveRef.current) {
      const { startPos, baseShape } = polyMoveRef.current;
      const dx = pos.x - startPos.x;
      const dy = pos.y - startPos.y;
      if (baseShape.mode === 'polygon') {
        setShape({ mode: 'polygon', points: baseShape.points.map((p) => ({ x: p.x + dx, y: p.y + dy })) });
      }
      return;
    }

    // update cursor + draft line
    if (shape && shape.mode === 'polygon' && isInsideShape(pos, shape)) {
      setCursorStyle('move');
    } else {
      setCursorStyle('crosshair');
    }
    setPolyDraft(pos);
  }, [mode, getRelativePos, shape, isInsideShape]);

  const onCanvasMouseDown = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (mode !== 'polygon') return;
    if (!shape || shape.mode !== 'polygon') return;
    const pos = getRelativePos(e);
    if (isInsideShape(pos, shape)) {
      polyMoveRef.current = { startPos: pos, baseShape: shape };
    }
  }, [mode, getRelativePos, shape, isInsideShape]);

  const onCanvasMouseUp = useCallback(() => {
    polyMoveRef.current = null;
  }, []);

  const onCanvasDblClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (mode !== 'polygon') return;
    e.preventDefault();
    setPolygonPts((prev) => {
      if (prev.length < 3) return prev;
      setShape({ mode: 'polygon', points: prev });
      setPolyDraft(null);
      return [];
    });
  }, [mode]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (mode !== 'polygon') return;
      if (e.key === 'Enter') {
        setPolygonPts((prev) => {
          if (prev.length < 3) return prev;
          setShape({ mode: 'polygon', points: prev });
          setPolyDraft(null);
          return [];
        });
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [mode]);

  const handleSave = useCallback(async () => {
    if (!shape || saving) return;
    const img = imgRef.current;
    if (!img || !displaySize) return;
    setSaving(true);
    try {
      const result = await cropShape(img, shape, displaySize.w, displaySize.h);
      await onSave(result.blob, result.bboxNatural);
    } catch (err) {
      console.error('BubbleMaskEditor crop failed:', err);
    } finally {
      setSaving(false);
    }
  }, [shape, saving, displaySize, onSave]);

  const modeButtons: { label: string; value: ShapeMode }[] = [
    { label: 'Rectangle', value: 'rectangle' },
    { label: 'Ellipse', value: 'ellipse' },
    { label: 'Polygon', value: 'polygon' },
  ];

  return (
    <div className="fixed inset-0 z-50 bg-black/60 flex items-center justify-center">
      <div className="max-h-[90vh] overflow-auto bg-[#1a1a2e] rounded-lg flex flex-col shadow-2xl max-w-[90vw]">
        <div className="flex items-center gap-2 px-4 py-3 border-b border-gray-700">
          <span className="text-sm font-semibold text-gray-200 flex-1">Re-crop Bubble</span>
          {modeButtons.map((btn) => (
            <button
              key={btn.value}
              type="button"
              onClick={() => setMode(btn.value)}
              className={`px-3 py-1 text-xs rounded-md border font-medium transition-colors ${
                mode === btn.value
                  ? 'bg-blue-600 border-blue-500 text-white'
                  : 'bg-gray-800 border-gray-600 text-gray-300 hover:bg-gray-700'
              }`}
            >
              {btn.label}
            </button>
          ))}
        </div>

        {mode === 'polygon' ? (
          <div className="px-4 py-1.5 bg-blue-900/30 text-[11px] text-blue-300 border-b border-blue-800/40">
            Click to add points. Double-click or press Enter to close. Drag inside a closed polygon to move it.
          </div>
        ) : (
          <div className="px-4 py-1.5 bg-gray-800/60 text-[11px] text-gray-400 border-b border-gray-700/40">
            Drag to draw a new shape. Drag <span className="text-gray-200">inside</span> to move, or drag a handle to resize.
          </div>
        )}

        <div className="relative flex-1 overflow-auto p-3">
          <div className="relative inline-block">
            {/* crossOrigin="anonymous" is required to avoid canvas taint when calling toBlob */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              ref={imgRef}
              src={pageSrc}
              alt="Original manga page"
              crossOrigin="anonymous"
              draggable={false}
              onLoad={onImgLoad}
              className="block max-w-full select-none"
            />
            {displaySize && (
              <canvas
                ref={canvasRef}
                style={{
                  position: 'absolute',
                  top: 0,
                  left: 0,
                  width: displaySize.w,
                  height: displaySize.h,
                  cursor: cursorStyle,
                }}
                onPointerDown={onPointerDown}
                onPointerMove={onPointerMove}
                onPointerUp={onPointerUp}
                onClick={onCanvasClick}
                onMouseMove={onCanvasMouseMove}
                onMouseDown={onCanvasMouseDown}
                onMouseUp={onCanvasMouseUp}
                onDoubleClick={onCanvasDblClick}
              />
            )}
          </div>
        </div>

        <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-gray-700">
          <button
            type="button"
            onClick={onCancel}
            className="px-4 py-1.5 text-sm text-gray-300 bg-gray-700 border border-gray-600 rounded-md hover:bg-gray-600"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleSave}
            disabled={shape === null || saving}
            className="px-4 py-1.5 text-sm text-white bg-blue-600 border border-blue-500 rounded-md hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-1.5"
          >
            {saving && (
              <span className="w-3 h-3 border border-white border-t-transparent rounded-full animate-spin inline-block" />
            )}
            Save
          </button>
        </div>
      </div>
    </div>
  );
}
