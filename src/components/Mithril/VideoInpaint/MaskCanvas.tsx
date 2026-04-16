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
  videoFile: File;
  width?: number;
  height?: number;
}

/**
 * MaskCanvas — renders the first frame of a video on a canvas and lets the
 * user paint a white brush mask over the area where the object should be inserted.
 *
 * White pixels = insert area (passed to Vertex AI as "insert" mask mode)
 * Black pixels = keep original
 *
 * exportMask() returns a binary PNG Blob at the video's native resolution.
 */
const MaskCanvas = forwardRef<MaskCanvasHandle, MaskCanvasProps>(
  function MaskCanvas({ videoFile, width = 640, height = 360 }, ref) {
    const frameCanvasRef = useRef<HTMLCanvasElement>(null);
    const maskCanvasRef = useRef<HTMLCanvasElement>(null);
    const [brushSize, setBrushSize] = useState(30);
    const [isDrawing, setIsDrawing] = useState(false);
    const [nativeWidth, setNativeWidth] = useState(width);
    const [nativeHeight, setNativeHeight] = useState(height);

    // Extract first frame from video
    useEffect(() => {
      const url = URL.createObjectURL(videoFile);
      const video = document.createElement("video");
      video.src = url;
      video.crossOrigin = "anonymous";
      video.muted = true;

      const onLoaded = () => {
        video.currentTime = 0.001;
      };

      const onSeeked = () => {
        const nW = video.videoWidth || width;
        const nH = video.videoHeight || height;
        setNativeWidth(nW);
        setNativeHeight(nH);

        const frameCanvas = frameCanvasRef.current;
        const maskCanvas = maskCanvasRef.current;
        if (!frameCanvas || !maskCanvas) return;

        // Scale display size keeping aspect ratio within container
        const scale = Math.min(width / nW, height / nH);
        const dispW = Math.round(nW * scale);
        const dispH = Math.round(nH * scale);

        frameCanvas.width = dispW;
        frameCanvas.height = dispH;
        maskCanvas.width = dispW;
        maskCanvas.height = dispH;

        const ctx = frameCanvas.getContext("2d")!;
        ctx.drawImage(video, 0, 0, dispW, dispH);

        // Clear mask canvas to solid black
        const mCtx = maskCanvas.getContext("2d")!;
        mCtx.fillStyle = "black";
        mCtx.fillRect(0, 0, dispW, dispH);

        URL.revokeObjectURL(url);
        video.remove();
      };

      video.addEventListener("loadeddata", onLoaded);
      video.addEventListener("seeked", onSeeked);
      video.load();

      return () => {
        video.removeEventListener("loadeddata", onLoaded);
        video.removeEventListener("seeked", onSeeked);
        URL.revokeObjectURL(url);
      };
    }, [videoFile, width, height]);

    useImperativeHandle(ref, () => ({
      exportMask(): Promise<Blob> {
        return new Promise((resolve, reject) => {
          const maskCanvas = maskCanvasRef.current;
          if (!maskCanvas) return reject(new Error("Mask canvas not ready"));

          // Scale mask up to native video resolution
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
        </div>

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
          Paint white over the area where the object should be inserted. Black areas keep the original.
        </p>
      </div>
    );
  }
);

export default MaskCanvas;
