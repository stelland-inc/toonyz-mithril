import { useLanguage } from "../../../../contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { isImageToVideoType, isTrailerProjectType, type ProjectType } from "../../config/projectTypes";
import type { AdaptationCoverage, AdaptationCoverageGap, AdaptedScene } from "../../services/firestore/types";

/** A gap this close to either end of the source is described as the start/end rather than a range. */
const EDGE_RATIO = 0.02;
/** Preview of the first source line in a gap, so it fits one row. */
const PREVIEW_MAX_CHARS = 60;

interface Props {
  coverage: AdaptationCoverage | null | undefined;
  /** Trailer types pick highlights on purpose, so a partial report is informational there.
   *  Image-to-video sources (manga/webtoon) are never checked: `sourceExcerpt` is a prose
   *  description of the cuts there, not a quote, so the report would only ever say
   *  "unverified" (#906 out of scope). */
  projectType: ProjectType | undefined;
  /** `onDark` is the Quickstart chat surface; the default matches the expert stage. */
  surface?: "default" | "onDark";
  /** Current scenes and the frozen AI draft. When given and they no longer cover the same
   *  source passages, the report (computed on the draft) is labelled as the draft's. */
  adaptedScenes?: AdaptedScene[];
  originalScenes?: AdaptedScene[];
}

const pct = (ratio: number) => Math.round(ratio * 100);

function excerptSet(scenes: AdaptedScene[]): string[] {
  return scenes.map((scene) => (scene?.sourceExcerpt ?? "").trim()).sort();
}

/** True when the director's scenes no longer cover the same source passages as the AI
 *  draft the report was computed on: a scene added, deleted, or its excerpt changed.
 *  Reordering and clip edits don't move coverage, so they don't count. Without a frozen
 *  draft (JSON import, pre-#734 doc) there is nothing to compare, so it reports false. */
export function coverageMayBeStale(
  adaptedScenes: AdaptedScene[] | undefined,
  originalScenes: AdaptedScene[] | undefined
): boolean {
  if (!Array.isArray(adaptedScenes) || !Array.isArray(originalScenes)) return false;
  const current = excerptSet(adaptedScenes);
  const draft = excerptSet(originalScenes);
  return current.length !== draft.length || current.some((excerpt, i) => excerpt !== draft[i]);
}

function useGapLabel() {
  const { t } = useLanguage();
  return (gap: AdaptationCoverageGap) => {
    if (gap.startRatio <= EDGE_RATIO) {
      return interpolate(t("story_adaptation_coverage_gap_head"), { percent: pct(gap.endRatio) });
    }
    if (gap.endRatio >= 1 - EDGE_RATIO) {
      return interpolate(t("story_adaptation_coverage_gap_tail"), { percent: pct(1 - gap.startRatio) });
    }
    return interpolate(t("story_adaptation_coverage_gap_middle"), {
      start: pct(gap.startRatio),
      end: pct(gap.endRatio),
    });
  };
}

const STYLES = {
  default: {
    warning: "bg-amber-50 text-amber-800 dark:bg-amber-950 dark:text-amber-300",
    info: "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300",
  },
  onDark: {
    warning: "bg-amber-400/10 text-amber-200",
    info: "bg-white/5 text-white/60",
  },
} as const;

/** Source-coverage banner for Story Adaptation (#911, epic #906).
 *
 *  `full` and a missing report (documents generated before #909, or a failed check) render
 *  nothing: no report is not evidence of a drop. `unverified` is muted info and never a
 *  warning, so an excerpt the check could not locate cannot raise a false alarm. */
export function AdaptationCoverageNotice({
  coverage,
  projectType,
  surface = "default",
  adaptedScenes,
  originalScenes,
}: Props) {
  const { t } = useLanguage();
  const gapLabel = useGapLabel();
  const styles = STYLES[surface];

  if (!coverage || (projectType && isImageToVideoType(projectType))) return null;

  const draftNote = coverageMayBeStale(adaptedScenes, originalScenes) ? (
    <p className="text-xs opacity-70">{t("story_adaptation_coverage_draft_note")}</p>
  ) : null;

  if (coverage.status === "unverified") {
    return (
      <div role="note" className={`flex flex-col gap-1 rounded-lg px-3 py-2 text-sm ${styles.info}`}>
        <p>{t("story_adaptation_coverage_unverified")}</p>
        {draftNote}
      </div>
    );
  }

  if (coverage.status !== "partial") return null;

  const isTrailer = isTrailerProjectType(projectType);
  return (
    <div
      role={isTrailer ? "note" : "alert"}
      className={`flex flex-col gap-1.5 rounded-lg px-3 py-2 text-sm ${isTrailer ? styles.info : styles.warning}`}
    >
      <p className="font-medium">
        {isTrailer ? t("story_adaptation_coverage_partial_trailer") : t("story_adaptation_coverage_partial_title")}
      </p>
      <ul className="flex flex-col gap-1">
        {coverage.gaps.map((gap) => (
          <li key={`${gap.startChar}-${gap.endChar}`}>
            <span>{gapLabel(gap)}</span>
            {gap.preview && (
              <span className="opacity-70">
                {" — “"}
                {gap.preview.trim().slice(0, PREVIEW_MAX_CHARS)}
                {gap.preview.trim().length > PREVIEW_MAX_CHARS ? "…" : ""}
                {"”"}
              </span>
            )}
          </li>
        ))}
      </ul>
      {!isTrailer && <p className="text-xs opacity-70">{t("story_adaptation_coverage_internal_note")}</p>}
      {draftNote}
    </div>
  );
}
