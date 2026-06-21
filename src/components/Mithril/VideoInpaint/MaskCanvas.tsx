"use client";

import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";

export interface MaskCanvasHandle {
  exportMask(): Promise<Blob>;
}

interface MaskCanvasProps {
  videoFile?: File;
  videoUrl?: string;
  width?: number;
  height?: number;
}

/**
 * MaskCanvas — renders a seekable video frame on a canvas and lets the user
 * paint a white brush mask over the area where the object should be inserted.
 *
 * White pixels = insert area (passed to Vertex AI as "insert" mask mode)
 * Black pixels = keep original
 *
 * The time scrubber lets users pick any frame; the mask is preserved across seeks.
 * exportMask() returns a binary PNG Blob at the video's native resolution.
 */
const MaskCanvas = forwardRef<MaskCanvasHandle, MaskCanvasProps>(
  function MaskCanvas({ videoFile, videoUrl, width = 640, height = 360 }, ref) {
    const frameCanvasRef = useRef<HTMLCanvasElement>(null);
    const maskCanvasRef = useRef<HTMLCanvasElement>(null);
    const videoRef = useRef<HTMLVideoElement | null>(null);
    const objectUrlRef = useRef<string | null>(null);

    const [brushSize, setBrushSize] = useState(30);
    const [isDrawing, setIsDrawing] = useState(false);
    const [nativeWidth, setNativeWidth] = useState(width);
    const [nativeHeight, setNativeHeight] = useState(height);
    const [duration, setDuration] = useState(0);
    const [currentTime, setCurrentTime] = useState(0);
    const [isSeeking, setIsSeeking] = useState(false);

    // ── Load video and extract first frame ────────────────────────────────
    useEffect(() => {
      const src = videoFile ? URL.createObjectURL(videoFile) : videoUrl;
      if (!src) return;
      if (videoFile) objectUrlRef.current = src;

      const video = document.createElement("video");
      video.src = src;
      // crossOrigin only for object URLs; external URLs don't need it (we only read the mask canvas)
      if (videoFile) video.crossOrigin = "anonymous";
      video.muted = true;
      video.preload = "metadata";
      videoRef.current = video;

      const drawFrame = () => {
        const frameCanvas = frameCanvasRef.current;
        const maskCanvas = maskCanvasRef.current;
        if (!frameCanvas || !maskCanvas) return;

        const nW = video.videoWidth || width;
        const nH = video.videoHeight || height;
        setNativeWidth(nW);
        setNativeHeight(nH);

        const scale = Math.min(width / nW, height / nH);
        const dispW = Math.round(nW * scale);
        const dispH = Math.round(nH * scale);

        // Only resize canvases on first load (would wipe the mask otherwise)
        if (frameCanvas.width !== dispW || frameCanvas.height !== dispH) {
          frameCanvas.width = dispW;
          frameCanvas.height = dispH;
          maskCanvas.width = dispW;
          maskCanvas.height = dispH;

          const mCtx = maskCanvas.getContext("2d")!;
          mCtx.fillStyle = "black";
          mCtx.fillRect(0, 0, dispW, dispH);
        }

        const ctx = frameCanvas.getContext("2d")!;
        ctx.drawImage(video, 0, 0, dispW, dispH);
      };

      const onLoadedMetadata = () => {
        setDuration(video.duration);
        video.currentTime = 0.001;
      };

      const onSeeked = () => {
        drawFrame();
        setCurrentTime(video.currentTime);
        setIsSeeking(false);
      };

      video.addEventListener("loadedmetadata", onLoadedMetadata);
      video.addEventListener("seeked", onSeeked);
      video.load();

      return () => {
        video.removeEventListener("loadedmetadata", onLoadedMetadata);
        video.removeEventListener("seeked", onSeeked);
        video.src = "";
        videoRef.current = null;
        if (objectUrlRef.current) {
          URL.revokeObjectURL(objectUrlRef.current);
          objectUrlRef.current = null;
        }
      };
    }, [videoFile, videoUrl, width, height]);

    // ── Seek to a specific time and redraw the frame ───────────────────────
    const seekTo = (time: number) => {
      const video = videoRef.current;
      if (!video) return;
      setIsSeeking(true);
      video.currentTime = time;
    };

    // ── Imperative handle ─────────────────────────────────────────────────
    useImperativeHandle(ref, () => ({
      exportMask(): Promise<Blob> {
        return new Promise((resolve, reject) => {
          const maskCanvas = maskCanvasRef.current;
          if (!maskCanvas) return reject(new Error("Mask canvas not ready"));

          const exportCanvas = document.createElement("canvas");
          exportCanvas.width = nativeWidth;
          exportCanvas.height = nativeHeight;
          const ctx = exportCanvas.getContext("2d")!;
          ctx.drawImage(maskCanvas, 0, 0, nativeWidth, nativeHeight);

          exportCanvas.toBlob(
            (blob) => {
              if (blob) resolve(blob);
              else reject(new Error("Failed to export mask"));
            },
            "image/png"
          );
        });
      },
    }));

    // ── Drawing helpers ───────────────────────────────────────────────────
    function getPos(e: React.MouseEvent<HTMLCanvasElement>) {
      const rect = maskCanvasRef.current!.getBoundingClientRect();
      return {
        x: (e.clientX - rect.left) * (maskCanvasRef.current!.width / rect.width),
        y: (e.clientY - rect.top) * (maskCanvasRef.current!.height / rect.height),
      };
    }

    function paint(e: React.MouseEvent<HTMLCanvasElement>) {
      if (!isDrawing) return;
      const canvas = maskCanvasRef.current!;
      const ctx = canvas.getContext("2d")!;
      const { x, y } = getPos(e);
      ctx.fillStyle = "white";
      ctx.beginPath();
      ctx.arc(x, y, brushSize / 2, 0, Math.PI * 2);
      ctx.fill();
    }

    function clearMask() {
      const canvas = maskCanvasRef.current!;
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = "black";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
    }

    const formatTime = (s: number) => {
      const m = Math.floor(s / 60);
      const sec = Math.floor(s % 60);
      return `${m}:${sec.toString().padStart(2, "0")}`;
    };

    // ── Render ────────────────────────────────────────────────────────────
    return (
      <div className="flex flex-col gap-3">
        {/* Canvas stack */}
        <div className="relative inline-block border border-white/20 rounded overflow-hidden">
          <canvas ref={frameCanvasRef} className="block" />
          <canvas
            ref={maskCanvasRef}
            className="absolute inset-0 opacity-50 cursor-crosshair"
            onMouseDown={(e) => { setIsDrawing(true); paint(e); }}
            onMouseMove={paint}
            onMouseUp={() => setIsDrawing(false)}
            onMouseLeave={() => setIsDrawing(false)}
          />
          {isSeeking && (
            <div className="absolute inset-0 flex items-center justify-center bg-black/40">
              <span className="text-xs text-white/60">Loading frame…</span>
            </div>
          )}
        </div>

        {/* Time scrubber */}
        {duration > 0 && (
          <div className="flex items-center gap-2">
            <span className="text-xs text-white/40 w-10 text-right tabular-nums">
              {formatTime(currentTime)}
            </span>
            <input
              type="range"
              min={0}
              max={duration}
              step={0.05}
              value={currentTime}
              onChange={(e) => setCurrentTime(Number(e.target.value))}
              onMouseUp={(e) => seekTo(Number((e.target as HTMLInputElement).value))}
              onTouchEnd={(e) => seekTo(Number((e.target as HTMLInputElement).value))}
              className="flex-1 accent-white"
            />
            <span className="text-xs text-white/40 w-10 tabular-nums">
              {formatTime(duration)}
            </span>
          </div>
        )}

        {/* Controls */}
        <div className="flex items-center gap-4 text-sm">
          <label className="flex items-center gap-2 text-white/70">
            Brush size
            <input
              type="range"
              min={5}
              max={80}
              value={brushSize}
              onChange={(e) => setBrushSize(Number(e.target.value))}
              className="w-28"
            />
            <span className="w-6 text-white">{brushSize}</span>
          </label>

          <button
            type="button"
            onClick={clearMask}
            className="px-3 py-1 text-xs rounded border border-white/20 text-white/70 hover:text-white hover:border-white/40 transition-colors"
          >
            Clear mask
          </button>
        </div>

        <p className="text-xs text-white/40">
          Scrub to the frame you want, then paint white over the area where the object should be inserted. Black areas keep the original.
        </p>
      </div>
    );
  }
);

export default MaskCanvas;
