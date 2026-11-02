"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { HardSceneMark } from "./HardSceneBadge";
import { HARD_SCENE_BUCKETS, HARD_SCENE_BUCKET_LABEL_KEYS, type HardSceneBucket } from "./hardSceneLabels";

interface HardSceneSummaryProps {
  counts: Record<HardSceneBucket, number>;
  /** Clips with an assessment of any kind; when it is 0 the row says nothing has been checked yet. */
  checkedCount: number;
  filter: HardSceneBucket | null;
  onFilterChange: (filter: HardSceneBucket | null) => void;
}

/** Counts per badge state above the clip grid; a chip filters the grid to that state (#971). */
export function HardSceneSummary({ counts, checkedCount, filter, onFilterChange }: HardSceneSummaryProps) {
  const { t } = useLanguage();

  return (
    <div role="group" aria-label={t("hard_scene_summary_label")} className="mb-4 flex flex-wrap items-center gap-2 text-xs">
      {checkedCount === 0 ? (
        <span className="text-gray-400">{t("hard_scene_summary_empty")}</span>
      ) : (
        HARD_SCENE_BUCKETS.map((bucket) => (
          <button
            key={bucket}
            type="button"
            aria-pressed={filter === bucket}
            onClick={() => onFilterChange(filter === bucket ? null : bucket)}
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-400 ${
              filter === bucket ? "border-white bg-white/10 text-white" : "border-gray-700 text-gray-300 hover:bg-white/5"
            }`}
          >
            <HardSceneMark bucket={bucket} />
            {t(HARD_SCENE_BUCKET_LABEL_KEYS[bucket])} {counts[bucket]}
          </button>
        ))
      )}
      {filter && (
        <button type="button" onClick={() => onFilterChange(null)} className="text-gray-400 underline hover:text-white">
          {t("hard_scene_show_all")}
        </button>
      )}
      {filter && counts[filter] === 0 && <span className="text-gray-500">{t("hard_scene_filter_empty")}</span>}
    </div>
  );
}
