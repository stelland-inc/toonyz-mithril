"use client";

import { useMemo, useState, ComponentType } from "react";
import { useRouter } from "next/navigation";
import { Key, Eye, EyeOff, Clock, Download, RotateCcw } from "lucide-react";
import { useMithrilAuth } from "@/components/Mithril/auth";
import MithrilHeader from "./MithrilHeader";
import GuidedFlow from "./GuidedFlow";
import { TYPE_CATEGORY_MAP } from "@/components/Mithril/ProjectListPage";
import UploadManager from "./UploadManager";
import IdConverter from "./IdConverter";
import StorySplitter from "./StorySplitter";
import CharacterSheetGenerator from "./CharacterSheetGenerator";
import CharacterLabeling from "./CharacterLabeling";
import StoryboardGenerator from "./StoryboardGenerator";
import PropDesigner from "./PropDesigner";
import BgSheetGenerator from "./BgSheetGenerator";
import ImageGeneratorWrapper from "./ImageGenerator/ImageGeneratorWrapper";
import NsfwImageGeneratorWrapper from "./NsfwImageGenerator/NsfwImageGeneratorWrapper";
import VideoGeneratorWrapper from "./VideoGenerator/VideoGeneratorWrapper";
import ImageSplitter from "./ImageToVideo/ImageSplitter";
import ImageToScriptWriter from "./ImageToVideo/ImageToScriptWriter";
import PanelEditor from "./ImageToVideo/PanelEditor";
import PanelColorizer from "./ImageToVideo/PanelColorizer";
import CharacterDesigner from "./ImageToVideo/CharacterDesigner";
import WebtoonReframe from "./ImageToVideo/WebtoonReframe";
import WebtoonComposer from "./ImageToVideo/WebtoonComposer";
import StoryboardEditor from "./ImageToVideo/StoryboardEditor";
import I2VVideoGenerator from "./ImageToVideo/VideoGenerator";
import CsvVideoGenerator from "./ImageToVideo/CsvVideoGenerator";
import ClipUploadStyle from "./VideoToVideo/ClipUploadStyle";
import RestyleReview from "./VideoToVideo/RestyleReview";
import NsfwVideoGenerator from "./ImageToVideo/NsfwVideoGenerator";
import StyleConverter from "./StyleConverter";
import KreaStyleConverter from "./KreaStyleConverter";
import ModelsLabStyleConverter from "./ModelsLabStyleConverter";
import AnimeBgStudio from "./AnimeBgStudio";
import NsfwStoryboardGenerator from "./NsfwStoryboardGenerator";
import NsfwTextToVideoGenerator from "./NsfwTextToVideoGenerator";
import WebnovelTrailer from "./WebnovelTrailer";
import WebnovelTrailerStoryboardGenerator from "./WebnovelTrailerStoryboardGenerator";
import WebnovelStoryboardGenerator from "./WebnovelStoryboardGenerator";
import StoryAdaptation from "./StoryAdaptation";
import DirectionAnalysis from "./DirectionAnalysis";
import WebnovelTrailerBgSheetGenerator from "./WebnovelTrailerBgSheetGenerator";
import WebnovelTrailerImageGeneratorWrapper from "./WebnovelTrailerImageGenerator/ImageGeneratorWrapper";
import { MithrilProvider, useMithril } from "./MithrilContext";
import { CostProvider, useCostTracker } from "./CostContext";
import { StageSidebarProvider, useStageSidebar } from "./StageSidebarContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { getProjectTypeConfig, getPipelineStages, getStageConfig, isTextToVideoType, isImageToVideoType } from "./config/projectTypes";
import SidebarAssetSection from "./SidebarAssetSection";

