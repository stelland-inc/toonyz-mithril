"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ImageOff, Loader2, MapPin, User } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import { useToast } from "@/hooks/use-toast";
import { useMithril, type EditableClipField } from "../MithrilContext";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/shadcnUI/Dialog";
import { loadStoryboardPart } from "../services/firestore/storyboard";
import { getImageGenFrames, getWebnovelTrailerClipsByPart, getWebnovelTrailerMeta, updateImageGenFrame, type WebnovelTrailerClipDocument } from "../services/firestore";
import type { AdaptedScene, ClipDocument, ImageGenFrameDocument, SceneDocument } from "../services/firestore/types";
import { usePromptReadingTranslation, type PromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import { ReadingContext, ReadingText } from "./components/ReadingText";
import { TimeFrameBadge } from "./components/TimeFrameBadge";
import EditablePromptCell from "../StoryboardGenerator/components/EditablePromptCell";
import { TRANSLATE_KIND_BY_FIELD, READ_TRANSLATE_KIND_BY_FIELD } from "../StoryboardGenerator/components/storyboardColumns";
import { shortDisplayName, formatDialogue, humanizeIdTokens } from "../shared/displayName";
import { GlossaryIdWarning } from "../shared/GlossaryIdWarning";
import { buildSoraVideoPrompt } from "../utils/clipPromptPatch";
import { editLockKey } from "./utils/storyboardEditLock";
import { enqueueAfterSave, findFrameForPrompt, hasImageVariants, imagePromptVariant } from "./utils/frameSync";
import { resolveSentVideoPrompts, sentSourceLabel, type SentSourceLabel, type SentVideoPrompts, type SentVideoVariant } from "./utils/sentVideoPrompt";
import { getDefaultProviderId } from "../VideoGenerator/providers";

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
// ID tokens like C_설용호_ADULT hold Hangul even in an English sentence, so they must not count as "already Korean".
const ID_TOKEN = /[CIB]_[A-Za-z0-9가-힣_]+/g;
const isKorean = (text: string) => HANGUL.test(text.replace(ID_TOKEN, ""));

const fmtTime = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.max(0, Math.round(sec % 60))).padStart(2, "0")}`;

/** "0:00-0:10" from the cut's length ("10초") and the running total at its end ("00:10"). */
function timeRange(clip: ClipDocument): string | null {
  const len = Number((clip.length ?? "").replace(/[^0-9.]/g, ""));
  const end = /^(\d+):(\d{2})$/.exec(clip.accumulatedTime ?? "");
  if (!end || !Number.isFinite(len) || len <= 0) return clip.length || null;
  const endSec = Number(end[1]) * 60 + Number(end[2]);
  return `${fmtTime(endSec - len)}–${fmtTime(endSec)}`;
}

/** Characters appearing in a cut, read from the character tokens in its image prompt. */
function cutCharacters(clip: ClipDocument): string[] {
  const names = new Set<string>();
  for (const token of (clip.imagePrompt ?? "").match(/C_[A-Za-z0-9가-힣_]+/g) ?? []) {
    const name = humanizeIdTokens(token);
    if (name) names.add(name);
  }
  return [...names];
}

export function Field({ label, value }: { label: string; value?: string | null }) {
  const text = (value ?? "").trim();
  if (!text) return null;
  return (
    <div>
      <p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-gray-500">{label}</p>
      <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-100">
        {isKorean(text) ? humanizeIdTokens(text) : <ReadingText text={text} />}
      </p>
    </div>
  );
}

const VIDEO_VARIANTS = ["A", "B", "C", "D"] as const;
type VideoVariant = (typeof VIDEO_VARIANTS)[number];

const VARIANT_LABEL_KEY: Record<VideoVariant, TranslationKey> = {
  A: "sbv_var_a",
  B: "sbv_var_b",
  C: "sbv_var_c",
  D: "sbv_var_d",
};

const SOURCE_BADGE_KEY: Record<Exclude<SentSourceLabel, null>, TranslationKey> = {
  direction_analysis: "sbv_video_src_da",
  trailer_edit: "sbv_video_src_trailer",
};

/**
 * One read-only video variant. With `sent`, shows the text the trailer would send and a badge for
 * where it came from (#989); without it (read-only mounts, failed trailer read), the stored
 * `fallback` with no badge. Unlike `Field`, an empty variant stays visible with a note.
 */
function VideoVariantField({ label, sent, fallback, tr }: { label: string; sent?: SentVideoVariant; fallback?: string | null; tr: (key: string) => string }) {
  const text = ((sent ? sent.text : fallback) ?? "").trim();
  const badge = sent ? sentSourceLabel(sent.source.kind) : null;
  return (
    <div>
      <div className="mb-0.5 flex items-center gap-1.5">
        <p className="text-[10px] font-semibold uppercase tracking-wide text-gray-500">{label}</p>
        {badge && (
          <span
            data-testid="sent-video-source"
            className={`rounded px-1.5 py-px text-[10px] font-medium ${
              badge === "trailer_edit" ? "bg-amber-500/15 text-amber-300" : "bg-[#619CD1]/15 text-[#8DB9E3]"
            }`}
          >
            {tr(SOURCE_BADGE_KEY[badge])}
          </span>
        )}
      </div>
      {text ? (
        <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-gray-100">
          {isKorean(text) ? humanizeIdTokens(text) : <ReadingText text={text} />}
        </p>
      ) : (
        <p className="text-sm italic text-gray-500">{tr("sbv_video_none")}</p>
      )}
    </div>
  );
}

/** Per-clip edit hooks handed to `ClipBody`; absent = read-only. */
export interface ClipEdit {
  projectId: string | null;
  reading: PromptReadingTranslation;
  /** Why `field` can't be edited right now, or null when it can. */
  lockReason: (field: EditableClipField) => string | null;
  onSave: (field: EditableClipField, value: string) => void;
  onSaveSourceKo: (field: EditableClipField, value: string | null) => void;
  /** #934: note under a field whose Image Gen frame already has an image, so the edit didn't reach it. */
  frameNote?: (field: EditableClipField) => string | null;
}

export function ClipBody({
  tab,
  clip,
  lang,
  tr,
  edit,
  sentVideo,
}: {
  tab: TabId;
  clip: ClipDocument;
  lang: "ko" | "en";
  tr: (key: string) => string;
  edit?: ClipEdit;
  /** #989: what the trailer would send per variant; absent = show the stored text. */
  sentVideo?: SentVideoPrompts;
}) {
  // Editable fields render even when empty (Field hides empties) so they can be filled in.
  const field = (label: string, name: EditableClipField, value?: string | null) => {
    if (!edit) return <Field label={label} value={value} />;
    const locked = edit.lockReason(name);
    return (
      <div>
        <p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wide text-gray-500">{label}</p>
        <div className="text-sm leading-relaxed text-gray-100">
          <EditablePromptCell
            value={value ?? ""}
            originalValue={null}
            onSave={(next) => edit.onSave(name, next)}
            translateKind={TRANSLATE_KIND_BY_FIELD[name]}
            projectId={edit.projectId ?? undefined}
            sourceKo={clip.promptSourceKo?.[name] ?? null}
            onSaveSourceKo={(next) => edit.onSaveSourceKo(name, next)}
            readTranslateKind={READ_TRANSLATE_KIND_BY_FIELD[name]}
            readTranslation={edit.reading}
            disabled={!!locked}
            disabledHint={locked ?? undefined}
          />
        </div>
        {edit.frameNote?.(name) && <p className="mt-1 text-[11px] text-amber-400">{edit.frameNote(name)}</p>}
      </div>
    );
  };

  if (tab === "story") {
    const dialogue = lang === "en" ? clip.dialogueEn || clip.dialogue : clip.dialogue || clip.dialogueEn;
    const narration = lang === "en" ? clip.narrationEn || clip.narration : clip.narration || clip.narrationEn;
    const sfx = lang === "en" ? clip.sfxEn || clip.sfx : clip.sfx || clip.sfxEn;
    const bgm = lang === "en" ? clip.bgmEn || clip.bgm : clip.bgm || clip.bgmEn;
    return (
      <div className="space-y-3">
        <Field label={tr("sbv_story")} value={clip.story} />
        <div className="empty:hidden">
          <Field label={tr("sbv_dialogue")} value={dialogue ? formatDialogue(dialogue) : dialogue} />
          {/* #939: the display humanizes IDs, but TTS reads the stored text (either column), so check that. */}
          <GlossaryIdWarning text={[clip.dialogue, clip.dialogueEn].filter(Boolean).join(" ")} />
        </div>
        <div className="empty:hidden">
          <Field label={tr("sbv_narration")} value={narration} />
          <GlossaryIdWarning text={[clip.narration, clip.narrationEn].filter(Boolean).join(" ")} />
        </div>
        <Field label={tr("sbv_sfx")} value={sfx} />
        <Field label={tr("sbv_bgm")} value={bgm} />
        <Field label={tr("sbv_length")} value={clip.length} />
      </div>
    );
  }
  if (tab === "image") {
    return (
      <div className="space-y-3">
        {/* Image Gen builds frames from A–D only, so the main and end prompts are hidden: shown
            read-only they look like a lever that does nothing. Exception: a cut with no A–D
            (failed two-stage derive, pre-A–D storyboard) shows its main prompt so the gap is visible. */}
        {!hasImageVariants(clip) && (clip.imagePrompt ?? "").trim() && (
          <div className="space-y-1">
            <Field label={tr("sbv_image_main")} value={clip.imagePrompt} />
            <p className="text-[11px] text-amber-400">{tr("sbv_image_no_variants")}</p>
          </div>
        )}
        {field(`A · ${tr("sbv_var_a")}`, "imagePromptA", clip.imagePromptA)}
        {field(`B · ${tr("sbv_var_b")}`, "imagePromptB", clip.imagePromptB)}
        {field(`C · ${tr("sbv_var_c")}`, "imagePromptC", clip.imagePromptC)}
        {field(`D · ${tr("sbv_var_d")}`, "imagePromptD", clip.imagePromptD)}
      </div>
    );
  }
  if (tab === "video") {
    // #989: read-only on every mount; the trailer stage owns video edits. Only A-D are shown:
    // Sora, Veo and the main prompt never reach the render.
    return (
      <div className="space-y-3">
        <p className="text-[11px] text-gray-400">{tr("sbv_video_edit_on_trailer")}</p>
        {VIDEO_VARIANTS.map((v) => (
          <VideoVariantField key={v} label={`${v} · ${tr(VARIANT_LABEL_KEY[v])}`} sent={sentVideo?.[v]} fallback={clip[`videoPrompt${v}`]} tr={tr} />
        ))}
      </div>
    );
  }
  return (
    <div className="space-y-3">
      {field(tr("sbv_bg_id"), "backgroundId", clip.backgroundId)}
      {field(tr("sbv_bg_prompt"), "backgroundPrompt", clip.backgroundPrompt)}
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
  /** The script (story adaptation). When given, each card shows the script line it was built from. */
  adaptedScenes?: AdaptedScene[];
  /** Prompts become editable (expert Storyboard tab). Default read-only. */
  editable?: boolean;
  /** Reload when this changes from outside (DA complete, storyboard regenerate). Our own saves don't. */
  refreshKey?: unknown;
}

/** Generated frame image per `${sceneIndex}_${clipIndex}` (edited image wins), for the thumbnails. */
function pickFrameImages(frames: { sceneIndex: number; clipIndex: number; partIndex?: number; frameLabel?: string; imageRef?: string; editedImageRef?: string | null }[], partIndex: number) {
  const map = new Map<string, string>();
  const sorted = [...frames]
    .filter((f) => (f.partIndex ?? 0) === partIndex && (f.editedImageRef || f.imageRef))
    .sort((x, y) => (x.frameLabel ?? "").localeCompare(y.frameLabel ?? ""));
  for (const f of sorted) {
    const key = `${f.sceneIndex}_${f.clipIndex}`;
    if (!map.has(key)) map.set(key, (f.editedImageRef || f.imageRef) as string);
  }
  return map;
}

function ClipCard({
  clip,
  number,
  imageUrl,
  scriptLine,
  lang,
  tr,
  edit,
  sentVideo,
}: {
  edit?: ClipEdit;
  sentVideo?: SentVideoPrompts;
  clip: ClipDocument;
  number: number;
  imageUrl?: string;
  scriptLine?: string;
  lang: "ko" | "en";
  tr: (key: string) => string;
}) {
  const [promptsOpen, setPromptsOpen] = useState(false);
  const characters = cutCharacters(clip);
  const [tab, setTab] = useState<Exclude<TabId, "story">>("image");
  const dialogue = lang === "en" ? clip.dialogueEn || clip.dialogue : clip.dialogue || clip.dialogueEn;
  const narration = lang === "en" ? clip.narrationEn || clip.narration : clip.narration || clip.narrationEn;
  // One readable line per cut: the script's action if we have it, else the storyboard's own story text.
  const summary = (scriptLine || clip.story || "").trim();
  const tabs: { id: Exclude<TabId, "story">; label: string }[] = [
    { id: "image", label: tr("sbv_tab_image") },
    { id: "video", label: tr("sbv_tab_video") },
    { id: "background", label: tr("sbv_tab_background") },
  ];

  return (
    <section className="flex flex-col overflow-hidden rounded-xl border border-gray-800 bg-gray-950/60">
      <div className="relative aspect-video w-full bg-gray-900">
        {imageUrl ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={imageUrl} alt="" className="h-full w-full object-cover" />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-1 text-gray-600">
            <ImageOff className="h-6 w-6" />
            <span className="text-[11px]">{tr("sbv_no_image")}</span>
          </div>
        )}
        <span className="absolute left-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-semibold text-white">
          {number}
        </span>
        {timeRange(clip) && (
          <span className="absolute right-2 top-2 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] tabular-nums text-white/90">{timeRange(clip)}</span>
        )}
      </div>

      <div className="flex flex-1 flex-col gap-2 p-3">
        {summary && (
          <p className="line-clamp-4 text-sm leading-relaxed text-gray-100">
            {isKorean(summary) ? humanizeIdTokens(summary) : <ReadingText text={summary} />}
          </p>
        )}
        {dialogue?.trim() && (
          <p className="border-l-2 border-[#619CD1]/60 pl-2 text-sm text-gray-300">
            {isKorean(dialogue) ? formatDialogue(dialogue) : <ReadingText text={dialogue} />}
          </p>
        )}
        {!dialogue?.trim() && narration?.trim() && (
          <p className="text-xs text-gray-400">
            {isKorean(narration) ? humanizeIdTokens(narration) : <ReadingText text={narration} />}
          </p>
        )}

        {(characters.length > 0 || clip.backgroundId) && (
          <div className="flex flex-wrap gap-1.5">
            {characters.map((name) => (
              <span key={name} className="inline-flex items-center gap-1 rounded-full border border-[#619CD1]/30 bg-[#619CD1]/10 px-2 py-0.5 text-[11px] text-[#8DB9E3]">
                <User className="h-3 w-3" />
                {name}
              </span>
            ))}
            {clip.backgroundId && (
              <span className="inline-flex items-center gap-1 rounded-full border border-white/15 bg-white/5 px-2 py-0.5 text-[11px] text-gray-300">
                <MapPin className="h-3 w-3" />
                {tr("sbv_background")} {clip.backgroundId}
              </span>
            )}
          </div>
        )}

        <button
          type="button"
          onClick={() => setPromptsOpen((open) => !open)}
          aria-expanded={promptsOpen}
          className="mt-auto flex w-fit items-center gap-1 rounded-md px-2 py-1 text-xs font-medium text-[#8DB9E3] hover:bg-[#619CD1]/10"
        >
          <ChevronDown className={`h-3 w-3 transition-transform ${promptsOpen ? "rotate-180" : ""}`} />
          {promptsOpen ? tr("sbv_prompts_hide") : tr("sbv_prompts_show")}
        </button>

        {promptsOpen && (
          <div className="rounded-lg border border-gray-800 bg-gray-900/70 p-3">
            <div role="tablist" className="mb-3 inline-flex flex-wrap gap-1 rounded-md border border-gray-700 p-0.5">
              {tabs.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={tab === item.id}
                  onClick={() => setTab(item.id)}
                  className={`rounded px-2.5 py-1 text-[11px] font-medium transition-colors ${
                    tab === item.id ? "bg-[#619CD1] text-white" : "text-gray-400 hover:bg-gray-800 hover:text-gray-100"
                  }`}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <ClipBody tab={tab} clip={clip} lang={lang} tr={tr} edit={edit} sentVideo={sentVideo} />
          </div>
        )}
      </div>
    </section>
  );
}

export function StoryboardViewer({ projectId, partIndex, active = true, className = "", adaptedScenes, editable = false, refreshKey }: ViewerProps) {
  const { t, language } = useLanguage();
  const tr = (key: string) => (t as unknown as (k: string) => string)(key);
  const lang = language === "ko" ? "ko" : "en";
  const reading = usePromptReadingTranslation(projectId);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [scenes, setScenes] = useState<SceneDocument[]>([]);
  const [clips, setClips] = useState<ClipDocument[][]>([]);
  const [images, setImages] = useState<Map<string, string>>(new Map());
  const [frames, setFrames] = useState<ImageGenFrameDocument[]>([]);
  // #989, editable only: the part's saved trailer clips (null = not read, or the read failed) and
  // the trailer's provider, so the video tab shows what the trailer would send.
  const [trailerClips, setTrailerClips] = useState<WebnovelTrailerClipDocument[] | null>(null);
  const [trailerProvider, setTrailerProvider] = useState<string | null>(null);
  // `${scene}_${clip}_${variant}` of edits whose frame already had an image (#934).
  const [imageFrameNotes, setImageFrameNotes] = useState<Set<string>>(new Set());
  const { toast } = useToast();
  const { storyboardGenerator, updatePartClipPrompt, updatePartClipPromptSourceKo } = useMithril();
  const savingRef = useRef(0);
  const frameSyncQueueRef = useRef<Promise<void>>(Promise.resolve());
  const [reloadToken, setReloadToken] = useState(0);
  const refreshForRef = useRef<string | null>(null);

  // Turn outside `refreshKey` changes (DA complete, storyboard regenerate) into a reload.
  // Our own save changes the context array too; that must not refetch and flash the list.
  // Kept out of the load effect so a skipped refresh never cancels a load in flight.
  useEffect(() => {
    const loadKey = `${projectId}:${partIndex}`;
    if (refreshForRef.current !== loadKey) {
      // First run, or project/part switch: the load effect already reloads for that.
      refreshForRef.current = loadKey;
      return;
    }
    if (savingRef.current > 0) return;
    setReloadToken((n) => n + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refreshKey]);

  useEffect(() => {
    if (!active || !projectId) return;
    let cancelled = false;
    setLoading(true);
    setFailed(false);
    Promise.all([
      loadStoryboardPart(projectId, partIndex),
      getImageGenFrames(projectId).catch(() => []),
      // A failed trailer read never blocks the tab: the video tab falls back to the stored text (#989).
      editable ? getWebnovelTrailerClipsByPart(projectId, partIndex).catch(() => null) : null,
      editable ? getWebnovelTrailerMeta(projectId).catch(() => null) : null,
    ])
      .then(([data, frames, savedTrailerClips, trailerMeta]) => {
        if (cancelled) return;
        setScenes(data.scenes);
        setClips(data.clips);
        setImages(pickFrameImages(frames, partIndex));
        setFrames(frames);
        setImageFrameNotes(new Set());
        setTrailerClips(savedTrailerClips);
        setTrailerProvider(trailerMeta?.providerId ?? null);
      })
      .catch(() => { if (!cancelled) setFailed(true); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [active, projectId, partIndex, reloadToken, editable]);

  // `${scene.sceneIndex}_${clip.clipIndex}` -> per-variant sent text and source (#989).
  const sentVideoByCoords = useMemo(
    () => (editable ? resolveSentVideoPrompts(scenes, clips, trailerClips, partIndex, trailerProvider ?? getDefaultProviderId()) : null),
    [editable, scenes, clips, trailerClips, partIndex, trailerProvider]
  );

  // clipUid -> script action, so a card can show the script line it was built from.
  const scriptLineByClipUid = useMemo(() => {
    const map = new Map<string, string>();
    for (const scene of adaptedScenes ?? []) {
      for (const clip of scene.clips ?? []) {
        if (clip.clipUid && clip.action) map.set(clip.clipUid, clip.action);
      }
    }
    return map;
  }, [adaptedScenes]);

  // sceneUid -> the adapted scene, so a scene header can show its time marker (#942). Joined by
  // uid, not position: stage 35 scenes can be reordered after the storyboard was generated.
  const adaptedSceneByUid = useMemo(() => {
    const map = new Map<string, AdaptedScene>();
    for (const scene of adaptedScenes ?? []) {
      if (scene.sceneUid) map.set(scene.sceneUid, scene);
    }
    return map;
  }, [adaptedScenes]);

  const patchClip = (sceneIdx: number, clipIdx: number, patch: (clip: ClipDocument) => ClipDocument) =>
    setClips((prev) => prev.map((row, i) => (i === sceneIdx ? row.map((c, j) => (j === clipIdx ? patch(c) : c)) : row)));

  const buildEdit = (sceneIdx: number, clipIdx: number): ClipEdit | undefined => {
    if (!editable) return undefined;
    const scene = scenes[sceneIdx];
    const clip = clips[sceneIdx]?.[clipIdx];
    if (!scene || !clip) return undefined;
    const pos = { scene: sceneIdx, clip: clipIdx };
    const doc = { sceneIndex: scene.sceneIndex, clipIndex: clip.clipIndex };
    /** Writes the storyboard edit; resolves true once it is saved, false after reverting a failure. */
    const run = (revert: (c: ClipDocument) => ClipDocument, write: () => Promise<void>): Promise<boolean> => {
      savingRef.current += 1;
      return write()
        .then(() => true)
        .catch(() => {
          patchClip(sceneIdx, clipIdx, revert);
          toast({ title: tr("sbv_edit_save_failed"), variant: "destructive" });
          return false;
        })
        .finally(() => { savingRef.current -= 1; });
    };
    // #934: push an imagePromptX edit to its Image Gen frame, only while that frame has no image,
    // and only once the storyboard write succeeded, so a failed save never leaves the frame ahead
    // of the storyboard. Syncs are queued in call order: a Korean save sends
    // {prompt, promptSourceKo: null} then {promptSourceKo: ko}, and the clear must not land last.
    const syncFrame = (
      field: EditableClipField,
      update: { prompt?: string; promptSourceKo?: string | null },
      saved: Promise<boolean>
    ) => {
      const variant = imagePromptVariant(field);
      if (!variant || !projectId) return;
      const match = findFrameForPrompt(frames, partIndex, pos, variant);
      if (!match) return;
      const noteKey = `${sceneIdx}_${clipIdx}_${variant}`;
      frameSyncQueueRef.current = enqueueAfterSave(frameSyncQueueRef.current, saved, async () => {
        if (match.hasImage) {
          setImageFrameNotes((prev) => new Set(prev).add(noteKey));
          return;
        }
        setImageFrameNotes((prev) => {
          if (!prev.has(noteKey)) return prev;
          const next = new Set(prev);
          next.delete(noteKey);
          return next;
        });
        try {
          await updateImageGenFrame(projectId, match.frame.id, update);
          setFrames((prev) => prev.map((f) => (f.id === match.frame.id ? { ...f, ...update } : f)));
        } catch {
          toast({ title: tr("sbv_edit_frame_sync_failed"), variant: "destructive" });
        }
      });
    };
    return {
      projectId,
      reading,
      frameNote: (field) => {
        const variant = imagePromptVariant(field);
        return variant && imageFrameNotes.has(`${sceneIdx}_${clipIdx}_${variant}`) ? tr("sbv_edit_frame_has_image") : null;
      },
      lockReason: () => {
        const key = editLockKey(storyboardGenerator.isGenerating);
        return key ? tr(key) : null;
      },
      onSave: (field, value) => {
        const before = { value: clip[field as keyof ClipDocument], sora: clip.soraVideoPrompt };
        // Mirror the context's soraVideoPrompt recompute, or the Sora field shows stale text.
        patchClip(sceneIdx, clipIdx, (c) => {
          const next = { ...c, [field]: value };
          if (field !== "soraVideoPrompt") next.soraVideoPrompt = buildSoraVideoPrompt(next);
          return next;
        });
        const saved = run(
          (c) => ({ ...c, [field]: before.value, soraVideoPrompt: before.sora }),
          () => updatePartClipPrompt(partIndex, pos, doc, field, value)
        );
        // A plain edit drops any Korean source; a Korean edit re-sets it via onSaveSourceKo right after.
        syncFrame(field, { prompt: value, promptSourceKo: null }, saved);
      },
      onSaveSourceKo: (field, value) => {
        const before = clip.promptSourceKo;
        patchClip(sceneIdx, clipIdx, (c) => {
          const next = { ...(c.promptSourceKo ?? {}) } as Record<string, string>;
          if (value === null) delete next[field]; else next[field] = value;
          return { ...c, promptSourceKo: next };
        });
        const saved = run((c) => ({ ...c, promptSourceKo: before }), () => updatePartClipPromptSourceKo(partIndex, pos, doc, field, value));
        syncFrame(field, { promptSourceKo: value }, saved);
      },
    };
  };

  const totalClips = clips.reduce((n, c) => n + c.length, 0);

  return (
    <ReadingContext.Provider value={reading}>
      <div className={`flex min-h-0 flex-col ${className}`}>
        {loading ? (
          <div className="flex flex-1 items-center justify-center gap-2 py-10 text-sm text-gray-400">
            <Loader2 className="h-4 w-4 animate-spin" /> {tr("sbv_loading")}
          </div>
        ) : failed || scenes.length === 0 ? (
          <div className="flex flex-1 items-center justify-center py-10 text-sm text-gray-500">{tr("sbv_empty")}</div>
        ) : (
          <div className="min-h-0 flex-1 space-y-6 overflow-y-auto pr-1">
            <p className="text-xs text-gray-400">
              {scenes.length} {tr("story_adaptation_scenes_suffix")} · {totalClips} {tr("story_adaptation_clips_suffix")} — {tr("sbv_easy_hint")}
            </p>
            {scenes.map((scene, sceneIdx) => (
              <div key={scene.sceneIndex}>
                <h3 className="mb-2 flex items-center gap-2 text-sm font-semibold text-gray-100">
                  <span className="flex h-6 w-6 items-center justify-center rounded-md bg-[#619CD1]/20 text-xs text-[#8DB9E3]">
                    {sceneIdx + 1}
                  </span>
                  <span className="truncate">
                    {scene.sceneTitle ? (
                      isKorean(scene.sceneTitle) ? shortDisplayName(scene.sceneTitle) : <ReadingText text={shortDisplayName(scene.sceneTitle)} />
                    ) : `${tr("story_adaptation_scene")} ${sceneIdx + 1}`}
                  </span>
                  {scene.sceneUid && adaptedSceneByUid.get(scene.sceneUid) && (
                    <TimeFrameBadge scene={adaptedSceneByUid.get(scene.sceneUid)!} />
                  )}
                </h3>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                  {(clips[sceneIdx] ?? []).map((clip, clipIdx) => (
                    <ClipCard
                      key={clip.clipUid ?? `${sceneIdx}-${clipIdx}`}
                      clip={clip}
                      number={clipIdx + 1}
                      imageUrl={images.get(`${scene.sceneIndex}_${clip.clipIndex}`)}
                      scriptLine={clip.clipUid ? scriptLineByClipUid.get(clip.clipUid) : undefined}
                      lang={lang}
                      tr={tr}
                      edit={buildEdit(sceneIdx, clipIdx)}
                      sentVideo={sentVideoByCoords?.get(`${scene.sceneIndex}_${clip.clipIndex}`)}
                    />
                  ))}
                </div>
              </div>
            ))}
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
