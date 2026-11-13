"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import type { Rc3DialogueRecord } from "../../services/firestore/types";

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
export function DialogueRecordPanel({
  record,
  names,
}: {
  record: Rc3DialogueRecord | null | undefined;
  names: (id: string) => string;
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
          </li>
        ))}
      </ol>
    </details>
  );
}
