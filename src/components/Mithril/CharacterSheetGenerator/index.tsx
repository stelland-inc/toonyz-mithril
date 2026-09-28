"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useMithril } from "../MithrilContext";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import type { TranslationKey, Translate } from "@/lib/i18n";
import {
  getChapter,
  updateCharacterImage,
  saveCharacterSheetSettings,
  saveCharacter,
  updateCharacter,
  updateCharacterProfileImage,
  updateCharacterMasterSheetImage,
  saveMode,
  updateMode as updateFirestoreMode,
  updateModeImage,
  deleteMode as deleteFirestoreMode,
  deleteCharacter as deleteFirestoreCharacter,
  saveStyleSlots as saveFirestoreStyleSlots,
  recordPromptProvenance,
  getMasterCharacters,
  getIdentitySheet,
  promoteSheetToMaster,
  setMasterCharacterVoice,
} from "../services/firestore";
import type { MasterCharacterDocument } from "../services/firestore/types";
import {
  uploadCharacterImage,
  uploadCharacterProfileImage,
  uploadCharacterMasterSheetImage,
  uploadCharacterModeImage,
  uploadStyleSlotImage,
} from "../services/s3";
import type { Character, CharacterSheetResultMetadata, Mode, StyleSlot } from "./types";
import { migrateCharacter } from "./types";
import {
  Sparkles,
  FileDown,
  FileUp,
  Trash2,
  Save,
  UserPlus,
  ChevronDown,
} from "lucide-react";
import { Button } from "@/components/shadcnUI/Button";
import { Card } from "@/components/shadcnUI/Card";
import { StyleSlots, createEmptyStyleSlots } from "./StyleSlots";
import { CharacterCardList, type GenerateMasterSheetOptions } from "./CharacterCardList";
import { buildMasterSheetDetails, buildProfilePrompt } from "./prompts";
import {
  getCustomMannequinTemplates,
  type CustomMannequinTemplate,
} from "../services/firestore/mannequinTemplates";
import { isMockPipelineEnabled, mockDelay, MOCK_IMAGE_URL } from "../Studio/mockPipeline";
import { useElapsed, useRotatingLabel } from "../Studio/useShimmerStatus";

const Loader: React.FC<{ label: React.ReactNode }> = ({ label }) => (
  <div className="flex flex-col items-center justify-center space-y-4 py-8">
    <div className="animate-spin rounded-full h-12 w-12 border-t-4 border-b-4 border-[#619CD1]"></div>
    <p className="text-sm text-gray-500 dark:text-gray-400">{label}</p>
  </div>
);

/** Shimmering, rotating status text for the "Analyze Text" loading state — mirrors
 *  the PropDesigner Detect All treatment (see PropDesigner/index.tsx's
 *  DetectAllStatusText) so a long analyze pass reads the same way across the
 *  character/prop design screens. Brand blue rather than white so it stays
 *  legible on both the light and dark Loader background. Mounted only while
 *  analysis is running, so useElapsed/useRotatingLabel naturally reset on each
 *  fresh run. */
function AnalyzingStatusText({ labels }: { labels: string[] }) {
  const elapsed = useElapsed();
  const shownLabel = useRotatingLabel(labels);
  return (
    <span className="inline-flex items-center gap-1.5">
      <style>{`
        @keyframes charsheet-shimmer-text {
          0% { background-position: 200% 0; }
          100% { background-position: -200% 0; }
        }
        @keyframes charsheet-label-fade-in {
          from { opacity: 0; transform: translateY(2px); }
          to { opacity: 1; transform: translateY(0); }
        }
      `}</style>
      <span
        key={shownLabel}
        className="bg-clip-text text-transparent"
        style={{
          backgroundImage:
            "linear-gradient(90deg, rgba(97,156,209,0.4) 35%, rgba(97,156,209,1) 50%, rgba(97,156,209,0.4) 65%)",
          backgroundSize: "200% 100%",
          animation: "charsheet-shimmer-text 1.6s linear infinite, charsheet-label-fade-in 300ms ease-out",
        }}
      >
        {shownLabel}
      </span>
      <span className="font-mono text-[10px] text-gray-400 dark:text-gray-500 tabular-nums">{elapsed}</span>
    </span>
  );
}

// JSON Export/Import types
interface CharacterSheetExport {
  version: string;
  exportedAt: string;
  genre: string;
  styleKeyword: string;
  characterBasePrompt: string;
  styleSlots: StyleSlot[];
  activeStyleIndex: number | null;
  characters: Character[];
}

// JSON Export function
const exportToJSON = (
  characters: Character[],
  genre: string,
  styleKeyword: string,
  characterBasePrompt: string,
  styleSlots: StyleSlot[],
  activeStyleIndex: number | null
): void => {
  const exportData: CharacterSheetExport = {
    version: "1.0",
    exportedAt: new Date().toISOString(),
    genre,
    styleKeyword,
    characterBasePrompt,
    styleSlots,
    activeStyleIndex,
    characters,
  };

  const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `character-sheet-${new Date().getTime()}.json`;
  link.click();
  URL.revokeObjectURL(url);
};

// JSON Import function
const importFromJSON = (
  file: File,
  onSuccess: (data: CharacterSheetExport) => void,
  onError: (error: string) => void,
  t: Translate
): void => {
  const reader = new FileReader();
  reader.onload = (e) => {
    try {
      const parsed = JSON.parse(e.target?.result as string) as CharacterSheetExport;

      // Validate basic structure
      if (!parsed.characters || !Array.isArray(parsed.characters)) {
        throw new Error(t("charsheet_error_invalid_json"));
      }

      // Ensure backwards compatibility with defaults
      const safeData: CharacterSheetExport = {
        version: parsed.version || "1.0",
        exportedAt: parsed.exportedAt || new Date().toISOString(),
        genre: parsed.genre || "fantasy",
        styleKeyword: parsed.styleKeyword || "2020 Japanese Anime Style, Pastel Color",
        characterBasePrompt: parsed.characterBasePrompt || "An anime-style full-body illustration",
        styleSlots: parsed.styleSlots || createEmptyStyleSlots(),
        activeStyleIndex: parsed.activeStyleIndex ?? null,
        characters: parsed.characters.map(migrateCharacter),
      };

      onSuccess(safeData);
    } catch (err) {
      onError(err instanceof Error ? err.message : t("charsheet_error_invalid_json_file"));
    }
  };
  reader.onerror = () => onError(t("charsheet_error_read_file_failed"));
  reader.readAsText(file);
};

// Genre options for the selector. Labels are explicit keys, never a template literal —
// a dynamic key would defeat the `TranslationKey` type check.
const GENRE_OPTIONS: Array<{ value: string; labelKey: TranslationKey }> = [
  { value: "fantasy", labelKey: "charsheet_genre_fantasy" },
  { value: "sci-fi", labelKey: "charsheet_genre_scifi" },
  { value: "romance", labelKey: "charsheet_genre_romance" },
  { value: "action", labelKey: "charsheet_genre_action" },
  { value: "slice-of-life", labelKey: "charsheet_genre_slice_of_life" },
  { value: "horror", labelKey: "charsheet_genre_horror" },
  { value: "mystery", labelKey: "charsheet_genre_mystery" },
  { value: "isekai", labelKey: "charsheet_genre_isekai" },
];

/**
 * Helper to get base64 from an image source (URL or base64)
 * If it's already base64, returns it. If it's a URL, uses server proxy to fetch.
 */
const getBase64FromImageSrc = async (src: string | undefined): Promise<string | undefined> => {
  if (!src) return undefined;

  // If it's already base64 (not a URL), return as-is
  if (!src.startsWith("http://") && !src.startsWith("https://")) {
    // Remove data:image prefix if present
    if (src.startsWith("data:")) {
      return src.split(",")[1];
    }
    return src;
  }

  // It's a URL - use server-side proxy to avoid CORS issues
  try {
    // Remove cache-busting query params for the proxy request
    const cleanUrl = src.split("?")[0];
    const proxyUrl = `/api/image-proxy?url=${encodeURIComponent(cleanUrl)}`;

    const response = await fetch(proxyUrl);
    if (!response.ok) {
      const error = await response.json();
      throw new Error(error.error || "Failed to fetch image via proxy");
    }

    const data = await response.json();
    return data.base64;
  } catch (error) {
    console.error("Failed to fetch image for base64 conversion:", error);
    return undefined;
  }
};