// Component mapping for dynamic rendering
const STAGE_COMPONENTS: Record<string, ComponentType> = {
  'UploadManager': UploadManager,
  'IdConverter': IdConverter,
  'StorySplitter': StorySplitter,
  'CharacterSheetGenerator': CharacterSheetGenerator,
  'CharacterLabeling': CharacterLabeling,
  'StoryboardGenerator': StoryboardGenerator,
  'PropDesigner': PropDesigner,
  'BgSheetGenerator': BgSheetGenerator,
  'ImageGenerator': ImageGeneratorWrapper,
  'NsfwImageGenerator': NsfwImageGeneratorWrapper,
  'VideoGenerator': VideoGeneratorWrapper,
  'ImageSplitter': ImageSplitter,
  'CharacterDesigner': CharacterDesigner,
  'ImageToScriptWriter': ImageToScriptWriter,
  'PanelEditor': PanelEditor,
  'PanelColorizer': PanelColorizer,
  'WebtoonReframe': WebtoonReframe,
  'WebtoonComposer': WebtoonComposer,
  'StoryboardEditor': StoryboardEditor,
  'I2VVideoGenerator': I2VVideoGenerator,
  'CsvVideoGenerator': CsvVideoGenerator,
  'NsfwVideoGenerator': NsfwVideoGenerator,
  'StyleConverter': StyleConverter,
  'KreaStyleConverter': KreaStyleConverter,
  'ModelsLabStyleConverter': ModelsLabStyleConverter,
  'AnimeBgStudio': AnimeBgStudio,
  'NsfwStoryboardGenerator': NsfwStoryboardGenerator,
  'NsfwTextToVideoGenerator': NsfwTextToVideoGenerator,
  'WebnovelTrailer': WebnovelTrailer,
  'WebnovelTrailerStoryboardGenerator': WebnovelTrailerStoryboardGenerator,
  'WebnovelStoryboardGenerator': WebnovelStoryboardGenerator,
  'StoryAdaptation': StoryAdaptation,
  'DirectionAnalysis': DirectionAnalysis,
  'WebnovelTrailerBgSheetGenerator': WebnovelTrailerBgSheetGenerator,
  'WebnovelTrailerImageGenerator': WebnovelTrailerImageGeneratorWrapper,
  'ClipUploadStyle': ClipUploadStyle,
  'RestyleReview': RestyleReview,
};

