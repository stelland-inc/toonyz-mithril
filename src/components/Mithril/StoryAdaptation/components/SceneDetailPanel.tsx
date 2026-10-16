"use client";

import { useEffect, useMemo, useState } from "react";
import { X } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { joinActionScript } from "../../services/firestore/types";
import type { AdaptedScene, AdaptedClip } from "../../services/firestore/types";
import { Button } from "@/components/shadcnUI/Button";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { ClipCallbackLine } from "./ClipCallbackLine";
import { GlossaryIdWarning } from "../../shared/GlossaryIdWarning";
import { humanizeIdTokens } from "../../shared/displayName";
import { buildClipPositionMap } from "../utils/clipCallback";

interface SceneDetailPanelProps {
  scene: AdaptedScene;
  sceneIndex: number;
  /** All saved scenes, to resolve callback targets to their current position (#929). */
  scenes?: AdaptedScene[];
  onSave: (clips: AdaptedClip[]) => void | Promise<void>;
  onClose: () => void;
}

/** `characterEmotions` rendered as the 표정 single-line "name: emotion" form. */
function emotionsToText(emotions: Record<string, string> | undefined): string {
  return Object.entries(emotions ?? {})
    .map(([name, emotion]) => `${name}: ${emotion}`)
    .join(", ");
}

/** Inverse of emotionsToText. Entries without a colon are dropped. */
function textToEmotions(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const part of text.split(",")) {
    const idx = part.indexOf(":");
    if (idx === -1) continue;
    const name = part.slice(0, idx).trim();
    const emotion = part.slice(idx + 1).trim();
    if (name) out[name] = emotion;
  }
  return out;
}

/** 인물/아이템 — the clip's focus character and prop notes as one line. */
function subjectToText(clip: AdaptedClip): string {
  return [clip.focusCharacter, clip.propNotes].filter((v) => v?.trim()).join(" / ");
}

/**
 * Scene-detail editor (#594 STEP2). Opens in place of a scene's clip rows.
 *
 * Every field writes a canonical `AdaptedClip` property — there is no separate
 * scene-detail store — so what is edited here is the same data the storyboard
 * stage consumes. Edits are held in a local draft and only committed on 저장;
 * closing with X discards them.
 */
