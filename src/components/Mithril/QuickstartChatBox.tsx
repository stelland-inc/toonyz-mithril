"use client";

import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { motion, AnimatePresence } from "framer-motion";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { useMithrilAuth } from "@/components/Mithril/auth";
import { createProject } from "@/components/Mithril/services/firestore";
import { savePipelineSettings } from "@/components/Mithril/services/firestore/pipelineSettings";
import { useLanguage } from "@/contexts/LanguageContext";
import { ASPECT_RATIOS } from "@/components/Mithril/VideoGenerator/types";
import type { AspectRatio } from "@/components/Mithril/VideoGenerator/providers/types";
import { ALL_STYLE_IDS, getStyleEntry } from "@/lib/ai/directing-style";
import { GUIDED_STYLES, GUIDED_STYLE_ORDER, type GuidedStyleId } from "@/components/Mithril/Studio/styleConfig";

/**
 * Standalone version of the homepage hero's quick-start chat box (see
 * src/app/page.tsx). Mirrors the homepage's follow-up quickstart modal —
 * same duration/aspect ratio/directing style/visual style pack fields —
 * so the settings step isn't homepage-only.
 */

const HERO_CHAT_PROMPTS = [
  "웹소설을 업로드하거나 스토리 아이디어를 입력하세요. 미쓰릴이 기획하고 영상을 제작합니다.",
  "Upload a web novel or enter your story idea. Mithril plans it and produces the video.",
];

const DEFAULT_EPISODE_COUNT = 8;

// Mirrors the homepage quick-start's duration options (src/app/page.tsx).
const QUICKSTART_DURATIONS = [
  { value: "30s", labelKey: "mithril_home_duration_30s" },
  { value: "60s", labelKey: "mithril_home_duration_60s" },
  { value: "90s", labelKey: "mithril_home_duration_90s" },
] as const;

const MODEL_OPTIONS = [
  { value: "seedance", label: "Seedance 2.5" },
  { value: "veo3", label: "Veo 3" },
] as const;

const SOURCE_TYPE_OPTIONS = [
  { value: "novel", labelKey: "mithril_home_side_novel", projectType: "text-to-video" },
  { value: "webtoon", labelKey: "mithril_home_side_webtoon", projectType: "webtoon-to-video" },
  { value: "manga", labelKey: "mithril_home_side_manga", projectType: "manga-to-video" },
] as const;

// Reuses CharacterSheetGenerator's genre list/labels (charsheet_genre_*) so the
// same names show up consistently later in the pipeline.
const GENRE_OPTIONS = [
  { value: "fantasy", labelKey: "charsheet_genre_fantasy" },
  { value: "sci-fi", labelKey: "charsheet_genre_scifi" },
  { value: "romance", labelKey: "charsheet_genre_romance" },
  { value: "action", labelKey: "charsheet_genre_action" },
  { value: "slice-of-life", labelKey: "charsheet_genre_slice_of_life" },
  { value: "horror", labelKey: "charsheet_genre_horror" },
  { value: "mystery", labelKey: "charsheet_genre_mystery" },
  { value: "isekai", labelKey: "charsheet_genre_isekai" },
] as const;

function nextRandomIndex(current: number, length: number) {
  if (length <= 1) return 0;
  let next = Math.floor(Math.random() * length);
  while (next === current) next = Math.floor(Math.random() * length);
  return next;
}

function useHeroChatPlaceholder() {
  const [text, setText] = useState("");
  const [promptIndex, setPromptIndex] = useState(() => Math.floor(Math.random() * HERO_CHAT_PROMPTS.length));

  useEffect(() => {
    let charIndex = 0;
    let timeout: ReturnType<typeof setTimeout>;
    const full = HERO_CHAT_PROMPTS[promptIndex];

    const type = () => {
      charIndex++;
      setText(full.slice(0, charIndex));
      timeout = charIndex < full.length
        ? setTimeout(type, 34)
        : setTimeout(() => { setText(""); setPromptIndex((i) => nextRandomIndex(i, HERO_CHAT_PROMPTS.length)); }, 2600);
    };
    timeout = setTimeout(type, 34);
    return () => clearTimeout(timeout);
  }, [promptIndex]);

  return text;
}

