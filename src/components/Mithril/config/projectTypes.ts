import { isPipelineAFrozen, PIPELINE_A_TYPES } from '@/lib/pipelineAFrozen';
import { isRc3ComicEnabled, isRc3Enabled } from '@/lib/rc3/rc3Enabled';
// UI mode: both render the same pipeline stepper; 'simple' shows a reduced set of
// numbered steps (see SIMPLE_MODE_TOOL_KEYS / SIMPLE_MODE_STEP_KEYS below).
export type UiMode = 'simple' | 'expert';

// Project type identifiers
export type ProjectType =
  | 'text-to-video'
  | 'text-to-video-nsfw'
  | 'text-to-video-anime-bg'
  | 'text-to-video-nsfw-anime-bg'
  | 'manga-to-video'
  | 'manga-to-video-nsfw'
  | 'webtoon-to-video'
  | 'webtoon-to-video-nsfw'
  | 'webnovel-trailer'
  | 'webnovel-trailer-nsfw'
  | 'text-to-video-rc3'            // RC3 stepper (#991) — created only when the RC3 kill-switch is ON
  | 'webnovel-trailer-rc3'         // RC3 stepper (#991)
  | 'manga-to-video-rc3'           // RC3 comic (#1209) — created only when both RC3 switches are ON
  | 'webtoon-to-video-rc3'         // RC3 comic (#1209)
  | 'manga-to-webtoon'
  | 'manga-to-webtoon-nsfw'
  | 'video-to-video'
  | 'video-to-video-nsfw'
  | 'ip-to-video'
  | 'image-to-video';              // legacy — kept for backward compatibility only

// Which underlying pipeline a project type uses
export type ProjectPipeline = 'text-to-video' | 'image-to-video' | 'video-to-video';

/**
 * Project types with a Character (3) / Item (5) / Background (6) hub —
 * these three stages share a tab-switcher in Mithril.tsx (`showCharacterHub`)
 * and MithrilContext's goToNextStage gives Character a special first-visit
 * detour through Item/Background. Single source of truth so the two files
 * can't drift on which types this applies to.
 */
export const CHARACTER_HUB_PROJECT_TYPES = ['webnovel-trailer', 'webnovel-trailer-nsfw', 'text-to-video', 'text-to-video-nsfw'] as const;

// Stage definition structure
export interface StageDefinition {
  id: number;
  key: string;           // Unique identifier (e.g., 'upload', 'image-splitter')
  labelKey: string;      // i18n key for stage label
  /**
   * i18n key for the one-line description shown under the stage title in StageRail.
   * Optional — when unset, `getStageDescriptionKey` falls back to the shared
   * description for this stage's `labelKey` (see STAGE_DESCRIPTION_KEYS). Set it
   * explicitly only when a project type needs to diverge from that shared copy.
   */
  descriptionKey?: string;
  component: string;     // Component name for dynamic rendering
  /**
   * Component to render instead of `component` when uiMode is 'simple'.
   * Lets a stage present a reduced, guided surface without forking the stage
   * list. Unset means both modes share `component`.
   */
  simpleComponent?: string;
  /**
   * Visibility of this stage in the main pipeline stepper.
   * - 'pipeline': shows as a step (default)
   * - 'tool': not shown as a step, but can still be rendered/used if navigated directly
   */
  visibility?: 'pipeline' | 'tool';
}

// Project type configuration
export interface ProjectTypeConfig {
  type: ProjectType;
  labelKey: string;        // i18n key for project type name
  descriptionKey: string;  // i18n key for description
  icon: string;            // Icon identifier for UI
  stages: StageDefinition[];
  pipeline: ProjectPipeline; // Which pipeline stages this type uses
  isNsfw: boolean;
  /** If true, this type is not shown as a creation option (legacy/backward compat) */
  deprecated?: boolean;
}

// Stage configurations for Text-to-Video (existing pipeline)
const TEXT_TO_VIDEO_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter', labelKey: 'mithril_stage_id_converter', component: 'IdConverter' },
  // Tool-only (#699): the split is launched from Stage 1's 영상 구성 panel, so the
  // stepper drops this screen while direct navigation still reaches it.
  { id: 2, key: 'story-splitter', labelKey: 'mithril_stage2', component: 'StorySplitter', visibility: 'tool' },
  // Tool-only: kept for backwards compatibility + on-demand usage, but removed from the pipeline stepper.
  { id: 3, key: 'character-sheet', labelKey: 'mithril_stage3', component: 'CharacterSheetGenerator', visibility: 'tool' },
  { id: 37, key: 'character-labeling', labelKey: 'mithril_stage_character_labeling', component: 'CharacterLabeling', visibility: 'tool' },
  { id: 35, key: 'story-adaptation', labelKey: 'mithril_stage_story_adaptation', component: 'StoryAdaptation' },
  { id: 38, key: 'video-script', labelKey: 'mithril_stage_video_script', component: 'VideoScript', visibility: 'tool' },
  // RC3 test lane (#979/#980): admin-only, reached from the Story Adaptation page. Not in the stepper.
  { id: 40, key: 'rc3-script', labelKey: 'mithril_stage_rc3_script', component: 'Rc3Script', visibility: 'tool' },
  { id: 4, key: 'storyboard', labelKey: 'mithril_stage4', component: 'WebnovelStoryboardGenerator', visibility: 'tool' },
  { id: 36, key: 'direction-analysis', labelKey: 'mithril_stage_direction_analysis', component: 'DirectionAnalysis', visibility: 'tool' },
  { id: 5, key: 'prop-designer', labelKey: 'mithril_stage5_prop', component: 'PropDesigner' },
  { id: 6, key: 'bg-sheet', labelKey: 'mithril_stage5', component: 'BgSheetGenerator' },
  // Simple mode shares the webnovel-trailer image generator (grid/list/kanban
  // views) so the two guided flows present one image-gen UI; expert keeps the
  // dedicated ImageGenerator.
  { id: 7, key: 'image-gen', labelKey: 'mithril_stage6', component: 'ImageGenerator', simpleComponent: 'WebnovelTrailerImageGenerator' },
  { id: 8, key: 'video-gen', labelKey: 'mithril_stage7', component: 'WebnovelTrailer' },
  // Tool-only: folded into the "video generation" step rather than getting its own
  // numbered step - reachable via the video-gen stage's Next button (see the
  // stage-39-aware chaining in MithrilContext's pipelineStageIds and Mithril.tsx's
  // lastStageId). Shared with webnovel-trailer: both write to the same clip store.
  { id: 39, key: 'timeline-review', labelKey: 'mithril_stage_timeline_review', component: 'WebnovelTrailerTimelineReview', visibility: 'tool' },
];

