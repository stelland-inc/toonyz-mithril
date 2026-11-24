"use client";

import { useEffect, useRef, useState } from "react";
import { canSpeak, entityLabels, spellId } from "../utils/entityLabels";
import { variantWord } from "./variantWord";
import { PencilLine, RotateCcw } from "lucide-react";
import { Button, Field, Input, NativeSelect, Textarea, cn } from "@/ui";
import { FormActions, UnsavedNote } from "@/features/studio/Workspace";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3Run, Rc3ScriptEdit } from "../../services/firestore/types";
import { useRc3ScriptEdit } from "../hooks/useRc3ScriptEdit";

/**
 * Beat editor for a ready RC3 run (#995). One beat at a time: text for every kind, speaker
 * for dialogue only. The backend checks every save; a failed check shows its codes under the
 * beat and nothing is written. The run subscription brings the saved script back.
 */

interface Beat {
  beat_id: string;
  kind: string;
  text: string;
  actor_refs: string[];
}

interface Scene {
  scene_id: string;
  beats: Beat[];
}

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

function scenesOf(script: Record<string, unknown> | null | undefined): Scene[] {
  const scenes = (script as { scenes?: Scene[] } | null | undefined)?.scenes;
  return Array.isArray(scenes) ? scenes : [];
}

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
}: ScriptBeatEditorProps) {
  const { t } = useLanguage();
  const { save, reset, pending, errorCodes, errorBeatId, conflict, clearError } = useRc3ScriptEdit({
    projectId,
    runId: run.id,
    baseDigest: run.views?.scriptDigest ?? null,
  });
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [draftSpeaker, setDraftSpeaker] = useState("");
  const [draftReason, setDraftReason] = useState("");
  const [confirmingReset, setConfirmingReset] = useState(false);
  const beatRefs = useRef(new Map<string, HTMLLIElement>());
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
  };

  // #1030 R8: opened once per request; a beat the script no longer has just clears it.
  const openedRef = useRef<string | null>(null);
  useEffect(() => {
    if (!openBeatId || openedRef.current === openBeatId) return;
    openedRef.current = openBeatId;
    const beat = beatMap(run.script).get(openBeatId);
    if (beat) {
      startEdit(beat);
      beatRefs.current.get(openBeatId)?.scrollIntoView?.({ block: "center" });
    }
    onOpenDone?.();
    // startEdit only sets state; the open request is the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openBeatId, run.script, onOpenDone]);

  const handleSave = async (beat: Beat) => {
    const input: { text?: string; speaker?: string; reason?: string } = {};
    if (draftText !== beat.text) input.text = draftText;
    if (beat.kind === "dialogue" && draftSpeaker && draftSpeaker !== speakerOf(beat)) input.speaker = draftSpeaker;
    if (Object.keys(input).length === 0) {
      setEditingId(null);
      return;
    }
    if (draftReason.trim()) input.reason = draftReason.trim();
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
  const sectionTitle =
    "flex items-center gap-3 text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle after:h-px after:flex-1 after:bg-line after:content-['']";

  return (
    <div className="space-y-7">
      <p className="max-w-3xl text-small leading-relaxed text-ink-muted">{t("rc3_script_edit_intro")}</p>

      {conflict && (
        <div role="alert" className="rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3 text-small font-medium text-status-draft">
          {t("rc3_script_edit_conflict")}
        </div>
      )}

      {run.edited && (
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

      {scenes.map((scene, sceneIndex) => (
        <section key={scene.scene_id} className="space-y-3">
          <h4 className={sectionTitle}>
            <span className="shrink-0">
              {interpolate(t("rc3_script_edit_scene"), { n: sceneIndex + 1 })}{" "}
              <span className="font-mono font-normal normal-case tracking-normal">{scene.scene_id}</span>
            </span>
          </h4>
          <ul className="space-y-3">
            {scene.beats.map((beat) => {
              const original = originals.get(beat.beat_id);
              const changed =
                original !== undefined &&
                (original.text !== beat.text || speakerOf(original) !== speakerOf(beat));
              const editing = editingId === beat.beat_id;
              const dirty =
                editing &&
                (draftText !== beat.text ||
                  (beat.kind === "dialogue" && draftSpeaker !== "" && draftSpeaker !== speakerOf(beat)));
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
                    "scroll-mt-4 space-y-3 rounded-2xl border bg-white/[0.02] p-4 outline-none transition-[border-color,box-shadow] duration-200",
                    editing ? "border-brand-strong/40 shadow-[0_0_0_3px_rgb(var(--m-brand)/0.10)]" : "border-line hover:border-line-strong",
                    markedId === beat.beat_id && !editing && "border-status-draft/60 shadow-[0_0_0_3px_rgb(var(--m-status-draft)/0.18)]"
                  )}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-[11px] text-ink-subtle">{beat.beat_id}</span>
                    <span className="rounded-full border border-line bg-white/[0.04] px-2 py-0.5 text-[11px] font-medium text-ink-muted">
                      {KIND_KEYS[beat.kind] ? t(KIND_KEYS[beat.kind]) : beat.kind}
                    </span>
                    {beat.actor_refs?.length > 0 && (
                      <span className="text-xs font-medium text-ink-muted">{beat.actor_refs.map(nameOf).join(", ")}</span>
                    )}
                    {changed && (
                      <span className="rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-semibold text-brand-strong">
                        {t("rc3_script_edit_badge")}
                      </span>
                    )}
                    {!editing && (
                      <span className="ml-auto flex items-center gap-1.5">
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
                      </span>
                    )}
                  </div>

                  {editing ? (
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
                      </div>
                      <div
                        className={cn(
                          stickyActions &&
                            "sticky bottom-0 z-10 -mx-4 border-t border-line bg-surface-raised/95 px-4 py-3 backdrop-blur-xl"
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
                  ) : (
                    <p className="whitespace-pre-wrap text-small leading-relaxed text-ink">{beat.text}</p>
                  )}

                  {changed && original && (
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
                  )}

                  {renderErrors(beat.beat_id)}
                </li>
              );
            })}
          </ul>
        </section>
      ))}

      <section className="space-y-3">
        <h4 className={sectionTitle}>{t("rc3_script_edit_log")}</h4>
        {edits.length === 0 ? (
          <p className="text-small text-ink-subtle">{t("rc3_script_edit_log_empty")}</p>
        ) : (
          <ul className="divide-y divide-line overflow-clip rounded-2xl border border-line bg-white/[0.02] text-small text-ink-muted">
            {edits.map((edit, index) => (
              <li key={`${edit.newDigest}-${index}`} className="px-4 py-2.5">
                {logLine(edit)}
                {edit.reason ? (
                  <span className="text-ink-subtle"> · {interpolate(t("rc3_script_edit_log_reason"), { reason: edit.reason })}</span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
