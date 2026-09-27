"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Wand2 } from "lucide-react";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { getProjectJobs, mapJobToClipUpdate } from "../services/firestore/jobQueue";
import { useVideoOrchestrator, type ClipUpdate } from "../VideoGenerator/useVideoOrchestrator";
import { getProviderOptions, getDefaultProviderId } from "../VideoGenerator/providers";
import type { AspectRatio } from "../VideoGenerator/providers/types";
import { Button } from "@/components/shadcnUI/Button";
import { Textarea } from "@/components/shadcnUI/Textarea";

// Matches the provider id union the submit route accepts (src/app/api/video/orchestrator/submit/route.ts).
type ProviderId = "sora" | "veo3" | "seedance" | "grok_i2v" | "grok_imagine_i2v" | "wan_i2v" | "wan22_i2v";

type GenStatus = "idle" | "pending" | "generating" | "completed" | "failed";

// This project type has exactly one clip — a fixed, arbitrary address the
// orchestrator's job-queue plumbing needs, not a real scene/storyboard index.
const SCENE_INDEX = 0;
const CLIP_INDEX = 0;

/**
 * Single-stage "IP → Video" generator: no ingest/adaptation/storyboard — the
 * user types a prompt (captured at project creation as `ipPrompt`) and this
 * screen submits it straight to a VideoProvider, then shows the result.
 * Reopening the project re-checks the job queue instead of resubmitting.
 */
