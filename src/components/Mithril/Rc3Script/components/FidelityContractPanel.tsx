"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronRight, Plus, ScrollText, Trash2, Undo2 } from "lucide-react";
import { Button, Checkbox, Dialog, DialogContent, DialogDescription, DialogTitle, Field, Input, NativeSelect, Textarea, cn } from "@/ui";
import { Disclosure, FieldGroup, FormActions } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";

/** Audit P1.1: one quoted source line the PD can lock. */
export interface FidelityLine {
  lineId: string;
  text: string;
  sourceRef: string | null;
  speakerName?: string | null;
}

/** Audit P1.1: a moment of the source (its paragraphs) at least one beat must cite. */
export interface FidelityMoment {
  momentId: string;
  sourceRefs: string[];
  description: string;
}

export interface FidelityContract {
  lockedLines: FidelityLine[];
  requiredMoments: FidelityMoment[];
  dialoguePolicy: "verbatim_default" | "light_edit" | "free";
  version?: number;
}

interface FidelityResponse {
  contract: FidelityContract | null;
  /** Audit F2: why the stored contract does not apply to this run's story (made for an earlier story or text, or not
   * confirmable); null or absent when it applies. The script run and edits skip it by the same rule. */
  skipped?: "story_changed" | "part_changed" | "unverified" | "story_unknown" | null;
  /** `paragraphs` (#1147): the run's source paragraphs a must-have point can cite; absent on an older server. */
  candidates: { lines: FidelityLine[]; moments: FidelityMoment[]; paragraphs?: Array<{ id: string; text: string }> };
  verbatim: Record<string, { class: string }>;
  /** Follow-up to audit P1.1: what putting each changed locked line back would change, per beat. */
  restorable?: Array<{ beatId: string; lineIds: string[]; from: string; to: string }>;
  /** #1147 D13: spoken lines that are not the source's own, only for a run whose contract has must-have points. Advice. */
  madeUpLines?: Array<{ beat_id: string; text: string }>;
}

/** The server's limits for a must-have point (#1147 D6); the page blocks Save for the same reasons. */
const MAX_POINT_CHARS = 300;
const MAX_POINT_PARAGRAPHS = 50;

const POINT_ERRORS = {
  empty_text: "rc3_fidelity_error_empty_text",
  text_too_long: "rc3_fidelity_error_text_too_long",
  no_known_paragraph: "rc3_fidelity_error_no_known_paragraph",
  too_many_paragraphs: "rc3_fidelity_error_too_many_paragraphs",
} as const;

