"use client";

import { useEffect, useRef, useState } from "react";
import { Reorder, useDragControls } from "framer-motion";
import { Copy, Trash2, Blend, GripHorizontal, Music } from "lucide-react";
import { NativeSelect, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TimelineClip } from "./mockClips";
import { clampTrimIn, clampTrimOut } from "./useTimelinePlayback";
import { buildTrimSnapPoints, resolveSnap } from "./snapping";

const SNAP_PIXEL_THRESHOLD = 8;
const RATE_OPTIONS = [0.5, 0.75, 1, 1.25, 1.5, 2];
const VOLUME_OPTIONS = [0, 0.5, 1, 1.5, 2];
// Below this width the extra per-clip controls would overlap; zoom in to reach them.
const MIN_WIDTH_FOR_EXTRAS = 120;

/** The small icon buttons on a clip (duplicate, fade, delete). */
const clipButton =
  "flex size-4 items-center justify-center rounded text-ink-subtle transition-colors hover:bg-white/15 hover:text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60";
/** The clip's speed and volume pickers: `NativeSelect` shrunk to fit inside a timeline clip. */
const clipSelect = "h-5 rounded-md border-white/10 bg-black/30 pl-1.5 pr-4 text-[10px] text-ink-muted hover:bg-black/40";
const clipSelectWrapper = "shrink-0 [&>svg]:right-1 [&>svg]:size-2.5";

interface TrimValues {
  trimIn: number;
  trimOut: number;
}

interface ClipItemProps {
  clip: TimelineClip;
  pixelsPerSecond: number;
  /** Global timeline playhead position, in seconds — used as a snap target while trimming. */
  playheadSec: number;
  /** Where this clip starts on the global timeline (sum of preceding clips' effective durations). */
  clipStartSec: number;
  onTrimChange: (clipId: string, next: TrimValues) => void;
  /** Absent: the speed is fixed at 1x (RC3 with the duration planner, audit P1.5). */
  onRateChange?: (clipId: string, rate: number) => void;
  onDuplicate: (clipId: string) => void;
  onVolumeChange: (clipId: string, volume: number) => void;
  onFadeToggle: (clipId: string) => void;
  /** Music is on for this timeline (#1044): the per-clip bed switch is shown only then. */
  musicEnabled?: boolean;
  onMusicMuteToggle?: (clipId: string) => void;
  onDelete: (clipId: string) => void;
  canDelete: boolean;
  onReorderCommit: () => void;
}

