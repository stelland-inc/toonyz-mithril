"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import Image from "next/image";
import { motion, AnimatePresence } from "framer-motion";
import { AlertTriangle, ArrowLeft, FileText, Square, BookText, Shell, ImagePlay, Wand2 } from "lucide-react";
import { useMithrilAuth } from "@/components/Mithril/auth";
import { createProject, getProject } from "@/components/Mithril/services/firestore";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { CostProvider } from "./CostContext";
import { StageSidebarProvider } from "./StageSidebarContext";
import { MithrilProvider, useMithril } from "./MithrilContext";
import { useGuidedIngest } from "./Studio/hooks/useGuidedIngest";
import { useGuidedAdaptation } from "./Studio/hooks/useGuidedAdaptation";
import { useGuidedDesign } from "./Studio/hooks/useGuidedDesign";
import { useGuidedStoryboard } from "./Studio/hooks/useGuidedStoryboard";
import { useGuidedPropBgDesign } from "./Studio/hooks/useGuidedPropBgDesign";
import { useGuidedFrames } from "./Studio/hooks/useGuidedFrames";
import { useGuidedEpisodes } from "./Studio/hooks/useGuidedEpisodes";
import { GUIDED_PART_INDEX } from "./Studio/guidedConfig";
import { clampEpisodeCount } from "./Studio/guidedEpisodes";
import { GUIDED_STYLES, GUIDED_STYLE_ORDER, type GuidedStyleId } from "./Studio/styleConfig";
import VisualStylePackGrid from "./Studio/VisualStylePackGrid";
import PipelineProgress from "./Studio/PipelineProgress";
import { seedMockLaterStages } from "./Studio/seedMockLaterStages";
import { savePipelineSettings } from "./services/firestore/pipelineSettings";
import { getChapter } from "./services/firestore/chapter";
import { deleteStorySplits } from "./services/firestore/storySplitter";
import { updateProject } from "./services/firestore/projects";
import { ASPECT_RATIOS } from "./VideoGenerator/types";
import type { AspectRatio } from "./VideoGenerator/providers/types";
import { ALL_STYLE_IDS, getStyleEntry } from "@/lib/ai/directing-style";

/**
 * Standalone version of the homepage hero's quick-start chat box (see
 * src/app/page.tsx). Sending a message stays on THIS page/box — no route
 * change: it creates the project, then runs ingest → adaptation right inside
 * the same box, growing it into a conversation thread (status → adaptation
 * summary → yes/no approval → settings → character/video choice → automation)
 * until the guided pipeline is done, at which point it finally hands off to
 * the real Studio (/mithril?project=...&stage=...).
 */

type ChoiceMode = "character-setup" | "direct-video";

type PipelineStep =
  | "ingest"
  | "adaptation"
  | "design"
  | "storyboard"
  | "propbg"
  | "frames"
  | "episodes"
  | "done";

const DIRECT_VIDEO_STEP_ORDER: PipelineStep[] = [
  "ingest",
  "adaptation",
  "design",
  "storyboard",
  "propbg",
  "frames",
];

const CHARACTER_SETUP_STEP_ORDER: PipelineStep[] = ["ingest", "adaptation", "design"];

const STEP_LABEL_KEYS: Record<PipelineStep, TranslationKey> = {
  ingest: "mithril_quickstart_step_ingest",
  adaptation: "mithril_quickstart_step_adaptation",
  design: "mithril_quickstart_step_design",
  storyboard: "mithril_quickstart_step_storyboard",
  propbg: "mithril_quickstart_step_propbg",
  frames: "mithril_quickstart_step_frames",
  episodes: "mithril_quickstart_step_episodes" as TranslationKey,
  done: "mithril_quickstart_step_done",
};

const STEP_ERROR_LABEL_KEYS: Record<Exclude<PipelineStep, "done">, TranslationKey> = {
  ingest: "mithril_quickstart_step_error_ingest",
  adaptation: "mithril_quickstart_step_error_adaptation",
  design: "mithril_quickstart_step_error_design",
  storyboard: "mithril_quickstart_step_error_storyboard",
  propbg: "mithril_quickstart_step_error_propbg",
  frames: "mithril_quickstart_step_error_frames",
  episodes: "mithril_quickstart_step_error_episodes" as TranslationKey,
};

// Fixed bilingual rotation (typewriter hint) — both strings show regardless
// of app language, so this isn't locale-switched UI copy.
const HERO_CHAT_PROMPTS = [
  // eslint-disable-next-line mithril/no-raw-hangul -- see comment above
  "웹소설을 업로드하거나 스토리 아이디어를 입력하세요. 미쓰릴이 기획하고 영상을 제작합니다.",
  "Upload a web novel or enter your story idea. Mithril plans it and produces the video.",
];

// Novel → Video project variants, same options as the new-project screen.
const NOVEL_VARIANTS = [
  { type: "text-to-video", label: "General", nsfw: false },
  { type: "text-to-video-nsfw", label: "NSFW", nsfw: true },
  { type: "text-to-video-anime-bg", label: "General (3D BG)", nsfw: false },
  { type: "text-to-video-nsfw-anime-bg", label: "NSFW (3D BG)", nsfw: true },
] as const;
type NovelVariantType = (typeof NOVEL_VARIANTS)[number]["type"];

const SOURCE_TYPE_OPTIONS = [
  {
    value: "novel",
    // Whole picker card is painted with this image, under a 60% black overlay.
    cardBackground: "/samples/thumbnails/novel-bg.jpg",
    labelKey: "mithril_home_side_novel",
    descriptionKey: "project_type_text_to_video_desc",
    projectType: "text-to-video",
    // Like webtoon / manga: starts on the new-project page (variant + project name) first.
    expertHref: "/mithril/new-project?category=novel-to-video",
    icon: BookText,
    // Notion #6: a real webnovel-page/webtoon-panel/manga-panel sample per
    // card was requested. This one is an existing novel-cover sample; the
    // other three are AI-generated representative panels (nano_banana) since
    // no real licensed webtoon/manga/IP art exists in the repo.
    thumbnail: "/samples/thumbnails/주인공들이 동물센터로 쳐들어왔다.jpg",
  },
  {
    value: "webtoon",
    // Whole picker card is painted with this image, under a 60% black overlay.
    cardBackground: "/samples/thumbnails/webtoon-bg.jpg",
    labelKey: "mithril_home_side_webtoon",
    descriptionKey: "project_type_webtoon_to_video_desc",
    projectType: "webtoon-to-video",
    // Image pages, not text: starts in the same place as expert mode (new-project page ->
    // image pipeline) instead of the story adaptation agent.
    expertHref: "/mithril/new-project?category=webtoon-to-video",
    icon: Shell,
    thumbnail: "/samples/thumbnails/webtoon-sample.jpg",
  },
  {
    value: "manga",
    // Whole picker card is painted with this image, under a 60% black overlay.
    cardBackground: "/samples/thumbnails/manga-bg.jpg",
    labelKey: "mithril_home_side_manga",
    descriptionKey: "project_type_manga_to_video_desc",
    projectType: "manga-to-video",
    expertHref: "/mithril/new-project?category=manga-to-video",
    icon: ImagePlay,
    thumbnail: "/samples/thumbnails/manga-sample.jpg",
  },
  // No source upload, no adaptation pipeline — just a prompt that generates one
  // video directly (Higgsfield-style). Handled as an early-return branch in
  // handleSendClick() below, never touches the ingest/adaptation useEffect chain.
  {
    value: "ip",
    // Whole picker card is painted with this image, under a 60% black overlay.
    cardBackground: "/samples/thumbnails/ip-bg.jpg",
    labelKey: "mithril_home_side_ip",
    descriptionKey: "project_type_ip_to_video_desc",
    projectType: "ip-to-video",
    icon: Wand2,
    thumbnail: "/samples/thumbnails/ip-sample.jpg",
  },
] as const;

