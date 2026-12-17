"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3StoryGrade, Rc3StoryVerdict } from "../../services/firestore/types";

const LABEL: Record<NonNullable<Rc3StoryVerdict["storySeverity"]>, TranslationKey> = {
  critical: "rc3_story_label_critical",
  unchecked: "rc3_story_label_unchecked",
  unverified: "rc3_story_label_unverified",
  major: "rc3_story_label_major",
  minor: "rc3_story_label_minor",
  acceptable: "rc3_story_label_acceptable",
};

const TONE: Record<NonNullable<Rc3StoryVerdict["storySeverity"]>, string> = {
  critical: "border-status-failed/40 bg-status-failed/10 text-status-failed",
  unchecked: "border-status-failed/40 bg-status-failed/10 text-status-failed",
  unverified: "border-status-failed/40 bg-status-failed/10 text-status-failed",
  major: "border-status-draft/40 bg-status-draft/10 text-status-draft",
  minor: "border-line text-ink-muted",
  acceptable: "border-line text-ink-muted",
};

const IMPACT: Record<NonNullable<Rc3StoryGrade["impact"]>, TranslationKey> = {
  critical: "rc3_story_impact_critical",
  major: "rc3_story_impact_major",
  minor: "rc3_story_impact_minor",
  acceptable: "rc3_story_impact_acceptable",
};

const SOURCE: Record<NonNullable<Rc3StoryGrade["likelySource"]>, TranslationKey> = {
  direction: "rc3_story_source_direction",
  storyboard: "rc3_story_source_storyboard",
  reference_delivery: "rc3_story_source_reference_delivery",
  prompt: "rc3_story_source_prompt",
  image: "rc3_story_source_image",
};

/**
 * 12-18: the frame's story verdict ("Story: critical / major / OK"), shown apart from its picture notes, so a
 * beautiful but wrong picture never reads as fine. Nothing when the check recorded no story verdict (switch off).
 */
export function StoryVerdictLabel({ verdict, testId }: { verdict: Rc3StoryVerdict | null | undefined; testId: string }) {
  const { t } = useLanguage();
  const severity = verdict?.storySeverity;
  if (!severity || !(severity in LABEL)) return null;
  const notes = verdict?.pictureNotes?.length ?? 0;
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs" data-testid={testId} data-story={severity}>
      <span
        className={`rounded border px-1.5 py-0.5 font-bold ${TONE[severity]}`}
        title={verdict?.storyReview ? t("rc3_story_label_hint_review") : undefined}
        data-testid={`${testId}-story`}
      >
        {t(LABEL[severity])}
      </span>
      {notes > 0 && (
        <span className="rounded border border-line px-1.5 py-0.5 text-ink-muted" data-testid={`${testId}-picture`}>
          {interpolate(t("rc3_picture_notes"), { n: String(notes) })}
        </span>
      )}
    </div>
  );
}

/** 12-18: one finding's weight and likely cause ("critical · Likely cause: the Direction"), or nothing. */
export function StoryGradeNote({ grade }: { grade: Rc3StoryGrade }) {
  const { t } = useLanguage();
  if (grade.unverified) return <span data-impact="unverified"> ({t("rc3_story_unverified_item")})</span>;
  if (!grade.impact || !(grade.impact in IMPACT)) return null;
  const source = grade.likelySource && grade.likelySource in SOURCE ? SOURCE[grade.likelySource] : null;
  return (
    <span data-impact={grade.impact} data-source={grade.likelySource}>
      {" "}
      ({t(IMPACT[grade.impact])}
      {source ? <> · {interpolate(t("rc3_story_cause"), { source: t(source) })}</> : null})
    </span>
  );
}