// Stage configurations for Text-to-Video NSFW (mirrors TEXT_TO_VIDEO_STAGES)
const TEXT_TO_VIDEO_NSFW_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter', labelKey: 'mithril_stage_id_converter', component: 'IdConverter' },
  // Tool-only (#699): the split is launched from Stage 1's 영상 구성 panel, so the
  // stepper drops this screen while direct navigation still reaches it.
  { id: 2, key: 'story-splitter', labelKey: 'mithril_stage2', component: 'StorySplitter', visibility: 'tool' },
  { id: 3, key: 'character-sheet', labelKey: 'mithril_stage3', component: 'CharacterSheetGenerator', visibility: 'tool' },
  { id: 37, key: 'character-labeling', labelKey: 'mithril_stage_character_labeling', component: 'CharacterLabeling', visibility: 'tool' },
  { id: 35, key: 'story-adaptation', labelKey: 'mithril_stage_story_adaptation', component: 'StoryAdaptation' },
  { id: 38, key: 'video-script', labelKey: 'mithril_stage_video_script', component: 'VideoScript', visibility: 'tool' },
  { id: 4, key: 'storyboard', labelKey: 'mithril_stage4', component: 'WebnovelStoryboardGenerator', visibility: 'tool' },
  { id: 36, key: 'direction-analysis', labelKey: 'mithril_stage_direction_analysis', component: 'DirectionAnalysis', visibility: 'tool' },
  { id: 5, key: 'prop-designer', labelKey: 'mithril_stage5_prop', component: 'PropDesigner' },
  { id: 6, key: 'bg-sheet', labelKey: 'mithril_stage5', component: 'BgSheetGenerator' },
  { id: 7, key: 'image-gen', labelKey: 'mithril_stage6', component: 'NsfwImageGenerator' },
  { id: 8, key: 'video-gen', labelKey: 'mithril_stage7', component: 'WebnovelTrailer' },
  // Tool-only: folded into the "video generation" step rather than getting its own
  // numbered step - reachable via the video-gen stage's Next button (see the
  // stage-39-aware chaining in MithrilContext's pipelineStageIds and Mithril.tsx's
  // lastStageId). Shared with webnovel-trailer: both write to the same clip store.
  { id: 39, key: 'timeline-review', labelKey: 'mithril_stage_timeline_review', component: 'WebnovelTrailerTimelineReview', visibility: 'tool' },
];

// Stage configurations for Text-to-Video with 3D BG (replaces BgSheetGenerator with AnimeBgStudio)
const TEXT_TO_VIDEO_3D_BG_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter', labelKey: 'mithril_stage_id_converter', component: 'IdConverter' },
  // Tool-only (#699): the split is launched from Stage 1's 영상 구성 panel, so the
  // stepper drops this screen while direct navigation still reaches it.
  { id: 2, key: 'story-splitter', labelKey: 'mithril_stage2', component: 'StorySplitter', visibility: 'tool' },
  { id: 3, key: 'character-sheet', labelKey: 'mithril_stage3', component: 'CharacterSheetGenerator', visibility: 'tool' },
  { id: 37, key: 'character-labeling', labelKey: 'mithril_stage_character_labeling', component: 'CharacterLabeling', visibility: 'tool' },
  { id: 4, key: 'storyboard', labelKey: 'mithril_stage4', component: 'StoryboardGenerator' },
  { id: 5, key: 'prop-designer', labelKey: 'mithril_stage5_prop', component: 'PropDesigner' },
  { id: 6, key: 'anime-bg-studio', labelKey: 'mithril_stage5_3d_bg', component: 'AnimeBgStudio' },
  { id: 7, key: 'image-gen', labelKey: 'mithril_stage6', component: 'ImageGenerator' },
  { id: 8, key: 'video-gen', labelKey: 'mithril_stage7', component: 'VideoGenerator' },
];

// Stage configurations for Image-to-Video (manga/webtoon pipeline)
const IMAGE_TO_VIDEO_STAGES: StageDefinition[] = [
  { id: 1, key: 'image-splitter', labelKey: 'mithril_i2v_stage1', component: 'ImageSplitter' },
  { id: 2, key: 'panel-editor', labelKey: 'mithril_i2v_stage2', component: 'PanelEditor' },
  { id: 3, key: 'image-to-script', labelKey: 'mithril_i2v_stage3', component: 'ImageToScriptWriter' },
  { id: 4, key: 'storyboard-editor', labelKey: 'mithril_i2v_stage4', component: 'StoryboardEditor' },
  { id: 5, key: 'video-gen', labelKey: 'mithril_i2v_stage5', component: 'I2VVideoGenerator' },
];

