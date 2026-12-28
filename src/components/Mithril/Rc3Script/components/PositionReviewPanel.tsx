"use client";

import { useState, type ReactNode } from "react";
import { Badge, Button, Collapse, Field, NativeSelect, Spinner, StatusBadge, Textarea, cn, type ProjectStatus } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import {
  QUESTION_KEYS,
  answerPosition,
  isPositionChanged,
  directionText,
  otherChoices,
  otherTargets,
  positionRefusalKey,
  fullText,
  positionText,
  questionGroups,
  sameValue,
  sideAnswer,
  wholePlace,
  uncheckedText,
  type PositionAnswer,
  type PositionIds,
  type PositionQuestion,
  type PositionSource,
  type PositionState,
  type PositionTarget,
} from "@/lib/rc3/positionReview";
import type { PositionReviewRead } from "../hooks/usePositionReview";
import { shotLabel } from "../utils/shotLabels";
import { SceneRestageSection } from "./SceneRestageSection";

const SOURCE_KEYS: Record<PositionSource, TranslationKey> = {
  direction: "rc4_positions_from_direction",
  staging: "rc4_positions_from_staging",
  before: "rc4_positions_from_before",
  after: "rc4_positions_from_after",
};
const STATES: Record<PositionState, { badge: ProjectStatus; label: TranslationKey; line?: TranslationKey }> = {
  open: { badge: "draft", label: "rc4_positions_state_open" },
  postponed: { badge: "draft", label: "rc4_positions_state_postponed" },
  outdated: { badge: "draft", label: "rc4_positions_state_outdated", line: "rc4_positions_state_outdated_line" },
  waiting: { badge: "info", label: "rc4_positions_state_waiting", line: "rc4_positions_state_waiting_line" },
  settled: { badge: "completed", label: "rc4_positions_state_settled" },
};
const TARGET_KEYS: Record<PositionTarget, TranslationKey> = {
  staging: "rc4_positions_fix_staging",
  direction: "rc4_positions_fix_direction",
};
const OTHER = "other";
const SAME = "both_fit";
const BOTH: PositionTarget[] = ["staging", "direction"];

function momentText(t: (key: TranslationKey) => string, moment: { shotId: string; when: "start" | "end" }): string {
  return interpolate(t(moment.when === "start" ? "rc4_positions_at_start" : "rc4_positions_at_end"), { shot: shotLabel(t, moment.shotId) });
}

function Choice({ name, value, chosen, onPick, title, note, whole, testId }: {
  name: string;
  value: string;
  chosen: boolean;
  onPick: (value: string) => void;
  title: string;
  note?: string;
  /** The whole description of what `title` calls by a short name. */
  whole?: string;
  testId: string;
}) {
  return (
    <label
      className={cn(
        "flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition-colors duration-200 ease-out-expo focus-within:ring-2 focus-within:ring-brand-strong/70",
        chosen ? "border-brand-strong/60 bg-brand-soft" : "border-line bg-white/[0.02] hover:border-line-strong"
      )}
    >
      <input type="radio" name={name} value={value} checked={chosen} onChange={() => onPick(value)} className="mt-1 size-4 shrink-0 accent-brand" data-testid={testId} />
      <span className="min-w-0 space-y-0.5">
        <span className="block text-sm font-medium text-ink">{title}</span>
        {whole && <span className="block text-[13px] leading-snug text-ink-muted">{whole}</span>}
        {note && <span className="block text-[13px] leading-snug text-ink-muted">{note}</span>}
      </span>
    </label>
  );
}

