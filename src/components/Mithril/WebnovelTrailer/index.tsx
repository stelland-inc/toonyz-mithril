"use client";

import { PageLoading } from "../shared/PageLoading";
import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import Image from "next/image";
import { useMithril } from "../MithrilContext";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { Save, Trash2, Download, Upload, FileDown, Plus, ChevronDown, ChevronLeft, ChevronRight, Eye, Play, Combine, History, User as UserIcon, Package, ImagePlus, X } from "lucide-react";
import { getProviderConstraints, getDefaultProviderId, getProviderOptions, isValidProviderId } from "../VideoGenerator/providers";
import { compressBase64Image } from "../ImageToVideo/ImageToScriptWriter/utils/imageCompression";
import { ASPECT_RATIOS, isValidAspectRatio } from "../VideoGenerator/types";
import type { AspectRatio } from "../VideoGenerator/providers/types";
import {
  getWebnovelTrailerMeta,
  getWebnovelTrailerClipsByPart,
  saveWebnovelTrailerMeta,
  saveWebnovelTrailerClip,
  saveWebnovelTrailerClipsBatch,
  updateWebnovelTrailerClipStatus,
  updateWebnovelTrailerClipPromptSourceKo,
  deleteWebnovelTrailerClip,
  clearWebnovelTrailerPart,
  mapJobToClipUpdate,
  getActiveProjectJobs,
  getImageGenFrames,
  resolvePredecessorFinalClip,
  loadStoryboardPart,
  type WebnovelTrailerClipDocument,
} from "../services/firestore";
import { useVideoOrchestrator, type ClipUpdate } from "../VideoGenerator/useVideoOrchestrator";
import { useAudioEmbedOrchestrator, type AudioEmbedUpdate } from "./useAudioEmbedOrchestrator";
import { computeDialogueAudioHash } from "@/utils/dialogueAudioHash";
import { getVideoUrl } from "@/utils/urls";
import { buildVoiceMap, TTS_VOICES } from "@/utils/voiceAssignment";
import { getVoiceConfig, saveVoiceConfig } from "../services/firestore/voiceConfig";
import { LANGUAGE_OPTIONS } from "../audio/AudioExportPanel";
import { getCharacters } from "../services/firestore/characterSheet";
import type { CharacterVoiceAssignment, CharacterDocument, ClipDocument, DialogueLanguage } from "../services/firestore/types";
import { useProject } from "@/contexts/ProjectContext";
import { resolveStyle, getStyleEntry, ALL_STYLE_IDS } from "@/lib/ai/directing-style";
import { updateProject } from "../services/firestore/projects";
import { GUIDED_STYLES, GUIDED_STYLE_ORDER, getProjectStylePrompt, resolveStylePrompt, withProjectStyleLine, type GuidedStyleId } from "../Studio/styleConfig";
import type { WebnovelTrailerFrame, WebnovelTrailerColumnMapping, VideoHistoryEntry } from "./types";
import { DEFAULT_WEBNOVEL_MAPPING } from "./types";
import { useTranslateOnSave } from "../hooks/useTranslateOnSave";
import TranslationBadge from "../shared/TranslationBadge";
import PromptReadingBadge from "../shared/PromptReadingBadge";
import { usePromptReadingTranslation, type PromptReadingTranslation } from "../hooks/usePromptReadingTranslation";
import { getModeStages } from "../config/projectTypes";
import { parseCSV, autoDetectMapping, applyMapping } from "./utils/csvHelpers";
import { attachDirectionAnalysis, buildFramesFromStoryboardClips } from "./utils/storyboardImport";
import { getVariantVideoUrl, getVariantStatus, getVariantS3FileName } from "./utils/variantVideoState";
import {
  getEffectivePromptSource,
  getEffectivePromptValue,
  getVariantPromptField,
  type ProviderPromptField,
  type VariantKey,
  type VariantPromptField,
} from "./utils/effectivePrompt";
import { repairImageGenFramePartIndex, assignImageGenFramesToPart } from "../services/firestore/imageGenRepair";
import { mergeStage7Images, type Stage7ImageUpdate } from "./utils/stage7ImageSync";
import type { FrameGenerator } from "./utils/frameLabelVariant";
import { detectSeedanceAlert, requiresBgmStripping, stripBgmFromPrompt } from "./utils/apiSelector";
import VideoInpaintEditor from "@/components/Mithril/VideoInpaint/VideoInpaintEditor";
import { useConfirmDelete, type ConfirmDeleteOptions } from "../shared/ConfirmDeleteDialog";
import { StageSidebarPortal } from "../StageSidebarContext";
import AudioExportPanel from "../audio/AudioExportPanel";
import ClipReviewModal from "./ClipReviewModal";
import { HookTypeBadge } from "../StoryAdaptation/components/HookTypeBadge";
import { HardSceneBadge } from "./components/HardSceneBadge";
import { CharRefFormatBadge } from "./components/CharRefFormatBadge";
import { useMithrilAuth } from "../auth/MithrilAuthContext";
import { HardSceneSummary } from "./components/HardSceneSummary";
import { hardSceneBucket, type HardSceneBucket } from "./components/hardSceneLabels";
import { textHash, type HardSceneState } from "./utils/hardSceneLookup";
import { useHardSceneStates } from "./utils/useHardSceneStates";
import { isHardSceneFlagsEnabled } from "../shared/hardSceneFlags";
import { getStoryAdaptations } from "../services/firestore/storyAdaptation";
import type { AdaptedScene, VideoPromptSource } from "../services/firestore/types";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { Textarea } from "@/components/shadcnUI/Textarea";
import { matchSheetsForPrompt } from "../shared/sheetMatching";
import { buildReferenceList, selectReferenceSheets } from "../shared/referenceSelection";
import { withCharacterStageSheets, type SheetAsset } from "../shared/characterSheetAssets";
import { formatDialogue, humanizeIdTokens } from "../shared/displayName";
import { VideoPromptEditor } from "./VideoPromptEditor";
import { parseVideoPrompt, composeVideoPrompt } from "./utils/videoPromptFields";
import { clipTokenText, clipTokens } from "./utils/clipTokens";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/shadcnUI/DropdownMenu";

// ============================================================
// Loader
// ============================================================

function Loader({ message }: { message: string }) {
  return <PageLoading message={message} />;
}


// ============================================================
// TrailerClipCard
// ============================================================

interface TrailerClipCardProps {
  frame: WebnovelTrailerFrame;
  /** Character and item sheets of the project: the clip's tags show the sheet of the character / item they name. */
  sheetAssets?: SheetAsset[];
  /** Add / remove a reference image of this clip (the "+ 참고 이미지" button of the tag row). */
  onAddReferenceImage?: (id: string, data: string) => void;
  onRemoveReferenceImage?: (id: string, url: string) => void;
  globalProvider: string;
  onGenerate: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onRegenerate: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onCancel: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onGenerateAllVariants: (id: string) => void;
  onDelete: (id: string) => void;
  onUpdatePrompt: (id: string, field: PromptField, value: string) => void;
  /** Fired when an edit session ends — translates the value (#803). */
  onCommitPrompt: (frame: WebnovelTrailerFrame, field: VariantPromptField, value: string) => void;
  /** "Keep Korean" (#803) — only applies to `videoPromptA`-`D`. */
  onKeepKoreanPrompt: (id: string, field: VariantPromptField) => void;
  onUpdateStartImage: (id: string, data: string | null) => void;
  onUpdateVariantImage: (id: string, variant: 'A' | 'B' | 'C' | 'D', data: string | null) => void;
  onUpdateDuration: (id: string, duration: string) => void;
  onUpdateVideoApi: (id: string, videoApi: string) => void;
  onSelectVariant: (id: string, variant: 'A' | 'B' | 'C' | 'D') => void;
  onRemoveVariant: (id: string, variant: 'B' | 'C' | 'D') => void;
  onEdit: (frameId: string, variant: 'A' | 'B' | 'C' | 'D', videoUrl: string) => void;
  /** Swaps the current video for a previously-replaced one from videoHistory{Variant},
   *  pushing the current one into history in its place — a true swap, nothing lost. */
  onRestoreVariant: (frameId: string, variant: 'A' | 'B' | 'C' | 'D', entry: VideoHistoryEntry) => void;
  /** #598: every destructive action inside the card confirms before it runs. */
  requestDelete: (action: () => void, options?: ConfirmDeleteOptions) => void;
  /** #598: the mockup labels each card with its scene number and hook type. */
  hookType?: AdaptedScene['hookType'];
  /** Warn-only hard-scene state for the selected variant (#971). Absent with the gate OFF: no badge. */
  hardScene?: HardSceneState;
  /** Admins see which character reference format the clip was made with (#978). */
  isAdmin?: boolean;
  /**
   * #804 reading layer. Instantiated once by the parent for the whole clip
   * grid so the IntersectionObserver and request batching are shared across
   * cards. Omit to keep the prompt panel in English.
   */
  readTranslation?: PromptReadingTranslation;
  /**
   * A commit for this clip is still round-tripping KO->EN. Generating now would
   * submit the pre-edit prompt, so every entry point is held until it lands.
   */
  isPromptTranslating?: boolean;
}

const VARIANT_DEFS = [
  { key: 'A' as const, label: 'Device',     imageKey: 'imageUrlA' as const, attentionKey: 'attentionDevice' as const },
  { key: 'B' as const, label: 'Action',     imageKey: 'imageUrlB' as const, attentionKey: 'attentionAction' as const },
  { key: 'C' as const, label: 'Expression', imageKey: 'imageUrlC' as const, attentionKey: 'attentionExpression' as const },
  { key: 'D' as const, label: 'Mood',       imageKey: 'imageUrlD' as const, attentionKey: 'attentionMood' as const },
];

type PromptField = ProviderPromptField | VariantPromptField;

const FALLBACK_CLIP_DURATIONS = [5, 8, 10];

/** Whole-second range the user may pick: provider's min..max (1s steps). */
function getDurationRange(supported: number[]): number[] {
  const min = Math.min(...supported);
  const max = Math.max(...supported);
  return Array.from({ length: max - min + 1 }, (_, i) => min + i);
}

/** Nearest value the provider API actually accepts. */
function snapToSupportedDuration(requested: number, supported: number[]): number {
  return supported.reduce((prev, curr) =>
    Math.abs(curr - requested) < Math.abs(prev - requested) ? curr : prev
  );
}

function getSelectedImageUrl(frame: WebnovelTrailerFrame): string | null {
  const v = frame.selectedVariant ?? 'A';
  // B/C/D are style picks on A's shared reference image, not independent
  // uploads — fall back to it before the legacy single-image field.
  return { A: frame.imageUrlA, B: frame.imageUrlB, C: frame.imageUrlC, D: frame.imageUrlD }[v]
    ?? frame.imageUrlA ?? frame.imageUrl ?? null;
}


/**
 * #598: every save path persisted `sceneIndex: 0`, so restored clips all claimed
 * to be scene 1 — which made the scene-number header and the hookType chip read scene 0
 * for every card. frameNumber ("N-M") still encodes the real coordinates, so
 * recover them on load for documents written before the save paths were fixed.
 */
function parseSceneCoords(frameNumber: string | number | null | undefined): { sceneIndex: number; clipIndex: number } | null {
  const match = String(frameNumber ?? '').trim().match(/^(\d+)-(\d+)$/);
  if (!match) return null;
  return { sceneIndex: parseInt(match[1], 10) - 1, clipIndex: parseInt(match[2], 10) - 1 };
}

function normalizeSequenceNumber(value: string | number | null | undefined): string | null {
  const raw = String(value ?? '').trim();
  if (!raw) return null;
  const digits = raw.match(/\d+/)?.[0];
  if (!digits) return raw.toLowerCase();
  return String(parseInt(digits, 10));
}

function parseBulkVariantFilename(fileName: string): { sequenceNumber: string; variant: VariantKey } | null {
  const baseName = fileName.replace(/\.[^.]+$/, '').trim();
  const match = baseName.match(/^(?:frame|clip)?[_\-\s]*0*(\d+)[_\-\s]*([ABCD])$/i);
  if (!match) return null;

  return {
    sequenceNumber: String(parseInt(match[1], 10)),
    variant: match[2].toUpperCase() as VariantKey,
  };
}

/**
 * Exported for tests only — the stage renders it internally. Kept in this
 * module rather than split out so the card stays beside the prompt-field
 * helpers it depends on.
 */