// Stage configurations for manga NSFW — PanelColorizer at Stage 2, CsvVideoGenerator at Stage 5
const IMAGE_TO_VIDEO_NSFW_STAGES: StageDefinition[] = [
  { id: 1, key: 'image-splitter',  labelKey: 'mithril_i2v_stage1',  component: 'ImageSplitter' },
  { id: 2, key: 'panel-colorizer', labelKey: 'mithril_i2v_stage2_colorizer', component: 'PanelColorizer' },
  { id: 3, key: 'image-to-script', labelKey: 'mithril_i2v_stage3',  component: 'ImageToScriptWriter' },
  { id: 4, key: 'style-converter', labelKey: 'mithril_i2v_stage_style_converter', component: 'ModelsLabStyleConverter' },
  { id: 5, key: 'csv-video-gen',   labelKey: 'mithril_i2v_stage5',  component: 'CsvVideoGenerator' },
];

// Stage configurations for webtoon NSFW — PanelEditor at Stage 2, CsvVideoGenerator at Stage 5
const IMAGE_TO_VIDEO_WEBTOON_NSFW_STAGES: StageDefinition[] = [
  { id: 1, key: 'image-splitter',  labelKey: 'mithril_i2v_stage1',  component: 'ImageSplitter' },
  { id: 2, key: 'panel-editor',    labelKey: 'mithril_i2v_stage2',   component: 'PanelEditor' },
  { id: 3, key: 'image-to-script', labelKey: 'mithril_i2v_stage3',  component: 'ImageToScriptWriter' },
  { id: 4, key: 'style-converter', labelKey: 'mithril_i2v_stage_style_converter', component: 'ModelsLabStyleConverter' },
  { id: 5, key: 'csv-video-gen',   labelKey: 'mithril_i2v_stage5',  component: 'CsvVideoGenerator' },
];

// Stage configurations for manga (non-NSFW) — PanelColorizer at Stage 2, CSV video generator
const IMAGE_TO_VIDEO_CSV_STAGES: StageDefinition[] = [
  { id: 1, key: 'image-splitter',  labelKey: 'mithril_i2v_stage1',  component: 'ImageSplitter' },
  { id: 9, key: 'character-designer', labelKey: 'mithril_i2v_stage_character_designer', component: 'CharacterDesigner' },
  { id: 2, key: 'panel-colorizer', labelKey: 'mithril_i2v_stage2_colorizer', component: 'PanelColorizer' },
  { id: 3, key: 'image-to-script', labelKey: 'mithril_i2v_stage3',  component: 'ImageToScriptWriter' },
  { id: 4, key: 'style-converter', labelKey: 'mithril_i2v_stage_style_converter', component: 'ModelsLabStyleConverter' },
  { id: 5, key: 'csv-video-gen',   labelKey: 'mithril_i2v_stage5',  component: 'CsvVideoGenerator' },
];

// Stage configurations for webtoon (non-NSFW) — PanelEditor at Stage 2, CSV video generator
const IMAGE_TO_VIDEO_WEBTOON_STAGES: StageDefinition[] = [
  { id: 1, key: 'image-splitter',  labelKey: 'mithril_i2v_stage1',  component: 'ImageSplitter' },
  { id: 2, key: 'panel-editor',    labelKey: 'mithril_i2v_stage2',   component: 'PanelEditor' },
  { id: 9, key: 'character-designer', labelKey: 'mithril_i2v_stage_character_designer', component: 'CharacterDesigner' },
  { id: 3, key: 'image-to-script', labelKey: 'mithril_i2v_stage3',  component: 'ImageToScriptWriter' },
  { id: 4, key: 'style-converter', labelKey: 'mithril_i2v_stage_style_converter', component: 'ModelsLabStyleConverter' },
  { id: 5, key: 'csv-video-gen',   labelKey: 'mithril_i2v_stage5',  component: 'CsvVideoGenerator' },
];

// Stage configurations for Manga-to-Webtoon pipeline (image-to-video pipeline)
const MANGA_TO_WEBTOON_STAGES: StageDefinition[] = [
  { id: 1, key: 'image-splitter',   labelKey: 'mithril_i2v_stage1',                    component: 'ImageSplitter' },
  { id: 9, key: 'character-designer', labelKey: 'mithril_i2v_stage_character_designer', component: 'CharacterDesigner' },
  { id: 2, key: 'panel-colorizer',  labelKey: 'mithril_i2v_stage2_colorizer',          component: 'PanelColorizer' },
  { id: 3, key: 'webtoon-reframe',  labelKey: 'mithril_i2v_stage_webtoon_reframe',     component: 'WebtoonReframe' },
  { id: 4, key: 'webtoon-composer', labelKey: 'mithril_i2v_stage_webtoon_composer',    component: 'WebtoonComposer' },
];

// Stage configurations for Manga-to-Webtoon NSFW pipeline (mirrors non-NSFW; kept separate for future divergence)
const MANGA_TO_WEBTOON_NSFW_STAGES: StageDefinition[] = [
  { id: 1, key: 'image-splitter',   labelKey: 'mithril_i2v_stage1',                    component: 'ImageSplitter' },
  { id: 9, key: 'character-designer', labelKey: 'mithril_i2v_stage_character_designer', component: 'CharacterDesigner' },
  { id: 2, key: 'panel-colorizer',  labelKey: 'mithril_i2v_stage2_colorizer',          component: 'PanelColorizer' },
  { id: 3, key: 'webtoon-reframe',  labelKey: 'mithril_i2v_stage_webtoon_reframe',     component: 'WebtoonReframe' },
  { id: 4, key: 'webtoon-composer', labelKey: 'mithril_i2v_stage_webtoon_composer',    component: 'WebtoonComposer' },
];

