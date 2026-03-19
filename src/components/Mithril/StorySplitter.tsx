"use client";

import { useState, useEffect, useCallback, useRef } from "react";
import { useMithril } from "./MithrilContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { Dictionary, Language } from "@/components/Types";
import { useProject } from "@/contexts/ProjectContext";
import { getChapter, getIdConverter } from "./services/firestore";
import JSZip from "jszip";
import { saveAs } from "file-saver";
import { Download, Trash2, Upload, FileText } from "lucide-react";

// No genre presets - guidelines are now optional/custom only

interface LoaderProps {
  dictionary: Dictionary;
  language: Language;
}

const Loader: React.FC<LoaderProps> = ({ dictionary, language }) => (
  <div className="flex flex-col items-center justify-center space-y-4 py-8">
    <div className="animate-spin rounded-full h-12 w-12 border-t-4 border-b-4 border-[#DB2777]"></div>
    <p className="text-sm text-gray-500 dark:text-gray-400">
      {phrase(dictionary, "storysplitter_ai_analyzing", language)}
    </p>
  </div>
);


export default function StorySplitter() {
  const { setStageResult, storySplitter, startStorySplit, clearStorySplit, isStageSkipped, goToNextStage } = useMithril();
  const { language, dictionary } = useLanguage();
  const { currentProjectId } = useProject();

  const [originalText, setOriginalText] = useState<string>("");
  const [fileName, setFileName] = useState<string>("");
  const [isInitialLoading, setIsInitialLoading] = useState(true);
  const [numParts, setNumParts] = useState<number>(6);
  const [guidelines, setGuidelines] = useState<string>("");
  const [isUploading, setIsUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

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

  // Sync splitResult to stageResult when it changes
  useEffect(() => {
    if (!splitResult) return;
    setStageResult(2, splitResult);
  }, [splitResult, setStageResult]);

  const handleGenerate = useCallback(async () => {
    // Special case: if numParts is 1, don't split - just create a single part
    if (numParts === 1) {
      await startStorySplit(originalText, guidelines, 1);
    } else {
      await startStorySplit(originalText, guidelines, numParts);
    }
  }, [originalText, guidelines, numParts, startStorySplit]);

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


  // Handle file upload
  const handleFileUpload = useCallback(async (file: File) => {
    if (!file.name.endsWith('.txt') && file.type !== 'text/plain') {
      alert('텍스트 파일(.txt)만 업로드할 수 있습니다.');
      return;
    }

    const maxSize = 10 * 1024 * 1024; // 10MB
    if (file.size > maxSize) {
      alert('파일이 너무 큽니다 (최대 10MB)');
      return;
    }

    setIsUploading(true);
    try {
      const text = await file.text();
      setOriginalText(text);
      setFileName(file.name);
    } catch (err) {
      console.error('Error reading file:', err);
      alert('파일을 읽는 중 오류가 발생했습니다.');
    } finally {
      setIsUploading(false);
    }
  }, []);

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
        <div className="animate-spin rounded-full h-8 w-8 border-t-2 border-b-2 border-[#DB2777]"></div>
      </div>
    );
  }

  // If this stage is skipped (single chapter upload), show redirect notice
  if (isStageSkipped(2)) {
    return (
      <div className="space-y-6">
        <div className="text-center">
          <h2 className="text-2xl font-bold mb-2">{phrase(dictionary, "storysplitter_title", language)}</h2>
          <p className="text-gray-500 dark:text-gray-400 text-sm">
            {phrase(dictionary, "storysplitter_subtitle", language)}
          </p>
        </div>
        <div className="p-6 bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg text-center">
          <p className="text-blue-700 dark:text-blue-400 mb-4">
            {phrase(dictionary, "storysplitter_skipped_notice", language)}
          </p>
          <button
            onClick={goToNextStage}
            className="px-6 py-2 bg-[#DB2777] hover:bg-[#BE185D] text-white font-medium rounded-lg transition-all duration-200"
          >
            {phrase(dictionary, "storysplitter_go_to_next_stage", language)}
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="text-center">
        <h2 className="text-2xl font-bold mb-2">{phrase(dictionary, "storysplitter_title", language)}</h2>
        <p className="text-gray-500 dark:text-gray-400 text-sm">
          {phrase(dictionary, "storysplitter_subtitle", language)}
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
            <span className="text-xs text-gray-500 dark:text-gray-400">
              {originalText.length.toLocaleString()} {phrase(dictionary, "chars", language)}
            </span>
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
            {phrase(dictionary, "storysplitter_upload_file_first", language)}
          </p>
        </div>
      )}

      {/* Direct TXT Upload Section */}
      <div className="border-2 border-dashed border-gray-300 dark:border-gray-600 rounded-lg p-6">
        <div className="text-center">
          <Upload className="w-12 h-12 mx-auto mb-3 text-gray-400" />
          <h3 className="text-lg font-medium text-gray-700 dark:text-gray-300 mb-2">
            {phrase(dictionary, "storysplitter_upload_txt", language) || "또는 여기에 TXT 파일을 직접 업로드하세요"}
          </h3>
          <p className="text-sm text-gray-500 dark:text-gray-400 mb-4">
            {phrase(dictionary, "storysplitter_upload_txt_desc", language) || "이전 단계와 무관하게 새 파일을 업로드하여 대체할 수 있습니다"}
          </p>
          <div
            onDrop={handleDrop}
            onDragOver={handleDragOver}
            className="border-2 border-dashed border-gray-300 dark:border-gray-600 rounded-lg p-8 hover:border-[#DB2777] transition-colors cursor-pointer"
            onClick={() => fileInputRef.current?.click()}
          >
            <p className="text-sm text-gray-600 dark:text-gray-400">
              {isUploading ? (
                <span className="flex items-center justify-center gap-2">
                  <div className="animate-spin rounded-full h-4 w-4 border-t-2 border-b-2 border-[#DB2777]"></div>
                  {phrase(dictionary, "upload_loading", language) || "파일 불러오는 중..."}
                </span>
              ) : (
                <>
                  <span className="font-medium">{phrase(dictionary, "upload_dropzone_title", language) || "파일을 여기에 끌어다 놓으세요"}</span>
                  <br />
                  <span className="text-xs">{phrase(dictionary, "upload_dropzone_subtitle", language) || "또는 클릭하여 파일 선택"}</span>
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
        <div>
          <label
            htmlFor="numParts"
            className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300"
          >
            {phrase(dictionary, "storysplitter_num_parts", language)}
          </label>
          <input
            type="number"
            id="numParts"
            min={1}
            max={50}
            value={numParts}
            onChange={(e) => setNumParts(Math.max(1, Math.min(50, parseInt(e.target.value) || 1)))}
            className="w-24 p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#DB2777] focus:border-[#DB2777] focus:outline-none"
          />
        </div>
        <div>
          <label
            htmlFor="guidelines"
            className="block mb-2 text-sm font-medium text-gray-700 dark:text-gray-300"
          >
            {phrase(dictionary, "storysplitter_ai_guidelines", language)}
          </label>
          <textarea
            id="guidelines"
            rows={4}
            value={guidelines}
            onChange={(e) => setGuidelines(e.target.value)}
            className="block w-full p-2.5 text-sm text-gray-900 dark:text-gray-200 bg-white dark:bg-gray-700 rounded-lg border border-gray-300 dark:border-gray-600 focus:ring-[#DB2777] focus:border-[#DB2777] focus:outline-none resize-none scrollbar-hide"
            placeholder={phrase(dictionary, "storysplitter_guidelines_placeholder", language)}
          />
        </div>
      </div>

      {/* Generate Button */}
      <div className="flex items-center justify-center">
        <button
          onClick={handleGenerate}
          disabled={isLoading || !originalText}
          className="px-8 py-3 bg-[#DB2777] hover:bg-[#BE185D] text-white font-medium rounded-lg transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed"
        >
          {isLoading ? phrase(dictionary, "storysplitter_analyzing", language) : phrase(dictionary, "storysplitter_split_story", language)}
        </button>
      </div>

      {/* Error Display */}
      {error && (
        <div
          className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg"
          role="alert"
        >
          <strong className="font-bold">{phrase(dictionary, "storysplitter_error", language)} </strong>
          <span>{typeof error === "string" ? error : JSON.stringify(error)}</span>
        </div>
      )}

      {/* Loader */}
      {isLoading && <Loader dictionary={dictionary} language={language} />}

      {/* Results */}
      {splitResult && !isLoading && (
        <div className="space-y-6">
          <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center gap-4">
            <h3 className="text-xl font-bold text-gray-900 dark:text-gray-100">
              {phrase(dictionary, "storysplitter_cliffhanger_analysis", language)} ({splitResult.parts.length} {phrase(dictionary, "storysplitter_parts", language)})
            </h3>
            <div className="flex gap-2">
              <button
                onClick={handleDownload}
                className="flex items-center gap-2 bg-green-600 hover:bg-green-700 text-white font-medium py-2 px-4 rounded-lg transition-colors"
              >
                <Download className="w-4 h-4" />
                <span>{phrase(dictionary, "storysplitter_download_zip", language)}</span>
              </button>
              <button
                onClick={clearStorySplit}
                className="flex items-center gap-2 bg-red-600 hover:bg-red-700 text-white font-medium py-2 px-4 rounded-lg transition-colors"
              >
                <Trash2 className="w-4 h-4" />
                <span>{phrase(dictionary, "storysplitter_clear", language)}</span>
              </button>
            </div>
          </div>

          <div className="space-y-6 max-h-[100vh] overflow-y-auto pr-2 scrollbar-hide">
            {splitResult.parts.map((part, index) => (
              <div
                key={index}
                className="bg-gray-100 dark:bg-gray-800 rounded-xl overflow-hidden border border-gray-200 dark:border-gray-700"
              >
                {/* Part Header with Summary & Reader Question */}
                <div className="p-4 bg-gray-200 dark:bg-gray-900 border-b border-gray-300 dark:border-gray-700">
                  <h4 className="font-bold text-xl text-[#DB2777] mb-2">
                    {phrase(dictionary, "storysplitter_part", language)} {index + 1}
                  </h4>
                  {part.summary && (
                    <p className="text-sm font-medium text-gray-800 dark:text-gray-200 leading-relaxed mb-2">
                      {part.summary}
                    </p>
                  )}
                  {part.readerQuestion && (
                    <p className="text-sm font-semibold text-amber-600 dark:text-amber-400 italic leading-snug">
                      {part.readerQuestion}
                    </p>
                  )}
                </div>

                {/* Text Snippet */}
                <div className="p-4">
                  <div className="max-h-96 overflow-y-auto scrollbar-hide">
                    <pre className="text-xs text-gray-600 dark:text-gray-300 whitespace-pre-wrap break-words leading-relaxed">
                      {part.text}
                    </pre>
                  </div>
                  <div className="mt-2 text-right text-xs text-gray-400 dark:text-gray-500">
                    {part.text.length.toLocaleString()} {phrase(dictionary, "chars", language)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}