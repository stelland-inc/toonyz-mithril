"use client";

import { Loader2 } from "lucide-react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import { isRc3FrameEntryRestorable, rc3FrameDraws } from "../../services/firestore/rc3Runs";
import type { Rc3Frame, Rc3Storyboard } from "../../services/firestore/types";
import { DrawnWith } from "./DrawnWith";
import { drawOfKey, frameImages } from "../utils/revision";
import { pageDateTime } from "../utils/pageDate";
import type { useRc3FrameRestore } from "../hooks/useRc3FrameRestore";

export type Rc3FrameRestoreApi = ReturnType<typeof useRc3FrameRestore>;

/** One message per code the restore route can refuse with (#1019 S6); anything else is generic. */
const RESTORE_ERROR_KEYS: Record<string, TranslationKey> = {
  frame_busy: "rc3_frame_restore_error_frame_busy",
  frame_changed: "rc3_frame_restore_error_frame_changed",
  entry_not_found: "rc3_frame_restore_error_entry_not_found",
  entry_older_text: "rc3_frame_restore_error_entry_older_text",
  storyboard_not_ready: "rc3_frame_restore_error_storyboard_not_ready",
  script_changed: "rc3_frame_restore_error_script_changed",
  sheets_changed: "rc3_frame_restore_error_sheets_changed",
  step3_changed: "rc3_job_refused_step3_changed", // CC-3 (Phase A review M-3)
  direction_changed: "rc3_frame_restore_error_direction_changed",
  direction_not_found: "rc3_frame_restore_error_not_found",
  storyboard_not_found: "rc3_frame_restore_error_not_found",
  shot_not_found: "rc3_frame_restore_error_not_found",
};

function formatDrawnAt(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "" : pageDateTime(date);
}

interface StoryboardFrameHistoryProps {
  frame: Rc3Frame;
  storyboard: Rc3Storyboard;
  /** #996 D7: the storyboard was made from an older direction; images can be read, not swapped. */
  stale: boolean;
  restore: Rc3FrameRestoreApi;
  /** #1104: the frame's approval still counts; the approved row is solid then, muted otherwise. */
  approved?: boolean;
}

/**
 * A frame's earlier first images (#1019): the current one and each history entry, newest first.
 * An entry drawn from the shot's current text can be brought back; the others say why not.
 * The swap itself is the backend's; the card updates from the frame subscription.
 */
export function StoryboardFrameHistory({ frame, storyboard, stale, restore, approved = false }: StoryboardFrameHistoryProps) {
  const { t } = useLanguage();
  const draws = rc3FrameDraws(frame);
  const images = frameImages(frame);
  const approvedKey = frame.approval?.imageKey ?? null;
  const earlierCount = draws.filter((d) => !d.current).length;
  if (earlierCount === 0) return null;

  const shotId = frame.shotId;
  const drawing = frame.status === "queued" || frame.status === "drawing";
  const disabled = drawing || stale || restore.saving || !frame.imageKey;
  const errorCode = restore.errorShotId === shotId ? restore.errorCode : null;

  return (
    <details className="space-y-2" data-testid={`frame-history-${shotId}`}>
      <summary className="cursor-pointer text-xs text-ink-subtle">
        {interpolate(t("rc3_frame_history_title"), { n: String(earlierCount) })}
      </summary>
      <ul className="space-y-2">
        {draws.map((draw) => {
          const restorable = draw.entry ? isRc3FrameEntryRestorable(draw.entry, storyboard, shotId) : false;
          return (
            <li
              key={draw.imageKey}
              className="space-y-1 rounded border p-2 border-line"
              data-testid={`frame-draw-${shotId}-${draw.imageKey}`}
            >
              <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                {draw.current && <span className="font-bold">{t("rc3_frame_history_current")}</span>}
                {drawOfKey(images, draw.imageKey) !== null && (
                  <span className="font-mono">{interpolate(t("rc3_image_tag"), { n: drawOfKey(images, draw.imageKey) as number })}</span>
                )}
                {approvedKey !== null && draw.imageKey === approvedKey && (
                  <span
                    className={approved ? "font-medium text-status-completed" : "text-ink-subtle"}
                    data-testid={`frame-approved-${shotId}-${draw.imageKey}`}
                  >
                    {t("rc3_frame_history_approved")}
                  </span>
                )}
                <span>{formatDrawnAt(draw.drawnAt)}</span>
                {draw.costUsd != null && <span className="font-mono">${draw.costUsd.toFixed(2)}</span>}
                {draw.entry &&
                  (restorable ? (
                    <Button
                      variant="outline"
                      className="h-auto gap-1 px-2 py-0.5 text-xs"
                      onClick={() => frame.imageKey && restore.restore(shotId, draw.imageKey, frame.imageKey)}
                      disabled={disabled}
                      data-testid={`frame-use-${shotId}-${draw.imageKey}`}
                    >
                      {restore.saving && <Loader2 className="h-3 w-3 animate-spin" />}
                      {t("rc3_frame_history_use")}
                    </Button>
                  ) : (
                    <span data-testid={`frame-reason-${shotId}-${draw.imageKey}`}>
                      {t(
                        draw.entry.prompt
                          ? "rc3_frame_history_reason_older_text"
                          : "rc3_frame_history_reason_no_text"
                      )}
                    </span>
                  ))}
              </div>
              <DrawnWith model={draw.imageModel} />
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={draw.imageUrl} alt={shotId} loading="lazy" className="max-h-48 w-full rounded object-contain" />
            </li>
          );
        })}
      </ul>
      {errorCode && (
        <p role="alert" className="text-sm text-status-failed" data-testid={`frame-restore-error-${shotId}`}>
          {t(RESTORE_ERROR_KEYS[errorCode] ?? "rc3_frame_restore_error_generic")}
        </p>
      )}
    </details>
  );
}
