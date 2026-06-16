"use client";

import React, { useRef, useEffect, useState, useCallback } from 'react';

interface ColorReplaceModalProps {
  imageUrl: string;
  onSubmit: (resultDataUrl: string) => void;
  onClose: () => void;
}

/**
 * Iterative BFS flood-fill. Returns a Set of flat pixel indices (y * width + x)
 * that are within `tolerance` Euclidean RGB distance from the seed pixel.
 * Skips fully-transparent pixels to avoid bleeding through transparent edges.
 */
function floodFill(
  imageData: ImageData,
  startX: number,
  startY: number,
  tolerance: number
): Set<number> {
  const { data, width, height } = imageData;
  const visited = new Uint8Array(width * height);
  const filled = new Set<number>();

  const seedIdx = (startY * width + startX) * 4;
  const seedR = data[seedIdx];
  const seedG = data[seedIdx + 1];
  const seedB = data[seedIdx + 2];
  const seedA = data[seedIdx + 3];

  // Don't fill if seed is fully transparent
  if (seedA === 0) return filled;

  const stack: number[] = [startY * width + startX];
  visited[startY * width + startX] = 1;

  while (stack.length > 0) {
    const flatIdx = stack.pop()!;
    const x = flatIdx % width;
    const y = Math.floor(flatIdx / width);
    const dataIdx = flatIdx * 4;

    const r = data[dataIdx];
    const g = data[dataIdx + 1];
    const b = data[dataIdx + 2];
    const a = data[dataIdx + 3];

    // Skip transparent pixels
    if (a === 0) continue;

    const dist = Math.sqrt(
      (r - seedR) ** 2 + (g - seedG) ** 2 + (b - seedB) ** 2
    );

    if (dist > tolerance) continue;

    filled.add(flatIdx);

    // Push 4-connected neighbours
    const neighbours: [number, number][] = [
      [x - 1, y],
      [x + 1, y],
      [x, y - 1],
      [x, y + 1],
    ];

    for (const [nx, ny] of neighbours) {
      if (nx < 0 || nx >= width || ny < 0 || ny >= height) continue;
      const nFlat = ny * width + nx;
      if (visited[nFlat]) continue;
      visited[nFlat] = 1;
      stack.push(nFlat);
    }
  }

  return filled;
}

