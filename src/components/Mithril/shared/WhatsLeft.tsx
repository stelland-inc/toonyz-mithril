"use client";

import { ArrowRight, CheckCircle2, CircleDashed, ListChecks } from "lucide-react";
import { useState } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/shadcnUI/Popover";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { requestFix } from "@/lib/nav/fixTarget";
import {
  RC3_STEP_STATE_KEYS,
  rc3WhatsLeft,
  type Rc3StepKey,
  type Rc3StepOverview,
  type Rc3StepState,
} from "../storySetup/stepStatus";

const TONE: Record<Rc3StepState, string> = {
  complete: "text-status-completed",
  ready: "text-status-completed",
  in_progress: "text-status-generating",
  needs_attention: "text-status-failed",
  out_of_date: "text-status-draft",
  not_started: "text-ink-subtle",
};

/**
 * "What's left" (handoff P1-2): the step on screen and the steps before it, each with its real state and
 * reason, and a button that opens any earlier step still unfinished. Read from the same overview as the rail.
 */
export function WhatsLeft({
  overview,
  current,
  stepLabel,
}: {
  overview: Rc3StepOverview | null | undefined;
  current: Rc3StepKey | null;
  stepLabel: (stage: number) => string;
}) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  if (!overview || !current) return null;
  const items = rc3WhatsLeft(overview, current);
  if (items.length === 0) return null;
  const left = items.filter((item) => !item.done).length;
  const label = left === 0 ? t("whats_left_all_done") : interpolate(t("whats_left_count"), { n: left });

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid="whats-left-button"
          aria-label={`${t("whats_left_title")}: ${label}`}
          className="flex h-9 items-center gap-1.5 rounded-xl border border-line bg-white/[0.04] px-3 text-xs font-medium text-ink-muted outline-none transition-colors hover:border-line-strong hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
        >
          <ListChecks className={cn("size-4", left === 0 ? "text-status-completed" : "text-brand-strong")} aria-hidden />
          <span className="whitespace-nowrap">{label}</span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-96 max-w-[calc(100vw-1.5rem)] rounded-2xl border-line-strong bg-surface-overlay/95 p-0 font-ui text-ink backdrop-blur-md">
        <div className="border-b border-white/[0.06] px-4 py-3">
          <p className="text-sm font-semibold">{t("whats_left_title")}</p>
          <p className="mt-0.5 text-xs text-ink-subtle">{t("whats_left_hint")}</p>
        </div>
        <ol className="p-2" data-testid="whats-left-list">
          {items.map((item) => {
            const reason = item.params ? interpolate(t(item.reason), item.params) : t(item.reason);
            return (
              <li
                key={item.step}
                data-step={item.step}
                data-done={item.done ? "true" : "false"}
                className={cn(
                  "flex items-start gap-3 rounded-xl px-3 py-2.5",
                  item.current && "bg-brand/[0.08] ring-1 ring-inset ring-brand/30"
                )}
              >
                <span className={cn("mt-0.5 shrink-0 [&>svg]:size-4", TONE[item.state])} aria-hidden>
                  {item.done ? <CheckCircle2 /> : <CircleDashed />}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-baseline gap-x-2">
                    <span className={cn("text-sm font-medium", item.done && "text-ink-muted")}>{stepLabel(item.stage)}</span>
                    <span className={cn("text-[11px] font-medium", TONE[item.state])}>{t(RC3_STEP_STATE_KEYS[item.state])}</span>
                  </span>
                  <span className="mt-0.5 block text-xs leading-relaxed text-ink-subtle">{reason}</span>
                </span>
                {item.current && (item.done || !item.fix) ? (
                  <span className="shrink-0 self-center text-[11px] font-medium text-brand-strong">{t("whats_left_here")}</span>
                ) : (
                  !item.done && (
                    <button
                      type="button"
                      onClick={() => {
                        setOpen(false);
                        requestFix(item.fix ?? { stage: item.stage });
                      }}
                      className="flex shrink-0 items-center gap-1 self-center rounded-lg border border-line px-2 py-1 text-[11px] font-medium text-ink-muted outline-none transition-colors hover:border-brand/50 hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
                    >
                      {t(item.current ? "whats_left_show" : "whats_left_open")}
                      <ArrowRight className="size-3" aria-hidden />
                    </button>
                  )
                )}
              </li>
            );
          })}
        </ol>
      </PopoverContent>
    </Popover>
  );
}