// Settings popup option lists — same fields the old pre-project popup asked
// for, now asked after the worker approves the adaptation instead.
const QUICKSTART_DURATIONS = [
  { value: "30s", labelKey: "mithril_home_duration_30s" },
  { value: "60s", labelKey: "mithril_home_duration_60s" },
  { value: "90s", labelKey: "mithril_home_duration_90s" },
] as const;

const MODEL_OPTIONS = [
  { value: "seedance", label: "Seedance 2.5" },
  { value: "veo3", label: "Veo 3" },
] as const;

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

const DEFAULT_EPISODE_COUNT = 8;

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

// A single assistant message — rises/fades in like a real chatbot reply so the
// ingest → adaptation → approval → choice sequence reads as a conversation
// instead of a static status panel.
function AssistantBubble({ children }: { children: ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
      className="flex items-start gap-2 max-w-[90%]"
    >
      <div className="w-6 h-6 rounded-full bg-[#619CD1]/15 flex items-center justify-center flex-shrink-0 mt-0.5">
        <span className="text-[10px] font-bold text-[#619CD1]">M</span>
      </div>
      <div className="rounded-xl rounded-tl-sm bg-white/[0.06] px-3.5 py-2.5 text-[13px] text-white/85 leading-relaxed">
        {children}
      </div>
    </motion.div>
  );
}