export default function IpVideoGenerator() {
  const { t } = useLanguage();
  const { currentProject, currentProjectId } = useProject();
  const providerOptions = getProviderOptions();

  const [prompt, setPrompt] = useState("");
  const [providerId, setProviderId] = useState<ProviderId>(getDefaultProviderId() as ProviderId);
  const [duration, setDuration] = useState<number | null>(null);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("16:9");
  const [status, setStatus] = useState<GenStatus>("idle");
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checkingExisting, setCheckingExisting] = useState(true);

  const activeProvider = providerOptions.find((p) => p.id === providerId) ?? providerOptions[0];

  // Prefill the editable prompt from the project doc once it loads.
  useEffect(() => {
    if (currentProject?.ipPrompt) setPrompt(currentProject.ipPrompt);
  }, [currentProject?.ipPrompt]);

  // Default duration to the active provider's first supported value once known.
  useEffect(() => {
    if (activeProvider && duration === null) {
      setDuration(activeProvider.constraints.durations[0] ?? 5);
    }
  }, [activeProvider, duration]);

  const applyUpdate = useCallback((update: Pick<ClipUpdate, "status" | "videoUrl" | "error">) => {
    setStatus(update.status === "retrying" ? "generating" : update.status);
    setVideoUrl(update.videoUrl);
    setError(update.error ?? null);
  }, []);

  const handleClipUpdate = useCallback(
    (update: ClipUpdate) => {
      if (update.sceneIndex !== SCENE_INDEX || update.clipIndex !== CLIP_INDEX) return;
      applyUpdate(update);
    },
    [applyUpdate]
  );

  const { submitJob, pendingUpdates, clearPendingUpdates } = useVideoOrchestrator({
    projectId: currentProjectId,
    onClipUpdate: handleClipUpdate,
  });

  // Covers revisiting mid-generation: apply whatever the orchestrator's initial
  // Firestore snapshot already had queued for our single clip.
  useEffect(() => {
    if (pendingUpdates.length === 0) return;
    const mine = pendingUpdates.find((u) => u.sceneIndex === SCENE_INDEX && u.clipIndex === CLIP_INDEX);
    if (mine) applyUpdate(mine);
    clearPendingUpdates();
  }, [pendingUpdates, applyUpdate, clearPendingUpdates]);

  const doSubmit = useCallback(
    async (text: string) => {
      if (!currentProjectId || !text.trim() || duration === null) return;
      setStatus("pending");
      setError(null);
      setVideoUrl(null);
      try {
        await submitJob({
          projectId: currentProjectId,
          sceneIndex: SCENE_INDEX,
          clipIndex: CLIP_INDEX,
          providerId,
          prompt: text.trim(),
          duration,
          aspectRatio,
        });
      } catch (err) {
        setStatus("failed");
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [currentProjectId, providerId, duration, aspectRatio, submitJob]
  );

  // One-time, on first load: check whether a job already exists for this
  // project's single clip (revisit case) via a plain fetch — the realtime
  // subscription above only tells us "nothing queued yet" after it decides
  // to, which can't be distinguished from "hasn't loaded yet" from outside.
  const autoSubmitCheckedRef = useRef(false);
  useEffect(() => {
    if (!currentProjectId || !currentProject || autoSubmitCheckedRef.current || duration === null) return;
    autoSubmitCheckedRef.current = true;
    (async () => {
      try {
        const jobs = await getProjectJobs(currentProjectId);
        const existing = jobs
          .filter(
            (j) => (!j.type || j.type === "video") && j.scene_index === SCENE_INDEX && j.clip_index === CLIP_INDEX
          )
          .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())[0];
        if (existing) {
          applyUpdate(mapJobToClipUpdate(existing));
        } else if (currentProject.ipPrompt?.trim()) {
          void doSubmit(currentProject.ipPrompt);
        }
      } finally {
        setCheckingExisting(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId, currentProject, duration]);

  const isBusy = status === "pending" || status === "generating";

  return (
    <div className="w-full max-w-[820px] mx-auto">
      <h1 className="text-[28px] md:text-[34px] font-semibold text-white mb-2 leading-tight flex items-center gap-2.5">
        <Wand2 className="w-6 h-6 text-[#619CD1]" />
        {t("mithril_ip_stage1")}
      </h1>
      <p className="text-[14px] text-white/50 mb-8">{t("mithril_ip_stage1_desc")}</p>

      <div className="border border-white/[0.14] rounded-2xl bg-[#0E0E0E]/90 backdrop-blur-xl overflow-hidden shadow-[0_30px_90px_rgba(0,0,0,0.55)] p-5 flex flex-col gap-4">
        <Textarea
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          placeholder={t("mithril_home_ip_prompt_placeholder")}
          rows={4}
          disabled={isBusy}
          className="!text-[15px] bg-transparent border-white/[0.14] text-white placeholder:text-white/30 resize-none"
        />

        <div className="flex flex-wrap items-center gap-3">
          <select
            value={providerId}
            onChange={(e) => {
              setProviderId(e.target.value as ProviderId);
              setDuration(null);
            }}
            disabled={isBusy}
            className="px-3 py-1.5 rounded-lg text-[13px] bg-[#161616] border border-white/[0.14] text-white/80 disabled:opacity-40"
          >
            {providerOptions.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>

          <select
            value={duration ?? ""}
            onChange={(e) => setDuration(Number(e.target.value))}
            disabled={isBusy}
            className="px-3 py-1.5 rounded-lg text-[13px] bg-[#161616] border border-white/[0.14] text-white/80 disabled:opacity-40"
          >
            {activeProvider?.constraints.durations.map((d) => (
              <option key={d} value={d}>
                {d}s
              </option>
            ))}
          </select>

          <select
            value={aspectRatio}
            onChange={(e) => setAspectRatio(e.target.value as AspectRatio)}
            disabled={isBusy}
            className="px-3 py-1.5 rounded-lg text-[13px] bg-[#161616] border border-white/[0.14] text-white/80 disabled:opacity-40"
          >
            {(activeProvider?.constraints.aspectRatios ?? []).map((ar) => (
              <option key={ar.value} value={ar.value}>
                {ar.label}
              </option>
            ))}
          </select>

          <Button
            onClick={() => void doSubmit(prompt)}
            disabled={isBusy || !prompt.trim() || checkingExisting}
            className="ml-auto h-auto px-5 py-2 rounded-full bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[13px] font-semibold disabled:opacity-40"
          >
            {isBusy && <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />}
            {status === "completed" || status === "failed"
              ? t("mithril_ip_regenerate")
              : t("mithril_ip_generate")}
          </Button>
        </div>

        {error && <p className="text-[13px] text-red-400">{error}</p>}

        <div className="relative rounded-xl overflow-hidden bg-black/40 border border-white/[0.08]" style={{ aspectRatio: aspectRatio === "16:9" ? "16 / 9" : "9 / 16", maxHeight: 480 }}>
          {status === "completed" && videoUrl ? (
            <video src={videoUrl} controls autoPlay loop className="w-full h-full object-contain" />
          ) : (
            <div className="w-full h-full flex flex-col items-center justify-center gap-2 text-white/40 text-[13px]">
              {checkingExisting ? (
                <Loader2 className="w-5 h-5 animate-spin" />
              ) : isBusy ? (
                <>
                  <Loader2 className="w-5 h-5 animate-spin" />
                  {t(status === "pending" ? "mithril_ip_status_pending" : "mithril_ip_status_generating")}
                </>
              ) : status === "failed" ? (
                t("mithril_ip_status_failed")
              ) : (
                t("mithril_ip_status_idle")
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