export default function ClipItem({
  clip,
  pixelsPerSecond,
  playheadSec,
  clipStartSec,
  onTrimChange,
  onRateChange,
  onDuplicate,
  onVolumeChange,
  onFadeToggle,
  musicEnabled = false,
  onMusicMuteToggle,
  onDelete,
  canDelete,
  onReorderCommit,
}: ClipItemProps) {
  const { t } = useLanguage();
  const dragControls = useDragControls();
  const [previewTrim, setPreviewTrim] = useState<TrimValues | null>(null);
  const effectiveTrim = previewTrim ?? { trimIn: clip.trimIn, trimOut: clip.trimOut };
  const rate = clip.playbackRate ?? 1;
  // Displayed width must divide by rate too — offsets/durations upstream
  // (useTimelinePlayback) already do, so a sped-up clip needs to look shorter
  // here or the row's spacing wouldn't match where clips actually land.
  const width = Math.max(((effectiveTrim.trimOut - effectiveTrim.trimIn) / rate) * pixelsPerSecond, 32);

  const showExtras = width >= MIN_WIDTH_FOR_EXTRAS;
  const volume = clip.volume ?? 1;
  const fadeOn = (clip.fadeIn ?? 0) > 0 || (clip.fadeOut ?? 0) > 0;

  // Effective (global-timeline) duration — matches useTimelinePlayback's offsets.
  const clipDuration = (clip.trimOut - clip.trimIn) / rate;
  const playheadOffset = playheadSec - clipStartSec;
  const playheadLocalSec =
    playheadOffset >= 0 && playheadOffset <= clipDuration ? clip.trimIn + playheadOffset * rate : null;

  const handleCommit = (next: TrimValues) => {
    setPreviewTrim(null);
    onTrimChange(clip.id, next);
  };

  return (
    <Reorder.Item
      value={clip}
      dragListener={false}
      dragControls={dragControls}
      onDragEnd={onReorderCommit}
      style={{ width }}
      whileDrag={{ zIndex: 10, boxShadow: "0 4px 16px rgba(0,0,0,0.5)" }}
      className="relative h-20 shrink-0 select-none overflow-hidden rounded-xl border border-line-strong bg-surface-raised/60"
    >
      {/* Drag grip — the only region that can initiate a reorder drag */}
      <div
        onPointerDown={(e) => dragControls.start(e)}
        className="flex h-5 cursor-grab items-center justify-center border-b border-line bg-white/[0.06] text-ink-subtle transition-colors hover:bg-white/10 hover:text-ink-muted active:cursor-grabbing"
      >
        <GripHorizontal aria-hidden className="size-3.5" />
      </div>

      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onDuplicate(clip.id);
        }}
        onPointerDown={(e) => e.stopPropagation()}
        title={t("video_timeline_duplicate")}
        aria-label={t("video_timeline_duplicate")}
        className={cn(clipButton, "absolute right-0.5 top-0.5 z-20")}
      >
        <Copy size={10} />
      </button>

      {showExtras && (
        <div className="absolute left-0.5 top-0.5 z-20 flex items-center gap-0.5">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onFadeToggle(clip.id);
            }}
            onPointerDown={(e) => e.stopPropagation()}
            title={t("video_timeline_fade")}
            aria-label={t("video_timeline_fade")}
            aria-pressed={fadeOn}
            className={cn(clipButton, fadeOn && "bg-brand/40 text-ink hover:bg-brand/50 hover:text-ink")}
          >
            <Blend size={10} />
          </button>
          {musicEnabled && onMusicMuteToggle && (
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onMusicMuteToggle(clip.id);
              }}
              onPointerDown={(e) => e.stopPropagation()}
              title={clip.musicMuted ? t("video_timeline_music_off") : t("video_timeline_music_on")}
              aria-label={t("video_timeline_music_clip")}
              aria-pressed={!clip.musicMuted}
              className={`flex h-4 w-4 items-center justify-center rounded transition-colors hover:bg-white/20 ${
                clip.musicMuted ? "text-white/40 line-through hover:text-white" : "bg-[#619CD1]/40 text-white"
              }`}
            >
              <Music size={10} />
            </button>
          )}
          <button
            type="button"
            disabled={!canDelete}
            onClick={(e) => {
              e.stopPropagation();
              onDelete(clip.id);
            }}
            onPointerDown={(e) => e.stopPropagation()}
            title={t("video_timeline_delete")}
            aria-label={t("video_timeline_delete")}
            className={cn(
              clipButton,
              "hover:bg-status-failed/30 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-ink-subtle"
            )}
          >
            <Trash2 size={10} />
          </button>
        </div>
      )}

      <div
        className="flex h-[calc(100%-1.25rem)] flex-col items-center justify-center gap-0.5 px-2"
        style={{ background: `linear-gradient(135deg, ${clip.accentColor}33, ${clip.accentColor}0d)` }}
      >
        <span className="max-w-full truncate text-xs font-medium text-ink">{clip.label}</span>
        <span className="flex items-center gap-1 font-label text-[10px] tabular-nums text-ink-subtle">
          {(effectiveTrim.trimOut - effectiveTrim.trimIn).toFixed(1)}s
          {onRateChange && (
            <NativeSelect
              size="sm"
              value={rate}
              onChange={(e) => onRateChange(clip.id, Number(e.target.value))}
              onPointerDown={(e) => e.stopPropagation()}
              title={t("video_timeline_speed")}
              aria-label={t("video_timeline_speed")}
              className={clipSelect}
              wrapperClassName={clipSelectWrapper}
            >
              {RATE_OPTIONS.map((r) => (
                <option key={r} value={r}>
                  {r}x
                </option>
              ))}
            </NativeSelect>
          )}
          {showExtras && (
            <NativeSelect
              size="sm"
              value={volume}
              onChange={(e) => onVolumeChange(clip.id, Number(e.target.value))}
              onPointerDown={(e) => e.stopPropagation()}
              title={t("video_timeline_volume")}
              aria-label={t("video_timeline_volume")}
              className={clipSelect}
              wrapperClassName={clipSelectWrapper}
            >
              {VOLUME_OPTIONS.map((v) => (
                <option key={v} value={v}>
                  {v === 0 ? t("video_timeline_mute") : `${Math.round(v * 100)}%`}
                </option>
              ))}
            </NativeSelect>
          )}
        </span>
      </div>

      <TrimHandle
        side="left"
        clip={clip}
        pixelsPerSecond={pixelsPerSecond}
        playheadLocalSec={playheadLocalSec}
        onPreview={setPreviewTrim}
        onCommit={handleCommit}
      />
      <TrimHandle
        side="right"
        clip={clip}
        pixelsPerSecond={pixelsPerSecond}
        playheadLocalSec={playheadLocalSec}
        onPreview={setPreviewTrim}
        onCommit={handleCommit}
      />
    </Reorder.Item>
  );
}

