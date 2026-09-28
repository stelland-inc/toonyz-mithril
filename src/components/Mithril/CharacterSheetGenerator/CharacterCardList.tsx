"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  Download,
  Loader2,
  Pencil,
  Play,
  Plus,
  Search,
  Trash2,
  User as UserIcon,
} from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { Character, Mode } from "./types";
import { buildMasterSheetDetails } from "./prompts";
import type { MasterCharacterDocument } from "../services/firestore/types";
import type { CustomMannequinTemplate } from "../services/firestore/mannequinTemplates";
import TemplateImageModal from "../PropDesigner/TemplateImageModal";
import { getSuggestedTemplates } from "../PropDesigner/characterTemplates";
import { ProfileEditModal } from "./ProfileEditModal";
import { TTS_VOICES, assignVoiceToCharacter } from "@/utils/voiceAssignment";

/** Fixed sample line for character-card voice preview — no dialogue exists yet at this stage.
 * Spoken TTS input, not displayed UI copy, so it stays one fixed sentence regardless of locale. */
// eslint-disable-next-line mithril/no-raw-hangul
const VOICE_PREVIEW_TEXT = "안녕하세요, 만나서 반갑습니다.";

function VoiceSection({
  characterId,
  voiceId,
  projectId,
  onSelect,
}: {
  characterId: string;
  voiceId?: string;
  projectId?: string;
  onSelect: (voiceId: string) => void;
}) {
  const { t } = useLanguage();
  const [isOpen, setIsOpen] = useState(false);
  const [previewingId, setPreviewingId] = useState<string | null>(null);
  const [previewUrls, setPreviewUrls] = useState<Record<string, string>>({});
  const [previewError, setPreviewError] = useState<string | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const isAuto = !voiceId;
  const activeId = voiceId || assignVoiceToCharacter(characterId);
  const activeVoice = TTS_VOICES.find((v) => v.id === activeId);

  const handlePreview = useCallback(
    async (id: string) => {
      setPreviewError(null);
      const cached = previewUrls[id];
      if (cached) {
        audioRef.current?.pause();
        audioRef.current = new Audio(cached);
        void audioRef.current.play();
        return;
      }
      if (!projectId) return;
      setPreviewingId(id);
      try {
        const res = await fetch("/api/audio/tts/synthesize", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            text: VOICE_PREVIEW_TEXT,
            voiceId: id,
            projectId,
            sceneIndex: -1,
            clipIndex: -1,
          }),
        });
        const data = (await res.json()) as { audioUrl?: string; error?: string };
        if (!res.ok || !data.audioUrl) throw new Error(data.error || "Preview failed");
        setPreviewUrls((prev) => ({ ...prev, [id]: data.audioUrl! }));
        audioRef.current?.pause();
        audioRef.current = new Audio(data.audioUrl);
        void audioRef.current.play();
      } catch (err) {
        setPreviewError(err instanceof Error ? err.message : "Preview failed");
      } finally {
        setPreviewingId(null);
      }
    },
    [previewUrls, projectId]
  );

  return (
    <div>
      <div className="flex items-center justify-between mb-0.5">
        <label className="text-[8px] font-black text-gray-500 uppercase tracking-widest">
          {t("charsheet_voice_label")}
        </label>
        {isAuto && (
          <span className="text-[9px] font-bold text-[#619CD1]">
            {t("charsheet_voice_auto_badge")}
          </span>
        )}
      </div>

      <button
        type="button"
        onClick={() => setIsOpen((prev) => !prev)}
        className="w-full flex items-center justify-between gap-2 px-2 py-1.5 bg-black/40 border border-gray-700 rounded text-[10px] text-gray-300 hover:border-gray-500 transition-colors"
      >
        <span className="flex items-center gap-1.5 min-w-0">
          <Play className="w-3 h-3 text-[#619CD1] shrink-0" />
          <span className="truncate">
            {activeVoice?.name ?? activeId}
            {activeVoice?.gender && (
              <span className="text-gray-500"> · {t(activeVoice.gender === "male" ? "charsheet_voice_gender_male" : "charsheet_voice_gender_female")}</span>
            )}
          </span>
        </span>
        <ChevronDown className={`w-3 h-3 text-gray-500 shrink-0 transition-transform ${isOpen ? "rotate-180" : ""}`} />
      </button>

      {isOpen && (
        <div className="mt-1 bg-black/60 border border-gray-700 rounded overflow-hidden">
          {TTS_VOICES.map((voice) => {
            const selected = voice.id === activeId;
            return (
              <div
                key={voice.id}
                className="flex items-center justify-between gap-2 px-2 py-1.5 hover:bg-gray-800/60 cursor-pointer"
                onClick={() => {
                  onSelect(voice.id);
                  setIsOpen(false);
                }}
              >
                <span className="flex items-center gap-1.5 min-w-0 text-[10px] text-gray-300">
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      void handlePreview(voice.id);
                    }}
                    disabled={previewingId === voice.id}
                    className="flex items-center justify-center w-4 h-4 rounded-full bg-gray-700 hover:bg-[#619CD1] text-white shrink-0"
                    title={t("charsheet_voice_preview")}
                  >
                    {previewingId === voice.id ? (
                      <Loader2 className="w-2.5 h-2.5 animate-spin" />
                    ) : (
                      <Play className="w-2 h-2" />
                    )}
                  </button>
                  <span className="truncate">
                    {voice.name}
                    {voice.gender && (
                      <span className="text-gray-500"> · {t(voice.gender === "male" ? "charsheet_voice_gender_male" : "charsheet_voice_gender_female")}</span>
                    )}
                  </span>
                </span>
                {selected && <Check className="w-3 h-3 text-[#619CD1] shrink-0" />}
              </div>
            );
          })}
          {!isAuto && (
            <div
              className="px-2 py-1.5 text-[10px] text-gray-500 hover:bg-gray-800/60 cursor-pointer border-t border-gray-700"
              onClick={() => {
                onSelect("");
                setIsOpen(false);
              }}
            >
              {t("charsheet_voice_reset_auto")}
            </div>
          )}
        </div>
      )}
      {previewError && (
        <p className="text-[9px] text-red-400 mt-0.5">{previewError}</p>
      )}
    </div>
  );
}

