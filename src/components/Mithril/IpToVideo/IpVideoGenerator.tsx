"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, Wand2, AtSign } from "lucide-react";
import { useProject } from "@/contexts/ProjectContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { getProjectJobs, mapJobToClipUpdate } from "../services/firestore/jobQueue";
import { getProps } from "../services/firestore/propDesigner";
import type { PropDocument } from "../services/firestore/types";
import { useVideoOrchestrator, type ClipUpdate } from "../VideoGenerator/useVideoOrchestrator";
import { getProviderOptions, getDefaultProviderId } from "../VideoGenerator/providers";
import type { AspectRatio } from "../VideoGenerator/providers/types";
import { Button } from "@/components/shadcnUI/Button";
import { Textarea } from "@/components/shadcnUI/Textarea";

/** Display-only estimate mirroring mithril-backend/app/services/credits.py's
 *  VIDEO_COST_PER_SECOND. Seedance is deliberately absent — it's priced by
 *  actual output tokens (resolution/duration-dependent), not a flat per-second
 *  rate, so there's no accurate static estimate to show for it. */
const VIDEO_COST_PER_SECOND_USD: Record<string, number> = {
  sora: 0.10,
  veo3: 0.4,
  grok_i2v: 0.05,
  grok_imagine_i2v: 0.05,
};

/** Escapes regex metacharacters in a character name before building a `@Name`
 *  matcher — names are free text and can contain them. */
function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// `\b` is defined in terms of `\w` ([A-Za-z0-9_]), which Hangul isn't part of —
// so `/@이름\b/` never matches at all for a pure-Korean name (both the last
// name character and whatever follows it, even end-of-string, count as
// "non-word", so no boundary ever exists there). Use a negative lookahead for
// "not immediately followed by another name-ish character" instead, which
// works the same for ASCII and CJK text alike.
// eslint-disable-next-line mithril/no-raw-hangul -- Hangul syllable/jamo range in a regex character class, not user-facing text.
const MENTION_STOP_LOOKAHEAD = "(?![\\wㄱ-힣])";

// Matches the provider id union the submit route accepts (src/app/api/video/orchestrator/submit/route.ts).
type ProviderId = "sora" | "veo3" | "seedance" | "grok_i2v" | "grok_imagine_i2v" | "wan_i2v" | "wan22_i2v";

type GenStatus = "idle" | "pending" | "generating" | "completed" | "failed";

