"use client";

import { useState, type ReactNode } from "react";
import { CircleAlert, CircleCheck, Info } from "lucide-react";
import { Button, Textarea } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import {
  ANSWER_KEYS,
  answerStateReview,
  offeredAnswers,
  refusalKey,
  sceneReview,
  sentenceKey,
  sentenceValues,
  supersedesFor,
  isRestaging,
  isUnchecked,
  type NameOf,
  type StateReviewResult,
} from "@/lib/rc3/stateReview";
import type { Rc3StateAnswerKind, Rc3StateReviewItem, Rc3StateValidation } from "../../services/firestore/types";

/** What the answer route needs besides the item: the direction as the page loaded it. */
export interface StateReviewContext {
  projectId: string;
  runId: string;
  directionId: string;
  directionDigest: string;
}

function ItemSentence({ item, name }: { item: Rc3StateReviewItem; name: NameOf }) {
  const { t } = useLanguage();
  const values = sentenceValues(item, name, t);
  const sentence = interpolate(t(sentenceKey(item)), values);
  return (
    <p className="text-[13px] leading-relaxed text-ink" data-testid={`review-sentence-${item.id}`}>
      {item.shot ? (
        <>
          <span className="font-mono text-[12px] text-ink-subtle">{interpolate(t("rc3_state_review_shot"), { shot: item.shot })}</span>{" "}
        </>
      ) : null}
      {sentence}
    </p>
  );
}

/** The rule codes and the engine's own message, folded (U-E4-5: technical details never lead). */
function Details({ item }: { item: Rc3StateReviewItem }) {
  const { t } = useLanguage();
  return (
    <details className="text-[11px] text-ink-subtle" data-testid={`review-details-${item.id}`}>
      <summary className="cursor-pointer select-none">{t("rc3_state_review_details")}</summary>
      <div className="mt-1 space-y-0.5 pl-3 font-mono">
        <div>{item.rules.join(", ")}</div>
        {item.message ? <div className="font-sans">{item.message}</div> : null}
      </div>
    </details>
  );
}

function AnswerForm({
  item,
  offers,
  context,
  sceneId,
  onDone,
}: {
  item: Rc3StateReviewItem;
  offers: Rc3StateAnswerKind[];
  context: StateReviewContext;
  sceneId: string;
  onDone: (result: StateReviewResult) => void;
}) {
  const { t } = useLanguage();
  const [answer, setAnswer] = useState<Rc3StateAnswerKind | null>(null);
  const [reason, setReason] = useState("");
  const [sending, setSending] = useState(false);
  const [refused, setRefused] = useState<TranslationKey | null>(null);
  const ready = answer !== null && reason.trim().length > 0 && !sending;
  const send = async () => {
    if (!answer || !reason.trim()) return;
    setSending(true);
    setRefused(null);
    try {
      const result = await answerStateReview({
        ...context,
        sceneId,
        itemId: item.id,
        answer,
        reason: reason.trim(),
        supersedes: supersedesFor(item),
      });
      onDone(result);
    } catch (error) {
      setRefused(refusalKey(error));
    } finally {
      setSending(false);
    }
  };
  return (
    <div className="space-y-2" data-testid={`review-form-${item.id}`}>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label={t("rc3_state_review_choose")}>
        {offers.map((offer) => (
          <Button
            key={offer}
            size="sm"
            variant={answer === offer ? "secondary" : "subtle"}
            aria-pressed={answer === offer}
            onClick={() => setAnswer(offer)}
            data-testid={`review-answer-${item.id}-${offer}`}
          >
            {t(ANSWER_KEYS[offer])}
          </Button>
        ))}
      </div>
      {answer === "restage" && <p className="text-[12px] text-ink-muted">{t("rc3_state_review_restage_note")}</p>}
      <Textarea
        rows={2}
        maxLength={500}
        value={reason}
        onChange={(event) => setReason(event.target.value)}
        aria-label={t("rc3_state_review_reason")}
        placeholder={t("rc3_state_review_reason_placeholder")}
        data-testid={`review-reason-${item.id}`}
      />
      <div className="flex items-center gap-3">
        <Button size="sm" variant="secondary" disabled={!ready} onClick={send} data-testid={`review-send-${item.id}`}>
          {sending ? t("rc3_state_review_sending") : t("rc3_state_review_send")}
        </Button>
        {refused && (
          <span className="text-[12px] text-status-failed" role="alert" data-testid={`review-refused-${item.id}`}>
            {t(refused)}
          </span>
        )}
      </div>
    </div>
  );
}