// Cost Tracker Dashboard Component
function CostTrackerDashboard() {
  const {
    isClockedIn,
    isSessionEnded,
    totalCost,
    textCost,
    textCount,
    imageCost,
    imageCount,
    clockIn,
    clockOut,
    restartSession,
    downloadInvoice
  } = useCostTracker();

  return (
    <div className="flex flex-col gap-2 bg-slate-800/80 p-3 rounded-xl border border-slate-700 shadow-inner">
      <div className="flex gap-3 flex-wrap">
        <div className="flex flex-col">
          <span className="text-[10px] text-slate-400 font-bold uppercase">Total Cost</span>
          <span className={`font-mono font-black ${isClockedIn ? 'text-green-400' : 'text-slate-200'}`}>
            ${totalCost.toFixed(3)}
          </span>
        </div>
        {(isClockedIn || isSessionEnded) && (
          <>
            <div className="flex flex-col border-l border-slate-600 pl-3">
              <span className="text-[9px] text-slate-500 font-bold uppercase">Text</span>
              <span className="font-mono text-xs text-amber-300">{textCount} (${textCost.toFixed(3)})</span>
            </div>
            <div className="flex flex-col border-l border-slate-600 pl-3">
              <span className="text-[9px] text-slate-500 font-bold uppercase">Images</span>
              <span className="font-mono text-xs text-cyan-300">{imageCount} (${imageCost.toFixed(3)})</span>
            </div>
          </>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {!isClockedIn && !isSessionEnded && (
          <button onClick={clockIn} className="px-3 py-1.5 bg-green-600 hover:bg-green-500 text-white text-xs font-bold rounded-lg shadow-lg transition-all flex items-center gap-1">
            <Clock className="w-3 h-3" />
            CLOCK IN
          </button>
        )}
        {isClockedIn && (
          <button onClick={clockOut} className="px-3 py-1.5 bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold rounded-lg shadow-lg transition-all animate-pulse">
            CLOCK OUT
          </button>
        )}
        {isSessionEnded && (
          <div className="flex gap-2">
            <button onClick={downloadInvoice} className="px-2 py-1.5 bg-slate-600 hover:bg-slate-500 text-white text-xs font-bold rounded-lg transition-all flex items-center gap-1">
              <Download className="w-3 h-3" />
              INVOICE
            </button>
            <button onClick={restartSession} className="px-2 py-1.5 bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold rounded-lg shadow-lg transition-all flex items-center gap-1">
              <RotateCcw className="w-3 h-3" />
              RESTART
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

interface ApiKeyInputProps {
  label: string;
  value: string;
  onChange: (v: string) => void;
  show: boolean;
  onToggleShow: () => void;
  placeholder: string;
}

function ApiKeyInput({ label, value, onChange, show, onToggleShow, placeholder }: ApiKeyInputProps) {
  return (
    <div className="w-full">
      <label className="block text-sm font-medium text-gray-700 dark:text-gray-300 mb-1 flex items-center gap-2">
        <Key className="w-4 h-4 shrink-0" />
        <span className="truncate">{label}</span>
      </label>
      <div className="relative">
        <input
          type={show ? "text" : "password"}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className="w-full bg-white dark:bg-gray-700 border border-gray-300 dark:border-gray-600 rounded-md p-2 pr-10 text-gray-700 dark:text-gray-300 focus:ring-[#619CD1] focus:border-[#619CD1] focus:outline-none text-sm"
        />
        <button
          type="button"
          onClick={onToggleShow}
          className="absolute right-2 top-1/2 -translate-y-1/2 text-gray-400 hover:text-gray-600 dark:hover:text-gray-300"
        >
          {show ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
        </button>
      </div>
    </div>
  );
}

interface PrevNextButtonsProps {
  currentStage: number;
  lastStageId: number;
  onPrev: () => void;
  onNext: () => void;
  onFinish: () => void;
  prevLabel: string;
  nextLabel: string;
  finishLabel: string;
  stacked?: boolean;
}

function PrevNextButtons({ currentStage, lastStageId, onPrev, onNext, onFinish, prevLabel, nextLabel, finishLabel, stacked = false }: PrevNextButtonsProps) {
  const isLastStage = currentStage === lastStageId;
  return (
    <div className={stacked ? "flex flex-col gap-2 w-full" : "flex gap-4 justify-center"}>
      <button
        onClick={onPrev}
        disabled={currentStage === 1}
        className={`px-6 py-2 rounded-md font-medium transition-all duration-200 ${stacked ? "w-full" : ""} ${
          currentStage === 1
            ? "bg-gray-200 dark:bg-gray-700 text-gray-400 dark:text-gray-500 cursor-not-allowed"
            : "bg-gray-200 dark:bg-gray-700 text-gray-700 dark:text-gray-200 hover:bg-gray-300 dark:hover:bg-gray-600"
        }`}
      >
        {prevLabel}
      </button>
      <button
        onClick={isLastStage ? onFinish : onNext}
        className={`px-6 py-2 rounded-md font-medium transition-all duration-200 ${stacked ? "w-full" : ""} ${
          isLastStage
            ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
            : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
        }`}
      >
        {isLastStage ? finishLabel : nextLabel}
      </button>
    </div>
  );
}

// Reusable panel card wrapper
function PanelCard({ title, children, className = "" }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={`bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 shadow-sm flex flex-col overflow-hidden ${className}`}>
      <div className="flex items-center px-4 h-12 border-b border-gray-200 dark:border-gray-800 shrink-0">
        <span className="text-sm font-semibold text-gray-700 dark:text-gray-200">{title}</span>
      </div>
      {children}
    </div>
  );
}

function MithrilContent() {
  const router = useRouter();
  const {
    currentStage,
    setCurrentStage,
    goToNextStage,
    goToPreviousStage,
    customApiKey,
    setCustomApiKey,
    videoApiKey,
    setVideoApiKey,
    projectType,
    isStageSkipped,
  } = useMithril();
  const { setSidebarNode } = useStageSidebar();
  const { language, dictionary } = useLanguage();

  // API key visibility toggles
  const [showApiKey, setShowApiKey] = useState(false);
  const [showVideoApiKey, setShowVideoApiKey] = useState(false);

  // Stage colors
  const stageColors = [
    { bg: 'bg-yellow-500', text: 'text-yellow-500', ring: 'ring-yellow-500/30' },
    { bg: 'bg-orange-500', text: 'text-orange-500', ring: 'ring-orange-500/30' },
    { bg: 'bg-red-500', text: 'text-red-500', ring: 'ring-red-500/30' },
    { bg: 'bg-purple-500', text: 'text-purple-500', ring: 'ring-purple-500/30' },
    { bg: 'bg-teal-500', text: 'text-teal-500', ring: 'ring-teal-500/30' },
    { bg: 'bg-indigo-500', text: 'text-indigo-500', ring: 'ring-indigo-500/30' },
    { bg: 'bg-sky-500', text: 'text-sky-500', ring: 'ring-sky-500/30' },
    { bg: 'bg-green-500', text: 'text-green-500', ring: 'ring-green-500/30' },
  ];

  const projectTypeConfig = getProjectTypeConfig(projectType);
  const pipelineStages = useMemo(() => getPipelineStages(projectType), [projectType]);
  const stages = useMemo(
    () => pipelineStages.map((stage, index) => ({
      id: stage.id,
      stepNumber: index + 1,
      label: phrase(dictionary, stage.labelKey, language),
      component: stage.component,
      color: stageColors[index % stageColors.length],
    })),
    [pipelineStages, dictionary, language]
  );
  const lastStageId = useMemo(() => {
    const unskipped = stages.filter(stage => !isStageSkipped(stage.id));
    return unskipped[unskipped.length - 1]?.id ?? stages[stages.length - 1]?.id ?? 1;
  }, [stages, isStageSkipped]);
  const handleFinish = () => {
    const category = TYPE_CATEGORY_MAP[projectType];
    router.push(category ? `/projects?category=${category}` : "/projects");
  };

  // Tool-only stages (visibility: 'tool') are excluded from `stages` (the stepper),
  // but are still reachable via direct navigation (e.g. a link from another stage).
  // Fall back to the raw project-type config so those stages still render.
  const toolStageConfig = useMemo(() => {
    const toolStage = getStageConfig(projectType, currentStage);
    if (!toolStage || (toolStage.visibility ?? 'pipeline') === 'pipeline') return null;
    return {
      id: toolStage.id,
      stepNumber: 0,
      label: phrase(dictionary, toolStage.labelKey, language),
      component: toolStage.component,
      color: stageColors[0],
    };
  }, [projectType, currentStage, dictionary, language]);
  const currentStageConfig = stages.find(s => s.id === currentStage) ?? toolStageConfig ?? undefined;
  const StageComponent = currentStageConfig ? STAGE_COMPONENTS[currentStageConfig.component] : null;

  const isTextToVideo = isTextToVideoType(projectType);
  const isImageToVideo = isImageToVideoType(projectType);

  const ASSET_SECTION_TYPES = ['text-to-video', 'text-to-video-nsfw', 'webnovel-trailer', 'webnovel-trailer-nsfw'] as const;
  const showAssetSection = (ASSET_SECTION_TYPES as readonly string[]).includes(projectType);

  const hideSidebar = projectType === 'manga-to-webtoon' || projectType === 'manga-to-webtoon-nsfw';

  const isVideoStageComponent = currentStageConfig?.component === 'I2VVideoGenerator'
    || currentStageConfig?.component === 'CsvVideoGenerator'
    || currentStageConfig?.component === 'NsfwVideoGenerator'
    || currentStageConfig?.component === 'RestyleReview';
  const isAnimeBgStudio = currentStageConfig?.component === 'AnimeBgStudio';
  const needsImageApiKey = (
    (isTextToVideo && (currentStage === 1 || (currentStage >= 3 && currentStage <= 7)) && !isAnimeBgStudio) ||
    (isImageToVideo && !isVideoStageComponent)
  );
  const needsVideoApiKey =
    (isTextToVideo && currentStage === 8) ||
    isVideoStageComponent;
  const showCostTracker = isTextToVideo && currentStage === 7;

  const prevLabel = phrase(dictionary, "mithril_previous", language);
  const nextLabel = phrase(dictionary, "mithril_next", language);
  const finishLabel = phrase(dictionary, "mithril_finish", language);
  const pipelineLabel = projectTypeConfig ? phrase(dictionary, projectTypeConfig.labelKey, language) : "Pipeline";
  const settingsLabel = phrase(dictionary, "mithril_settings", language) || "Settings";
  const currentStageIndex = stages.findIndex((stage) => stage.id === currentStage);

  // Stepper grid — 2-column tile cards for desktop right panel
  const stepperGrid = (
    <div className="grid grid-cols-2 gap-2">
      {stages.map((stage, index) => {
        const skipped = isStageSkipped(stage.id);
        const isActive = stage.id === currentStage;
        const isCompleted = index < currentStageIndex;
        return (
          <button
            key={stage.id}
            onClick={() => !skipped && setCurrentStage(stage.id)}
            disabled={skipped}
            title={skipped ? 'Skipped (Single Chapter upload)' : stage.label}
            className={`
              flex flex-col items-center gap-2 p-3 rounded-xl border transition-all duration-200 text-center
              ${skipped
                ? 'opacity-40 cursor-not-allowed border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/50'
                : isActive
                ? `border-current ${stage.color.text} bg-white dark:bg-gray-800 shadow-sm`
                : isCompleted
                ? 'border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/60 hover:bg-gray-100 dark:hover:bg-gray-800 cursor-pointer'
                : 'border-gray-200 dark:border-gray-700 bg-gray-50 dark:bg-gray-800/40 hover:bg-gray-100 dark:hover:bg-gray-800 cursor-pointer'
              }
            `}
          >
            {/* Circle */}
            <div className={`
              w-7 h-7 rounded-full flex items-center justify-center text-xs font-bold shrink-0
              transition-all duration-200
              ${skipped
                ? "bg-gray-300 dark:bg-gray-600 text-gray-400"
                : isActive
                ? `${stage.color.bg} text-white ring-4 ${stage.color.ring}`
                : isCompleted
                ? `${stage.color.bg} text-white`
                : "bg-gray-200 dark:bg-gray-700 text-gray-400 dark:text-gray-500"
              }
            `}>
              {stage.stepNumber}
            </div>
            {/* Label */}
            <span className={`
              text-[10px] font-medium leading-tight
              ${skipped
                ? "text-gray-400 dark:text-gray-500 line-through"
                : isActive
                ? stage.color.text
                : isCompleted
                ? "text-gray-600 dark:text-gray-400"
                : "text-gray-400 dark:text-gray-500"
              }
            `}>
              {stage.label}
            </span>
          </button>
        );
      })}
    </div>
  );

  return (
    <div className="min-h-screen bg-[#f0f4f9] dark:bg-[#111]">

      {/* ── TOP HEADER ── */}
      <MithrilHeader />

      {/* ── DESKTOP: 3-panel card layout ── */}
      <div className="hidden md:flex fixed top-14 left-0 right-0 bottom-0 gap-3 p-3 bg-[#f0f4f9] dark:bg-[#111]">

        {/* Left panel: Settings */}
        {!hideSidebar && <PanelCard title={settingsLabel} className="w-[280px] shrink-0">
          <div className="flex flex-col gap-4 p-4 flex-1 overflow-y-auto">
            {needsImageApiKey && (
              <ApiKeyInput
                label={phrase(dictionary, "mithril_gemini_api_key", language)}
                value={customApiKey}
                onChange={setCustomApiKey}
                show={showApiKey}
                onToggleShow={() => setShowApiKey(v => !v)}
                placeholder={phrase(dictionary, "mithril_gemini_api_key_placeholder", language)}
              />
            )}
            {needsVideoApiKey && (
              <ApiKeyInput
                label={phrase(dictionary, "mithril_gemini_video_api_key", language)}
                value={videoApiKey}
                onChange={setVideoApiKey}
                show={showVideoApiKey}
                onToggleShow={() => setShowVideoApiKey(v => !v)}
                placeholder={phrase(dictionary, "mithril_gemini_api_key_placeholder", language)}
              />
            )}
            {showCostTracker && <CostTrackerDashboard />}
            <div ref={setSidebarNode} />
            {showAssetSection && <SidebarAssetSection />}
            <div className="flex-1" />
            <PrevNextButtons
              currentStage={currentStage}
              lastStageId={lastStageId}
              onPrev={goToPreviousStage}
              onNext={goToNextStage}
              onFinish={handleFinish}
              prevLabel={prevLabel}
              nextLabel={nextLabel}
              finishLabel={finishLabel}
              stacked
            />
          </div>
        </PanelCard>}

        {/* Center panel: Stage content */}
        <PanelCard title={currentStageConfig?.label ?? ""} className="flex-1 min-w-0">
          <div className="flex-1 overflow-y-auto p-6">
            {StageComponent ? <StageComponent /> : (
              <div className="text-center py-12 text-gray-500">
                Stage component not found for: {currentStageConfig?.component}
              </div>
            )}
          </div>
        </PanelCard>

        {/* Right panel: Stepper */}
        <PanelCard title={pipelineLabel} className="w-[220px] shrink-0">
          <div className="flex-1 overflow-y-auto p-3">
            {stepperGrid}
          </div>
        </PanelCard>

      </div>

      {/* ── MOBILE: vertical stack (below header) ── */}
      <div className="md:hidden flex flex-col min-h-screen pt-14">

        {/* Mobile stepper */}
        <div className="w-full overflow-x-auto p-4 bg-white dark:bg-gray-900 border-b border-gray-200 dark:border-gray-700 shadow-sm sticky top-14 z-10">
          <div className="flex items-center justify-center min-w-max px-4">
            {stages.map((stage, index) => {
              const skipped = isStageSkipped(stage.id);
              const isActive = stage.id === currentStage;
              const isCompleted = index < currentStageIndex;
              return (
                <div key={stage.id} className="flex items-center">
                  <button
                    onClick={() => !skipped && setCurrentStage(stage.id)}
                    disabled={skipped}
                    className={`flex flex-col items-center group ${skipped ? 'cursor-not-allowed opacity-50' : ''}`}
                    title={skipped ? 'Skipped (Single Chapter upload)' : undefined}
                  >
                    <div className={`
                      w-10 h-10 rounded-full flex items-center justify-center text-sm font-semibold
                      transition-all duration-200
                      ${skipped
                        ? "bg-gray-300 dark:bg-gray-600 text-gray-400 dark:text-gray-500 line-through cursor-not-allowed"
                        : isActive
                        ? `${stage.color.bg} text-white ring-4 ${stage.color.ring} cursor-pointer`
                        : isCompleted
                        ? `${stage.color.bg} text-white cursor-pointer`
                        : "bg-gray-200 dark:bg-gray-700 text-gray-500 dark:text-gray-400 hover:bg-gray-300 dark:hover:bg-gray-600 cursor-pointer"
                      }
                    `}>
                      {stage.stepNumber}
                    </div>
                    <span className={`
                      mt-2 text-xs font-medium whitespace-nowrap
                      ${skipped
                        ? "text-gray-400 dark:text-gray-500 line-through"
                        : isActive ? stage.color.text
                        : isCompleted ? stage.color.text
                        : "text-gray-500 dark:text-gray-400"
                      }
                    `}>
                      {stage.label}
                    </span>
                  </button>
                  {index < stages.length - 1 && (
                    <div className={`w-12 h-1 mx-2 self-start mt-5 ${index < currentStageIndex ? "bg-gray-400 dark:bg-gray-500" : "bg-gray-200 dark:bg-gray-700"}`} />
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Mobile content */}
        <div className="flex-1 flex flex-col p-4 gap-4">
          {/* Mobile API keys */}
          {(needsImageApiKey || needsVideoApiKey) && (
            <div className="space-y-3">
              {needsImageApiKey && (
                <ApiKeyInput
                  label={phrase(dictionary, "mithril_gemini_api_key", language)}
                  value={customApiKey}
                  onChange={setCustomApiKey}
                  show={showApiKey}
                  onToggleShow={() => setShowApiKey(v => !v)}
                  placeholder={phrase(dictionary, "mithril_gemini_api_key_placeholder", language)}
                />
              )}
              {needsVideoApiKey && (
                <ApiKeyInput
                  label={phrase(dictionary, "mithril_gemini_video_api_key", language)}
                  value={videoApiKey}
                  onChange={setVideoApiKey}
                  show={showVideoApiKey}
                  onToggleShow={() => setShowVideoApiKey(v => !v)}
                  placeholder={phrase(dictionary, "mithril_gemini_api_key_placeholder", language)}
                />
              )}
            </div>
          )}

          {/* Stage content — wrapped in its own StageSidebarProvider so any
              portal-based sidebar injection here targets a null node and is suppressed,
              preventing duplicate renders when a stage (e.g. AnimeBgStudio) portals
              content into the desktop-only sidebar slot. */}
          <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6">
            <StageSidebarProvider>
              {StageComponent ? <StageComponent /> : null}
            </StageSidebarProvider>
          </div>
        </div>

        {/* Mobile nav */}
        <div className="p-4 pb-8">
          <PrevNextButtons
            currentStage={currentStage}
            lastStageId={lastStageId}
            onPrev={goToPreviousStage}
            onNext={goToNextStage}
            onFinish={handleFinish}
            prevLabel={prevLabel}
            nextLabel={nextLabel}
            finishLabel={finishLabel}
          />
        </div>
      </div>

    </div>
  );
}

// Switches between the guided (simple) flow and the full pipeline stepper (expert).
// Lives inside MithrilProvider so both branches share the same project context.
function MithrilModeSwitch() {
  const { uiMode, uiModeHydrated } = useMithril();

  // Wait for localStorage hydration before choosing a branch. Otherwise the
  // transient default ("simple") briefly mounts the guided placeholder, whose
  // redirect to /studio fires before uiMode promotes to its stored value —
  // causing a /mithril ⇄ /studio ping-pong flicker.
  if (!uiModeHydrated) {
    return <div className="min-h-screen bg-[#f0f4f9] dark:bg-[#111]" />;
  }

  if (uiMode === "simple") {
    return (
      <div className="min-h-screen bg-[#f0f4f9] dark:bg-[#111]">
        <MithrilHeader />
        <div className="pt-14">
          <GuidedFlow />
        </div>
      </div>
    );
  }

  return <MithrilContent />;
}

export default function Mithril() {
  return (
    <CostProvider>
      <StageSidebarProvider>
        <MithrilProvider>
          <MithrilModeSwitch />
        </MithrilProvider>
      </StageSidebarProvider>
    </CostProvider>
  );
}