/**
 * A row in the flat card list: either a character, or one of its modes rendered as
 * a sibling card (the layout in references/plan/character-design.png, where
 * "엘리사_얼었을 때" and "엘리사_어렸을 때" sit as peers of their base character).
 */
type Row =
  | { kind: "character"; key: string; character: Character }
  | { kind: "mode"; key: string; character: Character; mode: Mode };

export interface GenerateMasterSheetOptions {
  force?: boolean;
  promptOverride?: string;
  templateImages?: string[];
}

interface CharacterCardListProps {
  characters: Character[];
  genre: string;
  styleKeyword: string;
  characterBasePrompt: string;
  seriesId?: string;
  /** For the voice-preview TTS call — absent means preview is disabled. */
  projectId?: string;
  masterCharacters?: MasterCharacterDocument[];
  customTemplates?: CustomMannequinTemplate[];
  styleReferenceBase64?: string;
  customApiKey?: string;
  isDetectingModes: Record<string, boolean>;
  isPromoting: Record<string, boolean>;
  disabled?: boolean;

  onUpdateField: (characterId: string, field: keyof Character, value: string | boolean) => void;
  /** Picks (or resets to "auto") a character's voice — also syncs to the series
   * master when linked, so the voice persists across stories. Falls back to
   * onUpdateField when absent. */
  onSetVoice?: (characterId: string, voiceId: string) => void;
  onGenerateMasterSheet: (characterId: string, options?: GenerateMasterSheetOptions) => void;
  onGenerateProfile: (characterId: string) => void;
  onEditProfile: (characterId: string, editedImageBase64: string) => void;
  onDeleteCharacter: (characterId: string) => void;
  onSetReferenceImages: (characterId: string, images: string[]) => void;
  onSetTemplateImages: (characterId: string, paths: string[]) => void;
  onLinkMasterCharacter?: (characterId: string, masterCharacterId: string) => void;
  onPromoteToSeriesMaster?: (characterId: string) => void;

  onGenerateMode: (characterId: string, modeId: string) => void;
  onDeleteMode: (characterId: string, modeId: string) => void;
  onUpdateMode: (characterId: string, modeId: string, updates: Partial<Mode>) => void;
  onAddMode: (characterId: string, mode: Omit<Mode, "id" | "imageBase64" | "imageUrl" | "isGenerating">) => void;
  onDetectModes: (characterId: string) => void;
}

/** Explicit key maps — a template-literal key would defeat the `TranslationKey` type check. */
const LONG_FIELD_KEYS: Array<[keyof Character, TranslationKey]> = [
  ["traits", "charsheet_field_traits"],
  ["appearance", "charsheet_appearance"],
  ["clothing", "charsheet_clothing"],
  ["personality", "charsheet_personality"],
  ["backgroundStory", "charsheet_background_story"],
];

const SHORT_FIELD_KEYS: Array<[keyof Character, TranslationKey]> = [
  ["age", "charsheet_field_age"],
  ["gender", "charsheet_field_gender"],
];

const ROLE_OPTION_KEYS: Array<[string, TranslationKey]> = [
  ["unknown", "charsheet_role_unknown"],
  ["protagonist", "charsheet_role_protagonist"],
  ["antagonist", "charsheet_role_antagonist"],
  ["supporting", "charsheet_role_supporting"],
  ["minor", "charsheet_role_minor"],
];

const imageSrc = (base64?: string, url?: string): string | null => {
  if (url) return url;
  if (!base64) return null;
  return base64.startsWith("data:") ? base64 : `data:image/webp;base64,${base64}`;
};