function QuickstartChatBoxContent() {
  const router = useRouter();
  const { user } = useMithrilAuth();
  const { t } = useLanguage();
  const { currentProjectId, setCurrentStage, storySplitter, startStorySplit, clearStoryAdaptation } = useMithril();
  const { currentProject, setCurrentProject } = useProject();

  const heroPlaceholder = useHeroChatPlaceholder();
  const [storyText, setStoryText] = useState("");
  const [projectName, setProjectName] = useState("");
  const [novelVariant, setNovelVariant] = useState<NovelVariantType>("text-to-video");
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const transcriptRef = useRef<HTMLDivElement>(null);
  const [uploadType, setUploadType] = useState<"novel" | "chapter">("novel");
  const [sourceType, setSourceType] = useState<typeof SOURCE_TYPE_OPTIONS[number]["value"]>(SOURCE_TYPE_OPTIONS[0].value);
  // Gates the box behind an upfront "what do you want to make?" choice — shown
  // on every fresh mount, before any text input. Selecting a card sets
  // sourceType and dismisses this; the small tab row below stays available
  // afterward in case they change their mind.
  const [sourcePickerOpen, setSourcePickerOpen] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // Once a project exists, the box stops accepting new compose input and
  // grows into a conversation thread instead — see the render below.
  // Deliberately its OWN state, not `currentProjectId !== null`: that context
  // is app-global and can already hold a project from wherever the worker
  // was before landing on this page, which would flash straight into the
  // conversation view for a project this box never created.
  const [locked, setLocked] = useState(false);

  const ingest = useGuidedIngest();
  const adaptation = useGuidedAdaptation();
  const design = useGuidedDesign();
  const storyboard = useGuidedStoryboard();
  const propBg = useGuidedPropBgDesign();
  const frames = useGuidedFrames();
  // Episodes 2..N (adaptation + storyboard each, sequentially) once episode 1 is done.
  const episodes = useGuidedEpisodes({ adaptation, storyboard });

  const [mode, setMode] = useState<ChoiceMode | null>(null);
  const [showChoice, setShowChoice] = useState(false);
  const [step, setStep] = useState<PipelineStep>("ingest");

  // ── Chat-style adaptation approval (question → settings) ──────────────────
  // "아니요" has no separate UI step — the worker just types feedback straight
  // into the persistent input bar, same as any other message.
  const [approvalStep, setApprovalStep] = useState<"question" | "settings">("question");
  // Growing transcript of what the worker has typed (initial story + any
  // later feedback) — rendered above the persistent input, chat-style.
  // `fileName` is set when the message's text came from an uploaded file
  // rather than being typed — that bubble shows the file name instead of
  // the raw file content by default.
  const [sentMessages, setSentMessages] = useState<{ text: string; fileName?: string }[]>([]);
  // Long messages (e.g. a pasted manuscript) start clamped; click toggles per-message.
  const [expandedMessageIndices, setExpandedMessageIndices] = useState<Set<number>>(new Set());
  // Set right when the worker stops a running step — distinguishes "I stopped
  // this" from a real failure in the shared error bubble below, since both
  // land in the same guided-hook `phase: "error"`.
  const [cancelledStep, setCancelledStep] = useState<Exclude<PipelineStep, "done"> | null>(null);
  // True while a stop request is in flight — disables repeat clicks and swaps the
  // in-bubble button label to "stopping…".
  const [stopping, setStopping] = useState(false);

  // ── Settings popup fields ──────────────────────────────────────────────
  const [genre, setGenre] = useState<typeof GENRE_OPTIONS[number]["value"] | null>(null);
  const [selectedModel, setSelectedModel] = useState<typeof MODEL_OPTIONS[number]["value"]>(MODEL_OPTIONS[0].value);
  const [targetDuration, setTargetDuration] = useState<typeof QUICKSTART_DURATIONS[number]["value"]>(QUICKSTART_DURATIONS[0].value);
  const [aspectRatio, setAspectRatio] = useState<AspectRatio>("16:9");
  const [aspectPreview, setAspectPreview] = useState<AspectRatio | null>(null);
  const [selectedStyleId, setSelectedStyleId] = useState<string | undefined>(undefined);
  const [visualStyleId, setVisualStyleId] = useState<GuidedStyleId | undefined>(undefined);
  const visualStylePackOptions = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].pack);
  const [episodeCount, setEpisodeCount] = useState(DEFAULT_EPISODE_COUNT);
  const [episodeCountInput, setEpisodeCountInput] = useState(String(DEFAULT_EPISODE_COUNT));
  const [customInstruction, setCustomInstruction] = useState("");
  const [savingSettings, setSavingSettings] = useState(false);
  const [settingsError, setSettingsError] = useState<string | null>(null);

  const ingestStartedRef = useRef(false);
  const textRef = useRef<{ text: string; fileName: string } | null>(null);
  const adaptationStartedRef = useRef(false);
  const designStartedRef = useRef(false);
  const storyboardStartedRef = useRef(false);
  const framesStartedRef = useRef(false);
  const episodesStartedRef = useRef(false);

  // ── Re-split for the entered episode count ─────────────────────────────────
  // Ingest splits before the count is known (it is asked in the settings popup),
  // so a count > 1 re-splits the persisted chapter text and re-adapts episode 1.
  const [resplitting, setResplitting] = useState(false);
  const [resplitError, setResplitError] = useState<string | null>(null);
  const resplitTargetRef = useRef(1);
  // True once the settings popup was answered, so approving the (re-made) adaptation
  // goes straight to the landing-spot choice instead of asking the settings again.
  const settingsSavedRef = useRef(false);
  // Blocks a second createProject while the first send is still in flight (or navigating) —
  // state-based `submitting` lags a render behind rapid clicks / Enter presses.
  const sendLockRef = useRef(false);

  // The pack chosen in the settings popup wins over the (possibly stale) context value.
  const resolvedStyleId =
    visualStyleId ??
    (currentProject?.styleId && currentProject.styleId in GUIDED_STYLES
      ? (currentProject.styleId as GuidedStyleId)
      : GUIDED_STYLE_ORDER[0]);

  // Adaptation finished but the worker hasn't answered the approval question
  // yet — declared up top (ahead of every handler/effect that reads it) so
  // there's no ambiguity about initialization order.
  const adaptationAwaitingNext = step === "adaptation" && adaptation.phase === "done" && !showChoice;
  // Whether the persistent input bar accepts a message right now — true
  // before the first send, and again whenever the worker is asked whether
  // the adaptation looks right (free text there = "no, change this").
  const awaitingFeedback = adaptationAwaitingNext && approvalStep === "question";
  const inputEnabled = !locked ? !submitting : awaitingFeedback;
  // Adaptation is the only step with a backend cancel endpoint today.
  const canStop =
    locked &&
    ((step === "adaptation" && adaptation.phase === "running") ||
      (step === "episodes" && episodes.phase === "running"));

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

  // First send: creates the project and immediately starts ingest — the rest
  // of the guided pipeline (adaptation, approval, settings, choice,
  // automation) all renders inline above as the box grows into a
  // conversation. Later sends (while the worker is asked whether the
  // adaptation looks right): free text there just means "no, change this".
  // Picking "IP → Video" skips the chat/adaptation screen entirely: create the project and open
  // its generator page, where the prompt is written. (Doing it from the picker is why this is not
  // folded into handleSendClick, which needs typed text.)
  const startIpProject = async () => {
    if (!user || sendLockRef.current) return;
    sendLockRef.current = true;
    setSubmitError(null);
    setSubmitting(true);
    try {
      const projectId = await createProject({
        name: "New project",
        projectType: "ip-to-video",
        ownerId: user.id,
      });
      // Stage 2 = the video generator (prompt -> video). Characters (stage 1) stay one step back.
      router.push(`/mithril?project=${projectId}&stage=2`);
    } catch (err) {
      console.error("Failed to start IP video project:", err);
      setSubmitError(t("mithril_home_error_project_create"));
      sendLockRef.current = false;
      setSubmitting(false);
    }
  };

  async function handleSendClick() {
    const text = storyText.trim();

    if (!locked && sourceType === "novel" && !projectName.trim()) {
      setSubmitError(t("mithril_home_error_no_title"));
      return;
    }

    if (!text) {
      setSubmitError(t("mithril_home_error_no_text"));
      return;
    }

    if (locked) {
      if (!(adaptationAwaitingNext && approvalStep === "question")) return;
      setSentMessages((m) => [...m, { text }]);
      setStoryText("");
      handleRetryAdaptation();
      return;
    }

    if (!user) return; // MithrilAuthGate guarantees this in practice.

    // "IP → Video": no source upload, no ingest/adaptation pipeline — create
    // the project and hand off straight to its single generator stage, which
    // does the actual prompt→video submission. Returns before `textRef.current`/
    // `setLocked(true)` are touched, so none of the ingest/adaptation/etc.
    // useEffects below (all gated on those) ever fire for this path.
    if (sourceType === "ip") {
      if (sendLockRef.current) return;
      sendLockRef.current = true;
      setSubmitError(null);
      setSubmitting(true);
      try {
        const projectId = await createProject({
          name: text.slice(0, 40) || "New project",
          projectType: "ip-to-video",
          ownerId: user.id,
          ipPrompt: text,
        });
        // Stay "submitting" on success: the route change can take a while, and re-enabling the
        // button here let repeated clicks create one project per click.
        router.push(`/mithril?project=${projectId}&stage=1`);
      } catch (err) {
        console.error("Failed to start IP video project:", err);
        setSubmitError(t("mithril_home_error_project_create"));
        sendLockRef.current = false;
        setSubmitting(false);
      }
      return;
    }

    if (sendLockRef.current) return;
    sendLockRef.current = true;
    setSubmitError(null);
    setSubmitting(true);
    try {
      const projectType =
        sourceType === "novel"
          ? novelVariant
          : SOURCE_TYPE_OPTIONS.find((opt) => opt.value === sourceType)!.projectType;
      const projectId = await createProject({
        name: (sourceType === "novel" ? projectName.trim() : "") || text.slice(0, 40) || "New project",
        projectType,
        ownerId: user.id,
      });
      const project = await getProject(projectId, { id: user.id, role: user.role });
      if (!project) {
        setSubmitError(t("mithril_home_error_project_create"));
        sendLockRef.current = false;
        return;
      }
      textRef.current = { text, fileName: uploadedFile?.name || "Story text" };
      setSentMessages([{ text, fileName: uploadedFile?.name }]);
      setStoryText("");
      setCurrentProject(project);
      setLocked(true);
    } catch (err) {
      console.error("Failed to start quick project:", err);
      setSubmitError(t("mithril_home_error_project_create"));
      sendLockRef.current = false;
    } finally {
      setSubmitting(false);
    }
  }

  // ── Step 1: ingest ─────────────────────────────────────────────────────
  useEffect(() => {
    if (!currentProjectId || ingestStartedRef.current || !textRef.current) return;
    ingestStartedRef.current = true;
    void ingest.run(textRef.current.text, { fileName: textRef.current.fileName });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentProjectId]);

  useEffect(() => {
    if (ingest.phase !== "done") return;
    setStep("adaptation");
  }, [ingest.phase]);

  // ── Step 2: adaptation ─────────────────────────────────────────────────
  useEffect(() => {
    if (step !== "adaptation" || adaptationStartedRef.current) return;
    adaptationStartedRef.current = true;
    void adaptation.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  // Only advance to design once the worker has picked a landing spot.
  useEffect(() => {
    if (step === "adaptation" && adaptation.phase === "done" && mode) setStep("design");
  }, [step, adaptation.phase, mode]);

  // ── Step 3: character design ─────────────────────────────────────────────
  useEffect(() => {
    if (step !== "design" || designStartedRef.current || design.hydrating) return;
    designStartedRef.current = true;
    // character-setup: land on the sheet with empty image boxes (no auto-generation).
    void design.selectStyleAndRun(resolvedStyleId, {
      skipAutoGenerate: mode === "character-setup",
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, design.hydrating]);

  // "Set Up Characters" lands on Stage 3; "Generate Video Directly" keeps going.
  // setCurrentStage() only self-navigates when the CURRENT url already has a
  // ?project= param — this page never does, so the router.push here is what
  // actually leaves the quickstart box for the real Studio.
  useEffect(() => {
    if (step !== "design" || design.phase !== "done") return;
    if (mode === "character-setup") {
      setCurrentStage(3);
      router.push(`/mithril?project=${currentProjectId}&stage=3`);
    } else if (mode === "direct-video") {
      setStep("storyboard");
    }
  }, [step, design.phase, mode, setCurrentStage, currentProjectId, router]);

  // ── Step 4: storyboard (direct-video only) ───────────────────────────────
  useEffect(() => {
    if (step !== "storyboard" || storyboardStartedRef.current) return;
    storyboardStartedRef.current = true;
    void storyboard.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  useEffect(() => {
    if (step === "storyboard" && storyboard.phase === "done") setStep("propbg");
  }, [step, storyboard.phase]);

  // ── Step 5: prop & background design (direct-video only) ─────────────────
  useEffect(() => {
    if (step !== "propbg" || propBg.phase !== "idle" || propBg.hydrating) return;
    void propBg.run();
  }, [step, propBg.phase, propBg.hydrating]);

  useEffect(() => {
    if (step === "propbg" && propBg.phase === "done") setStep("frames");
  }, [step, propBg.phase]);

  // ── Step 6: frame images (direct-video only) ──────────────────────────────
  useEffect(() => {
    if (step !== "frames" || framesStartedRef.current || frames.hydrating) return;
    if (!frames.items.some((it) => it.status === "pending")) {
      setStep(episodes.totalEpisodes > 1 ? "episodes" : "done");
      return;
    }
    framesStartedRef.current = true;
    void frames.generateFrames();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, frames.hydrating, frames.items]);

  useEffect(() => {
    if (step === "frames" && frames.phase === "done") {
      setStep(episodes.totalEpisodes > 1 ? "episodes" : "done");
    }
  }, [step, frames.phase, episodes.totalEpisodes]);

  // ── Step 6b: episodes 2..N (direct-video, multi-episode only) ───────────────
  useEffect(() => {
    if (step !== "episodes" || episodesStartedRef.current) return;
    episodesStartedRef.current = true;
    episodes.run();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  useEffect(() => {
    if (step === "episodes" && episodes.phase === "done") setStep("done");
  }, [step, episodes.phase]);

  // Re-split finished: drop the stale (whole-story) episode-1 adaptation and redo it
  // on the new part 0, then the usual approval question comes back.
  useEffect(() => {
    if (!resplitting) return;
    if (storySplitter.error) {
      setResplitting(false);
      setResplitError(storySplitter.error);
      return;
    }
    if (storySplitter.isLoading || !storySplitter.result) return;
    setResplitting(false);
    void (async () => {
      await clearStoryAdaptation(GUIDED_PART_INDEX);
      adaptation.reset();
      adaptationStartedRef.current = true;
      void adaptation.run();
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resplitting, storySplitter.isLoading, storySplitter.result, storySplitter.error]);

  // ── Step 7: land on Stage 8 (Video Gen) — generation itself stays manual ──
  useEffect(() => {
    if (step !== "done") return;
    setCurrentStage(8);
    router.push(`/mithril?project=${currentProjectId}&stage=8`);
  }, [step, setCurrentStage, currentProjectId, router]);

  // ── Error attribution ─────────────────────────────────────────────────────
  const errorStep: Exclude<PipelineStep, "done"> | null =
    resplitError || (step === "episodes" && episodes.phase === "error")
      ? "episodes"
      : step === "episodes"
        ? null
        : ingest.phase === "error"
      ? "ingest"
      : adaptation.phase === "error"
        ? "adaptation"
        : design.phase === "error"
          ? "design"
          : storyboard.phase === "error"
            ? "storyboard"
            : propBg.phase === "error"
              ? "propbg"
              : frames.phase === "error"
                ? "frames"
                : null;

  const errorMessage =
    errorStep === "episodes"
      ? resplitError ?? `${episodes.error ?? ""} (${episodes.currentEpisode}/${episodes.totalEpisodes})`
      : errorStep === "ingest"
      ? ingest.error
      : errorStep === "adaptation"
        ? adaptation.error
        : errorStep === "design"
          ? design.error
          : errorStep === "storyboard"
            ? storyboard.error
            : errorStep === "propbg"
              ? propBg.error
              : errorStep === "frames"
                ? frames.error
                : null;

  const handleRetry = () => {
    setCancelledStep(null);
    if (errorStep === "episodes") {
      if (resplitError) {
        setResplitError(null);
        void beginResplit(resplitTargetRef.current);
      } else {
        episodes.retry();
      }
      return;
    }
    if (errorStep === "ingest") {
      ingest.reset();
      ingestStartedRef.current = false;
      if (textRef.current) {
        ingestStartedRef.current = true;
        void ingest.run(textRef.current.text, { fileName: textRef.current.fileName });
      }
      return;
    }
    if (errorStep === "adaptation") {
      adaptation.reset();
      adaptationStartedRef.current = false;
      void adaptation.run();
      adaptationStartedRef.current = true;
      return;
    }
    if (errorStep === "design") {
      design.reset();
      designStartedRef.current = false;
      void design.selectStyleAndRun(resolvedStyleId, {
        skipAutoGenerate: mode === "character-setup",
      });
      designStartedRef.current = true;
      return;
    }
    if (errorStep === "storyboard") {
      storyboard.reset();
      storyboardStartedRef.current = false;
      void storyboard.run();
      storyboardStartedRef.current = true;
      return;
    }
    if (errorStep === "propbg") {
      propBg.reset();
      return;
    }
    if (errorStep === "frames") {
      frames.reset();
      framesStartedRef.current = false;
      void frames.generateFrames();
      framesStartedRef.current = true;
      return;
    }
  };

  // Only the adaptation step has a backend cancel endpoint wired up today
  // (see useStoryAdaptationOrchestrator.cancelJob); the send/stop button only
  // offers this while that step is the one actually running.
  const handleStopClick = () => {
    if (stopping) return;
    setStopping(true);
    if (step === "episodes") {
      setCancelledStep("episodes");
      void episodes.cancel().finally(() => setStopping(false));
      return;
    }
    setCancelledStep("adaptation");
    void adaptation.cancel().finally(() => setStopping(false));
  };

  // Feedback typed into the persistent input while awaiting approval — just
  // re-runs the (mocked) adaptation and loops back to the same question.
  const handleRetryAdaptation = () => {
    adaptation.reset();
    adaptationStartedRef.current = false;
    void adaptation.run();
    adaptationStartedRef.current = true;
  };

  // Quick-reply chip — the deterministic "yes" path, alongside free typing.
  const handleProceedClick = () => {
    setSentMessages((m) => [...m, { text: t("mithril_quickstart_chat_proceed") }]);
    if (settingsSavedRef.current) {
      // Settings were already answered (this is the re-made episode-1 adaptation).
      setShowChoice(true);
      return;
    }
    setApprovalStep("settings");
  };

  // "예" on the settings popup — persists settings, then reveals the choice.
  // Splits the persisted chapter text into `count` parts; the effect above takes over
  // once the splitter settles. Falls back to resplitError on any failure.
  const beginResplit = async (count: number) => {
    if (!currentProjectId) return;
    resplitTargetRef.current = count;
    setResplitError(null);
    try {
      const chapter = await getChapter(currentProjectId);
      const text = chapter?.content;
      if (!text?.trim()) throw new Error("No story text found to split into episodes.");
      await deleteStorySplits(currentProjectId);
      adaptation.reset(); // hides the adaptation result + settings popup while splitting
      setApprovalStep("question");
      // startStorySplit flips the splitter to loading synchronously, before the
      // flag below is set, so the effect can never see the previous result.
      const pending = startStorySplit(text, "", count);
      setResplitting(true);
      await pending;
    } catch (err) {
      setResplitting(false);
      setResplitError(err instanceof Error ? err.message : "Failed to split the story into episodes.");
    }
  };

  const handleSettingsSubmit = async () => {
    if (!currentProjectId) return;
    setSettingsError(null);
    setSavingSettings(true);
    try {
      // Episode count is only offered (and only meaningful) for novel-to-video;
      // page-based sources and trailers stay single-piece.
      const isEpisodic = Boolean(currentProject?.projectType?.startsWith("text-to-video"));
      const totalEpisodes = isEpisodic ? clampEpisodeCount(episodeCount) : 1;
      await savePipelineSettings(currentProjectId, {
        targetDuration,
        videoProvider: selectedModel,
        aspectRatio,
        ...(isEpisodic ? { episodeCount: totalEpisodes } : {}),
        ...(genre ? { genreHint: genre } : {}),
        ...(customInstruction.trim() ? { customInstruction: customInstruction.trim() } : {}),
      });
      const chosenStyleId = selectedStyleId ?? visualStyleId;
      if (chosenStyleId) {
        await updateProject(currentProjectId, { styleId: chosenStyleId });
        // updateProject doesn't touch ProjectContext; keep it in sync so guided design reads the pick.
        if (currentProject) setCurrentProject({ ...currentProject, styleId: chosenStyleId });
      }
      settingsSavedRef.current = true;
      if (totalEpisodes > 1 && (storySplitter.result?.parts.length ?? 1) !== totalEpisodes) {
        // Ingest split the story into ONE part (the count wasn't known yet). Split it
        // for real now and redo episode 1 on its own slice; the choice appears after.
        await beginResplit(totalEpisodes);
        return;
      }
      setShowChoice(true);
    } catch (err) {
      console.error("Failed to save quickstart settings:", err);
      setSettingsError(t("mithril_home_error_project_create"));
    } finally {
      setSavingSettings(false);
    }
  };

  const multiEpisode = episodes.totalEpisodes > 1;
  const stepOrder: PipelineStep[] =
    mode === "direct-video"
      ? multiEpisode
        ? [...DIRECT_VIDEO_STEP_ORDER, "episodes"]
        : DIRECT_VIDEO_STEP_ORDER
      : CHARACTER_SETUP_STEP_ORDER;
  const stepIndex = stepOrder.indexOf(step);
  // Adaptation and the ID-conversion part of ingest are the two long-running
  // waits, so their labels cycle through a few honest rephrasings
  // (PipelineProgress rotates them) instead of sitting frozen for minutes.
  const episodeProgressLabel =
    step === "episodes" && episodes.currentEpisode > 0
      ? `${interpolate(
          t("mithril_quickstart_episode_progress" as TranslationKey) || "Episode {current}/{total} in progress",
          { current: String(episodes.currentEpisode), total: String(episodes.totalEpisodes) },
        )}${episodes.stage ? ` · ${t(STEP_ERROR_LABEL_KEYS[episodes.stage])}` : ""}`
      : null;
  const statusLabel: string | string[] =
    resplitting
      ? t("mithril_quickstart_status_splitting")
      : episodeProgressLabel
      ? episodeProgressLabel
      : step === "ingest" && ingest.phase === "uploading"
      ? t("mithril_quickstart_status_uploading")
      : step === "ingest" && ingest.phase === "converting"
        ? [
            t("mithril_quickstart_status_converting"),
            t("mithril_quickstart_status_converting_alt1"),
            t("mithril_quickstart_status_converting_alt2"),
          ]
        : step === "ingest" && ingest.phase === "splitting"
          ? t("mithril_quickstart_status_splitting")
          : step === "adaptation"
            ? [
                t("mithril_quickstart_step_adaptation"),
                t("mithril_quickstart_step_adaptation_alt1"),
                t("mithril_quickstart_step_adaptation_alt2"),
              ]
            : step === "design"
              ? [
                  t("mithril_quickstart_step_design"),
                  t("mithril_quickstart_step_design_alt1"),
                  t("mithril_quickstart_step_design_alt2"),
                ]
              : t(STEP_LABEL_KEYS[step]);

  return (
    <div className="w-full max-w-[1100px] mx-auto text-center">
      {/* Entry gate — shown on every fresh mount, before any input. Same visual
          language as the homepage's trailer/series intro modal (page.tsx), just
          with 4 cards instead of 2. No outside-click/Escape dismissal: picking
          one is the only way through, same as that modal. No portal needed —
          this page's own wrapper (app/mithril/video/page.tsx) has no transformed
          ancestor for `fixed` to get trapped in. */}
      {sourcePickerOpen && (
        <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/60 backdrop-blur-sm px-6">
          <div className="relative w-full max-w-[692px] rounded-2xl border border-white/[0.14] bg-[#0E0E0E] shadow-[0_30px_90px_rgba(0,0,0,0.6)] px-8 pt-16 pb-9 text-left">
            <button
              type="button"
              onClick={() => {
                // Go back to wherever the user came from; fall back to home when there is no history.
                if (typeof window !== "undefined" && window.history.length > 1) router.back();
                else router.push("/");
              }}
              className="absolute top-4 left-5 flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[13px] text-white/60 hover:text-white hover:bg-white/[0.06] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#619CD1]"
            >
              <ArrowLeft size={16} />
              {t("back")}
            </button>
            <span className="text-[11px] font-medium tracking-[0.18em] text-[#619CD1] border border-[#619CD140] px-1.5 py-0.5 rounded uppercase">
              MITHRIL
            </span>
            <h2 className="mt-4 text-[22px] md:text-[26px] font-semibold text-white">
              {t("mithril_quickstart_picker_title")}
            </h2>

            <div className="mt-6 grid grid-cols-1 sm:grid-cols-2 gap-3">
              {SOURCE_TYPE_OPTIONS.map((opt) => {
                const cardBackground = "cardBackground" in opt ? opt.cardBackground : undefined;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => {
                      // Every card leaves this page: webnovel / webtoon / manga open the new-project
                      // page, IP opens the IP video generator.
                      if ("expertHref" in opt && opt.expertHref) {
                        router.push(opt.expertHref);
                        return;
                      }
                      void startIpProject();
                    }}
                    className={`group text-left rounded-xl border border-white/[0.14] hover:border-[#619CD1]/70 bg-white/[0.02] hover:bg-[#619CD1]/[0.08] transition-all duration-200 px-5 py-[30px] flex flex-col gap-3 ${
                      cardBackground ? "relative overflow-hidden" : ""
                    }`}
                  >
                    {cardBackground && (
                      <>
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={cardBackground}
                          alt=""
                          aria-hidden="true"
                          className="absolute inset-0 h-full w-full object-cover transition-transform duration-500 group-hover:scale-105"
                        />
                        <span aria-hidden="true" className="absolute inset-0 bg-black/70" />
                      </>
                    )}
                    <span className="relative">
                      <span className="block text-[20px] leading-tight font-semibold text-white mb-1.5">{t(opt.labelKey)}</span>
                      <span className="block text-[12.5px] text-white/50 leading-[1.4]">{t(opt.descriptionKey)}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}

      <h1 className="text-[32px] md:text-[40px] font-semibold text-white mb-3 leading-tight">
        {t("id_converter_title")}
      </h1>
      <p className="text-[15px] md:text-[16px] text-white/50 mb-8 max-w-2xl mx-auto">
        {t("id_converter_subtitle")}
      </p>

      <div className="flex flex-col min-h-[337px] border border-white/[0.14] rounded-2xl bg-[#0E0E0E]/90 backdrop-blur-xl overflow-hidden shadow-[0_30px_90px_rgba(0,0,0,0.55)] text-left">
        <div className="flex items-center gap-2 px-5 py-3.5 border-b border-white/[0.08] flex-wrap">
          <span className="text-[14px] font-semibold text-white mr-2">Mithril</span>
          {/* Webtoon / manga / IP are chosen in the entry popup and open their own pages, so only the
              novel tab stays here. */}
          {SOURCE_TYPE_OPTIONS.filter((opt) => opt.value === "novel").map((opt) => (
            <button
              key={opt.value}
              type="button"
              onClick={() => setSourceType(opt.value)}
              disabled={submitting || locked}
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

        {!locked ? (
          <>
            {sourceType === "novel" && (
              <div className="px-[22px] pt-5 flex flex-col gap-4">
                <div>
                  <p className="text-[13px] text-white/60 mb-2">{t("mithril_home_select_variant")}</p>
                  <div className="flex flex-wrap gap-2">
                    {NOVEL_VARIANTS.map((variant) => (
                      <button
                        key={variant.type}
                        type="button"
                        onClick={() => setNovelVariant(variant.type)}
                        disabled={submitting}
                        className={`px-4 py-2 rounded-full text-[13px] font-medium border transition-colors duration-150 disabled:opacity-40 flex items-center gap-2 ${
                          novelVariant === variant.type
                            ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                            : "border-white/[0.14] text-white/70 hover:text-white hover:border-white/30"
                        }`}
                      >
                        {variant.label}
                        {variant.nsfw && (
                          <span className="rounded px-1.5 py-0.5 text-[10px] font-bold bg-red-500/20 text-red-300">18+</span>
                        )}
                      </button>
                    ))}
                  </div>
                </div>
                <div>
                  <p className="text-[13px] text-white/60 mb-2">{t("mithril_home_project_name")}</p>
                  <input
                    type="text"
                    value={projectName}
                    onChange={(e) => setProjectName(e.target.value)}
                    placeholder={t("mithril_home_project_name_placeholder")}
                    disabled={submitting}
                    maxLength={80}
                    className="w-full rounded-lg bg-white/[0.04] border border-white/[0.14] px-3.5 py-2.5 text-[14px] text-white placeholder:text-[#8A8480] outline-none focus:border-[#619CD1]/60 disabled:opacity-40"
                  />
                </div>
              </div>
            )}
          <div className="px-[22px] h-[110px] flex items-center">
            <textarea
              value={storyText}
              onChange={(e) => setStoryText(e.target.value)}
              placeholder={
                sourceType === "ip"
                  ? t("mithril_home_ip_prompt_placeholder")
                  : heroPlaceholder || " "
              }
              rows={3}
              disabled={submitting}
              className="w-full resize-none bg-transparent min-w-0 text-[16px] md:text-[17px] leading-[1.5] text-white placeholder:text-[#8A8480] outline-none focus:outline-none focus:ring-0 focus:shadow-none border-0"
              style={{ outline: "none", boxShadow: "none" }}
            />
          </div>
          </>
        ) : (
          <div className="px-[22px] py-4 flex flex-col gap-3 max-h-[460px] overflow-y-auto">
            {/* Growing transcript of everything the worker has sent — initial
                story, then any later feedback typed into the same input. */}
            {sentMessages.map((msg, i) => {
              // A file-sourced message always collapses to its file name —
              // the raw file content isn't useful to see at a glance. A long
              // typed message clamps to 4 lines instead. Both toggle on click.
              const isFile = !!msg.fileName;
              const isLong = !isFile && msg.text.length > 140;
              const isCollapsible = isFile || isLong;
              const isExpanded = expandedMessageIndices.has(i);
              const toggleExpanded = () =>
                setExpandedMessageIndices((prev) => {
                  const next = new Set(prev);
                  if (next.has(i)) next.delete(i);
                  else next.add(i);
                  return next;
                });
              return (
                <motion.div
                  key={i}
                  initial={{ opacity: 0, y: 10 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.25, ease: [0.16, 1, 0.3, 1] }}
                  onClick={isCollapsible ? toggleExpanded : undefined}
                  className={`self-end max-w-[85%] rounded-xl rounded-tr-sm bg-[#619CD1]/15 px-3.5 py-2 text-[13px] text-white/90 whitespace-pre-wrap ${
                    isCollapsible ? "cursor-pointer" : ""
                  } ${isLong && !isExpanded ? "line-clamp-4" : ""}`}
                >
                  {isFile && !isExpanded ? (
                    <span className="flex items-center gap-1.5">
                      <FileText size={13} className="flex-shrink-0" />
                      <span className="truncate">{msg.fileName}</span>
                    </span>
                  ) : (
                    msg.text
                  )}
                  {isCollapsible && (
                    <span className="mt-1 block text-[11px] font-medium text-[#619CD1]">
                      {isExpanded
                        ? t("mithril_quickstart_chat_collapse")
                        : t("mithril_quickstart_chat_expand")}
                    </span>
                  )}
                </motion.div>
              );
            })}

            {errorStep ? (
              <AssistantBubble>
                {cancelledStep === errorStep ? (
                  <div className="flex items-center gap-2 text-white/60 mb-1">
                    <Square size={12} fill="currentColor" stroke="none" className="flex-shrink-0" />
                    <p className="text-[13px] font-medium">
                      {interpolate(t("mithril_quickstart_stopped_step"), { step: t(STEP_ERROR_LABEL_KEYS[errorStep]) })}
                    </p>
                  </div>
                ) : (
                  <div className="flex items-center gap-2 text-red-400 mb-1">
                    <AlertTriangle size={14} className="flex-shrink-0" />
                    <p className="text-[13px] font-medium">
                      {interpolate(t("mithril_quickstart_error_step_failed"), { step: t(STEP_ERROR_LABEL_KEYS[errorStep]) })}
                    </p>
                  </div>
                )}
                {cancelledStep !== errorStep && (
                  <p className="text-[12px] text-white/50 mb-2">{errorMessage || t("mithril_quickstart_error_unknown")}</p>
                )}
                <button
                  onClick={handleRetry}
                  className="px-4 py-1.5 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white text-[12px] font-semibold transition-colors"
                >
                  {t("mithril_quickstart_retry")}
                </button>
              </AssistantBubble>
            ) : (
              <>
                {/* Running-status bubble — covers ingest, adaptation, and (once a
                    landing spot is chosen) the post-choice automation too. */}
                {!adaptationAwaitingNext && !(showChoice && !mode) && (
                  <AssistantBubble>
                    <PipelineProgress
                      steps={stepOrder.map((s) => t(STEP_LABEL_KEYS[s]))}
                      currentIndex={Math.max(stepIndex, 0)}
                      currentLabel={statusLabel}
                      detail={
                        step === "ingest" && ingest.phase === "converting" && ingest.progress && ingest.progress.totalChunks > 0
                          ? `${ingest.progress.completedChunks} / ${ingest.progress.totalChunks}`
                          : undefined
                      }
                    />
                    {canStop && (
                      <button
                        type="button"
                        onClick={handleStopClick}
                        disabled={stopping}
                        className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-white/[0.18] bg-white/[0.06] px-3.5 py-1.5 text-[12px] font-semibold text-white/85 transition-colors hover:bg-white/[0.12] disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <Square size={11} fill="currentColor" stroke="none" className="flex-shrink-0" />
                        {stopping ? t("mithril_quickstart_stopping" as TranslationKey) : t("bgsheet_stop")}
                      </button>
                    )}
                  </AssistantBubble>
                )}

                {/* Adaptation result — its own bubble, like a finished chatbot reply. */}
                {adaptationAwaitingNext && (
                  <AssistantBubble>
                    <p className="text-white/80 mb-2">{t("mithril_quickstart_chat_adaptation_intro")}</p>
                    {adaptation.result && (
                      <div className="flex flex-col gap-2">
                        <div className="flex gap-2">
                          <span className="text-white/40 w-16 flex-shrink-0">{t("mithril_quickstart_chat_genre")}</span>
                          <span className="text-white/80">{adaptation.result.genre}</span>
                        </div>
                        <div className="flex gap-2">
                          <span className="text-white/40 w-16 flex-shrink-0">{t("mithril_quickstart_chat_duration")}</span>
                          <span className="text-white/80">{adaptation.result.estimatedTotalDuration}</span>
                        </div>
                        <div className="flex gap-2">
                          <span className="text-white/40 w-16 flex-shrink-0">{t("mithril_quickstart_chat_characters")}</span>
                          <span className="text-white/80">{adaptation.result.characterSummary.join(", ")}</span>
                        </div>
                        <div className="flex gap-2">
                          <span className="text-white/40 w-16 flex-shrink-0">{t("mithril_quickstart_chat_scenes")}</span>
                          <span className="text-white/80">{adaptation.result.adaptedScenes.map((s) => s.sceneTitle).join(" · ")}</span>
                        </div>
                        {adaptation.result.adaptationNotes && (
                          <div className="flex gap-2">
                            <span className="text-white/40 w-16 flex-shrink-0">{t("mithril_quickstart_chat_notes")}</span>
                            <span className="text-white/60">{adaptation.result.adaptationNotes}</span>
                          </div>
                        )}
                      </div>
                    )}
                  </AssistantBubble>
                )}

                {/* Follow-up question — its own bubble. The worker answers by
                    typing into the persistent input below (free text = "no,
                    change this") or tapping the quick-reply chip (= "yes"). */}
                {adaptationAwaitingNext && approvalStep === "question" && (
                  <AssistantBubble>
                    <p>{t("mithril_quickstart_chat_approve_question")}</p>
                  </AssistantBubble>
                )}

                {/* Landing-spot choice — presented as the assistant's next message. */}
                {showChoice && !mode && (
                  <AssistantBubble>
                    <p className="mb-2">{t("mithril_quickstart_choice_subheading")}</p>
                    <div className="flex flex-col sm:flex-row gap-2.5">
                      <button
                        type="button"
                        onClick={() => {
                          setMode("character-setup");
                          // Dev-only: fills stages 4-8 (storyboard/props/backgrounds/
                          // image-gen/video-gen) with fixture data in the background so
                          // the stepper is explorable right away. No-op unless
                          // NEXT_PUBLIC_MITHRIL_MOCK_PIPELINE=true (see seedMockLaterStages.ts).
                          if (currentProjectId) {
                            void seedMockLaterStages(currentProjectId).catch((err) => {
                              console.error("Mock later-stage seeding failed:", err);
                            });
                          }
                        }}
                        className="group flex-1 rounded-xl border border-white/[0.14] hover:border-[#619CD1]/60 bg-white/[0.02] hover:bg-[#619CD1]/[0.06] transition-colors duration-150 overflow-hidden flex flex-col text-left"
                      >
                        <div className="w-full aspect-[16/9] bg-black/40 overflow-hidden">
                          <img src="/images/quickstart-character-sheet-preview.png" alt="" className="w-full h-full object-cover" />
                        </div>
                        <div className="p-3">
                          <p className="text-[13px] font-semibold text-white mb-1">{t("mithril_quickstart_choice_character_title")}</p>
                          <p className="text-[11px] text-white/50 leading-[1.5]">{t("mithril_quickstart_choice_character_desc")}</p>
                        </div>
                      </button>
                      <button
                        type="button"
                        onClick={() => setMode("direct-video")}
                        className="group flex-1 rounded-xl border border-white/[0.14] hover:border-[#619CD1]/60 bg-white/[0.02] hover:bg-[#619CD1]/[0.06] transition-colors duration-150 overflow-hidden flex flex-col text-left"
                      >
                        <div className="w-full aspect-[16/9] bg-black/40 overflow-hidden">
                          <video src="/images/quickstart-direct-video-preview.mp4" className="w-full h-full object-cover" autoPlay muted loop playsInline />
                        </div>
                        <div className="p-3">
                          <p className="text-[13px] font-semibold text-white mb-1">{t("mithril_quickstart_choice_video_title")}</p>
                          <p className="text-[11px] text-white/50 leading-[1.5]">{t("mithril_quickstart_choice_video_desc")}</p>
                        </div>
                      </button>
                    </div>
                  </AssistantBubble>
                )}
              </>
            )}
          </div>
        )}

        {submitError && (
          <div className="px-[22px] pb-2">
            <p className="text-[12px] text-red-400">{submitError}</p>
          </div>
        )}

        {!locked ? (
          <div className="mt-auto flex items-center gap-2.5 px-4 pb-4 pt-3.5 flex-wrap">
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
            {uploadedFile && (
              <span className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-white/[0.14] bg-white/[0.04] text-[12px] text-white/70 max-w-full">
                <span className="truncate max-w-[160px]">{uploadedFile.name}</span>
                <button onClick={() => { setUploadedFile(null); if (fileInputRef.current) fileInputRef.current.value = ""; }} className="text-white/40 hover:text-white flex-shrink-0">✕</button>
              </span>
            )}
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
        ) : (
          <>
            {/* Quick-reply chip — the deterministic "yes" path, sitting right
                above the still-active input; free typing works too. */}
            {awaitingFeedback && (
              <div className="px-4 pt-1 pb-1.5">
                <button
                  onClick={handleProceedClick}
                  className="px-4 py-1.5 rounded-full border border-[#619CD1]/50 bg-[#619CD1]/10 text-[#619CD1] text-[12px] font-medium hover:bg-[#619CD1]/20 transition-colors"
                >
                  {t("mithril_quickstart_chat_proceed")}
                </button>
              </div>
            )}
            <div className="mt-auto flex items-center gap-2.5 px-4 pb-4 pt-2 flex-wrap">
              <textarea
                value={storyText}
                onChange={(e) => setStoryText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    if (inputEnabled) void handleSendClick();
                  }
                }}
                placeholder={awaitingFeedback ? t("mithril_quickstart_chat_feedback_placeholder") : ""}
                rows={1}
                disabled={!inputEnabled}
                className="flex-1 min-w-[160px] resize-none bg-transparent border border-white/[0.14] rounded-[10px] px-3.5 py-2.5 text-[13px] text-white placeholder:text-[#8A8480] outline-none focus:border-[#619CD1]/60 disabled:opacity-40"
              />
              <button
                onClick={canStop ? handleStopClick : handleSendClick}
                disabled={!canStop && !inputEnabled}
                title={canStop ? t("mithril_quickstart_stop") : undefined}
                className="group flex items-center justify-center w-[38px] h-[38px] rounded-full bg-[#619CD1] hover:bg-[#4A85BA] transition-colors duration-200 flex-shrink-0 disabled:opacity-40"
              >
                {canStop ? (
                  <Square size={14} fill="white" stroke="none" />
                ) : (
                  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg" className="group-hover:-translate-y-0.5 transition-transform duration-200">
                    <path d="M12 19V5M12 5L5.5 11.5M12 5L18.5 11.5" stroke="white" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                )}
              </button>
            </div>
          </>
        )}
      </div>

      {/* ── Video settings popup — asked once the worker approves the adaptation,
          right before the character-setup / direct-video choice. ── */}
      <AnimatePresence>
        {adaptationAwaitingNext && approvalStep === "settings" && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm px-6"
            onClick={() => !savingSettings && setApprovalStep("question")}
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
                  <p className="text-[12px] text-[#8A8480] mb-2">{t("charsheet_genre_label")}</p>
                  <div className="flex flex-wrap gap-2">
                    {GENRE_OPTIONS.map((opt) => (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => setGenre((g) => (g === opt.value ? null : opt.value))}
                        className={`px-3.5 py-1.5 rounded-full text-[13px] font-medium border transition-colors duration-150 ${
                          genre === opt.value
                            ? "border-[#619CD1] bg-[#619CD1]/15 text-[#619CD1]"
                            : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                        }`}
                      >
                        {t(opt.labelKey)}
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_model_label")}</p>
                  <div className="flex gap-2">
                    {MODEL_OPTIONS.map((opt) => (
                      <button
                        key={opt.value}
                        onClick={() => setSelectedModel(opt.value)}
                        className={`px-4 py-2 rounded-full border text-[13px] font-medium transition-colors duration-150 ${
                          selectedModel === opt.value
                            ? "border-[#619CD1] bg-[#619CD1]/15 text-white"
                            : "border-white/[0.14] text-white/60 hover:text-white hover:border-white/30"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>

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
                    <VisualStylePackGrid
                      options={visualStylePackOptions}
                      selectedId={visualStyleId}
                      onSelect={(id) => {
                        setVisualStyleId(id);
                        setSelectedStyleId(undefined);
                      }}
                    />
                  </div>
                )}

                {currentProject?.projectType?.startsWith("text-to-video") && (
                  <div>
                    <p className="text-[12px] text-[#8A8480] mb-2">{t("mithril_home_quickstart_episode_label")}</p>
                    <input
                      type="number"
                      min={1}
                      max={50}
                      value={episodeCountInput}
                      onChange={(e) => {
                        const raw = e.target.value;
                        setEpisodeCountInput(raw);
                        const parsed = parseInt(raw, 10);
                        if (!Number.isNaN(parsed)) setEpisodeCount(clampEpisodeCount(parsed));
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

                {settingsError && <p className="text-[12px] text-red-400">{settingsError}</p>}
              </div>

              <div className="px-6 pb-6 pt-1 flex items-center gap-3">
                <button
                  onClick={() => void handleSettingsSubmit()}
                  disabled={savingSettings}
                  className="flex-1 flex items-center justify-center gap-2 py-3 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] disabled:opacity-60 disabled:cursor-not-allowed text-white text-[14px] font-semibold transition-colors duration-150"
                >
                  {savingSettings ? t("mithril_home_quickstart_submitting") : t("mithril_home_quickstart_start")}
                </button>
                <button
                  onClick={() => setApprovalStep("question")}
                  disabled={savingSettings}
                  className="px-5 py-3 rounded-xl border border-white/[0.14] text-white/60 hover:text-white hover:border-white/30 text-[14px] transition-colors duration-150 disabled:opacity-60"
                >
                  {t("mithril_home_cancel")}
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export default function QuickstartChatBox() {
  return (
    <CostProvider>
      <StageSidebarProvider>
        <MithrilProvider>
          <QuickstartChatBoxContent />
        </MithrilProvider>
      </StageSidebarProvider>
    </CostProvider>
  );
}
