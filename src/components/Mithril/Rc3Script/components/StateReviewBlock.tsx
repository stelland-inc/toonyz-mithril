"use client";

import { useState, type ReactNode } from "react";
import { Check, ChevronRight, RotateCcw, Undo2, type LucideIcon } from "lucide-react";
import { Badge, Button, Collapse, Field, StatusBadge, Textarea, cn, type ProjectStatus } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import {
  ANSWER_KEYS,
  answerStateReview,
  helpKey,
  isRestaging,
  offeredAnswers,
  refusalKey,
  sceneReview,
  sentenceKey,
  sentenceValues,
  shotLabel,
  supersedesFor,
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

const ANSWER_ICONS: Record<Rc3StateAnswerKind, LucideIcon> = {
  keep_inherited: Undo2,
  accept_staged: Check,
  restage: RotateCcw,
};

/** The thin edge that says an item's state at a glance: to check, decided, a note, or not checked. */
type Tone = "open" | "decided" | "note" | "unchecked";
const ACCENT: Record<Tone, string> = {
  open: "before:bg-status-draft",
  decided: "before:bg-status-completed",
  note: "before:bg-white/15",
  unchecked: "before:bg-status-failed",
};

function ShotChip({ shot }: { shot: string }) {
  const { t } = useLanguage();
  return (
    <Badge tone="outline" className="h-5 shrink-0 px-2 text-micro">
      {interpolate(t("rc3_state_review_shot"), { shot: shotLabel(shot) })}
    </Badge>
  );
}

function ItemSentence({ item, name }: { item: Rc3StateReviewItem; name: NameOf }) {
  const { t } = useLanguage();
  const sentence = interpolate(t(sentenceKey(item)), sentenceValues(item, name, t));
  return (
    <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-body leading-relaxed text-ink" data-testid={`review-sentence-${item.id}`}>
      {item.shot ? (
        <>
          <ShotChip shot={item.shot} />{" "}
        </>
      ) : null}
      <span className="min-w-0">{sentence}</span>
    </p>
  );
}

/** The rule codes and the engine's own message, folded (U-E4-5: technical details never lead). */
function TechnicalDetails({ item }: { item: Rc3StateReviewItem }) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  return (
    <div data-testid={`review-details-${item.id}`}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1 rounded-md text-small text-ink-subtle transition-colors duration-200 hover:text-ink-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70"
      >
        <ChevronRight aria-hidden className={cn("size-3 transition-transform duration-200 ease-out-expo", open && "rotate-90")} />
        {t("rc3_state_review_details")}
      </button>
      <Collapse open={open}>
        <div className="mt-1.5 space-y-0.5 border-l border-line pl-3 text-small text-ink-subtle">
          <div className="font-label">{item.rules.join(", ")}</div>
          {item.message ? <div>{item.message}</div> : null}
        </div>
      </Collapse>
    </div>
  );
}

