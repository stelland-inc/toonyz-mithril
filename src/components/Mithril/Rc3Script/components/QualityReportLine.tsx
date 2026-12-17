"use client";

import { useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { Rc3Frame } from "../../services/firestore/types";
import type { TranslationKey } from "@/lib/i18n";
import {
  keyframeQuality,
  type Rc3QualityCategory,
  type Rc3QualityReason,
  type Rc3QualityStatus,
} from "../utils/keyframeQuality";

const STATUS_KEY: Record<Rc3QualityStatus, TranslationKey> = {
  pass: "rc3_quality_status_pass",
  warning: "rc3_quality_status_warning",
  fail: "rc3_quality_status_fail",
  needs_review: "rc3_quality_status_needs_review",
};

const CATEGORY_KEY: Record<Rc3QualityCategory, TranslationKey> = {
  character: "rc3_quality_cat_character",
  location: "rc3_quality_cat_location",
  spatial: "rc3_quality_cat_spatial",
  continuity: "rc3_quality_cat_continuity",
  prop: "rc3_quality_cat_prop",
  camera: "rc3_quality_cat_camera",
  storytelling: "rc3_quality_cat_storytelling",
  visual: "rc3_quality_cat_visual",
};

const STATUS_CLASS: Record<Rc3QualityStatus, string> = {
  pass: "text-status-completed",
  warning: "text-status-draft",
  fail: "text-status-failed",
  needs_review: "text-ink-muted",
};

/**
 * Story-world audit 2026-12-17: the picture's quality by part (people, place, layout, continuity with the scene,
 * props, camera, acting, picture quality), apart from whether it was drawn. The two checks under it keep their own
 * lines; this says in one place what is wrong, what only a person can judge, and what nothing checked.
 */
export function QualityReportLine({
  frame,
  scene,
  nameOf,
  testId,
}: {
  frame: Rc3Frame | undefined;
  scene: { shotId: string; frame: Rc3Frame | undefined }[];
  nameOf: (id: string) => string;
  testId: string;
}) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const report = keyframeQuality(frame, scene, nameOf);
  if (report.overall === null) return null;
  const reasonText = (reason: Rc3QualityReason): string => {
    switch (reason.kind) {
      case "not_checked":
        return t("rc3_quality_not_checked");
      case "not_run":
        return interpolate(t("rc3_quality_not_run"), { error: reason.text });
      case "unsure":
        return interpolate(t("rc3_quality_unsure"), { text: reason.text });
      case "scene_change":
        return interpolate(t("rc3_quality_scene_change"), { shot: reason.shotId ?? "", text: reason.text });
      case "moved":
        return interpolate(t("rc3_quality_moved"), { shot: reason.shotId ?? "", text: reason.text });
      case "accepted":
        return interpolate(t("rc3_quality_accepted"), { text: reason.text });
      default:
        return reason.text;
    }
  };
  const problems = report.parts.filter((part) => part.status === "fail" || part.status === "warning");
  return (
    <div className="space-y-1 rounded border border-line px-3 py-2 text-xs" data-testid={testId} data-overall={report.overall}>
      <button
        type="button"
        className="flex w-full items-center justify-between gap-2 text-left"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        data-testid={`${testId}-toggle`}
      >
        <span className="font-bold">
          {t("rc3_quality_title")}:{" "}
          <span className={STATUS_CLASS[report.overall]}>{t(STATUS_KEY[report.overall])}</span>
        </span>
        <span className="text-ink-muted">{t(open ? "rc3_quality_hide" : "rc3_quality_show")}</span>
      </button>
      {!open && problems.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-4">
          {problems.map((part) => (
            <li key={part.category} className={STATUS_CLASS[part.status]} data-category={part.category}>
              {t(CATEGORY_KEY[part.category])}: {t(STATUS_KEY[part.status])}
            </li>
          ))}
        </ul>
      )}
      {open && (
        <ul className="space-y-1">
          {report.parts.map((part) => (
            <li key={part.category} data-category={part.category} data-status={part.status}>
              <span className="font-bold">{t(CATEGORY_KEY[part.category])}</span>:{" "}
              <span className={STATUS_CLASS[part.status]}>{t(STATUS_KEY[part.status])}</span>
              {part.reasons.length > 0 && (
                <ul className="list-disc pl-4 text-ink-muted">
                  {part.reasons.map((reason, i) => (
                    <li key={i}>{reasonText(reason)}</li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
