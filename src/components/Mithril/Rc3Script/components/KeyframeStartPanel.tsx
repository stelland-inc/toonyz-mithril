"use client";

import { useState } from "react";
import { Loader2, Play, RefreshCw } from "lucide-react";
import { Panel } from "@/features/studio/Workspace";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { formatSpendLabel } from "@/lib/credits/format";
import type { Rc3FactGateTask } from "../../services/firestore/types";
import type {
  Rc3KeyframeReadiness,
  Rc3KeyframeStartOutcome,
  Rc3ShotReadiness,
  useRc3KeyframeStart,
} from "../hooks/useRc3KeyframeStart";
import { shotLabel } from "../utils/shotLabels";
import { FactGateTasks } from "./FactGateTasks";

/** The held shots' reasons as one task list: the same reason on several shots is one row naming them all. */
export function heldTasks(readiness: Rc3KeyframeReadiness): Rc3FactGateTask[] {
  const rows = new Map<string, Rc3FactGateTask>();
  for (const shot of readiness.shots) {
    if (shot.state !== "held") continue;
    for (const reason of shot.reasons) {
      const key = `${reason.step ?? ""}:${reason.code}:${reason.subject ?? ""}`;
      const row = rows.get(key);
      if (!row) {
        rows.set(key, {
          // A rule about the shot itself has no step of its own: it is settled on the storyboard.
          step: reason.step ?? (reason.code === "staging_stale" ? "step4" : "step5"),
          code: reason.code,
          level: "hold",
          subject: reason.subject ?? "",
          message: reason.message,
          ...(reason.name ? { name: reason.name } : {}),
          shots: [shot.shotId],
        });
      } else if (!row.shots.includes(shot.shotId)) {
        row.shots.push(shot.shotId);
      }
    }
  }
  return [...rows.values()];
}

const COUNT_KEYS: Array<[Rc3ShotReadiness["state"], TranslationKey]> = [
  ["ready", "rc3_keyframes_count_ready"],
  ["held", "rc3_keyframes_count_held"],
  ["drawing", "rc3_keyframes_count_drawing"],
  ["drawn", "rc3_keyframes_count_drawn"],
];

interface KeyframeStartPanelProps {
  api: ReturnType<typeof useRc3KeyframeStart>;
  onOpenShot?: (shotId: string) => void;
}

/**
 * A storyboard is text. This is where a person starts its keyframes: how many shots are ready, why the others are held
 * and where to settle it, and one button that says how many pictures it draws and about what they cost. Nothing is
 * drawn, and nothing is charged, before that button is pressed.
 */
export function KeyframeStartPanel({ api, onOpenShot }: KeyframeStartPanelProps) {
  const { t } = useLanguage();
  const { readiness, checking, checkFailed, starting } = api;
  const [outcome, setOutcome] = useState<Rc3KeyframeStartOutcome | null>(null);
  const money = (usd: number) => formatSpendLabel(usd, t("credit_unit"));

  if (!readiness && !checking && !checkFailed) return null;
  if (readiness && readiness.counts.ready + readiness.counts.held + readiness.counts.drawing === 0) return null;

  const ready = readiness?.counts.ready ?? 0;
  const tasks = readiness ? heldTasks(readiness) : [];
  const start = async () => {
    setOutcome(null);
    setOutcome(await api.start());
  };

  return (
    <Panel title={t("rc3_keyframes_title")} icon={Play}>
      <div className="space-y-4" data-testid="keyframe-start">
        <p className="text-sm text-ink-muted">{t("rc3_keyframes_intro")}</p>
        {readiness && (
          <ul className="flex flex-wrap gap-1.5 text-xs font-medium tabular-nums text-ink-muted">
            {COUNT_KEYS.filter(([state]) => readiness.counts[state] > 0).map(([state, key]) => (
              <li key={state} className="rounded-full border border-line bg-white/[0.04] px-2.5 py-1" data-testid={`keyframes-${state}`}>
                {interpolate(t(key), { n: String(readiness.counts[state]) })}
              </li>
            ))}
          </ul>
        )}
        {!readiness && checking && (
          <p role="status" className="flex items-center gap-2 text-sm text-ink-muted">
            <Loader2 className="size-4 animate-spin" aria-hidden />
            {t("rc3_keyframes_checking")}
          </p>
        )}
        {checkFailed && (
          <p role="alert" className="text-sm text-status-failed">
            {t("rc3_keyframes_check_failed")}
          </p>
        )}
        {outcome?.status === "changed" && (
          <p role="alert" className="text-sm font-medium text-status-pending" data-testid="keyframes-changed">
            {t("rc3_keyframes_changed")}
          </p>
        )}
        {outcome?.status === "refused" && (
          <p role="alert" className="text-sm text-status-failed">
            {outcome.error}
          </p>
        )}
        {outcome?.status === "started" && outcome.failed.length > 0 && (
          <p role="alert" className="text-sm text-status-failed">
            {interpolate(t("rc3_keyframes_not_started"), { shots: outcome.failed.map((id) => shotLabel(t, id)).join(", ") })}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          {readiness && ready > 0 && (
            <Button className="gap-2" onClick={start} disabled={starting || checking} data-testid="keyframes-start">
              {starting ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
              {interpolate(t(ready === 1 ? "rc3_keyframes_start_one" : "rc3_keyframes_start"), {
                n: String(ready),
                cost: money(readiness.estimateUsd),
              })}
            </Button>
          )}
          <Button variant="outline" className="gap-2" onClick={() => {
              setOutcome(null);
              void api.check();
            }} disabled={starting || checking} data-testid="keyframes-check">
            <RefreshCw className="h-4 w-4" />
            {t("rc3_keyframes_check_again")}
          </Button>
        </div>
        {readiness && ready > 0 && readiness.autoRedrawsUsd > 0 && (
          <p className="text-xs text-ink-muted" data-testid="keyframes-redraws">
            {interpolate(t("rc3_keyframes_redraws"), { cost: money(readiness.autoRedrawsUsd) })}
          </p>
        )}
        {readiness && ready === 0 && readiness.counts.held > 0 && (
          <p className="text-sm text-ink-muted">{t("rc3_keyframes_none_ready")}</p>
        )}
        <FactGateTasks gate={{ status: "hold", tasks }} onOpenShot={onOpenShot} />
      </div>
    </Panel>
  );
}
