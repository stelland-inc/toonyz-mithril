"use client";

import { useContext, useEffect, useMemo, useState } from "react";
import { ChevronDown, Clock, Download, Film, Loader2, MapPin, MessageSquare, Search, Users } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import { ReadingContext, ReadingText } from "./components/ReadingText";
import { humanizeIdTokens } from "../shared/displayName";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from "@/components/shadcnUI/Dialog";
import { Button } from "@/components/shadcnUI/Button";
import { Input } from "@/components/shadcnUI/Input";
import { Textarea } from "@/components/shadcnUI/Textarea";
import type { AdaptedClip, AdaptedScene, FinalShot } from "../services/firestore/types";
import { shotTypeLabel, cameraMovementLabel, transitionLabel } from "./utils/cinematicLabels";
import { GlossaryIdWarning } from "../shared/GlossaryIdWarning";
import {
  changedSceneIndices,
  computeStoryboardTotals,
  finalShotsByClipUid,
  formatSeconds,
  sceneMatchesQuery,
  sceneSeconds,
} from "./utils/storyboardPopup";
import {
  buildFullStoryboardText,
  buildStoryboardFileName,
  buildStoryboardSections,
  type FinalShotTexts,
  type FullStoryboardLabels,
  type StoryboardTextFormat,
} from "./utils/fullStoryboardText";
import { formatFinalShot } from "./utils/finalShotText";

interface StoryboardPopupProps {
  open: boolean;
  /** The current part's persisted scenes. The popup edits a local copy of these. */
  scenes: AdaptedScene[];
  /** Commits the full edited scene list through the page's existing save path. */
  onSave?: (scenes: AdaptedScene[], changedIndices: number[]) => Promise<void>;
  /** View-only: no inline editing, no save/cancel - just a close button. */
  readOnly?: boolean;
  onClose: () => void;
  /** Old behaviour of the header button — jump to the video-script stage. */
  onGoToVideoScript?: () => void;
  /** Used for the download filename. */
  projectName?: string;
  /** 1-based part number, used for the download filename. */
  partNumber: number;
  /**
   * The same part's storyboard scenes (#969). Their clips carry the final shot Direction Analysis
   * saved, joined to the adapted clips by `clipUid`. Absent before a storyboard exists.
   */
  storyboardScenes?: Array<{ clips: Array<{ clipUid?: string; directionAnalysis?: { finalShot?: FinalShot | null } }> }>;
}

const fieldCls =
  "h-auto w-full rounded-md border-gray-700 bg-gray-950 px-2.5 py-1.5 !text-sm text-gray-100 placeholder:text-gray-600 focus-visible:border-[#619CD1] focus-visible:ring-1 focus-visible:ring-[#619CD1]/40";
const labelCls = "mb-1 block text-[11px] font-semibold tracking-wide text-gray-400";

function Chip({ icon, children }: { icon?: React.ReactNode; children: React.ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-gray-700 bg-gray-800/70 px-2 py-0.5 text-[11px] text-gray-300">
      {icon}
      {children}
    </span>
  );
}

function EditableText({
  readOnly,
  value,
  onChange,
  multiline,
  rows,
  placeholder,
  className,
  textClassName = "text-sm text-gray-100",
}: {
  readOnly: boolean;
  value: string;
  onChange: (value: string) => void;
  multiline?: boolean;
  rows?: number;
  placeholder?: string;
  className: string;
  textClassName?: string;
}) {
  const reading = useContext(ReadingContext);
  const [editing, setEditing] = useState(false);
  const showReading = !!reading?.active && !!value.trim();

  if (readOnly || (showReading && !editing)) {
    const display = showReading ? reading!.getDisplay(value, undefined) : null;
    const shown = humanizeIdTokens(display?.isTranslated ? display.text : value);
    const clickable = !readOnly && showReading;
    return (
      <p
        ref={(el) => { if (showReading) reading!.registerNode(el, value, "video"); }}
        onClick={clickable ? () => setEditing(true) : undefined}
        className={`whitespace-pre-wrap break-words ${textClassName} ${
          clickable ? "cursor-text rounded border border-dashed border-transparent px-1 -mx-1 hover:border-gray-600" : ""
        }`}
      >
        {shown || "-"}
      </p>
    );
  }
  const stopEditing = () => setEditing(false);
  return multiline ? (
    <Textarea rows={rows} value={value} placeholder={placeholder} autoFocus={editing} onBlur={stopEditing} onChange={(e) => onChange(e.target.value)} className={className} />
  ) : (
    <Input value={value} placeholder={placeholder} autoFocus={editing} onBlur={stopEditing} onChange={(e) => onChange(e.target.value)} className={className} />
  );
}

