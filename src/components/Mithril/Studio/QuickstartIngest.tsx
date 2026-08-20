"use client";

import { useEffect, useRef } from "react";
import { Loader2, AlertTriangle, ArrowLeft } from "lucide-react";
import { CostProvider } from "../CostContext";
import { StageSidebarProvider } from "../StageSidebarContext";
import { MithrilProvider, useMithril } from "../MithrilContext";
import { useGuidedIngest } from "./hooks/useGuidedIngest";

/**
 * Headless bridge for the homepage "quick start" flow (#homepage-chatbox):
 * the project + pipeline settings already exist in Firestore (written by the
 * homepage before navigating here), and the original text is staged in
 * sessionStorage under `mithril_quickstart_text_{projectId}`. This page picks
 * it up, drives the same upload → glossary → ID conversion → story split
 * chain as the guided Studio's InputStep, then jumps straight to Stage 3
 * (Character Design) — no intermediate review screens.
 */
function QuickstartIngestContent() {
  const { currentProjectId, setCurrentStage } = useMithril();
  const { phase, error, progress, run, reset } = useGuidedIngest();
  const startedRef = useRef(false);
  const textRef = useRef<{ text: string; fileName: string } | null>(null);

  useEffect(() => {
    if (!currentProjectId || startedRef.current) return;
    const key = `mithril_quickstart_text_${currentProjectId}`;
    let staged: { text: string; fileName: string } | null = null;
    try {
      const raw = sessionStorage.getItem(key);
      staged = raw ? JSON.parse(raw) : null;
    } catch {
      staged = null;
    }
    if (!staged?.text) return;
    textRef.current = staged;
    startedRef.current = true;
    void run(staged.text, { fileName: staged.fileName });
  }, [currentProjectId, run]);

  useEffect(() => {
    if (phase !== "done" || !currentProjectId) return;
    try {
      sessionStorage.removeItem(`mithril_quickstart_text_${currentProjectId}`);
    } catch {
      // ignore
    }
    void setCurrentStage(3);
  }, [phase, currentProjectId, setCurrentStage]);

  const handleRetry = () => {
    reset();
    startedRef.current = false;
    if (textRef.current) {
      startedRef.current = true;
      void run(textRef.current.text, { fileName: textRef.current.fileName });
    }
  };

  const statusLabel =
    phase === "uploading"
      ? "원고를 업로드하는 중..."
      : phase === "converting"
        ? "캐릭터 ID를 분석하는 중..."
        : phase === "splitting"
          ? "스토리를 분할하는 중..."
          : phase === "done"
            ? "캐릭터 디자인으로 이동하는 중..."
            : "준비하는 중...";

  return (
    <div className="min-h-screen bg-[#0A0A0A] text-white flex items-center justify-center px-6">
      <div className="w-full max-w-md flex flex-col items-center gap-5 text-center">
        {phase === "error" ? (
          <>
            <div className="w-12 h-12 rounded-full bg-red-500/10 flex items-center justify-center">
              <AlertTriangle className="text-red-400" size={22} />
            </div>
            <div>
              <p className="text-[15px] font-semibold text-white mb-1">진행에 실패했어요</p>
              <p className="text-[13px] text-white/50">{error || "알 수 없는 오류가 발생했습니다."}</p>
            </div>
            <div className="flex items-center gap-3 mt-2">
              <button
                onClick={handleRetry}
                className="px-5 py-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[13px] font-semibold transition-colors"
              >
                다시 시도
              </button>
              <a
                href="/"
                className="flex items-center gap-1.5 px-5 py-2 rounded-lg border border-white/10 text-white/60 hover:text-white hover:border-white/20 text-[13px] transition-colors"
              >
                <ArrowLeft size={14} /> 홈으로
              </a>
            </div>
          </>
        ) : (
          <>
            <Loader2 className="animate-spin text-[#619CD1]" size={30} />
            <div>
              <p className="text-[15px] font-semibold text-white mb-1">{statusLabel}</p>
              {phase === "converting" && progress && progress.totalChunks > 0 && (
                <p className="font-mono text-[12px] text-white/40">
                  {progress.completedChunks} / {progress.totalChunks} chunks
                </p>
              )}
              <p className="text-[13px] text-white/40 mt-1">잠시만 기다려주세요 — 자동으로 다음 단계로 이동합니다.</p>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

export default function QuickstartIngest() {
  return (
    <CostProvider>
      <StageSidebarProvider>
        <MithrilProvider>
          <QuickstartIngestContent />
        </MithrilProvider>
      </StageSidebarProvider>
    </CostProvider>
  );
}
