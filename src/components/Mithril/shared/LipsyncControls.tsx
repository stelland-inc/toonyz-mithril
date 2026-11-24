"use client";

import { useEffect, useState } from "react";
import { Check } from "lucide-react";
import { Button, Field, Input, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { LipsyncBadgeData, LipsyncStatus } from "./lipsyncBadge";

const STATUS_KEYS: Record<LipsyncStatus, TranslationKey> = {
  applied: "rc3_video_lipsync_applied",
  fallback: "rc3_video_lipsync_fallback",
  skipped: "rc3_video_lipsync_skipped",
};

/** Same statuses when the shipped clip has no dialogue audio at all ("No audio", not "Plain audio"). */
const SILENT_STATUS_KEYS: Partial<Record<LipsyncStatus, TranslationKey>> = {
  fallback: "rc3_video_lipsync_fallback_silent",
  skipped: "rc3_video_lipsync_skipped_silent",
};

const STATUS_STYLES: Record<LipsyncStatus, string> = {
  applied: "border-status-completed/30 bg-status-completed/10 text-status-completed",
  fallback: "border-status-draft/30 bg-status-draft/10 text-status-draft",
  skipped: "border-line-strong bg-white/[0.04] text-ink-muted",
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
  auth_failed: "rc3_video_lipsync_reason_auth_failed",
  quota_exceeded: "rc3_video_lipsync_reason_quota_exceeded",
  checker_unavailable: "rc3_video_lipsync_reason_checker_unavailable",
};

/** #1030 D7: the same reasons on a clip voiced on purpose without lip-sync (`badge.voiced`). */
const VOICED_REASON_KEYS: Record<string, TranslationKey> = {
  multi_speaker: "rc3_video_lipsync_reason_multi_speaker_voiced",
  unknown_speaker: "rc3_video_lipsync_reason_unknown_speaker_voiced",
};

/** Lip-synced / Plain audio badge with the reason and the render count (#1009 R11). */
export function LipsyncBadgeView({ badge, testId }: { badge: LipsyncBadgeData | null; testId: string }) {
  const { t } = useLanguage();
  if (!badge) return null;
  const reasonKey = badge.reason
    ? (badge.voiced ? VOICED_REASON_KEYS[badge.reason] : undefined) ?? REASON_KEYS[badge.reason]
    : undefined;
  const reason = badge.reason ? (reasonKey ? t(reasonKey) : badge.reason) : null;
  return (
    <span
      className={cn("rounded-full border px-2.5 py-0.5 text-xs font-semibold leading-5", STATUS_STYLES[badge.status])}
      data-testid={testId}
      data-status={badge.status}
      data-silent={badge.silent ? "true" : undefined}
      data-voiced={badge.voiced ? "true" : undefined}
      data-native={badge.native ? "true" : undefined}
      data-no-effects={badge.noEffects ? "true" : undefined}
    >
      <span aria-hidden className="mr-1.5 inline-block size-1.5 rounded-full bg-current align-middle" />
      {t(
        badge.noEffects
          ? "lipsync_badge_no_effects"
          : badge.native
            ? "lipsync_badge_native"
            : (badge.silent && SILENT_STATUS_KEYS[badge.status]) ||
              (badge.voiced ? "rc3_video_lipsync_voiced" : STATUS_KEYS[badge.status]),
      )}
      {reason && <span className="font-normal opacity-90"> · {reason}</span>}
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
    <div data-testid={testId}>
      {/* One field, so its save button sits right beside it. */}
      <Field label={t("rc3_video_delivery_label")} hint={t("rc3_video_delivery_hint")}>
        <div className="flex flex-wrap items-center gap-2">
          <Input
            type="text"
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={t("rc3_video_delivery_placeholder")}
            className="h-9 rounded-lg px-3 text-small"
            wrapperClassName="min-w-0 flex-1 sm:max-w-xs"
            data-testid={inputTestId}
          />
          <Button variant="secondary" size="sm" onClick={save} loading={saving} disabled={saving || text.trim() === value.trim()}>
            {!saving && <Check aria-hidden />}
            {saving ? t("rc3_video_delivery_saving") : t("rc3_video_delivery_save")}
          </Button>
        </div>
      </Field>
      {failed && (
        <p className="mt-2 text-xs text-status-failed" role="alert">
          {t("rc3_video_delivery_failed")}
        </p>
      )}
    </div>
  );
}