export function TrailerClipCard({
  frame,
  sheetAssets,
  onAddReferenceImage,
  onRemoveReferenceImage,
  globalProvider,
  onGenerate,
  onRegenerate,
  onCancel,
  onGenerateAllVariants,
  onDelete,
  onUpdatePrompt,
  onCommitPrompt,
  onKeepKoreanPrompt,
  onUpdateStartImage,
  onUpdateVariantImage,
  onUpdateDuration,
  onUpdateVideoApi,
  onSelectVariant,
  onRemoveVariant,
  onEdit,
  onRestoreVariant,
  requestDelete,
  hookType,
  hardScene,
  isAdmin = false,
  readTranslation,
  isPromptTranslating,
}: TrailerClipCardProps) {
  const { t } = useLanguage();
  const [showContext, setShowContext] = useState(false);
  // While editing, the textarea is driven by this local draft rather than by the
  // resolved prompt — otherwise clearing the field (or deleting every line) would
  // fall back to the DirectionAnalysis text mid-edit and undo the deletion.
  const [promptDraft, setPromptDraft] = useState<string | null>(null);
  // #804: whether the director has actually typed in this edit session. In the
  // Korean reading mode the textarea opens pre-filled with a *translation*, so
  // committing an untouched draft would round-trip KO->EN and rewrite the
  // canonical prompt with a paraphrase of itself.
  const [isPromptDirty, setIsPromptDirty] = useState(false);
  const [isPromptEditing, setIsPromptEditing] = useState(false);
  const [uploadingVariant, setUploadingVariant] = useState<'A' | 'B' | 'C' | 'D' | null>(null);

  const effectiveProvider = frame.videoApi || globalProvider;
  const selectedVariant = frame.selectedVariant ?? 'A';
  const promptField = getVariantPromptField(selectedVariant);
  const promptValue = getEffectivePromptValue(frame, effectiveProvider, selectedVariant);
  // #804. Machine-authored video prompts (DirectionAnalysis output) are English;
  // this renders them in Korean for reading and editing while `promptValue`
  // stays the canonical text that is persisted and sent to the provider.
  const koReading = !!readTranslation?.active;
  const promptSourceKo = frame.promptSourceKo?.[promptField];
  const promptRendering = koReading
    ? readTranslation!.getDisplay(promptValue, promptSourceKo)
    : { text: promptValue, isTranslated: false, isLoading: false };
  const selectedImageUrl = getSelectedImageUrl(frame);
  const startImageSrc = frame.imageData || selectedImageUrl;

  const selectedVideoUrl = getVariantVideoUrl(frame, selectedVariant);
  const selectedStatus = getVariantStatus(frame, selectedVariant);
  const videoHistory = (frame[`videoHistory${selectedVariant}` as keyof WebnovelTrailerFrame] as VideoHistoryEntry[] | undefined) ?? [];
  // B/C/D fall back to A's shared reference image (see generateFrame) — they're
  // directing-attention style picks on the same image, not independent uploads.
  const canGenerate = !!((frame[`imageUrl${selectedVariant}` as keyof WebnovelTrailerFrame] as string | null) || frame.imageUrlA || frame.imageData) && !!promptValue.trim() && !isPromptTranslating;
  const isProcessing = selectedStatus === 'pending' || selectedStatus === 'generating' || selectedStatus === 'retrying';
  const isDone = selectedStatus === 'completed' && !!selectedVideoUrl;
  const isError = selectedStatus === 'failed';
  const supportedDurations = getProviderConstraints(effectiveProvider)?.durations ?? FALLBACK_CLIP_DURATIONS;
  const durationOptions = getDurationRange(supportedDurations);
  const parsedDuration = Math.round(parseFloat(frame.clipLength ? frame.clipLength.replace(/[^0-9.]/g, '') : '5')) || durationOptions[0];
  // Clamp into the provider's range so the <select> always has a matching option.
  const currentDuration = String(Math.min(Math.max(parsedDuration, durationOptions[0]), durationOptions[durationOptions.length - 1]));
  const apiDuration = snapToSupportedDuration(Number(currentDuration), supportedDurations);

  const loadVariantImageFile = (variant: 'A' | 'B' | 'C' | 'D', file: File) => {
    setUploadingVariant(variant);
    const reader = new FileReader();
    reader.onload = (evt) => {
      onUpdateVariantImage(frame.id, variant, evt.target?.result as string);
      setUploadingVariant(null);
    };
    reader.readAsDataURL(file);
  };

  const handleVariantImageUpload = (variant: 'A' | 'B' | 'C' | 'D') => (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    loadVariantImageFile(variant, file);
    e.target.value = '';
  };

  // Drag a reference image straight onto a variant slot instead of going
  // through the file picker.
  const [dragOverVariant, setDragOverVariant] = useState<'A' | 'B' | 'C' | 'D' | null>(null);
  const handleVariantImageDrop = (variant: 'A' | 'B' | 'C' | 'D') => (e: React.DragEvent<HTMLButtonElement>) => {
    e.preventDefault();
    setDragOverVariant(null);
    const file = e.dataTransfer.files?.[0];
    if (file && file.type.startsWith('image/')) loadVariantImageFile(variant, file);
  };

  // Only a clip whose panel is open needs a rendering, so registration happens
  // on the expanded panel — not the card. A collapsed grid costs nothing.
  const setPromptPanelNode = useCallback(
    (el: HTMLDivElement | null) => {
      readTranslation?.registerNode(el, promptValue, "video");
    },
    [readTranslation, promptValue]
  );

  // A rendering that lands after the editor opened replaces the English
  // placeholder, but never what the director has already started typing.
  useEffect(() => {
    if (!isPromptEditing || !koReading || isPromptDirty) return;
    if (promptRendering.isTranslated) setPromptDraft(promptRendering.text);
  }, [isPromptEditing, koReading, isPromptDirty, promptRendering.isTranslated, promptRendering.text]);

  const promptFieldLabel = `${t("trailer_video_prompt")} (${selectedVariant})`;
  // Characters and items of this clip, read from the ID tokens in its prompts: shown as tags above the prompt
  // and offered in the prompt editor's character field.
  const clipText = clipTokenText(frame, promptValue);
  const clipTags = (kind: "C" | "I") => {
    const byName = new Map<string, string | null>();
    for (const token of clipTokens(clipText, kind)) {
      const name = humanizeIdTokens(token);
      if (!name) continue;
      const sheet = sheetAssets ? matchSheetsForPrompt(token, sheetAssets)[0] : undefined;
      if (!byName.has(name) || (!byName.get(name) && sheet)) byName.set(name, sheet?.imageUrl ?? null);
    }
    return Array.from(byName, ([name, imageUrl]) => ({ name, imageUrl }));
  };
  const clipCharacterTags = clipTags("C");
  const clipItemTags = clipTags("I");
  // Sheets of the project that this clip does not use yet, offered by the "+ 캐릭터" button.
  const usedSheets = new Set((sheetAssets ?? []).flatMap((a) => (matchSheetsForPrompt(clipText, [a]).length ? [a.id] : [])));
  const sheetLabel = (asset: SheetAsset) => humanizeIdTokens(asset.name.split(/[:：]/)[0].trim()) || asset.name;
  const taggedNames = new Set([...clipCharacterTags, ...clipItemTags].map((tag) => tag.name));
  const addableSheets = (sheetAssets ?? []).filter(
    (a, i, all) => !usedSheets.has(a.id) && !taggedNames.has(sheetLabel(a)) && all.findIndex((b) => sheetLabel(b) === sheetLabel(a)) === i,
  );
  const detectedClipCharacters = clipCharacterTags.map((tag) => tag.name);
  const detectedClipItems = clipItemTags.map((tag) => tag.name);

  // Adding a character / item from the tag row writes its ID token into the video prompt, which is what both the
  // tags and the reference sheets sent to the model are read from.
  const addSheetToPrompt = (asset: SheetAsset) => {
    const token = asset.name.split(/[:：]/)[0].trim();
    if (!token) return;
    // The token goes into the stored (English) prompt directly: running it through the Korean-to-English commit
    // would transliterate the name inside the token and break the match with the character's sheet.
    const parsed = parseVideoPrompt(promptValue);
    const characters = [parsed.fields.characters, token].filter((part) => part && part.trim()).join(", ");
    const next = composeVideoPrompt({ ...parsed.fields, characters }, { lead: parsed.lead, lang: parsed.lang, format: parsed.format });
    onUpdatePrompt(frame.id, promptField, next);
    setPromptDraft(null);
    setIsPromptDirty(false);
  };

  // Editing starts from whatever is on screen: if the clip has no manual prompt yet the
  // DirectionAnalysis text is copied into videoPrompt(A-D) so the box opens populated and
  // every later keystroke persists to that field instead of being recomputed away.
  const beginPromptEdit = () => {
    if (!frame[promptField]?.trim() && promptValue.trim()) {
      onUpdatePrompt(frame.id, promptField, promptValue);
    }
    setPromptDraft(koReading ? promptRendering.text : promptValue);
    setIsPromptDirty(false);
    setIsPromptEditing(true);
  };

  // Ending an edit session is what triggers translation (#803). Blur fires
  // this too, so switching variant or clicking away commits as well; a second
  // commit of already-English text costs nothing (the hook short-circuits
  // non-Korean input before any network call).
  const commitPromptEdit = () => {
    // Nothing typed in Korean mode means the draft is still the machine
    // rendering — committing it would translate the prompt back into a
    // paraphrase of the English it came from.
    if (koReading && !isPromptDirty) return;
    const current = promptDraft ?? promptValue;
    if (current.trim()) onCommitPrompt(frame, promptField, current);
    setIsPromptDirty(false);
  };

  const endPromptEdit = () => {
    commitPromptEdit();
    setPromptDraft(null);
  };

  // Switching variant switches prompt field — drop the draft so the new one is shown.
  useEffect(() => {
    setPromptDraft(null);
    setIsPromptDirty(false);
    setIsPromptEditing(false);
  }, [selectedVariant]);

  // Generation state for a directing-style variant — used both by the single
  // reference-image box (A) and the add/remove chips for B/C/D below.
  const getVariantMeta = (v: typeof VARIANT_DEFS[number]) => {
    const status = getVariantStatus(frame, v.key);
    const videoUrl = getVariantVideoUrl(frame, v.key);
    const isGenerating = status === 'generating' || status === 'pending' || status === 'retrying';
    const isDone = status === 'completed' && !!videoUrl;
    const isFailed = status === 'failed';
    const hasContent = isGenerating || isDone || isFailed || !!frame[v.imageKey];
    return { status, videoUrl, isGenerating, isDone, isFailed, hasContent };
  };

  return (
    <Card id={`trailer-clip-${frame.id}`} className="bg-gray-900 rounded-lg border-gray-700 overflow-hidden flex flex-col p-0 gap-0 shadow-md hover:shadow-xl transition-all duration-300">
      {/* Header — scene number + hook type on the left, API / duration / delete on the right (#598) */}
      <div className="bg-gray-950 px-4 py-2 border-b border-gray-800 flex justify-between items-center gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <span className="text-sm font-bold text-white whitespace-nowrap" title={`${t("trailer_clip")} ${frame.frameNumber}`}>
            {t("imagegen_scene")} {frame.sceneIndex + 1}
          </span>
          {hookType && <HookTypeBadge hookType={hookType} />}
          {hardScene && <HardSceneBadge state={hardScene} />}
          <CharRefFormatBadge isAdmin={isAdmin} format={frame.directionAnalysis?.characterRefFormat} />
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1">
            <span className="text-[10px] text-gray-500 uppercase font-bold">API :</span>
            <select
              className="bg-gray-800 text-xs text-gray-300 border border-gray-700 rounded px-1 py-0.5 focus:outline-none focus:ring-0"
              value={frame.videoApi || ''}
              onChange={(e) => onUpdateVideoApi(frame.id, e.target.value)}
            >
              <option value="">{t("trailer_provider_default")} ({getProviderOptions().find(p => p.id === globalProvider)?.name || globalProvider})</option>
              {getProviderOptions().map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
          <div className="flex items-center gap-1">
            <span className="text-[10px] text-gray-500 uppercase font-bold">{t("trailer_duration_label")} :</span>
            <select
              className="bg-gray-800 text-xs text-gray-300 border border-gray-700 rounded px-1 py-0.5 focus:outline-none focus:ring-0"
              value={currentDuration}
              onChange={(e) => onUpdateDuration(frame.id, e.target.value)}
            >
              {/* Any whole second within the provider's min..max. Providers whose API
                  only takes discrete lengths (Sora 4/8/12, Veo3 4/6/8, ...) get the
                  nearest supported value at request time — see the hint below. */}
              {durationOptions.map((d) => (
                <option key={d} value={String(d)}>{d}s</option>
              ))}
            </select>
            {apiDuration !== Number(currentDuration) && (
              <span className="text-[10px] text-amber-400 whitespace-nowrap">
                {interpolate(t("trailer_duration_snap_hint"), { actual: apiDuration })}
              </span>
            )}
          </div>
          <Button
            size="icon"
            variant="ghost"
            onClick={() => requestDelete(
              () => onDelete(frame.id),
              { title: `${t("trailer_confirm_delete_clip_prefix")}${frame.frameNumber}${t("trailer_confirm_delete_clip_suffix")}` }
            )}
            className="h-auto w-auto p-1 text-red-500/80 hover:text-red-400 hover:bg-transparent transition-colors"
            title={t("trailer_delete_clip")}
          >
            <Trash2 className="h-4 w-4" />
          </Button>
        </div>
      </div>

      <div className="flex flex-col flex-1 p-3 gap-3">
        {/* Higgsfield-style split: video canvas on the left, reference images
            + prompt panel stacked on the right. */}
        <div className="flex flex-col sm:flex-row gap-3">
        {/* Section 3: Video output — shows selected variant (moved left, primary canvas) */}
        <div className="sm:w-1/2 aspect-video w-full bg-black/20 rounded-md flex items-center justify-center relative">
          {isDone ? (
            <div className="relative w-full h-full group">
              <video src={selectedVideoUrl!} controls className="w-full h-full object-contain rounded" poster={startImageSrc || undefined} />
              {/* Inpaint moved into the regenerate dropdown as partial regeneration (#598) */}
              <div className="absolute top-1 right-1 opacity-0 group-hover:opacity-100 transition-opacity flex gap-1">
                <a
                  href={frame[`s3FileName${selectedVariant}` as keyof WebnovelTrailerFrame] as string
                    ? `/api/video/download?s3FileName=${encodeURIComponent(frame[`s3FileName${selectedVariant}` as keyof WebnovelTrailerFrame] as string)}&downloadFileName=${encodeURIComponent(`clip_${frame.frameNumber}_${selectedVariant}.mp4`)}`
                    : selectedVideoUrl!}
                  download
                  className="bg-gray-900/80 p-1.5 rounded-full text-white hover:bg-[#619CD1] block"
                >
                  <Download className="h-3.5 w-3.5" />
                </a>
              </div>
            </div>
          ) : isProcessing ? (
            <div className="flex flex-col items-center">
              <div className="animate-spin rounded-full h-6 w-6 border-t-2 border-b-2 border-[#619CD1] mb-1"></div>
              <span className="text-xs text-[#619CD1] animate-pulse">{selectedStatus === 'retrying' ? t("trailer_retrying") : t("trailer_generating")}</span>
            </div>
          ) : isError ? (
            <div className="text-center px-2">
              <p className="text-red-400 text-xs">{(frame as unknown as Record<string, string>)[`error${selectedVariant}`] || t("trailer_failed")}</p>
              <Button variant="ghost" onClick={() => onRegenerate(frame.id, selectedVariant)} className="h-auto p-0 mt-1 text-xs underline text-gray-400 hover:text-white hover:bg-transparent">{t("trailer_retry")}</Button>
            </div>
          ) : (
            <div className="text-center opacity-30">
              <svg xmlns="http://www.w3.org/2000/svg" className="h-8 w-8 mx-auto mb-1 text-gray-400" viewBox="0 0 20 20" fill="currentColor">
                <path fillRule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zM9.555 7.168A1 1 0 008 8v4a1 1 0 001.555.832l3-2a1 1 0 000-1.664l-3-2z" clipRule="evenodd" />
              </svg>
              <p className="text-xs">{t("trailer_ready")} ({selectedVariant})</p>
            </div>
          )}
        </div>

        {/* Right column: reference-image strip on top, prompt panel below */}
        <div className="sm:w-1/2 flex flex-col gap-3 min-w-0">
        {/* Section 1: single shared reference image (A). Directing-style variants
            (B/C/D = Action/Expression/Mood) are added/removed from the dropdown
            and chips next to the prompt label below instead of living here as
            fixed always-visible tiles. */}
        <div className="w-28 shrink-0">
          {(() => {
            const v = VARIANT_DEFS[0];
            const isLegacyStartImage = !frame.imageUrlA && !!startImageSrc;
            const url = frame.imageUrlA || (isLegacyStartImage ? startImageSrc : null);
            const isSelected = (frame.selectedVariant ?? 'A') === 'A';
            const attentionLabel = frame.attentionDevice;
            const isUploading = uploadingVariant === 'A';
            const { isGenerating: vGenerating, isDone: vDone, isFailed: vFailed } = getVariantMeta(v);

            return (
              <button
                onClick={() => onSelectVariant(frame.id, 'A')}
                onDragOver={(e) => { e.preventDefault(); setDragOverVariant('A'); }}
                onDragLeave={() => setDragOverVariant((prev) => (prev === 'A' ? null : prev))}
                onDrop={handleVariantImageDrop('A')}
                className={`relative w-full rounded overflow-hidden border-2 transition-all group ${
                  dragOverVariant === 'A' ? 'border-[#619CD1] ring-2 ring-[#619CD1]/50' : isSelected ? 'border-blue-500' : 'border-gray-700 hover:border-gray-500'
                }`}
                style={{ aspectRatio: '4/3' }}
              >
                {isUploading ? (
                  <div className="w-full h-full bg-gray-800 flex items-center justify-center">
                    <span className="text-gray-500 text-[10px]">...</span>
                  </div>
                ) : url ? (
                  <img src={url} alt={`${t("trailer_variant")} A`} className="w-full h-full object-cover" />
                ) : (
                  <div className="w-full h-full bg-gray-800 flex flex-col items-center justify-center gap-0.5">
                    <svg xmlns="http://www.w3.org/2000/svg" className="w-3.5 h-3.5 text-gray-600" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2M16 8l-4-4-4 4M12 4v12" />
                    </svg>
                    <span className="text-gray-600 text-xs font-bold">A</span>
                  </div>
                )}

                {/* Per-variant video status indicator — always visible */}
                {(vGenerating || vDone || vFailed) && (
                  <div className="absolute top-0.5 left-0.5 z-10 pointer-events-none">
                    {vGenerating && <div className="w-3 h-3 rounded-full border border-[#619CD1] border-t-transparent animate-spin" />}
                    {vDone && <div className="w-3 h-3 rounded-full bg-green-500 flex items-center justify-center"><svg className="w-2 h-2 text-white" viewBox="0 0 12 12" fill="currentColor"><path d="M2 6l3 3 5-5" stroke="currentColor" strokeWidth={1.5} fill="none" strokeLinecap="round" strokeLinejoin="round"/></svg></div>}
                    {vFailed && <div className="w-3 h-3 rounded-full bg-red-500 flex items-center justify-center"><span className="text-white text-[8px] font-bold">!</span></div>}
                  </div>
                )}

                {/* Corner icons: upload + generate/cancel — visible on hover */}
                <div className="absolute top-0.5 right-0.5 flex gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity z-10">
                  {/* Upload */}
                  <label
                    className="cursor-pointer flex items-center justify-center w-4 h-4 bg-black/70 hover:bg-[#619CD1] rounded text-white"
                    onClick={(e) => e.stopPropagation()}
                    title={url ? t("trailer_replace_image") : t("trailer_upload_image")}
                  >
                    <input type="file" accept="image/*" className="hidden" onChange={handleVariantImageUpload('A')} />
                    <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5}>
                      <path strokeLinecap="round" strokeLinejoin="round" d="M4 16v2a2 2 0 002 2h12a2 2 0 002-2v-2M16 8l-4-4-4 4M12 4v12" />
                    </svg>
                  </label>
                  {/* Generate / Cancel */}
                  {url && (
                    vGenerating ? (
                      <button
                        onClick={(e) => { e.stopPropagation(); onCancel(frame.id, 'A'); }}
                        className="flex items-center justify-center w-4 h-4 bg-red-700/80 hover:bg-red-600 rounded text-white"
                        title={t("trailer_cancel_generation")}
                      >
                        <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="1"/></svg>
                      </button>
                    ) : (
                      <button
                        onClick={(e) => { e.stopPropagation(); vDone ? onRegenerate(frame.id, 'A') : onGenerate(frame.id, 'A'); }}
                        className="flex items-center justify-center w-4 h-4 bg-black/70 hover:bg-[#619CD1] rounded text-white"
                        title={vDone ? t("trailer_regenerate_video") : t("trailer_generate_video")}
                      >
                        <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>
                      </button>
                    )
                  )}
                  {/* Remove image */}
                  {url && (
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        requestDelete(
                          () => isLegacyStartImage
                            ? onUpdateStartImage(frame.id, null)
                            : onUpdateVariantImage(frame.id, 'A', null),
                          { title: `${t("trailer_confirm_delete_image_prefix")}A${t("trailer_confirm_delete_image_suffix")}` }
                        );
                      }}
                      className="flex items-center justify-center w-4 h-4 bg-black/70 hover:bg-red-600 rounded text-white"
                      title={t("trailer_remove_image")}
                    >
                      <svg xmlns="http://www.w3.org/2000/svg" className="w-2.5 h-2.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                      </svg>
                    </button>
                  )}
                </div>

                <div className={`absolute bottom-0 left-0 right-0 px-1 py-0.5 text-center text-[9px] font-bold truncate pointer-events-none ${isSelected ? 'bg-blue-500/80 text-white' : 'bg-black/60 text-gray-300'}`}>
                  {attentionLabel || v.label}
                </div>
              </button>
            );
          })()}
        </div>

        {/* Characters and items this clip's video uses, as tags (their sheets go to the model as references),
            plus reference images the director added, and buttons to add either. */}
        <div className="flex flex-wrap items-center gap-2">
          {clipCharacterTags.map(({ name, imageUrl }) => (
            <span
              key={`c-${name}`}
              className="flex items-center gap-1.5 rounded-full border border-[rgba(143,171,212,0.3)] bg-[rgba(143,171,212,0.1)] py-1 pl-1.5 pr-2.5 text-[11px] text-white/80"
            >
              {imageUrl ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={imageUrl} alt={name} className="h-7 w-10 rounded object-cover" />
              ) : (
                <UserIcon className="h-3.5 w-3.5 text-[#8DB9E3]" />
              )}
              <span className="max-w-[140px] truncate">{name}</span>
            </span>
          ))}
          {clipItemTags.map(({ name, imageUrl }) => (
            <span
              key={`i-${name}`}
              className="flex items-center gap-1.5 rounded-full border border-amber-300/30 bg-amber-300/10 py-1 pl-1.5 pr-2.5 text-[11px] text-white/80"
            >
              {imageUrl ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={imageUrl} alt={name} className="h-7 w-10 rounded object-cover" />
              ) : (
                <Package className="h-3.5 w-3.5 text-amber-200" />
              )}
              <span className="max-w-[140px] truncate">{name}</span>
            </span>
          ))}
          {(frame.extraReferenceUrls ?? []).map((url) => (
            <span key={url} className="group relative h-9 w-12 overflow-hidden rounded border border-white/15">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={url} alt={t("trailer_reference_image")} className="h-full w-full object-cover" />
              <button
                type="button"
                onClick={() => onRemoveReferenceImage?.(frame.id, url)}
                title={t("trailer_remove_image")}
                className="absolute right-0 top-0 hidden rounded-bl bg-black/70 p-0.5 text-white hover:bg-red-600 group-hover:block"
              >
                <X className="h-3 w-3" />
              </button>
            </span>
          ))}

          {addableSheets.length > 0 && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <button
                  type="button"
                  className="flex items-center gap-1 rounded-full border border-dashed border-white/25 px-2.5 py-1 text-[11px] text-white/60 transition-colors hover:border-[#619CD1] hover:text-white"
                >
                  <Plus className="h-3 w-3" />
                  {t("trailer_add_character")}
                </button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start" className="max-h-72 overflow-y-auto">
                {addableSheets.map((asset) => (
                  <DropdownMenuItem key={asset.id} onClick={() => addSheetToPrompt(asset)}>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={asset.imageUrl} alt="" className="h-7 w-10 shrink-0 rounded object-cover" />
                    <span className="truncate">{sheetLabel(asset)}</span>
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}

          {onAddReferenceImage && (frame.extraReferenceUrls ?? []).length < 4 && (
            <label className="flex cursor-pointer items-center gap-1 rounded-full border border-dashed border-white/25 px-2.5 py-1 text-[11px] text-white/60 transition-colors hover:border-[#619CD1] hover:text-white">
              <ImagePlus className="h-3 w-3" />
              {t("trailer_add_reference_image")}
              <input
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (!file) return;
                  const reader = new FileReader();
                  reader.onload = (evt) => onAddReferenceImage(frame.id, evt.target?.result as string);
                  reader.readAsDataURL(file);
                }}
              />
            </label>
          )}
        </div>

        {/* Section 2: Prompt — always visible and directly editable (Higgsfield-style side panel) */}
        <div className="flex flex-col flex-1 min-h-0">
          <div className="flex items-center justify-between gap-2 mb-1.5 flex-wrap">
            <span className="text-sm font-semibold text-gray-100 truncate">{promptFieldLabel}</span>
            <div className="flex items-center gap-1.5 flex-wrap">
              {promptSourceKo ? (
                <TranslationBadge
                  sourceKo={promptSourceKo}
                  onKeepKorean={() => onKeepKoreanPrompt(frame.id, promptField)}
                />
              ) : promptRendering.isTranslated ? (
                <PromptReadingBadge englishText={promptValue} />
              ) : null}
              {/* B/C/D directing-style variant chips + "add another variant" dropdown
                  removed (#6 backlog) — "다른 영상 태그"/"작게 뜨는 다른 버전 영상".
                  Only the primary (A) generation above remains. */}

              {(frame.dialogue || frame.sfx || frame.story) && (
                <Button
                  variant="ghost"
                  onClick={() => setShowContext((v) => !v)}
                  className="h-auto p-0 text-[10px] text-gray-500 hover:text-gray-300 hover:bg-transparent transition-colors flex-shrink-0"
                >
                  {showContext ? t("trailer_hide_context") : t("trailer_context")}
                </Button>
              )}
            </div>
          </div>

          <div ref={setPromptPanelNode} className="flex flex-col flex-1 min-h-0 p-3 bg-gray-950/60 border border-gray-800 rounded-lg">
            <VideoPromptEditor
              value={promptDraft ?? promptRendering.text}
              onFocus={beginPromptEdit}
              onBlur={endPromptEdit}
              disabled={promptRendering.isLoading}
              detectedCharacters={detectedClipCharacters}
              dialogueHint={frame.dialogue ? formatDialogue(frame.dialogue) : undefined}
              onChange={(next) => {
                setPromptDraft(next);
                setIsPromptDirty(true);
                // Korean mode keeps the keystrokes local: the canonical
                // field must not hold Korean, or a Generate before the
                // commit would send it straight to the provider.
                if (!koReading) onUpdatePrompt(frame.id, promptField, next);
              }}
              placeholder={`${promptFieldLabel}...`}
            />
            {promptRendering.isLoading && (
              <p className="text-[9px] text-gray-500 mt-1">{t("prompt_translate_translating")}</p>
            )}
            {frame.veoPrompt && (
              <p className="text-[9px] text-gray-600 mt-0.5 truncate">{t("trailer_fallback")}: {frame.veoPrompt.slice(0, 80)}{frame.veoPrompt.length > 80 ? '…' : ''}</p>
            )}
            {showContext && (
              <div className="mt-1.5 bg-gray-950 rounded p-2 border border-gray-700 text-[10px] text-gray-500 space-y-0.5">
                {frame.story && <p><span className="text-gray-400 font-bold">{t("trailer_context_story")}:</span> {frame.story}</p>}
                {frame.dialogue && <p><span className="text-gray-400 font-bold">{t("trailer_context_dialogue")}:</span> {frame.dialogue}</p>}
                {frame.sfx && <p><span className="text-gray-400 font-bold">{t("trailer_context_sfx")}:</span> {frame.sfx}</p>}
              </div>
            )}

            {/* Generate / Stop / Regenerate — lives with the prompt it acts on */}
            <div className="mt-2">
            <div className="flex items-start gap-1.5">
            <div className="flex-1 min-w-0">
              {isProcessing ? (
                <Button
                  onClick={() => onCancel(frame.id, selectedVariant)}
                  className="h-auto w-full text-sm font-bold py-2 px-4 rounded-lg bg-red-700 hover:bg-red-600 text-white transition-colors"
                >
                  {t("sora_stop")}
                </Button>
              ) : isDone ? (
                <DropdownMenu>
                  <DropdownMenuTrigger asChild>
                    <Button
                      disabled={!canGenerate}
                      className={`h-auto w-full flex items-center justify-center gap-1 text-sm font-bold py-2 px-4 rounded-lg transition-colors ${
                        canGenerate ? 'bg-[#619CD1] hover:bg-[#4A84BA] text-white' : 'bg-gray-800 text-gray-500 cursor-not-allowed'
                      }`}
                    >
                      {t("imagegen_regenerate")}
                      <ChevronDown className="w-3 h-3" />
                    </Button>
                  </DropdownMenuTrigger>
                  <DropdownMenuContent className="w-56 bg-gray-800 border-gray-600">
                    <DropdownMenuItem
                      onClick={() => onRegenerate(frame.id, selectedVariant)}
                      className="flex-col items-start gap-0 text-[11px] font-bold text-gray-200 focus:bg-gray-700 focus:text-gray-200"
                    >
                      {t("imagegen_regenerate_full")}
                      <span className="block text-[9px] font-normal text-gray-500">
                        {t("trailer_regenerate_full_hint")}
                      </span>
                    </DropdownMenuItem>
                    <DropdownMenuItem
                      onClick={() => onEdit(frame.id, selectedVariant, selectedVideoUrl!)}
                      className="flex-col items-start gap-0 text-[11px] font-bold text-blue-300 border-t border-gray-700 focus:bg-gray-700 focus:text-blue-300"
                    >
                      {t("imagegen_regenerate_partial")}
                      <span className="block text-[9px] font-normal text-gray-500">
                        {t("imagegen_regenerate_partial_hint")}
                      </span>
                    </DropdownMenuItem>
                  </DropdownMenuContent>
                </DropdownMenu>
              ) : (
                <Button
                  onClick={() => onGenerate(frame.id, selectedVariant)}
                  disabled={!canGenerate}
                  className={`h-auto w-full text-sm font-bold py-2 px-4 rounded-lg transition-colors ${
                    canGenerate ? 'bg-[#619CD1] hover:bg-[#4A84BA] text-white' : 'bg-gray-800 text-gray-500 cursor-not-allowed'
                  }`}
                >
                  {t("sora_clip_generate")}
                </Button>
              )}
            </div>
            {videoHistory.length > 0 && (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    variant="ghost"
                    title={t("trailer_video_history")}
                    className="h-auto shrink-0 p-2.5 rounded-lg bg-gray-800 hover:bg-gray-700 text-gray-300"
                  >
                    <History className="w-4 h-4" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent className="w-60 bg-gray-800 border-gray-600 max-h-72 overflow-y-auto">
                  {[...videoHistory].reverse().map((entry, i) => (
                    <div key={entry.createdAt} className="flex items-center">
                      <DropdownMenuItem
                        onClick={() => onRestoreVariant(frame.id, selectedVariant, entry)}
                        className="flex-1 flex-col items-start gap-0.5 text-[11px] text-gray-200 focus:bg-gray-700 focus:text-gray-200"
                      >
                        <span className="font-bold">
                          {t("trailer_video_history_version")} {videoHistory.length - i}
                        </span>
                        <span className="text-[9px] text-gray-500">
                          {new Date(entry.createdAt).toLocaleString()}
                        </span>
                      </DropdownMenuItem>
                      <DropdownMenuItem
                        asChild
                        className="shrink-0 p-2 text-gray-300 focus:bg-gray-700 focus:text-gray-200"
                      >
                        <a
                          href={entry.s3FileName
                            ? `/api/video/download?s3FileName=${encodeURIComponent(entry.s3FileName)}&downloadFileName=${encodeURIComponent(`clip_${frame.frameNumber}_${selectedVariant}_v${videoHistory.length - i}.mp4`)}`
                            : entry.url}
                          download
                          title={t("trailer_video_history_download")}
                          aria-label={t("trailer_video_history_download")}
                        >
                          <Download className="w-3.5 h-3.5" />
                        </a>
                      </DropdownMenuItem>
                    </div>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            )}
            </div>
              <Button
                onClick={() => onGenerateAllVariants(frame.id)}
                disabled={!promptValue.trim() || isProcessing || !!isPromptTranslating}
                title={t("trailer_generate_all_variants")}
                className={`h-auto mt-1.5 w-full text-sm font-bold py-2 px-4 rounded-lg transition-colors ${
                  promptValue.trim() && !isProcessing && !isPromptTranslating ? 'bg-gray-700 hover:bg-gray-600 text-white' : 'bg-gray-800 text-gray-600 cursor-not-allowed'
                }`}
              >
                {t("trailer_all")}
              </Button>
            </div>
          </div>

          {(() => {
            const seedance = detectSeedanceAlert(promptValue);
            if (!seedance) return null;
            const seedanceLabel = seedance === 'ACTION' ? 'ACTION SCENE' : seedance === 'DANCE' ? 'DANCE SCENE' : 'TRANSFORMATION SCENE';
            return (
              <a
                href="https://higgsfield.ai/ai/video"
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1 mt-1 text-[10px] text-yellow-400 hover:text-yellow-300 font-mono transition-colors"
              >
                ⚔ {seedanceLabel}{t("trailer_seedance_detected")}
              </a>
            );
          })()}
        </div>
        </div>
        </div>

      </div>
    </Card>
  );
}

// ============================================================
// Main Component
// ============================================================

// Persist Stage 7 image URLs onto the matching clip docs (only the variants that changed).
async function persistStage7ImageUpdates(
  projectId: string,
  partIndex: number,
  updates: Stage7ImageUpdate[],
): Promise<void> {
  if (updates.length === 0) return;
  await Promise.all(
    updates.map(({ rowIndex, variants }) =>
      updateWebnovelTrailerClipStatus(projectId, `${partIndex}_${rowIndex}`, {
        imageUrlA: variants.A ?? undefined,
        imageUrlB: variants.B ?? undefined,
        imageUrlC: variants.C ?? undefined,
        imageUrlD: variants.D ?? undefined,
      })
    )
  );
}

// Hangul syllables. Presence in a clip's authored `dialogue` column is what
// marks a project as Korean-scripted; `dialogueEn` holds the translation.
const HANGUL_RE = /[가-힣]/;

export default function WebnovelTrailer() {
  const {
    currentProjectId,
    videoApiKey,
    isLoading: isContextLoading,
    getGeneratedPartIndices,
    getStoryPartIndices,
    pipelineSettings,
    currentStage,
    projectType,
    uiMode,
    propDesignerGenerator,
    characterSheetGenerator,
  } = useMithril();
  const { currentProject } = useProject();
  // Which Stage 7 generator feeds this project: decides how frame labels map to
  // clip slots (webnovel: 3 / 3A start / 3B end; regular: 3A..3D = directing variants).
  const stage7GeneratorRef = useRef<FrameGenerator | null>(null);
  {
    const stage7Component = getModeStages(projectType, uiMode).find(
      (s) => s.component === 'WebnovelTrailerImageGenerator' || s.component === 'ImageGenerator',
    )?.component;
    stage7GeneratorRef.current =
      stage7Component === 'WebnovelTrailerImageGenerator' ? 'webnovel' : stage7Component === 'ImageGenerator' ? 'regular' : null;
  }
  const { toast } = useToast();
  // Stage 7 frames stored as part 0 that may belong to the selected part (manual banner)
  const [unattributedImageFrameIds, setUnattributedImageFrameIds] = useState<string[]>([]);
  const { save: translatePromptOnSave } = useTranslateOnSave();
  // #804: one reading layer for the whole clip grid — shared observer + batching.
  const readTranslation = usePromptReadingTranslation(currentProjectId);

  // ── Directing style ──────────────────────────────────────
  const [selectedStyleId, setSelectedStyleId] = useState<string | undefined>(currentProject?.styleId ?? undefined);
  useEffect(() => { setSelectedStyleId(currentProject?.styleId ?? undefined); }, [currentProject?.styleId]);

  const handlePresetSelect = useCallback((styleId: string) => {
    setSelectedStyleId(styleId);
    if (currentProjectId) void updateProject(currentProjectId, { styleId });
  }, [currentProjectId]);

  const handleClearPreset = useCallback(() => {
    setSelectedStyleId(undefined);
    if (currentProjectId) void updateProject(currentProjectId, { styleId: null });
  }, [currentProjectId]);

  // ── Visual style pack (art-look reference cards, e.g. Vintage / Watercolor) ──
  // Kept separate from `selectedStyleId` above (camera/directing-grammar preset)
  // — the two are different concepts and resolve through different registries.
  const [selectedVisualStyleId, setSelectedVisualStyleId] = useState<GuidedStyleId | undefined>(undefined);
  const visualStylePackOptions = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].thumbnail);

  const { t } = useLanguage();
  const { isAdmin } = useMithrilAuth();

  // ── Loading ──────────────────────────────────────────────
  const [isLoadingData, setIsLoadingData] = useState(true);
  const [hasLoaded, setHasLoaded] = useState(false);

  // ── Frame state ──────────────────────────────────────────
  const [frames, setFrames] = useState<WebnovelTrailerFrame[]>([]);
  const [selectedPartIndex, setSelectedPartIndex] = useState(0);
  const [showImageUploader, setShowImageUploader] = useState(true);
  const storyboardPartIndices = getGeneratedPartIndices();
  const availablePartIndices = useMemo(() => {
    const storyPartIndices = getStoryPartIndices();
    if (storyPartIndices.length > 0) return storyPartIndices;
    if (storyboardPartIndices.length > 0) return storyboardPartIndices;
    return [0];
  }, [getStoryPartIndices, storyboardPartIndices]);
  const filteredFrames = frames;
  const clipSheetAssets = useMemo(
    () =>
      withCharacterStageSheets(
        (propDesignerGenerator.result?.props ?? [])
          .filter((p) => (p.category === 'character' || p.category === 'object') && !!p.designSheetImageRef)
          .map((p) => ({ id: p.id, name: p.name, imageUrl: p.designSheetImageRef as string })),
        characterSheetGenerator.result?.characters,
      ),
    [propDesignerGenerator.result?.props, characterSheetGenerator.result?.characters],
  );
  const buildClipId = (frame: WebnovelTrailerFrame) => `${frame.partIndex ?? 0}_${frame.rowIndex}`;

  // ── CSV import state ─────────────────────────────────────
  const [csvStep, setCsvStep] = useState<1 | 2>(1);
  const [headers, setHeaders] = useState<string[]>([]);
  const [csvData, setCsvData] = useState<string[][]>([]);
  const [mapping, setMapping] = useState<WebnovelTrailerColumnMapping>(DEFAULT_WEBNOVEL_MAPPING);

  // ── Inpaint modal ────────────────────────────────────────
  const [inpaintModal, setInpaintModal] = useState<{ frameId: string; variant: 'A' | 'B' | 'C' | 'D'; videoUrl: string } | null>(null);

  // ── Clip review modal — all clip images of the current part in one popup ──
  const [isReviewOpen, setIsReviewOpen] = useState(false);

  // ── #598: delete confirmation + asset sidebar ────────────
  const { requestDelete, confirmDeleteDialog } = useConfirmDelete();
  // Adapted scenes per part — the source of each card's hookType chip. The
  // storyboard handler cannot add/delete/merge scenes, so scene N of the
  // storyboard is adapted scene N and sceneIndex maps directly.
  const [adaptedScenesByPart, setAdaptedScenesByPart] = useState<Record<number, AdaptedScene[]>>({});
  // The panel floats over the grid instead of taking a column, and starts closed.

  // ── Video generation state ───────────────────────────────
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>('16:9');
  const [selectedProvider, setSelectedProvider] = useState(getDefaultProviderId());
  // Warn-only hard-scene check (#971). Gate OFF: no states are resolved and nothing renders.
  const hardSceneEnabled = isHardSceneFlagsEnabled();
  const hardSceneStates = useHardSceneStates(filteredFrames, selectedProvider, hardSceneEnabled);
  const [hardSceneFilter, setHardSceneFilter] = useState<HardSceneBucket | null>(null);
  const hardSceneCounts = useMemo(() => {
    const counts: Record<HardSceneBucket, number> = { priority: 0, caution: 0, clear: 0, unassessed: 0 };
    hardSceneStates.forEach((state) => {
      counts[hardSceneBucket(state)] += 1;
    });
    return counts;
  }, [hardSceneStates]);
  const hardSceneCheckedCount = useMemo(
    () => Array.from(hardSceneStates.values()).filter((s) => s.state !== 'none').length,
    [hardSceneStates],
  );
  const gridFrames = useMemo(
    () =>
      hardSceneEnabled && hardSceneFilter
        ? filteredFrames.filter((f) => {
            const state = hardSceneStates.get(f.id);
            return state ? hardSceneBucket(state) === hardSceneFilter : false;
          })
        : filteredFrames,
    [hardSceneEnabled, hardSceneFilter, filteredFrames, hardSceneStates],
  );
  const [translatingFrameIds, setTranslatingFrameIds] = useState<Set<string>>(new Set());
  const [isSaving, setIsSaving] = useState(false);

  const shouldStopRef             = useRef(false);
  const isMountedRef              = useRef(true);
  const activeJobsRef             = useRef<Set<string>>(new Set());
  const pendingCancellationsRef   = useRef<Set<string>>(new Set()); // frame IDs cancelled before jobId was known
  const editDebounceRef           = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());
  // Per-field commit counter for #803 translation — guards against two
  // in-flight translations resolving out of order.
  const translateSeqRef           = useRef<Map<string, number>>(new Map());
  // In-flight prompt commits, keyed by frame id. `generateFrame` awaits the
  // entry before reading the prompt, so a Generate clicked while a commit is
  // still round-tripping uses the translated text rather than the pre-edit
  // value. The state mirror only drives the disabled affordance.
  const pendingTranslationsRef    = useRef<Map<string, Promise<void>>>(new Map());
  const framesRef                 = useRef<WebnovelTrailerFrame[]>([]); // mirrors `frames` for sync reads inside callbacks
  // Voice assignments for dialogue-audio auto-embed (#801) — same source as
  // AudioExportPanel/useAudioExport, loaded independently since that hook is a
  // separate, self-contained instance mounted lower in the tree.
  const voiceAssignmentsRef       = useRef<CharacterVoiceAssignment[]>([]);
  // Project-level dialogue language, same persisted field the ExportStep picker
  // writes. The ref is what resolveDialogueAndVoice reads (it runs outside
  // render, from job callbacks); the state exists so the inline toggle can show
  // the value. They are written together and must never diverge.
  const dialogueLanguageRef       = useRef<DialogueLanguage>('en');
  const [dialogueLanguage, setDialogueLanguage] = useState<DialogueLanguage>('en');
  // Maps jobId → { frameId, variant } so handleClipUpdate can route per-variant jobs
  const variantJobMapRef          = useRef<Map<string, { frameId: string; variant: 'A' | 'B' | 'C' | 'D' }>>(new Map());
  // regenerateFrame clears videoUrl{Variant}/s3FileName{Variant} to null in-memory
  // (and framesRef mirrors that) before the new job even starts, so by the time
  // handleClipUpdate's completion branch runs there is nothing left in the frame
  // to diff the new video against for history purposes. Stash what regeneration
  // is about to replace here, keyed by `${frameId}:${variant}`, so the completion
  // handler can still record it.
  const pendingRegenHistoryRef    = useRef<Map<string, VideoHistoryEntry>>(new Map());
  // Keep framesRef current on every render so handleClipUpdate can read the latest
  // frames synchronously without relying on setState updater side-effects.
  framesRef.current = frames;

  useEffect(() => {
    isMountedRef.current = true;
    return () => { isMountedRef.current = false; };
  }, []);

  useEffect(() => {
    setHasLoaded(false);
    setIsLoadingData(true);
    setFrames([]);
    activeJobsRef.current.clear();
    variantJobMapRef.current.clear();
  }, [currentProjectId]);

  useEffect(() => {
    if (availablePartIndices.length === 0) return;
    if (!availablePartIndices.includes(selectedPartIndex)) {
      setSelectedPartIndex(availablePartIndices[availablePartIndices.length - 1]);
    }
  }, [availablePartIndices, selectedPartIndex]);

  useEffect(() => {
    if (!currentProjectId) return;
    let cancelled = false;

    getStoryAdaptations(currentProjectId)
      .then((parts) => {
        if (cancelled) return;
        const byPart: Record<number, AdaptedScene[]> = {};
        Object.entries(parts).forEach(([partIndex, doc]) => {
          byPart[Number(partIndex)] = doc.adaptedScenes || [];
        });
        setAdaptedScenesByPart(byPart);
      })
      .catch(() => { if (!cancelled) setAdaptedScenesByPart({}); });

    return () => { cancelled = true; };
  }, [currentProjectId]);

  // Persist the picker's value to the same doc AudioExportPanel writes, so the
  // trailer toggle, the export panel and the ZIP export can never disagree.
  // The ref is updated synchronously: resolveDialogueAndVoice runs from job
  // callbacks, and a clip submitted right after the click must use the new value.
  const handleDialogueLanguageChange = useCallback(
    (language: DialogueLanguage) => {
      dialogueLanguageRef.current = language;
      setDialogueLanguage(language);
      if (!currentProjectId) return;
      void saveVoiceConfig(currentProjectId, { dialogueLanguage: language }).catch(
        console.error
      );
    },
    [currentProjectId]
  );

  // Voice assignments for dialogue-audio auto-embed (#801) — same lookup
  // useAudioExport.ts does, loaded independently here since the auto-embed
  // trigger fires from handleClipUpdate rather than from AudioExportPanel.
  useEffect(() => {
    if (!currentProjectId) return;
    let cancelled = false;

    void (async () => {
      try {
        const [savedConfig, chars] = await Promise.all([
          getVoiceConfig(currentProjectId),
          getCharacters(currentProjectId),
        ]);
        if (cancelled) return;

        if (savedConfig?.dialogueLanguage) {
          dialogueLanguageRef.current = savedConfig.dialogueLanguage;
          setDialogueLanguage(savedConfig.dialogueLanguage);
        } else {
          // No saved choice. Defaulting to 'en' here left Korean-authored
          // projects narrating in English with no visible reason, since the
          // only picker lived on another stage. Derive it from the script
          // instead: `dialogue` is the authored column and `dialogueEn` its
          // translation, so Hangul in `dialogue` means the project is Korean.
          // Projects WITH a saved choice are untouched, so nothing regresses.
          let detected: DialogueLanguage = 'en';
          try {
            const { clips } = await loadStoryboardPart(currentProjectId, 0);
            outer: for (const sceneClips of clips) {
              for (const clip of sceneClips ?? []) {
                if (HANGUL_RE.test(clip.dialogue ?? '')) {
                  detected = 'ko';
                  break outer;
                }
              }
            }
          } catch {
            // Non-fatal: fall through to the historical 'en' default.
          }
          if (cancelled) return;
          dialogueLanguageRef.current = detected;
          setDialogueLanguage(detected);
        }

        if (savedConfig?.voiceAssignments?.length) {
          voiceAssignmentsRef.current = savedConfig.voiceAssignments;
        } else if (chars.length > 0) {
          voiceAssignmentsRef.current = buildVoiceMap(
            chars.map((c: CharacterDocument) => ({ id: c.id, name: c.name }))
          );
        }
      } catch {
        // Non-fatal: auto-embed simply skips voice resolution for this project
      }
    })();

    return () => { cancelled = true; };
  }, [currentProjectId]);

  // The single source of a frame's storyboard coordinates for audio embed (#800/#801).
  // NOT `(0, frame.rowIndex)` — that pair is the video job's own addressing scheme.
  // `rowIndex` is the frame's position in this stage's list, while sceneIndex/clipIndex
  // are the real storyboard coords parsed from `frameNumber` on restore, so the two
  // diverge for any restored or multi-scene project. Both the #800 prewarm and the
  // #801 mux must derive dialogue from the SAME pair or their `dialogueHash` values
  // differ, the prewarmed TTS cache never hits, and every clip gets billed twice.
  const audioEmbedCoords = useCallback(
    (frame: WebnovelTrailerFrame): { partIndex: number; sceneIndex: number; clipIndex: number } => ({
      partIndex: frame.partIndex ?? 0,
      sceneIndex: frame.sceneIndex ?? 0,
      clipIndex: frame.clipIndex ?? frame.rowIndex,
    }),
    []
  );

  // Storyboard clips for dialogue lookup, cached per part and keyed by the real
  // `${sceneIndex}_${clipIndex}` rather than by array position (`loadStoryboardPart`
  // returns clips positionally per scene, and neither array position is guaranteed
  // to equal the stored index — the restore path at buildFramesFromStoryboardClips
  // re-keys them for the same reason).
  const clipsByPartRef = useRef<Map<number, Map<string, ClipDocument>>>(new Map());

  useEffect(() => {
    clipsByPartRef.current = new Map();
  }, [currentProjectId]);

  // Loads (once per part) the storyboard clips the auto-embed reads dialogue from.
  // Deliberately NOT `storyboardGenerator.scenes`: that accessor always reflects the
  // context's *active* part, while these frames are scoped to `frame.partIndex`. On a
  // multi-part project the two diverge and the clip gets another part's line muxed
  // onto it.
  const ensurePartClips = useCallback(
    async (partIndex: number): Promise<Map<string, ClipDocument>> => {
      const cached = clipsByPartRef.current.get(partIndex);
      if (cached) return cached;

      const byCoords = new Map<string, ClipDocument>();
      if (!currentProjectId) return byCoords;

      try {
        const { scenes, clips } = await loadStoryboardPart(currentProjectId, partIndex);
        scenes.forEach((scene, i) => {
          (clips[i] ?? []).forEach((clip) => {
            byCoords.set(`${scene.sceneIndex}_${clip.clipIndex}`, clip);
          });
        });
      } catch {
        // Non-fatal: auto-embed skips this clip and the silent video stands.
        return byCoords;
      }

      clipsByPartRef.current.set(partIndex, byCoords);
      return byCoords;
    },
    [currentProjectId]
  );

  // Which ClipDocument field the spoken line came from. `narration` marks an
  // off-screen line, which is what a voice-over staging hint would key off.
  type DialogueSource = 'dialogue' | 'narration' | 'none';

  // Resolves the dialogue text + assigned voice for a real story scene/clip —
  // same join useAudioExport.ts's buildClipList() does, reading the same
  // persisted `dialogueLanguage` the ExportStep picker writes.
  const resolveDialogueAndVoice = useCallback(
    async (
      partIndex: number,
      sceneIndex: number,
      clipIndex: number
    ): Promise<{ dialogue: string; voiceId: string | null; source: DialogueSource }> => {
      const clip = (await ensurePartClips(partIndex)).get(`${sceneIndex}_${clipIndex}`);
      if (!clip) return { dialogue: '', voiceId: null, source: 'none' };

      // ClipDocument keeps the authored Korean in `dialogue` and its translation
      // in `dialogueEn`. Falling back to the other column matters: a Korean-authored
      // project that was never translated has an empty `dialogueEn`, and reading
      // only that column left auto-embed silently doing nothing on every clip.
      const ko = dialogueLanguageRef.current === 'ko';
      const preferred = ko ? clip.dialogue : clip.dialogueEn;
      const alternate = ko ? clip.dialogueEn : clip.dialogue;
      const spokenDialogue = ((preferred ?? '').trim() ? preferred : alternate) ?? '';

      // `narration` is the schema's off-screen channel — the storyboard prompt
      // routes a clip with no in-scene speech there instead of to `dialogue`
      // (app/prompts/storyboard.py, field 7-1). Nothing in the audio path read it
      // until now, so every correctly-filed narration clip came out silent, and
      // the only voiced ones were those the model misfiled into `dialogue`.
      // Same column-fallback rule as above, for the same reason.
      const preferredNarration = ko ? clip.narration : clip.narrationEn;
      const alternateNarration = ko ? clip.narrationEn : clip.narration;
      const narration = ((preferredNarration ?? '').trim() ? preferredNarration : alternateNarration) ?? '';

      // Dialogue wins when both exist: a clip carrying in-scene speech should
      // speak it, not narrate over it.
      const dialogue = spokenDialogue.trim() ? spokenDialogue : narration;
      const source: DialogueSource = spokenDialogue.trim()
        ? 'dialogue'
        : (narration.trim() ? 'narration' : 'none');

      const characterInfo = clip.characterInfo ?? '';
      const firstCharId = characterInfo.split('=')[0]?.trim() ?? '';
      const voiceAssignments = voiceAssignmentsRef.current;
      const speakerAssignment = firstCharId
        ? (voiceAssignments.find(
            (a) => a.characterId === firstCharId || a.characterName === firstCharId
          ) ?? null)
        : null;
      const voiceId =
        speakerAssignment?.voiceId ?? voiceAssignments[0]?.voiceId ?? TTS_VOICES[0]?.id ?? null;

      return { dialogue, voiceId, source };
    },
    [ensurePartClips]
  );

  // Render provenance, the uid half (#867). The positional stamp below it is only
  // correct while the adaptation is not re-run: stage 05 re-ordering or re-splitting
  // a scene moves clips between indices, and every already-rendered job then joins
  // to whatever clip now occupies its old slot — silently, with no way to detect it
  // after the fact. `clipUid` is stable across that, which is the entire reason it
  // exists on ClipDocument.
  //
  // Reuses the same per-part cache the dialogue lookup already warms, so this costs
  // nothing on a submit that resolves a line. Returns nulls rather than throwing:
  // a CSV-imported frame has no storyboard clip behind it, and a missing uid should
  // degrade the join to positional, never block the render.
  const resolveOriginUids = useCallback(
    async (
      partIndex: number,
      sceneIndex: number,
      clipIndex: number
    ): Promise<{ clipUid?: string; sceneUid?: string }> => {
      try {
        const clip = (await ensurePartClips(partIndex)).get(`${sceneIndex}_${clipIndex}`);
        return { clipUid: clip?.clipUid, sceneUid: clip?.sceneUid };
      } catch (err) {
        console.error('Failed to resolve origin uids for render provenance', err);
        return {};
      }
    },
    [ensurePartClips]
  );

  const { submitEmbedJob, pendingUpdates: audioEmbedPendingUpdates, clearPendingUpdates: clearAudioEmbedPendingUpdates } =
    useAudioEmbedOrchestrator(currentProjectId);

  // ── Orchestrator hook ────────────────────────────────────
  const handleClipUpdate = useCallback((update: ClipUpdate) => {
    if (!isMountedRef.current) return;
    if (update.sceneIndex !== 0) return;

    // Check if this job belongs to a specific variant
    const variantEntry = variantJobMapRef.current.get(update.jobId);
    const isTerminal = update.status === 'completed' || update.status === 'failed';

    if (variantEntry) {
      // Per-variant job path
      const { frameId, variant } = variantEntry;

      const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
      const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
      const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;
      const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;
      const historyKey = `videoHistory${variant}` as keyof WebnovelTrailerFrame;

      const currentFrames = framesRef.current;
      const syncTarget = currentFrames.find((f) => f.id === frameId) ?? null;

      // Check activeJobsRef BEFORE deleting (terminal jobs are removed below).
      // A job is "active" only if the user explicitly triggered it this session.
      // Historical completed jobs restored from Firestore on load populate
      // variantJobMapRef but are never added to activeJobsRef — so if the
      // orchestrator snapshot replays them, wasActiveJob=false and we skip.
      const wasActiveJob = activeJobsRef.current.has(update.jobId);

      if (isTerminal) {
        activeJobsRef.current.delete(update.jobId);
        variantJobMapRef.current.delete(update.jobId);
      }

      // Guard: if this variant already has a completed video and the job firing
      // this update was never actively tracked, it's a snapshot replay (e.g. the
      // orchestrator re-delivering the original video job after an inpaint edit).
      // Block both the in-memory update and the Firestore write.
      if (syncTarget) {
        const persistedVideoUrl = syncTarget[videoUrlKey] as string | null;
        const isAlreadyCompleted = (syncTarget[statusKey] === 'completed') && !!persistedVideoUrl;
        if (isAlreadyCompleted && !wasActiveJob) {
          return;
        }
      }

      // A regeneration (not the first-ever generation for this variant) means
      // the video this is about to replace had its own completed, different
      // URL — record it so it isn't lost. The S3 file itself is never deleted
      // (generate_video_filename always produces a unique, timestamped name);
      // only the Firestore pointer used to move on with no way back.
      // regenerateFrame nulls out videoUrl{Variant} in-memory before the job
      // even starts, so `syncTarget` alone can't tell a regeneration from a
      // first-ever generation here — pendingRegenHistoryRef (stashed by
      // regenerateFrame) is checked first.
      const pendingHistoryKey = `${frameId}:${variant}`;
      const pendingEntry = pendingRegenHistoryRef.current.get(pendingHistoryKey) ?? null;
      const previousVideoUrl = pendingEntry?.url ?? (syncTarget?.[videoUrlKey] as string | null) ?? null;
      const isRegeneration =
        update.status === 'completed' && update.videoUrl &&
        previousVideoUrl && previousVideoUrl !== update.videoUrl;
      const historyEntry: VideoHistoryEntry | null = isRegeneration
        ? pendingEntry ?? {
            url: previousVideoUrl!,
            s3FileName: (syncTarget?.[s3FileNameKey] as string | null) ?? null,
            createdAt: Date.now(),
          }
        : null;
      if (update.status === 'completed') {
        pendingRegenHistoryRef.current.delete(pendingHistoryKey);
      }

      setFrames((prev) => {
        const targetIndex = prev.findIndex((f) => f.id === frameId);
        if (targetIndex === -1) return prev;
        const next = [...prev];
        const target = next[targetIndex];

        next[targetIndex] = {
          ...target,
          [jobIdKey]: update.jobId,
          [statusKey]: update.status === 'completed' ? 'completed'
            : update.status === 'failed' ? 'failed'
              : update.status === 'retrying' ? 'retrying'
                : 'generating',
          [videoUrlKey]: update.videoUrl ?? (target[videoUrlKey] as string | null),
          [s3FileNameKey]: update.s3FileName ?? (target[s3FileNameKey] as string | null),
          ...(historyEntry
            ? { [historyKey]: [...((target[historyKey] as VideoHistoryEntry[] | undefined) ?? []), historyEntry] }
            : {}),
        } as WebnovelTrailerFrame;
        return next;
      });

      if (update.status === 'completed' && update.videoUrl && currentProjectId && syncTarget) {
        updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(syncTarget), {
          [`videoRef${variant}`]: update.videoUrl,
          [`s3FileName${variant}`]: update.s3FileName ?? undefined,
          [`jobId${variant}`]: update.jobId,
          [`status${variant}`]: 'completed',
          ...(historyEntry
            ? { [`videoHistory${variant}`]: [...((syncTarget[historyKey] as VideoHistoryEntry[] | undefined) ?? []), historyEntry] }
            : {}),
        } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]).catch(console.error);

        // Auto-embed dialogue audio into the freshly generated clip video (#801).
        // Fire-and-forget: any failure here must never affect the silent video
        // that was just written above.
        //
        // Skipped when #799 re-voicing produced the clip already speaking its
        // line — muxing on top of that would play the dialogue twice. The flag
        // is only true when the provider actually accepted the reference audio;
        // every soft-fail path leaves it false and the mux runs as normal.
        const videoS3FileName = update.s3FileName ?? null;
        if (videoS3FileName && !update.revoiceApplied) {
          const coords = audioEmbedCoords(syncTarget);
          const storedHashKey = `dialogueAudioHash${variant}` as keyof WebnovelTrailerFrame;
          const storedAudioKeyKey = `dialogueAudioS3Key${variant}` as keyof WebnovelTrailerFrame;
          const storedHash = (syncTarget[storedHashKey] as string | null | undefined) ?? null;
          const storedAudioKey = (syncTarget[storedAudioKeyKey] as string | null | undefined) ?? null;

          void (async () => {
            try {
              const { dialogue, voiceId } = await resolveDialogueAndVoice(
                coords.partIndex,
                coords.sceneIndex,
                coords.clipIndex
              );
              if (!dialogue.trim() || !voiceId) return;

              const hash = await computeDialogueAudioHash(dialogue, voiceId);
              await submitEmbedJob({
                sceneIndex: coords.sceneIndex,
                clipIndex: coords.clipIndex,
                variant,
                videoS3FileName,
                dialogue,
                voiceId,
                dialogueHash: hash,
                cachedAudioS3Key: hash === storedHash ? storedAudioKey : null,
              });
            } catch (err) {
              console.error('Failed to submit audio embed job', err);
            }
          })();
        }
      }
      return;
    }

    // Legacy single-video path (backward compat for jobs not in variantJobMapRef).
    // Also where a variant job lands after a part switch, since the part load
    // clears variantJobMapRef. Row indices restart in every part, so the row
    // fallback must also match the job's part or it writes onto the same row
    // of whichever part is open. Unstamped (pre-#867) jobs keep the old match.
    const isRowMatch = (f: WebnovelTrailerFrame) =>
      f.rowIndex === update.clipIndex &&
      (update.originPartIndex === undefined || (f.partIndex ?? 0) === update.originPartIndex);
    const currentFrames = framesRef.current;
    const byJobIdIndex = currentFrames.findIndex((f) => f.jobId === update.jobId);
    const trackedJob = activeJobsRef.current.has(update.jobId);
    const fallbackIndex = trackedJob
      ? currentFrames.findIndex(isRowMatch)
      : -1;
    const terminalFallbackIndex = isTerminal
      ? currentFrames.findIndex(isRowMatch)
      : -1;
    const syncTargetIndex = byJobIdIndex !== -1
      ? byJobIdIndex
      : (fallbackIndex !== -1 ? fallbackIndex : terminalFallbackIndex);
    const syncTarget = syncTargetIndex !== -1 ? currentFrames[syncTargetIndex] : null;

    setFrames((prev) => {
      const prevByJobId = prev.findIndex((f) => f.jobId === update.jobId);
      const prevTracked = activeJobsRef.current.has(update.jobId);
      const prevFallback = prevTracked
        ? prev.findIndex(isRowMatch)
        : -1;
      const prevTerminalFallback = isTerminal
        ? prev.findIndex(isRowMatch)
        : -1;
      const targetIndex = prevByJobId !== -1
        ? prevByJobId
        : (prevFallback !== -1 ? prevFallback : prevTerminalFallback);

      if (targetIndex === -1) return prev;

      if (isTerminal) activeJobsRef.current.delete(update.jobId);

      const next = [...prev];
      const target = next[targetIndex];
      next[targetIndex] = {
        ...target,
        jobId: update.jobId,
        status: update.status === 'completed' ? 'completed'
          : update.status === 'failed' ? 'failed'
            : update.status === 'retrying' ? 'retrying'
              : 'generating',
        videoUrl: update.videoUrl ?? target.videoUrl,
        s3FileName: update.s3FileName ?? target.s3FileName,
        error: update.error,
        providerId: update.providerId,
      } as WebnovelTrailerFrame;
      return next;
    });

    if (update.status === 'completed' && update.videoUrl && currentProjectId && syncTarget) {
      const savedFrame = {
        ...syncTarget,
        videoUrl: update.videoUrl,
        s3FileName: update.s3FileName ?? syncTarget.s3FileName,
        providerId: update.providerId,
      } as WebnovelTrailerFrame;
      updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(savedFrame), {
        videoRef: update.videoUrl,
        s3FileName: update.s3FileName ?? undefined,
        jobId: update.jobId,
        status: 'completed',
        providerId: update.providerId,
      }).catch(console.error);
    }
  }, [currentProjectId, audioEmbedCoords, resolveDialogueAndVoice, submitEmbedJob]);

  const { submitJob, cancelJob, pendingUpdates, clearPendingUpdates } =
    useVideoOrchestrator({
      projectId:    currentProjectId,
      enabled:      !!currentProjectId,
      onClipUpdate: handleClipUpdate,
    });

  // ── Apply pending updates once data is loaded ────────────
  useEffect(() => {
    if (isLoadingData || !hasLoaded || pendingUpdates.length === 0) return;
    pendingUpdates.forEach((update) => {
      handleClipUpdate(update);
    });
    clearPendingUpdates();
  }, [isLoadingData, hasLoaded, pendingUpdates, handleClipUpdate, clearPendingUpdates]);

  // ── Apply auto-embed results (#801) ───────────────────────
  // A completed job with `muxedS3FileName === null` means no-op or soft-fail —
  // the silent video stands, nothing to do here.
  const handleAudioEmbedUpdate = useCallback((update: AudioEmbedUpdate) => {
    if (!isMountedRef.current || !currentProjectId) return;
    if (update.status !== 'completed' || !update.muxedS3FileName) return;

    const variant = update.variant;
    const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;
    const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
    const hashKey = `dialogueAudioHash${variant}` as keyof WebnovelTrailerFrame;
    const audioKeyKey = `dialogueAudioS3Key${variant}` as keyof WebnovelTrailerFrame;
    const silentKey = `silentS3FileName${variant}` as keyof WebnovelTrailerFrame;

    // The player reads `videoUrl${variant}` (and Firestore's `videoRef${variant}`
    // on restore), not `s3FileName${variant}` — repointing only the S3 key would
    // leave preview + the ClipReviewModal playing the silent original forever.
    const muxedVideoUrl = getVideoUrl(update.muxedS3FileName);

    // Match on the silent video the job muxed, not on sceneIndex/clipIndex: those
    // restart in every part, and the initial snapshot replays every finished embed
    // job in the project on each load, so a coords match put another part's muxed
    // video on this part's clip. Requiring the frame to still hold that exact video
    // also drops a stale mux of a video that has since been regenerated, and an
    // already-applied one (the frame then holds the muxed file instead).
    const sourceVideo = update.videoS3FileName;
    if (!sourceVideo) return;
    const matchesSource = (f: WebnovelTrailerFrame) => f[s3FileNameKey] === sourceVideo;

    const currentFrames = framesRef.current;
    const frame = currentFrames.find(matchesSource);
    if (!frame) return;

    const previousSilentVideo = (frame[s3FileNameKey] as string | null) ?? null;
    const existingSilentBackup = (frame[silentKey] as string | null | undefined) ?? null;
    // Never overwrite an already-stored silent backup with a later (already
    // muxed) s3FileName value.
    const silentBackupToWrite = existingSilentBackup ?? previousSilentVideo;

    setFrames((prev) => {
      const idx = prev.findIndex(matchesSource);
      if (idx === -1) return prev;
      const next = [...prev];
      const target = next[idx];
      next[idx] = {
        ...target,
        [s3FileNameKey]: update.muxedS3FileName,
        [videoUrlKey]: muxedVideoUrl,
        [hashKey]: update.dialogueHash ?? target[hashKey],
        [audioKeyKey]: update.resultAudioS3Key ?? target[audioKeyKey],
        ...(existingSilentBackup ? {} : { [silentKey]: silentBackupToWrite }),
      } as WebnovelTrailerFrame;
      return next;
    });

    const firestoreUpdates: Record<string, unknown> = {
      [`s3FileName${variant}`]: update.muxedS3FileName,
      [`videoRef${variant}`]: muxedVideoUrl,
      [`dialogueAudioHash${variant}`]: update.dialogueHash ?? undefined,
      [`dialogueAudioS3Key${variant}`]: update.resultAudioS3Key ?? undefined,
    };
    // Only ever set the silent backup once — omit it entirely if already stored,
    // so a later mux rerun can never overwrite it with the muxed file.
    if (!existingSilentBackup && silentBackupToWrite) {
      firestoreUpdates[`silentS3FileName${variant}`] = silentBackupToWrite;
    }

    updateWebnovelTrailerClipStatus(
      currentProjectId,
      buildClipId(frame),
      firestoreUpdates as Parameters<typeof updateWebnovelTrailerClipStatus>[2]
    ).catch(console.error);
  }, [currentProjectId]);

  useEffect(() => {
    if (isLoadingData || !hasLoaded || audioEmbedPendingUpdates.length === 0) return;
    audioEmbedPendingUpdates.forEach(handleAudioEmbedUpdate);
    clearAudioEmbedPendingUpdates();
  }, [isLoadingData, hasLoaded, audioEmbedPendingUpdates, handleAudioEmbedUpdate, clearAudioEmbedPendingUpdates]);

  // ── Load persisted state on mount ────────────────────────
  useEffect(() => {
    if (isContextLoading || !currentProjectId) return;

    let cancelled = false;
    (async () => {
      try {
        const meta = await getWebnovelTrailerMeta(currentProjectId);

        if (cancelled) return;

        if (meta?.aspectRatio) {
          setAspectRatio(meta.aspectRatio);
        } else if (isValidAspectRatio(pipelineSettings.aspectRatio)) {
          // No aspect ratio chosen yet at this stage — fall back to the quick-start pick.
          setAspectRatio(pipelineSettings.aspectRatio);
        }

        if (meta?.providerId) {
          setSelectedProvider(meta.providerId);
        } else if (
          pipelineSettings.videoProvider &&
          isValidProviderId(pipelineSettings.videoProvider)
        ) {
          // No provider chosen yet at this stage — fall back to the quick-start pick.
          setSelectedProvider(pipelineSettings.videoProvider);
        }
      } catch (err) {
        console.error('WebnovelTrailer: failed to load persisted state', err);
      } finally {
        if (!cancelled) {
          setHasLoaded(true);
        }
      }
    })();

    return () => { cancelled = true; };
  }, [currentProjectId, isContextLoading]);

  useEffect(() => {
    if (isContextLoading || !currentProjectId || !hasLoaded) return;

    let cancelled = false;
    setIsLoadingData(true);

    (async () => {
      try {
        activeJobsRef.current.clear();
        const savedClips = await getWebnovelTrailerClipsByPart(currentProjectId, selectedPartIndex);
        if (cancelled) return;

        let restoredFrames: WebnovelTrailerFrame[] = savedClips.map((clip, idx) => {
          const frameNumber = clip.sceneTitle?.replace('Clip ', '') || String(clip.clipIndex + 1);
          const coords = parseSceneCoords(frameNumber);
          return ({
          id: `frame-${selectedPartIndex}-${clip.clipIndex}-restored`,
          rowIndex: clip.clipIndex,
          partIndex: selectedPartIndex,
          frameNumber,
          veoPrompt: stripBgmFromPrompt(clip.videoPrompt || ''),
          referenceFilename: '',
          clipLength: clip.length?.replace(/[^0-9]/g, '') || '5',
          videoApi: clip.videoApi ?? undefined,
          imageData: null,
          endFrameData: null,
          imageUrl: clip.imageUrlA ?? clip.imageUrl ?? null,
          videoUrl: clip.videoRef ?? null,
          jobId: clip.jobId ?? null,
          s3FileName: clip.s3FileName ?? null,
          status: (clip.status as WebnovelTrailerFrame['status']) || 'idle',
          error: clip.error,
          providerId: clip.providerId,
          shotGroup: clip.shotGroup ?? (idx + 1),
          // Stored 0 is ambiguous: it means both "scene 1" and "flattened by an
          // older save". frameNumber wins when it disagrees.
          sceneIndex: clip.sceneIndex || coords?.sceneIndex || 0,
          clipIndex: coords?.clipIndex ?? clip.clipIndex ?? idx,
          selectedVariant: clip.selectedVariant ?? 'A',
          imageUrlA: clip.imageUrlA ?? clip.imageUrl ?? null,
          imageUrlB: clip.imageUrlB ?? null,
          imageUrlC: clip.imageUrlC ?? null,
          imageUrlD: clip.imageUrlD ?? null,
          videoUrlA: clip.videoRefA ?? null,
          videoUrlB: clip.videoRefB ?? null,
          videoUrlC: clip.videoRefC ?? null,
          videoUrlD: clip.videoRefD ?? null,
          jobIdA: clip.jobIdA ?? null,
          jobIdB: clip.jobIdB ?? null,
          jobIdC: clip.jobIdC ?? null,
          jobIdD: clip.jobIdD ?? null,
          statusA: (clip.statusA as WebnovelTrailerFrame['statusA']) ?? undefined,
          statusB: (clip.statusB as WebnovelTrailerFrame['statusB']) ?? undefined,
          statusC: (clip.statusC as WebnovelTrailerFrame['statusC']) ?? undefined,
          statusD: (clip.statusD as WebnovelTrailerFrame['statusD']) ?? undefined,
          s3FileNameA: clip.s3FileNameA ?? null,
          s3FileNameB: clip.s3FileNameB ?? null,
          s3FileNameC: clip.s3FileNameC ?? null,
          s3FileNameD: clip.s3FileNameD ?? null,
          extraReferenceUrls: clip.extraReferenceUrls ?? undefined,
          videoHistoryA: clip.videoHistoryA ?? undefined,
          videoHistoryB: clip.videoHistoryB ?? undefined,
          videoHistoryC: clip.videoHistoryC ?? undefined,
          videoHistoryD: clip.videoHistoryD ?? undefined,
          dialogueAudioHashA: clip.dialogueAudioHashA ?? null,
          dialogueAudioHashB: clip.dialogueAudioHashB ?? null,
          dialogueAudioHashC: clip.dialogueAudioHashC ?? null,
          dialogueAudioHashD: clip.dialogueAudioHashD ?? null,
          dialogueAudioS3KeyA: clip.dialogueAudioS3KeyA ?? null,
          dialogueAudioS3KeyB: clip.dialogueAudioS3KeyB ?? null,
          dialogueAudioS3KeyC: clip.dialogueAudioS3KeyC ?? null,
          dialogueAudioS3KeyD: clip.dialogueAudioS3KeyD ?? null,
          silentS3FileNameA: clip.silentS3FileNameA ?? null,
          silentS3FileNameB: clip.silentS3FileNameB ?? null,
          silentS3FileNameC: clip.silentS3FileNameC ?? null,
          silentS3FileNameD: clip.silentS3FileNameD ?? null,
          imagePromptA: clip.imagePromptA ?? undefined,
          imagePromptB: clip.imagePromptB ?? undefined,
          imagePromptC: clip.imagePromptC ?? undefined,
          imagePromptD: clip.imagePromptD ?? undefined,
          videoPromptA: clip.videoPromptA ?? undefined,
          videoPromptB: clip.videoPromptB ?? undefined,
          videoPromptC: clip.videoPromptC ?? undefined,
          videoPromptD: clip.videoPromptD ?? undefined,
          videoPromptOriginA: clip.videoPromptOriginA ?? undefined,
          videoPromptOriginB: clip.videoPromptOriginB ?? undefined,
          videoPromptOriginC: clip.videoPromptOriginC ?? undefined,
          videoPromptOriginD: clip.videoPromptOriginD ?? undefined,
          backgroundIdA: clip.backgroundIdA ?? undefined,
          backgroundIdB: clip.backgroundIdB ?? undefined,
          backgroundIdC: clip.backgroundIdC ?? undefined,
          backgroundIdD: clip.backgroundIdD ?? undefined,
          attentionDevice: clip.attentionDevice ?? undefined,
          attentionAction: clip.attentionAction ?? undefined,
          attentionExpression: clip.attentionExpression ?? undefined,
          attentionMood: clip.attentionMood ?? undefined,
          soraPrompt: clip.soraPrompt ?? undefined,
          veoPromptOverride: clip.veoPromptOverride ?? undefined,
          pixaiPrompt: clip.pixaiPrompt ?? undefined,
          });
        });

        // No saved clips for this part — auto-build directly from Storyboard (no CSV needed)
        if (restoredFrames.length === 0) {
          try {
            const { scenes, clips } = await loadStoryboardPart(currentProjectId, selectedPartIndex);
            const clipsByScene = new Map<number, typeof clips[number]>();
            scenes.forEach((scene, i) => clipsByScene.set(scene.sceneIndex, clips[i] ?? []));
            const builtFrames = buildFramesFromStoryboardClips(scenes, clipsByScene, selectedPartIndex);

            if (builtFrames.length > 0) {
              restoredFrames = builtFrames;
              await saveWebnovelTrailerMeta(currentProjectId, aspectRatio, selectedProvider);
              await saveWebnovelTrailerClipsBatch(
                currentProjectId,
                builtFrames.map((frame) => ({
                  clipId: buildClipId(frame),
                  input: {
                    clipIndex:           frame.rowIndex,
                    sceneIndex:          frame.sceneIndex ?? 0,
                    sceneTitle:          `Clip ${frame.frameNumber}`,
                    videoPrompt:         frame.veoPrompt,
                    soraPrompt:          frame.soraPrompt ?? null,
                    veoPromptOverride:   frame.veoPromptOverride ?? null,
                    pixaiPrompt:         frame.pixaiPrompt ?? null,
                    // `Clip.length` is persisted as "5초" — a stored data format read back by
                    // the video stages, not a rendered label.
                    // eslint-disable-next-line mithril/no-raw-hangul
                    length:              `${frame.clipLength || '5'}초`,
                    videoApi:            frame.videoApi ?? null,
                    partIndex:           frame.partIndex ?? 0,
                    shotGroup:           frame.shotGroup,
                    imagePromptA:        frame.imagePromptA,
                    imagePromptB:        frame.imagePromptB,
                    imagePromptC:        frame.imagePromptC,
                    imagePromptD:        frame.imagePromptD,
                    videoPromptA:        frame.videoPromptA,
                    videoPromptB:        frame.videoPromptB,
                    videoPromptC:        frame.videoPromptC,
                    videoPromptD:        frame.videoPromptD,
                    videoPromptOriginA: frame.videoPromptOriginA,
                    videoPromptOriginB: frame.videoPromptOriginB,
                    videoPromptOriginC: frame.videoPromptOriginC,
                    videoPromptOriginD: frame.videoPromptOriginD,
                    backgroundIdA:       frame.backgroundIdA,
                    backgroundIdB:       frame.backgroundIdB,
                    backgroundIdC:       frame.backgroundIdC,
                    backgroundIdD:       frame.backgroundIdD,
                    attentionDevice:     frame.attentionDevice,
                    attentionAction:     frame.attentionAction,
                    attentionExpression: frame.attentionExpression,
                    attentionMood:       frame.attentionMood,
                    imageUrl:            frame.imageUrl,
                  },
                }))
              );
            }
          } catch (err) {
            console.error('WebnovelTrailer: failed to auto-load from storyboard', err);
          }
        }

        // Attach directionAnalysis from storyboard clips (for on-demand Seedance prompt assembly)
        try {
          // Per-part load: the global scenes/scene_N/clips path holds only the last
          // generated part, so reading it gave every part that part's analysis.
          const { scenes, clips } = await loadStoryboardPart(currentProjectId, selectedPartIndex);
          attachDirectionAnalysis(restoredFrames, scenes, clips);
        } catch {
          // Non-critical: direction analysis enrichment failed; frames still load without it
        }

        // Restore variantJobMapRef from persisted jobIdX fields so stale in-flight
        // variant jobs are correctly routed through the variant path (not the legacy
        // path which only updates the base status field).
        variantJobMapRef.current.clear();
        restoredFrames.forEach((frame) => {
          (['A', 'B', 'C', 'D'] as const).forEach((v) => {
            const jobId = frame[`jobId${v}` as keyof WebnovelTrailerFrame] as string | null;
            if (jobId) {
              variantJobMapRef.current.set(jobId, { frameId: frame.id, variant: v });
            }
          });
        });

        const activeJobs = await getActiveProjectJobs(currentProjectId);
        const frameIndexByRowIndex = new Map<number, number>();
        restoredFrames.forEach((f, idx) => frameIndexByRowIndex.set(f.rowIndex, idx));
        activeJobs.forEach((job) => {
          if (job.type && job.type !== 'video') return;
          if (job.scene_index !== 0) return;
          // Rows restart per part: another part's in-flight job must not claim this row.
          if (job.origin_part_index != null && job.origin_part_index !== selectedPartIndex) return;
          const frameIdx = frameIndexByRowIndex.get(job.clip_index) ?? -1;
          if (frameIdx === -1) return;
          const existingFrame = restoredFrames[frameIdx];
          const update = mapJobToClipUpdate(job);

          // Guard against stale/colliding active jobs on refresh.
          // Check both the base status and variant-specific statuses.
          const hasPersistedVideo = !!existingFrame.videoUrl;
          const isCompletedClip = existingFrame.status === 'completed' && hasPersistedVideo;
          const isSameJob = !!existingFrame.jobId && existingFrame.jobId === update.jobId;
          if (isCompletedClip && !isSameJob) {
            return;
          }

          // Also skip if the job matches a variant that's already completed
          const matchedVariantEntry = variantJobMapRef.current.get(update.jobId);
          if (matchedVariantEntry) {
            const variantStatusKey = `status${matchedVariantEntry.variant}` as keyof WebnovelTrailerFrame;
            const variantVideoKey = `videoUrl${matchedVariantEntry.variant}` as keyof WebnovelTrailerFrame;
            const isVariantCompleted =
              existingFrame[variantStatusKey] === 'completed' &&
              !!(existingFrame[variantVideoKey] as string | null);
            if (isVariantCompleted) {
              return;
            }
          }

          activeJobsRef.current.add(update.jobId);
          restoredFrames[frameIdx] = {
            ...restoredFrames[frameIdx],
            jobId: update.jobId,
            status: update.status === 'completed' ? 'completed'
              : update.status === 'failed' ? 'failed'
                : 'generating',
          };
        });

        // Cross-episode continuity (#562): 'recap' inserts the predecessor's
        // final clip verbatim as this trailer's opening clip (part 0, row 0),
        // no regeneration. Only applies once — skip if it already has a video.
        if (selectedPartIndex === 0 && currentProject?.continuity === "recap") {
          const openingIdx = restoredFrames.findIndex((f) => f.rowIndex === 0);
          if (openingIdx !== -1 && !restoredFrames[openingIdx].videoUrl) {
            try {
              const finalClip = await resolvePredecessorFinalClip(currentProject);
              if (finalClip?.videoRef) {
                restoredFrames[openingIdx] = {
                  ...restoredFrames[openingIdx],
                  videoUrl: finalClip.videoRef,
                  videoUrlA: finalClip.videoRef,
                  s3FileName: finalClip.s3FileName,
                  s3FileNameA: finalClip.s3FileName,
                  status: "completed",
                  statusA: "completed",
                  providerId: finalClip.providerId,
                };
                await updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(restoredFrames[openingIdx]), {
                  videoRef: finalClip.videoRef,
                  videoRefA: finalClip.videoRef,
                  s3FileName: finalClip.s3FileName,
                  s3FileNameA: finalClip.s3FileName,
                  status: "completed",
                  statusA: "completed",
                  providerId: finalClip.providerId,
                  error: null,
                });
              }
            } catch (err) {
              console.warn("Failed to insert predecessor final clip for recap opening:", err);
            }
          }
        }

        // Auto-pull matching images from Stage 7 (ImageGenerator) — no manual click needed
        try {
          // Old saves wrote partIndex 0 for every part: re-attribute unambiguous ones first.
          try {
            const repair = await repairImageGenFramePartIndex(currentProjectId, selectedPartIndex);
            if (!cancelled) setUnattributedImageFrameIds(repair.unattributed);
          } catch (repairErr) {
            console.warn('WebnovelTrailer: Stage 7 part repair skipped', repairErr);
          }
          const imageGenFrames = await getImageGenFrames(currentProjectId);
          const merged = mergeStage7Images(restoredFrames, imageGenFrames, selectedPartIndex, { generator: stage7GeneratorRef.current });
          restoredFrames = merged.frames;
          await persistStage7ImageUpdates(currentProjectId, selectedPartIndex, merged.updates);
        } catch (err) {
          console.error('WebnovelTrailer: failed to auto-load Stage 7 images', err);
        }

        if (!cancelled) {
          setFrames(restoredFrames);
          setShowImageUploader(restoredFrames.length === 0);
        }
      } catch (err) {
        console.error('WebnovelTrailer: failed to load selected part clips', err);
      } finally {
        if (!cancelled) {
          setIsLoadingData(false);
        }
      }
    })();

    return () => { cancelled = true; };
  }, [currentProjectId, isContextLoading, hasLoaded, selectedPartIndex, currentProject]);

  // Re-sync Stage 7 images after the initial load: when this stage becomes active again
  // or the tab/window regains focus, re-read Stage 7 frames and refresh only the
  // start-image slots (imageUrlA~D) of clips whose image actually changed.
  useEffect(() => {
    if (!currentProjectId || isContextLoading || !hasLoaded || isLoadingData) return;
    let cancelled = false;
    const syncStage7Images = async () => {
      try {
        const imageGenFrames = await getImageGenFrames(currentProjectId);
        if (cancelled) return;
        const { updates } = mergeStage7Images(framesRef.current, imageGenFrames, selectedPartIndex, { generator: stage7GeneratorRef.current });
        if (updates.length === 0) return;
        setFrames((prev) => mergeStage7Images(prev, imageGenFrames, selectedPartIndex, { generator: stage7GeneratorRef.current }).frames);
        await persistStage7ImageUpdates(currentProjectId, selectedPartIndex, updates);
      } catch (err) {
        console.error('WebnovelTrailer: failed to re-sync Stage 7 images', err);
      }
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') void syncStage7Images();
    };
    const onFocus = () => { void syncStage7Images(); };
    void syncStage7Images();
    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('focus', onFocus);
    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('focus', onFocus);
    };
  }, [currentProjectId, isContextLoading, hasLoaded, isLoadingData, selectedPartIndex, currentStage]);

  const handleAssignUnattributedImages = useCallback(async () => {
    if (!currentProjectId || unattributedImageFrameIds.length === 0) return;
    try {
      await assignImageGenFramesToPart(currentProjectId, unattributedImageFrameIds, selectedPartIndex);
      setUnattributedImageFrameIds([]);
      const imageGenFrames = await getImageGenFrames(currentProjectId);
      const { frames: merged, updates } = mergeStage7Images(framesRef.current, imageGenFrames, selectedPartIndex, { generator: stage7GeneratorRef.current });
      setFrames(merged);
      await persistStage7ImageUpdates(currentProjectId, selectedPartIndex, updates);
    } catch (err) {
      console.error('WebnovelTrailer: failed to assign Stage 7 images to part', err);
      toast({ title: t("trailer_stage7_assign_failed"), variant: 'destructive' });
    }
  }, [currentProjectId, unattributedImageFrameIds, selectedPartIndex, toast, t]);

  // ── CSV Import handlers ──────────────────────────────────

  // Read a File to text
  const readFileText = (file: File): Promise<string> =>
    new Promise((resolve) => {
      const reader = new FileReader();
      reader.onload = (evt) => resolve(evt.target?.result as string);
      reader.readAsText(file);
    });

  // Initial CSV upload — accepts multiple files, concatenates their data rows
  const handleCsvFileUpload = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    if (files.length === 0) return;

    const parsed = await Promise.all(files.map(readFileText).map(async (p) => parseCSV(await p)));

    // Use the first file's header row; concatenate data rows from all files
    const firstParsed = parsed[0];
    if (!firstParsed || firstParsed.length < 2) return;

    const headerRow = firstParsed[0];
    const allData = parsed.flatMap((p) => p.slice(1));

    setHeaders(headerRow);
    setCsvData(allData);
    setMapping(autoDetectMapping(headerRow));
    setCsvStep(2);
    e.target.value = '';
  }, []);

  // Append additional CSV(s) to existing frames using the stored mapping
  const handleAppendCsvUpload = useCallback(async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []);
    if (files.length === 0 || !mapping.veoPrompt) {
      if (!mapping.veoPrompt) {
        toast({ title: t("trailer_toast_import_csv_first"), description: t("trailer_toast_import_csv_first_desc"), variant: 'destructive' });
      }
      return;
    }

    const parsed = await Promise.all(files.map(readFileText).map(async (p) => parseCSV(await p)));

    // Concatenate data rows from all files (skip each file's header row)
    const allData = parsed.flatMap((p) => p.slice(1));
    // Use headers from the stored first CSV (mapping is already set)
    const appendedFrames = applyMapping(headers, allData, mapping);

    if (appendedFrames.length === 0) {
      toast({ title: t("trailer_toast_no_clips"), description: t("trailer_toast_no_clips_append_desc"), variant: 'destructive' });
      e.target.value = '';
      return;
    }

    // Offset row indices so they continue after existing frames
    const offset = frames.length;
    const now = Date.now();
    const offsetFrames = appendedFrames.map((f, i) => ({
      ...f,
      id:       `frame-${offset + i}-${now}`,
      rowIndex: offset + i,
      partIndex: selectedPartIndex,
    }));

    setFrames((prev) => [...prev, ...offsetFrames]);

    // Persist appended clips to Firestore
    if (currentProjectId) {
      try {
        await saveWebnovelTrailerClipsBatch(
          currentProjectId,
          offsetFrames.map((frame) => ({
            clipId: buildClipId(frame),
            input: {
              clipIndex:           frame.rowIndex,
              sceneIndex:          frame.sceneIndex ?? 0,
              sceneTitle:          `Clip ${frame.frameNumber}`,
              videoPrompt:         frame.veoPrompt,
              soraPrompt:          frame.soraPrompt ?? null,
              veoPromptOverride:   frame.veoPromptOverride ?? null,
              pixaiPrompt:         frame.pixaiPrompt ?? null,
              // `Clip.length` is persisted as "5초" — a stored data format, not a label.
              // eslint-disable-next-line mithril/no-raw-hangul
              length:              `${frame.clipLength || '5'}초`,
              videoApi:            frame.videoApi ?? null,
              partIndex:           frame.partIndex ?? 0,
              shotGroup:           frame.shotGroup,
              imagePromptA:        frame.imagePromptA,
              imagePromptB:        frame.imagePromptB,
              imagePromptC:        frame.imagePromptC,
              imagePromptD:        frame.imagePromptD,
              videoPromptA:        frame.videoPromptA,
              videoPromptB:        frame.videoPromptB,
              videoPromptC:        frame.videoPromptC,
              videoPromptD:        frame.videoPromptD,
              videoPromptOriginA: frame.videoPromptOriginA,
              videoPromptOriginB: frame.videoPromptOriginB,
              videoPromptOriginC: frame.videoPromptOriginC,
              videoPromptOriginD: frame.videoPromptOriginD,
              backgroundIdA:       frame.backgroundIdA,
              backgroundIdB:       frame.backgroundIdB,
              backgroundIdC:       frame.backgroundIdC,
              backgroundIdD:       frame.backgroundIdD,
              attentionDevice:     frame.attentionDevice,
              attentionAction:     frame.attentionAction,
              attentionExpression: frame.attentionExpression,
              attentionMood:       frame.attentionMood,
              imageUrl:            null,
            },
          }))
        );
      } catch (err) {
        console.error('WebnovelTrailer: failed to persist appended frames', err);
      }
    }

    toast({
      title: t("trailer_toast_clips_appended"),
      description: `${t("trailer_toast_clips_appended_prefix")}${offsetFrames.length}${t("trailer_toast_clips_appended_mid")}${files.length}${t("trailer_toast_clips_appended_suffix")}`,
    });
    e.target.value = '';
  }, [frames, headers, mapping, currentProjectId, toast, t, selectedPartIndex]);

  const handleConfirmMapping = useCallback(async () => {
    const hasPrompt =
      mapping.veoPrompt ||
      mapping.videoPromptA ||
      mapping.videoPromptB ||
      mapping.videoPromptC ||
      mapping.videoPromptD ||
      mapping.imagePromptA ||
      mapping.imagePromptB ||
      mapping.imagePromptC ||
      mapping.imagePromptD;
    if (!hasPrompt) {
      toast({
        title: t("trailer_toast_missing_column"),
        description: t("trailer_toast_missing_column_desc"),
        variant: 'destructive',
      });
      return;
    }

    const newFrames = applyMapping(headers, csvData, mapping).map((f) => ({
      ...f,
      partIndex: selectedPartIndex,
    }));
    if (newFrames.length === 0) {
      toast({
        title: t("trailer_toast_no_clips"),
        description: t("trailer_toast_no_clips_mapping_desc"),
        variant: 'destructive',
      });
      return;
    }

    setFrames(newFrames);
    setShowImageUploader(true);

    // Persist all frames to Firestore
    if (currentProjectId) {
      try {
        await saveWebnovelTrailerMeta(currentProjectId, aspectRatio, selectedProvider);
        await saveWebnovelTrailerClipsBatch(
          currentProjectId,
          newFrames.map((frame) => ({
            clipId: buildClipId(frame),
            input: {
              clipIndex:           frame.rowIndex,
              sceneIndex:          frame.sceneIndex ?? 0,
              sceneTitle:          `Clip ${frame.frameNumber}`,
              videoPrompt:         frame.veoPrompt,
              soraPrompt:          frame.soraPrompt ?? null,
              veoPromptOverride:   frame.veoPromptOverride ?? null,
              pixaiPrompt:         frame.pixaiPrompt ?? null,
              // `Clip.length` is persisted as "5초" — a stored data format, not a label.
              // eslint-disable-next-line mithril/no-raw-hangul
              length:              `${frame.clipLength || '5'}초`,
              videoApi:            frame.videoApi ?? null,
              partIndex:           frame.partIndex ?? 0,
              shotGroup:           frame.shotGroup,
              imagePromptA:        frame.imagePromptA,
              imagePromptB:        frame.imagePromptB,
              imagePromptC:        frame.imagePromptC,
              imagePromptD:        frame.imagePromptD,
              videoPromptA:        frame.videoPromptA,
              videoPromptB:        frame.videoPromptB,
              videoPromptC:        frame.videoPromptC,
              videoPromptD:        frame.videoPromptD,
              videoPromptOriginA: frame.videoPromptOriginA,
              videoPromptOriginB: frame.videoPromptOriginB,
              videoPromptOriginC: frame.videoPromptOriginC,
              videoPromptOriginD: frame.videoPromptOriginD,
              backgroundIdA:       frame.backgroundIdA,
              backgroundIdB:       frame.backgroundIdB,
              backgroundIdC:       frame.backgroundIdC,
              backgroundIdD:       frame.backgroundIdD,
              attentionDevice:     frame.attentionDevice,
              attentionAction:     frame.attentionAction,
              attentionExpression: frame.attentionExpression,
              attentionMood:       frame.attentionMood,
              imageUrl:            null,
            },
          }))
        );
      } catch (err) {
        console.error('WebnovelTrailer: failed to persist frames', err);
      }
    }
  }, [mapping, headers, csvData, toast, t, currentProjectId, aspectRatio, selectedProvider, selectedPartIndex]);

  // ── Bulk image upload — sequential assignment ────────────
  const handleBulkImagesUploaded = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      if (!e.target.files || e.target.files.length === 0) return;

      const sorted = Array.from(e.target.files).sort((a, b) =>
        a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
      );

      // Read all files to base64
      const dataUrls = await Promise.all(
        sorted.map(
          (file) =>
            new Promise<string>((resolve) => {
              const reader = new FileReader();
              reader.onload = (evt) => resolve(evt.target?.result as string);
              reader.readAsDataURL(file);
            })
        )
      );

      // Assign sequentially: dataUrls[i] → frames[i]
      setFrames((prev) =>
        prev.map((f, i) => ({
          ...f,
          imageData: dataUrls[i] ?? null,
          imageUrl:  dataUrls[i] ? null : f.imageUrl,  // clear old S3 url if replacing
        }))
      );

      e.target.value = '';

      if (!currentProjectId) return;

      // Upload each image to S3 in background and swap base64 for CDN URL
      const uploadable = sorted.slice(0, frames.length);
      await Promise.all(
        uploadable.map(async (_, i) => {
          const frame = frames[i];
          if (!frame) return;
          const data = dataUrls[i];
          if (!data) return;

          const clipId = buildClipId(frame);
          try {
            const rawBase64 = data.split(',')[1];
            const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
            const response = await fetch('/api/mithril/s3/image', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                projectId:      currentProjectId,
                imageType:      'csv-frame',
                csvFrameIndex:  frame.rowIndex,
                base64,
                mimeType:       'image/jpeg',
              }),
            });
            const result: { success: boolean; url?: string } = await response.json();
            if (result.success && result.url) {
              const displayUrl = `${result.url}?t=${Date.now()}`;
              setFrames((prev) =>
                prev.map((f) => (f.id === frame.id ? { ...f, imageData: null, imageUrl: displayUrl } : f))
              );
              await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { imageUrl: displayUrl });
            }
          } catch (err) {
            console.error(`WebnovelTrailer: failed to upload image for clip ${frame.rowIndex}`, err);
          }
        })
      );
    },
    [frames, currentProjectId]
  );

  const handleBulkImagesUploadedByFilename = useCallback(
    async (e: React.ChangeEvent<HTMLInputElement>) => {
      if (!e.target.files || e.target.files.length === 0) return;

      const sorted = Array.from(e.target.files).sort((a, b) =>
        a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' })
      );

      const frameBySequence = new Map<string, WebnovelTrailerFrame>();
      frames.forEach((frame) => {
        const normalized = normalizeSequenceNumber(frame.shotGroup || (frame.rowIndex + 1));
        if (normalized) frameBySequence.set(normalized, frame);
      });

      const matchedUploads = new Map<string, { frame: WebnovelTrailerFrame; variant: VariantKey; file: File }>();
      let invalidNameCount = 0;
      let unmatchedFrameCount = 0;
      let duplicateCount = 0;

      sorted.forEach((file) => {
        const parsed = parseBulkVariantFilename(file.name);
        if (!parsed) {
          invalidNameCount += 1;
          return;
        }

        const frame = frameBySequence.get(parsed.sequenceNumber);
        if (!frame) {
          unmatchedFrameCount += 1;
          return;
        }

        const uploadKey = `${frame.id}_${parsed.variant}`;
        if (matchedUploads.has(uploadKey)) duplicateCount += 1;
        matchedUploads.set(uploadKey, { frame, variant: parsed.variant, file });
      });

      const uploads = Array.from(matchedUploads.values());
      if (uploads.length === 0) {
        e.target.value = '';
        toast({
          title: t("trailer_toast_no_match"),
          description: t("trailer_toast_no_match_desc"),
          variant: 'destructive',
        });
        return;
      }

      const dataUrls = await Promise.all(
        uploads.map(
          ({ file }) =>
            new Promise<string>((resolve) => {
              const reader = new FileReader();
              reader.onload = (evt) => resolve(evt.target?.result as string);
              reader.readAsDataURL(file);
            })
        )
      );

      setFrames((prev) =>
        prev.map((frame) => {
          let nextFrame = frame;

          uploads.forEach((upload, index) => {
            if (upload.frame.id !== frame.id) return;
            const imageUrlKey = `imageUrl${upload.variant}` as 'imageUrlA' | 'imageUrlB' | 'imageUrlC' | 'imageUrlD';
            nextFrame = {
              ...nextFrame,
              [imageUrlKey]: dataUrls[index],
              imageUrl: (nextFrame.selectedVariant ?? 'A') === upload.variant ? dataUrls[index] : nextFrame.imageUrl,
              imageData: null,
            };
          });

          return nextFrame;
        })
      );

      e.target.value = '';

      if (!currentProjectId) {
        toast({
          title: t("trailer_toast_local_assign"),
          description: `${t("trailer_toast_matched_prefix")}${uploads.length}${t("trailer_toast_matched_suffix")}`,
        });
        return;
      }

      await Promise.all(
        uploads.map(async ({ frame, variant }, index) => {
          const data = dataUrls[index];
          const clipId = buildClipId(frame);
          const imageUrlKey = `imageUrl${variant}` as 'imageUrlA' | 'imageUrlB' | 'imageUrlC' | 'imageUrlD';

          try {
            const rawBase64 = data.split(',')[1];
            const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
            const response = await fetch('/api/mithril/s3/image', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                projectId: currentProjectId,
                imageType: 'csv-frame',
                csvFrameIndex: frame.rowIndex,
                csvVariant: variant,
                base64,
                mimeType: 'image/jpeg',
              }),
            });
            const result: { success: boolean; url?: string } = await response.json();
            if (result.success && result.url) {
              const displayUrl = `${result.url}?t=${Date.now()}`;
              setFrames((prev) =>
                prev.map((f) => {
                  if (f.id !== frame.id) return f;
                  return {
                    ...f,
                    [imageUrlKey]: displayUrl,
                    imageUrl: (f.selectedVariant ?? 'A') === variant ? displayUrl : f.imageUrl,
                  };
                })
              );
              await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { [imageUrlKey]: displayUrl });
            }
          } catch (err) {
            console.error(`WebnovelTrailer: failed to upload variant ${variant} image for clip ${frame.rowIndex}`, err);
          }
        })
      );

      const summaryParts = [`${t("trailer_summary_matched_prefix")}${uploads.length}${t("trailer_summary_matched_suffix")}`];
      if (invalidNameCount > 0) summaryParts.push(`${t("trailer_summary_invalid_prefix")}${invalidNameCount}${t("trailer_summary_invalid_suffix")}`);
      if (unmatchedFrameCount > 0) summaryParts.push(`${t("trailer_summary_unmatched_prefix")}${unmatchedFrameCount}${t("trailer_summary_unmatched_suffix")}`);
      if (duplicateCount > 0) summaryParts.push(`${t("trailer_summary_duplicate_prefix")}${duplicateCount}${t("trailer_summary_duplicate_suffix")}`);

      toast({
        title: t("trailer_toast_images_uploaded"),
        description: summaryParts.join(' • '),
      });
    },
    [frames, currentProjectId, toast, t]
  );

  // ── Frame updaters ───────────────────────────────────────
  const debounceSaveClip = useCallback((frame: WebnovelTrailerFrame, updates: Parameters<typeof updateWebnovelTrailerClipStatus>[2]) => {
    if (!currentProjectId) return;
    // Key by clip *and* field set: keying by clip id alone means editing two
    // different fields on the same clip within the debounce window cancels
    // the first field's pending timer and silently drops that save.
    const key = `${frame.id}:${Object.keys(updates).sort().join(',')}`;
    const existing = editDebounceRef.current.get(key);
    if (existing) clearTimeout(existing);
    const timer = setTimeout(() => {
      editDebounceRef.current.delete(key);
      updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), updates).catch(console.error);
    }, 800);
    editDebounceRef.current.set(key, timer);
  }, [currentProjectId]);

  const updatePrompt = useCallback((id: string, field: PromptField, value: string) => {
    setFrames((prev) => {
      // #987: a typed videoPromptX is a director override; record it so the job can say so.
      const isVariantField = field === 'videoPromptA' || field === 'videoPromptB' || field === 'videoPromptC' || field === 'videoPromptD';
      const originField = isVariantField ? `videoPromptOrigin${field.slice(-1)}` : null;
      const updated = prev.map((f) => (f.id === id ? { ...f, [field]: value, ...(originField ? { [originField]: 'manual' } : {}) } : f));
      const frame = updated.find((f) => f.id === id);
      if (frame) {
        const firestoreField =
          field === 'soraPrompt' ? { soraPrompt: value } :
          field === 'veoPromptOverride' ? { veoPromptOverride: value } :
          field === 'pixaiPrompt' ? { pixaiPrompt: value } :
          field === 'veoPrompt' ? { videoPrompt: value } :
          // videoPromptA-D: persist the raw keystrokes here. Translation is
          // deferred to commitVariantPrompt (blur / done-editing) — see #803.
          { [field]: value, ...(originField ? { [originField]: 'manual' } : {}) } as Parameters<typeof updateWebnovelTrailerClipStatus>[2];
        debounceSaveClip(frame, firestoreField);
      }
      return updated;
    });
  }, [debounceSaveClip]);

  // Variant video prompts (#803): translate when the director *finishes*
  // editing, never on a typing pause. A debounce-triggered translation fires
  // mid-sentence, swaps the text under the cursor, and lets two in-flight
  // calls resolve out of order — the older one then clobbers the newer text.
  // This commits once per edit session, and a sequence number per field drops
  // any response that a later commit has already superseded.
  const commitVariantPrompt = useCallback((frame: WebnovelTrailerFrame, field: VariantPromptField, value: string) => {
    if (!currentProjectId) return;
    const projectId = currentProjectId;

    // Drop the pending raw save for this field — this commit supersedes it,
    // and letting it land after the translated write would restore the Korean.
    const debounceKey = `${frame.id}:${field}`;
    const pending = editDebounceRef.current.get(debounceKey);
    if (pending) {
      clearTimeout(pending);
      editDebounceRef.current.delete(debounceKey);
    }

    const seq = (translateSeqRef.current.get(debounceKey) ?? 0) + 1;
    translateSeqRef.current.set(debounceKey, seq);

    setTranslatingFrameIds((prev) => new Set(prev).add(frame.id));

    const commit = (async () => {
      const result = await translatePromptOnSave(value, 'video', projectId);
      // A newer commit for this field started while we were awaiting — its
      // result is authoritative, so discard this one entirely.
      if (translateSeqRef.current.get(debounceKey) !== seq) return;

      setFrames((prev) =>
        prev.map((f) => {
          if (f.id !== frame.id) return f;
          const nextSourceKo = { ...(f.promptSourceKo || {}) };
          if (result.sourceKo) nextSourceKo[field] = result.sourceKo;
          else delete nextSourceKo[field];
          return { ...f, [field]: result.finalValue, promptSourceKo: nextSourceKo };
        })
      );

      const clipId = buildClipId(frame);
      updateWebnovelTrailerClipStatus(projectId, clipId, { [field]: result.finalValue } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]).catch(console.error);
      // `null` clears any stale source from a previous translated edit.
      updateWebnovelTrailerClipPromptSourceKo(projectId, clipId, field, result.sourceKo).catch(console.error);
    })();

    // Resolved or rejected, the clip must not stay blocked. A rejection is
    // already surfaced by the hook's toast.
    const settled = commit.catch(() => {}).finally(() => {
      if (pendingTranslationsRef.current.get(frame.id) === settled) {
        pendingTranslationsRef.current.delete(frame.id);
      }
      setTranslatingFrameIds((prev) => {
        const next = new Set(prev);
        next.delete(frame.id);
        return next;
      });
    });
    pendingTranslationsRef.current.set(frame.id, settled);
  }, [currentProjectId, translatePromptOnSave]);

  // "Keep Korean" (#803): writes the Korean source back as the canonical
  // field value and clears the stored source, bypassing translation. This is
  // the simplified version of the issue's suggested behavior — it does not
  // persist a separate translation-exempt flag, so a later edit of the same
  // field is translated again.
  const keepKoreanPrompt = useCallback((id: string, field: VariantPromptField) => {
    if (!currentProjectId) return;
    const projectId = currentProjectId;
    setFrames((prev) => {
      const frame = prev.find((f) => f.id === id);
      const koreanValue = frame?.promptSourceKo?.[field];
      if (!frame || koreanValue == null) return prev;
      const nextSourceKo = { ...(frame.promptSourceKo || {}) };
      delete nextSourceKo[field];
      const clipId = buildClipId(frame);
      updateWebnovelTrailerClipStatus(projectId, clipId, { [field]: koreanValue } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]).catch(console.error);
      updateWebnovelTrailerClipPromptSourceKo(projectId, clipId, field, null).catch(console.error);
      return prev.map((f) => (f.id === id ? { ...f, [field]: koreanValue, promptSourceKo: nextSourceKo } : f));
    });
  }, [currentProjectId]);

  const handleInpaintComplete = useCallback(async (editedVideoUrl: string, editedS3FileName?: string | null) => {
    if (!inpaintModal) return;
    const { frameId, variant } = inpaintModal;
    const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
    const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;
    const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
    const nextS3FileName = editedS3FileName ?? null;

    const frame = framesRef.current.find((f) => f.id === frameId);

    setFrames((prev) => prev.map((f) => f.id === frameId ? {
      ...f,
      videoUrl: editedVideoUrl,
      s3FileName: nextS3FileName,
      status: 'completed',
      selectedVariant: variant,
      [videoUrlKey]: editedVideoUrl,
      [s3FileNameKey]: nextS3FileName,
      [statusKey]: 'completed',
    } as WebnovelTrailerFrame : f));

    if (frame && currentProjectId) {
      await updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), {
        videoRef: editedVideoUrl,
        s3FileName: nextS3FileName,
        status: 'completed',
        selectedVariant: variant,
        [`videoRef${variant}`]: editedVideoUrl,
        [`s3FileName${variant}`]: nextS3FileName,
        [`status${variant}`]: 'completed',
      } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]);
    }
    setInpaintModal(null);
    toast({
      title: t("trailer_toast_edit_applied"),
      description: t("trailer_toast_edit_applied_desc"),
    });
  }, [currentProjectId, inpaintModal, toast, t]);

  const selectVariant = useCallback((id: string, variant: 'A' | 'B' | 'C' | 'D') => {
    setFrames((prev) => prev.map((f) => {
      if (f.id !== id) return f;
      const url = { A: f.imageUrlA, B: f.imageUrlB, C: f.imageUrlC, D: f.imageUrlD }[variant] ?? f.imageUrl;
      return { ...f, selectedVariant: variant, imageUrl: url };
    }));
    const frame = framesRef.current.find((f) => f.id === id);
    if (frame && currentProjectId) {
      updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), { selectedVariant: variant }).catch(console.error);
    }
  }, [currentProjectId]);

  const updateStartImage = useCallback(async (id: string, data: string | null) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const clipId = buildClipId(frame);

    if (data === null) {
      setFrames((prev) =>
        prev.map((f) => (f.id === id ? { ...f, imageData: null, imageUrl: null } : f))
      );
      if (currentProjectId) {
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { imageUrl: null }).catch(console.error);
      }
      return;
    }

    setFrames((prev) =>
      prev.map((f) => (f.id === id ? { ...f, imageData: data, imageUrl: null } : f))
    );

    if (!currentProjectId) return;

    try {
      const rawBase64 = data.split(',')[1];
      const base64 = await compressBase64Image(rawBase64, 1500, 0.8);

      const response = await fetch('/api/mithril/s3/image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId:     currentProjectId,
          imageType:     'csv-frame',
          csvFrameIndex: frame.rowIndex,
          base64,
          mimeType:      'image/jpeg',
        }),
      });
      const result: { success: boolean; url?: string } = await response.json();

      if (result.success && result.url) {
        const displayUrl = `${result.url}?t=${Date.now()}`;
        setFrames((prev) =>
          prev.map((f) =>
            f.id === id ? { ...f, imageData: null, imageUrl: displayUrl } : f
          )
        );
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { imageUrl: displayUrl });
      }
    } catch (err) {
      console.error('WebnovelTrailer: failed to upload start image', err);
      toast({
        title: t("trailer_toast_upload_failed"),
        description: t("trailer_toast_upload_failed_start_desc"),
        variant: 'destructive',
      });
    }
  }, [frames, currentProjectId, toast, t]);

  const updateVariantImage = useCallback(async (id: string, variant: 'A' | 'B' | 'C' | 'D', data: string | null) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const clipId = buildClipId(frame);
    const imageUrlKey = `imageUrl${variant}` as 'imageUrlA' | 'imageUrlB' | 'imageUrlC' | 'imageUrlD';

    if (data === null) {
      setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, [imageUrlKey]: null } : f)));
      if (currentProjectId) {
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { [imageUrlKey]: null }).catch(console.error);
      }
      return;
    }

    if (!currentProjectId) return;

    try {
      const rawBase64 = data.split(',')[1];
      const base64 = await compressBase64Image(rawBase64, 1500, 0.8);

      const response = await fetch('/api/mithril/s3/image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId:     currentProjectId,
          imageType:     'csv-frame',
          csvFrameIndex: frame.rowIndex,
          csvVariant:    variant,
          base64,
          mimeType:      'image/jpeg',
        }),
      });
      const result: { success: boolean; url?: string } = await response.json();

      if (result.success && result.url) {
        const displayUrl = `${result.url}?t=${Date.now()}`;
        setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, [imageUrlKey]: displayUrl } : f)));
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, { [imageUrlKey]: displayUrl });
      }
    } catch (err) {
      console.error(`WebnovelTrailer: failed to upload variant ${variant} image`, err);
      toast({
        title: t("trailer_toast_upload_failed"),
        description: `${t("trailer_toast_upload_failed_variant_prefix")}${variant}${t("trailer_toast_upload_failed_variant_suffix")}`,
        variant: 'destructive',
      });
    }
  }, [frames, currentProjectId, toast, t]);

  // Reference images the director adds to a clip. They are stored under a frame index of their own so they never
  // overwrite a variant image, and persisted on the clip so they survive a reload.
  const MAX_EXTRA_REFERENCES = 4;
  const addReferenceImage = useCallback(async (id: string, data: string) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame || !currentProjectId) return;
    const current = frame.extraReferenceUrls ?? [];
    if (current.length >= MAX_EXTRA_REFERENCES) return;
    try {
      const base64 = await compressBase64Image(data.split(',')[1], 1500, 0.8);
      const response = await fetch('/api/mithril/s3/image', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          projectId: currentProjectId,
          imageType: 'csv-frame',
          csvFrameIndex: 1_000_000 + frame.rowIndex * 10 + current.length,
          base64,
          mimeType: 'image/jpeg',
        }),
      });
      const result: { success: boolean; url?: string } = await response.json();
      if (!result.success || !result.url) throw new Error('upload failed');
      const next = [...current, `${result.url}?t=${Date.now()}`];
      setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, extraReferenceUrls: next } : f)));
      await updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), { extraReferenceUrls: next });
    } catch (err) {
      console.error('WebnovelTrailer: failed to upload reference image', err);
      toast({ title: t("trailer_toast_upload_failed"), variant: 'destructive' });
    }
  }, [frames, currentProjectId, toast, t]);

  const removeReferenceImage = useCallback(async (id: string, url: string) => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;
    const next = (frame.extraReferenceUrls ?? []).filter((u) => u !== url);
    setFrames((prev) => prev.map((f) => (f.id === id ? { ...f, extraReferenceUrls: next } : f)));
    if (currentProjectId) {
      await updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), { extraReferenceUrls: next }).catch(console.error);
    }
  }, [frames, currentProjectId]);

  const updateDuration = useCallback((id: string, duration: string) => {
    setFrames((prev) => {
      const updated = prev.map((f) => (f.id === id ? { ...f, clipLength: duration } : f));
      const frame = updated.find((f) => f.id === id);
      // Stored `Clip.length` format, not a label.
      // eslint-disable-next-line mithril/no-raw-hangul
      if (frame) debounceSaveClip(frame, { length: `${duration}초` });
      return updated;
    });
  }, [debounceSaveClip]);

  const updateVideoApi = useCallback((id: string, videoApi: string) => {
    setFrames((prev) => {
      const updated = prev.map((f) => (f.id === id ? { ...f, videoApi: videoApi || undefined } : f));
      const frame = updated.find((f) => f.id === id);
      if (frame) debounceSaveClip(frame, { videoApi: videoApi || null });
      return updated;
    });
  }, [debounceSaveClip]);

  // ── Video generation ─────────────────────────────────────
  const generateFrame = useCallback(
    async (frameId: string, variant: 'A' | 'B' | 'C' | 'D') => {
      if (!currentProjectId) return;

      // A prompt commit for this clip may still be in flight (clicking Generate
      // blurs the textarea, which starts one). Awaiting it here is what keeps a
      // director's last edit from being dropped in favour of the pre-edit text,
      // and covers the programmatic callers — generateAllVariants, bulk — too.
      const pendingTranslation = pendingTranslationsRef.current.get(frameId);
      if (pendingTranslation) await pendingTranslation;

      // Re-read after the await: `frames` is the pre-commit snapshot from this
      // callback's closure, while framesRef tracks every render.
      const frame = framesRef.current.find((f) => f.id === frameId);
      if (!frame) return;

      const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
      const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;

      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId ? { ...f, [statusKey]: 'generating', [jobIdKey]: null } : f
        )
      );

      try {
        const effectiveProvider = frame.videoApi || selectedProvider;
        const constraints = getProviderConstraints(effectiveProvider);
        const validDurations = constraints?.durations || FALLBACK_CLIP_DURATIONS;
        const parsed = parseInt(frame.clipLength || '5', 10);
        const duration = snapToSupportedDuration(parsed, validDurations);

        // Use the specific variant's image URL, falling back to A's shared
        // reference image — B/C/D are directing-attention style picks (Action/
        // Expression/Mood) on the SAME image and scene, not independent uploads.
        const variantImageUrl = frame[`imageUrl${variant}` as keyof WebnovelTrailerFrame] as string | null;
        let resolvedStartImageUrl: string | undefined = variantImageUrl || frame.imageUrlA || undefined;

        // Fallback to imageData (legacy path) if this is variant A and no specific URL
        if (!resolvedStartImageUrl && variant === 'A' && frame.imageData) {
          const rawBase64 = frame.imageData.split(',')[1];
          const base64 = await compressBase64Image(rawBase64, 1500, 0.8);
          const res = await fetch('/api/mithril/s3/image', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              projectId:     currentProjectId,
              imageType:     'csv-frame',
              csvFrameIndex: frame.rowIndex,
              csvVariant:    variant,
              base64,
              mimeType:      'image/jpeg',
            }),
          });
          const result: { success: boolean; url?: string } = await res.json();
          if (result.success && result.url) {
            resolvedStartImageUrl = result.url;
            setFrames((prev) => prev.map((f) => (f.id === frameId ? { ...f, imageData: null, imageUrlA: result.url! } : f)));
          } else {
            throw new Error(t("trailer_error_upload_start_image"));
          }
        }

        if (!resolvedStartImageUrl) {
          throw new Error(`${t("trailer_error_no_image_prefix")}${variant}${t("trailer_error_no_image_suffix")}`);
        }

        const { text: basePrompt, source: basePromptSource } = getEffectivePromptSource(frame, effectiveProvider, variant);
        // DirectionAnalysis is mandatory: a storyboard-origin frame has no prompt
        // until DA runs (storyboard no longer authors videoPrompt). CSV-imported
        // frames with their own prompt still pass through the fallback.
        if (!basePrompt.trim()) {
          throw new Error(`${t("trailer_error_no_prompt_prefix")}${variant}${t("trailer_error_no_prompt_suffix")}`);
        }
        const movementTokens = selectedStyleId
          ? resolveStyle(selectedStyleId, { projectFormat: aspectRatio === '9:16' ? 'portrait' : 'landscape' }).movementTokens
          : [];
        // The style chosen when the project was created applies to video too, unless another one is picked here.
        const styledBasePrompt = selectedVisualStyleId
          ? `${resolveStylePrompt(selectedVisualStyleId)}. ${basePrompt}`
          : withProjectStyleLine(basePrompt, getProjectStylePrompt(currentProject));
        const prompt = movementTokens.length > 0
          ? `${movementTokens.join("; ")}. ${styledBasePrompt}`
          : styledBasePrompt;
        // #987: say where the text came from, including the style lines added on top of it.
        const promptSource: VideoPromptSource = {
          ...basePromptSource,
          ...(selectedVisualStyleId ? { visualStyleId: selectedVisualStyleId } : {}),
          projectStyle: !selectedVisualStyleId && styledBasePrompt !== basePrompt,
          ...(movementTokens.length > 0 && selectedStyleId ? { movementStyleId: selectedStyleId } : {}),
        };
        // #971: stamp the hash the hard-scene badge is looked up by (the text before the style lines
        // are added), so a render joins to its assessment. Sent whether or not the badge flag is on:
        // the validation set is rendered with badges hidden. A hashing failure only loses the join.
        const hardSceneTextHash = await textHash(basePrompt).catch(() => undefined);

        // #799: resolve the line BEFORE submitting, so the worker can hand it to
        // Seedance as a reference_audio input. Sent unconditionally — the backend
        // gate (seedance_revoice_enabled) decides whether to act on it, so the
        // flag can be flipped without resubmitting clips. Never blocks the video:
        // a failure here just means the clip is generated silent and the #801 mux
        // handles the dialogue as it does today.
        const revoiceCoords = audioEmbedCoords(frame);
        let revoice: { dialogue: string; voiceId: string; dialogueHash: string } | null = null;
        try {
          const { dialogue, voiceId } = await resolveDialogueAndVoice(
            revoiceCoords.partIndex,
            revoiceCoords.sceneIndex,
            revoiceCoords.clipIndex
          );
          if (dialogue.trim() && voiceId) {
            revoice = {
              dialogue,
              voiceId,
              dialogueHash: await computeDialogueAudioHash(dialogue, voiceId),
            };
          }
        } catch (err) {
          console.error('Failed to resolve dialogue for re-voice', err);
        }

        const originUids = await resolveOriginUids(
          revoiceCoords.partIndex,
          revoiceCoords.sceneIndex,
          revoiceCoords.clipIndex
        );

        // Seedance takes several reference images: besides the clip's image, send the character and item
        // sheets this clip's prompts name, so the video keeps the designed look (other models take one image).
        const sheetAssets = withCharacterStageSheets(
          (propDesignerGenerator.result?.props ?? [])
            .filter((p) => (p.category === 'character' || p.category === 'object') && !!p.designSheetImageRef)
            .map((p) => ({ id: p.id, name: p.name, imageUrl: p.designSheetImageRef as string })),
          characterSheetGenerator.result?.characters,
        );
        // The clip's own character list decides first (#964); the prompt text is the fallback for frames with
        // no adaptation clip. Joined by clipUid when the storyboard clip has one (the storyboard copies it from
        // the adaptation, so a miss means the adaptation was regenerated and the clip at that position may be a
        // different one: fall back to the prompt text). Positional only for storyboards without a uid.
        const adaptedClips = adaptedScenesByPart[revoiceCoords.partIndex]?.[revoiceCoords.sceneIndex]?.clips ?? [];
        const adaptedClip = originUids.clipUid
          ? adaptedClips.find((c) => c.clipUid === originUids.clipUid)
          : adaptedClips[revoiceCoords.clipIndex];
        const selectedSheets = selectReferenceSheets(clipTokenText(frame, prompt), sheetAssets, adaptedClip);
        const referenceList =
          effectiveProvider === 'seedance'
            ? buildReferenceList(resolvedStartImageUrl, selectedSheets, frame.extraReferenceUrls ?? [], prompt)
            : undefined;

        const response = await submitJob({
          projectId:   currentProjectId,
          sceneIndex:  0,
          clipIndex:   frame.rowIndex,
          providerId:  effectiveProvider as 'sora' | 'veo3' | 'seedance' | 'grok_i2v' | 'grok_imagine_i2v' | 'wan_i2v' | 'wan22_i2v',
          prompt,
          imageUrl:    resolvedStartImageUrl,
          ...(referenceList && referenceList.urls.length > 1
            ? { referenceImageUrls: referenceList.urls, referenceIds: referenceList.ids }
            : {}),
          // #978: the format this clip's Direction Analysis was made with; ID only changes how the
          // `{ID}` placeholders resolve at submit.
          characterRefFormat: frame.directionAnalysis?.characterRefFormat,
          promptSource,
          duration,
          aspectRatio,
          apiKey:      videoApiKey || undefined,
          isTrailerMode: true,
          // Render provenance (#867): stamp the storyboard clip this video comes
          // from. `sceneIndex: 0, clipIndex: frame.rowIndex` above is this stage's
          // own addressing and does NOT locate the clip — same distinction
          // audioEmbedCoords exists for, so it is reused here rather than
          // re-derived. Without this pair a finished render cannot be joined to
          // its directionAnalysis, which is what an output-vs-intent evaluator
          // compares.
          //
          // The uids are the durable half and the indices the fallback: a stage-05
          // re-run reshuffles indices but never rewrites a clipUid, so a job stamped
          // with both still joins correctly afterwards. Consumers prefer the uid and
          // fall back to the indices (`build_shotspec_eval_set.py:_find_adapted`).
          originPartIndex:  revoiceCoords.partIndex,
          originSceneIndex: revoiceCoords.sceneIndex,
          originClipIndex:  revoiceCoords.clipIndex,
          originClipUid:    originUids.clipUid,
          originSceneUid:   originUids.sceneUid,
          originVariant:    variant.toLowerCase() as 'a' | 'b' | 'c' | 'd',
          hardSceneTextHash,
          revoiceDialogue:    revoice?.dialogue,
          revoiceVoiceId:      revoice?.voiceId,
          revoiceDialogueHash: revoice?.dialogueHash,
        });

        // If the user cancelled while submitJob was in-flight, cancel immediately and bail out
        const cancelKey = `${frameId}_${variant}`;
        if (pendingCancellationsRef.current.has(cancelKey)) {
          pendingCancellationsRef.current.delete(cancelKey);
          cancelJob({ jobId: response.jobId }).catch(console.error);
          return;
        }

        activeJobsRef.current.add(response.jobId);
        variantJobMapRef.current.set(response.jobId, { frameId, variant });

        // #800: fire TTS synth now, in parallel with video generation, instead
        // of waiting for the video to land first — dialogue/voiceId are already
        // known. The mux job (fired later, on video completion) picks the
        // synthesized audio up from the content-addressed cache, so only the
        // fast ffmpeg mux is left on the critical path once the video arrives.
        {
          // Same coords the #801 mux job will use — see audioEmbedCoords.
          const prewarmCoords = audioEmbedCoords(frame);
          void (async () => {
            try {
              const { dialogue: prewarmDialogue, voiceId: prewarmVoiceId } =
                await resolveDialogueAndVoice(
                  prewarmCoords.partIndex,
                  prewarmCoords.sceneIndex,
                  prewarmCoords.clipIndex
                );
              if (!prewarmDialogue.trim() || !prewarmVoiceId) return;

              const hash = await computeDialogueAudioHash(prewarmDialogue, prewarmVoiceId);
              await submitEmbedJob({
                sceneIndex: prewarmCoords.sceneIndex,
                clipIndex: prewarmCoords.clipIndex,
                variant,
                dialogue: prewarmDialogue,
                voiceId: prewarmVoiceId,
                dialogueHash: hash,
                cachedAudioS3Key: null,
                prewarmOnly: true,
              });
            } catch (err) {
              console.error('Failed to submit TTS prewarm job', err);
            }
          })();
        }

        setFrames((prev) =>
          prev.map((f) => (f.id === frameId ? { ...f, [jobIdKey]: response.jobId } : f))
        );

        const clipId = buildClipId(frame);
        await updateWebnovelTrailerClipStatus(currentProjectId, clipId, {
          [`jobId${variant}`]: response.jobId,
          [`status${variant}`]: 'generating',
        } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]);
      } catch (err) {
        if (!isMountedRef.current) return;
        const errorMessage = err instanceof Error ? err.message : t("trailer_error_unknown");
        setFrames((prev) =>
          prev.map((f) => (f.id === frameId ? { ...f, [statusKey]: 'failed' } : f))
        );
        if (!shouldStopRef.current) {
          toast({
            title: t("sora_toast_error"),
            description: errorMessage,
            variant: 'destructive',
          });
        }
      }
    },
    [frames, currentProjectId, selectedProvider, aspectRatio, videoApiKey, submitJob, cancelJob, toast, t, selectedStyleId, selectedVisualStyleId, currentProject, audioEmbedCoords, resolveDialogueAndVoice, resolveOriginUids, submitEmbedJob, adaptedScenesByPart]
  );

  const regenerateFrame = useCallback(
    async (frameId: string, variant: 'A' | 'B' | 'C' | 'D') => {
      const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
      const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
      const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;
      const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;

      // Stash the video this regeneration is about to clear so the completion
      // handler can still record it in history once the new one lands.
      const existing = framesRef.current.find((f) => f.id === frameId);
      const existingUrl = (existing?.[videoUrlKey] as string | null) ?? null;
      if (existingUrl) {
        pendingRegenHistoryRef.current.set(`${frameId}:${variant}`, {
          url: existingUrl,
          s3FileName: (existing?.[s3FileNameKey] as string | null) ?? null,
          createdAt: Date.now(),
        });
      }

      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId
            ? { ...f, [statusKey]: 'idle', [videoUrlKey]: null, [jobIdKey]: null, [s3FileNameKey]: null }
            : f
        )
      );
      await generateFrame(frameId, variant);
    },
    [generateFrame]
  );

  // Swaps the current video for a chosen history entry — the current video is
  // pushed into history in the entry's place, so this is a true swap, never a
  // delete. Mirrors the completion handler's Firestore write shape.
  const restoreVideoVersion = useCallback(
    (frameId: string, variant: 'A' | 'B' | 'C' | 'D', entry: VideoHistoryEntry) => {
      if (!currentProjectId) return;
      const frame = framesRef.current.find((f) => f.id === frameId);
      if (!frame) return;

      const videoUrlKey = `videoUrl${variant}` as keyof WebnovelTrailerFrame;
      const s3FileNameKey = `s3FileName${variant}` as keyof WebnovelTrailerFrame;
      const historyKey = `videoHistory${variant}` as keyof WebnovelTrailerFrame;

      const currentUrl = (frame[videoUrlKey] as string | null) ?? null;
      const currentS3FileName = (frame[s3FileNameKey] as string | null) ?? null;
      const existingHistory = (frame[historyKey] as VideoHistoryEntry[] | undefined) ?? [];
      const historyWithoutEntry = existingHistory.filter((h) => h.createdAt !== entry.createdAt);
      const newHistory = currentUrl
        ? [...historyWithoutEntry, { url: currentUrl, s3FileName: currentS3FileName, createdAt: Date.now() }]
        : historyWithoutEntry;

      setFrames((prev) =>
        prev.map((f) =>
          f.id === frameId
            ? ({
                ...f,
                [videoUrlKey]: entry.url,
                [s3FileNameKey]: entry.s3FileName,
                [historyKey]: newHistory,
              } as WebnovelTrailerFrame)
            : f
        )
      );

      updateWebnovelTrailerClipStatus(currentProjectId, buildClipId(frame), {
        [`videoRef${variant}`]: entry.url,
        [`s3FileName${variant}`]: entry.s3FileName ?? undefined,
        [`videoHistory${variant}`]: newHistory,
      } as Parameters<typeof updateWebnovelTrailerClipStatus>[2]).catch(console.error);
    },
    [currentProjectId]
  );

  const handleCancelClip = useCallback(async (id: string, variant: 'A' | 'B' | 'C' | 'D') => {
    const frame = frames.find((f) => f.id === id);
    const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;
    const statusKey = `status${variant}` as keyof WebnovelTrailerFrame;
    const existingJobId = frame?.[jobIdKey] as string | null | undefined;

    setFrames((prev) =>
      prev.map((f) => (f.id === id ? { ...f, [statusKey]: 'idle', [jobIdKey]: null } : f))
    );

    if (existingJobId) {
      cancelJob({ jobId: existingJobId }).catch(console.error);
      activeJobsRef.current.delete(existingJobId);
      variantJobMapRef.current.delete(existingJobId);
    } else {
      pendingCancellationsRef.current.add(`${id}_${variant}`);
    }
  }, [frames, cancelJob]);

  // Fully clears a directing-style variant (B/C/D) — image, video, status, and
  // job — so it goes back to "not added" instead of just losing its thumbnail.
  // A is the shared reference image and isn't removable this way.
  const removeVariant = useCallback(async (id: string, variant: 'B' | 'C' | 'D') => {
    const frame = frames.find((f) => f.id === id);
    if (!frame) return;

    const jobIdKey = `jobId${variant}` as keyof WebnovelTrailerFrame;
    const existingJobId = frame[jobIdKey] as string | null | undefined;
    if (existingJobId) {
      cancelJob({ jobId: existingJobId }).catch(console.error);
      activeJobsRef.current.delete(existingJobId);
      variantJobMapRef.current.delete(existingJobId);
    }

    const wasSelected = (frame.selectedVariant ?? 'A') === variant;

    setFrames((prev) =>
      prev.map((f) => (f.id === id ? {
        ...f,
        [`imageUrl${variant}`]: null,
        [`videoUrl${variant}`]: null,
        [`status${variant}`]: 'idle',
        [`jobId${variant}`]: null,
        [`s3FileName${variant}`]: null,
        ...(wasSelected ? { selectedVariant: 'A' as const } : {}),
      } : f))
    );

    if (currentProjectId) {
      const updates: Record<string, unknown> = {
        [`imageUrl${variant}`]: null,
        [`videoRef${variant}`]: null,
        [`status${variant}`]: 'idle',
        [`jobId${variant}`]: null,
        [`s3FileName${variant}`]: null,
      };
      if (wasSelected) updates.selectedVariant = 'A';
      await updateWebnovelTrailerClipStatus(
        currentProjectId,
        buildClipId(frame),
        updates as Parameters<typeof updateWebnovelTrailerClipStatus>[2]
      ).catch(console.error);
    }
  }, [frames, currentProjectId, cancelJob]);

  const generateAllVariants = useCallback(async (frameId: string) => {
    for (const variant of ['A', 'B', 'C', 'D'] as const) {
      if (shouldStopRef.current || !isMountedRef.current) break;
      const frame = framesRef.current.find((f) => f.id === frameId);
      if (!frame) break;
      const variantImageUrl = frame[`imageUrl${variant}` as keyof WebnovelTrailerFrame] as string | null;
      if (!variantImageUrl) continue; // skip variants with no image
      const vStatus = getVariantStatus(frame, variant);
      if (vStatus === 'completed') continue; // skip already done
      await generateFrame(frameId, variant);
      await new Promise((res) => setTimeout(res, 200));
    }
  }, [generateFrame]);

  const deleteFrame = useCallback((id: string) => {
    setFrames((prev) => {
      const frame = prev.find((f) => f.id === id);
      if (frame?.jobId) {
        activeJobsRef.current.delete(frame.jobId);
        cancelJob({ jobId: frame.jobId }).catch(console.error);
      }
      if (currentProjectId && frame) {
        deleteWebnovelTrailerClip(currentProjectId, buildClipId(frame)).catch(console.error);
      }
      return prev.filter((f) => f.id !== id);
    });
  }, [cancelJob, currentProjectId]);

  const handleAddFrame = useCallback(async () => {
    if (!currentProjectId) return;
    const newRowIndex = frames.length;
    const newFrame: WebnovelTrailerFrame = {
      id: `frame-${newRowIndex}-${Date.now()}`,
      rowIndex: newRowIndex,
      partIndex: selectedPartIndex,
      frameNumber: String(newRowIndex + 1),
      veoPrompt: '',
      referenceFilename: '',
      dialogue: undefined,
      sfx: undefined,
      clipLength: '5',
      videoApi: undefined,
      imageData: null,
      endFrameData: null,
      imageUrl: null,
      videoUrl: null,
      jobId: null,
      s3FileName: null,
      status: 'idle',
      shotGroup: newRowIndex + 1,
      sceneIndex: 0,
      clipIndex: newRowIndex,
      selectedVariant: 'A',
      imageUrlA: null,
      imageUrlB: null,
      imageUrlC: null,
      imageUrlD: null,
      videoPromptA: '',
      videoPromptB: '',
      videoPromptC: '',
      videoPromptD: '',
    };
    setFrames((prev) => [...prev, newFrame]);
    toast({ title: `${t("trailer_toast_clip_added_prefix")}${newFrame.frameNumber}${t("trailer_toast_clip_added_suffix")}`, variant: 'success' });
    try {
      await saveWebnovelTrailerClip(currentProjectId, `${selectedPartIndex}_${newRowIndex}`, {
        clipIndex: newRowIndex,
        sceneIndex: 0,
        sceneTitle: `Clip ${newFrame.frameNumber}`,
        videoPrompt: '',
        // Stored `Clip.length` format, not a label.
        // eslint-disable-next-line mithril/no-raw-hangul
        length: '5초',
        videoApi: null,
        partIndex: selectedPartIndex,
        imageUrl: null,
      });
    } catch (err) {
      console.error('WebnovelTrailer: failed to persist new frame', err);
    }
  }, [currentProjectId, frames.length, toast, t, selectedPartIndex]);

  const handleSave = useCallback(async () => {
    if (!currentProjectId) return;
    setIsSaving(true);
    try {
      await saveWebnovelTrailerMeta(currentProjectId, aspectRatio, selectedProvider);
      toast({
        title: t("sora_saved"),
        variant: 'default',
      });
    } catch (err) {
      toast({
        title: t("trailer_toast_save_failed"),
        description: err instanceof Error ? err.message : t("trailer_error_unknown"),
        variant: 'destructive',
      });
    } finally {
      setIsSaving(false);
    }
  }, [currentProjectId, aspectRatio, selectedProvider, toast, t]);

  // #598: confirmation is handled by the shared dialog at the call site, so this
  // runs only after the user has already confirmed.
  const clearPart = useCallback(async () => {
    if (!currentProjectId) return;
    try {
      await clearWebnovelTrailerPart(currentProjectId, selectedPartIndex);
    } catch {
      // ignore
    }
    setFrames([]);
    setCsvStep(1);
    setHeaders([]);
    setCsvData([]);
    setMapping(DEFAULT_WEBNOVEL_MAPPING);
    setShowImageUploader(true);
    activeJobsRef.current.clear();
  }, [currentProjectId, selectedPartIndex]);

  const handleClear = useCallback(() => {
    if (!currentProjectId) return;
    requestDelete(
      () => { void clearPart(); },
      { title: `${t("trailer_confirm_clear_part_prefix")}${selectedPartIndex + 1}${t("trailer_confirm_clear_part_suffix")}` }
    );
  }, [currentProjectId, requestDelete, clearPart, t, selectedPartIndex]);

  // ── ZIP download ────────────────────────────────────────
  const [isDownloadingZip, setIsDownloadingZip] = useState(false);

  const handleDownloadAll = useCallback(async () => {
    const completedFrames = filteredFrames
      .map((f) => ({ frame: f, variant: f.selectedVariant ?? 'A' as VariantKey, s3FileName: getVariantS3FileName(f, f.selectedVariant ?? 'A') }))
      .filter(({ frame, variant, s3FileName }) => getVariantStatus(frame, variant) === 'completed' && !!s3FileName);

    if (completedFrames.length === 0) {
      toast({
        title: t("sora_toast_error"),
        description: t("sora_toast_no_videos"),
        variant: 'destructive',
      });
      return;
    }

    setIsDownloadingZip(true);

    try {
      const response = await fetch('/api/video/zip', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          clips: completedFrames.map(({ frame, variant, s3FileName }) => ({
            s3FileName,
            sceneIndex:       0,
            clipIndex:        frame.rowIndex,
            downloadFileName: `clip_${frame.frameNumber}_${variant}.mp4`,
          })),
          zipFileName: `webnovel_trailer_${Date.now()}.zip`,
        }),
      });

      if (!response.ok) throw new Error('Failed to create ZIP');

      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `webnovel_trailer_${Date.now()}.zip`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url);

      toast({
        title: t("sora_toast_success"),
        description: t("sora_toast_zip_downloaded"),
      });
    } catch (error) {
      console.error('ZIP download error:', error);
      toast({
        title: t("sora_toast_error"),
        description: t("sora_toast_zip_failed"),
        variant: 'destructive',
      });
    } finally {
      setIsDownloadingZip(false);
    }
  }, [filteredFrames, toast, t]);


  // ── Project export/import ───────────────────────────────
  const handleExportProject = useCallback(() => {
    if (frames.length === 0) return;

    const projectData = {
      name:       `webnovel_trailer_${Date.now()}`,
      aspectRatio,
      providerId: selectedProvider,
      frames: frames.map((f) => ({
        partIndex:  f.partIndex ?? 0,
        frameNumber: f.frameNumber,
        veoPrompt:   f.veoPrompt,
        videoPromptA: f.videoPromptA,
        videoPromptB: f.videoPromptB,
        videoPromptC: f.videoPromptC,
        videoPromptD: f.videoPromptD,
        videoPromptOriginA: f.videoPromptOriginA,
        videoPromptOriginB: f.videoPromptOriginB,
        videoPromptOriginC: f.videoPromptOriginC,
        videoPromptOriginD: f.videoPromptOriginD,
        dialogue:    f.dialogue,
        sfx:         f.sfx,
        clipLength:  f.clipLength,
        videoApi:    f.videoApi,
        imageUrl:    f.imageUrl,
        videoUrl:    f.videoUrl,
        s3FileName:  f.s3FileName,
        status:      f.status,
        providerId:  f.providerId,
      })),
    };

    const blob = new Blob([JSON.stringify(projectData, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `webnovel_trailer_project_${Date.now()}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);

    toast({
      title: t("sora_toast_success"),
      description: t("trailer_toast_export_desc"),
    });
  }, [frames, aspectRatio, selectedProvider, toast, t]);

  const handleImportProject = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    const reader = new FileReader();
    reader.onload = (evt) => {
      try {
        const data = JSON.parse(evt.target?.result as string);
        if (!data.frames || !Array.isArray(data.frames)) {
          toast({
            title: t("trailer_toast_invalid_project"),
            description: t("trailer_toast_invalid_project_desc"),
            variant: 'destructive',
          });
          return;
        }

        if (data.aspectRatio) setAspectRatio(data.aspectRatio);
        if (data.providerId)  setSelectedProvider(data.providerId);

        const now = Date.now();
        const importedFrames: WebnovelTrailerFrame[] = data.frames.map((f: Record<string, string | undefined>, i: number) => ({
          id:                `frame-${i}-${now}`,
          rowIndex:          i,
          partIndex:         selectedPartIndex,
          frameNumber:       f.frameNumber || String(i + 1),
          veoPrompt:         f.veoPrompt || '',
          videoPromptA:      f.videoPromptA,
          videoPromptB:      f.videoPromptB,
          videoPromptC:      f.videoPromptC,
          videoPromptD:      f.videoPromptD,
          videoPromptOriginA: f.videoPromptOriginA,
          videoPromptOriginB: f.videoPromptOriginB,
          videoPromptOriginC: f.videoPromptOriginC,
          videoPromptOriginD: f.videoPromptOriginD,
          referenceFilename: '',
          dialogue:          f.dialogue,
          sfx:               f.sfx,
          clipLength:        f.clipLength,
          videoApi:          f.videoApi,
          imageData:         null,
          endFrameData:      null,
          imageUrl:          f.imageUrl || null,
          videoUrl:          f.videoUrl || null,
          jobId:             null,
          s3FileName:        f.s3FileName || null,
          status:            (f.status as WebnovelTrailerFrame['status']) || 'idle',
          providerId:        f.providerId,
          shotGroup:         i + 1,
          sceneIndex:        0,
          clipIndex:         i,
          selectedVariant:   'A',
          imageUrlA:         f.imageUrl || null,
          imageUrlB:         null,
          imageUrlC:         null,
          imageUrlD:         null,
        }));

        setFrames(importedFrames);
        setShowImageUploader(true);

        toast({
          title: t("sora_toast_success"),
          description: `${t("trailer_toast_imported_prefix")}${importedFrames.length}${t("trailer_toast_imported_suffix")}`,
        });
      } catch {
        toast({
          title: t("trailer_toast_import_failed"),
          description: t("trailer_toast_import_failed_desc"),
          variant: 'destructive',
        });
      }
    };
    reader.readAsText(file);
    e.target.value = '';
  }, [toast, t, selectedPartIndex]);

  // ── Derived values ───────────────────────────────────────
  const imagesAssignedCount = filteredFrames.filter((f) => f.imageData || getSelectedImageUrl(f)).length;
  const completedCount      = filteredFrames.filter((f) => getVariantStatus(f, f.selectedVariant ?? 'A') === 'completed').length;

  // ── Loading state ────────────────────────────────────────
  if (isLoadingData) {
    return <Loader message={t("trailer_loading")} />;
  }

  // ============================================================
  // Render
  // ============================================================
  return (
    <div className="relative flex flex-col lg:flex-row gap-6 w-full">
      {/* Stage settings live in the pipeline's shared left sidebar (Mithril.tsx), next to the
          asset list, instead of a second floating panel over the clip grid. */}
      <StageSidebarPortal>
        {/* Settings the mockup keeps out of the toolbar (#598) */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-slate-700/50 space-y-4">
          <h3 className="text-[10px] font-black text-slate-300 uppercase">{t("trailer_settings")}</h3>

          <div>
            <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">{t("trailer_directing_style")}</label>
            <select
              value={selectedStyleId ?? ''}
              onChange={(e) => e.target.value ? handlePresetSelect(e.target.value) : handleClearPreset()}
              className="w-full bg-slate-900 text-xs text-slate-300 border border-slate-700 rounded-lg px-2 py-1.5 focus:outline-none focus:ring-0 focus:border-purple-400"
            >
              <option value="">{t("trailer_style_none")}</option>
              {ALL_STYLE_IDS.map((id) => {
                const entry = getStyleEntry(id);
                if (!entry) return null;
                return (
                  <option key={id} value={id}>
                    {entry.preset.displayName} / {t(entry.card.titleKey)}
                  </option>
                );
              })}
            </select>
          </div>

          {visualStylePackOptions.length > 0 && (
            <div>
              <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">{t("trailer_visual_style_pack")}</label>
              <div className="grid grid-cols-3 gap-1.5">
                <Button
                  type="button"
                  variant="ghost"
                  onClick={() => setSelectedVisualStyleId(undefined)}
                  className={`h-auto flex flex-col items-center justify-center h-14 rounded-lg border text-[9px] font-bold uppercase transition-colors ${
                    !selectedVisualStyleId
                      ? "border-purple-400 bg-purple-500/10 text-purple-300 hover:bg-purple-500/10"
                      : "border-slate-700 bg-slate-900 text-slate-500 hover:border-slate-600 hover:bg-slate-900"
                  }`}
                >
                  {t("trailer_style_none")}
                </Button>
                {visualStylePackOptions.map((id) => {
                  const style = GUIDED_STYLES[id];
                  const selected = selectedVisualStyleId === id;
                  return (
                    <Button
                      key={id}
                      type="button"
                      variant="ghost"
                      onClick={() => setSelectedVisualStyleId(id)}
                      title={style.description}
                      className={`h-auto p-0 relative h-14 rounded-lg overflow-hidden border transition-colors ${
                        selected ? "border-purple-400 ring-1 ring-purple-400" : "border-slate-700 hover:border-slate-600"
                      }`}
                    >
                      <Image src={style.thumbnail!} alt={style.label} fill className="object-cover" unoptimized />
                      <span className="absolute bottom-0 left-0 right-0 px-1 py-0.5 text-[8px] font-bold text-white text-center bg-black/60">
                        {style.label}
                      </span>
                    </Button>
                  );
                })}
              </div>
            </div>
          )}

          <div>
            <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">{t("trailer_aspect_ratio")}</label>
            <div className="bg-slate-900 rounded-lg p-1 flex text-xs font-bold">
              {ASPECT_RATIOS.map((ar) => (
                <Button
                  key={ar.value}
                  variant="ghost"
                  onClick={() => setAspectRatio(ar.value as AspectRatio)}
                  className={`h-auto flex-1 px-2 py-1 rounded ${
                    aspectRatio === ar.value ? 'bg-slate-600 text-white hover:bg-slate-600' : 'text-slate-400 hover:text-white hover:bg-transparent'
                  }`}
                >
                  {ar.value}
                </Button>
              ))}
            </div>
          </div>

          <div>
            <label className="text-[10px] font-bold text-slate-500 uppercase block mb-1">
              {t("trailer_dialogue_language")}
            </label>
            <div className="bg-slate-900 rounded-lg p-1 flex text-xs font-bold">
              {LANGUAGE_OPTIONS.map((option) => (
                <Button
                  key={option.value}
                  variant="ghost"
                  onClick={() => handleDialogueLanguageChange(option.value)}
                  className={`h-auto flex-1 px-2 py-1 rounded ${
                    dialogueLanguage === option.value
                      ? 'bg-slate-600 text-white hover:bg-slate-600'
                      : 'text-slate-400 hover:text-white hover:bg-transparent'
                  }`}
                >
                  {option.label}
                </Button>
              ))}
            </div>
            <p className="text-[9px] text-slate-500 mt-1 leading-snug">
              {t("trailer_dialogue_language_hint")}
            </p>
          </div>

          <Button
            onClick={handleExportProject}
            disabled={frames.length === 0}
            className="h-auto w-full flex items-center justify-center gap-1 py-1.5 rounded-lg text-[11px] font-bold bg-slate-700 hover:bg-slate-600 text-white transition-colors disabled:opacity-40"
          >
            <FileDown className="h-3.5 w-3.5" />
            {t("trailer_export")}
          </Button>
        </div>

        {/* Bulk variant image upload + CSV append */}
        <div className="bg-slate-800/60 rounded-xl p-4 border border-emerald-500/30">
          <Button
            variant="ghost"
            onClick={() => setShowImageUploader((v) => !v)}
            aria-expanded={showImageUploader}
            className="h-auto w-full justify-between p-0 text-[10px] font-black text-emerald-400 uppercase hover:bg-transparent"
          >
            <span>{t("trailer_import_images_csv")}</span>
            <ChevronDown className={`w-4 h-4 transition-transform ${showImageUploader ? 'rotate-180' : ''}`} />
          </Button>

          {showImageUploader && (
            <div className="mt-3 space-y-3">
              <div>
                <div className="flex justify-between items-center mb-1">
                  <label className="text-[9px] font-bold text-slate-500 uppercase">{t("trailer_variant_images")}</label>
                  <span className={`text-[9px] font-bold ${imagesAssignedCount === frames.length ? 'text-green-400' : 'text-yellow-400'}`}>
                    {imagesAssignedCount} / {frames.length}
                  </span>
                </div>
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  onChange={handleBulkImagesUploadedByFilename}
                  className="w-full text-[10px] text-slate-400 file:mr-2 file:py-1 file:px-2 file:rounded file:border-0 file:text-[10px] file:font-bold file:bg-emerald-600 file:text-white hover:file:bg-emerald-500"
                />
                <p className="text-[9px] text-slate-500 mt-1">{t("trailer_variant_images_hint")}</p>
              </div>

              <div>
                <label className="text-[9px] font-bold text-slate-500 uppercase block mb-1">{t("trailer_append_csv")}</label>
                <input
                  type="file"
                  accept=".csv"
                  multiple
                  onChange={handleAppendCsvUpload}
                  className="w-full text-[10px] text-slate-400 file:mr-2 file:py-1 file:px-2 file:rounded file:border-0 file:text-[10px] file:font-bold file:bg-slate-600 file:text-white hover:file:bg-slate-500"
                />
                <p className="text-[9px] text-slate-500 mt-1">{t("trailer_append_csv_hint_prefix")}{filteredFrames.length}{t("trailer_append_csv_hint_suffix")}</p>
              </div>
            </div>
          )}
        </div>
      </StageSidebarPortal>

      {confirmDeleteDialog}

      <div className="flex-1 min-w-0 space-y-6 pb-12">
      {/* Part selector - mirrors BgSheetGenerator behavior */}
      {availablePartIndices.length > 1 && (
        <div className="mb-4 p-1 rounded-lg flex gap-1 flex-wrap">
          {availablePartIndices.map((partIdx) => (
            <Button
              key={partIdx}
              variant="ghost"
              onClick={() => setSelectedPartIndex(partIdx)}
              className={`h-auto px-3 py-1.5 rounded-md text-sm font-medium transition-colors ${
                selectedPartIndex === partIdx
                  ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
                  : "text-gray-400 hover:text-[#E8E8E8] hover:bg-transparent"
              }`}
            >
              {t("trailer_part")} {partIdx + 1}
            </Button>
          ))}
        </div>
      )}

      {/* Stage 7 images saved before part tracking existed: let the user claim them for this part */}
      {unattributedImageFrameIds.length > 0 && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm text-amber-200">
          <span className="flex-1">
            {t("trailer_stage7_unattributed_prefix")} {unattributedImageFrameIds.length}{t("trailer_stage7_unattributed_suffix")}
          </span>
          <Button
            size="sm"
            className="bg-[#619CD1] text-white hover:bg-[#4A84BA]"
            onClick={handleAssignUnattributedImages}
          >
            {t("trailer_stage7_assign_to_part")}
          </Button>
        </div>
      )}

      {/* ── Section 1: CSV Import (shown when no frames) ── */}
      {frames.length === 0 && (
        <div className="bg-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg">
          <h2 className="text-xl font-bold mb-4 text-white flex items-center gap-2">
            <span className="bg-[#619CD1] text-xs px-2 py-1 rounded-full">{t("trailer_step_1")}</span>
            {t("trailer_load_clips")}
          </h2>

          {csvStep === 1 && (
            <div className="space-y-4">
              <p className="text-gray-400 text-sm">
                {t("trailer_no_clips_hint_prefix")}{selectedPartIndex + 1}{t("trailer_no_clips_hint_suffix")}
              </p>

              <div className="flex items-center gap-4">
                <div className="flex-1 h-px bg-gray-700" />
                <span className="text-xs text-gray-500 uppercase font-bold">{t("trailer_or")}</span>
                <div className="flex-1 h-px bg-gray-700" />
              </div>

              <div className="text-center">
                <input
                  type="file"
                  accept=".json"
                  onChange={handleImportProject}
                  className="hidden"
                  id="wt-json-import"
                />
                <label
                  htmlFor="wt-json-import"
                  className="inline-flex items-center gap-2 cursor-pointer px-4 py-2 bg-gray-800 hover:bg-gray-700 text-gray-300 rounded-lg transition-colors text-sm font-medium"
                >
                  <Upload className="h-4 w-4" />
                  {t("trailer_import_json")}
                </label>
              </div>
            </div>
          )}

          {csvStep === 2 && (
            <div className="space-y-4">
              <p className="text-gray-400 text-sm">
                {t("trailer_csv_map_hint")}
              </p>

              {/* Required fields */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6 mb-2">
                <div>
                  <label className="block text-xs font-semibold text-[#619CD1] uppercase tracking-wider mb-2">
                    {t("trailer_video_prompt")} *
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.veoPrompt}
                    onChange={(e) => setMapping({ ...mapping, veoPrompt: e.target.value })}
                  >
                    <option value="">{t("trailer_select_column")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">{t("trailer_default_col")} AF</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    {t("trailer_frame_number_optional")}
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.frameNumber}
                    onChange={(e) => setMapping({ ...mapping, frameNumber: e.target.value })}
                  >
                    <option value="">{t("trailer_auto_row_index")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">{t("trailer_default_col")} B</span>
                </div>
              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>

              {/* Optional fields */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    {t("trailer_dialogue_optional")}
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.dialogue}
                    onChange={(e) => setMapping({ ...mapping, dialogue: e.target.value })}
                  >
                    <option value="">{t("trailer_none")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">{t("trailer_default_col")} L</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    {t("trailer_sfx_optional")}
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.sfx}
                    onChange={(e) => setMapping({ ...mapping, sfx: e.target.value })}
                  >
                    <option value="">{t("trailer_none")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">{t("trailer_default_col")} N</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    {t("trailer_clip_length_optional")}
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.clipLength}
                    onChange={(e) => setMapping({ ...mapping, clipLength: e.target.value })}
                  >
                    <option value="">{t("trailer_none")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                  <span className="text-[10px] text-gray-500 ml-1">{t("trailer_default_col")} C</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-gray-400 uppercase tracking-wider mb-2">
                    {t("trailer_video_api_optional")}
                  </label>
                  <select
                    className="w-full bg-gray-950 border border-gray-700 rounded-md px-3 py-2 text-white focus:outline-none focus:ring-0"
                    value={mapping.videoApi}
                    onChange={(e) => setMapping({ ...mapping, videoApi: e.target.value })}
                  >
                    <option value="">{t("trailer_none")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>

              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>
              <p className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">{t("trailer_image_variants_optional")}</p>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-2">
                {(['A', 'B', 'C', 'D'] as const).map((v) => (
                  <div key={v}>
                    <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">{t("trailer_image_prompt")} {v}</label>
                    <select
                      className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0"
                      value={mapping[`imagePrompt${v}` as keyof WebnovelTrailerColumnMapping]}
                      onChange={(e) => setMapping({ ...mapping, [`imagePrompt${v}`]: e.target.value })}
                    >
                      <option value="">{t("trailer_none")}</option>
                      {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                    </select>
                  </div>
                ))}
              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>
              <p className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">{t("trailer_video_prompt_variants_optional")}</p>
              <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-2">
                {(['A', 'B', 'C', 'D'] as const).map((v) => (
                  <div key={`video-${v}`}>
                    <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">{t("trailer_video_prompt")} {v}</label>
                    <select
                      className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0"
                      value={mapping[`videoPrompt${v}` as keyof WebnovelTrailerColumnMapping]}
                      onChange={(e) => setMapping({ ...mapping, [`videoPrompt${v}`]: e.target.value })}
                    >
                      <option value="">{t("trailer_none")}</option>
                      {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                    </select>
                  </div>
                ))}
              </div>

              <div className="h-px bg-gray-700 w-full my-4"></div>
              <p className="text-xs font-semibold text-gray-400 uppercase tracking-wider mb-3">{t("trailer_provider_prompts_optional")}</p>
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-2">
                <div>
                  <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Sora {t("trailer_prompt")}</label>
                  <select className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0" value={mapping.soraPrompt} onChange={(e) => setMapping({ ...mapping, soraPrompt: e.target.value })}>
                    <option value="">{t("trailer_none")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">Veo {t("trailer_prompt")}</label>
                  <select className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0" value={mapping.veoPromptCol} onChange={(e) => setMapping({ ...mapping, veoPromptCol: e.target.value })}>
                    <option value="">{t("trailer_none")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-gray-500 uppercase tracking-wider mb-1">PixAI {t("trailer_prompt")}</label>
                  <select className="w-full bg-gray-950 border border-gray-700 rounded-md px-2 py-1.5 text-white text-sm focus:outline-none focus:ring-0" value={mapping.pixaiPrompt} onChange={(e) => setMapping({ ...mapping, pixaiPrompt: e.target.value })}>
                    <option value="">{t("trailer_none")}</option>
                    {headers.map((h) => <option key={h} value={h}>{h}</option>)}
                  </select>
                </div>
              </div>

              <div className="flex justify-between pt-6">
                <Button
                  variant="ghost"
                  onClick={() => setCsvStep(1)}
                  className="h-auto p-0 text-gray-400 hover:text-white hover:bg-transparent text-sm underline"
                >
                  ← {t("trailer_back")}
                </Button>
                <Button
                  onClick={handleConfirmMapping}
                  className="h-auto bg-[#619CD1] hover:bg-[#4A84BA] text-white font-bold py-2 px-6 rounded-lg shadow-lg transform transition hover:-translate-y-0.5"
                >
                  {t("trailer_create_storyboard")}
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ── Section 3: Storyboard Grid ── */}
      {frames.length > 0 && (
        <div>
          {/* Header row — storyboard title + add clip / generate all / save / ZIP / clear (Figma 214:839).
              Style, aspect ratio, export, uploads and CSV append moved into the
              sidebar so the toolbar carries only what the mockup shows. */}
          <div className="flex justify-between items-center mb-6 gap-3 flex-wrap">
            <h2 className="text-2xl font-bold text-white">
              {t("trailer_stage_video_gen_header")}
            </h2>

            <div className="flex items-center gap-2 flex-wrap justify-end">
              <Button
                onClick={handleAddFrame}
                disabled={!currentProjectId}
                className="h-auto flex items-center gap-1 py-2 px-4 rounded-lg text-sm font-medium bg-gray-800 hover:bg-gray-700 text-white transition-colors disabled:opacity-50"
                title={t("trailer_add_clip_tooltip")}
              >
                <Plus className="h-4 w-4" />
                {t("trailer_add_clip")}
              </Button>

              <Button
                onClick={() => setIsReviewOpen(true)}
                disabled={filteredFrames.length === 0}
                className="h-auto flex items-center gap-1 py-2 px-4 rounded-lg text-sm font-medium bg-gray-800 hover:bg-gray-700 text-white transition-colors disabled:opacity-50"
                title={t("trailer_review_tooltip")}
              >
                <Eye className="h-4 w-4" />
                {t("trailer_review")}
              </Button>

              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button
                    disabled={isSaving || isDownloadingZip}
                    className="h-auto flex items-center gap-1 py-2 px-5 rounded-lg text-sm font-bold bg-gray-100 hover:bg-white text-slate-900 transition-colors disabled:opacity-50"
                  >
                    {isSaving || isDownloadingZip ? (
                      <div className="w-4 h-4 border-2 border-slate-400 border-t-slate-900 rounded-full animate-spin" />
                    ) : (
                      <Save className="h-4 w-4" />
                    )}
                    {isSaving ? t("sora_saving") : t("sora_save")}
                    <ChevronDown className="h-3.5 w-3.5" />
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent className="w-48 bg-gray-800 border-gray-600">
                  <DropdownMenuItem
                    onClick={handleSave}
                    disabled={isSaving}
                    className="gap-2 text-[13px] font-medium text-gray-200 focus:bg-gray-700 focus:text-gray-200"
                  >
                    <Save className="h-3.5 w-3.5" />
                    {isSaving ? t("sora_saving") : t("sora_save")}
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    onClick={handleDownloadAll}
                    disabled={isDownloadingZip || completedCount === 0}
                    title={t("trailer_download_zip_tooltip")}
                    className="gap-2 text-[13px] font-medium text-gray-200 border-t border-gray-700 focus:bg-gray-700 focus:text-gray-200"
                  >
                    <Download className="h-3.5 w-3.5" />
                    {isDownloadingZip ? t("sora_saving") : "ZIP"}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>

              <Button
                onClick={handleClear}
                className="h-auto flex items-center justify-center py-2 px-3 rounded-lg bg-red-600 hover:bg-red-500 text-white transition-colors"
                title={t("trailer_clear_tooltip")}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          </div>

          {/* ── Clip Review Modal ── */}
          {isReviewOpen && (
            <ClipReviewModal
              frames={filteredFrames}
              aspectRatio={aspectRatio}
              onClose={() => setIsReviewOpen(false)}
              onSelectFrame={(frameId) => {
                setIsReviewOpen(false);
                requestAnimationFrame(() => {
                  const card = document.getElementById(`trailer-clip-${frameId}`);
                  // Land on the video part of the card when it has one, else the card itself.
                  (card?.querySelector("video") ?? card)?.scrollIntoView({ behavior: "smooth", block: "center" });
                });
              }}
            />
          )}

          {hardSceneEnabled && (
            <HardSceneSummary
              counts={hardSceneCounts}
              checkedCount={hardSceneCheckedCount}
              filter={hardSceneFilter}
              onFilterChange={setHardSceneFilter}
            />
          )}

          {/* Clip cards */}
          {/* One clip per row — the Higgsfield-style card (video left / prompt right)
              needs the full row width, so a second column would cramp it. */}
          <div className="grid grid-cols-1 gap-6">
            {/* ── Video Inpaint Modal ── */}
            {inpaintModal && (
              <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4">
                <div className="relative bg-[#0a0a0a] rounded-xl border border-white/10 w-full max-w-2xl max-h-[90vh] overflow-y-auto">
                  <div className="flex items-center justify-between px-6 pt-5 pb-2">
                    <h2 className="text-sm font-semibold text-white">
                      {t("trailer_edit_video_title")} — {t("trailer_clip")} #{frames.find(f => f.id === inpaintModal.frameId)?.frameNumber ?? '?'} {inpaintModal.variant}
                    </h2>
                    <button
                      onClick={() => setInpaintModal(null)}
                      className="text-white/40 hover:text-white text-lg leading-none"
                    >
                      ✕
                    </button>
                  </div>
                  <div className="mx-6 mb-3 flex items-center gap-2 rounded-md border border-yellow-500/30 bg-yellow-500/10 px-3 py-2 text-xs text-yellow-400">
                    <svg xmlns="http://www.w3.org/2000/svg" className="h-3.5 w-3.5 shrink-0" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
                      <path d="M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>
                    </svg>
                    {t("trailer_inpaint_warning_prefix")}<strong>{t("trailer_inpaint_warning_strong")}</strong>{t("trailer_inpaint_warning_suffix")}
                  </div>
                  <VideoInpaintEditor
                    projectId={currentProjectId ?? ""}
                    initialVideoUrl={inpaintModal.videoUrl}
                    onComplete={handleInpaintComplete}
                  />
                </div>
              </div>
            )}

            {/* Flat two-column grid — the mockup has no sequence wrapper; each card
                carries its own scene-number header instead (Figma 214:839). */}
            {gridFrames.map((frame) => (
              <TrailerClipCard
                key={frame.id}
                frame={frame}
                isAdmin={isAdmin}
                sheetAssets={clipSheetAssets}
                onAddReferenceImage={addReferenceImage}
                onRemoveReferenceImage={removeReferenceImage}
                globalProvider={selectedProvider}
                hookType={adaptedScenesByPart[frame.partIndex ?? 0]?.[frame.sceneIndex]?.hookType}
                hardScene={hardSceneEnabled ? hardSceneStates.get(frame.id) : undefined}
                onGenerate={generateFrame}
                onRegenerate={regenerateFrame}
                onCancel={handleCancelClip}
                onGenerateAllVariants={generateAllVariants}
                onDelete={deleteFrame}
                onUpdatePrompt={updatePrompt}
                onCommitPrompt={commitVariantPrompt}
                onKeepKoreanPrompt={keepKoreanPrompt}
                onUpdateStartImage={updateStartImage}
                onUpdateVariantImage={updateVariantImage}
                onUpdateDuration={updateDuration}
                onUpdateVideoApi={updateVideoApi}
                onSelectVariant={selectVariant}
                onRemoveVariant={removeVariant}
                onEdit={(frameId, variant, videoUrl) => setInpaintModal({ frameId, variant, videoUrl })}
                onRestoreVariant={restoreVideoVersion}
                requestDelete={requestDelete}
                readTranslation={readTranslation}
                isPromptTranslating={translatingFrameIds.has(frame.id)}
              />
            ))}
          </div>

          {/* Dialogue audio export — muxes TTS into the generated clips */}
          <div className="mt-6">
            <AudioExportPanel />
          </div>
        </div>
      )}
      </div>
    </div>
  );
}