export default function QuickstartChatBox() {
  const router = useRouter();
  const { user } = useMithrilAuth();
  const { t } = useLanguage();
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const heroPlaceholder = useHeroChatPlaceholder();
  const [storyText, setStoryText] = useState("");
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploadType, setUploadType] = useState<"novel" | "chapter">("novel");
  const [sourceType, setSourceType] = useState<typeof SOURCE_TYPE_OPTIONS[number]["value"]>(SOURCE_TYPE_OPTIONS[0].value);
  const [genre, setGenre] = useState<typeof GENRE_OPTIONS[number]["value"] | null>(null);
  const [selectedModel, setSelectedModel] = useState<typeof MODEL_OPTIONS[number]["value"]>(MODEL_OPTIONS[0].value);
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [modelMenuPos, setModelMenuPos] = useState<{ top: number; left: number } | null>(null);
  const modelButtonRef = useRef<HTMLButtonElement>(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // ── Quickstart settings modal (opened by "Next") — mirrors the homepage's
  // follow-up popup (src/app/page.tsx): duration, aspect ratio, directing
  // style, visual style pack, episode count, custom instruction.
  const [quickstartOpen, setQuickstartOpen] = useState(false);
  const [targetDuration, setTargetDuration] = useState<typeof QUICKSTART_DURATIONS[number]["value"]>(QUICKSTART_DURATIONS[0].value);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("16:9");
  const [aspectPreview, setAspectPreview] = useState<AspectRatio | null>(null);
  const [selectedStyleId, setSelectedStyleId] = useState<string | undefined>(undefined);
  const [visualStyleId, setVisualStyleId] = useState<GuidedStyleId | undefined>(undefined);
  const visualStylePackOptions = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].pack);
  const [episodeCount, setEpisodeCount] = useState(DEFAULT_EPISODE_COUNT);
  const [episodeCountInput, setEpisodeCountInput] = useState(String(DEFAULT_EPISODE_COUNT));
  const [customInstruction, setCustomInstruction] = useState("");

  function toggleModelMenu() {
    if (!modelMenuOpen) {
      const rect = modelButtonRef.current?.getBoundingClientRect();
      if (rect) setModelMenuPos({ top: rect.bottom + 8, left: rect.left });
    }
    setModelMenuOpen((v) => !v);
  }

  async function handleFileSelected(file: File | null) {
    setUploadedFile(file);
    if (!file) return;
    try {
      const text = await file.text();
      setStoryText(text);
    } catch {
      // Non-text files (e.g. images) are left for the user to describe via the textarea.
    }
  }

  function handleSendClick() {
    if (!storyText.trim()) {
      setSubmitError(t("mithril_home_error_no_text"));
      return;
    }
    setSubmitError(null);
    setQuickstartOpen(true);
  }

  async function handleQuickstartSubmit() {
    if (!user) return; // MithrilAuthGate guarantees this in practice.

    setSubmitError(null);
    setSubmitting(true);
    try {
      const projectType = SOURCE_TYPE_OPTIONS.find((opt) => opt.value === sourceType)!.projectType;
      const projectId = await createProject({
        name: storyText.trim().slice(0, 40) || "New project",
        projectType,
        ownerId: user.id,
        ...(selectedStyleId ? { styleId: selectedStyleId } : visualStyleId ? { styleId: visualStyleId } : {}),
      });
      // Firestore's setDoc rejects explicit `undefined` field values, so only
      // include the optional ones when they actually have a value.
      await savePipelineSettings(projectId, {
        targetDuration,
        videoProvider: selectedModel,
        aspectRatio,
        ...(uploadType === "novel" ? { episodeCount } : {}),
        ...(genre ? { genreHint: genre } : {}),
        ...(customInstruction.trim() ? { customInstruction: customInstruction.trim() } : {}),
      });
      try {
        sessionStorage.setItem(
          `mithril_quickstart_text_${projectId}`,
          JSON.stringify({ text: storyText, fileName: uploadedFile?.name || "Story text" })
        );
      } catch (storageErr) {
        console.error("Failed to stage quickstart text in sessionStorage:", storageErr);
        setSubmitError(t("mithril_home_error_project_create"));
        setSubmitting(false);
        return;
      }
      router.push(`/mithril/quickstart?project=${projectId}`);
    } catch (err) {
      console.error("Failed to start quick project:", err);
      setSubmitError(t("mithril_home_error_project_create"));
      setSubmitting(false);
    }
  }

  return (
    <>
    <div className="w-full max-w-[1000px] mx-auto text-center">
      {/* Guide heading — mirrors Stage 1 (ID Converter)'s own intro copy, since
          this box does the same job (get the source text in) before the
          pipeline takes over. */}
      <h1 className="text-[32px] md:text-[40px] font-semibold text-white mb-3 leading-tight">
        {t("id_converter_title")}
      </h1>
      <p className="text-[15px] md:text-[16px] text-white/50 mb-8 max-w-2xl mx-auto">
        {t("id_converter_subtitle")} {t("mithril_stage_story_adaptation_desc")}
      </p>

      {/* Genre picker — sets pipelineSettings.genreHint, consumed downstream by
          Story Splitter/Adaptation as their default (see PipelineSettings type). */}
      <div className="flex items-center justify-center gap-2 flex-wrap mb-3">
        {GENRE_OPTIONS.map((opt) => (
          <button
            key={opt.value}
            type="button"
            onClick={() => setGenre((g) => (g === opt.value ? null : opt.value))}
            disabled={submitting}
            className={`px-3.5 py-1.5 rounded-full text-[13px] font-medium border transition-colors duration-150 disabled:opacity-40 ${
              genre === opt.value
                ? "border-[#619CD1] bg-[#619CD1]/15 text-[#619CD1]"
                : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
            }`}
          >
            {t(opt.labelKey)}
          </button>
        ))}
      </div>

      <div className="border border-white/[0.14] rounded-2xl bg-[#0E0E0E]/90 backdrop-blur-xl overflow-hidden shadow-[0_30px_90px_rgba(0,0,0,0.55)] text-left">
        <div className="flex items-center gap-2 px-5 py-3.5 border-b border-white/[0.08] flex-wrap">
          <span className="text-[14px] font-semibold text-white mr-2">Mithril</span>
          {SOURCE_TYPE_OPTIONS.map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => setSourceType(opt.value)}
              disabled={submitting}
              className={`px-3.5 py-1.5 rounded-lg text-[13px] font-medium border transition-colors duration-150 disabled:opacity-40 ${
                sourceType === opt.value
                  ? "border-[#619CD1] bg-[#619CD1]/15 text-[#619CD1]"
                  : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
              }`}
            >
              {t(opt.labelKey)}
            </button>
          ))}
        </div>

        <div className="px-[22px] h-[80px] flex items-center">
          <textarea
            value={storyText}
            onChange={(e) => setStoryText(e.target.value)}
            placeholder={heroPlaceholder || " "}
            rows={2}
            disabled={submitting}
            className="w-full resize-none bg-transparent min-w-0 text-[16px] md:text-[17px] leading-[1.5] text-white placeholder:text-[#8A8480] outline-none focus:outline-none focus:ring-0 focus:shadow-none border-0"
            style={{ outline: "none", boxShadow: "none" }}
          />
        </div>

        {uploadedFile && (
          <div className="px-[22px] pb-2">
            <span className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-white/[0.14] bg-white/[0.04] text-[12px] text-white/70 max-w-full">
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="flex-shrink-0">
                <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                <polyline points="14 2 14 8 20 8" />
              </svg>
              <span className="truncate max-w-[220px]">{uploadedFile.name}</span>
              <button onClick={() => { setUploadedFile(null); if (fileInputRef.current) fileInputRef.current.value = ""; }} className="text-white/40 hover:text-white flex-shrink-0">✕</button>
            </span>
          </div>
        )}

        {submitError && (
          <div className="px-[22px] pb-2">
            <p className="text-[12px] text-red-400">{submitError}</p>
          </div>
        )}

        <div className="flex items-center gap-2.5 px-4 pb-4 pt-3.5 flex-wrap">
          <input
            ref={fileInputRef}
            type="file"
            className="hidden"
            onChange={(e) => void handleFileSelected(e.target.files?.[0] ?? null)}
          />
          <button
            onClick={() => fileInputRef.current?.click()}
            disabled={submitting}
            className="flex items-center justify-center w-[38px] h-[38px] border border-white/[0.14] rounded-[10px] text-[19px] font-light text-white/70 hover:text-white hover:border-white/[0.3] transition-colors duration-150 flex-shrink-0 disabled:opacity-40"
          >
            +
          </button>
          <div className="relative">
            <button
              ref={modelButtonRef}
              type="button"
              onClick={toggleModelMenu}
              disabled={submitting}
              className="flex items-center gap-2 px-4 py-2.5 border border-white/[0.14] rounded-[10px] text-[14px] text-white/80 hover:text-white hover:border-white/[0.3] transition-colors duration-150 whitespace-nowrap disabled:opacity-40"
            >
              {MODEL_OPTIONS.find((m) => m.value === selectedModel)?.label}
              <svg
                width="9" height="9" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"
                className={`text-white/40 transition-transform duration-200 ${modelMenuOpen ? "rotate-180" : ""}`}
              >
                <polyline points="6 9 12 15 18 9" />
              </svg>
            </button>

            {mounted && createPortal(
              <AnimatePresence>
                {modelMenuOpen && modelMenuPos && (
                  <>
                    <div className="fixed inset-0 z-[60]" onClick={() => setModelMenuOpen(false)} />
                    <motion.div
                      initial={{ opacity: 0, y: -6 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -6 }}
                      transition={{ duration: 0.15 }}
                      style={{ position: "fixed", top: modelMenuPos.top, left: modelMenuPos.left }}
                      className="w-40 rounded-xl border border-white/[0.14] bg-[#141416] backdrop-blur-xl overflow-hidden shadow-[0_20px_50px_rgba(0,0,0,0.5)] z-[70]"
                    >
                      {MODEL_OPTIONS.map((opt) => (
                        <button
                          key={opt.value}
                          type="button"
                          onClick={() => { setSelectedModel(opt.value); setModelMenuOpen(false); }}
                          className={`w-full text-left px-4 py-2.5 text-[13px] transition-colors duration-150 ${
                            opt.value === selectedModel ? "text-white bg-white/[0.06]" : "text-[#9A9490] hover:text-white hover:bg-white/[0.06]"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </motion.div>
                  </>
                )}
              </AnimatePresence>,
              document.body
            )}
          </div>
          <span className="flex-1" />

          <div className="flex items-center rounded-[10px] border border-white/[0.14] p-0.5">
            {([
              { value: "novel", labelKey: "mithril_home_upload_type_novel" },
              { value: "chapter", labelKey: "mithril_home_upload_type_chapter" },
            ] as const).map((opt) => (
              <button
                key={opt.value}
                onClick={() => setUploadType(opt.value)}
                disabled={submitting}
                className={`px-3 py-[7px] rounded-[8px] text-[12px] font-medium whitespace-nowrap transition-colors duration-150 disabled:opacity-40 ${
                  uploadType === opt.value ? "bg-[#619CD1] text-white" : "text-white/50 hover:text-white"
                }`}
              >
                {t(opt.labelKey)}
              </button>
            ))}
          </div>

          <button
            onClick={handleSendClick}
            disabled={submitting}
            className="group flex items-center justify-center w-[38px] h-[38px] rounded-full bg-[#619CD1] hover:bg-[#4A85BA] transition-colors duration-200 flex-shrink-0 disabled:opacity-50"
          >
            {submitting ? (
              <div className="w-4 h-4 border-2 border-white/40 border-t-white rounded-full animate-spin" />
            ) : (
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" className="group-hover:-translate-y-0.5 transition-transform duration-200">
                <path d="M12 19V5M12 5L5.5 11.5M12 5L18.5 11.5" stroke="white" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            )}
          </button>
        </div>
      </div>
    </div>

    {/* ── Quickstart settings popup: duration/aspect ratio/style before creating the project ──
        Mirrors the homepage's quickstart popup (src/app/page.tsx). */}
    <AnimatePresence>
      {quickstartOpen && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm px-6"
          onClick={() => !submitting && setQuickstartOpen(false)}
        >
          <motion.div
            initial={{ opacity: 0, y: 16, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 16, scale: 0.98 }}
            transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-[600px] rounded-2xl border border-white/[0.14] bg-[#0E0E0E] shadow-[0_30px_90px_rgba(0,0,0,0.6)] overflow-hidden text-left"
          >
            <div className="px-6 pt-6 pb-5 border-b border-white/[0.08]">
              <h3 className="text-[18px] font-semibold text-white">{t("mithril_home_quickstart_title")}</h3>
              <p className="text-[13px] text-[#8A8480] mt-1">{t("mithril_home_quickstart_subtitle")}</p>
            </div>

            <div className="px-6 py-5 flex flex-col gap-5 max-h-[60vh] overflow-y-auto">
              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_duration_label")}</p>
                <div className="flex gap-2">
                  {QUICKSTART_DURATIONS.map((opt) => (
                    <button
                      key={opt.value}
                      onClick={() => setTargetDuration(opt.value)}
                      className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                        targetDuration === opt.value
                          ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                          : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                      }`}
                    >
                      {t(opt.labelKey)}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("trailer_aspect_ratio")}</p>
                <div className="flex gap-2">
                  {ASPECT_RATIOS.map((ar) => (
                    <button
                      key={ar.value}
                      onClick={() => {
                        setAspectRatio(ar.value);
                        setAspectPreview((prev) => (prev === ar.value ? null : ar.value));
                      }}
                      className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                        aspectRatio === ar.value
                          ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                          : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                      }`}
                    >
                      {ar.value}
                    </button>
                  ))}
                </div>

                <AnimatePresence initial={false}>
                  {aspectPreview && (
                    <motion.div
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: "auto" }}
                      exit={{ opacity: 0, height: 0 }}
                      transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
                      className="overflow-hidden"
                    >
                      <div className="mt-3 flex items-center justify-center h-[120px] rounded-lg border border-white/[0.08] bg-white/[0.02]">
                        <div
                          className="rounded-md border-2 border-[#619CD1] bg-[#619CD1]/10 flex items-center justify-center flex-shrink-0"
                          style={{ aspectRatio: aspectPreview.replace(":", " / "), height: "82%" }}
                        >
                          <span className="text-[11px] text-white/50 font-medium">{aspectPreview}</span>
                        </div>
                      </div>
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">{t("trailer_directing_style")}</p>
                <select
                  value={selectedStyleId ?? ""}
                  onChange={(e) => {
                    setSelectedStyleId(e.target.value || undefined);
                    if (e.target.value) setVisualStyleId(undefined);
                  }}
                  className="w-full rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[13px] text-white outline-none focus:border-[#619CD1]/60"
                >
                  <option value="" className="bg-[#0E0E0E]">{t("trailer_style_none")}</option>
                  {ALL_STYLE_IDS.map((id) => {
                    const entry = getStyleEntry(id);
                    if (!entry) return null;
                    return (
                      <option key={id} value={id} className="bg-[#0E0E0E]">
                        {entry.preset.displayName} / {t(entry.card.titleKey)}
                      </option>
                    );
                  })}
                </select>
              </div>

              {visualStylePackOptions.length > 0 && (
                <div>
                  <p className="text-[12px] text-[#8A8480] mb-2">{t("trailer_visual_style_pack")}</p>
                  <div className="grid grid-cols-2 gap-2">
                    {visualStylePackOptions.map((id) => {
                      const style = GUIDED_STYLES[id];
                      const selected = visualStyleId === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => {
                            setVisualStyleId(id);
                            setSelectedStyleId(undefined);
                          }}
                          title={style.description}
                          className={`relative flex flex-col items-center justify-center gap-1 h-24 rounded-lg overflow-hidden border px-2 text-center transition-colors ${
                            selected
                              ? "border-[#619CD1] ring-1 ring-[#619CD1] bg-[#619CD1]/10"
                              : style.thumbnail
                                ? "border-white/[0.14] hover:border-white/30"
                                : "border-white/[0.14] border-dashed bg-white/[0.02] hover:border-white/30"
                          }`}
                        >
                          {style.thumbnail ? (
                            <>
                              <Image src={style.thumbnail} alt={style.label} fill className="object-cover" unoptimized />
                              <span className="absolute bottom-0 left-0 right-0 px-1 py-0.5 text-[9px] font-bold text-white text-center bg-black/60">
                                {style.label}
                              </span>
                            </>
                          ) : (
                            <>
                              <span className="text-[12px] font-semibold text-white/80 leading-snug">{style.label}</span>
                              <span className="text-[10px] text-white/35 leading-snug line-clamp-2">{style.description}</span>
                            </>
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}

              {uploadType === "novel" && (
                <div>
                  <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_episode_label")}</p>
                  <input
                    type="number"
                    min={2}
                    max={50}
                    value={episodeCountInput}
                    onChange={(e) => {
                      const raw = e.target.value;
                      setEpisodeCountInput(raw);
                      const parsed = parseInt(raw, 10);
                      if (!Number.isNaN(parsed)) setEpisodeCount(Math.max(2, Math.min(50, parsed)));
                    }}
                    onBlur={() => setEpisodeCountInput(String(episodeCount))}
                    className="w-24 rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[14px] text-white outline-none focus:border-[#619CD1]/60"
                  />
                </div>
              )}

              <div>
                <p className="text-[12px] text-[#8A8480] mb-2">
                  {t("mithril_home_quickstart_instruction_label")} <span className="text-white/30">{t("mithril_home_optional")}</span>
                </p>
                <textarea
                  value={customInstruction}
                  onChange={(e) => setCustomInstruction(e.target.value)}
                  placeholder={t("mithril_home_quickstart_instruction_placeholder")}
                  rows={2}
                  className="w-full resize-none rounded-lg border border-white/[0.14] bg-white/[0.03] px-3 py-2 text-[13px] text-white placeholder:text-white/25 outline-none focus:border-[#619CD1]/60"
                />
              </div>

              {submitError && <p className="text-[12px] text-red-400">{submitError}</p>}
            </div>

            <div className="px-6 pb-6 pt-1 flex items-center gap-3">
              <button
                onClick={() => void handleQuickstartSubmit()}
                disabled={submitting}
                className="flex-1 flex items-center justify-center gap-2 py-3 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-60 disabled:cursor-not-allowed text-white text-[14px] font-semibold transition-colors duration-150"
              >
                {submitting ? t("mithril_home_quickstart_submitting") : t("mithril_home_quickstart_start")}
              </button>
              <button
                onClick={() => setQuickstartOpen(false)}
                disabled={submitting}
                className="px-5 py-3 rounded-xl border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[14px] transition-colors duration-150 disabled:opacity-60"
              >
                {t("mithril_home_cancel")}
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
    </>
  );
}