/** Parse a hex color string (#rrggbb or #rgb) into [r, g, b] */
function hexToRgb(hex: string): [number, number, number] {
  let h = hex.replace('#', '');
  if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
  const n = parseInt(h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

export const ColorReplaceModal: React.FC<ColorReplaceModalProps> = ({
  imageUrl,
  onSubmit,
  onClose,
}) => {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement>(null);

  const seedPixelRef = useRef<{ x: number; y: number } | null>(null);
  const filledPixelsRef = useRef<Set<number>>(new Set());

  const [mode, setMode] = useState<'pick' | 'replace'>('pick');
  const [tolerance, setTolerance] = useState(32);
  const [replaceColor, setReplaceColor] = useState('#ffffff');
  const [undoImageData, setUndoImageData] = useState<ImageData | null>(null);
  const [imageLoaded, setImageLoaded] = useState(false);
  const [imgSize, setImgSize] = useState<{ width: number; height: number } | null>(null);
  const [zoom, setZoom] = useState(1);
  const [error, setError] = useState('');

  const MIN_ZOOM = 0.25;
  const MAX_ZOOM = 4;
  const ZOOM_STEP = 0.25;

  // Load image into main canvas
  useEffect(() => {
    const img = new Image();
    img.crossOrigin = 'anonymous';
    img.onload = () => {
      const canvas = canvasRef.current;
      const overlay = overlayCanvasRef.current;
      if (!canvas || !overlay) return;

      canvas.width = img.naturalWidth;
      canvas.height = img.naturalHeight;
      overlay.width = img.naturalWidth;
      overlay.height = img.naturalHeight;

      const ctx = canvas.getContext('2d');
      if (ctx) ctx.drawImage(img, 0, 0);

      setImgSize({ width: img.naturalWidth, height: img.naturalHeight });
      setImageLoaded(true);
    };
    img.onerror = () => setError('Failed to load image.');
    img.src = imageUrl.startsWith('http')
      ? `/api/mithril/s3/proxy?url=${encodeURIComponent(imageUrl)}`
      : imageUrl;
  }, [imageUrl]);

  /** Draw translucent yellow highlight over filled pixels on the overlay canvas */
  const drawHighlight = useCallback((filled: Set<number>) => {
    const overlay = overlayCanvasRef.current;
    if (!overlay) return;
    const ctx = overlay.getContext('2d');
    if (!ctx) return;

    ctx.clearRect(0, 0, overlay.width, overlay.height);
    if (filled.size === 0) return;

    const imgData = ctx.createImageData(overlay.width, overlay.height);
    for (const flatIdx of filled) {
      const dataIdx = flatIdx * 4;
      imgData.data[dataIdx] = 255;
      imgData.data[dataIdx + 1] = 200;
      imgData.data[dataIdx + 2] = 0;
      imgData.data[dataIdx + 3] = 102; // ~0.4 opacity
    }
    ctx.putImageData(imgData, 0, 0);
  }, []);

  /** Run flood-fill from current seed and update filledPixelsRef + overlay */
  const runFill = useCallback(
    (x: number, y: number, tol: number) => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
      const filled = floodFill(imgData, Math.round(x), Math.round(y), tol);
      filledPixelsRef.current = filled;
      drawHighlight(filled);
    },
    [drawHighlight]
  );

  /** Handle click on canvas in pick mode */
  const handleCanvasClick = useCallback(
    (e: React.MouseEvent<HTMLCanvasElement>) => {
      if (mode !== 'pick') return;
      const canvas = canvasRef.current;
      if (!canvas) return;

      const rect = canvas.getBoundingClientRect();
      const x = (e.clientX - rect.left) * (canvas.width / rect.width);
      const y = (e.clientY - rect.top) * (canvas.height / rect.height);

      seedPixelRef.current = { x, y };
      runFill(x, y, tolerance);
      setMode('replace');
    },
    [mode, tolerance, runFill]
  );

  /** Re-run fill when tolerance changes (only in replace mode with a seed) */
  useEffect(() => {
    if (mode !== 'replace') return;
    const seed = seedPixelRef.current;
    if (!seed) return;
    runFill(seed.x, seed.y, tolerance);
  }, [tolerance, mode, runFill]);

  /** Apply the replace color to filled pixels */
  const handleApply = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
    // Save undo snapshot before modification
    setUndoImageData(ctx.getImageData(0, 0, canvas.width, canvas.height));

    const [rNew, gNew, bNew] = hexToRgb(replaceColor);

    for (const flatIdx of filledPixelsRef.current) {
      const dataIdx = flatIdx * 4;
      imgData.data[dataIdx] = rNew;
      imgData.data[dataIdx + 1] = gNew;
      imgData.data[dataIdx + 2] = bNew;
      // Leave alpha unchanged
    }

    ctx.putImageData(imgData, 0, 0);

    // Clear overlay and reset state
    const overlay = overlayCanvasRef.current;
    if (overlay) {
      const octx = overlay.getContext('2d');
      if (octx) octx.clearRect(0, 0, overlay.width, overlay.height);
    }
    filledPixelsRef.current = new Set();
    seedPixelRef.current = null;
    setMode('pick');
  }, [replaceColor]);

  /** Undo last apply */
  const handleUndo = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas || !undoImageData) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    ctx.putImageData(undoImageData, 0, 0);
    setUndoImageData(null);

    // Clear overlay
    const overlay = overlayCanvasRef.current;
    if (overlay) {
      const octx = overlay.getContext('2d');
      if (octx) octx.clearRect(0, 0, overlay.width, overlay.height);
    }
    filledPixelsRef.current = new Set();
    seedPixelRef.current = null;
    setMode('pick');
  }, [undoImageData]);

  /** Save result and call onSubmit */
  const handleSave = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dataUrl = canvas.toDataURL('image/png');
    onSubmit(dataUrl);
  }, [onSubmit]);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-2">
      <div className="bg-white dark:bg-gray-900 rounded-2xl shadow-2xl flex flex-col w-full h-full max-w-[98vw] max-h-[98vh] overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-3 border-b border-gray-200 dark:border-gray-700 flex-shrink-0">
          <h2 className="text-lg font-semibold text-gray-900 dark:text-white">Color Replace</h2>
          {/* Zoom controls */}
          <div className="flex items-center gap-2">
            <button
              onClick={() => setZoom(z => Math.max(MIN_ZOOM, Math.round((z - ZOOM_STEP) * 100) / 100))}
              disabled={zoom <= MIN_ZOOM}
              className="w-8 h-8 flex items-center justify-center text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 disabled:opacity-40 rounded-lg border border-gray-300 dark:border-gray-600 text-lg font-bold leading-none transition-colors"
              title="Zoom out"
            >−</button>
            <span className="w-14 text-center text-xs font-mono text-gray-600 dark:text-gray-300 select-none">
              {Math.round(zoom * 100)}%
            </span>
            <button
              onClick={() => setZoom(z => Math.min(MAX_ZOOM, Math.round((z + ZOOM_STEP) * 100) / 100))}
              disabled={zoom >= MAX_ZOOM}
              className="w-8 h-8 flex items-center justify-center text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 disabled:opacity-40 rounded-lg border border-gray-300 dark:border-gray-600 text-lg font-bold leading-none transition-colors"
              title="Zoom in"
            >+</button>
            <button
              onClick={() => setZoom(1)}
              className="px-2 h-8 text-xs text-gray-500 dark:text-gray-400 hover:text-gray-800 dark:hover:text-white bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 transition-colors"
              title="Reset zoom"
            >1:1</button>
          </div>
          <button
            onClick={onClose}
            className="p-2 text-gray-500 hover:text-gray-800 dark:hover:text-white hover:bg-gray-100 dark:hover:bg-gray-800 rounded-lg transition-colors"
            aria-label="Close"
          >
            <svg className="w-5 h-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        <div className="flex flex-col md:flex-row flex-1 overflow-hidden min-h-0">
          {/* Canvas area — scrollable when zoomed in */}
          <div className="relative flex-1 bg-gray-950 overflow-auto min-h-[300px]">
            {error && (
              <div className="sticky top-3 left-1/2 z-10 w-fit mx-auto bg-red-600 text-white text-sm px-4 py-2 rounded-lg">
                {error}
              </div>
            )}
            {!imageLoaded && (
              <div className="absolute inset-0 flex items-center justify-center text-gray-400 text-sm animate-pulse">
                Loading image...
              </div>
            )}
            {/* Padding wrapper so the canvas has breathing room when smaller than the viewport */}
            <div
              className="flex items-center justify-center p-4"
              style={{
                minWidth: imgSize ? imgSize.width * zoom + 32 : '100%',
                minHeight: imgSize ? imgSize.height * zoom + 32 : '100%',
              }}
            >
              <div
                className="relative flex-shrink-0"
                style={{ display: imageLoaded ? 'block' : 'none' }}
              >
                {/* Main canvas — internal resolution = image pixels, CSS size = zoomed */}
                <canvas
                  ref={canvasRef}
                  style={{
                    display: 'block',
                    width: imgSize ? imgSize.width * zoom : undefined,
                    height: imgSize ? imgSize.height * zoom : undefined,
                    cursor: mode === 'pick' ? 'crosshair' : 'default',
                    imageRendering: zoom >= 2 ? 'pixelated' : 'auto',
                  }}
                  onClick={handleCanvasClick}
                />
                {/* Overlay canvas — transparent highlight, matches CSS size of main canvas */}
                <canvas
                  ref={overlayCanvasRef}
                  className="absolute inset-0 pointer-events-none"
                  style={{
                    width: imgSize ? imgSize.width * zoom : undefined,
                    height: imgSize ? imgSize.height * zoom : undefined,
                  }}
                />
              </div>
            </div>
          </div>

          {/* Controls panel */}
          <div className="w-full md:w-72 flex flex-col gap-4 p-5 border-t md:border-t-0 md:border-l border-gray-200 dark:border-gray-700 flex-shrink-0 overflow-y-auto">
            {/* Mode hint */}
            <div className="p-3 bg-violet-50 dark:bg-violet-900/20 border border-violet-200 dark:border-violet-800 rounded-lg">
              <p className="text-xs text-violet-700 dark:text-violet-300 font-medium mb-0.5">
                {mode === 'pick' ? 'Pick Mode' : 'Replace Mode'}
              </p>
              <p className="text-xs text-gray-500 dark:text-gray-400">
                {mode === 'pick'
                  ? 'Click a color region on the image to select it.'
                  : 'Adjust tolerance, pick a replacement color, then click Apply.'}
              </p>
            </div>

            {/* Tolerance slider */}
            <div>
              <label className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1">
                Tolerance: {tolerance}
              </label>
              <input
                type="range"
                min={0}
                max={128}
                value={tolerance}
                onChange={(e) => setTolerance(Number(e.target.value))}
                className="w-full accent-violet-500"
              />
              <p className="text-[10px] text-gray-400 dark:text-gray-500 mt-1">
                Higher = select more similar colors.
              </p>
            </div>

            {/* Color picker + Apply (replace mode only) */}
            {mode === 'replace' && (
              <div>
                <label className="block text-xs font-medium text-gray-700 dark:text-gray-300 mb-1.5">
                  Replacement Color
                </label>
                <div className="flex items-center gap-2">
                  <input
                    type="color"
                    value={replaceColor}
                    onChange={(e) => setReplaceColor(e.target.value)}
                    className="w-10 h-10 rounded border border-gray-300 dark:border-gray-600 cursor-pointer bg-transparent p-0"
                    title="Pick replacement color"
                  />
                  <span className="text-xs font-mono text-gray-600 dark:text-gray-300 uppercase">
                    {replaceColor}
                  </span>
                </div>
                <button
                  onClick={handleApply}
                  disabled={filledPixelsRef.current.size === 0}
                  className="mt-3 w-full py-2.5 text-sm font-semibold text-white bg-violet-600 hover:bg-violet-700 disabled:opacity-50 disabled:cursor-not-allowed rounded-xl transition-colors"
                >
                  Apply Color
                </button>
              </div>
            )}

            {/* Pick again button (replace mode) */}
            {mode === 'replace' && (
              <button
                onClick={() => {
                  setMode('pick');
                  seedPixelRef.current = null;
                  filledPixelsRef.current = new Set();
                  const overlay = overlayCanvasRef.current;
                  if (overlay) {
                    const octx = overlay.getContext('2d');
                    if (octx) octx.clearRect(0, 0, overlay.width, overlay.height);
                  }
                }}
                className="w-full py-2 text-xs font-medium text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 transition-colors"
              >
                Pick Different Region
              </button>
            )}

            {/* Undo */}
            {undoImageData && (
              <button
                onClick={handleUndo}
                className="w-full py-2 text-xs font-medium text-amber-700 dark:text-amber-300 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 hover:bg-amber-100 dark:hover:bg-amber-900/40 rounded-lg transition-colors"
              >
                Undo Last Apply
              </button>
            )}

            {/* Save / Cancel */}
            <div className="flex gap-2 mt-auto">
              <button
                onClick={handleSave}
                disabled={!imageLoaded}
                className="flex-1 py-2.5 text-sm font-semibold text-white bg-[#619CD1] hover:bg-[#4A84BA] disabled:opacity-50 disabled:cursor-not-allowed rounded-xl transition-colors"
              >
                Save
              </button>
              <button
                onClick={onClose}
                className="flex-1 py-2.5 text-sm font-medium text-gray-700 dark:text-gray-300 bg-gray-100 dark:bg-gray-800 hover:bg-gray-200 dark:hover:bg-gray-700 rounded-xl border border-gray-300 dark:border-gray-600 transition-colors"
              >
                Cancel
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
