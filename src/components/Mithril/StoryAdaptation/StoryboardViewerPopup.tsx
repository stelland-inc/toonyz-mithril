"use client";

import { useEffect, useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/shadcnUI/Dialog";
import { loadStoryboardPart } from "../services/firestore/storyboard";
import type { AdaptedScene, ClipDocument, SceneDocument } from "../services/firestore/types";
import { usePromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import { ReadingContext, ReadingText } from "./components/ReadingText";
import { shortDisplayName } from "../shared/displayName";

/**
 * Read-only viewer for a part's storyboard — the production design built from the script:
 * per clip, its story text, image prompts, video prompts and background. `StoryboardViewer`
 * is the content (shown inline on the story-adaptation screen); `StoryboardViewerPopup` wraps
 * it in a dialog (image-generation stage, where the prompts are consumed and edited per frame).
 *
 * Script = what happens (storyAdaptation/data/parts/part_N); storyboard = how it is made
 * (storyboard/data/parts/part_N/scenes/scene_i/clips/clip_j). This viewer only reads the latter.
 */

type TabId = "story" | "image" | "video" | "background";

const TABS: { id: TabId; labelKey: string }[] = [
  { id: "story", labelKey: "sbv_tab_story" },
  { id: "image", labelKey: "sbv_tab_image" },
  { id: "video", labelKey: "sbv_tab_video" },
  { id: "background", labelKey: "sbv_tab_background" },
];

const HANGUL = /[가-힣]/;

export function Field({ label, value }: { label: string; value?: string | null }) {
  const text = (value ?? "").trim();
  if (!text) return null;
  return (
    <div>
      <p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-gray-500">{label}</p>
      <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-100">
        {HANGUL.test(text) ? text : <ReadingText text={text} />}
      </p>
    </div>
  );
}

export function ClipBody({ tab, clip, lang, tr }: { tab: TabId; clip: ClipDocument; lang: "ko" | "en"; tr: (key: string) => string }) {
  if (tab === "story") {
    const dialogue = lang === "en" ? clip.dialogueEn || clip.dialogue : clip.dialogue || clip.dialogueEn;
    const narration = lang === "en" ? clip.narrationEn || clip.narration : clip.narration || clip.narrationEn;
    const sfx = lang === "en" ? clip.sfxEn || clip.sfx : clip.sfx || clip.sfxEn;
    const bgm = lang === "en" ? clip.bgmEn || clip.bgm : clip.bgm || clip.bgmEn;
    return (
      <div className="space-y-3">
        <Field label={tr("sbv_story")} value={clip.story} />
        <Field label={tr("sbv_dialogue")} value={dialogue} />
        <Field label={tr("sbv_narration")} value={narration} />
        <Field label={tr("sbv_sfx")} value={sfx} />
        <Field label={tr("sbv_bgm")} value={bgm} />
        <Field label={tr("sbv_length")} value={clip.length} />
      </div>
    );
  }
  if (tab === "image") {
    return (
      <div className="space-y-3">
        <Field label={tr("sbv_image_main")} value={clip.imagePrompt} />
        <Field label={tr("sbv_image_end")} value={clip.imagePromptEnd} />
        <Field label={`A · ${tr("sbv_var_a")}`} value={clip.imagePromptA} />
        <Field label={`B · ${tr("sbv_var_b")}`} value={clip.imagePromptB} />
        <Field label={`C · ${tr("sbv_var_c")}`} value={clip.imagePromptC} />
        <Field label={`D · ${tr("sbv_var_d")}`} value={clip.imagePromptD} />
      </div>
    );
  }
  if (tab === "video") {
    return (
      <div className="space-y-3">
        <Field label={tr("sbv_video_main")} value={clip.videoPrompt} />
        <Field label="Sora" value={clip.soraVideoPrompt} />
        <Field label="Veo" value={clip.veoVideoPrompt} />
        <Field label={`A · ${tr("sbv_var_a")}`} value={clip.videoPromptA} />
        <Field label={`B · ${tr("sbv_var_b")}`} value={clip.videoPromptB} />
        <Field label={`C · ${tr("sbv_var_c")}`} value={clip.videoPromptC} />
        <Field label={`D · ${tr("sbv_var_d")}`} value={clip.videoPromptD} />
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <Field label={tr("sbv_bg_id")} value={clip.backgroundId} />
      <Field label={tr("sbv_bg_prompt")} value={clip.backgroundPrompt} />
      <Field label={tr("sbv_characters")} value={clip.characterInfo} />
    </div>
  );
}

interface ViewerProps {
  projectId: string | null;
  partIndex: number;
  /** Loads only while active (a popup passes its `open`). */
  active?: boolean;
  className?: string;
  /** The script (story adaptation). When given, each clip shows its script line next to the storyboard. */
  adaptedScenes?: AdaptedScene[];
}

export function StoryboardViewer({ projectId, partIndex, active = true, className = "", adaptedScenes }: ViewerProps) {
  const { t, language } = useLanguage();
  const tr = (key: string) => (t as unknown as (k: string) => string)(key);
  const lang = language === "ko" ? "ko" : "en";
  const reading = usePromptReadingTranslation(projectId);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [scenes, setScenes] = useState<SceneDocument[]>([]);
  const [clips, setClips] = useState<ClipDocument[][]>([]);
  const [selected, setSelected] = useState(0);
  const [tab, setTab] = useState<TabId>("story");

  useEffect(() => {
    if (!active || !projectId) return;
    let cancelled = false;
    setLoading(true);
    setFailed(false);
    loadStoryboardPart(projectId, partIndex)
      .then((data) => {
        if (cancelled) return;
        setScenes(data.scenes);
        setClips(data.clips);
        setSelected(0);
      })
      .catch(() => { if (!cancelled) setFailed(true); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [active, projectId, partIndex]);

  // clipUid -> script action, so a storyboard clip can show the script line it was built from.
  const scriptLineByClipUid = useMemo(() => {
    const map = new Map<string, string>();
    for (const scene of adaptedScenes ?? []) {
      for (const clip of scene.clips ?? []) {
        if (clip.clipUid && clip.action) map.set(clip.clipUid, clip.action);
      }
    }
    return map;
  }, [adaptedScenes]);

  const current = scenes[selected];
  const currentClips = clips[selected] ?? [];

  return (
    <ReadingContext.Provider value={reading}>
      <div className={`flex min-h-0 flex-col ${className}`}>
        <div role="tablist" className="mb-3 inline-flex w-fit flex-wrap gap-1 rounded-lg border border-gray-700 p-1">
          {TABS.map((item) => (
            <button
              key={item.id}
              role="tab"
              type="button"
              aria-selected={tab === item.id}
              onClick={() => setTab(item.id)}
              className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                tab === item.id ? "bg-[#619CD1] text-white" : "text-gray-400 hover:bg-gray-800 hover:text-gray-100"
              }`}
            >
              {tr(item.labelKey)}
            </button>
          ))}
        </div>

        {loading ? (
          <div className="flex flex-1 items-center justify-center gap-2 py-10 text-sm text-gray-400">
            <Loader2 className="h-4 w-4 animate-spin" /> {tr("sbv_loading")}
          </div>
        ) : failed || scenes.length === 0 ? (
          <div className="flex flex-1 items-center justify-center py-10 text-sm text-gray-500">{tr("sbv_empty")}</div>
        ) : (
          <div className="flex min-h-0 flex-1 overflow-hidden rounded-xl border border-gray-800 bg-gray-900 text-gray-100">
            <nav className="w-60 shrink-0 space-y-1 overflow-y-auto border-r border-gray-800 p-3">
              {scenes.map((scene, index) => (
                <button
                  key={scene.sceneIndex}
                  type="button"
                  onClick={() => setSelected(index)}
                  className={`w-full rounded-lg border px-3 py-2 text-left transition-colors ${
                    selected === index ? "border-[#619CD1]/50 bg-[#619CD1]/10" : "border-transparent hover:bg-gray-800"
                  }`}
                >
                  <span className="block truncate text-sm font-medium text-gray-100">
                    {index + 1}. {scene.sceneTitle ? shortDisplayName(scene.sceneTitle) : `${tr("story_adaptation_scene")} ${index + 1}`}
                  </span>
                  <span className="block text-[11px] text-gray-500">
                    {(clips[index] ?? []).length} {tr("story_adaptation_clips_suffix")}
                  </span>
                </button>
              ))}
            </nav>

            <div className="min-w-0 flex-1 space-y-3 overflow-y-auto p-5">
              {current && (
                <h3 className="text-base font-semibold text-gray-100">
                  {tr("story_adaptation_scene")} {selected + 1}
                  {current.sceneTitle ? ` · ${current.sceneTitle}` : ""}
                </h3>
              )}
              {currentClips.map((clip, clipIndex) => (
                <section key={clip.clipUid ?? clipIndex} className="rounded-xl border border-gray-800 bg-gray-950/50 p-4">
                  <p className="mb-3 text-xs font-semibold text-[#8DB9E3]">
                    {tr("sbv_clip")} {clipIndex + 1}
                    {clip.length ? ` · ${clip.length}` : ""}
                  </p>
                  {clip.clipUid && scriptLineByClipUid.get(clip.clipUid) && (
                    <p className="mb-3 line-clamp-2 rounded-md bg-gray-800/70 px-2.5 py-1.5 text-xs text-gray-300">
                      <span className="mr-1.5 font-semibold text-gray-400">{tr("sbv_script_line")}</span>
                      <ReadingText text={scriptLineByClipUid.get(clip.clipUid) ?? ""} />
                    </p>
                  )}
                  <ClipBody tab={tab} clip={clip} lang={lang} tr={tr} />
                </section>
              ))}
            </div>
          </div>
        )}
      </div>
    </ReadingContext.Provider>
  );
}

interface PopupProps {
  open: boolean;
  onClose: () => void;
  projectId: string | null;
  partIndex: number;
}

export function StoryboardViewerPopup({ open, onClose, projectId, partIndex }: PopupProps) {
  const { t } = useLanguage();
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <DialogContent
        className="flex h-[88vh] max-w-6xl flex-col gap-0 overflow-hidden border-gray-700 bg-gray-900 p-0 text-gray-100"
        showCloseButton
      >
        <div className="space-y-2 border-b border-gray-800 px-5 pb-3 pt-4 pr-12">
          <DialogTitle className="text-lg text-gray-100">{t("sbv_title")}</DialogTitle>
          <DialogDescription className="text-xs text-gray-400">{t("sbv_desc")}</DialogDescription>
        </div>
        <StoryboardViewer projectId={projectId} partIndex={partIndex} active={open} className="min-h-0 flex-1 p-4" />
      </DialogContent>
    </Dialog>
  );
}
