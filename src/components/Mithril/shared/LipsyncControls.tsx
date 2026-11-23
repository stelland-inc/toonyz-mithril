"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { LipsyncBadgeData, LipsyncStatus } from "./lipsyncBadge";

const STATUS_KEYS: Record<LipsyncStatus, TranslationKey> = {
  applied: "rc3_video_lipsync_applied",
  fallback: "rc3_video_lipsync_fallback",
  skipped: "rc3_video_lipsync_skipped",
};

const STATUS_STYLES: Record<LipsyncStatus, string> = {
  applied: "bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300",
  fallback: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-300",
  skipped: "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300",
};

/** Reasons the backend writes (#1009 R11); an unknown code is shown as is. */
const REASON_KEYS: Record<string, TranslationKey> = {
  line_too_long: "rc3_video_lipsync_reason_line_too_long",
  budget: "rc3_video_lipsync_reason_budget",
  moderation: "rc3_video_lipsync_reason_moderation",
  error: "rc3_video_lipsync_reason_error",
  wrong_line: "rc3_video_lipsync_reason_wrong_line",
  stretch_out_of_range: "rc3_video_lipsync_reason_stretch_out_of_range",
  sync_over_80ms: "rc3_video_lipsync_reason_sync_over_80ms",
  stream_timestamps: "rc3_video_lipsync_reason_stream_timestamps",
  cost_unknown: "rc3_video_lipsync_reason_cost_unknown",
  ref_transcript_mismatch: "rc3_video_lipsync_reason_ref_transcript_mismatch",
  multi_speaker: "rc3_video_lipsync_reason_multi_speaker",
  unknown_speaker: "rc3_video_lipsync_reason_unknown_speaker",
  old_clip: "rc3_video_lipsync_reason_old_clip",
  no_voice: "rc3_video_lipsync_reason_no_voice",
  no_key: "rc3_video_lipsync_reason_no_key",
  prepare_failed: "rc3_video_lipsync_reason_prepare_failed",
};

/** Lip-synced / Plain audio badge with the reason and the render count (#1009 R11). */
export function LipsyncBadgeView({ badge, testId }: { badge: LipsyncBadgeData | null; testId: string }) {
  const { t } = useLanguage();
  if (!badge) return null;
  const reasonKey = badge.reason ? REASON_KEYS[badge.reason] : undefined;
  const reason = badge.reason ? (reasonKey ? t(reasonKey) : badge.reason) : null;
  return (
    <span
      className={`rounded px-2 py-0.5 text-xs font-bold ${STATUS_STYLES[badge.status]}`}
      data-testid={testId}
      data-status={badge.status}
      data-voiced={badge.voiced ? "true" : undefined}
      data-native={badge.native ? "true" : undefined}
      data-no-effects={badge.noEffects ? "true" : undefined}
    >
      {t(
        badge.noEffects
          ? "lipsync_badge_no_effects"
          : badge.native
            ? "lipsync_badge_native"
            : badge.voiced
              ? "rc3_video_lipsync_voiced"
              : STATUS_KEYS[badge.status]
      )}
      {reason && <span className="font-normal"> · {reason}</span>}
      {badge.fit && (
        <span className="font-mono font-normal" data-testid={`${testId}-fit`}>
          {" "}
          · {interpolate(t("rc3_video_lipsync_fit"), { line: badge.fit.lineSec.toFixed(1), limit: badge.fit.limitSec.toFixed(1) })}
        </span>
      )}
      {badge.speedup && (
        <span className="font-mono font-normal" data-testid={`${testId}-speedup`}>
          {" "}
          · {interpolate(t("rc3_video_lipsync_speedup"), { factor: badge.speedup.toFixed(2) })}
        </span>
      )}
      {badge.renders > 1 && (
        <span className="font-mono font-normal"> · {interpolate(t("rc3_video_lipsync_renders"), { n: String(badge.renders) })}</span>
      )}
    </span>
  );
}

/** The PD's delivery tag for a spoken line (#1009 R6). Saved on request; read at the next render. */
export function DeliveryTagEditor({
  testId,
  inputTestId,
  value,
  onSave,
}: {
  testId: string;
  inputTestId: string;
  value: string;
  onSave: (tag: string) => Promise<void> | void;
}) {
  const { t } = useLanguage();
  const [text, setText] = useState(value);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => setText(value), [value]);

  const save = async () => {
    setSaving(true);
    setFailed(false);
    try {
      await onSave(text);
    } catch {
      setFailed(true);
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-1" data-testid={testId}>
      <label className="flex flex-wrap items-center gap-2 text-xs font-bold text-gray-500 dark:text-gray-400">
        {t("rc3_video_delivery_label")}
        <input
          type="text"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder={t("rc3_video_delivery_placeholder")}
          className="w-48 rounded border border-gray-300 bg-white px-2 py-1 text-sm font-normal text-gray-900 dark:border-gray-600 dark:bg-gray-900 dark:text-gray-100"
          data-testid={inputTestId}
        />
        <Button
          variant="outline"
          className="h-auto px-3 py-1 text-sm"
          onClick={save}
          disabled={saving || text.trim() === value.trim()}
        >
          {saving ? t("rc3_video_delivery_saving") : t("rc3_video_delivery_save")}
        </Button>
      </label>
      <p className="text-xs text-gray-500 dark:text-gray-400">{t("rc3_video_delivery_hint")}</p>
      {failed && (
        <p className="text-xs text-red-600 dark:text-red-400" role="alert">
          {t("rc3_video_delivery_failed")}
        </p>
      )}
    </div>
  );
}
