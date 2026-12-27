"use client";

import * as AlertPrimitive from "@radix-ui/react-alert-dialog";
import { Coins, Hash, ShieldCheck, Sparkles, TriangleAlert, Wallet } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Button, cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { interpolate } from "@/lib/i18n";
import { formatSpendLabel } from "@/lib/credits/format";
import { installPaidFetchGuard, setPaidConfirmer, setPaidGuardMessages } from "@/lib/paid/paidGuard";
import type { PaidActionInfo, PaidKind } from "@/lib/paid/paidActions";
import { useAccountBalance } from "../hooks/useAccountBalance";

export const PAID_KIND_KEYS: Record<PaidKind, TranslationKey> = {
  story_prepare: "paid_kind_story_prepare",
  story_split: "paid_kind_story_split",
  script: "paid_kind_script",
  meaning_review: "paid_kind_meaning_review",
  direction: "paid_kind_direction",
  storyboard: "paid_kind_storyboard",
  keyframes: "paid_kind_keyframes",
  video_plan: "paid_kind_video_plan",
  clips: "paid_kind_clips",
  music: "paid_kind_music",
  voice_design: "paid_kind_voice_design",
  voice_sample: "paid_kind_voice_sample",
  sheet_draw: "paid_kind_sheet_draw",
  character_cards: "paid_kind_character_cards",
  image_draw: "paid_kind_image_draw",
  picture_check: "paid_kind_picture_check",
  picture_crop: "paid_kind_picture_crop",
  place_plan: "paid_kind_place_plan",
  place_pictures: "paid_kind_place_pictures",
  story_guide: "paid_kind_story_guide",
  final_export: "paid_kind_final_export",
  first_viewer: "paid_kind_first_viewer",
  scene_restage: "paid_kind_scene_restage",
  direction_rewrite: "paid_kind_direction_rewrite",
  scene_split: "paid_kind_scene_split",
};
/** One model call and no second try, whatever comes back. */
const ONE_CALL: ReadonlySet<string> = new Set(["scene_restage", "direction_rewrite", "scene_split"]);

interface Pending {
  id: number;
  info: PaidActionInfo;
  resolve: (ok: boolean) => void;
}

/**
 * Asks before every paid request (handoff §4.1). Installs the fetch guard once and answers its
 * questions one at a time: several paid requests at once (e.g. two redraws) queue, each asked
 * separately. Leaving the page, Escape and "Not now" all mean no.
 */
export function PaidActionConfirmProvider({ projectId, children }: { projectId: string | null; children: ReactNode }) {
  const [queue, setQueue] = useState<Pending[]>([]);
  const queueRef = useRef<Pending[]>([]);
  const nextId = useRef(0);
  queueRef.current = queue;

  useEffect(() => {
    installPaidFetchGuard();
    const unregister = setPaidConfirmer(
      (info) =>
        new Promise<boolean>((resolve) => {
          setQueue((q) => [...q, { id: ++nextId.current, info, resolve }]);
        })
    );
    return () => {
      unregister();
      // Anything still waiting when the page goes away is a no.
      queueRef.current.forEach((p) => p.resolve(false));
    };
  }, []);

  // Answers the item by id, so a late close event of an answered dialog never answers the next one.
  const answer = useCallback((id: number, ok: boolean) => {
    setQueue((q) => {
      const item = q.find((p) => p.id === id);
      if (!item) return q;
      item.resolve(ok);
      return q.filter((p) => p.id !== id);
    });
  }, []);

  const { t } = useLanguage();
  useEffect(() => {
    setPaidGuardMessages({
      cancelled: t("paid_cancelled_notice"),
      inProgress: t("paid_in_progress_notice"),
      unconfirmed: t("paid_cancelled_notice"),
    });
  }, [t]);

  const current = queue[0] ?? null;

  return (
    <>
      {children}
      <PaidActionDialog
        key={current ? current.id : "closed"}
        info={current?.info ?? null}
        projectId={current?.info.projectId ?? projectId}
        waiting={Math.max(0, queue.length - 1)}
        onAnswer={(ok) => current && answer(current.id, ok)}
      />
    </>
  );
}

