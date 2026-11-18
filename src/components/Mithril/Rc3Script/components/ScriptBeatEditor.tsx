"use client";

import { useEffect, useRef, useState } from "react";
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
  /** #1030 R8: open this beat's editor and scroll to it on mount, then call `onFocusDone`. */
  focusBeatId?: string | null;
  onFocusDone?: () => void;
}

export function ScriptBeatEditor({ run, projectId, focusBeatId = null, onFocusDone }: ScriptBeatEditorProps) {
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

  const scenes = scenesOf(run.script);
  const originals = beatMap(run.modelScript);
  const entities =
    ((run.storyPack as { entities?: Array<{ entity_id: string; display_name?: string }> } | null)?.entities) ?? [];
  const nameOf = (id: string) => entities.find((e) => e.entity_id === id)?.display_name || id;

  const startEdit = (beat: Beat) => {
    clearError();
    setEditingId(beat.beat_id);
    setDraftText(beat.text);
    setDraftSpeaker(speakerOf(beat));
    setDraftReason("");
  };

  // Opened once per focus request; a beat the script no longer has just clears it.
  const listRef = useRef<HTMLDivElement | null>(null);
  const focusedRef = useRef<string | null>(null);
  useEffect(() => {
    if (!focusBeatId || focusedRef.current === focusBeatId) return;
    focusedRef.current = focusBeatId;
    const beat = beatMap(run.script).get(focusBeatId);
    if (beat) {
      startEdit(beat);
      const el = Array.from(listRef.current?.querySelectorAll<HTMLElement>("[data-beat-id]") ?? []).find(
        (node) => node.dataset.beatId === focusBeatId
      );
      el?.scrollIntoView?.({ block: "center" });
    }
    onFocusDone?.();
    // startEdit only sets state; the focus request is the trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusBeatId, run.script, onFocusDone]);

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
    <div className="space-y-7" ref={listRef}>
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
                  data-beat-id={beat.beat_id}
                  className={cn(
                    "space-y-3 rounded-2xl border bg-white/[0.02] p-4 transition-[border-color,box-shadow] duration-200",
                    editing ? "border-brand-strong/40 shadow-[0_0_0_3px_rgb(var(--m-brand)/0.10)]" : "border-line hover:border-line-strong"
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
                              {entities.map((entity) => (
                                <option key={entity.entity_id} value={entity.entity_id}>
                                  {entity.display_name || entity.entity_id}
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
