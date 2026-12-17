"use client";

import { Check, ChevronDown } from "lucide-react";
import { useState } from "react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";

export interface Step3GuidePart {
  id: string;
  label: string;
  /** Done of total, when the part can be counted; `done` alone for a yes/no part. */
  done: number;
  total: number;
  /** Optional parts (voices) are never shown as a blocker. */
  optional?: boolean;
  /** A part that is set or not (Art style), shown without a count. */
  yesNo?: boolean;
  onOpen: () => void;
}

export interface Step3GuideMissing {
  id: string;
  name: string;
  kindLabel: string;
  onOpen: () => void;
}

/**
 * Step 3 guided order (handoff P1-3): Art style → Voices → Characters → Places → Props → Review all, each with its
 * real count. A part opens its section; Review all lists what still has no picture, each a click away.
 */
export function Step3Guide({ parts, missing }: { parts: Step3GuidePart[]; missing: Step3GuideMissing[] }) {
  const { t } = useLanguage();
  const [reviewOpen, setReviewOpen] = useState(false);

  return (
    <section
      aria-label={t("rc3_step3_guide_title")}
      className="rounded-3xl border border-line bg-surface-raised/30 p-3 shadow-card"
      data-testid="step3-guide"
    >
      <ol className="flex flex-wrap items-stretch gap-2">
        {parts.map((part, index) => {
          const complete = part.total > 0 && part.done >= part.total;
          return (
            <li key={part.id} className="min-w-[8.5rem] flex-1">
              <button
                type="button"
                onClick={part.onOpen}
                data-testid={`step3-guide-${part.id}`}
                className="group flex h-full w-full items-center gap-3 rounded-2xl border border-transparent px-3 py-2.5 text-left outline-none transition-colors hover:border-line hover:bg-white/[0.04] focus-visible:ring-2 focus-visible:ring-brand-strong/60 motion-reduce:transition-none"
              >
                <span
                  aria-hidden
                  className={cn(
                    "flex size-7 shrink-0 items-center justify-center rounded-full border text-[12px] font-semibold tabular-nums",
                    complete
                      ? "border-status-completed/40 bg-status-completed/15 text-status-completed"
                      : "border-line-strong bg-white/[0.04] text-ink-muted group-hover:text-ink"
                  )}
                >
                  {complete ? <Check className="size-3.5" /> : index + 1}
                </span>
                <span className="min-w-0">
                  <span className="block truncate text-small font-medium text-ink">{part.label}</span>
                  <span className="block text-[12px] leading-snug text-ink-subtle [overflow-wrap:anywhere]">
                    {part.total === 0
                      ? t("rc3_step3_guide_none")
                      : part.yesNo
                        ? t(complete ? "rc3_step3_guide_set" : "rc3_step3_guide_not_set")
                        : interpolate(t(part.optional ? "rc3_step3_guide_voices" : "rc3_step3_guide_drawn"), {
                            done: part.done,
                            total: part.total,
                          })}
                  </span>
                </span>
              </button>
            </li>
          );
        })}
        <li className="min-w-[8.5rem] flex-1">
          <button
            type="button"
            aria-expanded={reviewOpen}
            onClick={() => setReviewOpen((open) => !open)}
            data-testid="step3-guide-review"
            className="group flex h-full w-full items-center gap-3 rounded-2xl border border-transparent px-3 py-2.5 text-left outline-none transition-colors hover:border-line hover:bg-white/[0.04] focus-visible:ring-2 focus-visible:ring-brand-strong/60 motion-reduce:transition-none"
          >
            <span
              aria-hidden
              className={cn(
                "flex size-7 shrink-0 items-center justify-center rounded-full border text-[12px] font-semibold",
                missing.length === 0
                  ? "border-status-completed/40 bg-status-completed/15 text-status-completed"
                  : "border-status-draft/40 bg-status-draft/10 text-status-draft"
              )}
            >
              {missing.length === 0 ? <Check className="size-3.5" /> : parts.length + 1}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-small font-medium text-ink">{t("rc3_step3_guide_review")}</span>
              <span className="block text-[12px] leading-snug text-ink-subtle [overflow-wrap:anywhere]">
                {missing.length === 0
                  ? t("rc3_step3_guide_review_done")
                  : interpolate(t("rc3_step3_guide_review_left"), { n: missing.length })}
              </span>
            </span>
            <ChevronDown
              aria-hidden
              className={cn("size-4 shrink-0 text-ink-subtle transition-transform motion-reduce:transition-none", reviewOpen && "rotate-180")}
            />
          </button>
        </li>
      </ol>
      {reviewOpen && (
        <div className="mt-2 border-t border-white/[0.06] px-2 pt-3" data-testid="step3-guide-review-list">
          {missing.length === 0 ? (
            <p className="text-sm text-status-completed">{t("rc3_step3_guide_review_done")}</p>
          ) : (
            <>
              <p className="mb-2 text-xs text-ink-subtle">{t("rc3_step3_guide_review_hint")}</p>
              <ul className="flex flex-wrap gap-1.5">
                {missing.map((item) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      onClick={item.onOpen}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-white/[0.03] px-2.5 py-1 text-xs text-ink-muted outline-none transition-colors hover:border-brand/50 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60"
                    >
                      <span className="text-ink-subtle">{item.kindLabel}</span>
                      <span className="font-medium text-ink">{item.name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
    </section>
  );
}