function PaidActionDialog({
  info,
  projectId,
  waiting,
  onAnswer,
}: {
  info: PaidActionInfo | null;
  projectId: string | null;
  waiting: number;
  onAnswer: (ok: boolean) => void;
}) {
  const { t } = useLanguage();
  const balance = useAccountBalance(info ? projectId : null);
  const unit = t("credit_unit");
  const money = (usd: number) => formatSpendLabel(usd, unit);
  const open = info !== null;

  const estimate = info?.estimateUsd ?? null;
  const cap = info?.capUsd ?? null;
  const remaining = balance.remainingUsd;
  const most = info?.estimateMaxUsd ?? null;
  const charge = estimate ?? cap;
  const short = balance.loaded && remaining !== null && charge !== null && remaining < (most ?? charge);

  let balanceText: string;
  if (!balance.loaded) balanceText = t("paid_balance_loading");
  else if (remaining === null) balanceText = balance.isAdmin ? t("credit_chip_not_limited") : t("credit_chip_no_grant");
  else balanceText = money(remaining);

  return (
    <AlertPrimitive.Root open={open} onOpenChange={(next) => !next && onAnswer(false)}>
      {/* Above shadcn Dialog (z-500): the export dialog stays open while this asks. */}
      <AlertPrimitive.Portal>
        <AlertPrimitive.Overlay className="fixed inset-0 z-[600] bg-canvas/70 backdrop-blur-md data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=closed]:animate-out data-[state=closed]:fade-out-0 motion-reduce:animate-none" />
        <AlertPrimitive.Content
          data-testid="paid-action-dialog"
          data-paid-kind={info?.kind}
          className={cn(
            "fixed inset-0 z-[601] m-auto h-fit w-[calc(100vw-2rem)] max-w-[30rem] overflow-hidden rounded-[28px] font-ui text-ink focus:outline-none",
            "border border-white/10 bg-surface-overlay/95 shadow-[0_40px_120px_-30px_rgba(124,92,255,0.55),0_0_0_1px_rgba(168,147,255,0.08)_inset]",
            "data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-[0.97] data-[state=open]:slide-in-from-bottom-2 data-[state=open]:duration-200",
            "data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-[0.97] data-[state=closed]:duration-150 motion-reduce:animate-none"
          )}
        >
          {/* Soft brand light along the top edge. */}
          <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-40 bg-[radial-gradient(120%_100%_at_50%_0%,rgba(124,92,255,0.22),transparent_70%)]" />
          <div className="relative p-6 sm:p-7">
            <div className="flex items-center gap-3">
              <span aria-hidden className="flex size-11 items-center justify-center rounded-2xl bg-brand-gradient text-white shadow-glow [&_svg]:size-5">
                <Sparkles />
              </span>
              <span className="font-label text-[11px] uppercase tracking-[0.18em] text-brand-strong">{t("paid_eyebrow")}</span>
            </div>

            <AlertPrimitive.Title className="mt-5 font-display text-[1.6rem] font-medium leading-tight text-ink">
              {info ? t(PAID_KIND_KEYS[info.kind]) : ""}
            </AlertPrimitive.Title>
            <AlertPrimitive.Description className="mt-2 text-body text-ink-muted">{t("paid_description")}</AlertPrimitive.Description>

            <div className="mt-6 rounded-2xl border border-white/[0.07] bg-white/[0.03] p-5">
              <div className="flex items-end justify-between gap-4">
                <div>
                  <div className="text-caption text-ink-subtle">{cap !== null && estimate === null ? t("paid_cap_label") : t("paid_estimate_label")}</div>
                  <div className="mt-1 font-display text-[2rem] font-medium leading-none tracking-tight text-ink" data-testid="paid-estimate">
                    {charge !== null ? (
                      <>
                        <span className="text-ink-subtle">{estimate !== null ? "~" : "≤"}</span>
                        {money(charge)}
                      </>
                    ) : (
                      <span className="text-[1.1rem] text-ink-muted">{t("paid_estimate_unknown")}</span>
                    )}
                  </div>
                </div>
                <Coins aria-hidden className="mb-1 size-6 text-brand-strong/70" />
              </div>
              {charge === null && <p className="mt-3 text-caption text-ink-subtle">{t("paid_estimate_unknown_note")}</p>}
              {most !== null && (
                <p className="mt-3 text-caption text-ink-subtle" data-testid="paid-estimate-most">
                  {interpolate(t(info && ONE_CALL.has(info.kind) ? "paid_estimate_most_once" : "paid_estimate_most"), { amount: money(most) })}
                </p>
              )}
              {estimate !== null && cap !== null && (
                <p className="mt-3 text-caption text-ink-subtle">{interpolate(t("paid_cap_line"), { amount: money(cap) })}</p>
              )}
              <dl className="mt-5 grid grid-cols-2 gap-3 border-t border-white/[0.06] pt-4 text-caption">
                {info?.quantity != null && <Stat icon={<Hash />} label={t("paid_quantity_label")} value={String(info.quantity)} />}
                <Stat icon={<Wallet />} label={t("paid_balance_label")} value={balanceText} tone={short ? "warn" : undefined} />
                <Stat
                  icon={<Coins />}
                  label={t("paid_project_spent_label")}
                  value={balance.loaded ? money(balance.projectSpentUsd) : t("paid_balance_loading")}
                />
              </dl>
            </div>

            {short && (
              <p role="status" className="mt-4 flex gap-2 rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-2.5 text-caption text-status-draft">
                <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
                {t("paid_low_balance")}
              </p>
            )}

            <p className="mt-4 flex items-center gap-2 text-caption text-ink-subtle">
              <ShieldCheck aria-hidden className="size-4 shrink-0 text-status-completed/80" />
              {t("paid_safety_note")}
              {waiting > 0 && <span className="ml-auto text-ink-muted">{interpolate(t("paid_more_waiting"), { count: waiting })}</span>}
            </p>

            <div className="mt-6 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
              <AlertPrimitive.Cancel asChild>
                <Button variant="secondary" data-testid="paid-cancel">
                  {t("paid_cancel")}
                </Button>
              </AlertPrimitive.Cancel>
              <AlertPrimitive.Action asChild>
                <Button variant="primary" data-testid="paid-confirm" onClick={() => onAnswer(true)}>
                  {t("paid_confirm")}
                </Button>
              </AlertPrimitive.Action>
            </div>
          </div>
        </AlertPrimitive.Content>
      </AlertPrimitive.Portal>
    </AlertPrimitive.Root>
  );
}

function Stat({ icon, label, value, tone }: { icon: ReactNode; label: string; value: string; tone?: "warn" }) {
  return (
    <div className="min-w-0">
      <dt className="flex items-center gap-1.5 text-ink-subtle [&_svg]:size-3.5">
        {icon}
        {label}
      </dt>
      <dd className={cn("mt-1 truncate text-body font-medium", tone === "warn" ? "text-status-draft" : "text-ink")}>{value}</dd>
    </div>
  );
}