export default function CharacterSheetGenerator() {
  const { setStageResult, characterSheetGenerator, startCharacterSheetAnalysis, clearCharacterSheetAnalysis, setCharacterSheetResult, customApiKey } = useMithril();
  const { toast } = useToast();
  const { t } = useLanguage();
  const { currentProjectId, currentProject } = useProject();
  const { isAnalyzing, error: analysisError, result: contextResult } = characterSheetGenerator;

  // State from Stage 1
  const [originalText, setOriginalText] = useState<string>("");
  const [fileName, setFileName] = useState<string>("");

  // Main state
  const [characters, setCharacters] = useState<Character[]>([]);
  const [error, setError] = useState<string>("");
  const [isSaved, setIsSaved] = useState<boolean>(false);
  const [isSaving, setIsSaving] = useState<boolean>(false);
  const [isLoadingData, setIsLoadingData] = useState<boolean>(true);
  // Global Configuration box starts collapsed — just the header — so the
  // genre/style/prompt/style-slot fields don't eat the whole panel by default.
  const [isGlobalConfigOpen, setIsGlobalConfigOpen] = useState<boolean>(false);
  // Text preview box starts collapsed too — just the filename/char count — so
  // the uploaded manuscript text doesn't dominate the panel by default.
  const [isTextPreviewOpen, setIsTextPreviewOpen] = useState<boolean>(false);

  // Custom mannequin templates offered alongside the built-in ones in the picker
  const [customTemplates, setCustomTemplates] = useState<CustomMannequinTemplate[]>([]);
  useEffect(() => {
    let cancelled = false;
    void getCustomMannequinTemplates()
      .then((templates) => {
        if (!cancelled) setCustomTemplates(templates);
      })
      .catch(() => {
        if (!cancelled) setCustomTemplates([]);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Use ref to track hydration to avoid triggering re-renders
  const hasHydratedRef = useRef<boolean>(false);

  // Global settings
  const [genre, setGenre] = useState<string>("fantasy");
  const [styleKeyword, setStyleKeyword] = useState<string>(
    "2020 Japanese Anime Style, Pastel Color"
  );
  const [characterBasePrompt, setCharacterBasePrompt] = useState<string>(
    "An anime-style full-body illustration, Masterpiece, Best quality, Ultra-detailed, High resolution, 8k, Sharp focus, Clean lines"
  );

  // Style slots state
  const [styleSlots, setStyleSlots] = useState<StyleSlot[]>(createEmptyStyleSlots());
  const [activeStyleIndex, setActiveStyleIndex] = useState<number | null>(null);

  // Mode detection state
  const [isDetectingModes, setIsDetectingModes] = useState<Record<string, boolean>>({});

  // Series-scoped character masters (#443/#551), for "Link to Character Master" + sheet resolution
  const [masterCharacters, setMasterCharacters] = useState<MasterCharacterDocument[]>([]);
  const [isPromoting, setIsPromoting] = useState<Record<string, boolean>>({});
  useEffect(() => {
    const seriesId = currentProject?.seriesId;
    if (!seriesId) {
      setMasterCharacters([]);
      return;
    }
    let cancelled = false;
    void getMasterCharacters(seriesId)
      .then((masters) => {
        if (!cancelled) setMasterCharacters(masters);
      })
      .catch(() => {
        if (!cancelled) setMasterCharacters([]);
      });
    return () => {
      cancelled = true;
    };
  }, [currentProject?.seriesId]);

  // AbortController for canceling in-flight requests on unmount
  const abortControllerRef = useRef<AbortController | null>(null);

  // File input ref for JSON import
  const jsonImportInputRef = useRef<HTMLInputElement | null>(null);

  // Get protagonist character (for cross-reference)
  const protagonistCharacter = characters.find((c) => c.isProtagonist);

  // Get active style reference image
  const activeStyleImage = activeStyleIndex !== null
    ? styleSlots[activeStyleIndex]?.imageBase64 || styleSlots[activeStyleIndex]?.imageUrl
    : null;

  // Cleanup: abort any pending requests when component unmounts
  useEffect(() => {
    return () => {
      // eslint-disable-next-line react-hooks/exhaustive-deps -- We intentionally want the latest ref value at cleanup time
      abortControllerRef.current?.abort();
    };
  }, []);

  // Load chapter from Firestore (from Stage 1)
  useEffect(() => {
    const loadChapter = async () => {
      if (!currentProjectId) return;

      try {
        const chapter = await getChapter(currentProjectId);
        if (chapter) {
          setOriginalText(chapter.content);
          setFileName(chapter.filename);
        }
      } catch (err) {
        console.error("Error loading chapter from Firestore:", err);
      }
    };

    loadChapter();
  }, [currentProjectId]);

  // Hydrate from context result on mount only (run once)
  useEffect(() => {
    // Skip if already hydrated
    if (hasHydratedRef.current) {
      setIsLoadingData(false);
      return;
    }

    if (!contextResult) {
      setIsLoadingData(false);
      return;
    }

    // Reconstruct characters with S3 image URLs from context
    // Use migration helper to ensure all new fields are present
    // Add cache-busting to URLs to prevent stale images after edits
    const addCacheBust = (url: string | undefined): string | undefined => {
      if (!url) return undefined;
      // Only add cache-bust if URL doesn't already have query params
      const separator = url.includes("?") ? "&" : "?";
      return `${url}${separator}t=${Date.now()}`;
    };

    const charactersWithImages: Character[] = contextResult.characters.map((charMeta) =>
      migrateCharacter({
        id: charMeta.id,
        name: charMeta.name,
        role: (charMeta as unknown as Record<string, unknown>).role as string || "unknown",
        isProtagonist: (charMeta as unknown as Record<string, unknown>).isProtagonist as boolean || false,
        age: (charMeta as unknown as Record<string, unknown>).age as string || "",
        gender: (charMeta as unknown as Record<string, unknown>).gender as string || "",
        traits: (charMeta as unknown as Record<string, unknown>).traits as string || "",
        appearance: charMeta.appearance,
        clothing: charMeta.clothing,
        personality: charMeta.personality,
        backgroundStory: charMeta.backgroundStory,
        imagePrompt: charMeta.imagePrompt,
        imageBase64: "",
        imageUrl: addCacheBust(charMeta.imageId) || undefined,
        isGenerating: false,
        // Map new image fields from context - with cache-busting
        profileImageUrl: addCacheBust(charMeta.profileImageId) || undefined,
        profilePrompt: charMeta.profileImagePrompt || "",
        profileImageBase64: "",
        profileIsGenerating: false,
        masterSheetImageUrl: addCacheBust(charMeta.masterSheetImageId) || undefined,
        masterSheetPrompt: charMeta.masterSheetImagePrompt || "",
        masterSheetImageBase64: "",
        masterSheetIsGenerating: false,
        referenceImages: charMeta.referenceImages || [],
        templateImages: charMeta.templateImages || [],
        masterCharacterId: charMeta.masterCharacterId,
        identitySheetSource: charMeta.identitySheetSource,
      })
    );

    // Mark as hydrated BEFORE setting state to prevent re-runs
    hasHydratedRef.current = true;

    setCharacters(charactersWithImages);
    setStyleKeyword(contextResult.styleKeyword);
    setCharacterBasePrompt(contextResult.characterBasePrompt);

    // Load genre if available
    if (contextResult.genre) {
      setGenre(contextResult.genre);
    }

    // Load style slots if available - with cache-busting for URLs
    if (contextResult.styleSlots && contextResult.styleSlots.length > 0) {
      const slotsWithCacheBust = contextResult.styleSlots.map((slot) => ({
        ...slot,
        imageUrl: addCacheBust(slot.imageUrl),
      }));
      setStyleSlots(slotsWithCacheBust);
    }

    // Load active style index if available
    if (contextResult.activeStyleIndex !== undefined && contextResult.activeStyleIndex !== null) {
      setActiveStyleIndex(contextResult.activeStyleIndex);
    }

    setIsSaved(true);
    setIsLoadingData(false);
  }, [contextResult]);

  // Auto-save a single image to S3 and update Firestore + context
  const autoSaveImage = useCallback(async (
    characterId: string,
    imageBase64: string,
    prompt: string
  ) => {
    if (!currentProjectId) {
      console.error("No project ID available for auto-save");
      return;
    }

    try {
      // 1. Upload image to S3
      const imageUrl = await uploadCharacterImage(currentProjectId, characterId, imageBase64);

      // 2. Update Firestore with S3 URL
      await updateCharacterImage(currentProjectId, characterId, imageUrl, prompt);

      // 3. Update local state with S3 URL and sync to context - use functional update to get latest state
      const imageUrlWithCacheBust = `${imageUrl}?t=${Date.now()}`;
      setCharacters((prev) => {
        const updatedCharacters = prev.map((c) =>
          c.id === characterId ? { ...c, imageUrl: imageUrlWithCacheBust, imageBase64: "" } : c
        );

        // 4. Update context state so navigation works without manual save
        const updatedMeta: CharacterSheetResultMetadata = {
          characters: updatedCharacters.map((char) => ({
            id: char.id,
            name: char.name,
            role: char.role,
            isProtagonist: char.isProtagonist,
            age: char.age,
            gender: char.gender,
            traits: char.traits,
            appearance: char.appearance,
            clothing: char.clothing,
            personality: char.personality,
            backgroundStory: char.backgroundStory,
            profileImageId: char.profileImageUrl || "",
            profileImagePrompt: char.profilePrompt || "",
            masterSheetImageId: char.masterSheetImageUrl || char.imageUrl || "",
            masterSheetImagePrompt: char.masterSheetPrompt || char.imagePrompt || "",
            imageId: char.id === characterId ? imageUrl : (char.imageUrl || ""),
            imagePrompt: char.id === characterId ? prompt : char.imagePrompt,
            referenceImages: char.referenceImages || [],
            templateImages: char.templateImages || [],
          })),
          styleKeyword,
          characterBasePrompt,
          genre,
          styleSlots,
          activeStyleIndex,
        };
        setCharacterSheetResult(updatedMeta);

        return updatedCharacters;
      });
    } catch (error) {
      console.error("Auto-save failed for image:", error);
      toast({
        variant: "destructive",
        title: t("charsheet_toast_save_failed"),
        description: error instanceof Error ? error.message : t("charsheet_toast_save_image_failed"),
      });
    }
  }, [currentProjectId, styleKeyword, characterBasePrompt, genre, styleSlots, activeStyleIndex, setCharacterSheetResult, toast, t]);

  // Helper to sync current state to context (for navigation persistence)
  const syncContextResult = useCallback((updatedCharacters: Character[]) => {
    const metadata: CharacterSheetResultMetadata = {
      characters: updatedCharacters.map((char) => ({
        id: char.id,
        name: char.name,
        role: char.role,
        isProtagonist: char.isProtagonist,
        age: char.age,
        gender: char.gender,
        traits: char.traits,
        appearance: char.appearance,
        clothing: char.clothing,
        personality: char.personality,
        backgroundStory: char.backgroundStory,
        profileImageId: char.profileImageUrl || "",
        profileImagePrompt: char.profilePrompt || "",
        masterSheetImageId: char.masterSheetImageUrl || char.imageUrl || "",
        masterSheetImagePrompt: char.masterSheetPrompt || char.imagePrompt || "",
        imageId: char.masterSheetImageUrl || char.imageUrl || "",
        imagePrompt: char.masterSheetPrompt || char.imagePrompt || "",
        referenceImages: char.referenceImages || [],
        templateImages: char.templateImages || [],
        masterCharacterId: char.masterCharacterId,
        identitySheetSource: char.identitySheetSource,
        voiceId: char.voiceId,
      })),
      styleKeyword,
      characterBasePrompt,
      genre,
      styleSlots,
      activeStyleIndex,
    };
    setCharacterSheetResult(metadata);
  }, [styleKeyword, characterBasePrompt, genre, styleSlots, activeStyleIndex, setCharacterSheetResult]);

  const handleAnalyze = useCallback(async () => {
    setError("");
    setIsSaved(false);

    const result = await startCharacterSheetAnalysis(originalText, styleKeyword, characterBasePrompt);

    if (result.length > 0) {
      // Migrate all characters to ensure new fields are present
      const migratedCharacters = result.map(migrateCharacter);
      setCharacters(migratedCharacters);
      setStageResult(3, { characters: migratedCharacters, styleKeyword, characterBasePrompt });
      setIsSaved(true);
    } else if (analysisError) {
      setError(analysisError);
    }
  }, [originalText, styleKeyword, characterBasePrompt, startCharacterSheetAnalysis, setStageResult, analysisError]);

  const updateCharacterField = (
    id: string,
    field: keyof Character,
    value: string | boolean
  ) => {
    setCharacters((chars) =>
      chars.map((c) => (c.id === id ? { ...c, [field]: value } : c))
    );
    setIsSaved(false);
  };

  // Replace this character's reference stack (uploads + linked sheets)
  const handleSetReferenceImages = (characterId: string, images: string[]) => {
    setCharacters((prev) =>
      prev.map((c) => (c.id === characterId ? { ...c, referenceImages: images } : c))
    );
    setIsSaved(false);
  };

  // Persist the mannequin template picks (short public paths, safe to store)
  const handleSetTemplateImages = async (characterId: string, paths: string[]) => {
    setCharacters((prev) =>
      prev.map((c) => (c.id === characterId ? { ...c, templateImages: paths } : c))
    );
    setIsSaved(false);
    if (currentProjectId) {
      try {
        await updateCharacter(currentProjectId, characterId, { templateImages: paths });
      } catch (error) {
        console.error("Failed to persist template picks:", error);
      }
    }
  };

  // Delete a character (and its modes) from state + Firestore
  const handleDeleteCharacter = async (characterId: string) => {
    setCharacters((prev) => {
      const updated = prev.filter((c) => c.id !== characterId);
      syncContextResult(updated);
      return updated;
    });
    setIsSaved(false);

    if (currentProjectId) {
      try {
        await deleteFirestoreCharacter(currentProjectId, characterId);
      } catch (error) {
        console.error("Failed to delete character:", error);
        toast({
          variant: "destructive",
          title: t("charsheet_toast_delete_failed"),
          description: error instanceof Error ? error.message : t("charsheet_toast_unknown_error"),
        });
      }
    }
  };

  // Edit a mode's own fields (name / prompt from the card)
  const handleUpdateMode = async (
    characterId: string,
    modeId: string,
    updates: Partial<Mode>
  ) => {
    setCharacters((prev) =>
      prev.map((c) =>
        c.id === characterId
          ? { ...c, modes: c.modes.map((m) => (m.id === modeId ? { ...m, ...updates } : m)) }
          : c
      )
    );
    setIsSaved(false);

    if (currentProjectId) {
      const persisted: Record<string, string> = {};
      if (updates.name !== undefined) persisted.name = updates.name;
      if (updates.description !== undefined) persisted.description = updates.description;
      if (updates.prompt !== undefined) persisted.prompt = updates.prompt;
      if (Object.keys(persisted).length === 0) return;
      try {
        await updateFirestoreMode(currentProjectId, characterId, modeId, persisted);
      } catch (error) {
        console.error("Failed to update mode:", error);
      }
    }
  };

  // Resolve a reference entry (data URL, public template path, or S3 URL) to raw base64
  const resolveReferenceBase64 = async (source: string): Promise<string | undefined> => {
    if (!source) return undefined;
    if (source.startsWith("data:")) return source.split(",")[1];
    if (source.startsWith("http://") || source.startsWith("https://")) {
      return getBase64FromImageSrc(source);
    }
    // Same-origin public asset (mannequin templates live under /images/...)
    try {
      const response = await fetch(source);
      if (!response.ok) return undefined;
      const blob = await response.blob();
      return await new Promise<string>((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve((reader.result as string).split(",")[1]);
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
      });
    } catch (error) {
      console.warn("Failed to resolve reference image:", source, error);
      return undefined;
    }
  };

  // Generate profile image (1:1 headshot)
  const handleGenerateProfile = async (characterId: string) => {
    const character = characters.find((c) => c.id === characterId);
    if (!character) return;

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setCharacters((prev) =>
      prev.map((c) => (c.id === characterId ? { ...c, profileIsGenerating: true } : c))
    );

    // Build profile prompt
    const prompt = buildProfilePrompt(character, { genre, styleKeyword });

    // Dev-only escape hatch (see mockPipeline.ts): skip the real image
    // generation call and S3 upload, writing MOCK_IMAGE_URL straight to
    // Firestore instead — same pattern as useGuidedFrames.
    if (isMockPipelineEnabled()) {
      await mockDelay(500);
      const urlWithCacheBust = `${MOCK_IMAGE_URL}?t=${Date.now()}`;
      if (currentProjectId) {
        await updateCharacterProfileImage(currentProjectId, characterId, MOCK_IMAGE_URL, prompt);
      }
      setCharacters((prev) => {
        const updatedCharacters = prev.map((c) =>
          c.id === characterId
            ? { ...c, profileImageUrl: urlWithCacheBust, profileImageBase64: "", profileIsGenerating: false, profilePrompt: prompt }
            : c
        );
        if (currentProjectId) syncContextResult(updatedCharacters);
        return updatedCharacters;
      });
      setIsSaved(false);
      return;
    }

    try {
      // Check if this character references protagonist and protagonist has profile
      let protagonistRefBase64: string | undefined;
      let protagonistName: string | undefined;
      if (
        protagonistCharacter &&
        protagonistCharacter.id !== characterId &&
        (protagonistCharacter.profileImageBase64 || protagonistCharacter.profileImageUrl) &&
        character.backgroundStory?.toLowerCase().includes(protagonistCharacter.name.toLowerCase())
      ) {
        const protagonistSrc = protagonistCharacter.profileImageBase64 || protagonistCharacter.profileImageUrl;
        protagonistRefBase64 = await getBase64FromImageSrc(protagonistSrc);
        protagonistName = protagonistCharacter.name;
      }

      // Convert style reference to base64 if it's a URL
      const styleRefBase64 = await getBase64FromImageSrc(activeStyleImage || undefined);

      const response = await fetch("/api/generate_character_sheet/generate-profile", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt,
          styleReferenceBase64: styleRefBase64,
          protagonistReferenceBase64: protagonistRefBase64,
          protagonistName,
          customApiKey: customApiKey || undefined,
        }),
        signal: controller.signal,
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error);

      const newImageBase64 = data.imageBase64;

      setCharacters((prev) =>
        prev.map((c) =>
          c.id === characterId
            ? { ...c, profileImageBase64: newImageBase64, profileIsGenerating: false, profilePrompt: prompt }
            : c
        )
      );

      // Auto-save profile image
      if (currentProjectId) {
        const imageUrl = await uploadCharacterProfileImage(currentProjectId, characterId, newImageBase64);
        await updateCharacterProfileImage(currentProjectId, characterId, imageUrl, prompt);
        const urlWithCacheBust = `${imageUrl}?t=${Date.now()}`;

        // Build updated characters for context sync - use functional update to get latest state
        setCharacters((prev) => {
          const updatedCharacters = prev.map((c) =>
            c.id === characterId
              ? { ...c, profileImageUrl: urlWithCacheBust, profileImageBase64: "", profilePrompt: prompt }
              : c
          );
          // Sync to context for navigation persistence
          syncContextResult(updatedCharacters);
          return updatedCharacters;
        });
      }

      setIsSaved(false);
    } catch (e: unknown) {
      if (e instanceof Error && e.name === "AbortError") return;
      console.error(`Failed to generate profile for ${character.name}:`, e);
      toast({
        variant: "destructive",
        title: t("charsheet_toast_image_failed"),
        description: `${character.name}: ${e instanceof Error ? e.message : t("charsheet_toast_unknown_error")}`,
      });
      setCharacters((prev) =>
        prev.map((c) => (c.id === characterId ? { ...c, profileIsGenerating: false } : c))
      );
    }
  };

  // Handle edited profile image
  const handleEditProfile = async (characterId: string, editedImageBase64: string) => {

    // Update local state immediately
    setCharacters((prev) =>
      prev.map((c) =>
        c.id === characterId
          ? { ...c, profileImageBase64: editedImageBase64, profileImageUrl: undefined }
          : c
      )
    );

    // Auto-save to S3 and Firestore
    if (currentProjectId) {
      try {
        const imageUrl = await uploadCharacterProfileImage(currentProjectId, characterId, editedImageBase64);

        const character = characters.find((c) => c.id === characterId);
        const prompt = character?.profilePrompt || "Edited profile image";

        await updateCharacterProfileImage(currentProjectId, characterId, imageUrl, prompt);

        const urlWithCacheBust = `${imageUrl}?t=${Date.now()}`;

        setCharacters((prev) => {
          const updatedCharacters = prev.map((c) =>
            c.id === characterId
              ? { ...c, profileImageUrl: urlWithCacheBust, profileImageBase64: "" }
              : c
          );
          syncContextResult(updatedCharacters);
          return updatedCharacters;
        });

        toast({
          variant: "success",
          title: t("charsheet_toast_profile_updated"),
          description: t("charsheet_toast_profile_updated_desc"),
        });
      } catch (error) {
        console.error("[handleEditProfile] Failed to save:", error);
        toast({
          variant: "destructive",
          title: t("charsheet_toast_save_failed"),
          description: error instanceof Error ? error.message : t("charsheet_toast_save_edited_profile_failed"),
        });
      }
    } else {
      console.warn("[handleEditProfile] No currentProjectId - changes not saved to Firestore!");
      toast({
        variant: "destructive",
        title: t("charsheet_toast_warning"),
        description: t("charsheet_toast_no_project_desc"),
      });
    }

    setIsSaved(false);
  };

  // Resolve series identity sheet and adopt it locally instead of generating.
  // Returns true if the character now has a resolved (series) sheet and generation was skipped.
  const tryResolveSeriesIdentitySheet = async (characterId: string): Promise<boolean> => {
    const character = characters.find((c) => c.id === characterId);
    if (!character?.masterCharacterId || !currentProject?.seriesId || !currentProjectId) {
      return false;
    }

    try {
      const identitySheet = await getIdentitySheet(currentProject.seriesId, character.masterCharacterId);
      if (!identitySheet) return false;

      const urlWithCacheBust = `${identitySheet.identitySheetRef}?t=${Date.now()}`;
      await updateCharacterMasterSheetImage(
        currentProjectId,
        characterId,
        identitySheet.identitySheetRef,
        identitySheet.identitySheetPrompt || ""
      );
      await updateCharacter(currentProjectId, characterId, { identitySheetSource: "series" });

      setCharacters((prev) => {
        const updatedCharacters = prev.map((c) =>
          c.id === characterId
            ? {
                ...c,
                masterSheetImageUrl: urlWithCacheBust,
                masterSheetImageBase64: "",
                masterSheetPrompt: identitySheet.identitySheetPrompt || "",
                imageUrl: urlWithCacheBust,
                imageBase64: "",
                imagePrompt: identitySheet.identitySheetPrompt || "",
                identitySheetSource: "series" as const,
              }
            : c
        );
        syncContextResult(updatedCharacters);
        return updatedCharacters;
      });

      toast({
        variant: "success",
        title: t("charsheet_toast_series_sheet"),
        description: `${character.name}${t("charsheet_toast_series_sheet_desc_suffix")}`,
      });
      return true;
    } catch (error) {
      console.error("Failed to resolve series identity sheet:", error);
      return false;
    }
  };

  // Generate master sheet (16:9 with 4 views).
  // When linked to a series master with an existing identitySheetRef, resolves to
  // that sheet instead of generating — unless `force` is set (explicit "regenerate anyway").
  const handleGenerateMasterSheet = async (
    characterId: string,
    options: GenerateMasterSheetOptions = {}
  ) => {
    const { force = false, promptOverride, templateImages } = options;
    if (!force) {
      const resolved = await tryResolveSeriesIdentitySheet(characterId);
      if (resolved) return;
    }

    const character = characters.find((c) => c.id === characterId);
    if (!character) return;

    // Require profile image first
    const profileSrc = character.profileImageBase64 || character.profileImageUrl;
    if (!profileSrc) {
      toast({
        variant: "destructive",
        title: t("charsheet_toast_profile_required"),
        description: t("charsheet_toast_profile_required_desc"),
      });
      return;
    }

    abortControllerRef.current?.abort();
    const controller = new AbortController();
    abortControllerRef.current = controller;

    setCharacters((prev) =>
      prev.map((c) => (c.id === characterId ? { ...c, masterSheetIsGenerating: true } : c))
    );

    // The card's edited prompt wins; otherwise rebuild from the current fields.
    const prompt =
      promptOverride?.trim() ||
      buildMasterSheetDetails(character, { characterBasePrompt, genre, styleKeyword });

    // Dev-only escape hatch (see mockPipeline.ts): skip the real image
    // generation call and S3 upload, writing MOCK_IMAGE_URL straight to
    // Firestore instead — same pattern as useGuidedFrames.
    if (isMockPipelineEnabled()) {
      await mockDelay(500);
      const urlWithCacheBust = `${MOCK_IMAGE_URL}?t=${Date.now()}`;
      if (currentProjectId) {
        await updateCharacterMasterSheetImage(currentProjectId, characterId, MOCK_IMAGE_URL, prompt);
        await updateCharacter(currentProjectId, characterId, { identitySheetSource: "local" });
      }
      setCharacters((prev) => {
        const updatedCharacters = prev.map((c) =>
          c.id === characterId
            ? {
                ...c,
                masterSheetImageUrl: urlWithCacheBust,
                masterSheetImageBase64: "",
                masterSheetIsGenerating: false,
                masterSheetPrompt: prompt,
                imageUrl: urlWithCacheBust,
                imageBase64: "",
                imagePrompt: prompt,
                identitySheetSource: "local" as const,
              }
            : c
        );
        if (currentProjectId) syncContextResult(updatedCharacters);
        return updatedCharacters;
      });
      setIsSaved(false);
      return;
    }

    try {
      // Convert images to base64 if they're URLs
      const profileRefBase64 = await getBase64FromImageSrc(profileSrc);
      const styleRefBase64 = await getBase64FromImageSrc(activeStyleImage || undefined);

      // User uploads lead, mannequin templates last — a template is a generic pose
      // scaffold and must not dominate appearance (same ordering as PropListView).
      const referenceSources = [
        ...(character.referenceImages || []),
        ...(templateImages ?? character.templateImages ?? []),
      ];
      const referenceImagesBase64 = (
        await Promise.all(referenceSources.map(resolveReferenceBase64))
      ).filter((img): img is string => Boolean(img));

      // Validate profile image was converted successfully
      if (!profileRefBase64) {
        throw new Error(t("charsheet_error_profile_load_failed"));
      }

      const response = await fetch("/api/generate_character_sheet/generate-master-sheet", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          characterName: character.name,
          prompt,
          profileImageBase64: profileRefBase64,
          styleReferenceBase64: styleRefBase64,
          referenceImagesBase64: referenceImagesBase64.length > 0 ? referenceImagesBase64 : undefined,
          customApiKey: customApiKey || undefined,
        }),
        signal: controller.signal,
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error);

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      const newImageBase64 = data.imageBase64;

      setCharacters((prev) =>
        prev.map((c) =>
          c.id === characterId
            ? {
                ...c,
                masterSheetImageBase64: newImageBase64,
                masterSheetIsGenerating: false,
                masterSheetPrompt: prompt,
                // Also update legacy fields for backward compatibility
                imageBase64: newImageBase64,
                imagePrompt: prompt,
              }
            : c
        )
      );

      // Auto-save master sheet image
      if (currentProjectId) {
        const imageUrl = await uploadCharacterMasterSheetImage(currentProjectId, characterId, newImageBase64);
        await updateCharacterMasterSheetImage(currentProjectId, characterId, imageUrl, prompt);
        await updateCharacter(currentProjectId, characterId, { identitySheetSource: "local" });
        const urlWithCacheBust = `${imageUrl}?t=${Date.now()}`;

        // Build updated characters for context sync - use functional update to get latest state
        setCharacters((prev) => {
          const updatedCharacters = prev.map((c) =>
            c.id === characterId
              ? {
                  ...c,
                  masterSheetImageUrl: urlWithCacheBust,
                  masterSheetImageBase64: "",
                  masterSheetPrompt: prompt,
                  imageUrl: urlWithCacheBust,
                  imageBase64: "",
                  imagePrompt: prompt,
                  identitySheetSource: "local" as const,
                }
              : c
          );
          // Sync to context for navigation persistence
          syncContextResult(updatedCharacters);
          return updatedCharacters;
        });
      }

      setIsSaved(false);
    } catch (e: unknown) {
      if (e instanceof Error && e.name === "AbortError") return;
      console.error(`Failed to generate master sheet for ${character.name}:`, e);
      toast({
        variant: "destructive",
        title: t("charsheet_toast_image_failed"),
        description: `${character.name}: ${e instanceof Error ? e.message : t("charsheet_toast_unknown_error")}`,
      });
      setCharacters((prev) =>
        prev.map((c) => (c.id === characterId ? { ...c, masterSheetIsGenerating: false } : c))
      );
    }
  };

  // Link/unlink a character to a series Character Master (reuses PropDesigner's picker pattern)
  const handleLinkMasterCharacter = async (characterId: string, masterCharacterId: string) => {
    const character = characters.find((c) => c.id === characterId);
    const master = masterCharacterId ? masterCharacters.find((m) => m.id === masterCharacterId) : undefined;
    // Adopt the master's shared voice on first link, unless this character
    // already has its own manually-picked voice — that always wins.
    const inheritedVoiceId = !character?.voiceId && master?.voiceId ? master.voiceId : undefined;

    setCharacters((prev) =>
      prev.map((c) =>
        c.id === characterId
          ? {
              ...c,
              masterCharacterId: masterCharacterId || undefined,
              ...(inheritedVoiceId ? { voiceId: inheritedVoiceId } : {}),
            }
          : c
      )
    );
    setIsSaved(false);

    if (currentProjectId) {
      try {
        await updateCharacter(currentProjectId, characterId, {
          masterCharacterId: masterCharacterId || undefined,
          ...(inheritedVoiceId ? { voiceId: inheritedVoiceId } : {}),
        });
      } catch (error) {
        console.error("Failed to link character to series master:", error);
        toast({
          variant: "destructive",
          title: t("charsheet_toast_link_failed"),
          description: error instanceof Error ? error.message : t("charsheet_toast_link_failed_desc"),
        });
      }
    }
  };

  // Manually pick (or reset to "auto") a character's TTS voice. Persists to the
  // project immediately, and — when the character is linked to a series master —
  // also syncs onto the master so every other project/episode for that character
  // inherits the same voice instead of re-picking one per story (see
  // MasterCharacterDocument.voiceId).
  const handleSetCharacterVoice = async (characterId: string, voiceId: string) => {
    const character = characters.find((c) => c.id === characterId);

    setCharacters((prev) => {
      const updated = prev.map((c) => (c.id === characterId ? { ...c, voiceId: voiceId || undefined } : c));
      syncContextResult(updated);
      return updated;
    });
    setIsSaved(false);

    if (currentProjectId) {
      try {
        // Firestore rejects `undefined` field values — write "" (same as an
        // absent voiceId, per the isAuto checks in voiceAssignment.ts) to
        // clear it instead of trying to delete the key.
        await updateCharacter(currentProjectId, characterId, { voiceId: voiceId || "" });
      } catch (error) {
        console.error("Failed to persist character voice:", error);
      }
    }

    const seriesId = currentProject?.seriesId;
    if (voiceId && character?.masterCharacterId && seriesId) {
      try {
        await setMasterCharacterVoice(seriesId, character.masterCharacterId, voiceId);
        setMasterCharacters((prev) =>
          prev.map((m) => (m.id === character.masterCharacterId ? { ...m, voiceId } : m))
        );
      } catch (error) {
        console.error("Failed to sync voice to series master:", error);
      }
    }
  };

  // Promote the currently-generated local sheet to the series master, so every
  // other project linked to this character resolves onto the same identity sheet.
  const handlePromoteToSeriesMaster = async (characterId: string) => {
    const character = characters.find((c) => c.id === characterId);
    const seriesId = currentProject?.seriesId;
    const masterSheetUrl = character?.masterSheetImageUrl;
    if (!character?.masterCharacterId || !seriesId || !masterSheetUrl || !currentProjectId) {
      return;
    }

    setIsPromoting((prev) => ({ ...prev, [characterId]: true }));
    try {
      await promoteSheetToMaster(seriesId, character.masterCharacterId, {
        identitySheetRef: masterSheetUrl,
        prompt: character.masterSheetPrompt,
      });
      await updateCharacter(currentProjectId, characterId, { identitySheetSource: "series" });

      setCharacters((prev) => {
        const updatedCharacters = prev.map((c) =>
          c.id === characterId ? { ...c, identitySheetSource: "series" as const } : c
        );
        syncContextResult(updatedCharacters);
        return updatedCharacters;
      });
      setMasterCharacters((prev) =>
        prev.map((m) =>
          m.id === character.masterCharacterId
            ? { ...m, identitySheetRef: masterSheetUrl, identitySheetPrompt: character.masterSheetPrompt }
            : m
        )
      );

      toast({
        variant: "success",
        title: t("charsheet_toast_promoted"),
        description: `${character.name}${t("charsheet_toast_promoted_desc_suffix")}`,
      });
    } catch (error) {
      console.error("Failed to promote sheet to series master:", error);
      toast({
        variant: "destructive",
        title: t("charsheet_toast_promote_failed"),
        description: error instanceof Error ? error.message : t("charsheet_toast_promote_failed_desc"),
      });
    } finally {
      setIsPromoting((prev) => ({ ...prev, [characterId]: false }));
    }
  };

  // Generate mode variation
  const handleGenerateMode = async (characterId: string, modeId: string) => {
    const character = characters.find((c) => c.id === characterId);
    if (!character) return;

    const mode = character.modes.find((m) => m.id === modeId);
    if (!mode) return;

    const masterSheetSrc = character.masterSheetImageBase64 || character.masterSheetImageUrl || character.imageBase64 || character.imageUrl;
    if (!masterSheetSrc) {
      toast({
        variant: "destructive",
        title: t("charsheet_toast_master_sheet_required"),
        description: t("charsheet_toast_master_sheet_required_desc"),
      });
      return;
    }

    // Update mode generating state
    setCharacters((prev) =>
      prev.map((c) =>
        c.id === characterId
          ? {
              ...c,
              modes: c.modes.map((m) =>
                m.id === modeId ? { ...m, isGenerating: true } : m
              ),
            }
          : c
      )
    );

    // Dev-only escape hatch (see mockPipeline.ts): skip the real image
    // generation call and S3 upload, writing MOCK_IMAGE_URL straight to
    // Firestore instead — same pattern as useGuidedFrames.
    if (isMockPipelineEnabled()) {
      await mockDelay(500);
      const urlWithCacheBust = `${MOCK_IMAGE_URL}?t=${Date.now()}`;
      if (currentProjectId) {
        await updateModeImage(currentProjectId, characterId, modeId, MOCK_IMAGE_URL);
      }
      setCharacters((prev) => {
        const updatedCharacters = prev.map((c) =>
          c.id === characterId
            ? {
                ...c,
                modes: c.modes.map((m) =>
                  m.id === modeId ? { ...m, imageUrl: urlWithCacheBust, imageBase64: "", isGenerating: false } : m
                ),
              }
            : c
        );
        if (currentProjectId) syncContextResult(updatedCharacters);
        return updatedCharacters;
      });
      setIsSaved(false);
      return;
    }

    try {
      // Convert images to base64 if they're URLs
      const masterSheetRefBase64 = await getBase64FromImageSrc(masterSheetSrc);
      const styleRefBase64 = await getBase64FromImageSrc(activeStyleImage || undefined);

      // Validate master sheet was converted successfully
      if (!masterSheetRefBase64) {
        throw new Error(t("charsheet_error_master_sheet_load_failed"));
      }

      const response = await fetch("/api/generate_character_sheet/generate-mode", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: mode.prompt,
          masterSheetImageBase64: masterSheetRefBase64,
          modeName: mode.name,
          modeDescription: mode.description,
          styleReferenceBase64: styleRefBase64,
          customApiKey: customApiKey || undefined,
        }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error);

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      const newImageBase64 = data.imageBase64;

      // Update local state
      setCharacters((prev) =>
        prev.map((c) =>
          c.id === characterId
            ? {
                ...c,
                modes: c.modes.map((m) =>
                  m.id === modeId
                    ? { ...m, imageBase64: newImageBase64, isGenerating: false }
                    : m
                ),
              }
            : c
        )
      );

      // Auto-save mode image
      if (currentProjectId) {
        const imageUrl = await uploadCharacterModeImage(currentProjectId, characterId, modeId, newImageBase64);
        await updateModeImage(currentProjectId, characterId, modeId, imageUrl);
        const urlWithCacheBust = `${imageUrl}?t=${Date.now()}`;

        // Build updated characters for context sync - use functional update to get latest state
        setCharacters((prev) => {
          const updatedCharacters = prev.map((c) =>
            c.id === characterId
              ? {
                  ...c,
                  modes: c.modes.map((m) =>
                    m.id === modeId
                      ? { ...m, imageUrl: urlWithCacheBust, imageBase64: "" }
                      : m
                  ),
                }
              : c
          );
          // Sync to context for navigation persistence
          syncContextResult(updatedCharacters);
          return updatedCharacters;
        });
      }

      setIsSaved(false);
    } catch (e: unknown) {
      console.error(`Failed to generate mode ${mode.name}:`, e);
      toast({
        variant: "destructive",
        title: t("charsheet_toast_image_failed"),
        description: `${mode.name}: ${e instanceof Error ? e.message : t("charsheet_toast_unknown_error")}`,
      });
      setCharacters((prev) =>
        prev.map((c) =>
          c.id === characterId
            ? {
                ...c,
                modes: c.modes.map((m) =>
                  m.id === modeId ? { ...m, isGenerating: false } : m
                ),
              }
            : c
        )
      );
    }
  };

  // Add a new mode to character
  const handleAddMode = async (
    characterId: string,
    mode: Omit<Mode, "id" | "imageBase64" | "imageUrl" | "isGenerating">
  ) => {
    const newMode: Mode = {
      id: `mode-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`,
      ...mode,
      imageBase64: "",
      imageUrl: undefined,
      isGenerating: false,
    };

    setCharacters((prev) =>
      prev.map((c) =>
        c.id === characterId
          ? { ...c, modes: [...c.modes, newMode] }
          : c
      )
    );

    // Save to Firestore with the same ID
    if (currentProjectId) {
      await saveMode(currentProjectId, {
        id: newMode.id,
        characterId,
        name: newMode.name,
        description: newMode.description,
        prompt: newMode.prompt,
        imageRef: newMode.imageUrl,
      });
    }

    setIsSaved(false);
  };

  // Delete a mode from character
  const handleDeleteMode = async (characterId: string, modeId: string) => {
    setCharacters((prev) =>
      prev.map((c) =>
        c.id === characterId
          ? { ...c, modes: c.modes.filter((m) => m.id !== modeId) }
          : c
      )
    );

    // Delete from Firestore
    if (currentProjectId) {
      await deleteFirestoreMode(currentProjectId, characterId, modeId);
    }

    setIsSaved(false);
  };

  // Add a new empty character slot
  const handleAddCharacter = async () => {
    const newCharacterData = {
      name: `New Character ${characters.length + 1}`,
      role: "unknown" as const,
      isProtagonist: false,
      age: "",
      gender: "",
      traits: "",
      appearance: "",
      clothing: "",
      personality: "",
      backgroundStory: "",
    };

    // Save to Firestore first to get the proper ID
    if (currentProjectId) {
      try {
        const firestoreId = await saveCharacter(currentProjectId, {
          ...newCharacterData,
          imageRef: "",
          imagePrompt: "",
        });

        const newCharacter: Character = migrateCharacter({
          id: firestoreId,
          ...newCharacterData,
          imagePrompt: "",
          imageBase64: "",
          imageUrl: undefined,
          isGenerating: false,
          profilePrompt: "",
          profileImageBase64: "",
          profileImageUrl: undefined,
          profileIsGenerating: false,
          masterSheetPrompt: "",
          masterSheetImageBase64: "",
          masterSheetImageUrl: undefined,
          masterSheetIsGenerating: false,
        });

        setCharacters((prev) => [...prev, newCharacter]);
        setIsSaved(false);

        toast({
          variant: "success",
          title: t("charsheet_toast_character_added"),
          description: t("charsheet_toast_character_added_desc"),
        });
      } catch (error) {
        console.error("Failed to add character:", error);
        toast({
          variant: "destructive",
          title: t("charsheet_toast_add_character_failed"),
          description: error instanceof Error ? error.message : t("charsheet_toast_unknown_error_occurred"),
        });
      }
    } else {
      // Fallback for no project (shouldn't happen in normal use)
      const tempId = `char-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
      const newCharacter: Character = migrateCharacter({
        id: tempId,
        ...newCharacterData,
        imagePrompt: "",
        imageBase64: "",
        imageUrl: undefined,
        isGenerating: false,
        profilePrompt: "",
        profileImageBase64: "",
        profileImageUrl: undefined,
        profileIsGenerating: false,
        masterSheetPrompt: "",
        masterSheetImageBase64: "",
        masterSheetImageUrl: undefined,
        masterSheetIsGenerating: false,
      });

      setCharacters((prev) => [...prev, newCharacter]);
      setIsSaved(false);
    }
  };

  // Detect modes from text
  const handleDetectModes = async (characterId: string) => {
    const character = characters.find((c) => c.id === characterId);
    if (!character || !originalText) return;

    setIsDetectingModes((prev) => ({ ...prev, [characterId]: true }));

    try {
      const response = await fetch("/api/generate_character_sheet/detect-modes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: originalText,
          characterName: character.name,
        }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.error);

      // #712 — direct routes are the pipeline's only unversioned edge
      // (logAICall is a prod no-op). Best-effort inside the helper.
      if (currentProjectId) {
        await recordPromptProvenance(currentProjectId, data.promptProvenance);
      }

      // Add detected modes
      const detectedModes: Mode[] = (data.modes || []).map((m: { name: string; description: string; prompt: string }) => ({
        id: `mode-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`,
        name: m.name,
        description: m.description,
        prompt: m.prompt,
        imageBase64: "",
        imageUrl: undefined,
        isGenerating: false,
      }));

      if (detectedModes.length > 0) {
        setCharacters((prev) =>
          prev.map((c) =>
            c.id === characterId
              ? { ...c, modes: [...c.modes, ...detectedModes] }
              : c
          )
        );

        // Save modes to Firestore with matching IDs
        if (currentProjectId) {
          for (const mode of detectedModes) {
            await saveMode(currentProjectId, {
              id: mode.id,
              characterId,
              name: mode.name,
              description: mode.description,
              prompt: mode.prompt,
              imageRef: mode.imageUrl,
            });
          }
        }

        toast({
          variant: "success",
          title: t("charsheet_toast_modes_detected"),
          description: `${t("charsheet_toast_modes_found_prefix")}${detectedModes.length}${t("charsheet_toast_modes_found_middle")}${character.name}${t("charsheet_toast_modes_found_suffix")}`,
        });
      } else {
        toast({
          title: t("charsheet_toast_no_modes"),
          description: `${t("charsheet_toast_no_modes_desc_prefix")}${character.name}${t("charsheet_toast_no_modes_desc_suffix")}`,
        });
      }
    } catch (e: unknown) {
      console.error("Failed to detect modes:", e);
      toast({
        variant: "destructive",
        title: t("charsheet_toast_detection_failed"),
        description: e instanceof Error ? e.message : t("charsheet_toast_unknown_error"),
      });
    } finally {
      setIsDetectingModes((prev) => ({ ...prev, [characterId]: false }));
    }
  };

  // Handle style slot upload
  const handleStyleSlotUpload = async (index: number, file: File) => {
    const reader = new FileReader();
    reader.onload = async (e) => {
      const base64 = (e.target?.result as string)?.split(",")[1];
      if (!base64) return;

      setStyleSlots((prev) =>
        prev.map((slot, i) =>
          i === index ? { ...slot, imageBase64: base64 } : slot
        )
      );

      // Auto-select this slot if no active slot
      const newActiveIndex = activeStyleIndex === null ? index : activeStyleIndex;
      if (activeStyleIndex === null) {
        setActiveStyleIndex(index);
      }

      // Upload to S3
      if (currentProjectId) {
        try {
          const imageUrl = await uploadStyleSlotImage(currentProjectId, index, base64);
          // Add cache-busting to force browser to load new image
          const imageUrlWithCacheBust = `${imageUrl}?t=${Date.now()}`;

          // Update local state and save to Firestore with the SAME updated data
          setStyleSlots((prev) => {
            const updatedSlots = prev.map((slot, i) =>
              i === index ? { ...slot, imageUrl: imageUrlWithCacheBust, imageBase64: "" } : slot
            );

            // Save to Firestore using the URL WITHOUT cache-bust (clean URL)
            const slotsForFirestore = updatedSlots.map((slot) => ({
              id: slot.id,
              name: slot.name,
              // Remove cache-bust query param for storage
              imageRef: slot.imageUrl?.split("?")[0] || "",
            }));
            saveFirestoreStyleSlots(currentProjectId, slotsForFirestore, newActiveIndex)
              .catch(err => console.error("Failed to save style slots to Firestore:", err));

            return updatedSlots;
          });
        } catch (err) {
          console.error("Failed to upload style slot image:", err);
        }
      }

      setIsSaved(false);
    };
    reader.readAsDataURL(file);
  };

  // Handle style slot selection
  const handleStyleSlotSelect = (index: number) => {
    setActiveStyleIndex(index);
    setIsSaved(false);
  };

  // Handle style slot deletion
  const handleStyleSlotDelete = (index: number) => {
    const newActiveIndex = activeStyleIndex === index ? null : activeStyleIndex;

    if (activeStyleIndex === index) {
      setActiveStyleIndex(null);
    }

    setStyleSlots((prev) => {
      const updatedSlots = prev.map((slot, i) =>
        i === index ? { ...slot, imageBase64: "", imageUrl: undefined } : slot
      );

      // Auto-save to Firestore
      if (currentProjectId) {
        const slotsForFirestore = updatedSlots.map((slot) => ({
          id: slot.id,
          name: slot.name,
          imageRef: slot.imageUrl || "",
        }));
        saveFirestoreStyleSlots(currentProjectId, slotsForFirestore, newActiveIndex)
          .catch(err => console.error("Failed to save style slot deletion to Firestore:", err));
      }

      return updatedSlots;
    });

    setIsSaved(false);
  };

  const handleSave = useCallback(async () => {
    if (!currentProjectId) {
      toast({
        variant: "destructive",
        title: t("charsheet_toast_save_failed"),
        description: t("charsheet_toast_no_project"),
      });
      return;
    }

    setIsSaving(true);
    try {
      // 1. Upload any remaining base64 images to S3
      for (const char of characters) {
        if (char.imageBase64 && !char.imageUrl) {
          const imageUrl = await uploadCharacterImage(currentProjectId, char.id, char.imageBase64);
          await updateCharacterImage(currentProjectId, char.id, imageUrl, char.imagePrompt);
          setCharacters((prev) =>
            prev.map((c) => (c.id === char.id ? { ...c, imageUrl, imageBase64: "" } : c))
          );
        }
      }

      // 2. Save settings to Firestore (including genre and style slots)
      // Convert StyleSlot to StyleSlotDocument format (imageUrl -> imageRef)
      const styleSlotsForFirestore = styleSlots.map((slot) => ({
        id: slot.id,
        name: slot.name,
        imageRef: slot.imageUrl || slot.imageBase64 || "",
      }));
      await saveCharacterSheetSettings(currentProjectId, {
        styleKeyword,
        characterBasePrompt,
        genre,
        styleSlots: styleSlotsForFirestore,
        activeStyleIndex,
      });

      // 3. Save character text fields to Firestore
      for (const char of characters) {
        await updateCharacter(currentProjectId, char.id, {
          name: char.name,
          role: char.role,
          isProtagonist: char.isProtagonist,
          age: char.age,
          gender: char.gender,
          traits: char.traits,
          appearance: char.appearance,
          clothing: char.clothing,
          personality: char.personality,
          backgroundStory: char.backgroundStory,
          // Only URL references survive persistence — base64 uploads stay session-local,
          // matching PropDesigner's referenceImageRefs rule (Firestore doc size limit).
          referenceImageRefs: (char.referenceImages || []).filter(
            (img) => img.startsWith("http://") || img.startsWith("https://")
          ),
          templateImages: char.templateImages || [],
          masterCharacterId: char.masterCharacterId,
          identitySheetSource: char.identitySheetSource,
          voiceId: char.voiceId,
        });
      }

      // 4. Create metadata for context
      const metadata: CharacterSheetResultMetadata = {
        characters: characters.map((char) => ({
          id: char.id,
          name: char.name,
          role: char.role,
          isProtagonist: char.isProtagonist,
          age: char.age,
          gender: char.gender,
          traits: char.traits,
          appearance: char.appearance,
          clothing: char.clothing,
          personality: char.personality,
          backgroundStory: char.backgroundStory,
          profileImageId: char.profileImageUrl || "",
          profileImagePrompt: char.profilePrompt || "",
          masterSheetImageId: char.masterSheetImageUrl || char.imageUrl || "",
          masterSheetImagePrompt: char.masterSheetPrompt || char.imagePrompt || "",
          imageId: char.imageUrl || "",
          imagePrompt: char.imagePrompt,
          referenceImages: char.referenceImages || [],
          templateImages: char.templateImages || [],
          masterCharacterId: char.masterCharacterId,
          identitySheetSource: char.identitySheetSource,
          voiceId: char.voiceId,
        })),
        styleKeyword,
        characterBasePrompt,
        genre,
        styleSlots,
        activeStyleIndex,
      };

      setStageResult(3, metadata);
      setCharacterSheetResult(metadata);
      setIsSaved(true);
      toast({
        variant: "success",
        title: t("charsheet_toast_saved"),
        description: t("charsheet_toast_saved_desc"),
      });
    } catch (error) {
      console.error("Save failed:", error);
      toast({
        variant: "destructive",
        title: t("charsheet_toast_save_failed"),
        description: error instanceof Error ? error.message : t("charsheet_toast_save_failed_desc"),
      });
    } finally {
      setIsSaving(false);
    }
  }, [currentProjectId, characters, styleKeyword, characterBasePrompt, genre, styleSlots, activeStyleIndex, setStageResult, setCharacterSheetResult, toast, t]);

  // Generate all profiles that don't have images
  const handleGenerateAll = async () => {
    for (const char of characters) {
      if (!char.profileImageBase64 && !char.profileImageUrl) {
        await handleGenerateProfile(char.id);
      }
    }
  };

  // Handle JSON import
  const handleJSONImport = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    importFromJSON(
      file,
      (data) => {
        // Apply imported data
        setGenre(data.genre);
        setStyleKeyword(data.styleKeyword);
        setCharacterBasePrompt(data.characterBasePrompt);
        setStyleSlots(data.styleSlots);
        setActiveStyleIndex(data.activeStyleIndex);
        setCharacters(data.characters);
        setIsSaved(false);

        toast({
          variant: "success",
          title: t("charsheet_toast_import_success"),
          description: `${t("charsheet_toast_import_desc_prefix")}${data.characters.length}${t("charsheet_toast_import_desc_suffix")}`,
        });
      },
      (errorMessage) => {
        toast({
          variant: "destructive",
          title: t("charsheet_toast_import_failed"),
          description: errorMessage,
        });
      },
      t
    );

    // Reset file input
    event.target.value = "";
  };

  return (
    <div className="space-y-6">
      {/* Loading State */}
      {isLoadingData && (
        <div className="flex flex-col items-center justify-center space-y-4 py-12">
          <div className="animate-spin rounded-full h-10 w-10 border-t-4 border-b-4 border-[#619CD1]"></div>
          <p className="text-sm text-gray-500 dark:text-gray-400">
            {t("charsheet_loading")}
          </p>
        </div>
      )}

      {/* Global Configuration — collapsed by default; click the header to expand. */}
      {!isLoadingData && (
        <Card className={`p-3 bg-gray-100/70 dark:bg-gray-700/40 border-gray-200 dark:border-gray-600 ${isGlobalConfigOpen ? "space-y-2.5" : ""}`}>
          <Button
            type="button"
            variant="ghost"
            onClick={() => setIsGlobalConfigOpen((open) => !open)}
            className="w-full h-auto justify-between gap-2 rounded-md -m-1 p-1 hover:bg-black/[0.03] dark:hover:bg-white/[0.04]"
          >
            <h3 className="text-sm font-bold text-gray-700 dark:text-gray-300 flex items-center gap-2">
              <span className="w-1 h-4 bg-[#619CD1] rounded-full"></span>
              {t("charsheet_global_config")}
            </h3>
            <ChevronDown
              className={`w-4 h-4 text-gray-500 dark:text-gray-400 transition-transform shrink-0 ${isGlobalConfigOpen ? "rotate-180" : ""}`}
            />
          </Button>

          {isGlobalConfigOpen && (
            <>
          <div className="grid grid-cols-2 gap-2.5">
            {/* Genre Selector */}
            <div>
              <label className="block text-sm font-medium text-gray-500 dark:text-gray-400 mb-1">
                {t("charsheet_genre_label")}
              </label>
              <select
                value={genre}
                onChange={(e) => {
                  setGenre(e.target.value);
                  setIsSaved(false);
                }}
                className="w-full bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-md p-2 text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none text-sm"
              >
                {GENRE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {t(opt.labelKey)}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-sm font-medium text-gray-500 dark:text-gray-400 mb-1">
                {t("charsheet_style_keywords")}
              </label>
              <input
                type="text"
                value={styleKeyword}
                onChange={(e) => {
                  setStyleKeyword(e.target.value);
                  setIsSaved(false);
                }}
                placeholder={t("charsheet_style_placeholder")}
                className="w-full bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-md p-2 text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none !text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block text-sm font-medium text-gray-500 dark:text-gray-400 mb-1">
              {t("charsheet_base_prompt")}
            </label>
            <textarea
              value={characterBasePrompt}
              onChange={(e) => {
                setCharacterBasePrompt(e.target.value);
                setIsSaved(false);
              }}
              rows={1}
              className="w-full bg-white dark:bg-gray-800 border border-gray-300 dark:border-gray-600 rounded-md p-2 text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none !text-sm resize-none"
              placeholder={t("charsheet_base_prompt_placeholder")}
            />
          </div>

          {/* Style Reference Slots */}
          <StyleSlots
            slots={styleSlots}
            activeIndex={activeStyleIndex}
            onUpload={handleStyleSlotUpload}
            onSelect={handleStyleSlotSelect}
            onDelete={handleStyleSlotDelete}
            disabled={false}
          />
            </>
          )}
        </Card>
      )}

      {/* Text Preview from Stage 1 */}
      {!isLoadingData && (originalText ? (
        <Card className="p-3 bg-gray-100/70 dark:bg-gray-700/40 border-gray-200 dark:border-gray-600">
          <Button
            type="button"
            variant="ghost"
            onClick={() => setIsTextPreviewOpen((open) => !open)}
            className="w-full h-auto justify-between gap-2 rounded-md -m-1 p-1 hover:bg-black/[0.03] dark:hover:bg-white/[0.04]"
          >
            <span className="text-sm font-medium text-gray-700 dark:text-gray-300 truncate">
              {fileName}
            </span>
            <span className="flex items-center gap-1.5 shrink-0">
              <span className="text-xs text-gray-500 dark:text-gray-400">
                {originalText.length.toLocaleString()} {t("chars")}
              </span>
              <ChevronDown
                className={`w-4 h-4 text-gray-500 dark:text-gray-400 transition-transform shrink-0 ${isTextPreviewOpen ? "rotate-180" : ""}`}
              />
            </span>
          </Button>
          {isTextPreviewOpen && (
            <div className="max-h-24 overflow-y-auto scrollbar-hide mt-2">
              <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">
                {originalText.slice(0, 300)}
                {originalText.length > 300 && "..."}
              </pre>
            </div>
          )}
        </Card>
      ) : (
        <div className="p-4 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
          <p className="text-sm text-yellow-700 dark:text-yellow-400">
            {t("storysplitter_upload_file_first")}
          </p>
        </div>
      ))}

      {/* Analyze Button - only show when no results */}
      {!isLoadingData && originalText && !isAnalyzing && characters.length === 0 && (
        <div className="flex justify-center gap-3 flex-wrap">
          <Button
            onClick={handleAnalyze}
            className="h-auto px-8 py-3 rounded-full bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium"
          >
            <Sparkles className="w-5 h-5" />
            {t("charsheet_analyze_text")}
          </Button>
          <Button
            onClick={handleAddCharacter}
            className="h-auto px-4 py-3 rounded-full bg-emerald-600 hover:bg-emerald-700 text-white font-medium"
            title={t("charsheet_add_character_title")}
          >
            <UserPlus className="w-5 h-5" />
            <span>{t("charsheet_add_character")}</span>
          </Button>
          <Button
            variant="outline"
            onClick={() => exportToJSON(characters, genre, styleKeyword, characterBasePrompt, styleSlots, activeStyleIndex)}
            className="h-auto px-4 py-3 rounded-full bg-white dark:bg-gray-800 border-gray-300 dark:border-gray-600 hover:border-gray-400 dark:hover:border-gray-500 hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-700 dark:text-gray-300 font-medium"
            title={t("charsheet_export_json_title")}
          >
            <FileDown className="w-5 h-5" />
            <span>{t("charsheet_export")}</span>
          </Button>
          <Button
            variant="outline"
            onClick={() => jsonImportInputRef.current?.click()}
            className="h-auto px-4 py-3 rounded-full bg-white dark:bg-gray-800 border-gray-300 dark:border-gray-600 hover:border-gray-400 dark:hover:border-gray-500 hover:bg-gray-50 dark:hover:bg-gray-700 text-gray-700 dark:text-gray-300 font-medium"
            title={t("charsheet_import_json_title")}
          >
            <FileUp className="w-5 h-5" />
            <span>{t("charsheet_import")}</span>
          </Button>
        </div>
      )}

      {/* Error Display */}
      {!isLoadingData && error && (
        <div
          className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg"
          role="alert"
        >
          <strong className="font-bold">{t("storysplitter_error")} </strong>
          <span>{error}</span>
        </div>
      )}

      {/* Loader */}
      {!isLoadingData && isAnalyzing && (
        <Loader
          label={
            <AnalyzingStatusText
              labels={[
                t("charsheet_ai_analyzing"),
                t("charsheet_ai_analyzing_alt1"),
                t("charsheet_ai_analyzing_alt2"),
              ]}
            />
          }
        />
      )}

      {/* Results */}
      {!isLoadingData && characters.length > 0 && !isAnalyzing && (
        <div className="space-y-4">
          {/* Results Header */}
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-2">
            <div className="flex items-center gap-4">
              <h3 className="text-lg font-bold text-gray-900 dark:text-gray-100 flex items-center gap-2">
                <span className="w-1 h-5 bg-[#619CD1] rounded-full"></span>
                {t("charsheet_characters")} ({characters.length})
              </h3>
            </div>

            <div className="flex gap-2 flex-wrap">
              <button
                onClick={handleAddCharacter}
                className="flex items-center gap-2 px-3 py-1.5 bg-emerald-600 hover:bg-emerald-700 text-white font-medium rounded-lg transition-colors text-sm"
                title={t("charsheet_add_new_character_title")}
              >
                <UserPlus className="w-4 h-4" />
                <span>{t("charsheet_add")}</span>
              </button>
              <button
                onClick={handleSave}
                disabled={isSaved || isSaving}
                className={`flex items-center gap-2 px-3 py-1.5 rounded-lg font-medium transition-colors text-sm ${
                  isSaved
                    ? "bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400"
                    : isSaving
                    ? "bg-[#619CD1]/70 text-white cursor-wait"
                    : "bg-[#619CD1] hover:bg-[#4A84BA] text-white"
                }`}
              >
                {isSaving ? (
                  <div className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full animate-spin" />
                ) : (
                  <Save className="w-4 h-4" />
                )}
                <span>{isSaving ? t("charsheet_saving") : isSaved ? t("charsheet_saved") : t("charsheet_save")}</span>
              </button>
              <button
                onClick={handleGenerateAll}
                disabled={isAnalyzing}
                className="flex items-center gap-2 px-3 py-1.5 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg transition-colors text-sm disabled:opacity-50"
              >
                <Sparkles className="w-4 h-4" />
                <span>{t("charsheet_generate_all")}</span>
              </button>
              <button
                onClick={() => exportToJSON(characters, genre, styleKeyword, characterBasePrompt, styleSlots, activeStyleIndex)}
                className="flex items-center gap-2 bg-gray-600 hover:bg-gray-700 text-white font-medium px-3 py-1.5 rounded-lg transition-colors text-sm"
                title={t("charsheet_export_json_title")}
              >
                <FileDown className="w-4 h-4" />
                <span>{t("charsheet_export")}</span>
              </button>
              <button
                onClick={() => jsonImportInputRef.current?.click()}
                className="flex items-center gap-2 bg-gray-600 hover:bg-gray-700 text-white font-medium px-3 py-1.5 rounded-lg transition-colors text-sm"
                title={t("charsheet_import_json_title")}
              >
                <FileUp className="w-4 h-4" />
                <span>{t("charsheet_import")}</span>
              </button>
              <button
                onClick={() => {
                  setCharacters([]);
                  clearCharacterSheetAnalysis();
                }}
                className="flex items-center gap-2 bg-red-600 hover:bg-red-700 text-white font-medium px-3 py-1.5 rounded-lg transition-colors text-sm"
              >
                <Trash2 className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Card list — characters and their modes as sibling cards */}
          <CharacterCardList
            characters={characters}
            genre={genre}
            styleKeyword={styleKeyword}
            characterBasePrompt={characterBasePrompt}
            seriesId={currentProject?.seriesId}
            projectId={currentProjectId ?? undefined}
            masterCharacters={masterCharacters}
            customTemplates={customTemplates}
            styleReferenceBase64={activeStyleImage || undefined}
            customApiKey={customApiKey}
            isDetectingModes={isDetectingModes}
            isPromoting={isPromoting}
            onUpdateField={updateCharacterField}
            onSetVoice={handleSetCharacterVoice}
            onGenerateMasterSheet={handleGenerateMasterSheet}
            onGenerateProfile={handleGenerateProfile}
            onEditProfile={handleEditProfile}
            onDeleteCharacter={handleDeleteCharacter}
            onSetReferenceImages={handleSetReferenceImages}
            onSetTemplateImages={handleSetTemplateImages}
            onLinkMasterCharacter={handleLinkMasterCharacter}
            onPromoteToSeriesMaster={handlePromoteToSeriesMaster}
            onGenerateMode={handleGenerateMode}
            onDeleteMode={handleDeleteMode}
            onUpdateMode={handleUpdateMode}
            onAddMode={handleAddMode}
            onDetectModes={handleDetectModes}
          />
        </div>
      )}

      {/* Hidden file input for JSON import - always rendered */}
      <input
        ref={jsonImportInputRef}
        type="file"
        accept=".json"
        onChange={handleJSONImport}
        className="hidden"
      />
    </div>
  );
}