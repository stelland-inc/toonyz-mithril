"use client";

import { useEffect, useRef, useState } from "react";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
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
          <li key={code} className="rounded bg-red-100 px-2 py-0.5 text-xs text-red-700 dark:bg-red-900/40 dark:text-red-300">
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

  return (
    <div className="space-y-4" ref={listRef}>
      <p className="text-sm text-gray-600 dark:text-gray-400">{t("rc3_script_edit_intro")}</p>

      {conflict && (
        <div role="alert" className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
          {t("rc3_script_edit_conflict")}
        </div>
      )}

      {run.edited && (
        <div className="flex flex-wrap items-center gap-2">
          {confirmingReset ? (
            <>
              <span className="text-sm text-gray-700 dark:text-gray-300">{t("rc3_script_edit_reset_all_confirm")}</span>
              <Button className="h-auto px-3 py-1 text-sm" onClick={handleResetAll} disabled={pending}>
                {t("rc3_script_edit_reset_all_yes")}
              </Button>
              <Button variant="outline" className="h-auto px-3 py-1 text-sm" onClick={() => setConfirmingReset(false)}>
                {t("rc3_script_edit_cancel")}
              </Button>
            </>
          ) : (
            <Button
              variant="outline"
              className="h-auto px-3 py-1 text-sm"
              onClick={() => {
                clearError();
                setConfirmingReset(true);
              }}
              disabled={pending}
            >
              {t("rc3_script_edit_reset_all")}
            </Button>
          )}
          {renderErrors(null)}
        </div>
      )}

      {scenes.map((scene, sceneIndex) => (
        <section key={scene.scene_id} className="space-y-2">
          <h4 className="text-sm font-bold text-gray-700 dark:text-gray-300">
            {interpolate(t("rc3_script_edit_scene"), { n: sceneIndex + 1 })}{" "}
            <span className="font-mono text-xs font-normal text-gray-500">{scene.scene_id}</span>
          </h4>
          <ul className="space-y-2">
            {scene.beats.map((beat) => {
              const original = originals.get(beat.beat_id);
              const changed =
                original !== undefined &&
                (original.text !== beat.text || speakerOf(original) !== speakerOf(beat));
              const editing = editingId === beat.beat_id;
              return (
                <li key={beat.beat_id} data-beat-id={beat.beat_id} className="space-y-1 rounded border border-gray-200 px-3 py-2 dark:border-gray-700">
                  <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500 dark:text-gray-400">
                    <span className="font-mono">{beat.beat_id}</span>
                    <span>{KIND_KEYS[beat.kind] ? t(KIND_KEYS[beat.kind]) : beat.kind}</span>
                    {beat.actor_refs?.length > 0 && <span>{beat.actor_refs.map(nameOf).join(", ")}</span>}
                    {changed && (
                      <span className="rounded-full bg-blue-100 px-2 py-0.5 font-bold text-blue-700 dark:bg-blue-900/40 dark:text-blue-300">
                        {t("rc3_script_edit_badge")}
                      </span>
                    )}
                  </div>

                  {editing ? (
                    <div className="space-y-2">
                      <label className="block text-xs font-bold text-gray-600 dark:text-gray-400">
                        {t("rc3_script_edit_text")}
                        <textarea
                          aria-label={t("rc3_script_edit_text")}
                          className="mt-1 w-full rounded border border-gray-300 p-2 text-sm font-normal dark:border-gray-600 dark:bg-gray-900"
                          rows={3}
                          value={draftText}
                          onChange={(e) => setDraftText(e.target.value)}
                        />
                      </label>
                      {beat.kind === "dialogue" && (
                        <label className="block text-xs font-bold text-gray-600 dark:text-gray-400">
                          {t("rc3_script_edit_speaker")}
                          <select
                            aria-label={t("rc3_script_edit_speaker")}
                            className="mt-1 block rounded border border-gray-300 p-1 text-sm font-normal dark:border-gray-600 dark:bg-gray-900"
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
                          </select>
                        </label>
                      )}
                      <label className="block text-xs font-bold text-gray-600 dark:text-gray-400">
                        {t("rc3_script_edit_reason")}
                        <input
                          aria-label={t("rc3_script_edit_reason")}
                          className="mt-1 w-full rounded border border-gray-300 p-1 text-sm font-normal dark:border-gray-600 dark:bg-gray-900"
                          value={draftReason}
                          onChange={(e) => setDraftReason(e.target.value)}
                        />
                      </label>
                      <div className="flex gap-2">
                        <Button className="h-auto gap-2 px-3 py-1 text-sm" onClick={() => handleSave(beat)} disabled={pending}>
                          {pending && <Loader2 className="h-3 w-3 animate-spin" />}
                          {pending ? t("rc3_script_edit_saving") : t("rc3_script_edit_save")}
                        </Button>
                        <Button
                          variant="outline"
                          className="h-auto px-3 py-1 text-sm"
                          onClick={() => {
                            clearError();
                            setEditingId(null);
                          }}
                          disabled={pending}
                        >
                          {t("rc3_script_edit_cancel")}
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <p className="whitespace-pre-wrap text-sm text-gray-800 dark:text-gray-200">{beat.text}</p>
                      <div className="flex gap-2">
                        <Button
                          variant="outline"
                          className="h-auto px-2 py-0.5 text-xs"
                          onClick={() => startEdit(beat)}
                          disabled={pending}
                        >
                          {t("rc3_script_edit_button")}
                        </Button>
                        {changed && (
                          <Button
                            variant="outline"
                            className="h-auto px-2 py-0.5 text-xs"
                            onClick={() => handleResetBeat(beat.beat_id)}
                            disabled={pending}
                          >
                            {t("rc3_script_edit_reset_beat")}
                          </Button>
                        )}
                      </div>
                    </>
                  )}

                  {changed && original && (
                    <details className="text-xs text-gray-600 dark:text-gray-400">
                      <summary className="cursor-pointer">{t("rc3_script_edit_original")}</summary>
                      <p>{interpolate(t("rc3_script_edit_original_text"), { text: original.text })}</p>
                      {original.kind === "dialogue" && (
                        <p>
                          {interpolate(t("rc3_script_edit_original_speaker"), {
                            name: nameOf(speakerOf(original)),
                          })}
                        </p>
                      )}
                    </details>
                  )}

                  {renderErrors(beat.beat_id)}
                </li>
              );
            })}
          </ul>
        </section>
      ))}

      <section className="space-y-1">
        <h4 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_script_edit_log")}</h4>
        {edits.length === 0 ? (
          <p className="text-sm text-gray-500 dark:text-gray-400">{t("rc3_script_edit_log_empty")}</p>
        ) : (
          <ul className="space-y-1 text-sm text-gray-700 dark:text-gray-300">
            {edits.map((edit, index) => (
              <li key={`${edit.newDigest}-${index}`}>
                {logLine(edit)}
                {edit.reason ? (
                  <span className="text-gray-500"> · {interpolate(t("rc3_script_edit_log_reason"), { reason: edit.reason })}</span>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