/** What the server ignores when it asks whether a point has text (`_NOISE` in rc3_fidelity.py): "..." is empty. */
const NOISE = /[\s"'“”‘’「」『』.,!?…·~\-—–:;()[\]]+/g;

/** Why the server would refuse this point, or null. Paragraphs are judged against the run's when it sent them. */
function pointError(point: FidelityMoment, known: Set<string> | null): keyof typeof POINT_ERRORS | null {
  const text = point.description.trim();
  if (!text.replace(NOISE, "")) return "empty_text";
  if (text.length > MAX_POINT_CHARS) return "text_too_long";
  const refs = new Set(point.sourceRefs.filter((ref) => !known || known.has(ref)));
  if (refs.size === 0) return "no_known_paragraph";
  if (refs.size > MAX_POINT_PARAGRAPHS) return "too_many_paragraphs";
  return null;
}

let pointCounter = 0;
/** A new unique ID for each added point, also when it comes from a suggestion (#1147 D3); at most 40 characters. */
function newPointId(): string {
  pointCounter += 1;
  return `M-${Date.now().toString(36)}-${pointCounter}-${Math.random().toString(36).slice(2, 6)}`;
}

const CLASSES = ["verbatim", "trimmed", "merged", "paraphrased", "invented", "unquoted"] as const;

/**
 * How a dialogue line compares with the original, in plain words (the server's classes: `verbatim` the same words;
 * `trimmed` part of one quote; `merged` several quotes; `paraphrased` reworded; `invented` no quote behind it;
 * `unquoted` its passage quotes nothing, e.g. indirect speech).
 */
const CLASS_LABELS = {
  verbatim: "rc3_fidelity_class_verbatim",
  trimmed: "rc3_fidelity_class_trimmed",
  merged: "rc3_fidelity_class_merged",
  paraphrased: "rc3_fidelity_class_paraphrased",
  invented: "rc3_fidelity_class_invented",
  unquoted: "rc3_fidelity_class_unquoted",
} as const;

/** Audit F2: why a stored contract is not in use, in plain words. */
const STALE_MESSAGES = {
  story_changed: "rc3_fidelity_stale_story",
  part_changed: "rc3_fidelity_stale_part",
  unverified: "rc3_fidelity_stale_unverified",
  story_unknown: "rc3_fidelity_stale_unverified",
} as const;

/**
 * What must survive adaptation, for one part of the project (audit P1.1): source lines locked word for
 * word, source moments that must be cited, and how freely dialogue may be rewritten. The next script
 * run and every edit are checked against it. Also shows how this run's dialogue relates to the source.
 */
export function FidelityContractPanel({
  projectId,
  partIndex,
  runId,
  editorName,
  scriptDigest,
  voiceoverAllowed,
  presentation = "inline",
}: {
  projectId: string;
  partIndex: number;
  runId: string;
  editorName: string;
  /** The run's current script digest: the optimistic lock for "Put back" (a script edit). */
  scriptDigest?: string;
  /** The run's `brief.allow_voiceover`. Only `false` shows the note that a point found only in narration may not fit (#1147 D12). */
  voiceoverAllowed?: boolean;
  /**
   * Step 2 UX: `dialog` (the Script step) shows a one-line summary that opens the form in a modal, with its own scroll
   * and Save always at its foot; `inline` (default) folds it open in place, as before.
   */
  presentation?: "inline" | "dialog";
}) {
  const { t } = useLanguage();
  const [data, setData] = useState<FidelityResponse | null>(null);
  const [locked, setLocked] = useState<Record<string, FidelityLine>>({});
  const [points, setPoints] = useState<FidelityMoment[]>([]);
  const [picking, setPicking] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [policy, setPolicy] = useState<FidelityContract["dialoguePolicy"]>("light_edit");
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [restoring, setRestoring] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  /** Bumped after a save, to read the contract and its warnings again (#1147 R12). */
  const [reload, setReload] = useState(0);
  /** The PD's changes so far, and how many of them are saved: a reload never overwrites the ones that are not. */
  const changes = useRef(0);
  const savedChanges = useRef(0);
  const filledFor = useRef<string | null>(null);

  useEffect(() => {
    let live = true;
    const formKey = JSON.stringify([projectId, partIndex, runId]);
    const query = new URLSearchParams({ projectId, partIndex: String(partIndex), runId });
    fetch(`/api/rc3-fidelity?${query}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((value: FidelityResponse | null) => {
        if (!live || !value) return;
        setData(value);
        if (filledFor.current === formKey && changes.current !== savedChanges.current) return;
        filledFor.current = formKey;
        savedChanges.current = changes.current;
        // Audit F2: a contract of an earlier story is not this story's; the picks start empty, nothing of it is shown
        // as in force, and saving makes a new one for this story.
        const contract = value.skipped ? null : value.contract;
        setPolicy(contract?.dialoguePolicy ?? "light_edit");
        // A stored line is matched to a candidate by its text; one no longer quoted stays as stored.
        setLocked(Object.fromEntries((contract?.lockedLines ?? []).map((line) => [line.text, line])));
        // Every saved point in force is listed, whatever this run suggests; a repeated ID gets a new one (#1147 D3, R5, R6).
        const seen = new Set<string>();
        setPoints(
          (contract?.requiredMoments ?? []).map((m) => {
            const momentId = m.momentId && !seen.has(m.momentId) ? m.momentId : newPointId();
            seen.add(momentId);
            return { momentId, sourceRefs: m.sourceRefs ?? [], description: m.description ?? "" };
          })
        );
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [projectId, partIndex, runId, scriptDigest, reload]);

  const counts = useMemo(() => {
    const out: Record<string, number> = {};
    for (const record of Object.values(data?.verbatim ?? {})) out[record.class] = (out[record.class] ?? 0) + 1;
    return out;
  }, [data]);

  const paragraphs = data?.candidates.paragraphs;
  const knownIds = useMemo(() => (paragraphs ? new Set(paragraphs.map((p) => p.id)) : null), [paragraphs]);
  const errors = useMemo(
    () => Object.fromEntries(points.map((point) => [point.momentId, pointError(point, knownIds)] as const)),
    [points, knownIds]
  );
  const invalid = points.some((point) => errors[point.momentId]);

  if (!data) return null;

  const changed = () => {
    changes.current += 1;
  };
  const toggleLine = (line: FidelityLine) => {
    changed();
    setLocked((prev) => {
      const next = { ...prev };
      if (next[line.text]) delete next[line.text];
      else next[line.text] = { ...line, speakerName: null };
      return next;
    });
  };
  const addPoint = (point: Partial<FidelityMoment> = {}) => {
    changed();
    const momentId = newPointId();
    setPoints((prev) => [...prev, { momentId, sourceRefs: point.sourceRefs ?? [], description: point.description ?? "" }]);
    return momentId;
  };
  const changePoint = (momentId: string, change: Partial<FidelityMoment>) => {
    changed();
    setPoints((prev) => prev.map((point) => (point.momentId === momentId ? { ...point, ...change } : point)));
  };
  const removePoint = (momentId: string) => {
    changed();
    setPoints((prev) => prev.filter((point) => point.momentId !== momentId));
  };
  const toggleParagraph = (point: FidelityMoment, id: string) => {
    const has = point.sourceRefs.includes(id);
    const next = has ? point.sourceRefs.filter((ref) => ref !== id) : [...point.sourceRefs, id];
    const order = new Map((paragraphs ?? []).map((p, index) => [p.id, index] as const));
    changePoint(point.momentId, { sourceRefs: next.sort((x, y) => (order.get(x) ?? 0) - (order.get(y) ?? 0)) });
  };

  // Each repair goes through the script edit route, so it is checked and recorded like any edit.
  const putBack = async (item: NonNullable<FidelityResponse["restorable"]>[number]) => {
    if (!scriptDigest) return;
    setRestoring(item.beatId);
    setMessage(null);
    const response = await fetch("/api/rc3-script/orchestrator/edit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        projectId,
        runId,
        baseDigest: scriptDigest,
        beatId: item.beatId,
        text: item.to,
        reason: t("rc3_fidelity_restore_reason"),
      }),
    }).catch(() => null);
    const body = response ? await response.json().catch(() => ({})) : {};
    setRestoring(null);
    setMessage(response?.ok ? t("rc3_fidelity_restored") : body.error || t("rc3_fidelity_restore_failed"));
  };

  const save = async () => {
    if (invalid) return;
    const sent = changes.current;
    setSaving(true);
    setMessage(null);
    const response = await fetch("/api/rc3-fidelity", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        projectId,
        partIndex,
        runId,
        editorName,
        dialoguePolicy: policy,
        lockedLines: Object.values(locked),
        requiredMoments: points.map((point) => ({ ...point, description: point.description.trim() })),
      }),
    }).catch(() => null);
    const body = response ? await response.json().catch(() => ({})) : {};
    setSaving(false);
    if (response?.ok) {
      savedChanges.current = sent;
      setReload((n) => n + 1);
    }
    setMessage(
      response?.ok
        ? interpolate(t("rc3_fidelity_saved"), { version: String(body.contract?.version ?? "") })
        : body.error || t("rc3_fidelity_save_failed")
    );
  };

  const stale = data.skipped && data.contract ? data.contract : null;

  const title = interpolate(t(stale ? "rc3_fidelity_title_stale" : "rc3_fidelity_title"), {
    lines: String(Object.keys(locked).length),
    moments: String(points.length),
  });
  const madeUp = data.madeUpLines ?? [];
  const madeUpTitle = interpolate(t("rc3_fidelity_madeup_title"), { n: String(madeUp.length) });
  const body = (
    <>
      {stale && (
        <div className="space-y-1 rounded-2xl border border-status-draft/30 bg-status-draft/[0.06] p-4" data-testid="fidelity-stale">
          <p className="text-small font-semibold text-status-draft">{t(STALE_MESSAGES[data.skipped ?? "unverified"])}</p>
          <p className="text-[12px] leading-snug text-ink-subtle">
            {interpolate(t("rc3_fidelity_stale_detail"), {
              lines: String(stale.lockedLines.length),
              moments: String(stale.requiredMoments.length),
            })}
          </p>
        </div>
      )}
      <div className="space-y-2">
        {presentation !== "dialog" && <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_fidelity_hint")}</p>}
        <p className="inline-flex rounded-xl border border-line bg-white/[0.03] px-3 py-1.5 text-[12.5px] leading-snug text-ink-muted" data-testid="fidelity-verbatim">
          {CLASSES.some((c) => counts[c])
            ? `${t("rc3_fidelity_class_lead")} ${CLASSES.filter((c) => counts[c])
                .map((c) => interpolate(t(CLASS_LABELS[c]), { n: String(counts[c]) }))
                .join(" · ")}`
            : t("rc3_fidelity_no_dialogue")}
        </p>
      </div>

      {(data.restorable ?? []).length > 0 && (
        <div className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/[0.06] p-4" data-testid="fidelity-restorable">
          <h5 className="text-small font-semibold text-status-draft">{t("rc3_fidelity_restorable")}</h5>
          <ul className="-mx-2 space-y-1">
            {(data.restorable ?? []).map((item) => (
              <li
                key={item.beatId}
                className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl px-3 py-2.5 text-small transition-colors duration-200 hover:bg-white/[0.03]"
              >
                <span className="rounded-md bg-white/[0.04] px-1.5 py-0.5 font-mono text-[11px] text-ink-subtle">{item.beatId}</span>
                <span className="text-ink-subtle line-through">{item.from}</span>
                <span className="text-ink">→ {item.to}</span>
                <Button
                  variant="secondary"
                  size="sm"
                  className="ml-auto"
                  loading={restoring === item.beatId}
                  disabled={!scriptDigest || restoring !== null}
                  onClick={() => void putBack(item)}
                  data-testid={`fidelity-restore-${item.beatId}`}
                >
                  {restoring !== item.beatId && <Undo2 aria-hidden />}
                  {t("rc3_fidelity_restore")}
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {madeUp.length > 0 && (
        <div className="space-y-2 rounded-2xl border border-status-draft/30 bg-status-draft/[0.06] p-4" data-testid="fidelity-made-up">
          <h5 className="text-small font-semibold text-status-draft">{madeUpTitle}</h5>
          <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_fidelity_madeup_hint")}</p>
          <ul className="space-y-1">
            {madeUp.map((line) => (
              <li key={line.beat_id} className="flex flex-wrap items-baseline gap-x-3 text-small">
                <span className="rounded-md bg-white/[0.04] px-1.5 py-0.5 font-mono text-[11px] text-ink-subtle">{line.beat_id}</span>
                <span className="text-ink">“{line.text}”</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* What must survive: its own form, saved with the bar at its end. */}
      <div className="space-y-6">
        <Field label={t("rc3_fidelity_policy")} className="max-w-sm">
          <NativeSelect
            wrapperClassName="w-full"
            className="h-10 text-small"
            value={policy}
            onChange={(e) => {
              changed();
              setPolicy(e.target.value as FidelityContract["dialoguePolicy"]);
            }}
            data-testid="fidelity-policy"
          >
            <option value="verbatim_default">{t("rc3_fidelity_policy_verbatim")}</option>
            <option value="light_edit">{t("rc3_fidelity_policy_light")}</option>
            <option value="free">{t("rc3_fidelity_policy_free")}</option>
          </NativeSelect>
        </Field>

        <FieldGroup title={t("rc3_fidelity_lines")}>
          <ul className="-mx-2 space-y-1">
            {data.candidates.lines.map((line) => {
              const on = Boolean(locked[line.text]);
              return (
                <li
                  key={line.lineId}
                  className={cn(
                    "flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl px-3 py-2.5 transition-colors duration-200",
                    on ? "bg-brand/[0.06]" : "hover:bg-white/[0.03]"
                  )}
                >
                  <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-3">
                    <Checkbox
                      wrapperClassName="mt-0.5"
                      checked={on}
                      onChange={() => toggleLine(line)}
                      data-testid={`fidelity-line-${line.lineId}`}
                    />
                    <span className="min-w-0">
                      <span className="block text-small text-ink">“{line.text}”</span>
                      <span className="block font-mono text-[11px] text-ink-subtle">{line.sourceRef}</span>
                    </span>
                  </label>
                  {locked[line.text] && (
                    <Input
                      wrapperClassName="w-full sm:w-44"
                      className="h-9 rounded-lg px-3 text-small"
                      placeholder={t("rc3_fidelity_speaker")}
                      aria-label={t("rc3_fidelity_speaker")}
                      value={locked[line.text].speakerName ?? ""}
                      onChange={(e) => {
                        changed();
                        setLocked((prev) => ({ ...prev, [line.text]: { ...prev[line.text], speakerName: e.target.value || null } }));
                      }}
                    />
                  )}
                </li>
              );
            })}
          </ul>
        </FieldGroup>

        <FieldGroup title={t("rc3_fidelity_points_title")}>
          <p className="text-[12px] leading-snug text-ink-subtle">{t("rc3_fidelity_points_hint")}</p>
          {voiceoverAllowed === false && points.length > 0 && (
            <p className="rounded-xl border border-line bg-white/[0.03] px-3 py-2 text-[12.5px] leading-snug text-ink-muted" data-testid="fidelity-voiceover-note">
              {t("rc3_fidelity_voiceover_note")}
            </p>
          )}
          {points.length === 0 && <p className="text-small text-ink-subtle">{t("rc3_fidelity_points_empty")}</p>}
          <ul className="space-y-3">
            {points.map((point) => {
              const error = errors[point.momentId];
              const open = picking === point.momentId;
              const needle = filter.trim().toLowerCase();
              return (
                <li key={point.momentId} className="space-y-2 rounded-2xl border border-line bg-white/[0.02] p-3" data-testid={`fidelity-point-${point.momentId}`}>
                  <Textarea
                    rows={2}
                    value={point.description}
                    placeholder={t("rc3_fidelity_point_placeholder")}
                    aria-label={t("rc3_fidelity_point_text")}
                    onChange={(e) => changePoint(point.momentId, { description: e.target.value })}
                    data-testid={`fidelity-point-text-${point.momentId}`}
                  />
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[12px] text-ink-subtle">
                    <span>{interpolate(t("rc3_fidelity_point_chars"), { n: String(point.description.length), max: String(MAX_POINT_CHARS) })}</span>
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setFilter("");
                        setPicking(open ? null : point.momentId);
                      }}
                      disabled={!paragraphs}
                      data-testid={`fidelity-point-pick-${point.momentId}`}
                    >
                      {interpolate(t("rc3_fidelity_point_paragraphs"), { n: String(point.sourceRefs.length) })}
                    </Button>
                    <span className="min-w-0 truncate font-mono text-[11px]">{point.sourceRefs.join(", ")}</span>
                    <Button
                      variant="secondary"
                      size="sm"
                      className="ml-auto"
                      onClick={() => removePoint(point.momentId)}
                      data-testid={`fidelity-point-remove-${point.momentId}`}
                    >
                      <Trash2 aria-hidden />
                      {t("rc3_fidelity_point_remove")}
                    </Button>
                  </div>
                  {error && (
                    <p className="text-[12px] text-status-draft" role="alert" data-testid={`fidelity-point-error-${point.momentId}`}>
                      {t(POINT_ERRORS[error])}
                    </p>
                  )}
                  {open && paragraphs && (
                    <div className="space-y-2 rounded-xl border border-line p-2">
                      <Input
                        className="h-9 rounded-lg px-3 text-small"
                        placeholder={t("rc3_fidelity_point_filter")}
                        aria-label={t("rc3_fidelity_point_filter")}
                        value={filter}
                        onChange={(e) => setFilter(e.target.value)}
                      />
                      <ul className="max-h-56 space-y-1 overflow-y-auto">
                        {paragraphs
                          .filter((p) => !needle || p.text.toLowerCase().includes(needle) || p.id.toLowerCase().includes(needle))
                          .map((p) => (
                            <li key={p.id}>
                              <label className="flex cursor-pointer items-start gap-3 rounded-lg px-2 py-1.5 hover:bg-white/[0.03]">
                                <Checkbox
                                  wrapperClassName="mt-0.5"
                                  checked={point.sourceRefs.includes(p.id)}
                                  onChange={() => toggleParagraph(point, p.id)}
                                  data-testid={`fidelity-point-paragraph-${point.momentId}-${p.id}`}
                                />
                                <span className="min-w-0">
                                  <span className="block font-mono text-[11px] text-ink-subtle">{p.id}</span>
                                  <span className="block text-small text-ink">{p.text}</span>
                                </span>
                              </label>
                            </li>
                          ))}
                      </ul>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          <Button variant="secondary" size="sm" onClick={() => setPicking(addPoint())} data-testid="fidelity-point-add">
            <Plus aria-hidden />
            {t("rc3_fidelity_point_add")}
          </Button>
        </FieldGroup>

        <FieldGroup title={t("rc3_fidelity_suggestions")}>
          <ul className="-mx-2 space-y-1">
            {data.candidates.moments.map((moment) => (
              <li
                key={moment.momentId}
                className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl px-3 py-2.5 transition-colors duration-200 hover:bg-white/[0.03]"
              >
                <span className="min-w-0 flex-1">
                  <span className="block text-small text-ink">{moment.description}</span>
                  <span className="block font-mono text-[11px] text-ink-subtle">{moment.sourceRefs.join(", ")}</span>
                </span>
                {/* A copy: it gets its own ID and can then be shortened (#1147 D3, D4). */}
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => addPoint({ description: moment.description, sourceRefs: moment.sourceRefs })}
                  data-testid={`fidelity-moment-${moment.momentId}`}
                >
                  <Plus aria-hidden />
                  {t("rc3_fidelity_suggestion_add")}
                </Button>
              </li>
            ))}
          </ul>
        </FieldGroup>
      </div>
    </>
  );
  const actions = (
      <FormActions
        status={
          message ? (
            <span className="truncate" data-testid="fidelity-message">
              {message}
            </span>
          ) : null
        }
      >
        <Button size="sm" onClick={save} loading={saving} disabled={invalid} data-testid="fidelity-save">
          {t("rc3_fidelity_save")}
        </Button>
      </FormActions>
  );

  if (presentation === "dialog") {
    return (
      <div data-testid="fidelity-panel">
        <button
          type="button"
          onClick={() => setOpen(true)}
          className="group flex w-full items-center justify-between gap-3 rounded-2xl border border-line bg-white/[0.02] px-4 py-3 text-left outline-none transition-colors duration-200 hover:border-line-strong hover:bg-white/[0.04] focus-visible:ring-2 focus-visible:ring-brand-strong/60"
          data-testid="fidelity-open"
        >
          <span className="flex min-w-0 items-center gap-2.5 text-small font-semibold text-ink">
            <ScrollText aria-hidden className="size-4 shrink-0 text-brand-strong" />
            <span className="min-w-0">
              <span className="block truncate">{title}</span>
              {/* The warning itself is in the modal; the row says it is there (#1147 D13). */}
              {madeUp.length > 0 && (
                <span className="block truncate text-[12px] text-status-draft" data-testid="fidelity-made-up-summary">
                  {madeUpTitle}
                </span>
              )}
            </span>
          </span>
          <span className="flex shrink-0 items-center gap-1 text-xs font-medium text-ink-muted transition-colors group-hover:text-brand-strong">
            {t("rc3_fidelity_open")}
            <ChevronRight aria-hidden className="size-3.5" />
          </span>
        </button>
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogContent size="lg" closeLabel={t("mithril_projects_close")} className="font-ui" data-testid="fidelity-dialog">
            <DialogTitle className="text-title-md">{t("rc3_fidelity_modal_title")}</DialogTitle>
            <DialogDescription className="text-small">{t("rc3_fidelity_hint")}</DialogDescription>
            <div className="mt-6 space-y-6">{body}</div>
            {/* Save stays in reach however long the list is: pinned flush to the modal's foot (past its padding). */}
            <div
              className="sticky -bottom-6 z-10 -mx-5 -mb-6 mt-6 flex items-center justify-end gap-3 border-t border-line bg-surface-overlay px-5 py-4 md:-bottom-8 md:-mx-8 md:-mb-8 md:px-8"
              data-testid="fidelity-dialog-footer"
            >
              {message && (
                <span className="mr-auto min-w-0 truncate text-small text-ink-muted" data-testid="fidelity-message">
                  {message}
                </span>
              )}
              <Button size="sm" onClick={save} loading={saving} disabled={invalid} data-testid="fidelity-save">
                {t("rc3_fidelity_save")}
              </Button>
            </div>
          </DialogContent>
        </Dialog>
      </div>
    );
  }

  return (
    <div data-testid="fidelity-panel">
      <Disclosure title={title} icon={ScrollText} bodyClassName="space-y-6 p-5">
        {body}
        {actions}
      </Disclosure>
    </div>
  );
}