export function SceneDetailPanel({ scene, sceneIndex, scenes, onSave, onClose }: SceneDetailPanelProps) {
  const { t } = useLanguage();

  const [draft, setDraft] = useState<AdaptedClip[]>(scene.clips ?? []);
  const [saved, setSaved] = useState(false);

  // A different scene reusing this component must not keep the previous draft.
  useEffect(() => {
    setDraft(scene.clips ?? []);
    setSaved(false);
  }, [sceneIndex, scene.clips]);

  // Saved scenes with this scene's clips swapped for the live draft.
  const clipPositions = useMemo(
    () =>
      buildClipPositionMap(
        (scenes ?? []).map((s, i) => (i === sceneIndex ? { ...s, clips: draft } : s))
      ),
    [scenes, sceneIndex, draft]
  );

  const patchClip = (clipIndex: number, patch: Partial<AdaptedClip>) => {
    setDraft((prev) => prev.map((clip, i) => (i === clipIndex ? { ...clip, ...patch } : clip)));
    setSaved(false);
  };

  const handleSave = async () => {
    await onSave(draft);
    setSaved(true);
  };

  const inputClass =
    "block w-full h-auto rounded-md border-gray-300 bg-white p-2.5 !text-sm text-gray-900 focus-visible:border-[#619CD1] focus-visible:ring-[#619CD1] dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200";
  const labelClass = "mb-1.5 block text-sm font-semibold text-gray-800 dark:text-gray-200";

  const actionScript = joinActionScript(scene.actionScript).trim();

  return (
    <div className="space-y-6 bg-white px-4 py-4 dark:bg-gray-950/40">
      {/* Panel actions */}
      <div className="flex items-center justify-end gap-2">
        {saved && (
          <span className="text-xs text-green-600 dark:text-green-400">
            {t("story_adaptation_detail_saved")}
          </span>
        )}
        <Button
          type="button"
          onClick={handleSave}
          className="h-auto rounded-md bg-[#6E9E8E] px-4 py-1.5 text-sm font-medium hover:bg-[#5B8878]"
        >
          {t("story_adaptation_detail_save")}
        </Button>
        <Button
          type="button"
          size="icon"
          variant="ghost"
          onClick={onClose}
          aria-label={t("story_adaptation_detail_close")}
          className="h-auto w-auto rounded-md p-1.5 text-gray-500 hover:bg-gray-100 hover:text-gray-800 dark:text-gray-400 dark:hover:bg-gray-800 dark:hover:text-gray-200"
        >
          <X className="h-4 w-4" />
        </Button>
      </div>

      {/* Action Script — read-only prose from the stage-05 Pass A. */}
      {actionScript && (
        <div className="rounded border border-gray-200 bg-gray-50 px-3 py-2 dark:border-gray-800 dark:bg-gray-800/60">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-500">
            {t("story_adaptation_action_script")}
          </div>
          <p className="whitespace-pre-wrap text-xs leading-relaxed text-gray-700 dark:text-gray-300">
            {actionScript}
          </p>
        </div>
      )}

      {draft.length === 0 && (
        <p className="text-sm text-gray-400 dark:text-gray-600">
          {t("story_adaptation_no_clips")}
        </p>
      )}

      {draft.map((clip, clipIndex) => (
        <div key={clipIndex} className="space-y-4 border-t border-gray-200 pt-4 first:border-t-0 first:pt-0 dark:border-gray-800">
          <span className="inline-block rounded bg-gray-200 px-2 py-0.5 font-mono text-xs font-semibold text-gray-600 dark:bg-gray-700 dark:text-gray-300">
            {sceneIndex + 1}-{clipIndex + 1}
          </span>

          {/* 배경 → clip.backgroundContext */}
          <div>
            <label className={labelClass}>{t("story_adaptation_detail_background")}</label>
            <Textarea
              rows={2}
              className={`${inputClass} resize-none`}
              value={clip.backgroundContext ?? ""}
              onChange={(e) => patchClip(clipIndex, { backgroundContext: e.target.value || undefined })}
            />
          </div>

          {/* 주목지점 → focusCharacter+propNotes / action / characterEmotions / atmosphere */}
          <div>
            <span className={labelClass}>{t("story_adaptation_detail_focus_points")}</span>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div>
                <span className="mb-1 flex items-center gap-1.5 text-xs text-gray-600 dark:text-gray-400">
                  <span className="h-1 w-1 rounded-full bg-gray-400 dark:bg-gray-500" />
                  {t("story_adaptation_detail_focus_subject")}
                </span>
                <Input
                  type="text"
                  className={inputClass}
                  value={subjectToText(clip)}
                  placeholder={t("story_adaptation_detail_subject_placeholder")}
                  onChange={(e) => {
                    const [focus, ...rest] = e.target.value.split("/");
                    patchClip(clipIndex, {
                      focusCharacter: focus.trim() || undefined,
                      propNotes: rest.join("/").trim() || undefined,
                    });
                  }}
                />
              </div>

              <div>
                <span className="mb-1 flex items-center gap-1.5 text-xs text-gray-600 dark:text-gray-400">
                  <span className="h-1 w-1 rounded-full bg-gray-400 dark:bg-gray-500" />
                  {t("story_adaptation_detail_focus_action")}
                </span>
                <Input
                  type="text"
                  className={inputClass}
                  value={clip.action}
                  onChange={(e) => patchClip(clipIndex, { action: e.target.value })}
                />
              </div>

              <div>
                <span className="mb-1 flex items-center gap-1.5 text-xs text-gray-600 dark:text-gray-400">
                  <span className="h-1 w-1 rounded-full bg-gray-400 dark:bg-gray-500" />
                  {t("story_adaptation_detail_focus_expression")}
                </span>
                <Input
                  type="text"
                  className={inputClass}
                  value={emotionsToText(clip.characterEmotions)}
                  placeholder={t("story_adaptation_detail_emotions_placeholder")}
                  onChange={(e) => patchClip(clipIndex, { characterEmotions: textToEmotions(e.target.value) })}
                />
              </div>

              <div>
                <span className="mb-1 flex items-center gap-1.5 text-xs text-gray-600 dark:text-gray-400">
                  <span className="h-1 w-1 rounded-full bg-gray-400 dark:bg-gray-500" />
                  {t("story_adaptation_detail_focus_mood")}
                </span>
                <Input
                  type="text"
                  className={inputClass}
                  value={clip.atmosphere}
                  onChange={(e) => patchClip(clipIndex, { atmosphere: e.target.value })}
                />
              </div>
            </div>
            {scenes && (
              <div className="mt-2">
                <ClipCallbackLine clip={clip} positions={clipPositions} />
              </div>
            )}
          </div>

          {/* 나레이션 → clip.internalThought */}
          <div>
            <label className={labelClass}>{t("story_adaptation_detail_narration")}</label>
            <Textarea
              rows={2}
              className={`${inputClass} resize-none`}
              value={clip.internalThought ?? ""}
              onChange={(e) => patchClip(clipIndex, { internalThought: e.target.value || undefined })}
            />
            <GlossaryIdWarning text={clip.internalThought} />
          </div>

          {/* 트레일러 스크립트 → clip.dialogue */}
          <div>
            <label className={labelClass}>
              {t("story_adaptation_detail_trailer_script")}
              {clip.speaker ? ` (${t("glossary_id_speaker")}: ${humanizeIdTokens(clip.speaker)})` : ""}
            </label>
            <Textarea
              rows={3}
              className={`${inputClass} resize-none`}
              value={clip.dialogue ?? ""}
              onChange={(e) => patchClip(clipIndex, { dialogue: e.target.value || undefined })}
            />
            <GlossaryIdWarning text={clip.dialogue} />
          </div>
        </div>
      ))}
    </div>
  );
}
