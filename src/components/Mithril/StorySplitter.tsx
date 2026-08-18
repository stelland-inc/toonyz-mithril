"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useMithril } from "./MithrilContext";
import { useEvalScores } from "./shared/useEvalScores";
import { EvalBadge } from "./shared/EvalBadge";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type Translate, type TranslationKey } from "@/lib/i18n";
import { useProject } from "@/contexts/ProjectContext";
import { getChapter, getIdConverter } from "./services/firestore";
import { GENRE_PRESETS } from "./StorySplitter/genrePresets";
import JSZip from "jszip";
import { saveAs } from "file-saver";
import { Download, Trash2, Upload, FileText, AlertTriangle, AlertCircle } from "lucide-react";

const CHAR_WARN = 100_000;
const CHAR_DANGER = 250_000;
const CHAR_RECOMMENDED_MAX = 340_000;

function getCharCountStatus(len: number): "safe" | "warn" | "danger" {
  if (len >= CHAR_DANGER) return "danger";
  if (len >= CHAR_WARN) return "warn";
  return "safe";
}

/** Genre buttons are data-driven, so the key lookup is an explicit typed map rather than
 *  a template string — that keeps `TranslationKey` checking intact. */
const GENRE_LABEL_KEYS: Record<string, TranslationKey> = {
  fantasy: "storysplitter_genre_fantasy",
  romance: "storysplitter_genre_romance",
  custom: "storysplitter_genre_custom",
};

interface LoaderProps {
  t: Translate;
}

const Loader: React.FC<LoaderProps> = ({ t }) => (
  <div className="flex flex-col items-center justify-center space-y-4 py-8">
    <div className="animate-spin rounded-full h-12 w-12 border-t-4 border-b-4 border-[#619CD1]"></div>
    <p className="text-sm text-gray-500 dark:text-gray-400">
      {t("storysplitter_ai_analyzing")}
    </p>
  </div>
);


