"use client";

import { useEffect, useMemo, useState, ComponentType } from "react";
import { useRouter } from "next/navigation";
import { Clock, Download, RotateCcw, ChevronLeft, ChevronRight, Settings, User, Package, Image as ImageIcon } from "lucide-react";
import { useMithrilAuth } from "@/components/Mithril/auth";
import MithrilHeader from "./MithrilHeader";
import ContinueAutomationBanner from "./Studio/ContinueAutomationBanner";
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
import IpVideoGenerator from "./IpToVideo/IpVideoGenerator";
import StyleConverter from "./StyleConverter";
import KreaStyleConverter from "./KreaStyleConverter";
import ModelsLabStyleConverter from "./ModelsLabStyleConverter";
import AnimeBgStudio from "./AnimeBgStudio";
import NsfwTextToVideoGenerator from "./NsfwTextToVideoGenerator";
import WebnovelTrailer from "./WebnovelTrailer";
import WebnovelTrailerTimelineReview from "./WebnovelTrailerTimelineReview";
import WebnovelStoryboardGenerator from "./WebnovelStoryboardGenerator";
import StoryAdaptation from "./StoryAdaptation";
import Rc3Script from "./Rc3Script";
import Rc3ScriptStep from "./Rc3Script/steps/Rc3ScriptStep";
import Rc3SheetsStep from "./Rc3Script/steps/Rc3SheetsStep";
import Rc3DirectionStep from "./Rc3Script/steps/Rc3DirectionStep";
import Rc3StoryboardStep from "./Rc3Script/steps/Rc3StoryboardStep";
import Rc3VideoStep from "./Rc3Script/steps/Rc3VideoStep";
import Rc3FinalCutStep from "./Rc3Script/steps/Rc3FinalCutStep";
import VideoScript from "./VideoScript";
import DirectionAnalysis from "./DirectionAnalysis";
import WebnovelTrailerBgSheetGenerator from "./WebnovelTrailerBgSheetGenerator";
import WebnovelTrailerImageGeneratorWrapper from "./WebnovelTrailerImageGenerator/ImageGeneratorWrapper";
import { MithrilProvider, useMithril } from "./MithrilContext";
import { CostProvider, useCostTracker } from "./CostContext";
import { StageSidebarProvider, useStageSidebar } from "./StageSidebarContext";
import CharacterHubStack from "./CharacterHubStack";
import { useLanguage } from "@/contexts/LanguageContext";
import { phrase } from "@/utils/phrases";
import { getPipelineStages, getStageConfig, getStageDescriptionKey, isTextToVideoType, isRc3ProjectType, CHARACTER_HUB_PROJECT_TYPES } from "./config/projectTypes";
import { BalanceChip } from "./shared/BalanceChip";
import SidebarAssetSection from "./SidebarAssetSection";
import StageRail from "./StageRail";
import LegacyFantasyGenrePrompt from "./shared/LegacyFantasyGenrePrompt";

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
  'StyleConverter': StyleConverter,
  'KreaStyleConverter': KreaStyleConverter,
  'ModelsLabStyleConverter': ModelsLabStyleConverter,
  'AnimeBgStudio': AnimeBgStudio,
  'NsfwTextToVideoGenerator': NsfwTextToVideoGenerator,
  'WebnovelTrailer': WebnovelTrailer,
  'WebnovelTrailerTimelineReview': WebnovelTrailerTimelineReview,
  'WebnovelStoryboardGenerator': WebnovelStoryboardGenerator,
  'StoryAdaptation': StoryAdaptation,
  'VideoScript': VideoScript,
  'Rc3Script': Rc3Script,
  'Rc3ScriptStep': Rc3ScriptStep,
  'Rc3SheetsStep': Rc3SheetsStep,
  'Rc3DirectionStep': Rc3DirectionStep,
  'Rc3StoryboardStep': Rc3StoryboardStep,
  'Rc3VideoStep': Rc3VideoStep,
  'Rc3FinalCutStep': Rc3FinalCutStep,
  'DirectionAnalysis': DirectionAnalysis,
  'WebnovelTrailerBgSheetGenerator': WebnovelTrailerBgSheetGenerator,
  'WebnovelTrailerImageGenerator': WebnovelTrailerImageGeneratorWrapper,
  'ClipUploadStyle': ClipUploadStyle,
  'RestyleReview': RestyleReview,
  'IpVideoGenerator': IpVideoGenerator,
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
    <div className="flex flex-col gap-2 bg-white/[0.04] p-3 rounded-xl border border-white/[0.08]">
      <div className="flex gap-3 flex-wrap">
        <div className="flex flex-col">
          <span className="text-[10px] text-white/55 font-bold uppercase tracking-wide">Total Cost</span>
          <span className={`font-mono font-black ${isClockedIn ? 'text-green-400' : 'text-white/90'}`}>
            ${totalCost.toFixed(3)}
          </span>
        </div>
        {(isClockedIn || isSessionEnded) && (
          <>
            <div className="flex flex-col border-l border-white/[0.12] pl-3">
              <span className="text-[9px] text-white/45 font-bold uppercase tracking-wide">Text</span>
              <span className="font-mono text-xs text-amber-300">{textCount} (${textCost.toFixed(3)})</span>
            </div>
            <div className="flex flex-col border-l border-white/[0.12] pl-3">
              <span className="text-[9px] text-white/45 font-bold uppercase tracking-wide">Images</span>
              <span className="font-mono text-xs text-cyan-300">{imageCount} (${imageCost.toFixed(3)})</span>
            </div>
          </>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        {!isClockedIn && !isSessionEnded && (
          <button onClick={clockIn} className="px-3 py-1.5 bg-green-700 hover:bg-green-600 text-white text-xs font-bold rounded-lg transition-colors flex items-center gap-1">
            <Clock className="w-3 h-3" />
            CLOCK IN
          </button>
        )}
        {isClockedIn && (
          <button onClick={clockOut} className="px-3 py-1.5 bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold rounded-lg transition-colors animate-pulse">
            CLOCK OUT
          </button>
        )}
        {isSessionEnded && (
          <div className="flex gap-2">
            <button onClick={downloadInvoice} className="px-2 py-1.5 bg-white/[0.08] hover:bg-white/[0.14] border border-white/[0.12] text-white/90 text-xs font-bold rounded-lg transition-colors flex items-center gap-1">
              <Download className="w-3 h-3" />
              INVOICE
            </button>
            <button onClick={restartSession} className="px-2 py-1.5 bg-[#619CD1] hover:bg-[#4A85BA] text-white text-xs font-bold rounded-lg transition-colors flex items-center gap-1">
              <RotateCcw className="w-3 h-3" />
              RESTART
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

interface PrevNextButtonsProps {
  currentStage: number;
  /** First visible step: simple mode starts at Story Adaptation (35), not stage 1. */
  firstStageId?: number;
  lastStageId: number;
  onPrev: () => void;
  onNext: () => void;
  onFinish: () => void;
  prevLabel: string;
  nextLabel: string;
  finishLabel: string;
  stacked?: boolean;
  /** Set when the current stage isn't ready to advance; doubles as the tooltip. */
  nextBlockedReason?: string | null;
}

function PrevNextButtons({ currentStage, firstStageId = 1, lastStageId, onPrev, onNext, onFinish, prevLabel, nextLabel, finishLabel, stacked = false, nextBlockedReason = null }: PrevNextButtonsProps) {
  const isLastStage = currentStage === lastStageId;
  const isFirstStage = currentStage === firstStageId;
  const isNextBlocked = !!nextBlockedReason;
  return (
    <div className={stacked ? "flex flex-col gap-2 w-full" : "flex items-center gap-2"}>
      <button
        onClick={onPrev}
        disabled={isFirstStage}
        className={`flex items-center gap-1 px-4 py-2 rounded-full text-sm font-medium border transition-colors duration-150 ${stacked ? "w-full justify-center" : ""} ${
          isFirstStage
            ? "text-gray-300 dark:text-gray-600 border-transparent cursor-not-allowed"
            : "text-gray-600 dark:text-gray-300 border-gray-200 dark:border-gray-700 hover:bg-gray-50 dark:hover:bg-gray-800"
        }`}
      >
        <ChevronLeft className="w-4 h-4" />
        {prevLabel}
      </button>
      <button
        onClick={isLastStage ? onFinish : onNext}
        disabled={isNextBlocked}
        title={nextBlockedReason ?? undefined}
        className={`flex items-center gap-1 px-4 py-2 rounded-full text-sm font-semibold shadow-sm transition-colors duration-150 ${stacked ? "w-full justify-center" : ""} ${
          isNextBlocked
            ? "bg-gray-100 dark:bg-gray-800 text-gray-400 dark:text-gray-500 shadow-none cursor-not-allowed"
            : "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
        }`}
      >
        {isLastStage ? finishLabel : nextLabel}
        <ChevronRight className="w-4 h-4" />
      </button>
    </div>
  );
}

// Reusable panel card wrapper. The header is omitted when `title` is unset — the centre
// panel no longer repeats the stage name now that StageRail carries it.
function PanelCard({ title, headerAction, children, className = "", tone = "light" }: { title?: string; headerAction?: React.ReactNode; children: React.ReactNode; className?: string; tone?: "light" | "dark" }) {
  const toneClasses = tone === "dark"
    ? "bg-[#0B0B0D] border-white/10"
    : "bg-white dark:bg-gray-900 border-gray-200 dark:border-gray-800";
  const headerBorderClasses = tone === "dark" ? "border-white/10" : "border-gray-200 dark:border-gray-800";
  const titleClasses = tone === "dark" ? "text-gray-100" : "text-gray-700 dark:text-gray-200";
  return (
    <div className={`${toneClasses} rounded-xl border shadow-sm flex flex-col overflow-hidden ${className}`}>
      {(title || headerAction) && (
        <div className={`flex items-center justify-between px-4 h-12 border-b ${headerBorderClasses} shrink-0`}>
          <span className={`text-sm font-semibold ${titleClasses}`}>{title}</span>
          {headerAction}
        </div>
      )}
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
    projectType,
    currentProjectId,
    isStageSkipped,
    nextStageBlockedReason,
    uiMode,
  } = useMithril();
  const { setSidebarNode } = useStageSidebar();
  const { language, dictionary, t } = useLanguage();

  const pipelineStages = useMemo(() => getPipelineStages(projectType, uiMode), [projectType, uiMode]);
  const stages = useMemo(
    () => pipelineStages.map((stage, index) => ({
      id: stage.id,
      stepNumber: index + 1,
      label: phrase(dictionary, stage.labelKey, language),
      component: stage.component,
    })),
    [pipelineStages, dictionary, language]
  );
  // First visible step (35 in simple mode, 1 in expert) — disables the Back button.
  const firstStageId = useMemo(() => stages[0]?.id ?? 1, [stages]);
  const lastStageId = useMemo(() => {
    const unskipped = stages.filter(stage => !isStageSkipped(stage.id));
    let last = unskipped[unskipped.length - 1]?.id ?? stages[stages.length - 1]?.id ?? 1;
    // Timeline Review (39) is tool-only (folded into the "video generation" step
    // instead of its own numbered step) for any project type that defines it, but
    // it's still one more screen after video-gen — so the Next button on video-gen
    // must not show "Finish" yet. Data-driven off the stage config (not a
    // hardcoded project-type list) so any project type wired to stage 39 gets this
    // for free.
    if (last === 8 && getStageConfig(projectType, 39)) {
      last = 39;
    }
    return last;
  }, [stages, isStageSkipped, projectType]);
  // StageRail only knows about visible `stages` — a tool-only stage folded in
  // after the last one (e.g. Timeline Review, 39, folded into video-gen) isn't
  // among them, so its step-completion math (`steps.findIndex(currentStage)`)
  // comes back -1 and every step renders unfilled. Substitute the last visible
  // stage's id so the rail shows it as active/completed instead.
  const railCurrentStage = useMemo(() => {
    if (stages.some((s) => s.id === currentStage)) return currentStage;
    if (currentStage === lastStageId) {
      const unskipped = stages.filter((s) => !isStageSkipped(s.id));
      return unskipped[unskipped.length - 1]?.id ?? stages[stages.length - 1]?.id ?? currentStage;
    }
    return currentStage;
  }, [stages, currentStage, lastStageId, isStageSkipped]);
  const handleFinish = () => {
    const category = TYPE_CATEGORY_MAP[projectType];
    router.push(category ? `/projects?category=${category}` : "/projects");
  };

  // Tool-only stages (visibility: 'tool') are excluded from `stages` (the stepper),
  // but are still reachable via direct navigation (e.g. a link from another stage).
  // Fall back to the raw project-type config so those stages still render.
  const toolStageConfig = useMemo(() => {
    const toolStage = getStageConfig(projectType, currentStage, uiMode);
    if (!toolStage || (toolStage.visibility ?? 'pipeline') === 'pipeline') return null;
    return {
      id: toolStage.id,
      stepNumber: 0,
      label: phrase(dictionary, toolStage.labelKey, language),
      component: toolStage.component,
    };
  }, [projectType, currentStage, uiMode, dictionary, language]);
  const currentStageConfig = stages.find(s => s.id === currentStage) ?? toolStageConfig ?? undefined;
  const StageComponent = currentStageConfig ? STAGE_COMPONENTS[currentStageConfig.component] : null;

  // One-line description for the stage on screen. Resolves for tool-only stages too,
  // since those are reachable by direct navigation and still render in the rail header.
  const currentStageDescription = useMemo(() => {
    const stageDef = getStageConfig(projectType, currentStage, uiMode);
    const descriptionKey = stageDef ? getStageDescriptionKey(stageDef) : undefined;
    return descriptionKey ? phrase(dictionary, descriptionKey, language) : "";
  }, [projectType, currentStage, uiMode, dictionary, language]);

  // PropDesigner renders its own title/subtitle in its own header — showing
  // StageRail's copy above it would just duplicate the same line twice.
  const hasOwnHeader = currentStageConfig?.component === 'PropDesigner';

  // #1053 S13: the live balance chip sits in the title row on every RC3 stage.
  const balanceChip = isRc3ProjectType(projectType) ? <BalanceChip projectId={currentProjectId} /> : null;
  const isTextToVideo = isTextToVideoType(projectType);
  const ASSET_SECTION_TYPES = ['text-to-video', 'text-to-video-nsfw', 'webnovel-trailer', 'webnovel-trailer-nsfw'] as const;
  const showAssetSection = (ASSET_SECTION_TYPES as readonly string[]).includes(projectType);

  const hideSidebar = projectType === 'manga-to-webtoon' || projectType === 'manga-to-webtoon-nsfw';

  const showCostTracker = isTextToVideo && currentStage === 7;

  // Character (3) / Item=Prop (5) / Background (6) hub switcher — lets the
  // "Set Up Characters" quick-start path (and anyone else) jump freely between
  // them instead of stepping through Prev/Next. Character is tool-only
  // (visibility:'tool' in the stage config) so it has no numbered step of its
  // own — this hub is its only entry point. Item/Background ARE regular
  // pipeline steps (see WEBNOVEL_TRAILER_STAGES / TEXT_TO_VIDEO_STAGES in
  // config/projectTypes.ts), so the hub here is a convenience shortcut, not
  // their only way in. Image (7) used to be a fourth hub tab, but it's now a
  // visible top-level step in its own right (between character-sheet and
  // video-gen), so it no longer needs one here.
  const CHARACTER_HUB_STAGES = [3, 5, 6] as const;
  const showCharacterHub =
    (CHARACTER_HUB_PROJECT_TYPES as readonly string[]).includes(projectType) &&
    (CHARACTER_HUB_STAGES as readonly number[]).includes(currentStage);
  // The three hub screens for this project type (e.g. the trailer uses its own background screen); the desktop
  // panel draws them one under the other so a single scroll covers characters, items and backgrounds.
  const hubComponents = useMemo(() => {
    const out: Partial<Record<number, React.ComponentType>> = {};
    for (const id of CHARACTER_HUB_STAGES) {
      const config = getStageConfig(projectType, id, uiMode);
      if (config) out[id] = STAGE_COMPONENTS[config.component];
    }
    return out;
  }, [projectType, uiMode]);

  // Same project-type gate as the hub itself (character/storyboard/item/bg
  // only make sense together on these types) but NOT stage-restricted — the
  // banner needs to auto-continue storyboard/prop/bg no matter which stage
  // the worker is currently looking at, not just while on the Character hub.
  const showContinueAutomationBanner = (CHARACTER_HUB_PROJECT_TYPES as readonly string[]).includes(projectType);

  // The Settings panel renders only when it has something in it. Prev/Next used to be its
  // one piece of always-present content; that now lives in StageRail, so on most stages the
  // panel would otherwise be an empty 280px card.
  //
  // NOTE: this condition must list every source of sidebar content. `StageSidebarPortal`
  // (StageSidebarContext.tsx) is used by WebnovelTrailerImageGenerator (relies on
  // showAssetSection already being true for its project types) and AnimeBgStudioPage —
  // if a new stage starts portalling controls into the slot below and none of the
  // existing flags cover it, add one, or the panel will stay unmounted and the portal
  // will silently render nothing.
  // Stages that portal their own controls into the sidebar slot: PropDesigner's
  // "아이템 시트 전체 생성" button and the background stages' detected-background panel.
  // IP→영상 never renders either (no storyboard-driven detection), so it is excluded.
  const showStageControls =
    projectType !== 'ip-to-video' &&
    ['PropDesigner', 'BgSheetGenerator', 'WebnovelTrailerBgSheetGenerator', 'WebnovelTrailer'].includes(
      currentStageConfig?.component ?? ''
    );
  const showSidebar = !hideSidebar && (showCostTracker || showAssetSection || showCharacterHub || showStageControls);
  // Lets the worker collapse the settings panel to give the center stage (e.g.
  // the video-gen clip grid) the full width. Resets are unnecessary — this is
  // a pure viewing preference, not tied to stage/project state. Defaults
  // collapsed so the center stage gets the extra width from the first render.
  const [isSettingsCollapsed, setIsSettingsCollapsed] = useState(true);
  // Stages whose controls live in the sidebar must not start hidden behind the
  // collapsed 32px rail — open it when the worker lands on one. They can still
  // collapse it afterwards (this only fires when the stage changes).
  // Image and video generation work on a wide grid; their settings are one click away on the
  // rail, so these stages start with the panel collapsed instead of forcing it open.
  const isGenerationStage = /ImageGenerator$|^WebnovelTrailer$|VideoGenerator/.test(currentStageConfig?.component ?? '');
  useEffect(() => {
    if (isGenerationStage) {
      setIsSettingsCollapsed(true);
      return;
    }
    // The character/item/background hub keeps its asset list in this panel, so it
    // is always open when the worker enters those stages.
    if (showStageControls || showCharacterHub) setIsSettingsCollapsed(false);
  }, [showStageControls, showCharacterHub, isGenerationStage, currentStage]);

  const prevLabel = phrase(dictionary, "mithril_previous", language);
  const nextLabel = phrase(dictionary, "mithril_next", language);
  const finishLabel = phrase(dictionary, "mithril_finish", language);
  const settingsLabel = phrase(dictionary, "mithril_settings", language) || "Settings";

  const stageNav = (
    <PrevNextButtons
      currentStage={currentStage}
      firstStageId={firstStageId}
      lastStageId={lastStageId}
      onPrev={goToPreviousStage}
      onNext={goToNextStage}
      onFinish={handleFinish}
      prevLabel={prevLabel}
      nextLabel={nextLabel}
      finishLabel={finishLabel}
      nextBlockedReason={nextStageBlockedReason}
    />
  );

  return (
    <div className="min-h-screen bg-[#f0f4f9] dark:bg-[#111]">

      {/* ── TOP HEADER ── */}
      <MithrilHeader />

      {/* ── DESKTOP: stage rail over a 2-panel card layout ── */}
      <div className="hidden md:flex flex-col fixed top-16 left-0 right-0 bottom-0 gap-3 p-3 bg-[#f0f4f9] dark:bg-[#111]">

        <StageRail
          steps={stages}
          currentStage={railCurrentStage}
          onSelect={setCurrentStage}
          isStageSkipped={isStageSkipped}
          skippedHint={t("mithril_stage_skipped_single_chapter")}
          title={hasOwnHeader ? "" : (currentStageConfig?.label ?? "")}
          description={hasOwnHeader ? "" : currentStageDescription}
          trailing={balanceChip}
        />

        <div className="flex flex-1 min-h-0 gap-3">
          {/* Left panel: Settings — mounted only when it has content (see showSidebar).
              Collapsible so stages that want the full width (e.g. video-gen's clip
              grid) can free up the 280px it normally takes. */}
          {showSidebar && (
            isSettingsCollapsed ? (
              <button
                type="button"
                onClick={() => setIsSettingsCollapsed(false)}
                title={settingsLabel}
                aria-label={settingsLabel}
                className="w-8 shrink-0 flex flex-col items-center gap-2 pt-3 bg-[#0B0B0D] rounded-xl border border-white/10 shadow-sm text-gray-500 hover:text-gray-200 transition-colors"
              >
                <Settings className="w-4 h-4" />
                <ChevronRight className="w-4 h-4" />
              </button>
            ) : (
              <PanelCard
                title={settingsLabel}
                tone="dark"
                className="w-[280px] shrink-0"
                headerAction={
                  <button
                    type="button"
                    onClick={() => setIsSettingsCollapsed(true)}
                    title={settingsLabel}
                    aria-label={settingsLabel}
                    className="text-gray-500 hover:text-gray-200 transition-colors"
                  >
                    <ChevronLeft className="w-4 h-4" />
                  </button>
                }
              >
                <div className="flex flex-col gap-4 p-4 flex-1 overflow-y-auto">
                  {showCharacterHub && (
                    <div className="flex flex-col gap-1">
                      {([
                        { id: 3, labelKey: 'mithril_hub_character' as const, icon: User },
                        { id: 5, labelKey: 'mithril_hub_item' as const, icon: Package },
                        { id: 6, labelKey: 'mithril_hub_background' as const, icon: ImageIcon },
                      ]).map((item) => (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => setCurrentStage(item.id)}
                          className={`flex items-center gap-2.5 text-left px-3 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                            currentStage === item.id
                              ? 'border border-[#619CD1]/40 bg-[#619CD1]/[0.12] text-[#8DB9E3]'
                              : 'border border-transparent text-white/55 hover:border-white/[0.14] hover:bg-white/[0.07] hover:text-white/90'
                          }`}
                        >
                          <item.icon className="w-4 h-4 shrink-0" />
                          {t(item.labelKey)}
                        </button>
                      ))}
                    </div>
                  )}
                  <div className={`flex flex-col gap-4 ${showCharacterHub ? 'border-t border-white/[0.08] pt-4' : ''}`}>
                    {showCostTracker && <CostTrackerDashboard />}
                    {/* Stage-specific actions/details (portal slot) sit BELOW the asset list on the
                        hub stages (character/item/background), so the list stays on top. */}
                    <div ref={setSidebarNode} className={showCharacterHub ? 'order-1' : undefined} />
                    {showAssetSection && <SidebarAssetSection />}
                  </div>
                </div>
              </PanelCard>
            )
          )}

          {/* Center panel: Stage content. No header — StageRail carries the stage name.
              Prev/Next lives in a non-scrolling footer sibling below the scroll area
              (not inside StageRail up top) so it's always visible regardless of how
              much the stage content scrolls — see docs/todo/2026-09-29-next-button-and-easy-mode-flow.md. */}
          <PanelCard className="flex-1 min-w-0">
            <div className="flex-1 min-h-0 overflow-y-auto p-6">
              {showContinueAutomationBanner && <ContinueAutomationBanner />}
              {showCharacterHub ? (
                <CharacterHubStack currentStage={currentStage} components={hubComponents} />
              ) : StageComponent ? <StageComponent /> : (
                <div className="text-center py-12 text-gray-500">
                  Stage component not found for: {currentStageConfig?.component}
                </div>
              )}
            </div>
            <div className="shrink-0 border-t border-gray-200 dark:border-gray-800 px-6 py-3 flex justify-end">
              {stageNav}
            </div>
          </PanelCard>
        </div>

      </div>

      {/* ── MOBILE: vertical stack (below header) ── */}
      <div className="md:hidden flex flex-col min-h-screen pt-16">

        {/* Mobile stepper — same rail, compact single-row variant. Prev/next stays
            at the bottom of the mobile stack rather than in the rail. */}
        <div className="sticky top-16 z-10 shadow-sm">
          <StageRail
            compact
            steps={stages}
            currentStage={railCurrentStage}
            onSelect={setCurrentStage}
            isStageSkipped={isStageSkipped}
            skippedHint={t("mithril_stage_skipped_single_chapter")}
            title={currentStageConfig?.label ?? ""}
            description={currentStageDescription}
            trailing={balanceChip}
          />
        </div>

        {showCharacterHub && (
          <div className="flex gap-2 px-4 pt-3">
            {([
              { id: 3, labelKey: 'mithril_hub_character' as const },
              { id: 5, labelKey: 'mithril_hub_item' as const },
              { id: 6, labelKey: 'mithril_hub_background' as const },
              { id: 7, labelKey: 'mithril_hub_image' as const },
            ]).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setCurrentStage(item.id)}
                className={`flex-1 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
                  currentStage === item.id
                    ? 'bg-[#619CD1]/25 text-[#619CD1]'
                    : 'bg-gray-100 dark:bg-gray-800 text-gray-600 dark:text-gray-300'
                }`}
              >
                {t(item.labelKey)}
              </button>
            ))}
          </div>
        )}

        {/* Mobile content */}
        <div className="flex-1 flex flex-col p-4 gap-4">
          {/* Stage content — wrapped in its own StageSidebarProvider so any
              portal-based sidebar injection here targets a null node and is suppressed,
              preventing duplicate renders when a stage (e.g. AnimeBgStudio) portals
              content into the desktop-only sidebar slot. */}
          <div className="bg-white dark:bg-gray-900 rounded-xl border border-gray-200 dark:border-gray-800 p-6">
            <StageSidebarProvider>
              {showContinueAutomationBanner && <ContinueAutomationBanner />}
              {StageComponent ? <StageComponent /> : null}
            </StageSidebarProvider>
          </div>
        </div>

        {/* Mobile nav */}
        <div className="p-4 pb-8">
          <PrevNextButtons
            currentStage={currentStage}
            firstStageId={firstStageId}
            lastStageId={lastStageId}
            onPrev={goToPreviousStage}
            onNext={goToNextStage}
            onFinish={handleFinish}
            prevLabel={prevLabel}
            nextLabel={nextLabel}
            finishLabel={finishLabel}
            nextBlockedReason={nextStageBlockedReason}
          />
        </div>
      </div>

    </div>
  );
}

// Gate on uiMode hydration before rendering the stepper.
//
// Both modes now render the same MithrilContent: simple mode is not a separate
// shell, it is this stepper with fewer numbered steps (see SIMPLE_MODE_TOOL_KEYS
// / SIMPLE_MODE_STEP_KEYS in config/projectTypes.ts). The guided onboarding that
// feeds it lives at /mithril/quickstart and /mithril/video and hands off here.
//
// The gate stays because the stage list itself is uiMode-derived: rendering on
// the transient default ("simple") would flash the reduced four-step stepper at
// an expert user before localStorage promotes the stored value.
function MithrilModeSwitch() {
  const { uiModeHydrated } = useMithril();

  if (!uiModeHydrated) {
    return <div className="min-h-screen bg-[#f0f4f9] dark:bg-[#111]" />;
  }

  return (
    <>
      <MithrilContent />
      <LegacyFantasyGenrePrompt />
    </>
  );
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
