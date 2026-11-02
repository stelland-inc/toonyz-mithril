"use client";

import { useMemo } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { interpolate } from "@/lib/i18n";
import { buildPartSeams, seamHasProblem, type PartSeam, type SeamPart } from "../utils/partSeams";

interface Props {
  parts: Record<number, SeamPart | undefined>;
  /** The part on screen (0-based). Only its two seams, before and after it, are shown. */
  partIndex: number;
}

const pct = (ratio: number) => Math.round(ratio * 100);

function seamLines(seam: PartSeam, t: (key: TranslationKey) => string): string[] {
  const lines: string[] = [];
  if (seam.skippedTail > 0) {
    lines.push(interpolate(t("story_adaptation_seam_tail"), { part: seam.from + 1, percent: pct(seam.skippedTail) }));
  }
  if (seam.skippedHead > 0) {
    lines.push(interpolate(t("story_adaptation_seam_head"), { part: seam.to + 1, percent: pct(seam.skippedHead) }));
  }
  if (seam.overlap > 0) {
    lines.push(interpolate(t("story_adaptation_seam_overlap"), { count: seam.overlap }));
  }
  return lines;
}

/** Seams between consecutive parts (#952, client rule [2].3): one row per seam with a skipped ending or
 *  opening, or a scene quoting the neighbouring part. Warn-only. Only the seams touching the part on
 *  screen are listed, so another part's problem never reads as this one's. Renders nothing when those
 *  seams are clean, so a project with one part, or no problems, shows no extra UI. */
export function PartSeamSummary({ parts, partIndex }: Props) {
  const { t } = useLanguage();
  const problems = useMemo(
    () =>
      buildPartSeams(parts).filter(
        (seam) => (seam.from === partIndex || seam.to === partIndex) && seamHasProblem(seam)
      ),
    [parts, partIndex]
  );
  if (problems.length === 0) return null;
  return (
    <div role="alert" className="flex flex-col gap-1 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:bg-amber-950 dark:text-amber-300">
      <p className="font-medium">{t("story_adaptation_seam_title")}</p>
      <ul className="flex flex-col gap-1">
        {problems.map((seam) => (
          <li key={seam.from}>
            <span className="font-medium">
              {interpolate(t("story_adaptation_seam_label"), { from: seam.from + 1, to: seam.to + 1 })}
            </span>
            {" — "}
            {seamLines(seam, t).join("; ")}
          </li>
        ))}
      </ul>
    </div>
  );
}
