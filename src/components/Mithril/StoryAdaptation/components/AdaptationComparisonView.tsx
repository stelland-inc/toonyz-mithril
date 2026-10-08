"use client";

import { useCallback, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { X, Loader2, AlertTriangle, ArrowDown, ArrowUp, Minus } from "lucide-react";
import { AdaptedStoryTable } from "./AdaptedStoryTable";
import { RagProvenancePanel } from "./RagProvenancePanel";
import { Button } from "@/components/shadcnUI/Button";
import { computeSummaryDiff } from "../utils/adaptationSummaryDiff";
import type { SummaryMetrics } from "../utils/adaptationSummaryDiff";
import type { AdaptedScene } from "../../services/firestore/types";
import type {
  StoryAdaptationJobUpdate,
  StoryAdaptationJobStatus,
} from "../hooks/useStoryAdaptationOrchestrator";

type AdaptationResult = NonNullable<StoryAdaptationJobUpdate["result"]>;

interface AdaptationComparisonViewProps {
  withResult?: AdaptationResult | null;
  skipResult?: AdaptationResult | null;
  withStatus: StoryAdaptationJobStatus | "pending";
  skipStatus: StoryAdaptationJobStatus | "pending";
  withError?: string;
  skipError?: string;
  onClose: () => void;
}

function formatDuration(seconds: number): string {
  if (seconds <= 0) return "~0s";
  if (seconds < 60) return `~${seconds}s`;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return s > 0 ? `~${m}m ${s}s` : `~${m}m`;
}

function DeltaBadge({ delta }: { delta: number }) {
  if (delta === 0) {
    return (
      <span className="inline-flex items-center gap-0.5 rounded-full bg-gray-100 px-1.5 py-0.5 text-[10px] font-medium text-gray-500 dark:bg-gray-800 dark:text-gray-400">
        <Minus className="h-2.5 w-2.5" />0
      </span>
    );
  }
  const positive = delta > 0;
  return (
    <span
      className={`inline-flex items-center gap-0.5 rounded-full px-1.5 py-0.5 text-[10px] font-medium ${
        positive
          ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300"
          : "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300"
      }`}
    >
      {positive ? <ArrowUp className="h-2.5 w-2.5" /> : <ArrowDown className="h-2.5 w-2.5" />}
      {positive ? `+${delta}` : delta}
    </span>
  );
}

function DistChips({ dist }: { dist: Record<string, number> }) {
  const entries = Object.entries(dist);
  if (entries.length === 0) {
    return <span className="text-[11px] text-gray-400 dark:text-gray-600">—</span>;
  }
  return (
    <div className="flex flex-wrap gap-1">
      {entries.map(([label, count]) => (
        <span
          key={label}
          className="rounded-full bg-[#619CD1]/15 px-1.5 py-0.5 text-[10px] font-medium text-[#619CD1]"
        >
          {label}:{count}
        </span>
      ))}
    </div>
  );
}

function MetricsColumn({
  title,
  metrics,
}: {
  title: string;
  metrics: SummaryMetrics;
}) {
  const { t } = useLanguage();
  return (
    <div className="space-y-2 rounded-lg border border-gray-200 bg-white p-3 dark:border-gray-800 dark:bg-gray-900/40">
      <div className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400">
        {title}
      </div>
      <div className="space-y-1 text-sm text-gray-700 dark:text-gray-300">
        <div>{t("story_adaptation_cmp_scenes")}: <strong>{metrics.sceneCount}</strong></div>
        <div>{t("story_adaptation_cmp_clips")}: <strong>{metrics.totalClips}</strong></div>
        <div>
          {t("story_adaptation_cmp_est_duration")}:{" "}
          <strong>
            {metrics.estTotalDurationLabel || formatDuration(metrics.estDurationSeconds)}
          </strong>
        </div>
      </div>
      <div className="space-y-1 border-t border-dashed border-gray-200 pt-2 dark:border-gray-800">
        <div className="text-[11px] font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_cmp_hook_types")}</div>
        <DistChips dist={metrics.hookTypeDist} />
        <div className="text-[11px] font-semibold text-gray-500 dark:text-gray-500">{t("story_adaptation_cmp_archetypes")}</div>
        <DistChips dist={metrics.directionArchetypeDist} />
      </div>
    </div>
  );
}

