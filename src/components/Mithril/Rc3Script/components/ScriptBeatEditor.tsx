"use client";

import { useEffect, useRef, useState } from "react";
import { canSpeak, entityLabels, spellId } from "../utils/entityLabels";
import { variantWord } from "./variantWord";
import { PencilLine, RotateCcw } from "lucide-react";
import { Button, Field, FilterTabs, Input, NativeSelect, Textarea, cn } from "@/ui";
import { Disclosure, FormActions, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { IdConverterEntity, Rc3Run, Rc3ScriptEdit } from "../../services/firestore/types";
import { useRc3ScriptEdit } from "../hooks/useRc3ScriptEdit";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { RC3_CORRECTION_CATEGORIES, RC3_CORRECTION_CHIPS_LABEL_KEY } from "@/lib/rc3/correctionCategories";
import { placeNames, sceneSlug, scenesOf, type ScreenplayBeat as Beat } from "../utils/screenplay";

/**
 * Beat editor for a ready RC3 run (#995). One beat at a time: text for every kind, speaker
 * for dialogue only. The backend checks every save; a failed check shows its codes under the
 * beat and nothing is written. The run subscription brings the saved script back.
 */

const KIND_KEYS: Record<string, TranslationKey> = {
  dialogue: "rc3_script_edit_kind_dialogue",
  action: "rc3_script_edit_kind_action",
  reaction: "rc3_script_edit_kind_reaction",
};

const ERROR_KEYS: Record<string, TranslationKey> = {
  empty_text: "rc3_script_edit_error_empty_text",
  speaker_unknown: "rc3_script_edit_error_speaker_unknown",
  speaker_not_editable: "rc3_script_edit_error_speaker_not_editable",
  nothing_to_change: "rc3_script_edit_error_nothing_to_change",
  check_failed: "rc3_script_edit_error_check_failed",
  script_changed: "rc3_script_edit_error_script_changed",
  run_not_editable: "rc3_script_edit_error_run_not_editable",
  run_not_found: "rc3_script_edit_error_run_not_found",
  beat_not_found: "rc3_script_edit_error_beat_not_found",
  no_model_script: "rc3_script_edit_error_no_model_script",
  edit_limit: "rc3_script_edit_error_edit_limit",
  network_error: "rc3_script_edit_error_network_error",
  edit_failed: "rc3_script_edit_error_edit_failed",
};

function beatMap(script: Record<string, unknown> | null | undefined): Map<string, Beat> {
  const map = new Map<string, Beat>();
  for (const scene of scenesOf(script)) for (const beat of scene.beats ?? []) map.set(beat.beat_id, beat);
  return map;
}

const speakerOf = (beat: Beat | undefined): string => beat?.actor_refs?.[0] ?? "";

interface ScriptBeatEditorProps {
  run: Rc3Run;
  projectId: string;
  /** Step 2 UX: the line a Review action asked for. Each new `focusNonce` scrolls to it and marks it for a moment. */
  focusBeatId?: string | null;
  focusNonce?: number;
  /** Step 2 UX: keep a line's Save / Cancel row in view at the bottom of the scroll area while it is being edited. */
  stickyActions?: boolean;
  /** #1030 R8: open this beat's editor and scroll to it on mount, then call `onOpenDone`. */
  openBeatId?: string | null;
  onOpenDone?: () => void;
  /** #1070: `rows` is one compact row per line with a heading per scene (the Script step). `cards` as before. */
  variant?: "cards" | "rows";
  /** #1070: the lines only, with no edit or reset control (a run that is not ready). */
  readOnly?: boolean;
  /** `rows` only: names the places in the scene headings. */
  glossary?: IdConverterEntity[] | null;
}

/** How long a line asked for by the Review panel stays marked. */
const FOCUS_MARK_MS = 2400;

export function ScriptBeatEditor({
  run,
  projectId,
  focusBeatId = null,
  focusNonce = 0,
  stickyActions = false,
  openBeatId = null,
  onOpenDone,
  variant = "cards",
  readOnly = false,
  glossary = null,
}: ScriptBeatEditorProps) {
  const { t } = useLanguage();
  const correctionSignals = useRc3Config()?.correctionSignals === true;
  const { save, reset, pending, errorCodes, errorBeatId, conflict, clearError } = useRc3ScriptEdit({
    projectId,
    runId: run.id,
    baseDigest: run.views?.scriptDigest ?? null,
  });
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [draftSpeaker, setDraftSpeaker] = useState("");
  const [draftReason, setDraftReason] = useState("");
  // #1072: at most one chip; none by default.
  const [draftCategory, setDraftCategory] = useState<string | null>(null);
  const [confirmingReset, setConfirmingReset] = useState(false);
  const beatRefs = useRef(new Map<string, HTMLLIElement>());
  const rows = variant === "rows";
  const [markedId, setMarkedId] = useState<string | null>(null);

  // Step 2 UX: bring the asked-for line into view and mark it; the previous mark ends.
  useEffect(() => {
    if (!focusBeatId || focusNonce === 0) return;
    const el = beatRefs.current.get(focusBeatId);
    if (!el) return;
    // After the tab's first layout (it may have just opened), and at once: a long smooth scroll in a list that is still
    // settling can stop short. The mark shows where it landed.
    const frame = requestAnimationFrame(() => {
      el.scrollIntoView?.({ block: "center" });
      el.focus({ preventScroll: true });
    });
    setMarkedId(focusBeatId);
    const timer = setTimeout(() => setMarkedId(null), FOCUS_MARK_MS);
    return () => {
      cancelAnimationFrame(frame);
      clearTimeout(timer);
    };
  }, [focusBeatId, focusNonce]);

  const scenes = scenesOf(run.script);
  const originals = beatMap(run.modelScript);
  const entities =
    ((run.storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
  // Audit P2.2 (UX-13): names, never raw ids; a child and an adult stay apart; only characters speak.
  const labels = entityLabels(entities, (token) => variantWord(t, token));
  const nameOf = (id: string) => labels[id] ?? spellId(id);
  const speakers = entities.filter((e) => canSpeak(e.entity_id));

  const startEdit = (beat: Beat) => {
    clearError();
    setEditingId(beat.beat_id);
    setDraftText(beat.text);
    setDraftSpeaker(speakerOf(beat));
    setDraftReason("");
    setDraftCategory(null);
  };

  // #1030 R8: opened once per request; a beat the script no longer has just clears it.
  const openedRef = useRef<string | null>(null);
  useEffect(() => {
    if (!openBeatId || openedRef.current === openBeatId) return;
    openedRef.current = openBeatId;
    const beat = beatMap(run.script).get(openBeatId);
    if (beat) {
      if (!readOnly) startEdit(beat);
      beatRefs.current.get(openBeatId)?.scrollIntoView?.({ block: "center" });
    }
    onOpenDone?.();
    // startEdit only sets state; the open request is the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openBeatId, run.script, onOpenDone]);

  const handleSave = async (beat: Beat) => {
    const input: { text?: string; speaker?: string; reason?: string; category?: string } = {};
    if (draftText !== beat.text) input.text = draftText;
    if (beat.kind === "dialogue" && draftSpeaker && draftSpeaker !== speakerOf(beat)) input.speaker = draftSpeaker;
    if (Object.keys(input).length === 0) {
      setEditingId(null);
      return;
    }
    if (draftReason.trim()) input.reason = draftReason.trim();
    if (correctionSignals && draftCategory) input.category = draftCategory;
    const result = await save(beat.beat_id, input);
    if (result.success) setEditingId(null);
  };

  const handleResetBeat = async (beatId: string) => {
    await reset(beatId);
  };

  const handleResetAll = async () => {
    const result = await reset();
    if (result.success) setConfirmingReset(false);
  };

  const renderErrors = (beatId: string | null) =>
    errorBeatId === beatId && errorCodes.length > 0 ? (
      <ul className="flex flex-wrap gap-2" role="alert">
        {errorCodes.map((code) => (
          <li key={code} className="rounded-full border border-status-failed/30 bg-status-failed/10 px-2.5 py-1 text-xs text-status-failed">
            {ERROR_KEYS[code] ? t(ERROR_KEYS[code]) : <span className="font-mono">{code}</span>}
          </li>
        ))}
      </ul>
    ) : null;

  const logLine = (edit: Rc3ScriptEdit): string => {
    const name = edit.by?.name ?? "";
    const beat = edit.beatId ?? "";
    if (edit.kind === "reset_all") return interpolate(t("rc3_script_edit_log_reset_all"), { name });
    if (edit.kind === "reset_beat") return interpolate(t("rc3_script_edit_log_reset_beat"), { name, beat });
    return interpolate(
      t(edit.field === "speaker" ? "rc3_script_edit_log_speaker" : "rc3_script_edit_log_text"),
      { name, beat }
    );
  };

  const edits = run.edits ?? [];
  // #1072: a stored category the page no longer lists (or an older one) shows as its raw ID, never as nothing.
  const correctionLabel = (id: string): string => {
    const known = RC3_CORRECTION_CATEGORIES.find((c) => c.id === id);
    return known ? t(known.key) : id;
  };
  const places = placeNames(glossary);
  const sectionTitle =
    "flex items-center gap-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle after:h-px after:flex-1 after:bg-line after:content-['']";

  const kindPill = (beat: Beat) => (
    <span className="justify-self-start rounded-full border border-line bg-white/[0.04] px-2 py-0.5 text-[11px] font-medium text-ink-muted">
      {KIND_KEYS[beat.kind] ? t(KIND_KEYS[beat.kind]) : beat.kind}
    </span>
  );

  const editedBadge = (
    <span className="rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-semibold text-brand-strong">
      {t("rc3_script_edit_badge")}
    </span>
  );

  const lineActions = (beat: Beat, changed: boolean) => (
    <>
      {changed && (
        <Button variant="ghost" size="sm" onClick={() => handleResetBeat(beat.beat_id)} disabled={pending}>
          <RotateCcw aria-hidden />
          {t("rc3_script_edit_reset_beat")}
        </Button>
      )}
      <Button variant="secondary" size="sm" onClick={() => startEdit(beat)} disabled={pending}>
        <PencilLine aria-hidden />
        {t("rc3_script_edit_button")}
      </Button>
    </>
  );

  const editForm = (beat: Beat) => {
    const dirty =
      draftText !== beat.text ||
      (beat.kind === "dialogue" && draftSpeaker !== "" && draftSpeaker !== speakerOf(beat));
    return (
      <div className="space-y-4 border-t border-line pt-4">
        <Field label={t("rc3_script_edit_text")}>
          <Textarea
            autoGrow
            maxRows={12}
            aria-label={t("rc3_script_edit_text")}
            className="px-3.5 py-2.5 text-small"
            rows={3}
            value={draftText}
            onChange={(e) => setDraftText(e.target.value)}
          />
        </Field>
        <div className="grid gap-4 md:grid-cols-2">
          {beat.kind === "dialogue" && (
            <Field label={t("rc3_script_edit_speaker")}>
              <NativeSelect
                aria-label={t("rc3_script_edit_speaker")}
                className="h-10 text-small"
                value={draftSpeaker}
                onChange={(e) => setDraftSpeaker(e.target.value)}
              >
                {/* A beat with no speaker would otherwise show the first entity as if chosen. */}
                {draftSpeaker === "" && (
                  <option value="" disabled>
                    {t("rc3_script_edit_speaker_placeholder")}
                  </option>
                )}
                {speakers
                  .concat(
                    // A beat whose current speaker is not a character keeps it on the list.
                    entities.filter((e) => e.entity_id === draftSpeaker && !canSpeak(e.entity_id))
                  )
                  .map((entity) => (
                    <option key={entity.entity_id} value={entity.entity_id}>
                      {nameOf(entity.entity_id)}
                    </option>
                  ))}
              </NativeSelect>
            </Field>
          )}
          <Field label={t("rc3_script_edit_reason")} className={cn(beat.kind !== "dialogue" && "md:col-span-2")}>
            <Input
              aria-label={t("rc3_script_edit_reason")}
              className="h-10 px-3.5 text-small"
              value={draftReason}
              onChange={(e) => setDraftReason(e.target.value)}
            />
          </Field>
          {correctionSignals && (
            <FilterTabs
              size="sm"
              className="md:col-span-2"
              label={t(RC3_CORRECTION_CHIPS_LABEL_KEY)}
              items={RC3_CORRECTION_CATEGORIES.map((c) => ({ value: c.id as string, label: t(c.key) }))}
              value={draftCategory ?? ""}
              onChange={(id) => setDraftCategory((current) => (current === id ? null : id))}
            />
          )}
        </div>
        <div
          className={cn(
            stickyActions && "sticky bottom-0 z-10 border-t border-line bg-surface-raised/95 py-3 backdrop-blur-xl",
            stickyActions && (rows ? "-mx-3 px-3" : "-mx-4 px-4")
          )}
          data-testid={stickyActions ? "beat-edit-actions" : undefined}
        >
          <FormActions status={dirty ? <UnsavedNote>{t("studio_form_unsaved")}</UnsavedNote> : null}>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                clearError();
                setEditingId(null);
              }}
              disabled={pending}
            >
              {t("rc3_script_edit_cancel")}
            </Button>
            <Button size="sm" onClick={() => handleSave(beat)} loading={pending}>
              {pending ? t("rc3_script_edit_saving") : t("rc3_script_edit_save")}
            </Button>
          </FormActions>
        </div>
      </div>
    );
  };

  const originalDetails = (original: Beat) => (
    <details className="rounded-xl bg-white/[0.03] px-3.5 py-2.5 text-xs leading-relaxed text-ink-muted">
      <summary className="cursor-pointer select-none font-medium text-ink-subtle transition-colors hover:text-ink">
        {t("rc3_script_edit_original")}
      </summary>
      <div className="mt-2 space-y-1">
        <p>{interpolate(t("rc3_script_edit_original_text"), { text: original.text })}</p>
        {original.kind === "dialogue" && (
          <p>
            {interpolate(t("rc3_script_edit_original_speaker"), {
              name: nameOf(speakerOf(original)),
            })}
          </p>
        )}
      </div>
    </details>
  );

  const renderBeat = (beat: Beat, sceneNumber: number, lineNumber: number) => {
    const original = originals.get(beat.beat_id);
    const changed =
      original !== undefined && (original.text !== beat.text || speakerOf(original) !== speakerOf(beat));
    const editing = !readOnly && editingId === beat.beat_id;
    const marked = markedId === beat.beat_id && !editing;
    const speakerNames = beat.actor_refs.map(nameOf).join(", ");
    const text = <p className="min-w-0 whitespace-pre-wrap text-small leading-relaxed text-ink">{beat.text}</p>;
    return (
      <li
        key={beat.beat_id}
        ref={(el) => {
          if (el) beatRefs.current.set(beat.beat_id, el);
          else beatRefs.current.delete(beat.beat_id);
        }}
        tabIndex={-1}
        data-beat-id={beat.beat_id}
        data-marked={markedId === beat.beat_id || undefined}
        className={cn(
          "scroll-mt-4 space-y-3 outline-none transition-[border-color,box-shadow,background-color] duration-200",
          rows
            ? cn(
                "px-3 py-3",
                editing && "bg-brand/[0.06]",
                marked && "bg-status-draft/[0.08] shadow-[inset_0_0_0_1px_rgb(var(--m-status-draft)/0.6)]"
              )
            : cn(
                "rounded-2xl border bg-white/[0.02] p-4",
                editing ? "border-brand-strong/40 shadow-[0_0_0_3px_rgb(var(--m-brand)/0.10)]" : "border-line hover:border-line-strong",
                marked && "border-status-draft/60 shadow-[0_0_0_3px_rgb(var(--m-status-draft)/0.18)]"
              )
        )}
      >
        {rows ? (
          <>
            {/* One line per row from md up; below it the meta line, the text and the actions stack. */}
            <div className="flex flex-col gap-2 md:grid md:grid-cols-[5.5rem_4rem_6rem_minmax(0,1fr)_auto] md:items-start md:gap-3">
              <div className="flex flex-wrap items-center gap-2 md:contents">
                <span className="flex flex-col items-start gap-1">
                  <span className="text-xs tabular-nums text-ink-subtle" title={beat.beat_id}>
                    {interpolate(t("rc3_script_row_label"), { s: sceneNumber, n: lineNumber })}
                  </span>
                  {changed && editedBadge}
                </span>
                {kindPill(beat)}
                <span className="min-w-0 break-words text-xs font-medium text-ink-muted">
                  {speakerNames || (beat.kind === "dialogue" ? t("rc3_screenplay_unknown_speaker") : "")}
                  {beat.delivery === "voiceover" && (
                    <span className="ml-1 text-ink-subtle">({t("rc3_screenplay_voiceover")})</span>
                  )}
                </span>
              </div>
              {!editing && text}
              {!editing && !readOnly && (
                <span className="flex flex-wrap items-center justify-end gap-1.5">{lineActions(beat, changed)}</span>
              )}
            </div>
            {editing && editForm(beat)}
          </>
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[11px] text-ink-subtle">{beat.beat_id}</span>
              {kindPill(beat)}
              {beat.actor_refs.length > 0 && <span className="text-xs font-medium text-ink-muted">{speakerNames}</span>}
              {changed && editedBadge}
              {!editing && !readOnly && (
                <span className="ml-auto flex items-center gap-1.5">{lineActions(beat, changed)}</span>
              )}
            </div>
            {editing ? editForm(beat) : text}
          </>
        )}

        {changed && original && originalDetails(original)}

        {renderErrors(beat.beat_id)}
      </li>
    );
  };

  const editLog =
    edits.length === 0 ? (
      <p className={cn("text-small text-ink-subtle", rows && "px-4 py-3")}>{t("rc3_script_edit_log_empty")}</p>
    ) : (
      <ul
        className={cn(
          "divide-y divide-line text-small text-ink-muted",
          !rows && "overflow-clip rounded-2xl border border-line bg-white/[0.02]"
        )}
      >
        {edits.map((edit, index) => (
          <li key={`${edit.newDigest}-${index}`} className="px-4 py-2.5">
            {logLine(edit)}
            {edit.reason ? (
              <span className="text-ink-subtle"> · {interpolate(t("rc3_script_edit_log_reason"), { reason: edit.reason })}</span>
            ) : null}
            {edit.category ? <span className="text-ink-subtle"> · {correctionLabel(edit.category)}</span> : null}
          </li>
        ))}
      </ul>
    );

  return (
    <div className="space-y-7">
      {!readOnly && <p className="max-w-3xl text-small leading-relaxed text-ink-muted">{t("rc3_script_edit_intro")}</p>}

      {conflict && (
        <div role="alert" className="rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-small font-medium text-status-draft">
          {t("rc3_script_edit_conflict")}
        </div>
      )}

      {run.edited && !readOnly && (
        <div
          className={cn(
            "flex flex-wrap items-center gap-2.5",
            confirmingReset && "rounded-2xl border border-status-draft/30 bg-status-draft/[0.08] px-4 py-3"
          )}
        >
          {confirmingReset ? (
            <>
              <span className="mr-auto text-small font-medium text-status-draft">{t("rc3_script_edit_reset_all_confirm")}</span>
              <Button variant="ghost" size="sm" onClick={() => setConfirmingReset(false)}>
                {t("rc3_script_edit_cancel")}
              </Button>
              <Button variant="danger" size="sm" onClick={handleResetAll} disabled={pending}>
                <RotateCcw aria-hidden />
                {t("rc3_script_edit_reset_all_yes")}
              </Button>
            </>
          ) : (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                clearError();
                setConfirmingReset(true);
              }}
              disabled={pending}
            >
              <RotateCcw aria-hidden />
              {t("rc3_script_edit_reset_all")}
            </Button>
          )}
          {renderErrors(null)}
        </div>
      )}

      {scenes.map((scene, sceneIndex) => {
        const lines = scene.beats.map((beat, lineIndex) => renderBeat(beat, sceneIndex + 1, lineIndex + 1));
        const sceneName = interpolate(t("rc3_script_edit_scene"), { n: sceneIndex + 1 });
        const sceneId = <span className="font-mono font-normal normal-case tracking-normal">{scene.scene_id}</span>;
        if (!rows) {
          return (
            <section key={scene.scene_id} className="space-y-3">
              <h4 className={sectionTitle}>
                <span className="shrink-0">
                  {sceneName} {sceneId}
                </span>
              </h4>
              <ul className="space-y-3">{lines}</ul>
            </section>
          );
        }
        const slug = sceneSlug(scene, places);
        return (
          <section
            key={scene.scene_id}
            className="rounded-2xl border border-line bg-white/[0.02]"
            data-testid={`script-rows-scene-${scene.scene_id}`}
          >
            <header className="space-y-1 rounded-t-2xl border-b border-line bg-white/[0.03] px-3 py-2.5">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h4 className="text-xs font-semibold text-brand-strong">{sceneName}</h4>
                <span className="text-[11px] text-ink-subtle">{sceneId}</span>
                {slug && (
                  <span className="min-w-0 text-small font-semibold text-ink" data-testid="script-rows-slug">
                    {slug}
                  </span>
                )}
                {scene.estimated_duration_sec ? (
                  <span className="ml-auto text-[11px] tabular-nums text-ink-subtle">
                    {interpolate(t("rc3_screenplay_duration"), { n: Math.round(scene.estimated_duration_sec) })}
                  </span>
                ) : null}
              </div>
              {scene.purpose && <p className="text-xs italic leading-relaxed text-ink-subtle">{scene.purpose}</p>}
            </header>
            <ul className="divide-y divide-line">{lines}</ul>
          </section>
        );
      })}

      {rows ? (
        <Disclosure title={t("rc3_script_edit_log")} variant="inline" bodyClassName="">
          {editLog}
        </Disclosure>
      ) : (
        <section className="space-y-3">
          <h4 className={sectionTitle}>{t("rc3_script_edit_log")}</h4>
          {editLog}
        </section>
      )}
    </div>
  );
}