const masterSheetSrc = (character: Character) =>
  imageSrc(
    character.masterSheetImageBase64 || character.imageBase64,
    character.masterSheetImageUrl || character.imageUrl
  );

const profileSrc = (character: Character) =>
  imageSrc(character.profileImageBase64, character.profileImageUrl);

/** Download through the image proxy so cross-origin S3/CloudFront URLs don't trip CORS. */
async function downloadImage(url: string, name: string) {
  const safeName = name.replace(/[^a-zA-Z0-9\s_-]/g, "").replace(/\s+/g, "_");
  try {
    if (url.startsWith("data:")) {
      const link = document.createElement("a");
      link.href = url;
      link.download = `${safeName}.png`;
      link.click();
      return;
    }
    const response = await fetch(`/api/image-proxy?url=${encodeURIComponent(url.split("?")[0])}`);
    if (!response.ok) throw new Error(`Proxy failed: ${response.status}`);
    const data = await response.json();
    const contentType = data.contentType || "image/png";
    const bytes = Uint8Array.from(atob(data.base64), (c) => c.charCodeAt(0));
    const blobUrl = URL.createObjectURL(new Blob([bytes], { type: contentType }));
    const link = document.createElement("a");
    link.href = blobUrl;
    link.download = `${safeName}.${contentType.includes("jpeg") ? "jpg" : "png"}`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(blobUrl);
  } catch (error) {
    console.error("Failed to download image:", error);
    window.open(url, "_blank");
  }
}

