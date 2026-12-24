"use client";

import { useEffect, useState, type ReactNode } from "react";
import { Badge, Button, Spinner } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { formatSpendLabel } from "@/lib/credits/format";
import { isPaidGuardRefusal } from "@/lib/paid/paidGuard";
import {
  PositionReviewRefused,
  QUESTION_KEYS,
  decideRestage,
  positionText,
  previewRestage,
  restageRefusalKey,
  restageWhyKey,
  startRestage,
  type PositionIds,
  type PositionKind,
  type PositionReview,
  type RestagedCorrection,
  type SceneRestaging,
} from "@/lib/rc3/positionReview";
import { sceneLabel, shotLabel } from "../utils/shotLabels";

/** Somewhat longer than the server lets one run (`STUCK_AFTER_S`): after it the review says it was lost. */
const LOST_AFTER_MS = 905_000;
const RESULT_KEYS: Record<RestagedCorrection["result"], TranslationKey> = {
  met: "rc4_restage_result_met",
  unmet: "rc4_restage_result_unmet",
  unsure: "rc4_restage_result_unsure",
  own_words: "rc4_restage_result_own_words",
};

interface Named {
  shotId: string;
  when: "start" | "end";
  what: PositionKind;
  who: string;
  label: string;
}

function Card({ children, testId, tone }: { children: ReactNode; testId: string; tone?: "alert" }) {
  return (
    <div className={`space-y-3 rounded-2xl border p-4 sm:p-5 ${tone === "alert" ? "border-status-draft/30 bg-status-draft/10" : "border-line-strong bg-surface-raised/60"}`} data-testid={testId}>
      {children}
    </div>
  );
}

/**
 * Stage 4B: the scenes with decisions for their blocking, each made again on one press, and what came back. The price is shown
 * before (the page's paid dialog); nothing changes in the direction before the result is approved here.
 */
export function SceneRestageSection({ ids, restage, nameOf, onReview, onReload }: {
  ids: PositionIds;
  restage: NonNullable<PositionReview["restage"]>;
  nameOf: (id: string) => string;
  onReview: (review: PositionReview) => void;
  onReload: () => void;
}) {
  const { t } = useLanguage();
  const [busy, setBusy] = useState<string | null>(null);
  const [refused, setRefused] = useState<TranslationKey | null>(null);
  const { latest, waiting } = restage;
  const running = latest?.status === "running" ? latest.startedAt : null;
  useEffect(() => {
    if (!running) return;
    let timer: ReturnType<typeof setTimeout>;
    const again = () => {
      onReload();
      timer = setTimeout(again, 30_000); // this clock may be ahead of the server's
    };
    timer = setTimeout(again, Math.max(LOST_AFTER_MS - (Date.now() - Date.parse(running)), 5_000));
    return () => clearTimeout(timer);
  }, [running, onReload]);

  const act = async (name: string, work: () => Promise<PositionReview>) => {
    setBusy(name);
    setRefused(null);
    try {
      const review = await work();
      if (Array.isArray(review.questions)) onReview(review);
      else onReload();
    } catch (error) {
      if (!(error instanceof PositionReviewRefused && isPaidGuardRefusal(error.code))) setRefused(restageRefusalKey(error));
      if (error instanceof PositionReviewRefused && error.status === 409) onReload(); // what is shown may be older than the server's
    } finally {
      setBusy(null);
    }
  };
  const again = (sceneId: string) => act(sceneId, async () => startRestage(ids, await previewRestage(ids, sceneId)));
  const settle = (action: "approve" | "reject" | "undo") => latest && act(action, () => decideRestage(ids, latest.id, action));
  const about = (item: Named) =>
    `${interpolate(t(item.when === "start" ? "rc4_positions_at_start" : "rc4_positions_at_end"), { shot: shotLabel(t, item.shotId) })} · ${interpolate(t(QUESTION_KEYS[item.what]), { who: item.label || nameOf(item.who) })}`;
  const scenes = running || latest?.status === "ready" ? [] : Object.entries(waiting);
  if (!scenes.length && (!latest || latest.status === "rejected" || (latest.status === "approved" && !latest.undo) || latest.status === "undone")) return null;
  return (
    <div className="space-y-3" data-testid="restage-section">
      {latest && <Latest latest={latest} busy={busy} onSettle={settle} about={about} nameOf={nameOf} />}
      {scenes.map(([sceneId, count]) => (
        <Card key={sceneId} testId={`restage-${sceneId}`}>
          <h4 className="text-base font-semibold leading-snug text-ink">{interpolate(t("rc4_restage_title"), { scene: sceneLabel(t, sceneId) })}</h4>
          <p className="text-[13px] leading-relaxed text-ink-muted">{interpolate(t("rc4_restage_line"), { count: String(count) })}</p>
          <Button size="sm" disabled={busy !== null} onClick={() => void again(sceneId)} data-testid={`restage-start-${sceneId}`}>
            {t(busy === sceneId ? "rc4_restage_checking" : "rc4_restage_start")}
          </Button>
        </Card>
      ))}
      {refused && <p role="alert" className="text-[13px] text-status-failed">{t(refused)}</p>}
    </div>
  );
}

