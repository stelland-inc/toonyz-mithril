"use client";

import { useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Frame, Rc3NotReadyShot } from "../../services/firestore/types";
import { canAccept, reasonKey } from "../utils/frameReasons";
import { shotLabel } from "../utils/shotLabels";

interface FramesNeedLookProps {
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId: string;
  /** Null without a session user: nothing can be approved. */
  approverName: string | null;
  frames: Rc3Frame[];
  /** The refusal's shots. */
  notReady: Rc3NotReadyShot[];
  /** Newer reasons, or what is left once some shots are accepted. */
  onChange: (notReady: Rc3NotReadyShot[]) => void;
  /** The way to the Storyboard step; none where the page is already on it. */
  onGoStoryboard?: () => void;
}

/** A shot that only needs its reasons accepted: it has a picture and an approval, and no fact against it. */
const acceptable = (shot: Rc3NotReadyShot) => canAccept(shot.reasons) && !shot.reasons.some((r) => r.code === "NOT_APPROVED");

/**
 * #1120 D9: why the video plan or a clip was refused, shot by shot in sentences, with the one action that accepts the
 * frames that need nothing but a look.
 */
export function FramesNeedLook({
  projectId,
  runId,
  directionId,
  storyboardId,
  approverName,
  frames,
  notReady,
  onChange,
  onGoStoryboard,
}: FramesNeedLookProps) {
  const { t } = useLanguage();
  const [state, setState] = useState<"busy" | "changed" | "failed" | null>(null);
  const imageOf = (shotId: string) => frames.find((f) => f.shotId === shotId)?.imageKey;
  const usable = approverName === null ? [] : notReady.filter((shot) => acceptable(shot) && imageOf(shot.shotId));

  const useAnyway = async () => {
    setState("busy");
    try {
      const response = await fetch("/api/rc3-approvals/frames", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          projectId,
          runId,
          directionId,
          storyboardId,
          approverName,
          frames: usable.map((shot) => ({
            shotId: shot.shotId,
            imageKey: imageOf(shot.shotId),
            seen: [...new Set(shot.reasons.map((r) => r.code))],
          })),
        }),
      });
      const data = await response.json().catch(() => null);
      if (response.ok) {
        setState(null);
        onChange(notReady.filter((shot) => !usable.includes(shot)));
      } else if (data?.code === "reasons_changed" && Array.isArray(data.frames)) {
        setState("changed");
        onChange(
          notReady.map((shot) => {
            const newer = (data.frames as Rc3NotReadyShot[]).find((f) => f.shotId === shot.shotId);
            return newer ? { ...shot, reasons: newer.reasons } : shot;
          })
        );
      } else {
        setState("failed");
      }
    } catch (error) {
      console.error("Failed to approve RC3 frames:", error);
      setState("failed");
    }
  };

  if (notReady.length === 0) return null;
  return (
    <div
      role="alert"
      className="space-y-3 rounded-2xl border border-status-pending/30 bg-status-pending/10 px-4 py-3 text-sm"
      data-testid="video-frames-need-look"
    >
      <p className="flex items-center gap-2 font-medium text-status-pending">
        <AlertTriangle className="size-4 shrink-0" aria-hidden />
        {interpolate(t("rc3_video_frames_need_look"), { n: String(notReady.length) })}
      </p>
      {/* A whole storyboard can be listed here: it scrolls, so the button under it stays in view. */}
      <ul className="max-h-56 space-y-1.5 overflow-y-auto overscroll-contain" tabIndex={notReady.length > 8 ? 0 : undefined}>
        {notReady.map((shot) => (
          <li key={shot.shotId} className="flex flex-wrap gap-x-2 text-ink">
            <span className="font-medium">{shotLabel(t, shot.shotId)}</span>
            <span className="text-ink-muted">{[...new Set(shot.reasons.map((r) => t(reasonKey(r))))].join(" ")}</span>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-2.5">
        {usable.length > 0 && (
          <Button size="sm" className="gap-2" onClick={useAnyway} disabled={state === "busy"}>
            {state === "busy" && <Loader2 className="h-4 w-4 animate-spin" />}
            {t("rc3_frames_use_anyway")}
          </Button>
        )}
        {onGoStoryboard && (
          <Button variant="outline" size="sm" onClick={onGoStoryboard}>
            {t("rc3_step_go_storyboard")}
          </Button>
        )}
      </div>
      {state === "changed" && <p className="text-status-pending">{t("rc3_frame_reasons_changed")}</p>}
      {state === "failed" && <p className="text-status-failed">{t("rc3_storyboard_approve_failed")}</p>}
    </div>
  );
}