// Stage configurations for Video-to-Video restyle pipeline
const VIDEO_TO_VIDEO_STAGES: StageDefinition[] = [
  { id: 1, key: 'clip-upload', labelKey: 'mithril_v2v_stage1', component: 'ClipUploadStyle' },
  { id: 2, key: 'restyle-review', labelKey: 'mithril_v2v_stage2', component: 'RestyleReview' },
];

// Stage configuration for "IP → Video": no ID-converter/story-adaptation —
// straight to character setup (PropDesigner, which already supports adding
// characters manually with no source script, and already treats its image
// generation as optional), then a video generator that can @-mention those
// characters into the prompt.
const IP_TO_VIDEO_STAGES: StageDefinition[] = [
  { id: 1, key: 'character-setup', labelKey: 'mithril_ip_stage_characters', component: 'PropDesigner' },
  { id: 2, key: 'ip-video-gen', labelKey: 'mithril_ip_stage1', component: 'IpVideoGenerator' },
];

// RC3 stepper (#991): source -> script -> sheets -> direction -> storyboard -> video.
// Sheets come before direction because the direction job snapshots the sheets when it is
// submitted. Both RC3 types share this list. Source stays A's IdConverter + splitter (RC3 01
// needs the glossary and the split parts).
const RC3_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter', labelKey: 'mithril_stage_id_converter', component: 'IdConverter' },
  { id: 2, key: 'story-splitter', labelKey: 'mithril_stage2', component: 'StorySplitter', visibility: 'tool' },
  { id: 40, key: 'rc3-script', labelKey: 'mithril_stage_rc3_script_step', component: 'Rc3ScriptStep' },
  { id: 41, key: 'rc3-sheets', labelKey: 'mithril_stage_rc3_sheets', component: 'Rc3SheetsStep' },
  { id: 42, key: 'rc3-direction', labelKey: 'mithril_stage_rc3_direction', component: 'Rc3DirectionStep' },
  { id: 43, key: 'rc3-storyboard', labelKey: 'mithril_stage_rc3_storyboard', component: 'Rc3StoryboardStep' },
  { id: 44, key: 'rc3-video', labelKey: 'mithril_stage_rc3_video', component: 'Rc3VideoStep' },
  { id: 45, key: 'rc3-final-cut', labelKey: 'mithril_stage_rc3_final_cut', component: 'Rc3FinalCutStep' },
];

// RC3 comics (#1209): the Comic step makes the story text, then the same steps as a novel.
const RC3_COMIC_STAGES: StageDefinition[] = [
  { id: 46, key: 'rc3-comic', labelKey: 'mithril_stage_rc3_comic', component: 'ComicStep' },
  ...RC3_STAGES,
];

// Stage configurations for Webnovel Trailer pipeline
const WEBNOVEL_TRAILER_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter',    labelKey: 'mithril_stage_id_converter',      component: 'IdConverter' },
  { id: 2, key: 'story-splitter',  labelKey: 'mithril_stage2',                  component: 'StorySplitter',           visibility: 'tool' },
  { id: 3, key: 'character-sheet', labelKey: 'mithril_stage3',                  component: 'CharacterSheetGenerator', visibility: 'tool' },
  { id: 37, key: 'character-labeling', labelKey: 'mithril_stage_character_labeling', component: 'CharacterLabeling', visibility: 'tool' },
  { id: 35, key: 'story-adaptation', labelKey: 'mithril_stage_story_adaptation', component: 'StoryAdaptation' },
  { id: 38, key: 'video-script', labelKey: 'mithril_stage_video_script', component: 'VideoScript', visibility: 'tool' },
  { id: 4, key: 'storyboard',      labelKey: 'mithril_stage4',                  component: 'WebnovelStoryboardGenerator', visibility: 'tool' },
  { id: 36, key: 'direction-analysis', labelKey: 'mithril_stage_direction_analysis', component: 'DirectionAnalysis', visibility: 'tool' },
  { id: 5, key: 'prop-designer',   labelKey: 'mithril_stage5_prop',        component: 'PropDesigner' },
  { id: 6, key: 'bg-sheet',        labelKey: 'mithril_stage5',             component: 'WebnovelTrailerBgSheetGenerator' },
  { id: 7, key: 'image-gen',       labelKey: 'mithril_stage6',             component: 'WebnovelTrailerImageGenerator' },
  { id: 8, key: 'video-gen',       labelKey: 'mithril_stage7',             component: 'WebnovelTrailer' },
  // Tool-only: folded into the "video generation" step rather than getting its own
  // numbered step - reachable via the video-gen stage's Next button.
  { id: 39, key: 'timeline-review', labelKey: 'mithril_stage_timeline_review', component: 'WebnovelTrailerTimelineReview', visibility: 'tool' },
];

