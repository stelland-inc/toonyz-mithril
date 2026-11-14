"use client";

import { useState } from "react";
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
  lipsync: "bg-green-100 text-green-800 dark:bg-green-900/40 dark:text-green-300",
  narration: "bg-purple-100 text-purple-800 dark:bg-purple-900/40 dark:text-purple-300",
  unvoiced: "bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-300",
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
  const field = "rounded border border-gray-300 bg-white px-1 py-0.5 text-xs dark:border-gray-600 dark:bg-gray-900";
  return (
    <span className="ml-2 inline-flex flex-wrap items-center gap-1" data-testid={`line-direction-${lineId}`}>
      <input
        className={`${field} w-32`}
        placeholder={t("rc3_line_direction_tag")}
        value={draft.tag ?? ""}
        onChange={(e) => setDraft({ ...draft, tag: e.target.value })}
        aria-label={t("rc3_line_direction_tag")}
      />
      <select
        className={field}
        value={draft.loudness ?? ""}
        onChange={(e) => setDraft({ ...draft, loudness: e.target.value as Rc3LineDirection["loudness"] })}
        aria-label={t("rc3_line_direction_loudness")}
      >
        {LOUDNESS.map((v) => (
          <option key={v} value={v}>
            {v ? t(`rc3_line_loudness_${v}` as TranslationKey) : t("rc3_line_direction_auto")}
          </option>
        ))}
      </select>
      <select
        className={field}
        value={draft.pace ?? ""}
        onChange={(e) => setDraft({ ...draft, pace: e.target.value as Rc3LineDirection["pace"] })}
        aria-label={t("rc3_line_direction_pace")}
      >
        {PACE.map((v) => (
          <option key={v} value={v}>
            {v ? t(`rc3_line_pace_${v}` as TranslationKey) : t("rc3_line_direction_auto")}
          </option>
        ))}
      </select>
      <button
        type="button"
        className="rounded bg-indigo-600 px-2 py-0.5 text-xs font-bold text-white disabled:opacity-50"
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
        {t("rc3_line_direction_save")}
      </button>
    </span>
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
    <details className="text-xs" data-testid="dialogue-record">
      <summary className="cursor-pointer font-bold text-gray-700 dark:text-gray-300">
        {interpolate(t("rc3_dialogue_record"), { lines: record.lines.length, issues: record.issues })}
      </summary>
      <ol className="mt-1 space-y-0.5">
        {record.lines.map((line) => (
          <li key={line.lineId} data-testid={`dialogue-line-${line.lineId}`} className="text-gray-700 dark:text-gray-300">
            <span className="font-mono text-gray-500">{line.shotId}</span>{" "}
            <span className="font-medium">{line.speaker ? names(line.speaker) : "?"}</span>
            {line.addressee && line.addressee !== "all" && line.addressee !== "self" && (
              <span className="text-gray-500"> → {names(line.addressee)}</span>
            )}{" "}
            <span
              className={`rounded px-1 ${ROLE_STYLE[line.role] ?? "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300"}`}
              data-testid={`dialogue-role-${line.lineId}`}
            >
              {t(ROLE_KEYS[line.role] ?? "rc3_dialogue_role_offscreen")}
            </span>{" "}
            <span className="text-gray-600 dark:text-gray-400">“{line.text}”</span>
            {line.interrupts && (
              <span className="text-gray-500"> {interpolate(t("rc3_dialogue_interrupts"), { line: line.interrupts })}</span>
            )}
            {line.issues.map((code) => (
              <span key={code} className="ml-1 text-amber-700 dark:text-amber-300" data-testid={`dialogue-issue-${line.lineId}`}>
                {ISSUE_KEYS[code] ? t(ISSUE_KEYS[code]) : code}
              </span>
            ))}
            {onDirect && line.role === "lipsync" && (
              <LineDirectionEditor lineId={line.lineId} value={direction?.[line.lineId]} onSave={onDirect} />
            )}
          </li>
        ))}
      </ol>
    </details>
  );
}