export default function StorySplitter() {
  const { setStageResult, storySplitter, startStorySplit, clearStorySplit, isStageSkipped, goToNextStage, lastStorySplitterJobId, pipelineSettings } = useMithril();
  const { schemaScore } = useEvalScores(lastStorySplitterJobId);
  const { t } = useLanguage();
  const { currentProjectId } = useProject();

  const [originalText, setOriginalText] = useState<string>("");
  const [fileName, setFileName] = useState<string>("");
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [numParts, setNumParts] = useState<number>(8);
  // Gate 2 (#679): episode mode is selected by the backend deploy flag, never by
  // the user — so the only thing this component decides is which controls are
  // worth showing. seriesId keeps episode numbers running across jobs.
  const [episodeModeEnabled, setEpisodeModeEnabled] = useState<boolean>(false);
  const [seriesId, setSeriesId] = useState<string>("");
  const [selectedGenre, setSelectedGenre] = useState<string>("fantasy");
  const [guidelines, setGuidelines] = useState<string>(GENRE_PRESETS.fantasy);
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Prefill numParts from the 몇 화 value set at Stage 1 (IdConverter), once on
  // load. Prefill-once so edits made here win, and a later Stage-1 save can't
  // yank the field out from under the user mid-session. Inert in episode mode,
  // where the backend decides the count and numParts is ignored.
  const episodeCountAppliedRef = useRef(false);
  useEffect(() => {
    if (episodeCountAppliedRef.current) return;
    if (!pipelineSettings?.episodeCount) return;
    episodeCountAppliedRef.current = true;
    setNumParts(pipelineSettings.episodeCount);
  }, [pipelineSettings]);

  // Use state from context
  const { isLoading, error, result: splitResult } = storySplitter;

  // Load chapter from Firestore (prioritize ID Converter output over raw chapter)
  useEffect(() => {
    const loadChapter = async () => {
      if (!currentProjectId) {
        setIsInitialLoading(false);
        return;
      }

      try {
        // First, try to load converted text from ID Converter
        const idConverterData = await getIdConverter(currentProjectId);
        if (idConverterData && idConverterData.currentStep === 'completed' && idConverterData.chunks) {
          // Join all converted chunks
          const convertedText = idConverterData.chunks
            .filter(chunk => chunk.status === 'completed')
            .map(chunk => chunk.translatedText)
            .join('\n\n');
          
          if (convertedText) {
            setOriginalText(convertedText);
            setFileName(idConverterData.fileName.replace('.txt', '_converted.txt'));
            setIsInitialLoading(false);
            return;
          }
        }

        // Fallback to raw chapter if no converted text
        const chapter = await getChapter(currentProjectId);
        if (chapter) {
          setOriginalText(chapter.content);
          setFileName(chapter.filename);
        }
      } catch (err) {
        console.error("Error loading chapter from Firestore:", err);
      } finally {
        setIsInitialLoading(false);
      }
    };

    loadChapter();
  }, [currentProjectId]);

  // Which split mode this deploy runs (Gate 2, #679). On failure the proxy
  // returns episodeModeEnabled=false, which renders the classic controls.
  useEffect(() => {
    let cancelled = false;

    const loadConfig = async () => {
      try {
        const response = await fetch("/api/story-splitter/orchestrator/config");
        if (!response.ok) return;
        const config = await response.json();
        if (!cancelled) {
          setEpisodeModeEnabled(Boolean(config.episodeModeEnabled));
        }
      } catch (err) {
        console.error("Error loading story splitter config:", err);
      }
    };

    loadConfig();
    return () => {
      cancelled = true;
    };
  }, []);

  // Sync splitResult to stageResult when it changes
  useEffect(() => {
    if (!splitResult) return;
    setStageResult(2, splitResult);
  }, [splitResult, setStageResult]);

  const handleGenerate = useCallback(async () => {
    if (episodeModeEnabled) {
      // numParts is ignored by the backend here; the AI decides the count.
      // autoEpisodes mirrors the backend flag rather than driving it — the
      // backend ORs the two, so this stays correct if the flag flips mid-session.
      await startStorySplit(originalText, guidelines, numParts, {
        autoEpisodes: true,
        seriesId: seriesId.trim() || undefined,
      });
      return;
    }

    // Special case: if numParts is 1, don't split - just create a single part
    if (numParts === 1) {
      await startStorySplit(originalText, guidelines, 1);
    } else {
      await startStorySplit(originalText, guidelines, numParts);
    }
  }, [originalText, guidelines, numParts, episodeModeEnabled, seriesId, startStorySplit]);

  const handleDownload = useCallback(async () => {
    if (!splitResult) return;

    const zip = new JSZip();
    splitResult.parts.forEach((part, index) => {
      const baseFileName = fileName.replace(".txt", "") || "script";
      const partFileName = `${baseFileName}_part_${index + 1}.txt`;
      zip.file(partFileName, part.text);
    });

    const content = await zip.generateAsync({ type: "blob" });
    const zipFileName = `${fileName.replace(".txt", "") || "script"}_parts.zip`;
    saveAs(content, zipFileName);
  }, [splitResult, fileName]);

  const handleGenreChange = useCallback((genre: string) => {
    setSelectedGenre(genre);
    if (genre !== "custom") {
      setGuidelines(GENRE_PRESETS[genre]);
    } else {
      setGuidelines("");
    }
  }, []);

  // Handle file upload
  const handleFileUpload = useCallback(async (file: File) => {
    if (!file.name.endsWith('.txt') && file.type !== 'text/plain') {
      alert(t("storysplitter_upload_txt_only"));
      return;
    }

    const maxSize = 10 * 1024 * 1024; // 10MB
    if (file.size > maxSize) {
      alert(t("storysplitter_upload_too_large"));
      return;
    }

    setIsUploading(true);
    try {
      const text = await file.text();
      setOriginalText(text);
      setFileName(file.name);
    } catch (err) {
      console.error('Error reading file:', err);
      alert(t("storysplitter_upload_read_error"));
    } finally {
      setIsUploading(false);
    }
  }, [t]);

  const handleFileInputChange = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      handleFileUpload(file);
    }
    // Reset input so the same file can be selected again
    e.target.value = '';
  }, [handleFileUpload]);

  const handleDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    const file = e.dataTransfer.files[0];
    if (file) {
      handleFileUpload(file);
    }
  }, [handleFileUpload]);

  const handleDragOver = useCallback((e: React.DragEvent) => {
    e.preventDefault();
  }, []);

  // Show loading state while fetching initial data
  if (isInitialLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <div className="animate-spin rounded-full h-8 w-8 border-t-2 border-b-2 border-[#619CD1]"></div>
      </div>
    );
  }

  // If this stage is skipped (single chapter upload), show redirect notice
  if (isStageSkipped(2)) {
    return (
      <div className="space-y-6">
        <div className="text-center">
          <h2 className="text-2xl font-bold mb-2">{t("storysplitter_title")}</h2>
          <p className="text-gray-500 dark:text-gray-400 text-sm">
            {t("storysplitter_subtitle")}
          </p>
        </div>
        <div className="p-6 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg text-center">
          <p className="text-blue-700 dark:text-blue-400 mb-4">
            {t("storysplitter_skipped_notice")}
          </p>
          <button
            onClick={goToNextStage}
            className="px-6 py-2 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg transition-all duration-200"
          >
            {t("storysplitter_go_to_next_stage")}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold mb-2">{t("storysplitter_title")}</h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm">
          {t("storysplitter_subtitle")}
        </p>
      </div>

      {/* Text Preview from Stage 1 or Uploaded File */}
      {originalText ? (
        <div className="p-4 bg-gray-100 dark:bg-gray-700 rounded-lg">
          <div className="flex justify-between items-center mb-2">
            <span className="text-sm font-medium text-gray-700 dark:text-gray-300">
              <FileText className="w-4 h-4 inline mr-1" />
              {fileName}
            </span>
            {(() => {
              const status = getCharCountStatus(originalText.length);
              const pct = Math.min(100, Math.round((originalText.length / CHAR_RECOMMENDED_MAX) * 100));
              const badgeClass =
                status === "danger"
                  ? "bg-red-100 dark:bg-red-900/40 text-red-700 dark:text-red-400"
                  : status === "warn"
                  ? "bg-yellow-100 dark:bg-yellow-900/40 text-yellow-700 dark:text-yellow-400"
                  : "bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-400";
              return (
                <div className="flex items-center gap-2">
                  <span className={`text-xs px-2 py-0.5 rounded-full font-medium ${badgeClass}`}>
                    {originalText.length.toLocaleString()} {t("chars")}
                    {" "}/ {CHAR_RECOMMENDED_MAX.toLocaleString()} {t("storysplitter_recommended_limit")} ({pct}%)
                  </span>
                </div>
              );
            })()}
          </div>
          <div className="max-h-24 overflow-y-auto scrollbar-hide">
            <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">
              {originalText.slice(0, 300)}
              {originalText.length > 300 && "..."}
            </pre>
          </div>
        </div>
      ) : (
        <div className="p-4 bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg">
          <p className="text-sm text-yellow-700 dark:text-yellow-400">
            {t("storysplitter_upload_file_first")}
          </p>
        </div>
      )}

      {/* Large-input warning banner */}
      {originalText && getCharCountStatus(originalText.length) !== "safe" && (
        <div
          className={`flex gap-3 items-start p-4 rounded-lg border text-sm ${
            getCharCountStatus(originalText.length) === "danger"
              ? "bg-red-50 dark:bg-red-900/20 border-red-200 dark:border-red-800 text-red-700 dark:text-red-400"
              : "bg-yellow-50 dark:bg-yellow-900/20 border-yellow-200 dark:border-yellow-800 text-yellow-700 dark:text-yellow-400"
          }`}
        >
          {getCharCountStatus(originalText.length) === "danger" ? (
            <AlertCircle className="w-5 h-5 mt-0.5 shrink-0" />
          ) : (
            <AlertTriangle className="w-5 h-5 mt-0.5 shrink-0" />
          )}
          <div className="space-y-1">
            {getCharCountStatus(originalText.length) === "danger" ? (
              <>
                <p className="font-semibold">{t("storysplitter_large_input_danger_title")}</p>
                <p>
                  {interpolate(t("storysplitter_large_input_danger_body"), {
                    current: originalText.length.toLocaleString(),
                    limit: CHAR_DANGER.toLocaleString(),
                  })}
                </p>
              </>
            ) : (
              <>
                <p className="font-semibold">{t("storysplitter_large_input_warn_title")}</p>
                <p>
                  {interpolate(t("storysplitter_large_input_warn_body"), {
                    current: originalText.length.toLocaleString(),
                    limit: CHAR_WARN.toLocaleString(),
                  })}
                </p>
              </>
            )}
          </div>
        </div>
      )}

      {/* Direct TXT Upload Section */}
      <div className="border-2 border-dashed border-gray-300 dark:border-gray-600 rounded-lg p-6">
        <div className="text-center">
          <Upload className="w-12 h-12 mx-auto mb-3 text-gray-400" />
          <h3 className="text-lg font-medium text-gray-700 dark:text-gray-300 mb-2">
            {t("storysplitter_upload_txt")}
          </h3>
          <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
            {t("storysplitter_upload_txt_desc")}
          </p>
          <div
            onDrop={handleDrop}
            onDragOver={handleDragOver}
            className="border-2 border-dashed border-gray-300 dark:border-gray-600 rounded-lg p-8 hover:border-[#619CD1] transition-colors cursor-pointer"
            onClick={() => fileInputRef.current?.click()}
          >
            <p className="text-sm text-gray-600 dark:text-gray-400">
              {isUploading ? (
                <span className="flex items-center justify-center gap-2">
                  <div className="animate-spin rounded-full h-4 w-4 border-t-2 border-b-2 border-[#619CD1]"></div>
                  {t("upload_loading")}
                </span>
              ) : (
                <>
                  <span className="font-medium">{t("upload_dropzone_title")}</span>
                  <br />
                  <span className="text-xs">{t("upload_dropzone_subtitle")}</span>
                </>
              )}
            </p>
          </div>
          <input
            ref={fileInputRef}
            type="file"
            accept=".txt,text/plain"
            onChange={handleFileInputChange}
            className="hidden"
          />
        </div>
      </div>

      {/* Configuration Section */}
      <div className="space-y-4">
        {/* Gate 2 (#679): episode mode replaces the part count outright — the two
            controls are never shown together, because only one of them does
            anything on a given deploy. */}
        {episodeModeEnabled ? (
          <div>
            <p className="mb-3 text-xs text-gray-500 dark:text-gray-400">
              {t("storysplitter_episode_mode_note")}
            </p>
            <label
              htmlFor="seriesId"
              className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300"
            >
              {t("storysplitter_series_id")}
            </label>
            <input
              type="text"
              id="seriesId"
              value={seriesId}
              onChange={(e) => setSeriesId(e.target.value)}
              placeholder={t("storysplitter_series_id_placeholder")}
              className="block w-full max-w-sm p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
            />
            <p className="mt-1 text-xs text-gray-500 dark:text-gray-400">
              {t("storysplitter_series_id_hint")}
            </p>
          </div>
        ) : (
          <div>
            <label
              htmlFor="numParts"
              className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300"
            >
              {t("storysplitter_num_parts")}
            </label>
            <input
              type="number"
              id="numParts"
              min={1}
              max={50}
              value={numParts}
              onChange={(e) => setNumParts(Math.max(1, Math.min(50, parseInt(e.target.value) || 1)))}
              className="w-24 p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none"
            />
          </div>
        )}
        <div>
          <label
            htmlFor="guidelines"
            className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300"
          >
            {t("storysplitter_ai_guidelines")}
          </label>

          {/* Genre Preset Tabs */}
          <div className="flex flex-wrap gap-2 mb-3">
            {Object.keys(GENRE_PRESETS).map((genre) => (
              <button
                key={genre}
                type="button"
                onClick={() => handleGenreChange(genre)}
                className={`px-3 py-1.5 text-sm font-medium rounded-full transition-all duration-200 ${
                  selectedGenre === genre
                    ? "bg-[#619CD1] text-white shadow-lg"
                    : "bg-gray-200 dark:bg-gray-600 text-gray-700 dark:text-gray-300 hover:bg-gray-300 dark:hover:bg-gray-500"
                }`}
              >
                {GENRE_LABEL_KEYS[genre] ? t(GENRE_LABEL_KEYS[genre]) : genre}
              </button>
            ))}
          </div>

          <textarea
            id="guidelines"
            rows={8}
            value={guidelines}
            onChange={(e) => {
              setGuidelines(e.target.value);
              if (selectedGenre !== "custom") {
                setSelectedGenre("custom");
              }
            }}
            className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none resize-none scrollbar-hide"
            placeholder={t("storysplitter_guidelines_placeholder")}
          />
        </div>
      </div>

      {/* Generate Button */}
      <div className="flex items-center justify-center">
        <button
          onClick={handleGenerate}
          disabled={isLoading || !originalText}
          className="px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {isLoading ? t("storysplitter_analyzing") : t("storysplitter_split_story")}
        </button>
      </div>

      {/* Error Display */}
      {error && (
        <div
          className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg"
          role="alert"
        >
          <strong className="font-bold">{t("storysplitter_error")} </strong>
          <span>{error}</span>
        </div>
      )}

      {/* Loader */}
      {isLoading && <Loader t={t} />}

      {/* Results */}
      {splitResult && !isLoading && (
        <div className="space-y-6">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
            <div className="flex items-center gap-2">
              <h3 className="text-xl font-bold text-gray-900 dark:text-gray-100">
                {t("storysplitter_cliffhanger_analysis")} ({splitResult.parts.length} {t("storysplitter_parts")})
              </h3>
              <EvalBadge schemaScore={schemaScore} />
            </div>
            <div className="flex gap-2">
              <button
                onClick={handleDownload}
                className="flex items-center gap-2 bg-green-600 hover:bg-green-700 text-white font-medium py-2 px-4 rounded-lg transition-colors"
              >
                <Download className="w-4 h-4" />
                <span>{t("storysplitter_download_zip")}</span>
              </button>
              <button
                onClick={clearStorySplit}
                className="flex items-center gap-2 bg-red-600 hover:bg-red-700 text-white font-medium py-2 px-4 rounded-lg transition-colors"
              >
                <Trash2 className="w-4 h-4" />
                <span>{t("storysplitter_clear")}</span>
              </button>
            </div>
          </div>

          <div className="space-y-6 max-h-[100vh] overflow-y-auto pr-2 scrollbar-hide">
            {splitResult.parts.map((part, index) => (
              <div
                key={index}
                className="bg-gray-100 dark:bg-gray-800 rounded-xl overflow-hidden border border-gray-200 dark:border-gray-700"
              >
                {/* Part Header */}
                <div className="p-4 bg-gray-200 dark:bg-gray-900 border-b border-gray-300 dark:border-gray-700 flex justify-between items-center">
                  <h4 className="font-bold text-xl text-[#619CD1]">
                    {/* Episode mode carries a real, serialization-continuous number
                        that need not equal index + 1 (#679). */}
                    {part.episodeNumber != null
                      ? `${t("storysplitter_episode")} ${part.episodeNumber}`
                      : `${t("storysplitter_part")} ${index + 1}`}
                  </h4>
                  <div className="flex items-center gap-2">
                    {part.charCount != null && (
                      <div className="text-xs text-gray-500 dark:text-gray-400 bg-gray-300 dark:bg-gray-700 px-3 py-1 rounded-full">
                        {part.charCount.toLocaleString()} {t("storysplitter_chars")}
                      </div>
                    )}
                    <div className="text-xs text-gray-500 dark:text-gray-400 bg-gray-300 dark:bg-gray-700 px-3 py-1 rounded-full">
                      {part.cliffhangers?.length || 0} {t("storysplitter_key_points")}
                    </div>
                  </div>
                </div>

                {/* Cliffhanger Analysis */}
                <div className="p-5 grid gap-4">
                  {part.cliffhangers && part.cliffhangers.length > 0 ? (
                    part.cliffhangers.map((cliff, idx) => {
                      let positionLabel = `Point ${idx + 1}`;
                      let borderClass = "border-gray-400";
                      let titleColor = "text-gray-500";
                      let bgClass = "bg-gray-50 dark:bg-gray-700";

                      if (idx === 0) {
                        positionLabel = t("storysplitter_beginning");
                        borderClass = "border-blue-500";
                        titleColor = "text-blue-500";
                        bgClass = "bg-blue-50 dark:bg-blue-900/20";
                      } else if (idx === 1) {
                        positionLabel = t("storysplitter_middle");
                        borderClass = "border-yellow-500";
                        titleColor = "text-yellow-600 dark:text-yellow-400";
                        bgClass = "bg-yellow-50 dark:bg-yellow-900/20";
                      } else if (idx === 2) {
                        positionLabel = t("storysplitter_ending");
                        borderClass = "border-red-500";
                        titleColor = "text-red-500";
                        bgClass = "bg-red-50 dark:bg-red-900/20";
                      }

                      return (
                        <div
                          key={idx}
                          className={`${bgClass} p-4 rounded-lg border-l-4 ${borderClass}`}
                        >
                          <div className="flex items-center justify-between mb-3">
                            <span className={`text-xs font-bold uppercase tracking-widest ${titleColor}`}>
                              {positionLabel}
                            </span>
                          </div>
                          <p className="text-gray-800 dark:text-gray-200 font-medium text-base leading-relaxed mb-3 border-l-2 border-gray-300 dark:border-gray-600 pl-4 py-1 italic">
                            &ldquo;{cliff.sentence}&rdquo;
                          </p>
                          <div className="text-sm text-gray-600 dark:text-gray-400 bg-white dark:bg-gray-800 p-3 rounded border border-gray-200 dark:border-gray-700">
                            <span className="font-bold text-gray-500 dark:text-gray-500 block mb-1 uppercase text-[10px] tracking-wide">
                              {t("storysplitter_analysis_strategy")}
                            </span>
                            {cliff.reason}
                          </div>
                        </div>
                      );
                    })
                  ) : (
                    <div className="text-center text-gray-500 dark:text-gray-400 py-6">
                      <p>{t("storysplitter_no_analysis")}</p>
                      <p className="text-sm mt-1">{t("storysplitter_check_download")}</p>
                    </div>
                  )}
                </div>

                {/* Text Preview */}
                <div className="p-4 border-t border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-900">
                  <details className="group">
                    <summary className="cursor-pointer text-sm font-medium text-gray-600 dark:text-gray-400 hover:text-gray-800 dark:hover:text-gray-200 flex items-center gap-2">
                      <span className="group-open:rotate-90 transition-transform">▶</span>
                      {t("storysplitter_view_text")} ({part.text.length.toLocaleString()} {t("chars")})
                    </summary>
                    <div className="mt-3 max-h-96 overflow-y-auto scrollbar-hide">
                      <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words">
                        {part.text}
                      </pre>
                    </div>
                  </details>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}