// Project type configurations
export const PROJECT_TYPE_CONFIGS: Record<ProjectType, ProjectTypeConfig> = {
  'text-to-video': {
    type: 'text-to-video',
    labelKey: 'project_type_text_to_video',
    descriptionKey: 'project_type_text_to_video_desc',
    icon: 'FileText',
    stages: TEXT_TO_VIDEO_STAGES,
    pipeline: 'text-to-video',
    isNsfw: false,
  },
  'text-to-video-nsfw': {
    type: 'text-to-video-nsfw',
    labelKey: 'project_type_text_to_video_nsfw',
    descriptionKey: 'project_type_text_to_video_nsfw_desc',
    icon: 'FileText',
    stages: TEXT_TO_VIDEO_NSFW_STAGES,
    pipeline: 'text-to-video',
    isNsfw: true,
  },
  'text-to-video-anime-bg': {
    type: 'text-to-video-anime-bg',
    labelKey: 'project_type_text_to_video_3d_bg',
    descriptionKey: 'project_type_text_to_video_3d_bg_desc',
    icon: 'FileText',
    stages: TEXT_TO_VIDEO_3D_BG_STAGES,
    pipeline: 'text-to-video',
    isNsfw: false,
  },
  'text-to-video-nsfw-anime-bg': {
    type: 'text-to-video-nsfw-anime-bg',
    labelKey: 'project_type_text_to_video_nsfw_3d_bg',
    descriptionKey: 'project_type_text_to_video_nsfw_3d_bg_desc',
    icon: 'FileText',
    stages: TEXT_TO_VIDEO_3D_BG_STAGES,
    pipeline: 'text-to-video',
    isNsfw: true,
  },
  'manga-to-video': {
    type: 'manga-to-video',
    labelKey: 'project_type_manga_to_video',
    descriptionKey: 'project_type_manga_to_video_desc',
    icon: 'BookOpen',
    stages: IMAGE_TO_VIDEO_CSV_STAGES,
    pipeline: 'image-to-video',
    isNsfw: false,
  },
  'manga-to-video-nsfw': {
    type: 'manga-to-video-nsfw',
    labelKey: 'project_type_manga_to_video_nsfw',
    descriptionKey: 'project_type_manga_to_video_nsfw_desc',
    icon: 'BookOpen',
    stages: IMAGE_TO_VIDEO_NSFW_STAGES,
    pipeline: 'image-to-video',
    isNsfw: true,
  },
  'webtoon-to-video': {
    type: 'webtoon-to-video',
    labelKey: 'project_type_webtoon_to_video',
    descriptionKey: 'project_type_webtoon_to_video_desc',
    icon: 'Palette',
    stages: IMAGE_TO_VIDEO_WEBTOON_STAGES,
    pipeline: 'image-to-video',
    isNsfw: false,
  },
  'webtoon-to-video-nsfw': {
    type: 'webtoon-to-video-nsfw',
    labelKey: 'project_type_webtoon_to_video_nsfw',
    descriptionKey: 'project_type_webtoon_to_video_nsfw_desc',
    icon: 'Palette',
    stages: IMAGE_TO_VIDEO_WEBTOON_NSFW_STAGES,
    pipeline: 'image-to-video',
    isNsfw: true,
  },
  'webnovel-trailer': {
    type: 'webnovel-trailer',
    labelKey: 'project_type_webnovel_trailer',
    descriptionKey: 'project_type_webnovel_trailer_desc',
    icon: 'BookText',
    stages: WEBNOVEL_TRAILER_STAGES,
    pipeline: 'text-to-video',
    isNsfw: false,
  },
  'webnovel-trailer-nsfw': {
    type: 'webnovel-trailer-nsfw',
    labelKey: 'project_type_webnovel_trailer_nsfw',
    descriptionKey: 'project_type_webnovel_trailer_nsfw_desc',
    icon: 'BookText',
    stages: WEBNOVEL_TRAILER_STAGES,
    pipeline: 'text-to-video',
    isNsfw: true,
  },
  // RC3 types: never in the creation picker (deprecated). `createProject` maps to them
  // when the RC3 kill-switch is ON (see `toRc3ProjectType`).
  'text-to-video-rc3': {
    type: 'text-to-video-rc3',
    labelKey: 'project_type_text_to_video_rc3',
    descriptionKey: 'project_type_text_to_video_rc3_desc',
    icon: 'FileText',
    stages: RC3_STAGES,
    pipeline: 'text-to-video',
    isNsfw: false,
    deprecated: true,
  },
  'webnovel-trailer-rc3': {
    type: 'webnovel-trailer-rc3',
    labelKey: 'project_type_webnovel_trailer_rc3',
    descriptionKey: 'project_type_webnovel_trailer_rc3_desc',
    icon: 'BookText',
    stages: RC3_STAGES,
    pipeline: 'text-to-video',
    isNsfw: false,
    deprecated: true,
  },
  'manga-to-video-rc3': {
    type: 'manga-to-video-rc3',
    labelKey: 'project_type_manga_to_video_rc3',
    descriptionKey: 'project_type_manga_to_video_rc3_desc',
    icon: 'BookOpen',
    stages: RC3_COMIC_STAGES,
    pipeline: 'image-to-video',
    isNsfw: false,
    deprecated: true,
  },
  'webtoon-to-video-rc3': {
    type: 'webtoon-to-video-rc3',
    labelKey: 'project_type_webtoon_to_video_rc3',
    descriptionKey: 'project_type_webtoon_to_video_rc3_desc',
    icon: 'Palette',
    stages: RC3_COMIC_STAGES,
    pipeline: 'image-to-video',
    isNsfw: false,
    deprecated: true,
  },
  'manga-to-webtoon': {
    type: 'manga-to-webtoon',
    labelKey: 'project_type_manga_to_webtoon',
    descriptionKey: 'project_type_manga_to_webtoon_desc',
    icon: 'ScrollText',
    stages: MANGA_TO_WEBTOON_STAGES,
    pipeline: 'image-to-video',
    isNsfw: false,
  },
  'manga-to-webtoon-nsfw': {
    type: 'manga-to-webtoon-nsfw',
    labelKey: 'project_type_manga_to_webtoon_nsfw',
    descriptionKey: 'project_type_manga_to_webtoon_nsfw_desc',
    icon: 'ScrollText',
    stages: MANGA_TO_WEBTOON_NSFW_STAGES,
    pipeline: 'image-to-video',
    isNsfw: true,
  },
  'video-to-video': {
    type: 'video-to-video',
    labelKey: 'project_type_video_to_video',
    descriptionKey: 'project_type_video_to_video_desc',
    icon: 'Film',
    stages: VIDEO_TO_VIDEO_STAGES,
    pipeline: 'video-to-video',
    isNsfw: false,
  },
  'video-to-video-nsfw': {
    type: 'video-to-video-nsfw',
    labelKey: 'project_type_video_to_video_nsfw',
    descriptionKey: 'project_type_video_to_video_nsfw_desc',
    icon: 'Film',
    stages: VIDEO_TO_VIDEO_STAGES,
    pipeline: 'video-to-video',
    isNsfw: true,
  },
  'ip-to-video': {
    type: 'ip-to-video',
    labelKey: 'project_type_ip_to_video',
    descriptionKey: 'project_type_ip_to_video_desc',
    icon: 'Wand2',
    stages: IP_TO_VIDEO_STAGES,
    pipeline: 'text-to-video',
    isNsfw: false,
  },
  // Legacy type — kept so existing projects load correctly; not shown in creation UI
  'image-to-video': {
    type: 'image-to-video',
    labelKey: 'project_type_image_to_video',
    descriptionKey: 'project_type_image_to_video_desc',
    icon: 'Images',
    stages: IMAGE_TO_VIDEO_STAGES,
    pipeline: 'image-to-video',
    isNsfw: false,
    deprecated: true,
  },
};

