"use client";

import { Activity, CheckCircle2, CircleDashed, CircleHelp, Loader2, XCircle } from "lucide-react";
import { useEffect, useState, useSyncExternalStore, type ReactNode } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/shadcnUI/Popover";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import {
  getPaidActivity,
  onPaidActivityFocus,
  subscribePaidActivity,
  type PaidActivity,
  type PaidActivityState,
} from "@/lib/paid/paidGuard";
import { PAID_KIND_KEYS } from "./PaidActionConfirm";

const STATE: Record<PaidActivityState, { key: TranslationKey; icon: ReactNode; tone: string }> = {
  confirming: { key: "activity_state_confirming", icon: <CircleDashed />, tone: "text-status-pending" },
  submitting: { key: "activity_state_submitting", icon: <Loader2 className="animate-spin motion-reduce:animate-none" />, tone: "text-status-generating" },
  started: { key: "activity_state_started", icon: <CheckCircle2 />, tone: "text-status-completed" },
  refused: { key: "activity_state_refused", icon: <XCircle />, tone: "text-status-failed" },
  cancelled: { key: "activity_state_cancelled", icon: <XCircle />, tone: "text-ink-subtle" },
  unknown: { key: "activity_state_unknown", icon: <CircleHelp />, tone: "text-status-draft" },
};

const EMPTY: PaidActivity[] = [];

/**
 * Job activity (handoff §4.2): the paid requests of this visit, newest first, with their honest
 * state. A second press of work already starting opens this panel on that request instead of
 * sending another. Charges already booked stay in the balance chip's list.
 */
export function JobActivity() {
  const { t } = useLanguage();
  const items = useSyncExternalStore(subscribePaidActivity, getPaidActivity, () => EMPTY);
  const [open, setOpen] = useState(false);
  const [focusKey, setFocusKey] = useState<string | null>(null);

  useEffect(
    () =>
      onPaidActivityFocus((key) => {
        setFocusKey(key);
        setOpen(true);
      }),
    []
  );

  const active = items.filter((i) => i.state === "confirming" || i.state === "submitting").length;
  const time = (at: number) => new Date(at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  return (
    <Popover open={open} onOpenChange={(next) => { setOpen(next); if (!next) setFocusKey(null); }}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid="job-activity-button"
          aria-label={t("activity_title")}
          title={t("activity_title")}
          className="relative flex size-9 items-center justify-center rounded-xl border border-line bg-white/[0.04] text-ink-muted outline-none transition-colors hover:border-line-strong hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
        >
          <Activity className="size-4" aria-hidden />
          {active > 0 && (
            <span className="absolute -right-1 -top-1 flex size-4 items-center justify-center rounded-full bg-brand text-[10px] font-semibold text-white shadow-glow">
              {active}
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 rounded-2xl border-line-strong bg-surface-overlay/95 p-0 font-ui text-ink backdrop-blur-md">
        <div className="border-b border-white/[0.06] px-4 py-3">
          <p className="text-sm font-semibold">{t("activity_title")}</p>
          <p className="mt-0.5 text-xs text-ink-subtle">{t("activity_hint")}</p>
        </div>
        {items.length === 0 ? (
          <p className="px-4 py-6 text-center text-sm text-ink-subtle">{t("activity_empty")}</p>
        ) : (
          <ul className="m-scroll max-h-80 overflow-y-auto p-2" data-testid="job-activity-list">
            {items.map((item) => {
              const s = STATE[item.state];
              return (
                <li
                  key={item.id}
                  data-state={item.state}
                  className={cn(
                    "flex items-start gap-3 rounded-xl px-2.5 py-2 transition-colors",
                    focusKey === item.dedupeKey && (item.state === "confirming" || item.state === "submitting")
                      ? "bg-brand/15 ring-1 ring-brand-strong/50"
                      : "hover:bg-white/[0.03]"
                  )}
                >
                  <span className={cn("mt-0.5 [&_svg]:size-4", s.tone)} aria-hidden>
                    {s.icon}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm text-ink">{t(PAID_KIND_KEYS[item.kind])}</span>
                    <span className="block text-xs text-ink-muted">
                      {t(s.key)} · {time(item.at)}
                    </span>
                    {item.message && item.state === "refused" && (
                      <span className="mt-0.5 block text-xs text-ink-subtle">{item.message}</span>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  );
}
