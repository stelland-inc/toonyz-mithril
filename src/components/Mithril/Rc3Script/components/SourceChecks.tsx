"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3SourceChecks, Rc3SourceFinding } from "../../services/firestore/types";

/** The wording for each code; a code the backend adds later is skipped until it gets one. */
const MESSAGES: Record<string, TranslationKey> = {
  STORY_UNKNOWN_SOURCE: "rc3_source_check_STORY_UNKNOWN_SOURCE",
  STORY_DUPLICATE_ID: "rc3_source_check_STORY_DUPLICATE_ID",
  STORY_ID_WRONG_KIND: "rc3_source_check_STORY_ID_WRONG_KIND",
  STORY_ID_DRIFT: "rc3_source_check_STORY_ID_DRIFT",
  STORY_ID_NOT_IN_GLOSSARY: "rc3_source_check_STORY_ID_NOT_IN_GLOSSARY",
  CHARACTER_NOT_NAMED: "rc3_source_check_CHARACTER_NOT_NAMED",
  CHARACTER_IDENTITY_INFERRED: "rc3_source_check_CHARACTER_IDENTITY_INFERRED",
  CHARACTER_NAMED_ONLY_IN_DIALOGUE: "rc3_source_check_CHARACTER_NAMED_ONLY_IN_DIALOGUE",
  SCENE_PLACE_UNSUPPORTED: "rc3_source_check_SCENE_PLACE_UNSUPPORTED",
  SCENE_OPENS_UNPLACED: "rc3_source_check_SCENE_OPENS_UNPLACED",
  SCENE_PLACE_MISMATCH: "rc3_source_check_SCENE_PLACE_MISMATCH",
  ENDING_LEFT_OUT: "rc3_source_check_ENDING_LEFT_OUT",
  EVENT_LEFT_OUT: "rc3_source_check_EVENT_LEFT_OUT",
  EVENT_DROPPED: "rc3_source_check_EVENT_DROPPED",
  TRAILER_SHOWS_ENDING: "rc3_source_check_TRAILER_SHOWS_ENDING",
  SCRIPT_UNKNOWN_SOURCE: "rc3_source_check_SCRIPT_UNKNOWN_SOURCE",
  SCRIPT_UNKNOWN_ID: "rc3_source_check_SCRIPT_UNKNOWN_ID",
  CHANGE_UNKNOWN_SOURCE: "rc3_source_check_CHANGE_UNKNOWN_SOURCE",
  CHANGE_NOT_APPLIED: "rc3_source_check_CHANGE_NOT_APPLIED",
  CHANGE_CONTRADICTED: "rc3_source_check_CHANGE_CONTRADICTED",
  ORDER_CHANGED: "rc3_source_check_ORDER_CHANGED",
  DIALOGUE_CHANGED: "rc3_source_check_DIALOGUE_CHANGED",
  DIALOGUE_NOT_IN_SOURCE: "rc3_source_check_DIALOGUE_NOT_IN_SOURCE",
  DIALOGUE_MEANING_FLIPPED: "rc3_source_check_DIALOGUE_MEANING_FLIPPED",
  DIALOGUE_FROM_OTHER_PARAGRAPH: "rc3_source_check_DIALOGUE_FROM_OTHER_PARAGRAPH",
  DIALOGUE_FROM_NARRATION: "rc3_source_check_DIALOGUE_FROM_NARRATION",
  LINE_DROPPED: "rc3_source_check_LINE_DROPPED",
  REVEAL_IN_TEXT: "rc3_source_check_REVEAL_IN_TEXT",
  RELATION_UNSUPPORTED: "rc3_source_check_RELATION_UNSUPPORTED",
  GENDER_CONFLICT: "rc3_source_check_GENDER_CONFLICT",
  GENDER_UNKNOWN: "rc3_source_check_GENDER_UNKNOWN",
};

const text = (value: unknown): string => (typeof value === "string" ? value : "");
const list = (value: unknown): string[] => (Array.isArray(value) ? value.map(String) : []);
/** The first dialogue sentence a finding quotes: `detail.lines` is `[{line, source?}]`. */
const firstLine = (value: unknown): { line: string; source: string } => {
  const first = Array.isArray(value) ? (value[0] as Record<string, unknown> | undefined) : undefined;
  return { line: text(first?.line), source: text(first?.source) };
};

