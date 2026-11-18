"use client";

import { useState } from "react";
import { Check, ChevronDown, MessagesSquare } from "lucide-react";
import { Button, Input, NativeSelect, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { Rc3DialogueRecord, Rc3LineDirection } from "../../services/firestore/types";

const ROLE_KEYS: Record<string, TranslationKey> = {
  lipsync: "rc3_dialogue_role_lipsync",
  offscreen: "rc3_dialogue_role_offscreen",
  layer: "rc3_dialogue_role_layer",
  narration: "rc3_dialogue_role_narration",
  unvoiced: "rc3_dialogue_role_unvoiced",
};

const ISSUE_KEYS: Record<string, TranslationKey> = {
  SECOND_SPEAKER_ON_SCREEN: "rc3_dialogue_issue_second_speaker",
  UNKNOWN_SPEAKER: "rc3_dialogue_issue_unknown_speaker",
};

const ROLE_STYLE: Record<string, string> = {
  lipsync: "bg-status-completed/15 text-status-completed",
  narration: "bg-brand/15 text-brand-strong",
  unvoiced: "bg-status-failed/15 text-status-failed",
};

/**
 * Audio V6 (intent rc3-shots-with-two-speakers-ship-silent): the episode's lines in order: who
 * speaks to whom, on screen or not, how the clip plays the line, and what the PD should look at
 * (a second speaker on screen whose mouth cannot move: split the shot). Warn-only.
 */
const LOUDNESS: Array<NonNullable<Rc3LineDirection["loudness"]>> = ["", "whisper", "soft", "loud", "shout"];
const PACE: Array<NonNullable<Rc3LineDirection["pace"]>> = ["", "slow", "fast"];

/** Audit P3.1: the PD's direction for one lip-synced line (tag, loudness, pace). */
export function LineDirectionEditor({
  lineId,
  value,
  onSave,
}: {
  lineId: string;
  value: Rc3LineDirection | undefined;
  onSave: (lineId: string, direction: Rc3LineDirection) => Promise<void> | void;
}) {
  const { t } = useLanguage();
  const [draft, setDraft] = useState<Rc3LineDirection>(value ?? {});
  const [saving, setSaving] = useState(false);
  const changed = JSON.stringify(draft) !== JSON.stringify(value ?? {});
  // One line's own small form: its Save sits right beside its fields.
  return (
    <div
      className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-white/[0.02] p-2"
      data-testid={`line-direction-${lineId}`}
    >
      <Input
        wrapperClassName="min-w-[12rem] flex-1"
        className="h-9 rounded-lg px-3 text-small"
        placeholder={t("rc3_line_direction_tag")}
        value={draft.tag ?? ""}
        onChange={(e) => setDraft({ ...draft, tag: e.target.value })}
        aria-label={t("rc3_line_direction_tag")}
      />
      <label className="flex items-center gap-2">
        <span className="text-[12px] font-medium text-ink-subtle">{t("rc3_line_direction_loudness")}</span>
        <NativeSelect
          size="sm"
          value={draft.loudness ?? ""}
          onChange={(e) => setDraft({ ...draft, loudness: e.target.value as Rc3LineDirection["loudness"] })}
          aria-label={t("rc3_line_direction_loudness")}
        >
          {LOUDNESS.map((v) => (
            <option key={v} value={v}>
              {v ? t(`rc3_line_loudness_${v}` as TranslationKey) : t("rc3_line_direction_auto")}
            </option>
          ))}
        </NativeSelect>
      </label>
      <label className="flex items-center gap-2">
        <span className="text-[12px] font-medium text-ink-subtle">{t("rc3_line_direction_pace")}</span>
        <NativeSelect
          size="sm"
          value={draft.pace ?? ""}
          onChange={(e) => setDraft({ ...draft, pace: e.target.value as Rc3LineDirection["pace"] })}
          aria-label={t("rc3_line_direction_pace")}
        >
          {PACE.map((v) => (
            <option key={v} value={v}>
              {v ? t(`rc3_line_pace_${v}` as TranslationKey) : t("rc3_line_direction_auto")}
            </option>
          ))}
        </NativeSelect>
      </label>
      <Button
        size="sm"
        variant={changed ? "primary" : "secondary"}
        disabled={!changed || saving}
        onClick={async () => {
          setSaving(true);
          try {
            await onSave(lineId, draft);
          } finally {
            setSaving(false);
          }
        }}
      >
        <Check aria-hidden />
        {t("rc3_line_direction_save")}
      </Button>
    </div>
  );
}

export function DialogueRecordPanel({
  record,
  names,
  direction,
  onDirect,
}: {
  record: Rc3DialogueRecord | null | undefined;
  names: (id: string) => string;
  /** Audit P3.1: the PD's per-line direction, editable when `onDirect` is given. */
  direction?: Record<string, Rc3LineDirection>;
  onDirect?: (lineId: string, direction: Rc3LineDirection) => Promise<void> | void;
}) {
  const { t } = useLanguage();
  if (!record || record.lines.length === 0) return null;
  return (
    <details className="group rounded-2xl border border-line bg-white/[0.02]" data-testid="dialogue-record">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-2xl px-3.5 py-2.5 text-small font-semibold text-ink outline-none transition-colors duration-200 hover:bg-white/[0.03] focus-visible:bg-white/[0.05] [&::-webkit-details-marker]:hidden">
        <span className="flex min-w-0 items-center gap-2">
          <MessagesSquare aria-hidden className="size-4 shrink-0 text-brand-strong" />
          <span className="truncate">
            {interpolate(t("rc3_dialogue_record"), { lines: record.lines.length, issues: record.issues })}
          </span>
        </span>
        <ChevronDown
          aria-hidden
          className="size-4 shrink-0 text-ink-subtle transition-transform duration-300 ease-out-expo group-open:rotate-180 motion-reduce:transition-none"
        />
      </summary>
      <ol className="space-y-1 border-t border-line p-2">
        {record.lines.map((line) => (
          <li
            key={line.lineId}
            data-testid={`dialogue-line-${line.lineId}`}
            className="space-y-2 rounded-xl px-3 py-2.5 text-small text-ink-muted transition-colors duration-200 hover:bg-white/[0.03]"
          >
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="rounded-md bg-white/[0.04] px-1.5 py-0.5 font-mono text-[11px] text-ink-subtle">{line.shotId}</span>{" "}
              <span className="font-medium text-ink">{line.speaker ? names(line.speaker) : "?"}</span>
              {line.addressee && line.addressee !== "all" && line.addressee !== "self" && (
                <span className="text-ink-subtle"> → {names(line.addressee)}</span>
              )}{" "}
              <span
                className={cn(
                  "rounded-full px-2 py-0.5 text-[11px] font-semibold",
                  ROLE_STYLE[line.role] ?? "bg-white/[0.05] text-ink-muted"
                )}
                data-testid={`dialogue-role-${line.lineId}`}
              >
                {t(ROLE_KEYS[line.role] ?? "rc3_dialogue_role_offscreen")}
              </span>{" "}
              <span className="text-ink">“{line.text}”</span>
              {line.interrupts && (
                <span className="text-ink-subtle"> {interpolate(t("rc3_dialogue_interrupts"), { line: line.interrupts })}</span>
              )}
              {line.issues.map((code) => (
                <span
                  key={code}
                  className="rounded-full border border-status-draft/30 bg-status-draft/10 px-2 py-0.5 text-[11px] font-medium text-status-draft"
                  data-testid={`dialogue-issue-${line.lineId}`}
                >
                  {ISSUE_KEYS[code] ? t(ISSUE_KEYS[code]) : code}
                </span>
              ))}
            </div>
            {onDirect && line.role === "lipsync" && (
              <LineDirectionEditor lineId={line.lineId} value={direction?.[line.lineId]} onSave={onDirect} />
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}