type VideoMode = "text-to-video" | "image-to-video";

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
  // #4-issue-list item: show a summary (prompt/provider/duration/aspect ratio/
  // reference image) before actually submitting, instead of firing on click —
  // a failed/misconfigured generation costs real provider credits to redo.
  const [pendingConfirmText, setPendingConfirmText] = useState<string | null>(null);

  // 이미지 → 영상 경로: 먼저 이미지를 만들고, 그 이미지를 영상 생성의 기준 이미지로 쓴다.
  const [mode, setMode] = useState<VideoMode>("text-to-video");
  const [generatedImageUrl, setGeneratedImageUrl] = useState<string | null>(null);
  const [isGeneratingImage, setIsGeneratingImage] = useState(false);
  const [imageError, setImageError] = useState<string | null>(null);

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
      characters.filter(
        (c) => c.name && new RegExp(`@${escapeRegExp(c.name)}${MENTION_STOP_LOOKAHEAD}`, "i").test(text)
      ),
    [characters]
  );

  // Currently-referenced characters, live as the user types — drives the small
  // "which images will this use" preview strip under the prompt box.
  const currentMentioned = useMemo(() => resolveMentionedCharacters(prompt), [prompt, resolveMentionedCharacters]);

  // Union pattern (one capturing group) for splitting the prompt into
  // plain-text / mention segments, so mentions can be rendered as highlighted
  // "tags" — a transparent-text overlay sits behind the real textarea and only
  // paints a colored backdrop under matched `@Name` spans, so the real glyphs
  // (drawn by the actual textarea on top) never shift out of alignment.
  const mentionHighlightPattern = useMemo(() => {
    const names = characters.map((c) => c.name).filter(Boolean);
    if (names.length === 0) return null;
    const alternatives = names.map(escapeRegExp).join("|");
    return new RegExp(`(@(?:${alternatives})${MENTION_STOP_LOOKAHEAD})`, "gi");
  }, [characters]);

  const promptSegments = useMemo(
    () => (mentionHighlightPattern ? prompt.split(mentionHighlightPattern) : [prompt]),
    [prompt, mentionHighlightPattern]
  );

  const overlayRef = useRef<HTMLDivElement | null>(null);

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
      // 이미지 → 영상 모드에서 방금 직접 만든 이미지가 있으면 그게 우선(사용자가 명시적으로
      // 준비한 이미지이므로 @-멘션으로 자동 매칭된 캐릭터 이미지보다 우선한다).
      const imageUrl =
        mode === "image-to-video" && generatedImageUrl
          ? generatedImageUrl
          : withImage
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
    [currentProjectId, providerId, duration, aspectRatio, submitJob, resolveMentionedCharacters, mode, generatedImageUrl]
  );

  // Mirrors doSubmit's own imageUrl resolution so the confirm card previews
  // exactly what will actually be sent.
  const confirmPreviewImage = useMemo(() => {
    if (pendingConfirmText === null) return undefined;
    if (mode === "image-to-video" && generatedImageUrl) return generatedImageUrl;
    const mentioned = resolveMentionedCharacters(pendingConfirmText);
    const withImage = mentioned.find(
      (c) => c.designSheetImageRef || c.referenceImageRef || c.referenceImageRefs?.[0]
    );
    return withImage?.designSheetImageRef || withImage?.referenceImageRef || withImage?.referenceImageRefs?.[0];
  }, [pendingConfirmText, mode, generatedImageUrl, resolveMentionedCharacters]);

  const handleGenerateReferenceImage = useCallback(async () => {
    if (!prompt.trim() || isGeneratingImage) return;
    setIsGeneratingImage(true);
    setImageError(null);
    try {
      const res = await fetch("/api/generate_prop_sheet/generate-image", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: prompt.trim(), aspectRatio }),
      });
      const data = (await res.json()) as { error?: string; imageBase64?: string };
      if (!res.ok) throw new Error(data?.error || "Image generation failed.");
      if (!data.imageBase64) throw new Error("No image was generated.");
      setGeneratedImageUrl(`data:image/jpeg;base64,${data.imageBase64}`);
    } catch (err) {
      setImageError(err instanceof Error ? err.message : String(err));
    } finally {
      setIsGeneratingImage(false);
    }
  }, [prompt, aspectRatio, isGeneratingImage]);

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
      <div className="flex justify-center mb-5">
        <div className="inline-flex items-center gap-1 p-1 rounded-full bg-[#161616] border border-white/[0.14]">
          {(["text-to-video", "image-to-video"] as const).map((m) => (
            <button
              key={m}
              type="button"
              onClick={() => setMode(m)}
              disabled={isBusy}
              className={`min-h-[44px] px-4 rounded-full text-[13px] font-semibold transition-colors disabled:opacity-40 ${
                mode === m ? "bg-[#4A70A9] text-white" : "text-white/60 hover:text-white/90"
              }`}
            >
              {t(m === "text-to-video" ? "mithril_ip_mode_text_to_video" : "mithril_ip_mode_image_to_video")}
            </button>
          ))}
        </div>
      </div>

      <div className="border border-white/[0.14] rounded-2xl bg-[#0E0E0E]/90 backdrop-blur-xl overflow-hidden shadow-[0_30px_90px_rgba(0,0,0,0.55)] p-5 flex flex-col gap-4">
        <div className="relative">
          {/* Mention-highlight backdrop: identical box (padding/border/font) to the
              real textarea, sitting behind it. Its own text is transparent — only
              the semi-transparent chip background behind a matched `@Name` paints
              through, so the real glyphs (drawn by the textarea on top) never move. */}
          <div
            ref={overlayRef}
            aria-hidden="true"
            className="pointer-events-none select-none absolute inset-0 overflow-hidden whitespace-pre-wrap break-words rounded-md border border-transparent px-3 py-2 text-base md:text-sm !text-[15px] text-transparent"
          >
            {promptSegments.map((seg, i) =>
              i % 2 === 1 ? (
                <span key={i} className="rounded-[3px] bg-[rgba(143,171,212,0.35)] [box-shadow:0_0_0_3px_rgba(143,171,212,0.35)]">
                  {seg}
                </span>
              ) : (
                <span key={i}>{seg}</span>
              )
            )}
            {"​"}
          </div>
          <Textarea
            ref={textareaRef}
            value={prompt}
            onChange={handlePromptChange}
            onScroll={(e) => {
              if (overlayRef.current) overlayRef.current.scrollTop = e.currentTarget.scrollTop;
            }}
            placeholder={t("mithril_home_ip_prompt_placeholder")}
            rows={4}
            disabled={isBusy}
            className="relative !text-[15px] bg-transparent border-white/[0.14] text-white placeholder:text-white/30 resize-none"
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
                  className="w-full min-h-[44px] flex items-center gap-1.5 text-left px-3 py-2 text-[13px] text-white/80 hover:bg-white/10"
                >
                  <AtSign size={12} className="text-[#8FABD4]" />
                  {c.name}
                </button>
              ))}
            </div>
          )}
          {characters.length > 0 && mentionMatches.length === 0 && (
            <p className="mt-2.5 mb-1 min-h-[16px] text-[11px] text-white/30">{t("mithril_ip_mention_hint")}</p>
          )}
          {/* #4-issue-list-style follow-up: which character images a `@`-tag will
              actually pull in, shown live as small thumbnails so the user isn't
              guessing. */}
          {currentMentioned.length > 0 && (
            <div className="mt-2 flex items-center gap-1.5 overflow-x-auto pb-0.5">
              {currentMentioned.map((c) => {
                const img = c.designSheetImageRef || c.referenceImageRef || c.referenceImageRefs?.[0];
                return (
                  <div
                    key={c.id}
                    className="shrink-0 flex items-center gap-1.5 pl-1 pr-2.5 py-1 rounded-full bg-[rgba(143,171,212,0.1)] border border-[rgba(143,171,212,0.3)]"
                  >
                    <div className="w-5 h-5 rounded-full overflow-hidden bg-black/40 shrink-0 flex items-center justify-center">
                      {img ? (
                        // eslint-disable-next-line @next/next/no-img-element
                        <img src={img} alt={c.name} className="w-full h-full object-cover" />
                      ) : (
                        <AtSign size={9} className="text-white/30" />
                      )}
                    </div>
                    <span className="text-[11px] text-white/70 max-w-[100px] truncate">{c.name}</span>
                  </div>
                );
              })}
            </div>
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

          {/* Aspect ratio as icon buttons: the little frame shows the shape of the video. */}
          <div role="radiogroup" aria-label="Aspect ratio" className="inline-flex items-center gap-1 rounded-lg border border-white/[0.14] bg-[#161616] p-0.5">
            {(activeProvider?.constraints.aspectRatios ?? []).map((ar) => {
              const [w, h] = String(ar.value).split(":").map(Number);
              const long = 16;
              const frameW = w >= h ? long : Math.round((long * w) / h);
              const frameH = h >= w ? long : Math.round((long * h) / w);
              const selected = aspectRatio === ar.value;
              return (
                <button
                  key={ar.value}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={isBusy}
                  onClick={() => setAspectRatio(ar.value as AspectRatio)}
                  className={`flex items-center gap-2 rounded-md px-2.5 py-1 text-[13px] transition-colors disabled:opacity-40 ${
                    selected ? "bg-[#4A70A9] text-white" : "text-white/70 hover:bg-white/[0.08] hover:text-white"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`inline-block rounded-[3px] border-2 ${selected ? "border-white" : "border-white/60"}`}
                    style={{ width: frameW, height: frameH }}
                  />
                  {ar.label}
                </button>
              );
            })}
          </div>

          {mode === "text-to-video" && (
            <Button
              onClick={() => setPendingConfirmText(prompt)}
              disabled={isBusy || !prompt.trim() || checkingExisting}
              className="ml-auto h-auto px-5 py-2 rounded-full bg-[#4A70A9] hover:bg-[#3A5A87] text-white text-[13px] font-semibold disabled:opacity-40"
            >
              {isBusy && <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />}
              {status === "completed" || status === "failed"
                ? t("mithril_ip_regenerate")
                : t("mithril_ip_generate")}
            </Button>
          )}
        </div>

        {mode === "image-to-video" && (
          <div className="flex flex-col gap-3 rounded-xl border border-white/[0.08] bg-white/[0.02] p-4">
            {/* #3-issue-list item: reuse an already-generated character image with one
                click instead of only being able to @-mention it (text-only) or
                regenerate a fresh reference image from scratch. */}
            {characters.some((c) => c.designSheetImageRef || c.referenceImageRef || c.referenceImageRefs?.[0]) && (
              <div className="flex flex-col gap-1.5">
                <span className="text-[11px] text-white/40">{t("mithril_ip_use_existing_character_hint")}</span>
                <div className="flex gap-2 overflow-x-auto pb-1">
                  {characters
                    .filter((c) => c.designSheetImageRef || c.referenceImageRef || c.referenceImageRefs?.[0])
                    .map((c) => {
                      const img = c.designSheetImageRef || c.referenceImageRef || c.referenceImageRefs?.[0] || "";
                      return (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => setGeneratedImageUrl(img)}
                          disabled={isBusy}
                          title={c.name}
                          className={`shrink-0 w-14 h-14 min-h-[44px] rounded-lg overflow-hidden border-2 transition-colors disabled:opacity-40 ${
                            generatedImageUrl === img ? "border-[#4A70A9]" : "border-white/[0.14] hover:border-white/30"
                          }`}
                        >
                          {/* eslint-disable-next-line @next/next/no-img-element */}
                          <img src={img} alt={c.name} className="w-full h-full object-cover" />
                        </button>
                      );
                    })}
                </div>
              </div>
            )}

            <div className="flex items-center justify-between gap-3">
              <span className="text-[13px] font-semibold text-white/80">
                {t("mithril_ip_step1_generate_image")}
              </span>
              <Button
                onClick={() => void handleGenerateReferenceImage()}
                disabled={!prompt.trim() || isGeneratingImage || isBusy}
                className="h-auto px-4 py-1.5 rounded-full bg-white/10 hover:bg-white/20 text-white text-[13px] font-semibold disabled:opacity-40"
              >
                {isGeneratingImage && <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin inline" />}
                {generatedImageUrl ? t("mithril_ip_regenerate_image") : t("mithril_ip_generate_image")}
              </Button>
            </div>

            <div
              className="relative w-full max-w-[280px] rounded-lg overflow-hidden bg-black/40 border border-white/[0.08]"
              style={{ aspectRatio: aspectRatio === "16:9" ? "16 / 9" : "9 / 16" }}
            >
              {generatedImageUrl ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={generatedImageUrl} alt="" className="w-full h-full object-cover" />
              ) : (
                <div className="w-full h-full flex items-center justify-center text-white/30 text-[12px]">
                  {isGeneratingImage ? <Loader2 className="w-5 h-5 animate-spin" /> : "—"}
                </div>
              )}
            </div>

            {imageError && <p className="text-[13px] text-red-400">{imageError}</p>}

            {generatedImageUrl && (
              <Button
                onClick={() => setPendingConfirmText(prompt)}
                disabled={isBusy || checkingExisting}
                className="h-auto w-full min-h-[44px] px-5 py-2 rounded-full bg-[#4A70A9] hover:bg-[#3A5A87] text-white text-[13px] font-semibold disabled:opacity-40"
              >
                {isBusy && <Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" />}
                {status === "completed" || status === "failed"
                  ? t("mithril_ip_regenerate")
                  : t("mithril_ip_step2_generate_video")}
              </Button>
            )}
          </div>
        )}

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

      {/* #4-issue-list item: confirm-before-submit summary card. */}
      {pendingConfirmText !== null && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 backdrop-blur-sm px-6">
          <div className="w-full max-w-md rounded-2xl border border-white/[0.14] bg-[#0E0E0E] shadow-[0_30px_90px_rgba(0,0,0,0.6)] p-6">
            <h3 className="text-[17px] font-semibold text-white mb-4">{t("mithril_ip_confirm_title")}</h3>
            <div className="flex flex-col gap-3">
              {confirmPreviewImage && (
                <div
                  className="w-full max-w-[220px] mx-auto rounded-lg overflow-hidden bg-black/40 border border-white/[0.14]"
                  style={{ aspectRatio: aspectRatio === "16:9" ? "16 / 9" : "9 / 16" }}
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={confirmPreviewImage} alt="" className="w-full h-full object-cover" />
                </div>
              )}
              <p className="text-[13px] text-white/70 whitespace-pre-wrap line-clamp-4">{pendingConfirmText}</p>
              <div className="flex items-center gap-2 text-[12px] text-white/40">
                <span>{activeProvider?.name}</span>
                <span>·</span>
                <span>{duration}s</span>
                <span>·</span>
                <span>{aspectRatio}</span>
              </div>
              <div className="text-[11px] text-white/30">
                {activeProvider && duration !== null && VIDEO_COST_PER_SECOND_USD[activeProvider.id] !== undefined
                  ? interpolate(t("propdesigner_estimated_cost"), {
                      cost: `$${(VIDEO_COST_PER_SECOND_USD[activeProvider.id] * duration).toFixed(2)}`,
                    })
                  : t("mithril_ip_cost_pending")}
              </div>
            </div>
            <div className="flex gap-2 mt-5">
              <Button
                variant="outline"
                onClick={() => setPendingConfirmText(null)}
                className="flex-1 min-h-[44px] rounded-full border-white/[0.14] text-white/70 hover:text-white hover:bg-white/5"
              >
                {t("mithril_ip_confirm_cancel")}
              </Button>
              <Button
                onClick={() => {
                  const text = pendingConfirmText;
                  setPendingConfirmText(null);
                  void doSubmit(text);
                }}
                className="flex-1 min-h-[44px] rounded-full bg-[#4A70A9] hover:bg-[#3A5A87] text-white font-semibold"
              >
                {t("mithril_ip_confirm_submit")}
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
