"use client";

import { forwardRef } from "react";
import { Button } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { StoryQuestion } from "../utils/storyQuestions";
import { short } from "../utils/storySource";

/**
 * The questions a story raises before its script is written (19 Dec 2026): narration, and a length it does not fit in.
 * They stand above "Write script"'s paid work: the button waits for the answers, and an answer alone costs nothing.
 */
export const StoryQuestions = forwardRef<
  HTMLDivElement,
  { questions: StoryQuestion[]; onAnswer: (question: StoryQuestion, accept: boolean) => void; asked: boolean }
>(function StoryQuestions({ questions, onAnswer, asked }, ref) {
  const { t } = useLanguage();
  if (questions.length === 0) return null;
  return (
    <div
      ref={ref}
      role="group"
      aria-label={t("rc3_ask_title")}
      className="scroll-mt-28 space-y-4 rounded-2xl border border-brand-strong/40 bg-brand/[0.07] px-4 py-4"
      data-testid="story-questions"
    >
      <div className="space-y-0.5">
        <p className="text-small font-semibold text-ink">{t("rc3_ask_title")}</p>
        {asked && (
          <p role="alert" className="text-small text-status-draft" data-testid="story-questions-waiting">
            {t("rc3_ask_answer_first")}
          </p>
        )}
      </div>
      {questions.map((q) => {
        const narration = q.kind === "narration";
        return (
          <section key={q.kind} className="space-y-2.5" data-testid={`story-question-${q.kind}`}>
            <div className="max-w-[70ch] space-y-1 text-small leading-relaxed">
              <p className="font-medium text-ink">
                {narration
                  ? t("rc3_ask_narration")
                  : interpolate(
                      t(q.basis.from === "speech" ? "rc3_ask_length_speech" : "rc3_ask_length_script"),
                      q.basis.from === "speech"
                        ? { sec: q.basis.sec, target: q.targetSec }
                        : { low: q.basis.lowSec, high: q.basis.highSec, target: q.targetSec }
                    )}
              </p>
              {narration && q.example && <p className="text-ink-muted">{`“${short(q.example)}”`}</p>}
              <p className="text-ink-muted">{t(narration ? "rc3_ask_narration_lost" : "rc3_ask_length_lost")}</p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button size="sm" onClick={() => onAnswer(q, true)} data-testid={`story-question-${q.kind}-yes`}>
                {narration ? t("rc3_ask_narration_yes") : interpolate(t("rc3_ask_length_yes"), { sec: q.advisedSec })}
              </Button>
              <Button variant="secondary" size="sm" onClick={() => onAnswer(q, false)} data-testid={`story-question-${q.kind}-no`}>
                {narration ? t("rc3_ask_narration_no") : interpolate(t("rc3_ask_length_no"), { sec: q.targetSec })}
              </Button>
            </div>
          </section>
        );
      })}
    </div>
  );
});
