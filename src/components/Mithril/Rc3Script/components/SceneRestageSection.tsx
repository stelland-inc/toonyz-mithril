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
  type LeftBehind,
  type PositionIds,
  type PositionKind,
  type PositionReview,
  type RestagePart,
  type RestagedCorrection,
  type RewrittenText,
  type SceneRestaging,
  type SplitShot,
} from "@/lib/rc3/positionReview";
import { sceneLabel, shotLabel } from "../utils/shotLabels";

/** Somewhat longer than the server lets one run (`STUCK_AFTER_S`): after it the review says it was lost. */
const LOST_AFTER_MS = 905_000;
const RESULT_KEYS: Record<RestagedCorrection["result"], TranslationKey> = {
  met: "rc4_restage_result_met",
  unmet: "rc4_restage_result_unmet",
  unsure: "rc4_restage_result_unsure",
  own_words: "rc4_restage_result_own_words",
  read: "rc4_restage_result_read",
};

/** The texts of each part, where they are not the same. */
const TEXTS = {
  staging: {
    title: "rc4_restage_title", line: "rc4_restage_line", running: "rc4_restage_running", ready: "rc4_restage_ready", readyLine: "rc4_restage_ready_line",
    fromTo: "rc4_restage_from_to", others: "rc4_restage_others", approved: "rc4_restage_approved", approvedLine: "rc4_restage_approved_line",
    undo: "rc4_restage_undo", notUsed: "rc4_restage_not_used",
  },
  direction: {
    title: "rc4_rewrite_title", line: "rc4_rewrite_line", running: "rc4_rewrite_running", ready: "rc4_rewrite_ready", readyLine: "rc4_rewrite_ready_line",
    fromTo: "rc4_rewrite_from_to", others: "rc4_rewrite_others", approved: "rc4_rewrite_approved", approvedLine: "rc4_rewrite_approved_line",
    undo: "rc4_rewrite_undo", notUsed: "rc4_rewrite_not_used",
  },
  split: {
    title: "rc4_split_title", line: "rc4_split_line", running: "rc4_split_running", ready: "rc4_split_ready", readyLine: "rc4_split_ready_line",
    fromTo: "rc4_split_from_to", others: "rc4_split_others", approved: "rc4_split_approved", approvedLine: "rc4_split_approved_line",
    undo: "rc4_split_undo", notUsed: "rc4_split_not_used",
  },
  split_staging: {
    title: "rc4_split_title", line: "rc4_split_line", running: "rc4_split_staging_running", ready: "rc4_split_staging_ready", readyLine: "rc4_split_staging_ready_line",
    fromTo: "rc4_split_from_to", others: "rc4_split_others", approved: "rc4_split_approved", approvedLine: "rc4_split_approved_line",
    undo: "rc4_split_undo", notUsed: "rc4_split_staging_not_used",
  },
} as const satisfies Record<RestagePart, Record<string, TranslationKey>>;
const FIELD_KEYS: Record<RewrittenText["field"], TranslationKey> = {
  entry_state: "rc3_direction_edit_entry_state",
  exit_state: "rc3_direction_edit_exit_state",
  composition: "rc3_direction_shot_composition",
  focus: "rc3_direction_shot_focus",
  camera_movement: "rc3_direction_shot_camera",
  audio_intent: "rc3_direction_shot_audio",
  acting: "rc4_rewrite_acting",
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
 * before (the page's paid dialog); nothing changes in the direction before the result is approved here. Stage 4C: decisions about
 * the direction's own words go the same way, and come first: the blocking of a scene is made from its words. Stage 4D: where one shot
 * could not tell a decision, the scene is divided into shots again. That is two presses with their own price, and one approval.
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
  const { latest, waiting, waitingWords = {}, splitScenes = [], leftBehind = {} } = restage;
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
  const again = (sceneId: string, part: RestagePart) => act(sceneId, async () => startRestage(ids, await previewRestage(ids, sceneId, part)));
  const settle = (action: "approve" | "reject" | "undo") => latest && act(action, () => decideRestage(ids, latest.id, action));
  const about = (item: Named) =>
    `${interpolate(t(item.when === "start" ? "rc4_positions_at_start" : "rc4_positions_at_end"), { shot: shotLabel(t, item.shotId) })} · ${interpolate(t(QUESTION_KEYS[item.what]), { who: item.label || nameOf(item.who) })}`;
  const all: Array<{ sceneId: string; part: RestagePart; count: number }> = [
    ...Object.entries(waitingWords).map(([sceneId, count]) => ({ sceneId, part: splitScenes.includes(sceneId) ? ("split" as const) : ("direction" as const), count })),
    ...Object.entries(waiting).filter(([sceneId]) => !waitingWords[sceneId]).map(([sceneId, count]) => ({ sceneId, part: "staging" as const, count })),
  ];
  const scenes = running || latest?.status === "ready" ? [] : all;
  if (!scenes.length && (!latest || latest.status === "rejected" || (latest.status === "approved" && !latest.undo) || latest.status === "undone")) return null;
  return (
    <div className="space-y-3" data-testid="restage-section">
      {latest && <Latest latest={latest} busy={busy} onSettle={settle} onStage={() => void again(latest.sceneId, "split_staging")} about={about} nameOf={nameOf} />}
      {scenes.map(({ sceneId, part, count }) => (
        <Card key={sceneId} testId={`restage-${sceneId}`}>
          <h4 className="text-base font-semibold leading-snug text-ink">{interpolate(t(TEXTS[part].title), { scene: sceneLabel(t, sceneId) })}</h4>
          <p className="text-[13px] leading-relaxed text-ink-muted">{interpolate(t(TEXTS[part].line), { count: String(count) })}</p>
          {part === "split" && <LeftBehindList items={leftBehind[sceneId] ?? []} about={about} />}
          <Button size="sm" disabled={busy !== null} onClick={() => void again(sceneId, part)} data-testid={`restage-start-${sceneId}`}>
            {t(busy === sceneId ? "rc4_restage_checking" : "rc4_restage_start")}
          </Button>
        </Card>
      ))}
      {refused && <p role="alert" className="text-[13px] text-status-failed">{t(refused)}</p>}
    </div>
  );
}

/** What else was answered about the scene's earlier shots: said before it is paid for, and again before it is approved. */
function LeftBehindList({ items, about }: { items: LeftBehind[]; about: (item: Named) => string }) {
  const { t } = useLanguage();
  if (!items.length) return null;
  return (
    <div className="space-y-1.5" data-testid="restage-left-behind">
      <p className="text-[13px] font-medium leading-relaxed text-ink">{interpolate(t("rc4_split_left_behind"), { count: String(items.length) })}</p>
      <ul className="space-y-1 text-[13px] leading-relaxed text-ink-muted">
        {items.map((x) => <li key={x.questionId}>{about(x)}{x.words ? ` “${x.words}”` : x.value !== null && ` ${positionText(t, x.what, x.value)}`}</li>)}
      </ul>
    </div>
  );
}

const SPLIT_FIELDS = ["entry_state", "composition", "focus", "camera_movement", "audio_intent", "exit_state"] as const;

/** The scene as it is divided now, each shot with its words or with the earlier shot it is the same as, and the earlier shots folded. */
function SplitShots({ now, before, nameOf }: { now: SplitShot[]; before: SplitShot[]; nameOf: (id: string) => string }) {
  const { t } = useLanguage();
  const shown = (shot: SplitShot, same: TranslationKey) => (
    <li key={shot.shotId} className="space-y-1" data-testid={`split-shot-${shot.shotId}`}>
      <p className="font-medium text-ink">{shotLabel(t, shot.shotId)}</p>
      {shot.lines.length > 0 && <p className="text-ink"><span className="text-ink-muted">{t("rc3_direction_shot_beats")}: </span>{shot.lines.join(" / ")}</p>}
      {shot.sameAs ? (
        <p className="text-ink-muted">{interpolate(t(same), { shot: shotLabel(t, shot.sameAs) })}</p>
      ) : (
        <>
          {shot.purpose && <p className="text-ink"><span className="text-ink-muted">{t("rc4_split_purpose")}: </span>{shot.purpose}</p>}
          {SPLIT_FIELDS.filter((k) => shot[k]).map((k) => <p key={k} className="text-ink"><span className="text-ink-muted">{t(FIELD_KEYS[k])}: </span>{shot[k]}</p>)}
          {shot.acting.map((a, i) => <p key={`${a.who}-${i}`} className="text-ink"><span className="text-ink-muted">{t(FIELD_KEYS.acting)} · {nameOf(a.who)}: </span>{a.instruction}</p>)}
        </>
      )}
    </li>
  );
  return (
    <div className="space-y-2" data-testid="restage-split-shots">
      <p className="text-[13px] font-medium text-ink">{interpolate(t("rc4_split_shots"), { before: String(before.length), now: String(now.length) })}</p>
      <ol className="space-y-3 text-[13px] leading-relaxed">{now.map((shot) => shown(shot, "rc4_split_same"))}</ol>
      <details className="text-[13px] leading-relaxed">
        <summary className="cursor-pointer text-ink-muted">{t("rc4_split_before")}</summary>
        <ol className="mt-2 space-y-3">{before.map((shot) => shown(shot, "rc4_split_same_new"))}</ol>
      </details>
    </div>
  );
}

function Latest({ latest, busy, onSettle, onStage, about, nameOf }: {
  latest: SceneRestaging;
  busy: string | null;
  onSettle: (action: "approve" | "reject" | "undo") => void;
  onStage: () => void;
  about: (item: Named) => string;
  nameOf: (id: string) => string;
}) {
  const { t } = useLanguage();
  const scene = sceneLabel(t, latest.sceneId);
  const says = TEXTS[latest.part ?? "staging"];
  const cost = latest.costUsd === null ? null : (
    <p className="text-[13px] text-ink-muted">{interpolate(t("rc4_restage_cost"), { cost: formatSpendLabel(latest.costUsd, t("credit_unit")) })}</p>
  );
  const button = (action: "approve" | "reject" | "undo", label: TranslationKey, main = false) => (
    <Button size="sm" variant={main ? "primary" : "secondary"} disabled={busy !== null} onClick={() => onSettle(action)} data-testid={`restage-${action}`}>
      {t(busy === action ? "rc3_state_review_sending" : label)}
    </Button>
  );
  const stage = latest.stage && (
    <Button size="sm" disabled={busy !== null} onClick={onStage} data-testid="restage-stage">{t(busy === latest.sceneId ? "rc4_restage_checking" : "rc4_split_stage")}</Button>
  );
  if (latest.status === "running")
    return (
      <Card testId="restage-running">
        <p role="status" className="flex items-center gap-2.5 text-sm font-medium text-ink"><Spinner />{interpolate(t(says.running), { scene })}</p>
        <p className="text-[13px] leading-relaxed text-ink-muted">{t("rc4_restage_running_line")}</p>
      </Card>
    );
  if (latest.status === "approved")
    return latest.undo ? (
      <Card testId="restage-approved">
        <p className="text-sm font-medium text-ink">{interpolate(t(says.approved), { scene })}</p>
        <p className="text-[13px] leading-relaxed text-ink-muted">{t(says.approvedLine)}</p>
        {button("undo", says.undo)}
      </Card>
    ) : null;
  if (latest.status === "failed" || latest.status === "outdated" || latest.status === "unmet" || (latest.status === "ready" && !latest.result))
    return (
      <Card testId="restage-not-used" tone="alert">
        <p className="text-sm font-medium text-ink">{interpolate(t(says.notUsed), { scene })}</p>
        <p className="text-[13px] leading-relaxed text-ink">{t(restageWhyKey(latest.why, latest.part))}</p>
        {cost ?? (latest.why !== "queue_failed" && <p className="text-[13px] text-ink-muted">{t(latest.free ? "rc4_restage_cost_none" : "rc4_restage_cost_unknown")}</p>)}
        <div className="flex flex-wrap gap-3">
          {stage}
          {button("reject", "rc4_restage_close")}
        </div>
      </Card>
    );
  if (latest.status !== "ready" || !latest.result) return null;
  const { corrections, alsoChanged, othersIn, things, rewritten, newQuestions, newItems, scenes, texts = [], alsoSaid = [], shotsNow = [], shotsBefore = [], leftBehind = [], drawnAfter = [] } = latest.result;
  const later = scenes.filter((id) => id !== latest.sceneId);
  const open = newQuestions.length + newItems.length;
  return (
    <Card testId="restage-ready">
      <div className="space-y-1">
        <h4 className="text-base font-semibold leading-snug text-ink">{interpolate(t(says.ready), { scene })}</h4>
        <p className="text-[13px] leading-relaxed text-ink-muted">{t(says.readyLine)}</p>
        {cost}
      </div>
      <ul className="space-y-2.5">
        {corrections.map((c) => (
          <li key={c.questionId} className="space-y-1 text-sm text-ink" data-testid={`restage-correction-${c.questionId}`}>
            <p className="flex flex-wrap items-center gap-2 font-medium">{about(c)}<Badge tone="outline">{t(RESULT_KEYS[c.result])}</Badge></p>
            <p className="text-[13px] text-ink-muted">{interpolate(t(says.fromTo), { before: positionText(t, c.what, c.before), after: positionText(t, c.what, c.now) })}</p>
            {c.sentences?.map((x) => (
              <p key={`${x.shotId}-${x.field}-${x.who ?? ""}`} className="text-[13px] leading-relaxed text-ink">{interpolate(t("rc4_rewrite_sentence"), { shot: shotLabel(t, x.shotId), field: [t(FIELD_KEYS[x.field]), x.who && nameOf(x.who)].filter(Boolean).join(" · "), text: x.text || t("rc4_rewrite_text_none") })}</p>
            ))}
            {c.toldIn && c.toldIn.length > 0 && <p className="text-[13px] text-ink-muted">{interpolate(t("rc4_split_told_in"), { shots: [...new Set(c.toldIn.map((m) => shotLabel(t, m.shotId)))].join(", ") })}</p>}
            {c.underWay && <p className="text-[13px] text-ink-muted">{t("rc4_restage_under_way")}</p>}
            {c.stagingNext && <p className="text-[13px] text-ink-muted">{t(latest.part !== "split_staging" ? "rc4_rewrite_staging_next" : c.result === "unsure" ? "rc4_split_staging_unsure" : "rc4_split_staging_differs")}</p>}
            {c.words && <p className="text-[13px] text-ink-muted">“{c.words}”</p>}
          </li>
        ))}
      </ul>
      {shotsNow.length > 0 && <SplitShots now={shotsNow} before={shotsBefore} nameOf={nameOf} />}
      {texts.length > 0 && (
        <div className="space-y-2" data-testid="restage-texts">
          <p className="text-[13px] font-medium text-ink">{interpolate(t("rc4_rewrite_texts"), { count: String(texts.length) })}</p>
          <ul className="space-y-3 text-[13px] leading-relaxed">
            {texts.map((x) => (
              <li key={`${x.shotId}-${x.field}-${x.who ?? ""}`} className="space-y-1">
                <p className="font-medium text-ink">{[shotLabel(t, x.shotId), t(FIELD_KEYS[x.field]), x.who && nameOf(x.who)].filter(Boolean).join(" · ")}</p>
                <p className="text-ink-muted">{interpolate(t("rc4_rewrite_text_before"), { text: x.before || t("rc4_rewrite_text_none") })}</p>
                <p className="text-ink">{interpolate(t("rc4_rewrite_text_after"), { text: x.after || t("rc4_rewrite_text_none") })}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
      {alsoSaid.length > 0 && (
        <div className="space-y-1.5" data-testid="restage-also-said">
          <p className="text-[13px] font-medium leading-relaxed text-ink">{t("rc4_rewrite_also_said")}</p>
          <ul className="space-y-1 text-[13px] leading-relaxed text-ink-muted">
            {alsoSaid.map((x, i) => (
              <li key={`${x.shotId}-${x.field}-${x.gone}-${i}`}>{interpolate(t(x.gone ? "rc4_rewrite_also_said_gone" : "rc4_rewrite_also_said_new"), { shot: shotLabel(t, x.shotId), text: x.sentence })}</li>
            ))}
          </ul>
        </div>
      )}
      {alsoChanged.length > 0 && (
        <div className="space-y-1.5" data-testid="restage-also">
          <p className="text-[13px] font-medium text-ink">{interpolate(t("rc4_restage_also"), { count: String(alsoChanged.length) })}</p>
          <ul className="max-h-72 space-y-1 overflow-y-auto text-[13px] text-ink-muted">
            {alsoChanged.map((a) => (
              <li key={`${a.shotId}-${a.when}-${a.what}-${a.who}`}>
                {about(a)} {interpolate(t(says.fromTo), { before: positionText(t, a.what, a.before), after: positionText(t, a.what, a.after) })}
              </li>
            ))}
          </ul>
        </div>
      )}
      {othersIn.length > 0 && <p className="text-[13px] font-medium leading-relaxed text-ink" data-testid="restage-others">{interpolate(t(says.others), { shots: othersIn.map((id) => shotLabel(t, id)).join(", ") })}</p>}
      {drawnAfter.length > 0 && <p className="text-[13px] leading-relaxed text-ink" data-testid="restage-drawn-after">{interpolate(t("rc4_split_drawn_after"), { shots: drawnAfter.map((id) => shotLabel(t, id)).join(", ") })}</p>}
      <LeftBehindList items={leftBehind} about={about} />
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
        {latest.part === "split" ? stage : button("approve", "rc4_restage_approve", true)}
        {button("reject", "rc4_restage_reject")}
      </div>
    </Card>
  );
}
