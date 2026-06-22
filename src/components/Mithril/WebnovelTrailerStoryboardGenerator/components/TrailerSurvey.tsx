"use client";

import { useState, useRef, useEffect } from "react";
import { useProject } from "@/contexts/ProjectContext";
import { useToast } from "@/hooks/use-toast";
import { Pencil, Download, Upload, Sparkles, AlertTriangle } from "lucide-react";
import type { TrailerOption } from "../../StoryboardGenerator/types";
import type { AdaptedScene } from "@/components/Mithril/services/firestore/types";

interface TrailerSurveyProps {
  onStart: (text: string, option: TrailerOption) => void;
  initialSourceText?: string;
  initialFileName?: string;
  adaptedScenes?: AdaptedScene[];
}

export default function TrailerSurvey({ onStart, initialSourceText, initialFileName, adaptedScenes }: TrailerSurveyProps) {
  const { currentProjectId } = useProject();
  const { toast } = useToast();

  const [sourceText, setSourceText] = useState(initialSourceText || "");
  const [fileName, setFileName] = useState("");

  // Sync when the parent loads the chapter asynchronously
  useEffect(() => {
    if (initialSourceText && !sourceText) {
      setSourceText(initialSourceText);
    }
    if (initialFileName && !fileName) {
      setFileName(initialFileName);
    }
  }, [initialSourceText, initialFileName]);
  const [options, setOptions] = useState<TrailerOption[]>([]);
  const [editedScripts, setEditedScripts] = useState<Record<number, string>>({});
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [isLoading, setIsLoading] = useState(false);

  const txtFileRef = useRef<HTMLInputElement>(null);
  const optionsFileRef = useRef<HTMLInputElement>(null);

  const handleTxtUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    const reader = new FileReader();
    reader.onload = (ev) => {
      setSourceText(ev.target?.result as string);
    };
    reader.readAsText(file);
    e.target.value = "";
  };

  const handleGenerate = async () => {
    if (!sourceText.trim()) {
      toast({ variant: "destructive", title: "웹소설 텍스트를 먼저 업로드하세요." });
      return;
    }
    setIsLoading(true);
    setOptions([]);
    setSelectedId(null);
    try {
      const res = await fetch("/api/storyboard/trailer-options", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sourceText, projectId: currentProjectId, adaptedScenes: adaptedScenes || [] }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Failed to generate trailer options");
      setOptions(data);
      const initial: Record<number, string> = {};
      (data as TrailerOption[]).forEach((opt) => {
        initial[opt.id] = opt.script.join("\n\n");
      });
      setEditedScripts(initial);
    } catch (err) {
      toast({
        variant: "destructive",
        title: "트레일러 옵션 생성 실패",
        description: err instanceof Error ? err.message : "Unknown error",
      });
    } finally {
      setIsLoading(false);
    }
  };

  const handleDownloadOptions = () => {
    if (options.length === 0) return;
    const withEdits = options.map((opt) => ({
      ...opt,
      script: (editedScripts[opt.id] || "")
        .split("\n")
        .map((s) => s.trim())
        .filter((s) => s.length > 0),
    }));
    const blob = new Blob([JSON.stringify(withEdits, null, 2)], { type: "application/json" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = "trailer_options.json";
    link.click();
  };

  const handleUploadOptions = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        const parsed = JSON.parse(ev.target?.result as string);
        if (Array.isArray(parsed)) {
          setOptions(parsed);
          toast({ variant: "success", title: "옵션을 불러왔습니다." });
        }
      } catch {
        toast({ variant: "destructive", title: "파일 파싱 실패" });
      }
    };
    reader.readAsText(file);
    e.target.value = "";
  };

  const handleConfirm = () => {
    const selected = options.find((o) => o.id === selectedId);
    if (!selected) {
      toast({ variant: "destructive", title: "트레일러 옵션을 선택하세요." });
      return;
    }
    const finalScript = (editedScripts[selected.id] || "")
      .split("\n")
      .map((s) => s.trim())
      .filter((s) => s.length > 0);
    onStart(sourceText, { ...selected, script: finalScript });
  };

  return (
    <div className="space-y-6">
      {/* Title */}
      <h1 className="text-2xl font-bold text-center mb-2">
        트레일러 더빙 형식 설정
      </h1>

      {/* File Upload */}
      <div>
        <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-2">
          1. 웹소설 텍스트 파일 입로드 (.txt)
        </label>
        <div className="flex items-center gap-3">
          <input ref={txtFileRef} type="file" accept=".txt" className="hidden" onChange={handleTxtUpload} />
          <button
            onClick={() => txtFileRef.current?.click()}
            className="px-3 py-1.5 bg-gray-100 dark:bg-gray-700 border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300 text-sm rounded-lg hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors"
          >
            Choose File
          </button>
          <span className="text-sm text-gray-600 dark:text-gray-400">
            {fileName || "선택된 파일 없음"}
          </span>
        </div>
        {sourceText && (
          <p className="mt-1.5 text-sm text-green-600 dark:text-green-400">
            Current: {fileName || "unknown"}
          </p>
        )}
      </div>

      {/* Generate Button (before options are loaded) */}
      {options.length === 0 && (
        <div className="flex items-center gap-3">
          <button
            onClick={handleGenerate}
            disabled={isLoading || !sourceText.trim()}
            className="flex items-center gap-2 px-6 py-2.5 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-medium rounded-lg transition-all disabled:opacity-50 disabled:cursor-not-allowed text-sm"
          >
            <Sparkles className="w-4 h-4" />
            {isLoading ? "생성 중..." : "트레일러 옵션 생성"}
          </button>
          <input ref={optionsFileRef} type="file" accept=".json" className="hidden" onChange={handleUploadOptions} />
          <button
            onClick={() => optionsFileRef.current?.click()}
            className="flex items-center gap-2 px-4 py-2.5 text-sm bg-gray-100 dark:bg-gray-700 border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300 rounded-lg hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors"
          >
            <Upload className="w-4 h-4" />
            저장된 옵션 불러오기
          </button>
        </div>
      )}

      {/* Loading spinner */}
      {isLoading && (
        <div className="flex items-center justify-center py-12">
          <div className="animate-spin rounded-full h-10 w-10 border-t-4 border-b-4 border-[#619CD1]" />
        </div>
      )}

      {/* Options */}
      {options.length > 0 && (
        <>
          <p className="text-base font-semibold text-gray-700 dark:text-gray-300">
            트레일러에 어떤 형식의 더빙이 들어갔으면 하나요?
          </p>

          <div className="grid grid-cols-3 gap-4">
            {options.map((option) => {
              const isSelected = selectedId === option.id;
              return (
                <div
                  key={option.id}
                  onClick={() => setSelectedId(option.id)}
                  className={`rounded-xl border cursor-pointer transition-all ${
                    option.flagged
                      ? isSelected
                        ? "border-amber-400 bg-amber-50 dark:bg-amber-950/20"
                        : "border-amber-300 dark:border-amber-600 bg-white dark:bg-gray-800 hover:border-amber-400"
                      : isSelected
                      ? "border-[#619CD1] bg-gray-50 dark:bg-gray-800"
                      : "border-gray-200 dark:border-gray-700 bg-white dark:bg-gray-800 hover:border-[#619CD1]/50"
                  }`}
                >
                  {/* Card Header */}
                  <div className="flex items-start justify-between gap-2 px-4 pt-4 pb-3">
                    <div className="flex flex-col gap-1 min-w-0">
                      <span className="font-semibold text-blue-500 dark:text-blue-400 text-sm leading-snug">
                        옵션 {option.id}: {option.title}
                      </span>
                      <div className="flex items-center gap-1.5 flex-wrap">
                        {option.flagged && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-400 text-[10px] font-medium">
                            <AlertTriangle className="w-3 h-3" />
                            품질 미달
                          </span>
                        )}
                        {option.rubric_avg !== undefined && (
                          <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium ${
                            option.flagged
                              ? "bg-amber-100 dark:bg-amber-900/40 text-amber-700 dark:text-amber-400"
                              : "bg-green-100 dark:bg-green-900/40 text-green-700 dark:text-green-400"
                          }`}>
                            {option.rubric_avg.toFixed(1)}/5
                          </span>
                        )}
                      </div>
                    </div>
                    <span className="flex items-start gap-1 text-[10px] text-gray-400 shrink-0 mt-0.5">
                      <Pencil className="w-3 h-3 mt-0.5" />
                      <span style={{ writingMode: "vertical-rl" }}>수정 가능</span>
                    </span>
                  </div>

                  {/* Rubric critique note */}
                  {option.rubric_scores?.critique && option.rubric_scores.critique !== "Looks good." && option.rubric_scores.critique !== "Judge call failed" && (
                    <p className="mx-4 mb-2 text-[11px] italic text-amber-600 dark:text-amber-400 leading-snug">
                      {option.rubric_scores.critique}
                    </p>
                  )}

                  {/* Script (editable) */}
                  <textarea
                    className="mx-3 mb-3 w-[calc(100%-1.5rem)] h-56 bg-gray-100 dark:bg-gray-700 rounded-lg px-3 py-3 text-xs text-gray-600 dark:text-gray-300 leading-relaxed resize-none focus:outline-none focus:ring-2 focus:ring-[#619CD1]"
                    value={editedScripts[option.id] || ""}
                    onChange={(e) =>
                      setEditedScripts({ ...editedScripts, [option.id]: e.target.value })
                    }
                    onClick={(e) => e.stopPropagation()}
                    onFocus={() => setSelectedId(option.id)}
                  />
                </div>
              );
            })}
          </div>

          {/* Bottom Actions */}
          <div className="flex items-center justify-center gap-4">
            <button
              onClick={handleDownloadOptions}
              className="flex items-center gap-2 px-8 py-3 bg-gray-100 dark:bg-gray-700 border border-gray-300 dark:border-gray-600 text-gray-700 dark:text-gray-300 font-semibold rounded-lg hover:bg-gray-200 dark:hover:bg-gray-600 transition-colors text-sm"
            >
              JSON 다운로드
            </button>
            <button
              onClick={handleConfirm}
              disabled={selectedId === null}
              className="flex items-center gap-2 px-8 py-3 bg-[#619CD1] hover:bg-[#4A84BA] text-white font-semibold rounded-lg transition-all disabled:opacity-50 disabled:cursor-not-allowed text-sm"
            >
              선택한 옵션으로 콘텐티 생성 시작
            </button>
          </div>
        </>
      )}
    </div>
  );
}