export const CharacterCardList: React.FC<CharacterCardListProps> = ({
  characters,
  genre,
  styleKeyword,
  characterBasePrompt,
  seriesId,
  projectId,
  masterCharacters,
  customTemplates,
  styleReferenceBase64,
  customApiKey,
  isDetectingModes,
  isPromoting,
  disabled = false,
  onUpdateField,
  onSetVoice,
  onGenerateMasterSheet,
  onGenerateProfile,
  onEditProfile,
  onDeleteCharacter,
  onSetReferenceImages,
  onSetTemplateImages,
  onLinkMasterCharacter,
  onPromoteToSeriesMaster,
  onGenerateMode,
  onDeleteMode,
  onUpdateMode,
  onAddMode,
  onDetectModes,
}) => {
  const { t } = useLanguage();
  // Protagonist first, then the rest; each character is immediately followed by its modes.
  const rows = useMemo<Row[]>(() => {
    const ordered = [...characters].sort((a, b) => {
      const rank = (c: Character) => (c.isProtagonist ? 0 : 1);
      return rank(a) - rank(b);
    });
    return ordered.flatMap<Row>((character) => [
      { kind: "character", key: character.id, character },
      ...character.modes.map<Row>((mode) => ({
        kind: "mode",
        key: `${character.id}:${mode.id}`,
        character,
        mode,
      })),
    ]);
  }, [characters]);

  // Editable prompt per row. Character rows seed from the stored master-sheet prompt,
  // falling back to what generation would build from the current fields; mode rows
  // seed from the mode's own prompt.
  const [prompts, setPrompts] = useState<Record<string, string>>({});
  useEffect(() => {
    setPrompts((prev) => {
      const next = { ...prev };
      let changed = false;
      const live = new Set(rows.map((r) => r.key));
      for (const row of rows) {
        if (next[row.key] !== undefined) continue;
        next[row.key] =
          row.kind === "character"
            ? row.character.masterSheetPrompt ||
              row.character.imagePrompt ||
              buildMasterSheetDetails(row.character, { characterBasePrompt, genre, styleKeyword })
            : row.mode.prompt;
        changed = true;
      }
      for (const key of Object.keys(next)) {
        if (live.has(key)) continue;
        delete next[key];
        changed = true;
      }
      return changed ? next : prev;
    });
  }, [rows, characterBasePrompt, genre, styleKeyword]);

  // Template picks per character. Seeded from persisted picks, else from the
  // role/age/gender suggestion heuristic — same rule as PropListView.
  const [templates, setTemplates] = useState<Record<string, string[]>>({});
  useEffect(() => {
    setTemplates((prev) => {
      const next = { ...prev };
      let changed = false;
      for (const character of characters) {
        if (next[character.id] !== undefined) continue;
        next[character.id] = character.templateImages?.length
          ? character.templateImages
          : getSuggestedTemplates({
              gender: character.gender,
              role: character.role,
              age: character.age,
              name: character.name,
              description: character.appearance,
            }).slice(0, 2);
        changed = true;
      }
      return changed ? next : prev;
    });
  }, [characters]);

  const setTemplatesFor = useCallback(
    (characterId: string, paths: string[]) => {
      setTemplates((prev) => ({ ...prev, [characterId]: paths }));
      onSetTemplateImages(characterId, paths);
    },
    [onSetTemplateImages]
  );

  const [advancedOpen, setAdvancedOpen] = useState<Set<string>>(new Set());
  const toggleAdvanced = (key: string) =>
    setAdvancedOpen((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [draftName, setDraftName] = useState("");

  const [templateModalCharacterId, setTemplateModalCharacterId] = useState<string | null>(null);
  const templateModalCharacter = characters.find((c) => c.id === templateModalCharacterId);

  const [profileEditCharacterId, setProfileEditCharacterId] = useState<string | null>(null);
  const profileEditCharacter = characters.find((c) => c.id === profileEditCharacterId);
  const profileEditSrc = profileEditCharacter ? profileSrc(profileEditCharacter) : null;

  const [addModeFor, setAddModeFor] = useState<string | null>(null);
  const [newModeName, setNewModeName] = useState("");
  const [newModeDescription, setNewModeDescription] = useState("");

  const fileInputs = useRef<Record<string, HTMLInputElement | null>>({});

  const handleUploadReferences = useCallback(
    (character: Character, event: React.ChangeEvent<HTMLInputElement>) => {
      const files = event.target.files;
      if (!files || files.length === 0) return;
      Promise.all(
        Array.from(files).map(
          (file) =>
            new Promise<string>((resolve) => {
              const reader = new FileReader();
              reader.onload = (e) => resolve(e.target?.result as string);
              reader.readAsDataURL(file);
            })
        )
      ).then((dataUrls) => {
        onSetReferenceImages(character.id, [...(character.referenceImages || []), ...dataUrls]);
      });
      event.target.value = "";
    },
    [onSetReferenceImages]
  );

  const submitAddMode = (character: Character) => {
    if (!newModeName.trim() || !newModeDescription.trim()) return;
    onAddMode(character.id, {
      name: `${character.name}-${newModeName.trim()}`,
      description: newModeDescription.trim(),
      prompt: `${character.name} in ${newModeDescription.trim()}. Full body view and close-up view.`,
    });
    setNewModeName("");
    setNewModeDescription("");
    setAddModeFor(null);
  };

  if (characters.length === 0) {
    return (
      <div className="text-center py-12 text-gray-400 dark:text-gray-500">
        <UserIcon className="w-12 h-12 mx-auto mb-3 opacity-50" />
        <p className="text-sm">{t("charsheet_no_characters")}</p>
        <p className="text-xs mt-1">{t("charsheet_no_characters_hint")}</p>
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {rows.map((row) => {
        const { character } = row;
        const isMode = row.kind === "mode";
        const mode = row.kind === "mode" ? row.mode : null;

        const src = isMode ? imageSrc(mode!.imageBase64, mode!.imageUrl) : masterSheetSrc(character);
        const baseSheet = masterSheetSrc(character);
        const charProfile = profileSrc(character);
        const isGenerating = isMode
          ? mode!.isGenerating
          : character.masterSheetIsGenerating || character.isGenerating;
        const displayName = isMode ? mode!.name : character.name;
        const templatePicks = templates[character.id] || [];
        const blocked = isMode ? !baseSheet : !charProfile;

        return (
          <div
            key={row.key}
            className={`bg-gray-800 border rounded-lg p-3 flex flex-col md:flex-row gap-4 shadow-sm ${
              isMode ? "border-gray-700/60 md:ml-6" : "border-gray-700"
            }`}
          >
            {/* Left column — generated image + generate button */}
            <div className="w-full md:w-2/5 shrink-0">
              <div className="relative w-full aspect-[16/9] bg-black/50 border border-gray-900 rounded flex items-center justify-center overflow-hidden">
                {isGenerating ? (
                  <Loader2 className="w-10 h-10 text-[#619CD1] animate-spin" />
                ) : src ? (
                  <img src={src} alt={displayName} className="w-full h-full object-contain" />
                ) : null}

                {!isGenerating && (
                  <button
                    onClick={() =>
                      isMode
                        ? onGenerateMode(character.id, mode!.id)
                        : onGenerateMasterSheet(character.id, {
                            force: character.identitySheetSource === "series",
                            promptOverride: prompts[row.key],
                            templateImages: templatePicks,
                          })
                    }
                    disabled={disabled || blocked}
                    title={
                      blocked
                        ? isMode
                          ? t("charsheet_generate_sheet_first")
                          : t("charsheet_generate_profile_first")
                        : undefined
                    }
                    className={`absolute px-8 py-2.5 rounded-full text-white text-sm font-bold transition-colors disabled:bg-gray-700 disabled:cursor-not-allowed ${
                      src ? "bottom-3 bg-[#619CD1]/90 hover:bg-[#4A84BA]" : "bg-[#619CD1] hover:bg-[#4A84BA]"
                    }`}
                  >
                    {src ? t("charsheet_regenerate") : t("charsheet_generate_character")}
                  </button>
                )}

                {!isMode && character.masterCharacterId && baseSheet && (
                  <span
                    className={`absolute top-2 left-2 px-2 py-0.5 text-[10px] font-medium rounded ${
                      character.identitySheetSource === "series"
                        ? "bg-green-600/90 text-white"
                        : "bg-gray-600/90 text-white"
                    }`}
                  >
                    {character.identitySheetSource === "series"
                      ? t("charsheet_badge_series")
                      : t("charsheet_badge_local")}
                  </span>
                )}
              </div>
            </div>

            {/* Right column — identity, references, prompt */}
            <div className="flex-1 min-w-0 flex flex-col gap-2">
              {/* Title row */}
              <div className="flex items-start justify-between gap-2">
                {editingKey === row.key ? (
                  <div className="flex items-center gap-1.5 flex-1">
                    <input
                      value={draftName}
                      onChange={(e) => setDraftName(e.target.value)}
                      autoFocus
                      onKeyDown={(e) => {
                        if (e.key === "Escape") setEditingKey(null);
                        if (e.key !== "Enter") return;
                        if (isMode) onUpdateMode(character.id, mode!.id, { name: draftName });
                        else onUpdateField(character.id, "name", draftName);
                        setEditingKey(null);
                      }}
                      className="flex-1 px-2 py-0.5 bg-black/60 border border-[#619CD1] rounded text-sm font-bold text-gray-100 focus:outline-none"
                    />
                    <button
                      onClick={() => {
                        if (isMode) onUpdateMode(character.id, mode!.id, { name: draftName });
                        else onUpdateField(character.id, "name", draftName);
                        setEditingKey(null);
                      }}
                      className="px-2 py-1 bg-[#619CD1] hover:bg-[#4A84BA] text-white text-[9px] font-bold rounded"
                    >
                      {t("charsheet_save")}
                    </button>
                    <button
                      onClick={() => setEditingKey(null)}
                      className="px-2 py-1 bg-gray-700 hover:bg-gray-600 text-white text-[9px] font-bold rounded"
                    >
                      ✕
                    </button>
                  </div>
                ) : (
                  <h3 className="text-base font-bold text-gray-100 flex items-center gap-2 min-w-0">
                    {character.isProtagonist && <span className="text-yellow-400 leading-none">★</span>}
                    <span className="truncate">{displayName}</span>
                    <button
                      onClick={() => {
                        setEditingKey(row.key);
                        setDraftName(displayName);
                      }}
                      className="p-0.5 text-gray-500 hover:text-[#619CD1] transition-colors shrink-0"
                      title={t("charsheet_edit_name")}
                    >
                      <Pencil className="w-3.5 h-3.5" />
                    </button>
                  </h3>
                )}

                <div className="flex items-center gap-1 shrink-0">
                  {src && (
                    <button
                      onClick={() => downloadImage(src, displayName)}
                      className="p-1.5 rounded bg-gray-700 hover:bg-gray-600 text-gray-200"
                      title={t("charsheet_download")}
                    >
                      <Download className="w-3.5 h-3.5" />
                    </button>
                  )}
                  <button
                    onClick={() => {
                      if (isMode) {
                        if (
                          confirm(
                            `${t("charsheet_confirm_delete_mode_prefix")}"${mode!.name}"${t("charsheet_confirm_delete_mode_suffix")}`
                          )
                        ) {
                          onDeleteMode(character.id, mode!.id);
                        }
                      } else if (
                        confirm(
                          `${t("charsheet_confirm_delete_character_prefix")}"${character.name}"${t("charsheet_confirm_delete_character_suffix")}`
                        )
                      ) {
                        onDeleteCharacter(character.id);
                      }
                    }}
                    className="p-1.5 rounded bg-red-900/40 hover:bg-red-900/70 text-red-400"
                    title={isMode ? t("charsheet_delete_mode") : t("charsheet_delete_character")}
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              {/* Attribute chips — modes inherit their base character's */}
              <div className="flex flex-wrap gap-x-4 gap-y-1 bg-black/40 rounded px-3 py-2 text-[10px] text-gray-400">
                <span>
                  {t("charsheet_field_role")}: <b className="text-gray-200">{character.role || "—"}</b>
                </span>
                <span>
                  {t("charsheet_field_age")}: <b className="text-gray-200">{character.age || "—"}</b>
                </span>
                <span>
                  {t("charsheet_field_gender")}: <b className="text-gray-200">{character.gender || "—"}</b>
                </span>
                <span>
                  {t("charsheet_personality")}: <b className="text-gray-200">{character.personality || "—"}</b>
                </span>
              </div>

              {isMode ? (
                <div className="bg-[#619CD1]/5 border border-[#619CD1]/30 rounded px-2 py-1.5 text-[9px] text-[#619CD1]/80 flex items-center gap-2">
                  <b>{t("charsheet_based_on")}</b> {character.name}
                  {baseSheet ? (
                    <span className="text-green-500 font-bold">✓ {t("charsheet_sheet_linked")}</span>
                  ) : (
                    <span className="text-yellow-600 italic">{t("charsheet_no_sheet_yet")}</span>
                  )}
                </div>
              ) : (
                <>
                  {/* Template Reference + reference images */}
                  <div className="flex items-center gap-3 flex-wrap">
                    <button
                      onClick={() =>
                        templatePicks.length > 0
                          ? setTemplatesFor(character.id, [])
                          : setTemplateModalCharacterId(character.id)
                      }
                      className="flex items-center gap-2 px-2 py-1 rounded hover:bg-gray-700/40 transition-colors"
                      title={t("charsheet_template_reference_title")}
                    >
                      <span
                        className={`w-3.5 h-3.5 rounded-sm border transition-colors ${
                          templatePicks.length > 0 ? "bg-gray-200 border-gray-200" : "bg-transparent border-gray-500"
                        }`}
                      />
                      <span className="text-[11px] font-bold text-gray-200">{t("charsheet_template_reference")}</span>
                    </button>
                    {templatePicks.length > 0 && (
                      <button
                        onClick={() => setTemplateModalCharacterId(character.id)}
                        className="text-[10px] text-gray-400 hover:text-gray-200"
                      >
                        ({templatePicks.length}/2 — {t("charsheet_template_change")})
                      </button>
                    )}
                    <button
                      onClick={() => fileInputs.current[character.id]?.click()}
                      className="flex items-center gap-1 px-2 py-1 bg-gray-700 hover:bg-gray-600 text-white text-[10px] font-bold rounded"
                      title={t("charsheet_upload_reference_title")}
                    >
                      <Plus className="w-3 h-3" />
                      {t("charsheet_reference_image_btn")}
                    </button>
                    <input
                      type="file"
                      multiple
                      accept="image/*"
                      className="hidden"
                      ref={(el) => {
                        fileInputs.current[character.id] = el;
                      }}
                      onChange={(e) => handleUploadReferences(character, e)}
                    />
                  </div>

                  {(character.referenceImages?.length || 0) > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {character.referenceImages!.map((ref, idx) => (
                        <div key={idx} className="relative group w-16 h-16 rounded border border-gray-700 overflow-hidden">
                          <img
                            src={ref}
                            alt={`${t("charsheet_reference_alt")} ${idx + 1}`}
                            className="w-full h-full object-cover"
                          />
                          <button
                            onClick={() =>
                              onSetReferenceImages(
                                character.id,
                                (character.referenceImages || []).filter((_, i) => i !== idx)
                              )
                            }
                            className="absolute top-0 right-0 p-0.5 bg-red-900/80 text-white text-[9px] leading-none rounded-bl opacity-0 group-hover:opacity-100 transition-opacity"
                            aria-label={`${t("charsheet_remove_reference")} ${idx + 1}`}
                          >
                            ✕
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </>
              )}

              {/* Prompt */}
              <div className="space-y-1">
                <label className="text-[8px] font-black text-gray-500 uppercase tracking-widest block">
                  {isMode ? t("charsheet_mode_prompt") : t("charsheet_character_design_prompt")}
                </label>
                <textarea
                  value={prompts[row.key] ?? ""}
                  onChange={(e) => setPrompts((prev) => ({ ...prev, [row.key]: e.target.value }))}
                  onBlur={() => {
                    if (isMode) onUpdateMode(character.id, mode!.id, { prompt: prompts[row.key] ?? "" });
                  }}
                  rows={3}
                  className="w-full p-2 bg-black/40 border border-gray-700 rounded text-[10px] font-mono text-gray-300 focus:ring-1 focus:ring-[#619CD1] outline-none resize-none"
                />
              </div>

              {blocked && (
                <p className="text-[10px] text-yellow-500">
                  {isMode ? t("charsheet_blocked_mode_hint") : t("charsheet_blocked_char_hint")}
                </p>
              )}

              {/* Advanced settings — character rows only */}
              {!isMode && (
                <div className="border border-gray-700/50 rounded">
                  <button
                    onClick={() => toggleAdvanced(row.key)}
                    className="w-full flex items-center justify-between px-2 py-1 hover:bg-gray-800/40 rounded"
                  >
                    <span className="text-[8px] font-black text-gray-500 uppercase tracking-widest">
                      {t("charsheet_advanced_settings")}
                    </span>
                    <span className={`text-gray-500 text-[9px] transition-transform ${advancedOpen.has(row.key) ? "rotate-180" : ""}`}>
                      ▼
                    </span>
                  </button>

                  {advancedOpen.has(row.key) && (
                    <div className="px-2 pb-2 pt-1 space-y-3">
                      {/* Profile image (1:1) — the identity anchor for the design sheet */}
                      <div className="flex gap-3">
                        <div className="relative w-24 h-24 shrink-0 bg-black/50 border border-gray-700 rounded overflow-hidden flex items-center justify-center">
                          {character.profileIsGenerating ? (
                            <Loader2 className="w-5 h-5 text-[#619CD1] animate-spin" />
                          ) : charProfile ? (
                            <img
                              src={charProfile}
                              alt={`${character.name} ${t("charsheet_profile_alt")}`}
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            <span className="text-[8px] text-gray-600 uppercase">{t("charsheet_no_profile")}</span>
                          )}
                        </div>
                        <div className="flex flex-col gap-1.5">
                          <span className="text-[8px] font-black text-gray-500 uppercase tracking-widest">
                            {t("charsheet_profile_image_label")}
                          </span>
                          <div className="flex gap-1.5 flex-wrap">
                            <button
                              onClick={() => onGenerateProfile(character.id)}
                              disabled={disabled || character.profileIsGenerating}
                              className="px-2 py-1 bg-[#619CD1] hover:bg-[#4A84BA] disabled:opacity-50 text-white text-[10px] font-bold rounded"
                            >
                              {character.profileIsGenerating
                                ? t("charsheet_generating_short")
                                : charProfile
                                ? t("charsheet_regenerate_profile")
                                : t("charsheet_generate_profile")}
                            </button>
                            {charProfile && (
                              <button
                                onClick={() => setProfileEditCharacterId(character.id)}
                                className="px-2 py-1 bg-gray-700 hover:bg-gray-600 text-white text-[10px] font-bold rounded"
                              >
                                {t("charsheet_edit")}
                              </button>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* Series linking (#551) */}
                      {seriesId && onLinkMasterCharacter && (
                        <div className="space-y-1">
                          <span className="text-[8px] font-black text-indigo-400 uppercase tracking-widest block">
                            {t("charsheet_character_master")}
                          </span>
                          <select
                            value={character.masterCharacterId || ""}
                            onChange={(e) => onLinkMasterCharacter(character.id, e.target.value)}
                            className="w-full h-8 bg-slate-900 border border-indigo-800/50 rounded text-[10px] text-gray-200 px-2 [color-scheme:dark]"
                          >
                            <option value="">{t("charsheet_not_linked")}</option>
                            {(masterCharacters || []).map((master) => (
                              <option key={master.id} value={master.id}>
                                {master.name} ({master.id})
                              </option>
                            ))}
                          </select>
                          {character.masterCharacterId &&
                            character.identitySheetSource !== "series" &&
                            baseSheet &&
                            onPromoteToSeriesMaster && (
                              <button
                                onClick={() => onPromoteToSeriesMaster(character.id)}
                                disabled={isPromoting[character.id]}
                                className="px-2 py-1 bg-green-700 hover:bg-green-600 disabled:opacity-50 text-white text-[10px] font-bold rounded"
                              >
                                {isPromoting[character.id]
                                  ? t("charsheet_promoting")
                                  : t("charsheet_promote_to_series")}
                              </button>
                            )}
                        </div>
                      )}

                      {/* Long-form fields */}
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                        {LONG_FIELD_KEYS.map(([field, labelKey]) => (
                          <div key={String(field)}>
                            <label className="text-[8px] font-black text-gray-500 uppercase tracking-widest block mb-0.5">
                              {t(labelKey)}
                            </label>
                            <textarea
                              value={(character[field] as string) || ""}
                              onChange={(e) => onUpdateField(character.id, field, e.target.value)}
                              rows={2}
                              className="w-full p-1.5 bg-black/40 border border-gray-700 rounded text-[10px] text-gray-300 focus:ring-1 focus:ring-[#619CD1] outline-none resize-none"
                            />
                          </div>
                        ))}
                        <div className="grid grid-cols-3 gap-2 md:col-span-2">
                          {SHORT_FIELD_KEYS.map(([field, labelKey]) => (
                            <div key={String(field)}>
                              <label className="text-[8px] font-black text-gray-500 uppercase tracking-widest block mb-0.5">
                                {t(labelKey)}
                              </label>
                              <input
                                value={(character[field] as string) || ""}
                                onChange={(e) => onUpdateField(character.id, field, e.target.value)}
                                className="w-full px-2 py-1 bg-black/40 border border-gray-700 rounded text-[10px] text-gray-300 focus:ring-1 focus:ring-[#619CD1] outline-none"
                              />
                            </div>
                          ))}
                          <div>
                            <label className="text-[8px] font-black text-gray-500 uppercase tracking-widest block mb-0.5">
                              {t("charsheet_field_role")}
                            </label>
                            <select
                              value={character.role}
                              onChange={(e) => onUpdateField(character.id, "role", e.target.value)}
                              className="w-full h-[26px] bg-black/40 border border-gray-700 rounded text-[10px] text-gray-300 px-1 [color-scheme:dark]"
                            >
                              {ROLE_OPTION_KEYS.map(([value, labelKey]) => (
                                <option key={value} value={value}>
                                  {t(labelKey)}
                                </option>
                              ))}
                            </select>
                          </div>
                          <label className="flex items-center gap-2 md:col-span-3 text-[10px] text-gray-300">
                            <input
                              type="checkbox"
                              checked={character.isProtagonist}
                              onChange={(e) => onUpdateField(character.id, "isProtagonist", e.target.checked)}
                              className="w-3.5 h-3.5"
                            />
                            {t("charsheet_role_protagonist")}
                          </label>
                        </div>
                      </div>

                      {/* Voice (ElevenLabs) */}
                      <VoiceSection
                        characterId={character.id}
                        voiceId={character.voiceId}
                        projectId={projectId}
                        onSelect={(v) =>
                          onSetVoice ? onSetVoice(character.id, v) : onUpdateField(character.id, "voiceId", v)
                        }
                      />

                      {/* Mode controls */}
                      <div className="flex items-center gap-2 flex-wrap pt-1 border-t border-gray-700/50">
                        <span className="text-[8px] font-black text-gray-500 uppercase tracking-widest">
                          {t("charsheet_modes_label")} ({character.modes.length})
                        </span>
                        <button
                          onClick={() => onDetectModes(character.id)}
                          disabled={isDetectingModes[character.id]}
                          className="flex items-center gap-1 px-2 py-1 bg-gray-700 hover:bg-gray-600 disabled:opacity-50 text-white text-[10px] font-bold rounded"
                        >
                          {isDetectingModes[character.id] ? (
                            <Loader2 className="w-3 h-3 animate-spin" />
                          ) : (
                            <Search className="w-3 h-3" />
                          )}
                          {t("charsheet_detect_from_text")}
                        </button>
                        <button
                          onClick={() => setAddModeFor(addModeFor === character.id ? null : character.id)}
                          className="flex items-center gap-1 px-2 py-1 bg-[#619CD1] hover:bg-[#4A84BA] text-white text-[10px] font-bold rounded"
                        >
                          <Plus className="w-3 h-3" />
                          {t("charsheet_add_mode")}
                        </button>
                      </div>

                      {addModeFor === character.id && (
                        <div className="space-y-2 bg-black/30 rounded p-2">
                          <input
                            value={newModeName}
                            onChange={(e) => setNewModeName(e.target.value)}
                            placeholder={t("charsheet_mode_name_placeholder")}
                            className="w-full px-2 py-1 bg-black/40 border border-gray-700 rounded text-[10px] text-gray-200 outline-none"
                          />
                          <textarea
                            value={newModeDescription}
                            onChange={(e) => setNewModeDescription(e.target.value)}
                            placeholder={t("charsheet_mode_desc_placeholder")}
                            rows={2}
                            className="w-full px-2 py-1 bg-black/40 border border-gray-700 rounded text-[10px] text-gray-200 outline-none resize-none"
                          />
                          <div className="flex justify-end gap-2">
                            <button
                              onClick={() => setAddModeFor(null)}
                              className="px-2 py-1 text-[10px] text-gray-400 hover:text-gray-200"
                            >
                              {t("charsheet_cancel")}
                            </button>
                            <button
                              onClick={() => submitAddMode(character)}
                              disabled={!newModeName.trim() || !newModeDescription.trim()}
                              className="px-2 py-1 bg-[#619CD1] hover:bg-[#4A84BA] disabled:opacity-50 text-white text-[10px] font-bold rounded"
                            >
                              {t("charsheet_add")}
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          </div>
        );
      })}

      {/* Template Images dialog (#595), reused from PropDesigner */}
      <TemplateImageModal
        isOpen={templateModalCharacterId !== null}
        onClose={() => setTemplateModalCharacterId(null)}
        prop={templateModalCharacter}
        imageUrl={templateModalCharacter ? masterSheetSrc(templateModalCharacter) : null}
        selectedPaths={templates[templateModalCharacterId || ""] || []}
        onSelectionChange={(paths) => {
          if (templateModalCharacterId) setTemplatesFor(templateModalCharacterId, paths);
        }}
        customTemplates={customTemplates}
        promptValue={templateModalCharacterId ? prompts[templateModalCharacterId] ?? "" : ""}
        onPromptChange={(value) => {
          if (templateModalCharacterId)
            setPrompts((prev) => ({ ...prev, [templateModalCharacterId]: value }));
        }}
        onGenerate={() => {
          if (!templateModalCharacterId || !templateModalCharacter) return;
          onGenerateMasterSheet(templateModalCharacterId, {
            force: templateModalCharacter.identitySheetSource === "series",
            promptOverride: prompts[templateModalCharacterId],
            templateImages: templates[templateModalCharacterId] || [],
          });
        }}
        isGenerating={Boolean(
          templateModalCharacter &&
            (templateModalCharacter.masterSheetIsGenerating || templateModalCharacter.isGenerating)
        )}
      />

      {/* Profile edit (mask inpainting) */}
      {profileEditCharacter && profileEditSrc && (
        <ProfileEditModal
          isOpen
          onClose={() => setProfileEditCharacterId(null)}
          originalImage={profileEditSrc}
          characterName={profileEditCharacter.name}
          onSave={(editedImageBase64) => {
            onEditProfile(profileEditCharacter.id, editedImageBase64);
            setProfileEditCharacterId(null);
          }}
          styleReferenceBase64={styleReferenceBase64}
          customApiKey={customApiKey}
        />
      )}
    </div>
  );
};

export default CharacterCardList;
