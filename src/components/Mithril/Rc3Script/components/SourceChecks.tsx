"use client";

import { useMemo } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3SourceChecks, Rc3SourceFinding } from "../../services/firestore/types";

/** The wording for each code; a code the backend adds later is skipped until it gets one. `<code>_<variant>` is the
 * wording for a finding whose `detail.variant` says it is that kind (a partial omission, a deferral). */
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
  CHANGE_NOT_APPLIED_defer: "rc3_source_check_CHANGE_NOT_APPLIED_defer",
  CHANGE_CONTRADICTED: "rc3_source_check_CHANGE_CONTRADICTED",
  CHANGE_CONTRADICTED_partial: "rc3_source_check_CHANGE_CONTRADICTED_partial",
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

/** English words for the backend's kinship relations (`detail.relationKey`); Korean shows the word the text used. */
const KIN: Record<string, TranslationKey> = {
  father: "rc3_source_checks_kin_father",
  mother: "rc3_source_checks_kin_mother",
  older_brother: "rc3_source_checks_kin_older_brother",
  older_sister: "rc3_source_checks_kin_older_sister",
  younger_sibling: "rc3_source_checks_kin_younger_sibling",
  sibling: "rc3_source_checks_kin_sibling",
  son: "rc3_source_checks_kin_son",
  daughter: "rc3_source_checks_kin_daughter",
  grandfather: "rc3_source_checks_kin_grandfather",
  grandmother: "rc3_source_checks_kin_grandmother",
  grandchild: "rc3_source_checks_kin_grandchild",
  spouse: "rc3_source_checks_kin_spouse",
  fiance: "rc3_source_checks_kin_fiance",
  uncle_aunt: "rc3_source_checks_kin_uncle_aunt",
  nephew_niece: "rc3_source_checks_kin_nephew_niece",
};

const text = (value: unknown): string => (typeof value === "string" ? value : "");
const list = (value: unknown): string[] => (Array.isArray(value) ? value.map(String) : []);
const records = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? value.filter((x): x is Record<string, unknown> => Boolean(x) && typeof x === "object") : [];
/** The first dialogue sentence a finding quotes: `detail.lines` is `[{line, source?}]`. */
const firstLine = (value: unknown): { line: string; source: string } => {
  const first = Array.isArray(value) ? (value[0] as Record<string, unknown> | undefined) : undefined;
  return { line: text(first?.line), source: text(first?.source) };
};

/** Where each beat and scene sits in the script, and the story reading's names: so the page says "scene 2, line 3"
 * and "백은호", never `S02_B03` or `C_BAEK_EUNHO_PRESENT`. */
function useLabels(script: Record<string, unknown> | null | undefined, storyPack: Record<string, unknown> | null | undefined) {
  return useMemo(() => {
    const beats = new Map<string, { scene: number; line: number }>();
    const scenes = new Map<string, number>();
    records(script?.scenes).forEach((scene, i) => {
      scenes.set(String(scene.scene_id), i + 1);
      records(scene.beats).forEach((beat, j) => beats.set(String(beat.beat_id), { scene: i + 1, line: j + 1 }));
    });
    const names = new Map<string, string>();
    for (const entity of records(storyPack?.entities)) {
      if (text(entity.display_name)) names.set(String(entity.entity_id), text(entity.display_name));
    }
    return { beats, scenes, names };
  }, [script, storyPack]);
}

/**
 * Audit P2 (folding in RC3-06 / RC3-13): what the backend found when it compared the story reading and the script with
 * the story text, the glossary and the script writer's own notes (`run.sourceChecks`). Warn-only, like the glossary
 * gaps: it never blocks approval. Warnings are listed; notes are folded. Candidates are not shown here.
 * - `shownIds`: IDs the new-names list already shows, so "not in the glossary" is not said twice.
 * - `scriptDigest`: the run's current script. Checks made for another version of it (an edit came after them and they
 *   could not be redone) are hidden behind a note, so nothing stale is shown as current.
 * - `script`, `storyPack`: to name beats, scenes and people instead of showing their IDs.
 */
/**
 * What `SourceChecks` lists for these checks: findings it has wording for (not repeating the new-names list), whether
 * they were made for another version of the script, and how many checks could not run. Null when it shows nothing. Step 2
 * UX: the Review summary counts from the same answer.
 */
export function visibleSourceChecks(
  checks: Rc3SourceChecks | null | undefined,
  shownIds?: ReadonlySet<string>,
  scriptDigest?: string | null
): { stale: boolean; warnings: Rc3SourceFinding[]; notes: Rc3SourceFinding[]; failed: number } | null {
  if (!checks) return null;
  const stale = Boolean(checks.scriptDigest && scriptDigest && checks.scriptDigest !== scriptDigest);
  const findings = (checks.findings ?? []).filter(
    (f) => f.code in MESSAGES && !(f.code === "STORY_ID_NOT_IN_GLOSSARY" && shownIds?.has(f.subject))
  );
  const failed = checks.failed?.length ?? 0;
  if (!stale && findings.length === 0 && failed === 0) return null;
  return {
    stale,
    warnings: findings.filter((f) => f.severity === "warn"),
    notes: findings.filter((f) => f.severity !== "warn"),
    failed,
  };
}