function TrimHandle({
  side,
  clip,
  pixelsPerSecond,
  playheadLocalSec,
  onPreview,
  onCommit,
}: {
  side: "left" | "right";
  clip: TimelineClip;
  pixelsPerSecond: number;
  playheadLocalSec: number | null;
  onPreview: (next: TrimValues) => void;
  onCommit: (next: TrimValues) => void;
}) {
  const draggingRef = useRef<{ startX: number; startTrimIn: number; startTrimOut: number } | null>(null);
  const [snapped, setSnapped] = useState(false);

  // A stable listener (registered once) that only acts while a drag session is
  // live — avoids the stale-closure/mismatched-identity issues of attaching
  // and detaching a fresh handler on every pointerdown/up.
  const latestOnPreview = useRef(onPreview);
  useEffect(() => {
    latestOnPreview.current = onPreview;
  });
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key !== "Escape" || !draggingRef.current) return;
      const { startTrimIn, startTrimOut } = draggingRef.current;
      latestOnPreview.current({ trimIn: startTrimIn, trimOut: startTrimOut });
      draggingRef.current = null;
      setSnapped(false);
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const computeNext = (clientX: number, shiftHeld: boolean): TrimValues => {
    const drag = draggingRef.current!;
    const deltaSec = (clientX - drag.startX) / pixelsPerSecond;
    const maxSnapDistance = SNAP_PIXEL_THRESHOLD / pixelsPerSecond;

    if (side === "left") {
      let candidate = drag.startTrimIn + deltaSec;
      let didSnap = false;
      if (!shiftHeld) {
        const snapPoints = buildTrimSnapPoints({ sourceDuration: clip.sourceDuration, playheadLocalSec });
        const result = resolveSnap({ target: candidate, points: snapPoints, maxDistance: maxSnapDistance });
        didSnap = result.snapPoint !== null;
        candidate = result.time;
      }
      setSnapped(didSnap);
      return { trimIn: clampTrimIn(candidate, drag.startTrimOut), trimOut: drag.startTrimOut };
    }

    let candidate = drag.startTrimOut + deltaSec;
    let didSnap = false;
    if (!shiftHeld) {
      const snapPoints = buildTrimSnapPoints({ sourceDuration: clip.sourceDuration, playheadLocalSec });
      const result = resolveSnap({ target: candidate, points: snapPoints, maxDistance: maxSnapDistance });
      didSnap = result.snapPoint !== null;
      candidate = result.time;
    }
    setSnapped(didSnap);
    return { trimIn: drag.startTrimIn, trimOut: clampTrimOut(candidate, drag.startTrimIn, clip.sourceDuration) };
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.stopPropagation();
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      // Some environments report no "active" pointer for capture; dragging still works via move/up.
    }
    draggingRef.current = { startX: e.clientX, startTrimIn: clip.trimIn, startTrimOut: clip.trimOut };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    onPreview(computeNext(e.clientX, e.shiftKey));
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    const next = computeNext(e.clientX, e.shiftKey);
    try {
      e.currentTarget.releasePointerCapture(e.pointerId);
    } catch {
      // No-op if the pointer was never captured.
    }
    draggingRef.current = null;
    setSnapped(false);
    onCommit(next);
  };

  return (
    <div
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      className={cn(
        "absolute top-0 bottom-0 z-10 w-2 cursor-ew-resize transition-colors",
        snapped ? "bg-status-completed" : "bg-white/25 hover:bg-brand-strong/70",
        side === "left" ? "left-0" : "right-0"
      )}
    />
  );
}