function StatusBanner({
  status,
  error,
  side,
}: {
  status: StoryAdaptationJobStatus | "pending";
  error?: string;
  side: string;
}) {
  const { t } = useLanguage();
  if (status === "failed" || status === "cancelled") {
    return (
      <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-200">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <span>
          {side}{" "}
          {status === "cancelled"
            ? t("story_adaptation_cmp_cancelled")
            : t("story_adaptation_cmp_failed")}
          {error ? `: ${error}` : "."}
        </span>
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2 rounded-lg border border-sky-200 bg-sky-50 px-3 py-2 text-sm text-sky-800 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-200">
      <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
      <span>
        {t("story_adaptation_cmp_generating")}
        {side}...
      </span>
    </div>
  );
}

function ResultColumn({
  title,
  subtitle,
  result,
  status,
  error,
  side,
  idPrefix,
  showProvenance,
}: {
  title: string;
  subtitle: string;
  result?: AdaptationResult | null;
  status: StoryAdaptationJobStatus | "pending";
  error?: string;
  side: string;
  idPrefix?: string;
  showProvenance?: boolean;
}) {
  const [expandedScenes, setExpandedScenes] = useState<Set<number>>(new Set());

  const handleToggleScene = useCallback((index: number) => {
    setExpandedScenes((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  }, []);

  const handleSetAllScenes = useCallback((next: Set<number>) => {
    setExpandedScenes(next);
  }, []);

  const noop = useCallback(() => {}, []);

  const isErrored = status === "failed" || status === "cancelled";

  return (
    <div className="space-y-3">
      <div>
        <h4 className="text-sm font-semibold text-gray-900 dark:text-gray-100">{title}</h4>
        <p className="text-xs text-gray-500 dark:text-gray-400">{subtitle}</p>
      </div>

      {!result && <StatusBanner status={status} error={error} side={side} />}

      {result && (
        <>
          {isErrored && <StatusBanner status={status} error={error} side={side} />}
          {showProvenance && (
            <RagProvenancePanel
              references={result.ragReferences}
              skipped={result.ragSkipped}
              idPrefix={idPrefix}
            />
          )}
          <AdaptedStoryTable
            scenes={result.adaptedScenes as AdaptedScene[]}
            expandedScenes={expandedScenes}
            onToggleScene={handleToggleScene}
            onSetAllScenes={handleSetAllScenes}
            onUpdateClip={noop}
            references={result.ragReferences}
          />
        </>
      )}
    </div>
  );
}

export function AdaptationComparisonView({
  withResult,
  skipResult,
  withStatus,
  skipStatus,
  withError,
  skipError,
  onClose,
}: AdaptationComparisonViewProps) {
  const { t } = useLanguage();
  const bothResolved = Boolean(withResult) && Boolean(skipResult);
  const anyFailed =
    withStatus === "failed" ||
    withStatus === "cancelled" ||
    skipStatus === "failed" ||
    skipStatus === "cancelled";

  // left = without context, right = with context
  const diff = computeSummaryDiff(skipResult, withResult);

  return (
    <div className="space-y-5 rounded-lg border border-gray-200 bg-gray-50 p-4 dark:border-gray-800 dark:bg-gray-900/40">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold text-gray-800 dark:text-gray-200">
            {t("story_adaptation_compare")}
          </h3>
          <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
            {t("story_adaptation_cmp_desc")}
          </p>
        </div>
        <Button
          variant="outline"
          className="h-auto gap-1 rounded-md border-gray-300 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-100 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-200 dark:hover:bg-gray-800"
          onClick={onClose}
        >
          <X className="h-4 w-4" />
          {t("story_adaptation_cmp_close")}
        </Button>
      </div>

      {/* Summary diff header */}
      {bothResolved ? (
        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <MetricsColumn title={t("story_adaptation_cmp_without")} metrics={diff.left} />
            <MetricsColumn title={t("story_adaptation_cmp_with_saved")} metrics={diff.right} />
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-700 dark:border-gray-800 dark:bg-gray-900/40 dark:text-gray-300">
            <span className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400">
              {t("story_adaptation_cmp_delta")}
            </span>
            <span className="inline-flex items-center gap-1">{t("story_adaptation_cmp_scenes")} <DeltaBadge delta={diff.deltas.sceneCount} /></span>
            <span className="inline-flex items-center gap-1">{t("story_adaptation_cmp_clips")} <DeltaBadge delta={diff.deltas.totalClips} /></span>
            <span className="inline-flex items-center gap-1">{t("story_adaptation_cmp_est_seconds")} <DeltaBadge delta={diff.deltas.estDurationSeconds} /></span>
          </div>
        </div>
      ) : (
        <div className="flex items-center gap-2 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm text-gray-600 dark:border-gray-800 dark:bg-gray-900/40 dark:text-gray-400">
          {anyFailed ? (
            <>
              <AlertTriangle className="h-4 w-4 shrink-0 text-amber-500" />
              <span>{t("story_adaptation_cmp_incomplete")}</span>
            </>
          ) : (
            <>
              <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
              <span>{t("story_adaptation_cmp_waiting")}</span>
            </>
          )}
        </div>
      )}

      {/* Two columns */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <ResultColumn
          title={t("story_adaptation_cmp_without_preview")}
          subtitle={t("story_adaptation_cmp_without_subtitle")}
          result={skipResult}
          status={skipStatus}
          error={skipError}
          side={t("story_adaptation_cmp_side_without")}
        />
        <ResultColumn
          title={t("story_adaptation_cmp_with_saved")}
          subtitle={t("story_adaptation_cmp_with_subtitle")}
          result={withResult}
          status={withStatus}
          error={withError}
          side={t("story_adaptation_cmp_side_with")}
          idPrefix="cmp-"
          showProvenance
        />
      </div>
    </div>
  );
}