/** What is right, then which part to correct. Nothing is picked beforehand: neither side is the right one by itself. */
function AnswerForm({ question, refused, onSend }: {
  question: PositionQuestion;
  /** Kept by the card: this form starts over when the question changed, which is just when the reason must stay. */
  refused: TranslationKey | null;
  onSend: (answer: PositionAnswer) => Promise<void>;
}) {
  const { t } = useLanguage();
  const [picked, setPicked] = useState<string | null>(null);
  const [other, setOther] = useState("");
  const [words, setWords] = useState("");
  const [target, setTarget] = useState<PositionTarget | null>(null);
  const [sending, setSending] = useState(false);
  const others = otherChoices(question);
  const option = question.options.find((o) => o.id === picked);
  const listed = picked === OTHER && other !== "" ? others[Number(other)] : undefined;
  const targets: PositionTarget[] = option ? option.targets : picked !== OTHER ? [] : listed !== undefined ? otherTargets(question) : BOTH;
  const fix = target && targets.includes(target) ? target : targets.length === 1 ? targets[0] : null;
  const told = words.trim();
  const ready = picked === SAME || (Boolean(fix) && (Boolean(option) || listed !== undefined || told.length > 0));

  const send = async (answer: PositionAnswer) => {
    setSending(true);
    await onSend(answer);
    setSending(false);
  };
  const decide = () => {
    if (picked === SAME) return send({ choice: "both_fit" });
    if (option) return send({ choice: "value", value: option.value, target: fix }); // words typed under "something else" are not meant
    return send(listed !== undefined ? { choice: "value", value: listed, words: told, target: fix } : { choice: "words", words: told, target: fix });
  };
  const pick = (value: string) => {
    setPicked(value);
    setTarget(null);
  };
  return (
    <div className="space-y-3" data-testid={`position-form-${question.id}`}>
      <fieldset className="space-y-2">
        <legend className="mb-2 text-[13px] font-medium text-ink-muted">{t("rc4_positions_choose")}</legend>
        {question.options.map((o, index) => (
          <Choice
            key={o.id}
            name={`position-${question.id}`}
            value={o.id}
            chosen={picked === o.id}
            onPick={pick}
            title={`${String.fromCharCode(65 + index)}. ${positionText(t, question.what, o.value)}`}
            note={interpolate(t("rc4_positions_told_by"), { sources: o.from.map((s) => t(SOURCE_KEYS[s])).join(", ") })}
            whole={wholePlace(o.value)}
            testId={`position-option-${question.id}-${index}`}
          />
        ))}
        <Choice name={`position-${question.id}`} value={SAME} chosen={picked === SAME} onPick={pick} title={t("rc4_positions_both_fit")} note={t("rc4_positions_both_fit_note")} testId={`position-same-${question.id}`} />
        <Choice name={`position-${question.id}`} value={OTHER} chosen={picked === OTHER} onPick={pick} title={t("rc4_positions_other")} note={t("rc4_positions_other_note")} testId={`position-other-${question.id}`} />
      </fieldset>
      <Collapse open={picked === OTHER}>
        <div className="space-y-3 pt-1">
          {others.length > 0 && (
            <Field label={t("rc4_positions_other_list")} id={`position-list-${question.id}`}>
              <NativeSelect value={other} onChange={(event) => setOther(event.target.value)} data-testid={`position-list-${question.id}`}>
                <option value="">{t("rc4_positions_other_none")}</option>
                {others.map((value, index) => (
                  <option key={index} value={String(index)}>
                    {fullText(t, question.what, value)}
                  </option>
                ))}
              </NativeSelect>
            </Field>
          )}
          <Field label={t("rc4_positions_words")} id={`position-words-${question.id}`}>
            <Textarea autoGrow rows={2} maxRows={6} maxLength={500} value={words} onChange={(event) => setWords(event.target.value)} data-testid={`position-words-${question.id}`} />
          </Field>
        </div>
      </Collapse>
      {targets.length === 1 && <p className="text-[13px] text-ink-muted">{t(TARGET_KEYS[targets[0]])}</p>}
      {targets.length > 1 && (
        <fieldset className="space-y-2" data-testid={`position-target-${question.id}`}>
          <legend className="mb-2 text-[13px] font-medium text-ink-muted">{t("rc4_positions_which")}</legend>
          {targets.map((part) => (
            <Choice key={part} name={`position-target-${question.id}`} value={part} chosen={fix === part} onPick={() => setTarget(part)} title={t(TARGET_KEYS[part])} testId={`position-target-${question.id}-${part}`} />
          ))}
        </fieldset>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button size="sm" variant="secondary" disabled={!ready || sending} onClick={() => void decide()} data-testid={`position-send-${question.id}`}>
          {t(sending ? "rc3_state_review_sending" : "rc4_positions_send")}
        </Button>
        {question.state !== "postponed" && (
          <Button size="sm" variant="link" disabled={sending} onClick={() => void send({ choice: "later" })} data-testid={`position-later-${question.id}`}>
            {t("rc4_positions_later")}
          </Button>
        )}
        {refused && (
          <span role="alert" className="text-[13px] text-status-failed">
            {t(refused)}
          </span>
        )}
      </div>
    </div>
  );
}

function Side({ title, value, children }: { title: string; value: string; children?: ReactNode }) {
  return (
    <div className="min-w-0 space-y-1 rounded-xl border border-line bg-white/[0.02] px-3.5 py-3">
      <p className="text-xs font-medium text-ink-muted">{title}</p>
      <p className="text-sm font-medium text-ink">{value}</p>
      {children}
    </div>
  );
}

function QuestionCard({ question, nameOf, onSend, onOpenShot }: {
  question: PositionQuestion;
  nameOf: (id: string) => string;
  onSend: (answer: PositionAnswer) => Promise<TranslationKey | null>;
  onOpenShot: (shotId: string) => void;
}) {
  const { t } = useLanguage();
  const [changing, setChanging] = useState(false);
  const [refused, setRefused] = useState<TranslationKey | null>(null);
  const state = STATES[question.state];
  const decision = question.decision;
  const answered = question.state === "waiting" || question.state === "settled";
  const last = question.moments[question.moments.length - 1];
  const where = momentText(t, question);
  const script = question.script.some((line) => line.names) ? question.script.filter((line) => line.names) : question.script;
  const text = (value: PositionQuestion["staging"]["value"]) => positionText(t, question.what, value);
  return (
    <li className="space-y-4 rounded-2xl border border-line bg-surface-raised/60 p-4 sm:p-5" data-testid={`position-${question.id}`} data-state={question.state}>
      <div className="space-y-1.5">
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={state.badge}>{t(state.label)}</StatusBadge>
          <button type="button" onClick={() => onOpenShot(question.shotId)} className="inline-flex min-h-6 items-center rounded text-xs font-medium text-brand-strong outline-none hover:underline focus-visible:ring-2 focus-visible:ring-brand-strong/60">
            {question.moments.length > 1 ? interpolate(t("rc4_positions_until"), { from: where, to: momentText(t, last) }) : where}
          </button>
        </div>
        <h4 className="text-base font-semibold leading-snug text-ink">
          {interpolate(t(QUESTION_KEYS[question.what]), { who: question.label || nameOf(question.who) })}
        </h4>
        {question.outOfLine && (
          <p className="text-[13px] leading-relaxed text-ink-muted" data-testid={`position-alone-${question.id}`}>
            {t(question.outOfLine === "direction" ? "rc4_positions_alone_direction" : "rc4_positions_alone_staging")}
          </p>
        )}
        {state.line && <p className="text-[13px] leading-relaxed text-ink-muted">{t(state.line)}</p>}
      </div>
      <div className="grid gap-2.5 sm:grid-cols-2">
        <Side title={t("rc4_positions_from_direction")} value={directionText(t, question)}>
          {question.direction.words.map((line) => (
            <p key={line} className="text-[13px] leading-relaxed text-ink-muted">“{line}”</p>
          ))}
        </Side>
        <Side title={t("rc4_positions_from_staging")} value={text(question.staging.value)}>
          {wholePlace(question.staging.value) && <p className="text-[13px] leading-relaxed text-ink-muted">{wholePlace(question.staging.value)}</p>}
          {question.nearby.map((near) => (
            <p key={`${near.at}-${near.shotId}-${near.when}`} className="text-[13px] leading-relaxed text-ink-muted">
              {interpolate(t(near.at === "before" ? "rc4_positions_near_before" : "rc4_positions_near_after"), { moment: momentText(t, near), value: fullText(t, question.what, near.value) })}
              {near.said && !sameValue(near.said, near.value) && ` · ${interpolate(t("rc4_positions_near_said"), { value: text(near.said) })}`}
            </p>
          ))}
        </Side>
      </div>
      <div className="space-y-1">
        <p className="text-xs font-medium text-ink-muted">{t("rc4_positions_script")}</p>
        {script.length > 0 ? (
          script.map((line) => <p key={line.beatId} className="text-[13px] leading-relaxed text-ink">{line.text}</p>)
        ) : (
          <p className="text-[13px] text-ink-muted">{t("rc4_positions_script_silent")}</p>
        )}
      </div>
      {answered && decision && (
        <p className="rounded-xl bg-white/[0.03] px-3.5 py-2.5 text-sm text-ink" data-testid={`position-answer-${question.id}`}>
          {decision.choice === "both_fit"
            ? t("rc4_positions_both_fit")
            : interpolate(t("rc4_positions_your_answer"), {
                answer: [decision.choice === "value" ? fullText(t, question.what, decision.value) : "", decision.words].filter(Boolean).join(" · "),
                fix: decision.target && question.state === "waiting" ? t(TARGET_KEYS[decision.target]) : "", // settled: it is corrected
              })}
        </p>
      )}
      {answered && !changing ? (
        <Button size="sm" variant="link" onClick={() => setChanging(true)} data-testid={`position-change-${question.id}`}>
          {t("rc3_state_review_change")}
        </Button>
      ) : (
        <AnswerForm
          key={`${question.basis}-${decision?.decisionId ?? ""}`}
          question={question}
          refused={refused}
          onSend={async (answer) => {
            setRefused(null);
            const problem = await onSend(answer);
            setRefused(problem);
            if (!problem) setChanging(false);
          }}
        />
      )}
    </li>
  );
}

const SIDES: Array<{ side: PositionTarget; label: TranslationKey; note: TranslationKey }> = [
  { side: "direction", label: "rc4_positions_group_direction", note: "rc4_positions_group_direction_note" },
  { side: "staging", label: "rc4_positions_group_staging", note: "rc4_positions_group_staging_note" },
];

/** Differences that go together: one answer for all of them, or each on its own. Nothing is picked beforehand. */
function GroupCard({ questions, nameOf, onSendAll, children }: {
  questions: PositionQuestion[];
  nameOf: (id: string) => string;
  onSendAll: (side: PositionTarget) => Promise<TranslationKey | null>;
  children: ReactNode;
}) {
  const { t } = useLanguage();
  const [side, setSide] = useState<PositionTarget | null>(null);
  const [sending, setSending] = useState(false);
  const [refused, setRefused] = useState<TranslationKey | null>(null);
  const first = questions[0];
  const unanswered = questions.some((q) => q.state !== "waiting" && q.state !== "settled");
  const sides = SIDES.filter((s) => questions.every((q) => sideAnswer(q, s.side)));
  return (
    <li className="space-y-4 rounded-2xl border border-line-strong bg-surface-raised/40 p-4 sm:p-5" data-testid={`position-group-${first.id}`}>
      <div className="space-y-1.5">
        <h4 className="text-base font-semibold leading-snug text-ink">{interpolate(t("rc4_positions_group_title"), { count: String(questions.length) })}</h4>
        <p className="text-[13px] leading-relaxed text-ink-muted">{t("rc4_positions_group_line")}</p>
      </div>
      <ul className="space-y-2">
        {questions.map((q) => (
          <li key={q.id} className="space-y-0.5 text-sm text-ink">
            <p className="font-medium">
              {momentText(t, q)} · {interpolate(t(QUESTION_KEYS[q.what]), { who: q.label || nameOf(q.who) })}
            </p>
            <p className="text-[13px] text-ink-muted">
              {interpolate(t("rc4_positions_group_row"), { direction: directionText(t, q), staging: fullText(t, q.what, q.staging.value) })}
            </p>
          </li>
        ))}
      </ul>
      {unanswered && sides.length > 0 && (
        <div className="space-y-3">
          <fieldset className="space-y-2">
            <legend className="mb-2 text-[13px] font-medium text-ink-muted">{t("rc4_positions_choose")}</legend>
            {sides.map((s) => (
              <Choice key={s.side} name={`position-group-${first.id}`} value={s.side} chosen={side === s.side} onPick={() => setSide(s.side)} title={t(s.label)} note={t(s.note)} testId={`position-group-${first.id}-${s.side}`} />
            ))}
          </fieldset>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              size="sm"
              variant="secondary"
              disabled={!side || sending}
              data-testid={`position-group-send-${first.id}`}
              onClick={async () => {
                if (!side) return;
                setSending(true);
                setRefused(null);
                setRefused(await onSendAll(side));
                setSending(false);
              }}
            >
              {t(sending ? "rc3_state_review_sending" : "rc4_positions_send")}
            </Button>
            {refused && <span role="alert" className="text-[13px] text-status-failed">{t(refused)}</span>}
          </div>
        </div>
      )}
      <details>
        <summary className="cursor-pointer text-sm font-medium text-ink-muted">{t("rc4_positions_group_each")}</summary>
        <ul className="mt-3 space-y-4">{children}</ul>
      </details>
    </li>
  );
}

/**
 * Stage 4A: where the direction and the scene blocking place people and doors differently, one card per thing. A card shows what
 * each side says and the script's own lines; the producer says what is right. An answer is kept and corrects nothing by itself:
 * with stage 4B on, the scenes it is waiting for can be made again from here.
 */
export function PositionReviewPanel({ ids, read, nameOf, onOpenShot }: {
  ids: PositionIds;
  read: PositionReviewRead;
  nameOf: (id: string) => string;
  onOpenShot: (shotId: string) => void;
}) {
  const { t } = useLanguage();
  const { review, failed, setReview, reload } = read;
  const [changed, setChanged] = useState(false); // said here: the card it was about may be gone
  const failure = failed && (
    <div role="alert" className="space-y-3 rounded-xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-ink" data-testid="positions-failed">
      <p>{t("rc4_positions_failed")}</p>
      <Button size="sm" variant="secondary" onClick={reload}>{t("rc4_positions_retry")}</Button>
    </div>
  );
  if (!review) return failure || <Spinner />;
  const send = (question: PositionQuestion) => async (answer: PositionAnswer): Promise<TranslationKey | null> => {
    setChanged(false);
    try {
      setReview(await answerPosition(ids, review.directionDigest ?? "", question, answer));
      return null;
    } catch (error) {
      if (!isPositionChanged(error)) return positionRefusalKey(error);
      setChanged(true);
      reload();
      return null;
    }
  };
  /**
   * One answer for a group: each question gets its own, one after the other, and only as it was on the screen when the button was
   * pressed. Where anything of it is no longer so, the rest is not answered and the new content is shown.
   */
  const sendAll = (questions: PositionQuestion[]) => async (side: PositionTarget): Promise<TranslationKey | null> => {
    setChanged(false);
    let current = review;
    try {
      for (const shown of questions) {
        const answer = shown.state !== "waiting" && shown.state !== "settled" ? sideAnswer(shown, side) : null;
        if (!answer) continue;
        const now = current.questions.find((q) => q.id === shown.id);
        if (current.directionDigest !== review.directionDigest || now?.basis !== shown.basis || now.decision?.decisionId !== shown.decision?.decisionId) {
          setChanged(true);
          return null;
        }
        current = await answerPosition(ids, review.directionDigest ?? "", shown, answer);
      }
      return null;
    } catch (error) {
      if (!isPositionChanged(error)) return positionRefusalKey(error);
      setChanged(true);
      reload();
      return null;
    } finally {
      if (current !== review) setReview(current); // what was kept is kept, also when a later one was refused
    }
  };
  const elsewhere = review.notCompared.filter((id) => !review.unsure.includes(id));
  const holding = review.questions.filter((q) => q.holds);
  const settled = review.questions.filter((q) => !q.holds);
  const card = (question: PositionQuestion) => (
    <QuestionCard key={question.id} question={question} nameOf={nameOf} onSend={send(question)} onOpenShot={onOpenShot} />
  );
  const cards = (questions: PositionQuestion[]) =>
    questionGroups(questions).map((group) =>
      group.length === 1 ? (
        card(group[0])
      ) : (
        <GroupCard key={group.map((q) => `${q.id}:${q.basis}`).join()} questions={group} nameOf={nameOf} onSendAll={sendAll(group)}>
          {group.map(card)}
        </GroupCard>
      )
    );
  const unchecked = review.unchecked ?? [];
  return (
    <section className="space-y-5" data-testid="positions-panel">
      {failure}
      <div className="space-y-1">
        <h3 className="text-base font-semibold text-ink" data-testid="positions-count">
          {holding.length > 0
            ? interpolate(t("rc4_positions_title"), { count: String(review.holding) })
            : review.unsure.length > 0
              ? interpolate(t("rc4_positions_review_unsure"), { count: String(review.unsure.length) })
              : t("rc4_positions_none")}
        </h3>
        {holding.length > 0 && <p className="text-sm leading-relaxed text-ink-muted">{t("rc4_positions_intro")}</p>}
      </div>
      {changed && (
        <p role="alert" className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm text-ink">
          {t("rc4_positions_refused_changed")}
        </p>
      )}
      {review.unsure.length > 0 && (
        <p className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-sm leading-relaxed text-ink" data-testid="positions-unsure">
          {interpolate(t("rc4_positions_unsure"), { shots: review.unsure.map((id) => shotLabel(t, id)).join(", ") })}
        </p>
      )}
      {review.restage && <SceneRestageSection key={review.restage.latest?.id ?? ""} ids={ids} restage={review.restage} nameOf={nameOf} onReview={setReview} onReload={reload} />}
      {holding.length > 0 && <ul className="space-y-4">{cards(holding)}</ul>}
      {settled.length > 0 && (
        <div className="space-y-2.5">
          <h4 className="text-sm font-medium text-ink-muted">{t("rc4_positions_settled_title")}</h4>
          <ul className="space-y-4">{settled.map(card)}</ul>
        </div>
      )}
      {unchecked.length > 0 && (
        <details className="rounded-xl border border-line px-4 py-3" data-testid="positions-unchecked">
          <summary className="cursor-pointer text-sm font-medium text-ink-muted">
            {interpolate(t("rc4_positions_unchecked_title"), { count: String(unchecked.length) })}
          </summary>
          <p className="mt-2 text-[13px] text-ink-muted">{t("rc4_positions_unchecked_line")}</p>
          <ul className="mt-2 space-y-1.5 text-sm text-ink">
            {unchecked.map((item, index) => (
              <li key={index} className="flex flex-wrap items-baseline gap-2">
                {item.shots.map((id) => (
                  <Badge key={id} tone="outline">{shotLabel(t, id)}</Badge>
                ))}
                <span>{uncheckedText(t, item, nameOf)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {review.notes.length > 0 && (
        <details className="rounded-xl border border-line px-4 py-3" data-testid="positions-notes">
          <summary className="cursor-pointer text-sm font-medium text-ink-muted">
            {interpolate(t("rc4_positions_notes_title"), { count: String(review.notes.length) })}
          </summary>
          <p className="mt-2 text-[13px] text-ink-muted">{t("rc4_positions_notes_line")}</p>
          <ul className="mt-2 space-y-1.5 text-sm text-ink">
            {review.notes.map((note, index) => (
              <li key={index} className="flex flex-wrap items-baseline gap-2">
                <Badge tone="outline">{shotLabel(t, note.shotId)}</Badge>
                <span>{[note.who ? nameOf(note.who) : "", note.text].filter(Boolean).join(": ")}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {elsewhere.length > 0 && (
        <p className="text-[13px] leading-relaxed text-ink-muted" data-testid="positions-not-compared">
          {interpolate(t("rc4_positions_not_compared"), { shots: elsewhere.map((id) => shotLabel(t, id)).join(", ") })}
        </p>
      )}
    </section>
  );
}