// Helper functions

/**
 * Get the configuration for a project type.
 * Falls back to the default type if the given type is unknown (e.g. stale Firestore data).
 */
export function getProjectTypeConfig(type: ProjectType): ProjectTypeConfig {
  return PROJECT_TYPE_CONFIGS[type] ?? PROJECT_TYPE_CONFIGS[getDefaultProjectType()];
}

/** Whether a project is adult (NSFW): its picture requests are marked so they stay on Gemini (`withAdultHeader`). */
export function isAdultProject(project: { projectType: ProjectType } | null | undefined): boolean {
  return project ? getProjectTypeConfig(project.projectType).isNsfw : false;
}

/**
 * Shared stage descriptions, keyed by `labelKey`.
 *
 * A stage's label is reused across project types (e.g. `mithril_stage6` is the image
 * generator in every text-to-video variant), so the description belongs to the label,
 * not to each of the 12 stage arrays. A stage may still override with its own
 * `descriptionKey` when a project type needs different copy.
 */
const STAGE_DESCRIPTION_KEYS: Record<string, string> = {
  mithril_stage_id_converter: 'mithril_stage_id_converter_desc',
  mithril_stage2: 'mithril_stage2_desc',
  mithril_stage3: 'mithril_stage3_desc',
  mithril_stage_character_labeling: 'mithril_stage_character_labeling_desc',
  mithril_stage_story_adaptation: 'mithril_stage_story_adaptation_desc',
  mithril_stage_video_script: 'mithril_stage_video_script_desc',
  mithril_stage_rc3_script: 'mithril_stage_rc3_script_desc',
  mithril_stage_rc3_script_step: 'mithril_stage_rc3_script_step_desc',
  mithril_stage_rc3_sheets: 'mithril_stage_rc3_sheets_desc',
  mithril_stage_rc3_direction: 'mithril_stage_rc3_direction_desc',
  mithril_stage_rc3_storyboard: 'mithril_stage_rc3_storyboard_desc',
  mithril_stage_rc3_video: 'mithril_stage_rc3_video_desc',
  mithril_stage_rc3_final_cut: 'mithril_stage_rc3_final_cut_desc',
  mithril_stage_rc3_comic: 'mithril_stage_rc3_comic_desc',
  mithril_stage4: 'mithril_stage4_desc',
  mithril_stage_direction_analysis: 'mithril_stage_direction_analysis_desc',
  mithril_stage5_prop: 'mithril_stage5_prop_desc',
  mithril_stage5: 'mithril_stage5_desc',
  mithril_stage5_3d_bg: 'mithril_stage5_3d_bg_desc',
  mithril_stage6: 'mithril_stage6_desc',
  mithril_stage7: 'mithril_stage7_desc',
  mithril_i2v_stage1: 'mithril_i2v_stage1_desc',
  mithril_i2v_stage2: 'mithril_i2v_stage2_desc',
  mithril_i2v_stage2_colorizer: 'mithril_i2v_stage2_colorizer_desc',
  mithril_i2v_stage3: 'mithril_i2v_stage3_desc',
  mithril_i2v_stage4: 'mithril_i2v_stage4_desc',
  mithril_i2v_stage5: 'mithril_i2v_stage5_desc',
  mithril_i2v_stage_style_converter: 'mithril_i2v_stage_style_converter_desc',
  mithril_i2v_stage_character_designer: 'mithril_i2v_stage_character_designer_desc',
  mithril_i2v_stage_webtoon_reframe: 'mithril_i2v_stage_webtoon_reframe_desc',
  mithril_i2v_stage_webtoon_composer: 'mithril_i2v_stage_webtoon_composer_desc',
  mithril_stage_timeline_review: 'mithril_stage_timeline_review_desc',
  mithril_v2v_stage1: 'mithril_v2v_stage1_desc',
  mithril_v2v_stage2: 'mithril_v2v_stage2_desc',
  mithril_ip_stage1: 'mithril_ip_stage1_desc',
  mithril_ip_stage_characters: 'mithril_ip_stage_characters_desc',
};