/**
 * Audit P2 (folding in RC3-06 / RC3-13): what the backend found when it compared the story reading and the script with
 * the story text, the glossary and the script writer's own notes (`run.sourceChecks`). Warn-only, like the glossary
 * gaps: it never blocks approval. Warnings are listed; notes are folded. Candidates are not shown here.
 * `shownIds`: IDs the new-names list already shows, so "not in the glossary" is not said twice.
 */
export function SourceChecks({ checks, shownIds }: { checks?: Rc3SourceChecks | null; shownIds?: ReadonlySet<string> }) {
  const { t } = useLanguage();
  const findings = (checks?.findings ?? []).filter(
    (f) => f.code in MESSAGES && !(f.code === "STORY_ID_NOT_IN_GLOSSARY" && shownIds?.has(f.subject))
  );
  if (findings.length === 0) return null;
  const warnings = findings.filter((f) => f.severity === "warn");
  const notes = findings.filter((f) => f.severity !== "warn");

  const paragraph = (id: string) => {
    const n = /^P0*(\d+)$/.exec(id)?.[1];
    return n ? interpolate(t("rc3_source_checks_paragraph"), { n }) : id;
  };

  const message = (f: Rc3SourceFinding) =>
    interpolate(t(MESSAGES[f.code]), {
      subject: f.subject,
      name: text(f.detail.name) || f.subject,
      glossaryName: text(f.detail.glossaryName),
      place: text(f.detail.place),
      otherPlaces: list(f.detail.otherPlaces).join(", "),
      paragraphs: f.paragraphs.map(paragraph).join(", "),
      ids: list(f.detail.ids).join(", "),
      after: text(f.detail.after),
      relation: text(f.detail.relation),
      word: text(f.detail.word),
      line: text(f.detail.line) || firstLine(f.detail.lines).line,
      source: firstLine(f.detail.lines).source,
    });

  const item = (f: Rc3SourceFinding, index: number) => {
    const beats = f.beats.length > 6 ? [...f.beats.slice(0, 6), `+${f.beats.length - 6}`] : f.beats;
    const where = [...beats, ...f.paragraphs.slice(0, 4).map(paragraph)].join(" · ");
    const result = text(f.detail.eventResult);
    const notesFromWriter = Array.isArray(f.detail.declared)
      ? (f.detail.declared as { reason?: unknown }[]).map((d) => text(d.reason)).filter(Boolean)
      : [text(f.detail.reason)].filter(Boolean);
    return (
      <li
        key={`${f.code}-${f.subject}-${index}`}
        className="space-y-1 rounded-xl border border-status-draft/25 bg-status-draft/[0.07] px-3 py-2.5 text-sm"
        data-testid={`rc3-source-check-${f.code}`}
      >
        <p className="leading-relaxed text-ink">{message(f)}</p>
        {result && <p className="text-xs leading-relaxed text-ink-muted">{result}</p>}
        {notesFromWriter.map((reason, i) => (
          <p key={i} className="text-xs leading-relaxed text-ink-muted">
            {interpolate(t("rc3_source_checks_writer_note"), { reason })}
          </p>
        ))}
        {where && (
          <p className="text-xs text-ink-subtle">{interpolate(t("rc3_source_checks_where"), { where })}</p>
        )}
      </li>
    );
  };

  return (
    <section className="space-y-2" data-testid="rc3-source-checks">
      <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-draft">{t("rc3_source_checks_title")}</h4>
      <p className="text-xs text-ink-muted">{t("rc3_source_checks_hint")}</p>
      {warnings.length > 0 && <ul className="space-y-2">{warnings.map(item)}</ul>}
      {notes.length > 0 && (
        <details className="text-sm" data-testid="rc3-source-checks-notes">
          <summary className="cursor-pointer text-xs text-ink-muted">
            {interpolate(t("rc3_source_checks_more"), { n: String(notes.length) })}
          </summary>
          <ul className="mt-2 space-y-2">{notes.map(item)}</ul>
        </details>
      )}
    </section>
  );
}