export function SourceChecks({
  checks,
  shownIds,
  scriptDigest,
  script,
  storyPack,
  onGoToBeat,
}: {
  checks?: Rc3SourceChecks | null;
  shownIds?: ReadonlySet<string>;
  scriptDigest?: string | null;
  script?: Record<string, unknown> | null;
  storyPack?: Record<string, unknown> | null;
  /** Step 2 UX: opens a line in "Edit lines". Without it no "Go to line" button shows (as before). */
  onGoToBeat?: (beatId: string) => void;
}) {
  const { t, language } = useLanguage();
  const labels = useLabels(script, storyPack);
  const visible = visibleSourceChecks(checks, shownIds, scriptDigest);
  if (!visible) return null;
  const { stale, warnings, notes, failed } = visible;

  const header = (
    <>
      <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-status-draft">{t("rc3_source_checks_title")}</h4>
      <p className="text-xs text-ink-muted">{t(stale ? "rc3_source_checks_stale" : "rc3_source_checks_hint")}</p>
    </>
  );
  if (stale) {
    return (
      <section className="space-y-2" data-testid="rc3-source-checks-stale">
        {header}
      </section>
    );
  }

  const paragraph = (id: string) => {
    const n = /^P0*(\d+)$/.exec(id)?.[1];
    return n ? interpolate(t("rc3_source_checks_paragraph"), { n }) : id;
  };
  /** A beat as "scene 2, line 3", a scene as "scene 2", a person by name; an ID the page can't place by its numbers
   * (`S02_B03`) or as "this item". */
  const label = (id: string, name?: string): string => {
    const beat = labels.beats.get(id);
    if (beat) return interpolate(t("rc3_source_checks_line"), { scene: String(beat.scene), line: String(beat.line) });
    const scene = labels.scenes.get(id);
    if (scene) return interpolate(t("rc3_script_edit_scene"), { n: String(scene) });
    const parsed = /^S0*(\d+)(?:_B0*(\d+))?$/.exec(id);
    if (parsed?.[2]) return interpolate(t("rc3_source_checks_line"), { scene: parsed[1], line: parsed[2] });
    if (parsed) return interpolate(t("rc3_script_edit_scene"), { n: parsed[1] });
    return name || labels.names.get(id) || t("rc3_source_checks_item");
  };
  const beatList = (beats: string[]) =>
    (beats.length > 6 ? [...beats.slice(0, 6).map((b) => label(b)), `+${beats.length - 6}`] : beats.map((b) => label(b))).join(
      " · "
    );

  const message = (f: Rc3SourceFinding) => {
    const ids = list(f.detail.ids);
    const names = list(f.detail.names);
    const unnamed = ids.length - names.length;
    const kin = KIN[text(f.detail.relationKey)];
    const key = MESSAGES[`${f.code}_${text(f.detail.variant)}`] ?? MESSAGES[f.code];
    return interpolate(t(key), {
      subject: label(f.subject, text(f.detail.name)),
      name: text(f.detail.name) || label(f.subject),
      glossaryName: text(f.detail.glossaryName),
      place: text(f.detail.place),
      otherPlaces: list(f.detail.otherPlaces).join(", "),
      paragraphs: f.paragraphs.map(paragraph).join(", "),
      ids: [...names, ...(unnamed > 0 ? [interpolate(t("rc3_source_checks_unnamed"), { n: String(unnamed) })] : [])].join(", "),
      after: label(text(f.detail.after)),
      relation: language === "ko" || !kin ? text(f.detail.relation) : t(kin),
      word: text(f.detail.word),
      line: text(f.detail.line) || firstLine(f.detail.lines).line,
      source: firstLine(f.detail.lines).source,
    });
  };

  const item = (f: Rc3SourceFinding, index: number) => {
    const about = text(f.detail.about);
    const where = [
      beatList(f.beats),
      ...f.paragraphs.slice(0, 4).map(paragraph),
      ...(f.beats.length === 0 && f.stage === "story" && about ? [interpolate(t("rc3_source_checks_in_story"), { about })] : []),
    ]
      .filter(Boolean)
      .join(" · ");
    const firstPlaced = f.beats.find((b) => labels.beats.has(b));
    const result = text(f.detail.eventResult);
    const linked = list(f.detail.linkedBeats);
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
        {linked.length > 0 && (
          <p className="text-xs leading-relaxed text-ink-muted">
            {interpolate(t("rc3_source_checks_linked"), { beats: beatList(linked) })}
          </p>
        )}
        {notesFromWriter.map((reason, i) => (
          <p key={i} className="text-xs leading-relaxed text-ink-muted">
            {interpolate(t("rc3_source_checks_writer_note"), { reason })}
          </p>
        ))}
        {where && (
          <p className="text-xs text-ink-subtle">{interpolate(t("rc3_source_checks_where"), { where })}</p>
        )}
        {onGoToBeat && firstPlaced && (
          <button
            type="button"
            onClick={() => onGoToBeat(firstPlaced)}
            className="text-xs font-medium text-brand-strong underline-offset-4 outline-none hover:underline focus-visible:underline"
            data-testid="rc3-source-check-go-to-line"
          >
            {t("rc3_review_go_to_line")}
          </button>
        )}
      </li>
    );
  };

  return (
    <section className="space-y-2" data-testid="rc3-source-checks">
      {header}
      {warnings.length > 0 && <ul className="space-y-2">{warnings.map(item)}</ul>}
      {notes.length > 0 && (
        <details className="text-sm" data-testid="rc3-source-checks-notes">
          <summary className="cursor-pointer text-xs text-ink-muted">
            {interpolate(t("rc3_source_checks_more"), { n: String(notes.length) })}
          </summary>
          <ul className="mt-2 space-y-2">{notes.map(item)}</ul>
        </details>
      )}
      {failed > 0 && (
        <p className="text-xs text-ink-subtle" data-testid="rc3-source-checks-failed">
          {interpolate(t("rc3_source_checks_failed"), { n: String(failed) })}
        </p>
      )}
    </section>
  );
}