/** i18n key for a stage's one-line description, or undefined when it has none. */
export function getStageDescriptionKey(stage: StageDefinition): string | undefined {
  return stage.descriptionKey ?? STAGE_DESCRIPTION_KEYS[stage.labelKey];
}

/**
 * Stage keys that are demoted to `visibility: 'tool'` in simple mode.
 *
 * Simple mode is not a separate shell — it is the same stepper with fewer
 * numbered steps. These still *run* (the guided hooks drive them headlessly
 * between the visible steps); they just lose their own step and stay reachable
 * by direct navigation, exactly like any other tool-only stage.
 *
 * Expert mode is unaffected: the STAGE literals above remain its single source
 * of truth, so a stage never disappears from the professional stepper.
 */
const SIMPLE_MODE_TOOL_KEYS: ReadonlySet<string> = new Set([
  'prop-designer',
  'bg-sheet',
  'storyboard',
]);

/**
 * Stage keys demoted to tools in simple mode ONLY when the project type also
 * defines a story-adaptation stage (see `simpleModeHasAdaptation`).
 *
 * In the guided flow the user supplies the source file at the very start and the
 * quickstart already runs ID conversion headlessly as part of its ingest, so
 * Story Adaptation is the first numbered step and the ID Converter is reduced to
 * a small status/re-run button on that page (it stays reachable as a tool stage).
 * Types without a story-adaptation stage (e.g. the 3D-BG variants) keep the
 * ID Converter as their first step.
 */
const SIMPLE_MODE_TOOL_IF_ADAPTATION_KEYS: ReadonlySet<string> = new Set([
  'id-converter',
]);

/**
 * Stage keys that are *promoted* from tool to a numbered step in simple mode.
 *
 * The mirror of SIMPLE_MODE_TOOL_KEYS. Character Sheet is tool-only in the
 * expert stepper (it is reached on demand from the character hub), but the
 * guided flow makes it one of its four visible steps, so the user sees the
 * cast before frames are generated.
 */
const SIMPLE_MODE_STEP_KEYS: ReadonlySet<string> = new Set([
  'character-sheet',
]);

/** Default mode for every helper below — never silently narrow the expert stepper. */
const DEFAULT_HELPER_UI_MODE: UiMode = 'expert';

/**
 * Apply the simple-mode overlay to one stage: swap in `simpleComponent` when the
 * stage declares one, and demote the keys in SIMPLE_MODE_TOOL_KEYS to tools.
 * In expert mode this is the identity function (same object reference).
 */
function resolveStageForMode(
  stage: StageDefinition,
  uiMode: UiMode,
  hasAdaptation = false,
): StageDefinition {
  if (uiMode !== 'simple') return stage;

  const needsDemotion =
    (SIMPLE_MODE_TOOL_KEYS.has(stage.key) ||
      (hasAdaptation && SIMPLE_MODE_TOOL_IF_ADAPTATION_KEYS.has(stage.key))) &&
    isPipelineStage(stage);
  const needsPromotion = SIMPLE_MODE_STEP_KEYS.has(stage.key) && !isPipelineStage(stage);
  if (!needsDemotion && !needsPromotion && !stage.simpleComponent) return stage;

  let visibility = stage.visibility;
  if (needsDemotion) visibility = 'tool';
  if (needsPromotion) visibility = 'pipeline';

  return {
    ...stage,
    component: stage.simpleComponent ?? stage.component,
    visibility,
  };
}

/** True when the type's stage list contains a story-adaptation stage. */
function simpleModeHasAdaptation(stages: StageDefinition[]): boolean {
  return stages.some(s => s.key === 'story-adaptation');
}

/**
 * Simple-mode ordering. The expert array lists character-sheet (3) before
 * story-adaptation (35) because 3 is a tool there, but in simple mode both are
 * numbered steps and the guided order is adaptation -> character sheet. Move the
 * character sheet to sit right after story-adaptation (stage ids are untouched,
 * and the expert order is never reordered). No-op when either stage is absent or
 * already in order.
 */
function reorderForSimpleMode(stages: StageDefinition[]): StageDefinition[] {
  const adaptIdx = stages.findIndex(s => s.key === 'story-adaptation');
  const sheetIdx = stages.findIndex(s => s.key === 'character-sheet');
  if (adaptIdx === -1 || sheetIdx === -1 || sheetIdx > adaptIdx) return stages;
  const next = stages.slice();
  const [sheet] = next.splice(sheetIdx, 1);
  // adaptIdx is still valid: the sheet came from before it, so adaptation shifted left by one.
  next.splice(adaptIdx, 0, sheet);
  return next;
}

export function isPipelineStage(stage: StageDefinition): boolean {
  return (stage.visibility ?? 'pipeline') === 'pipeline';
}

/**
 * All stages for a project type with the mode overlay applied — including
 * tool-only ones. Use this (not PROJECT_TYPE_CONFIGS[type].stages) anywhere the
 * resolved `component` matters.
 */
export function getModeStages(type: ProjectType, uiMode: UiMode = DEFAULT_HELPER_UI_MODE): StageDefinition[] {
  const stages = PROJECT_TYPE_CONFIGS[type]?.stages;
  if (!stages) return [];
  if (uiMode !== 'simple') return stages.map(s => resolveStageForMode(s, uiMode));
  const hasAdaptation = simpleModeHasAdaptation(stages);
  const resolved = stages.map(s => resolveStageForMode(s, uiMode, hasAdaptation));
  return hasAdaptation ? reorderForSimpleMode(resolved) : resolved;
}