function Latest({ latest, busy, onSettle, about, nameOf }: {
  latest: SceneRestaging;
  busy: string | null;
  onSettle: (action: "approve" | "reject" | "undo") => void;
  about: (item: Named) => string;
  nameOf: (id: string) => string;
}) {
  const { t } = useLanguage();
  const scene = sceneLabel(t, latest.sceneId);
  const cost = latest.costUsd === null ? null : (
    <p className="text-[13px] text-ink-muted">{interpolate(t("rc4_restage_cost"), { cost: formatSpendLabel(latest.costUsd, t("credit_unit")) })}</p>
  );
  const button = (action: "approve" | "reject" | "undo", label: TranslationKey, main = false) => (
    <Button size="sm" variant={main ? "primary" : "secondary"} disabled={busy !== null} onClick={() => onSettle(action)} data-testid={`restage-${action}`}>
      {t(busy === action ? "rc3_state_review_sending" : label)}
    </Button>
  );
  if (latest.status === "running")
    return (
      <Card testId="restage-running">
        <p role="status" className="flex items-center gap-2.5 text-sm font-medium text-ink"><Spinner />{interpolate(t("rc4_restage_running"), { scene })}</p>
        <p className="text-[13px] leading-relaxed text-ink-muted">{t("rc4_restage_running_line")}</p>
      </Card>
    );
  if (latest.status === "approved")
    return latest.undo ? (
      <Card testId="restage-approved">
        <p className="text-sm font-medium text-ink">{interpolate(t("rc4_restage_approved"), { scene })}</p>
        <p className="text-[13px] leading-relaxed text-ink-muted">{t("rc4_restage_approved_line")}</p>
        {button("undo", "rc4_restage_undo")}
      </Card>
    ) : null;
  if (latest.status === "failed" || latest.status === "outdated" || latest.status === "unmet" || (latest.status === "ready" && !latest.result))
    return (
      <Card testId="restage-not-used" tone="alert">
        <p className="text-sm font-medium text-ink">{interpolate(t("rc4_restage_not_used"), { scene })}</p>
        <p className="text-[13px] leading-relaxed text-ink">{t(restageWhyKey(latest.why))}</p>
        {cost ?? (latest.why !== "queue_failed" && <p className="text-[13px] text-ink-muted">{t(latest.free ? "rc4_restage_cost_none" : "rc4_restage_cost_unknown")}</p>)}
        {button("reject", "rc4_restage_close")}
      </Card>
    );
  if (latest.status !== "ready" || !latest.result) return null;
  const { corrections, alsoChanged, othersIn, things, rewritten, newQuestions, newItems, scenes } = latest.result;
  const later = scenes.filter((id) => id !== latest.sceneId);
  const open = newQuestions.length + newItems.length;
  return (
    <Card testId="restage-ready">
      <div className="space-y-1">
        <h4 className="text-base font-semibold leading-snug text-ink">{interpolate(t("rc4_restage_ready"), { scene })}</h4>
        <p className="text-[13px] leading-relaxed text-ink-muted">{t("rc4_restage_ready_line")}</p>
        {cost}
      </div>
      <ul className="space-y-2.5">
        {corrections.map((c) => (
          <li key={c.questionId} className="space-y-1 text-sm text-ink" data-testid={`restage-correction-${c.questionId}`}>
            <p className="flex flex-wrap items-center gap-2 font-medium">{about(c)}<Badge tone="outline">{t(RESULT_KEYS[c.result])}</Badge></p>
            <p className="text-[13px] text-ink-muted">{interpolate(t("rc4_restage_from_to"), { before: positionText(t, c.what, c.before), after: positionText(t, c.what, c.now) })}</p>
            {c.underWay && <p className="text-[13px] text-ink-muted">{t("rc4_restage_under_way")}</p>}
            {c.words && <p className="text-[13px] text-ink-muted">“{c.words}”</p>}
          </li>
        ))}
      </ul>
      {alsoChanged.length > 0 && (
        <div className="space-y-1.5" data-testid="restage-also">
          <p className="text-[13px] font-medium text-ink">{interpolate(t("rc4_restage_also"), { count: String(alsoChanged.length) })}</p>
          <ul className="max-h-72 space-y-1 overflow-y-auto text-[13px] text-ink-muted">
            {alsoChanged.map((a) => (
              <li key={`${a.shotId}-${a.when}-${a.what}-${a.who}`}>
                {about(a)} {interpolate(t("rc4_restage_from_to"), { before: positionText(t, a.what, a.before), after: positionText(t, a.what, a.after) })}
              </li>
            ))}
          </ul>
        </div>
      )}
      {othersIn.length > 0 && <p className="text-[13px] font-medium leading-relaxed text-ink" data-testid="restage-others">{interpolate(t("rc4_restage_others"), { shots: othersIn.map((id) => shotLabel(t, id)).join(", ") })}</p>}
      {things.length > 0 && (
        <div className="space-y-1" data-testid="restage-things">
          <p className="text-[13px] font-medium text-ink">{t("rc4_restage_things")}</p>
          <ul className="space-y-1 text-[13px] text-ink-muted">
            {things.map((x) => <li key={`${x.who}-${x.thing}-${x.shots[0]}`}>{interpolate(t("rc4_restage_thing"), { who: nameOf(x.who), thing: x.thing || t("rc4_restage_thing_unnamed"), shots: x.shots.map((id) => shotLabel(t, id)).join(", ") })}</li>)}
          </ul>
        </div>
      )}
      {rewritten.length > 0 && <p className="text-[13px] leading-relaxed text-ink">{interpolate(t("rc4_restage_rewritten"), { shots: rewritten.map((id) => shotLabel(t, id)).join(", ") })}</p>}
      {later.length > 0 && <p className="text-[13px] leading-relaxed text-ink">{interpolate(t("rc4_restage_later"), { scenes: later.map((id) => sceneLabel(t, id)).join(", ") })}</p>}
      {open > 0 && (
        <div className="space-y-1" data-testid="restage-new">
          <p className="text-[13px] font-medium text-ink">{interpolate(t("rc4_restage_new"), { count: String(open) })}</p>
          <ul className="space-y-1 text-[13px] text-ink-muted">
            {newQuestions.map((q) => <li key={`${q.shotId}-${q.when}-${q.what}-${q.who}`}>{about(q)}</li>)}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap gap-3">
        {button("approve", "rc4_restage_approve", true)}
        {button("reject", "rc4_restage_reject")}
      </div>
    </Card>
  );
}