function clipWhere(clip: AdaptedClip, scene: AdaptedScene): string | undefined {
  const place = clip.location ?? scene.environment?.location;
  return [place, clip.timeOfDay ?? scene.environment?.timeOfDay].filter(Boolean).join(" · ") || undefined;
}

export function StoryboardPopup({ open, scenes, onSave, readOnly = false, onClose, onGoToVideoScript, projectName, partNumber, storyboardScenes }: StoryboardPopupProps) {
  const { t, language } = useLanguage();
  const { currentProjectId } = useProject();
  const reading = usePromptReadingTranslation(currentProjectId);
  const labelLang = language === 'ko' ? 'ko' : 'en';
  const [draft, setDraft] = useState<AdaptedScene[]>(scenes);
  const [selected, setSelected] = useState(0);
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(false);
  const [openDetails, setOpenDetails] = useState<Record<number, boolean>>({});
  const [view, setView] = useState<"summary" | "full">("summary");
  const [downloadMenu, setDownloadMenu] = useState(false);

  // Fresh draft every time the popup opens (the page's scenes are the source of truth).
  useEffect(() => {
    if (!open) return;
    setDraft(scenes);
    setSelected(0);
    setQuery("");
    setError(false);
    setOpenDetails({});
    setView("summary");
    setDownloadMenu(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const changed = useMemo(() => changedSceneIndices(scenes, draft), [scenes, draft]);
  const dirty = !readOnly && changed.length > 0;
  const totals = useMemo(() => computeStoryboardTotals(draft), [draft]);
  const visible = useMemo(
    () => draft.map((scene, index) => ({ scene, index })).filter(({ scene }) => sceneMatchesQuery(scene, query)),
    [draft, query]
  );

  const current = draft[selected] as AdaptedScene | undefined;

  const patchScene = (index: number, patch: Partial<AdaptedScene>) =>
    setDraft((prev) => prev.map((scene, i) => (i === index ? { ...scene, ...patch } : scene)));

  const patchClip = (sceneIndex: number, clipIndex: number, patch: Partial<AdaptedClip>) =>
    setDraft((prev) =>
      prev.map((scene, i) =>
        i !== sceneIndex
          ? scene
          : { ...scene, clips: (scene.clips ?? []).map((clip, ci) => (ci === clipIndex ? { ...clip, ...patch } : clip)) }
      )
    );

  const labels = useMemo<FullStoryboardLabels>(
    () => ({
      scene: t("story_adaptation_scene"),
      clip: t("story_adaptation_popup_f_clip"),
      summary: t("story_adaptation_popup_scene_summary"),
      characters: t("story_adaptation_clip_characters_featured"),
      location: t("story_adaptation_popup_f_location"),
      timeOfDay: t("story_adaptation_popup_f_time_of_day"),
      weather: t("story_adaptation_popup_f_weather"),
      duration: t("story_adaptation_popup_f_duration"),
      seconds: t("story_adaptation_popup_seconds"),
      hookType: t("story_adaptation_popup_f_hook_type"),
      intent: t("story_adaptation_popup_f_intent"),
      emotion: t("story_adaptation_popup_f_emotion"),
      approach: t("story_adaptation_popup_f_approach"),
      actionScript: t("story_adaptation_action_script"),
      sourceExcerpt: t("story_adaptation_popup_f_source_excerpt"),
      compressionNote: t("story_adaptation_popup_f_compression_note"),
      sourceSegmentId: t("story_adaptation_popup_f_source_segment_id"),
      rhythm: t("story_adaptation_popup_f_rhythm"),
      movement: t("story_adaptation_popup_f_movement"),
      transition: t("story_adaptation_popup_transition"),
      soundCue: t("story_adaptation_popup_sound"),
      conversionReason: t("story_adaptation_popup_f_conversion_reason"),
      action: t("story_adaptation_clip_action"),
      narrative: t("story_adaptation_popup_f_narrative"),
      dialogue: t("story_adaptation_popup_dialogue"),
      narration: t("story_adaptation_popup_narration"),
      emotionalBeat: t("story_adaptation_clip_emotional_beat"),
      characterEmotions: t("story_adaptation_clip_character_emotions"),
      shot: t("story_adaptation_popup_shot"),
      finalShot: t("story_adaptation_export_final_shot"),
      camera: t("story_adaptation_popup_camera"),
      cameraSpeed: t("story_adaptation_popup_f_camera_speed"),
      background: t("story_adaptation_clip_background_context"),
      atmosphere: t("story_adaptation_clip_atmosphere"),
      lighting: t("story_adaptation_popup_f_lighting"),
      palette: t("story_adaptation_popup_f_palette"),
      props: t("story_adaptation_clip_prop_notes"),
      sound: t("story_adaptation_popup_sound"),
      noClips: t("story_adaptation_no_clips"),
    }),
    [t]
  );
  const finalShots = useMemo(() => finalShotsByClipUid(storyboardScenes), [storyboardScenes]);
  const finalShotTexts = useMemo(() => {
    const out: FinalShotTexts = {};
    for (const [uid, finalShot] of Object.entries(finalShots)) {
      const text = formatFinalShot(finalShot, labelLang, t);
      if (text) out[uid] = { shot: text.shot ?? "", camera: text.camera ?? undefined };
    }
    return out;
  }, [finalShots, labelLang, t]);
  const fullSections = useMemo(
    () => (view === "full" ? buildStoryboardSections(draft, labels, finalShotTexts) : []),
    [view, draft, labels, finalShotTexts]
  );

  /** Downloads the CURRENT DRAFT shown in the popup (labelled in the file when unsaved). */
  const handleDownload = (format: StoryboardTextFormat) => {
    const text = buildFullStoryboardText(draft, {
      format,
      labels,
      title: projectName ? `${projectName} - ${t("story_adaptation_popup_title")} (Part ${partNumber})` : undefined,
      note: dirty ? t("story_adaptation_popup_note_draft") : t("story_adaptation_popup_note_saved"),
      finalShots: finalShotTexts,
    });
    const mime = format === "md" ? "text/markdown" : "text/plain";
    const blob = new Blob([text], { type: `${mime};charset=utf-8;` });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = buildStoryboardFileName(projectName, partNumber, format);
    link.click();
    URL.revokeObjectURL(link.href);
    setDownloadMenu(false);
  };

  const jumpToScene = (index: number) => {
    setSelected(index);
    if (view === "full") {
      document.getElementById(`sb-full-${index}`)?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  };

  const requestClose = () => {
    if (saving) return;
    if (dirty && !confirm(t("story_adaptation_popup_discard_confirm"))) return;
    onClose();
  };

  const handleSave = async () => {
    if (!onSave) return;
    setSaving(true);
    setError(false);
    try {
      await onSave(draft, changed);
      onClose();
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  };

  const handleGoToVideoScript = () => {
    if (!onGoToVideoScript) return;
    if (dirty && !confirm(t("story_adaptation_popup_discard_confirm"))) return;
    onClose();
    onGoToVideoScript();
  };

  return (
    <ReadingContext.Provider value={reading}>
    <Dialog open={open} onOpenChange={(next) => { if (!next) requestClose(); }}>
      <DialogContent
        className="flex h-[88vh] max-w-6xl flex-col gap-0 overflow-hidden border-gray-700 bg-gray-900 p-0 text-gray-100"
        showCloseButton
      >
        {/* Header + totals + search */}
        <div className="space-y-3 border-b border-gray-800 px-5 pb-3 pt-4 pr-12">
          <div className="flex flex-wrap items-center gap-3">
            <DialogTitle className="text-lg text-gray-100">{t("story_adaptation_popup_title")}</DialogTitle>
            {dirty && (
              <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                {t("story_adaptation_popup_unsaved")} ({changed.length})
              </span>
            )}
          </div>
          <DialogDescription className="text-xs text-gray-400">
            {t("story_adaptation_popup_description")}
          </DialogDescription>
          <div className="flex flex-wrap items-center gap-2">
            <Chip icon={<Film className="h-3 w-3" />}>
              {totals.sceneCount} {t("story_adaptation_scenes_suffix")}
            </Chip>
            <Chip>
              {totals.clipCount} {t("story_adaptation_clips_suffix")}
            </Chip>
            <Chip icon={<Clock className="h-3 w-3" />}>
              {t("story_adaptation_popup_total_duration")} {formatSeconds(totals.totalSeconds)}
            </Chip>
            <div className="inline-flex overflow-hidden rounded-md border border-gray-700 text-xs">
              {(["summary", "full"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setView(mode)}
                  className={`px-2.5 py-1 ${view === mode ? "bg-[#619CD1] text-white" : "text-gray-300 hover:bg-gray-800"}`}
                >
                  {t(mode === "summary" ? "story_adaptation_popup_view_summary" : "story_adaptation_popup_view_full")}
                </button>
              ))}
            </div>
            <div className="relative">
              <Button
                type="button"
                variant="outline"
                onClick={() => setDownloadMenu((prev) => !prev)}
                className="h-auto gap-1 border-gray-600 bg-transparent px-2.5 py-1 text-xs text-gray-200 hover:bg-gray-800"
              >
                <Download className="h-3.5 w-3.5" />
                {t("story_adaptation_popup_download")}
              </Button>
              {downloadMenu && (
                <div className="absolute left-0 top-full z-10 mt-1 w-52 rounded-md border border-gray-700 bg-gray-900 p-1 shadow-lg">
                  <p className="px-2 py-1 text-[10px] text-gray-500">
                    {dirty ? t("story_adaptation_popup_note_draft") : t("story_adaptation_popup_note_saved")}
                  </p>
                  {(["md", "txt"] as const).map((format) => (
                    <button
                      key={format}
                      type="button"
                      onClick={() => handleDownload(format)}
                      className="block w-full rounded px-2 py-1.5 text-left text-xs text-gray-200 hover:bg-gray-800"
                    >
                      {t(format === "md" ? "story_adaptation_popup_download_md" : "story_adaptation_popup_download_txt")}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-gray-500" />
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("story_adaptation_popup_search_placeholder")}
                className={`${fieldCls} pl-8`}
              />
            </div>
          </div>
        </div>

        {/* Body */}
        <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
          {/* Scene list */}
          <div className="max-h-40 shrink-0 overflow-y-auto border-b border-gray-800 p-2 sm:max-h-none sm:w-64 sm:border-b-0 sm:border-r">
            {visible.length === 0 && (
              <p className="px-2 py-4 text-xs text-gray-500">{t("story_adaptation_popup_no_match")}</p>
            )}
            {visible.map(({ scene, index }) => {
              const active = index === selected;
              return (
                <button
                  key={index}
                  type="button"
                  onClick={() => jumpToScene(index)}
                  className={`mb-1 flex w-full items-start gap-2 rounded-md border px-2.5 py-2 text-left transition-colors ${
                    active
                      ? "border-[#619CD1] bg-[#619CD1]/15"
                      : "border-transparent hover:bg-gray-800"
                  }`}
                >
                  <span className="mt-0.5 shrink-0 rounded bg-gray-800 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-gray-300">
                    {index + 1}
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm font-medium text-gray-100">
                      {scene.sceneTitle ? <ReadingText text={scene.sceneTitle} /> : `${t("story_adaptation_scene")} ${index + 1}`}
                    </span>
                    <span className="block text-[11px] text-gray-500">
                      {scene.clips?.length ?? 0} {t("story_adaptation_clips_suffix")} · {formatSeconds(sceneSeconds(scene))}
                      {changed.includes(index) && <span className="ml-1 text-amber-300">●</span>}
                    </span>
                  </span>
                </button>
              );
            })}
          </div>

          {/* Selected scene */}
          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {view === "full" ? (
              <div className="space-y-8">
                <p className="text-xs text-gray-500">{t("story_adaptation_popup_full_hint")}</p>
                {fullSections.map((section, si) => (
                  <section key={si} id={`sb-full-${si}`} className="scroll-mt-2 space-y-3">
                    <h3 className="border-b border-gray-700 pb-1 text-base font-bold text-gray-100">{section.heading}</h3>
                    <dl className="space-y-1.5">
                      {section.fields.map((field, fi) => (
                        <div key={fi}>
                          <dt className="text-[11px] font-semibold text-gray-400">{field.label}</dt>
                          <dd className="whitespace-pre-wrap break-words text-sm text-gray-100">{field.value}</dd>
                        </div>
                      ))}
                    </dl>
                    {section.clips.length === 0 && <p className="text-sm text-gray-500">{labels.noClips}</p>}
                    {section.clips.map((clip, ci) => (
                      <div key={ci} className="space-y-1.5 border-l-2 border-[#619CD1]/60 pl-3">
                        <h4 className="text-sm font-semibold text-[#8DB9E0]">{clip.heading}</h4>
                        <dl className="space-y-1.5">
                          {clip.fields.map((field, fi) => (
                            <div key={fi}>
                              <dt className="text-[11px] font-semibold text-gray-400">{field.label}</dt>
                              <dd className="whitespace-pre-wrap break-words text-sm text-gray-100">{field.value}</dd>
                            </div>
                          ))}
                        </dl>
                      </div>
                    ))}
                  </section>
                ))}
              </div>
            ) : !current ? (
              <p className="text-sm text-gray-500">{t("story_adaptation_no_clips")}</p>
            ) : (
              <div className="space-y-4">
                <div className="space-y-3 rounded-lg border border-gray-800 bg-gray-950/60 p-3">
                  <div>
                    <label className={labelCls}>{t("story_adaptation_popup_scene_title")}</label>
                    <EditableText
                      readOnly={readOnly}
                      value={current.sceneTitle ?? ""}
                      onChange={(v) => patchScene(selected, { sceneTitle: v })}
                      className={`${fieldCls} !text-base font-semibold`}
                      textClassName="text-base font-semibold text-gray-100"
                    />
                  </div>
                  <div>
                    <label className={labelCls}>{t("story_adaptation_popup_scene_summary")}</label>
                    <EditableText
                      multiline
                      readOnly={readOnly}
                      rows={2}
                      value={current.narrativeBeat ?? ""}
                      onChange={(v) => patchScene(selected, { narrativeBeat: v })}
                      className={`${fieldCls} resize-y`}
                    />
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {current.charactersFeatured?.length > 0 && (
                      <Chip icon={<Users className="h-3 w-3" />}>{current.charactersFeatured.join(", ")}</Chip>
                    )}
                    {current.environment?.location && (
                      <Chip icon={<MapPin className="h-3 w-3" />}>{current.environment.location}</Chip>
                    )}
                    <Chip icon={<Clock className="h-3 w-3" />}>{formatSeconds(sceneSeconds(current))}</Chip>
                  </div>
                </div>

                {(current.clips ?? []).length === 0 && (
                  <p className="text-sm text-gray-500">{t("story_adaptation_no_clips")}</p>
                )}

                {/* Clip timeline */}
                <ol className="space-y-3 border-l border-gray-700 pl-4">
                  {(current.clips ?? []).map((clip, clipIndex) => {
                    const detailKey = selected * 1000 + clipIndex;
                    const detailsOpen = !!openDetails[detailKey];
                    const finalShot = clip.clipUid ? finalShotTexts[clip.clipUid] : undefined;
                    const planned = clip.shotPlanSource === "pass_b";
                    const where = clipWhere(clip, current);
                    return (
                      <li key={clipIndex} className="relative rounded-lg border border-gray-800 bg-gray-950/60 p-3">
                        <span className="absolute -left-[22px] top-4 h-2.5 w-2.5 rounded-full bg-[#619CD1]" />
                        <div className="mb-2 flex flex-wrap items-center gap-2">
                          <span className="rounded bg-gray-800 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-gray-200">
                            {selected + 1}-{clipIndex + 1}
                          </span>
                          <label className="flex items-center gap-1 text-[11px] text-gray-400">
                            <Clock className="h-3 w-3" />
                            {readOnly ? (
                              <span className="font-medium text-gray-200">
                                {Number.isFinite(clip.estimatedDurationSeconds) ? clip.estimatedDurationSeconds : 0}
                              </span>
                            ) : (
                              <Input
                                type="number"
                                min={0}
                                step={1}
                                value={Number.isFinite(clip.estimatedDurationSeconds) ? clip.estimatedDurationSeconds : 0}
                                onChange={(e) =>
                                  patchClip(selected, clipIndex, {
                                    estimatedDurationSeconds: Math.max(0, Number(e.target.value) || 0),
                                  })
                                }
                                className={`${fieldCls} !w-16 !py-0.5 !text-xs`}
                              />
                            )}
                            {t("story_adaptation_popup_seconds")}
                          </label>
                          {clip.charactersFeatured?.length > 0 && (
                            <Chip icon={<Users className="h-3 w-3" />}>{clip.charactersFeatured.join(", ")}</Chip>
                          )}
                          {where && <Chip icon={<MapPin className="h-3 w-3" />}>{where}</Chip>}
                          {clip.emotionalBeat && (
                            <Chip>
                              <ReadingText text={clip.emotionalBeat} className="block max-w-[280px] truncate" />
                            </Chip>
                          )}
                        </div>

                        <div className="space-y-2">
                          <div>
                            <label className={labelCls}>{t("story_adaptation_popup_what_happens")}</label>
                            <EditableText
                              multiline
                              readOnly={readOnly}
                              rows={2}
                              value={clip.action ?? ""}
                              onChange={(v) => patchClip(selected, clipIndex, { action: v })}
                              className={`${fieldCls} resize-y`}
                            />
                          </div>
                          <div>
                            <label className={`${labelCls} flex items-center gap-1`}>
                              <MessageSquare className="h-3 w-3" />
                              {t("story_adaptation_popup_dialogue")}
                              {clip.focusCharacter ? ` (${clip.focusCharacter})` : ""}
                            </label>
                            <EditableText
                              multiline
                              readOnly={readOnly}
                              rows={2}
                              value={clip.dialogue ?? ""}
                              placeholder={t("story_adaptation_clip_dialogue_placeholder")}
                              onChange={(v) => patchClip(selected, clipIndex, { dialogue: v || undefined })}
                              className={`${fieldCls} resize-y`}
                            />
                            <GlossaryIdWarning text={clip.dialogue} />
                          </div>
                          <div>
                            <label className={labelCls}>{t("story_adaptation_popup_narration")}</label>
                            <EditableText
                              multiline
                              readOnly={readOnly}
                              rows={1}
                              value={clip.internalThought ?? ""}
                              placeholder={t("story_adaptation_clip_optional_placeholder")}
                              onChange={(v) => patchClip(selected, clipIndex, { internalThought: v || undefined })}
                              className={`${fieldCls} resize-y`}
                            />
                            <GlossaryIdWarning text={clip.internalThought} />
                          </div>
                        </div>

                        <button
                          type="button"
                          onClick={() => setOpenDetails((prev) => ({ ...prev, [detailKey]: !prev[detailKey] }))}
                          className="mt-2 flex items-center gap-1 text-[11px] font-medium text-[#619CD1] hover:underline"
                        >
                          <ChevronDown className={`h-3 w-3 transition-transform ${detailsOpen ? "rotate-180" : ""}`} />
                          {t("story_adaptation_popup_details")}
                        </button>

                        {detailsOpen && (
                          <div className="mt-2 grid grid-cols-1 gap-2 border-t border-dashed border-gray-700 pt-2 sm:grid-cols-2">
                            {/* medium / static / cut on every clip is the pass-A placeholder, not a decision.
                                The shot and camera chips come from a split clip's declared shot or from the
                                final shot Direction Analysis saved (#969); otherwise one line says when the
                                shot gets set. The transition chip keeps its old rule. */}
                            <div className="sm:col-span-2 flex flex-wrap gap-1.5 text-[11px] text-gray-400">
                              {clip.clipSplit && (
                                <>
                                  <Chip>{t("story_adaptation_popup_shot")}: {shotTypeLabel(clip.shotType, labelLang)}</Chip>
                                  <Chip>{t("story_adaptation_popup_camera")}: {cameraMovementLabel(clip.cameraMovement, labelLang)}</Chip>
                                </>
                              )}
                              {finalShot?.shot && <Chip>{t("direction_final_shot")}: {finalShot.shot}</Chip>}
                              {finalShot?.camera && <Chip>{t("direction_final_camera")}: {finalShot.camera}</Chip>}
                              {/* Pass B's plan is an input, not the truth: shown only until Direction Analysis
                                  saves a final shot, and labelled as planned (#969). */}
                              {planned && !finalShot && (
                                <Chip>
                                  {t("direction_planned_shot")}: {shotTypeLabel(clip.shotType, labelLang)} / {cameraMovementLabel(clip.cameraMovement, labelLang)}
                                </Chip>
                              )}
                              {!clip.clipSplit && !planned && !finalShot && <span>{t("direction_final_shot_after_da")}</span>}
                              {!(clip.shotType === "medium" && clip.cameraMovement === "static" && clip.transitionOut === "cut") && (
                                <Chip>{t("story_adaptation_popup_transition")}: {transitionLabel(clip.transitionOut, labelLang)}</Chip>
                              )}
                            </div>
                            <div>
                              <label className={labelCls}>{t("story_adaptation_clip_background_context")}</label>
                              <EditableText
                                readOnly={readOnly}
                                value={clip.backgroundContext ?? ""}
                                onChange={(v) => patchClip(selected, clipIndex, { backgroundContext: v || undefined })}
                                className={fieldCls}
                              />
                            </div>
                            <div>
                              <label className={labelCls}>{t("story_adaptation_clip_atmosphere")}</label>
                              <EditableText
                                readOnly={readOnly}
                                value={clip.atmosphere ?? ""}
                                onChange={(v) => patchClip(selected, clipIndex, { atmosphere: v })}
                                className={fieldCls}
                              />
                            </div>
                            <div>
                              <label className={labelCls}>{t("story_adaptation_clip_prop_notes")}</label>
                              <EditableText
                                readOnly={readOnly}
                                value={clip.propNotes ?? ""}
                                onChange={(v) => patchClip(selected, clipIndex, { propNotes: v || undefined })}
                                className={fieldCls}
                              />
                            </div>
                            <div>
                              <label className={labelCls}>{t("story_adaptation_popup_sound")}</label>
                              <EditableText
                                readOnly={readOnly}
                                value={clip.soundDesignHint ?? ""}
                                onChange={(v) => patchClip(selected, clipIndex, { soundDesignHint: v || undefined })}
                                className={fieldCls}
                              />
                            </div>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ol>
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-gray-800 px-5 py-3">
          {onGoToVideoScript ? (
            <Button
              type="button"
              variant="ghost"
              onClick={handleGoToVideoScript}
              className="h-auto px-2 py-1 text-xs text-[#619CD1] hover:bg-gray-800 hover:text-[#8DB9E0]"
            >
              {t("story_adaptation_popup_go_video_script")}
            </Button>
          ) : (
            <span />
          )}
          {readOnly ? (
            <Button
              type="button"
              variant="outline"
              onClick={onClose}
              className="h-auto border-gray-600 bg-transparent px-4 py-1.5 text-sm text-gray-200 hover:bg-gray-800"
            >
              {t("close")}
            </Button>
          ) : (
          <div className="flex items-center gap-2">
            {error && <span className="text-xs text-red-400">{t("story_adaptation_popup_save_failed")}</span>}
            <Button
              type="button"
              variant="outline"
              onClick={requestClose}
              disabled={saving}
              className="h-auto border-gray-600 bg-transparent px-4 py-1.5 text-sm text-gray-200 hover:bg-gray-800"
            >
              {t("story_adaptation_popup_cancel")}
            </Button>
            <Button
              type="button"
              onClick={handleSave}
              disabled={!dirty || saving}
              className="h-auto gap-1 rounded-md bg-[#6E9E8E] px-4 py-1.5 text-sm font-medium hover:bg-[#5B8878] disabled:opacity-40"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {t("story_adaptation_detail_save")}
            </Button>
          </div>
          )}
        </div>
      </DialogContent>
    </Dialog>
    </ReadingContext.Provider>
  );
}