export function getPipelineStages(type: ProjectType, uiMode: UiMode = DEFAULT_HELPER_UI_MODE): StageDefinition[] {
  return getModeStages(type, uiMode).filter(isPipelineStage);
}

/**
 * Get the total number of stages for a project type
 */
export function getTotalStages(type: ProjectType, uiMode: UiMode = DEFAULT_HELPER_UI_MODE): number {
  // Total *pipeline* steps (what the user sees in the stepper)
  return getPipelineStages(type, uiMode).length;
}

/**
 * Get a specific stage configuration
 */
export function getStageConfig(
  type: ProjectType,
  stageId: number,
  uiMode: UiMode = DEFAULT_HELPER_UI_MODE,
): StageDefinition | undefined {
  const stages = PROJECT_TYPE_CONFIGS[type]?.stages;
  const stage = stages?.find(s => s.id === stageId);
  return stage && stages
    ? resolveStageForMode(stage, uiMode, simpleModeHasAdaptation(stages))
    : undefined;
}

/**
 * Check if a stage ID is valid for a project type
 */
export function isValidStage(type: ProjectType, stageId: number): boolean {
  // IDs are not guaranteed to be contiguous anymore.
  return getStageConfig(type, stageId) != null;
}

/**
 * Resolve a stage's numeric ID from its stable `key` (e.g. 'character-labeling').
 * Useful for cross-stage links that need to call setCurrentStage() without
 * hardcoding an ID that may differ (or be absent) across project types.
 */
export function getStageIdByKey(type: ProjectType, key: string): number | undefined {
  return PROJECT_TYPE_CONFIGS[type]?.stages.find(s => s.key === key)?.id;
}

/** The stage that holds the splitter's panels: Comic for an RC3 comic (#1209 D5), where stage 1 is Story setup; else 1. */
export function panelStageId(type: ProjectType | null | undefined): number {
  return (type && getStageIdByKey(type, 'rc3-comic')) ?? 1;
}

/**
 * Get all available (non-deprecated) project types for the creation UI
 */
export function getAvailableProjectTypes(): ProjectType[] {
  // Audit P3.3: a frozen Pipeline A is not offered, unless RC3 takes those types over.
  const frozen = isPipelineAFrozen() && !isRc3Enabled();
  return (Object.keys(PROJECT_TYPE_CONFIGS) as ProjectType[]).filter(
    type =>
      !PROJECT_TYPE_CONFIGS[type].deprecated &&
      !(frozen && (PIPELINE_A_TYPES as readonly string[]).includes(type))
  );
}

/**
 * Get the default project type
 */
export function getDefaultProjectType(): ProjectType {
  return 'text-to-video';
}

/**
 * Returns true for any Text-to-Video variant (general or NSFW)
 */
export function isTextToVideoType(type: ProjectType): boolean {
  return PROJECT_TYPE_CONFIGS[type]?.pipeline === 'text-to-video';
}

/**
 * Returns true for the webnovel trailer types. Their Story Adaptation runs in `trailer`
 * mode: it picks highlights and may leave parts of the source out on purpose (#906).
 */
export function isTrailerProjectType(type: ProjectType | null | undefined): boolean {
  return type === 'webnovel-trailer' || type === 'webnovel-trailer-nsfw';
}

/** True for the two RC3 stepper types (#991). */
export function isRc3ProjectType(type: ProjectType | null | undefined): boolean {
  return type === 'text-to-video-rc3' || type === 'webnovel-trailer-rc3' || isRc3ComicProjectType(type);
}

/** An RC3 project that starts from comic pages (#1209). */
export function isRc3ComicProjectType(type: ProjectType | null | undefined): boolean {
  return type === 'manga-to-video-rc3' || type === 'webtoon-to-video-rc3';
}

/**
 * Map a creation type to its RC3 twin (#991 D2). `text-to-video` and `webnovel-trailer`
 * become RC3 types; every other type passes through. Callers gate this on `isRc3Enabled()`.
 */
export function toRc3ProjectType(type: ProjectType): ProjectType {
  if (type === 'text-to-video') return 'text-to-video-rc3';
  if (type === 'webnovel-trailer') return 'webnovel-trailer-rc3';
  if (isRc3ComicEnabled()) {
    if (type === 'manga-to-video') return 'manga-to-video-rc3';
    if (type === 'webtoon-to-video') return 'webtoon-to-video-rc3';
  }
  return type;
}

/** Inverse of `toRc3ProjectType`: the type the picker/series knows. Non-RC3 types pass through. */
export function fromRc3ProjectType(type: ProjectType): ProjectType {
  if (type === 'text-to-video-rc3') return 'text-to-video';
  if (type === 'webnovel-trailer-rc3') return 'webnovel-trailer';
  if (type === 'manga-to-video-rc3') return 'manga-to-video';
  if (type === 'webtoon-to-video-rc3') return 'webtoon-to-video';
  return type;
}

/**
 * Returns true for any Image-to-Video variant (manga, webtoon, legacy, general or NSFW)
 */
export function isImageToVideoType(type: ProjectType): boolean {
  return PROJECT_TYPE_CONFIGS[type]?.pipeline === 'image-to-video';
}

/**
 * Returns true for Video-to-Video restyle variants
 */
export function isVideoToVideoType(type: ProjectType): boolean {
  return PROJECT_TYPE_CONFIGS[type]?.pipeline === 'video-to-video';
}