/** The answers as option cards: what each one does, and which one is chosen (radio semantics). */
function Choices({
  item,
  offers,
  value,
  onChange,
}: {
  item: Rc3StateReviewItem;
  offers: Rc3StateAnswerKind[];
  value: Rc3StateAnswerKind | null;
  onChange: (answer: Rc3StateAnswerKind) => void;
}) {
  const { t } = useLanguage();
  return (
    <div
      role="radiogroup"
      aria-label={t("rc3_state_review_choose")}
      className={cn("grid gap-2", offers.length >= 3 ? "sm:grid-cols-3" : "sm:grid-cols-2")}
    >
      {offers.map((offer) => {
        const Icon = ANSWER_ICONS[offer];
        const chosen = value === offer;
        return (
          <button
            key={offer}
            type="button"
            role="radio"
            aria-checked={chosen}
            onClick={() => onChange(offer)}
            data-testid={`review-answer-${item.id}-${offer}`}
            className={cn(
              "group relative flex min-h-[3.5rem] items-start gap-3 rounded-xl border p-3 text-left transition-colors duration-200 ease-out-expo",
              "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70",
              chosen
                ? "border-brand-strong/60 bg-brand-soft ring-1 ring-brand-strong/30"
                : "border-line bg-white/[0.02] hover:border-line-strong hover:bg-white/[0.04]"
            )}
          >
            <span
              aria-hidden
              className={cn(
                "mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full transition-colors duration-200",
                chosen ? "bg-brand text-white" : "bg-white/[0.06] text-ink-muted group-hover:text-ink"
              )}
            >
              {chosen ? <Check className="size-3.5" /> : <Icon className="size-3.5" />}
            </span>
            <span className="min-w-0 space-y-0.5">
              <span className="block text-small font-medium text-ink">{t(ANSWER_KEYS[offer])}</span>
              <span className="block text-small leading-snug text-ink-muted">{t(helpKey(offer, item))}</span>
            </span>
          </button>
        );
      })}
    </div>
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
    <div className="space-y-3" data-testid={`review-form-${item.id}`}>
      <Choices item={item} offers={offers} value={answer} onChange={setAnswer} />
      <Collapse open={answer !== null}>
        <div className="space-y-3 pt-1" data-testid={`review-reason-box-${item.id}`}>
          <Field label={t("rc3_state_review_reason")} id={`review-reason-${sceneId}-${item.id}`}>
            <Textarea
              autoGrow
              rows={1}
              maxRows={5}
              maxLength={500}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder={t("rc3_state_review_reason_placeholder")}
              data-testid={`review-reason-${item.id}`}
            />
          </Field>
          <div className="flex flex-wrap items-center gap-3">
            <Button size="sm" variant="secondary" disabled={!ready} onClick={send} data-testid={`review-send-${item.id}`}>
              {sending ? t("rc3_state_review_sending") : t("rc3_state_review_send")}
            </Button>
            {refused && (
              <span className="text-small text-status-failed" role="alert" data-testid={`review-refused-${item.id}`}>
                {t(refused)}
              </span>
            )}
          </div>
        </div>
      </Collapse>
    </div>
  );
}