function ItemRow({
  item,
  name,
  offers,
  context,
  sceneId,
  onDone,
}: {
  item: Rc3StateReviewItem;
  name: NameOf;
  offers: Rc3StateAnswerKind[];
  context?: StateReviewContext;
  sceneId: string;
  onDone: (result: StateReviewResult) => void;
}) {
  const { t } = useLanguage();
  const [changing, setChanging] = useState(false);
  const owned = item.answer && !item.demoted ? item.answer : null;
  const canAnswer = Boolean(context) && offers.length > 0;
  const formOpen = canAnswer && ((item.open && !item.demoted && !isRestaging(item)) || changing);
  return (
    <li className="space-y-1.5 rounded-xl border border-line bg-white/[0.02] px-3 py-2.5" data-testid={`review-item-${item.id}`}>
      <ItemSentence item={item} name={name} />
      {owned && (
        <p className="text-[12px] text-ink-muted" data-testid={`review-answered-${item.id}`}>
          {interpolate(t("rc3_state_review_answered"), { answer: t(ANSWER_KEYS[owned.answer]), reason: owned.reason })}
          {owned.stale ? ` ${t("rc3_state_review_answer_stale")}` : ""}
        </p>
      )}
      {isRestaging(item) && <p className="text-[12px] text-ink-muted">{t("rc3_state_review_restage_note")}</p>}
      {item.demoted && <p className="text-[12px] text-ink-muted">{t("rc3_state_review_note_demoted")}</p>}
      <Details item={item} />
      {formOpen && context ? (
        <AnswerForm
          item={item}
          offers={offers}
          context={context}
          sceneId={sceneId}
          onDone={(result) => {
            setChanging(false);
            onDone(result);
          }}
        />
      ) : canAnswer && !formOpen ? (
        <Button size="sm" variant="ghost" onClick={() => setChanging(true)} data-testid={`review-change-${item.id}`}>
          {owned ? t("rc3_state_review_change") : t("rc3_state_review_answer_note")}
        </Button>
      ) : null}
    </li>
  );
}

function ItemList({ title, testId, children }: { title: string; testId: string; children: ReactNode }) {
  return (
    <div className="space-y-1.5" data-testid={testId}>
      <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">{title}</div>
      <ul className="space-y-1.5">{children}</ul>
    </div>
  );
}

/**
 * RC4 E4a: a v4 scene's continuity review (U-E4-2): its status, the changes waiting for the owner's answer, the
 * answered ones and the notes that do not block (S1). Answers go to the owner-only route; the direction's Firestore
 * listener brings the re-evaluated scene back.
 */
export function StateReviewBlock({
  sceneId,
  validation,
  name,
  context,
}: {
  sceneId: string;
  validation: Rc3StateValidation;
  name: NameOf;
  context?: StateReviewContext;
}) {
  const { t } = useLanguage();
  const review = useRc3Config()?.stateReview;
  const parts = sceneReview(validation);
  const [result, setResult] = useState<StateReviewResult | null>(null);
  const offers = (item: Rc3StateReviewItem) => offeredAnswers(item, review);
  const row = (item: Rc3StateReviewItem) => (
    <ItemRow key={item.id} item={item} name={name} offers={offers(item)} context={context} sceneId={sceneId} onDone={setResult} />
  );
  const status = parts.unchecked
    ? { key: "rc3_state_review_status_unchecked" as TranslationKey, icon: CircleAlert, tone: "text-status-failed" }
    : parts.open.length > 0
      ? { key: "rc3_state_review_status_open" as TranslationKey, icon: CircleAlert, tone: "text-status-draft" }
      : parts.restaging.length > 0
        ? { key: "rc3_state_review_status_restage" as TranslationKey, icon: Info, tone: "text-ink-muted" }
        : { key: "rc3_state_review_status_clear" as TranslationKey, icon: CircleCheck, tone: "text-status-completed" };
  const StatusIcon = status.icon;
  const others = (result?.changedScenes ?? []).filter((s) => s !== sceneId);
  return (
    <div className="space-y-2.5" data-testid={`review-${sceneId}`} data-status={validation.status}>
      <p className={`flex items-center gap-2 text-small font-medium ${status.tone}`} data-testid={`review-status-${sceneId}`}>
        <StatusIcon aria-hidden className="size-4 shrink-0" />
        {interpolate(t(status.key), { count: String(parts.open.length) })}
      </p>
      {parts.uncheckedItems.length > 0 && (
        <ul className="space-y-1.5" data-testid={`review-unchecked-${sceneId}`}>
          {parts.uncheckedItems.map(row)}
        </ul>
      )}
      {parts.repairRefused && <p className="text-[12px] text-ink-muted">{t("rc3_state_review_repair_refused")}</p>}
      {review && !review.enabled && parts.open.length > 0 && (
        <p className="flex items-center gap-1.5 text-[12px] text-ink-muted" data-testid={`review-off-${sceneId}`}>
          <Info aria-hidden className="size-3.5 shrink-0" />
          {t("rc3_state_review_refused_off")}
        </p>
      )}
      {result && (others.length > 0 || (result.newItems ?? []).length > 0 || (result.staleAnswers ?? []).length > 0) && (
        <ul className="space-y-0.5 text-[12px] text-ink-muted" data-testid={`review-result-${sceneId}`}>
          {others.length > 0 && <li>{interpolate(t("rc3_state_review_result_changed"), { scenes: others.join(", ") })}</li>}
          {(result.newItems ?? []).length > 0 && (
            <li>{interpolate(t("rc3_state_review_result_new"), { count: String((result.newItems ?? []).length) })}</li>
          )}
          {(result.staleAnswers ?? []).length > 0 && (
            <li>{interpolate(t("rc3_state_review_result_stale"), { count: String((result.staleAnswers ?? []).length) })}</li>
          )}
        </ul>
      )}
      {parts.open.length > 0 && (
        <ItemList title={t("rc3_state_review_open_title")} testId={`review-open-${sceneId}`}>
          {parts.open.map(row)}
        </ItemList>
      )}
      {parts.restaging.length + parts.answered.length > 0 && (
        <ItemList title={t("rc3_state_review_answered_title")} testId={`review-closed-${sceneId}`}>
          {[...parts.restaging, ...parts.answered].map(row)}
        </ItemList>
      )}
      {parts.notes.length > 0 && (
        <ItemList title={t("rc3_state_review_notes_title")} testId={`review-notes-${sceneId}`}>
          {parts.notes.map(row)}
        </ItemList>
      )}
    </div>
  );
}
