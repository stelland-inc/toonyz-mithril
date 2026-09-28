"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, Wand2, AtSign } from "lucide-react";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { getProjectJobs, mapJobToClipUpdate } from "../services/firestore/jobQueue";
import { getProps } from "../services/firestore/propDesigner";
import type { PropDocument } from "../services/firestore/types";
import { useVideoOrchestrator, type ClipUpdate } from "../VideoGenerator/useVideoOrchestrator";
import { getProviderOptions, getDefaultProviderId } from "../VideoGenerator/providers";
import type { AspectRatio } from "../VideoGenerator/providers/types";
import { Button } from "@/components/shadcnUI/Button";
import { Textarea } from "@/components/shadcnUI/Textarea";

/** Escapes regex metacharacters in a character name before building a `@Name`
 *  matcher — names are free text and can contain them. */
function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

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

  // Characters set up in this project's PropDesigner stage (stage 1 of the
  // ip-to-video pipeline) — @-mentioned here to pull their reference image
  // and/or description into the generation.
  const [characters, setCharacters] = useState<PropDocument[]>([]);
  const [mentionQuery, setMentionQuery] = useState<string | null>(null);
  const [mentionStart, setMentionStart] = useState<number | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const activeProvider = providerOptions.find((p) => p.id === providerId) ?? providerOptions[0];

  useEffect(() => {
    if (!currentProjectId) return;
    getProps(currentProjectId)
      .then((props) => setCharacters(props.filter((p) => p.category === "character")))
      .catch(() => {
        // Non-fatal — @-mention just has nothing to suggest.
      });
  }, [currentProjectId]);

  const mentionMatches = useMemo(() => {
    if (mentionQuery === null) return [];
    const q = mentionQuery.toLowerCase();
    return characters.filter((c) => c.name.toLowerCase().includes(q)).slice(0, 6);
  }, [mentionQuery, characters]);

  function handlePromptChange(e: React.ChangeEvent<HTMLTextAreaElement>) {
    const value = e.target.value;
    setPrompt(value);
    const cursor = e.target.selectionStart ?? value.length;
    const match = /@([\w가-힣]*)$/.exec(value.slice(0, cursor));
    if (match) {
      setMentionQuery(match[1]);
      setMentionStart(cursor - match[0].length);
    } else {
      setMentionQuery(null);
      setMentionStart(null);
    }
  }

  function insertMention(character: PropDocument) {
    if (mentionStart === null) return;
    const cursor = textareaRef.current?.selectionStart ?? prompt.length;
    const before = prompt.slice(0, mentionStart);
    const after = prompt.slice(cursor);
    setPrompt(`${before}@${character.name} ${after}`);
    setMentionQuery(null);
    setMentionStart(null);
    requestAnimationFrame(() => {
      const pos = before.length + character.name.length + 2;
      textareaRef.current?.setSelectionRange(pos, pos);
      textareaRef.current?.focus();
    });
  }

  // Finds every character whose `@Name` appears in the prompt, in character order.
  const resolveMentionedCharacters = useCallback(
    (text: string) =>
      characters.filter((c) => c.name && new RegExp(`@${escapeRegExp(c.name)}\\b`, "i").test(text)),
    [characters]
  );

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

      // Resolve @-mentioned characters: the first one with a generated image
      // becomes the provider's image-to-video reference (providers only take
      // one); any other mentioned characters without an image at least get
      // their text description folded into the prompt so their identity still
      // informs generation.
      const mentioned = resolveMentionedCharacters(text);
      const withImage = mentioned.find(
        (c) => c.designSheetImageRef || c.referenceImageRef || c.referenceImageRefs?.[0]
      );
      const imageUrl = withImage
        ? withImage.designSheetImageRef || withImage.referenceImageRef || withImage.referenceImageRefs?.[0]
        : undefined;
      const textOnly = mentioned.filter((c) => c !== withImage && c.description);
      const finalPrompt = textOnly.length
        ? `${text.trim()} (${textOnly.map((c) => `${c.name}: ${c.description}`).join(". ")})`
        : text.trim();

      try {
        await submitJob({
          projectId: currentProjectId,
          sceneIndex: SCENE_INDEX,
          clipIndex: CLIP_INDEX,
          providerId,
          prompt: finalPrompt,
          duration,
          aspectRatio,
          ...(imageUrl ? { imageUrl } : {}),
        });
      } catch (err) {
        setStatus("failed");
        setError(err instanceof Error ? err.message : String(err));
      }
    },
    [currentProjectId, providerId, duration, aspectRatio, submitJob, resolveMentionedCharacters]
  );

  // One-time, on first load: check whether a job already exists for this
  // project's single clip (revisit case) via a plain fetch — the realtime
  // subscription above only tells us "nothing queued yet" after it decides
  // to, which can't be distinguished from "hasn't loaded yet" from outside.
  // Deliberately does NOT auto-submit on a fresh first visit anymore (unlike
  // Part I's single-stage version): this stage now follows character setup,
  // so the user should get a chance to @-mention a character into the
  // prefilled prompt before the first generation, not have it fire instantly.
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
        <div className="relative">
          <Textarea
            ref={textareaRef}
            value={prompt}
            onChange={handlePromptChange}
            placeholder={t("mithril_home_ip_prompt_placeholder")}
            rows={4}
            disabled={isBusy}
            className="!text-[15px] bg-transparent border-white/[0.14] text-white placeholder:text-white/30 resize-none"
          />
          {mentionMatches.length > 0 && (
            <div className="absolute left-0 right-0 top-full mt-1 z-20 rounded-lg border border-white/[0.14] bg-[#161616] shadow-lg overflow-hidden">
              {mentionMatches.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onMouseDown={(e) => {
                    // mousedown (not click) fires before the textarea's blur,
                    // so the selection/cursor position read in insertMention
                    // is still valid.
                    e.preventDefault();
                    insertMention(c);
                  }}
                  className="w-full flex items-center gap-1.5 text-left px-3 py-2 text-[13px] text-white/80 hover:bg-white/10"
                >
                  <AtSign size={12} className="text-[#619CD1]" />
                  {c.name}
                </button>
              ))}
            </div>
          )}
          {characters.length > 0 && mentionMatches.length === 0 && (
            <p className="mt-1.5 text-[11px] text-white/30">{t("mithril_ip_mention_hint")}</p>
          )}
        </div>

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