function ItemCard({
  item,
  tone,
  name,
  offers,
  context,
  sceneId,
  onDone,
}: {
  item: Rc3StateReviewItem;
  tone: Tone;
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
  const asking = canAnswer && item.open && !item.demoted && !isRestaging(item);
  return (
    <li
      className={cn(
        "relative space-y-3 overflow-hidden rounded-2xl border border-line bg-surface-raised/60 p-4 pl-5 shadow-card",
        "before:absolute before:inset-y-0 before:left-0 before:w-[3px]",
        ACCENT[tone]
      )}
      data-testid={`review-item-${item.id}`}
      data-tone={tone}
    >
      <ItemSentence item={item} name={name} />
      {owned && (
        <p className="text-small text-ink-muted" data-testid={`review-answered-${item.id}`}>
          {interpolate(t("rc3_state_review_answered"), { answer: t(ANSWER_KEYS[owned.answer]), reason: owned.reason })}
          {owned.stale ? <span className="mt-0.5 block text-status-draft">{t("rc3_state_review_answer_stale")}</span> : null}
        </p>
      )}
      {isRestaging(item) && <p className="text-small text-ink-muted">{t("rc3_state_review_help_restage")}</p>}
      {item.demoted && <p className="text-small text-ink-muted">{t("rc3_state_review_note_demoted")}</p>}
      {asking && context ? (
        <AnswerForm item={item} offers={offers} context={context} sceneId={sceneId} onDone={onDone} />
      ) : canAnswer ? (
        <>
          {!changing && (
            <Button size="sm" variant="link" onClick={() => setChanging(true)} data-testid={`review-change-${item.id}`}>
              {owned ? t("rc3_state_review_change") : t("rc3_state_review_answer_note")}
            </Button>
          )}
          <Collapse open={changing}>
            {changing && context ? (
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
            ) : null}
          </Collapse>
        </>
      ) : null}
      <TechnicalDetails item={item} />
    </li>
  );
}

function Group({ title, testId, children }: { title?: string; testId: string; children: ReactNode }) {
  return (
    <div className="space-y-2" data-testid={testId}>
      {title ? <h6 className="text-small font-medium text-ink-muted">{title}</h6> : null}
      <ul className="space-y-2.5">{children}</ul>
    </div>
  );
}

/**
 * RC4 E4a: a v4 scene's continuity review (U-E4-2), on the design system's pieces: a status badge, each change as a
 * card in plain words, the answers as option cards that say what they do, a reason that opens once a choice is made,
 * decided changes folded to one line, and notes that do not block (S1). Answers go to the owner-only route; the
 * direction's Firestore listener brings the re-evaluated scene back.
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
  function renderCard(item: Rc3StateReviewItem, tone: Tone) {
    return (
      <ItemCard
        key={item.id}
        item={item}
        tone={tone}
        name={name}
        offers={offeredAnswers(item, review)}
        context={context}
        sceneId={sceneId}
        onDone={setResult}
      />
    );
  }
  const status: { badge: ProjectStatus; label: string; line?: string } = parts.unchecked
    ? { badge: "failed", label: t("rc3_state_review_badge_unchecked"), line: t("rc3_state_review_status_unchecked") }
    : parts.open.length > 0
      ? { badge: "draft", label: interpolate(t("rc3_state_review_status_open"), { count: String(parts.open.length) }) }
      : parts.restaging.length > 0
        ? { badge: "info", label: t("rc3_state_review_status_restage") }
        : { badge: "completed", label: t("rc3_state_review_status_clear") };
  const others = (result?.changedScenes ?? []).filter((s) => s !== sceneId);
  const newCount = (result?.newItems ?? []).length;
  const staleCount = (result?.staleAnswers ?? []).length;
  const hasResult = Boolean(result) && (others.length > 0 || newCount > 0 || staleCount > 0);
  return (
    <section className="space-y-3" data-testid={`review-${sceneId}`} data-status={validation.status}>
      <div className="space-y-1.5">
        <StatusBadge status={status.badge} data-testid={`review-status-${sceneId}`}>
          {status.label}
        </StatusBadge>
        {status.line && <p className="text-small text-ink-muted">{status.line}</p>}
        {parts.repairRefused && <p className="text-small text-ink-muted">{t("rc3_state_review_repair_refused")}</p>}
        {review && !review.enabled && parts.open.length > 0 && (
          <p className="text-small text-ink-muted" data-testid={`review-off-${sceneId}`}>
            {t("rc3_state_review_refused_off")}
          </p>
        )}
      </div>
      <Collapse open={hasResult}>
        <ul className="space-y-0.5 rounded-xl bg-brand-soft px-3 py-2 text-small text-ink" data-testid={`review-result-${sceneId}`}>
          {others.length > 0 && <li>{interpolate(t("rc3_state_review_result_changed"), { scenes: others.join(", ") })}</li>}
          {newCount > 0 && <li>{interpolate(t("rc3_state_review_result_new"), { count: String(newCount) })}</li>}
          {staleCount > 0 && <li>{interpolate(t("rc3_state_review_result_stale"), { count: String(staleCount) })}</li>}
        </ul>
      </Collapse>
      {parts.uncheckedItems.length > 0 && (
        <Group testId={`review-unchecked-${sceneId}`}>{parts.uncheckedItems.map((i) => renderCard(i, "unchecked"))}</Group>
      )}
      {parts.open.length > 0 && (
        <Group title={t("rc3_state_review_open_title")} testId={`review-open-${sceneId}`}>
          {parts.open.map((i) => renderCard(i, "open"))}
        </Group>
      )}
      {parts.restaging.length + parts.answered.length > 0 && (
        <Group title={t("rc3_state_review_answered_title")} testId={`review-closed-${sceneId}`}>
          {[...parts.restaging, ...parts.answered].map((i) => renderCard(i, "decided"))}
        </Group>
      )}
      {parts.notes.length > 0 && (
        <Group title={t("rc3_state_review_notes_title")} testId={`review-notes-${sceneId}`}>
          {parts.notes.map((i) => renderCard(i, "note"))}
        </Group>
      )}
    </section>
  );
}
