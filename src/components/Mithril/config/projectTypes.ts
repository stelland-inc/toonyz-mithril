// UI mode: 'simple' renders the guided flow, 'expert' renders the full pipeline stepper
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
  | 'manga-to-webtoon'
  | 'manga-to-webtoon-nsfw'
  | 'video-to-video'
  | 'video-to-video-nsfw'
  | 'image-to-video';              // legacy — kept for backward compatibility only

// Which underlying pipeline a project type uses
export type ProjectPipeline = 'text-to-video' | 'image-to-video' | 'video-to-video';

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
// Reduced to the same 4 visible steps as WEBNOVEL_TRAILER_STAGES (id-converter
// → character-sheet → image-gen → video-gen) — story-splitter, story-adaptation,
// storyboard and prop/bg design run in the background between steps 2 and 3,
// reachable via the character hub sidebar (see CHARACTER_HUB_STAGES/TYPES in
// Mithril.tsx) instead of their own numbered step.
const TEXT_TO_VIDEO_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter', labelKey: 'mithril_stage_id_converter', component: 'IdConverter' },
  // Tool-only (#699): the split is launched from Stage 1's 영상 구성 panel, so the
  // stepper drops this screen while direct navigation still reaches it.
  { id: 2, key: 'story-splitter', labelKey: 'mithril_stage2', component: 'StorySplitter', visibility: 'tool' },
  { id: 3, key: 'character-sheet', labelKey: 'mithril_stage3', component: 'CharacterSheetGenerator' },
  { id: 37, key: 'character-labeling', labelKey: 'mithril_stage_character_labeling', component: 'CharacterLabeling', visibility: 'tool' },
  { id: 35, key: 'story-adaptation', labelKey: 'mithril_stage_story_adaptation', component: 'StoryAdaptation', visibility: 'tool' },
  { id: 38, key: 'video-script', labelKey: 'mithril_stage_video_script', component: 'VideoScript', visibility: 'tool' },
  { id: 4, key: 'storyboard', labelKey: 'mithril_stage4', component: 'WebnovelStoryboardGenerator', visibility: 'tool' },
  { id: 36, key: 'direction-analysis', labelKey: 'mithril_stage_direction_analysis', component: 'DirectionAnalysis', visibility: 'tool' },
  { id: 5, key: 'prop-designer', labelKey: 'mithril_stage5_prop', component: 'PropDesigner', visibility: 'tool' },
  { id: 6, key: 'bg-sheet', labelKey: 'mithril_stage5', component: 'BgSheetGenerator', visibility: 'tool' },
  // Shares the webnovel-trailer image generator (grid/list/kanban views, the
  // Video-Gen-style split card in list mode) instead of the older, separately
  // maintained ImageGenerator — same reasoning as sharing WebnovelTrailer for
  // video-gen just below: one image-gen UI for both pipelines instead of two
  // parallel, drifting implementations.
  { id: 7, key: 'image-gen', labelKey: 'mithril_stage6', component: 'WebnovelTrailerImageGenerator' },
  { id: 8, key: 'video-gen', labelKey: 'mithril_stage7', component: 'WebnovelTrailer' },
  // Tool-only: folded into the "video generation" step (8) rather than getting its
  // own numbered step — reachable via the video-gen stage's Next button (see the
  // stage-39-aware chaining in MithrilContext's pipelineStageIds and Mithril.tsx's
  // lastStageId). Safe to share with webnovel-trailer: this pipeline's video-gen
  // stage is the same WebnovelTrailer component, writing to the same clip store.
  { id: 39, key: 'timeline-review', labelKey: 'mithril_stage_timeline_review', component: 'WebnovelTrailerTimelineReview', visibility: 'tool' },
];

// Stage configurations for Text-to-Video NSFW (mirrors TEXT_TO_VIDEO_STAGES)
const TEXT_TO_VIDEO_NSFW_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter', labelKey: 'mithril_stage_id_converter', component: 'IdConverter' },
  // Tool-only (#699): the split is launched from Stage 1's 영상 구성 panel, so the
  // stepper drops this screen while direct navigation still reaches it.
  { id: 2, key: 'story-splitter', labelKey: 'mithril_stage2', component: 'StorySplitter', visibility: 'tool' },
  { id: 3, key: 'character-sheet', labelKey: 'mithril_stage3', component: 'CharacterSheetGenerator' },
  { id: 37, key: 'character-labeling', labelKey: 'mithril_stage_character_labeling', component: 'CharacterLabeling', visibility: 'tool' },
  { id: 35, key: 'story-adaptation', labelKey: 'mithril_stage_story_adaptation', component: 'StoryAdaptation', visibility: 'tool' },
  { id: 38, key: 'video-script', labelKey: 'mithril_stage_video_script', component: 'VideoScript', visibility: 'tool' },
  { id: 4, key: 'storyboard', labelKey: 'mithril_stage4', component: 'WebnovelStoryboardGenerator', visibility: 'tool' },
  { id: 36, key: 'direction-analysis', labelKey: 'mithril_stage_direction_analysis', component: 'DirectionAnalysis', visibility: 'tool' },
  { id: 5, key: 'prop-designer', labelKey: 'mithril_stage5_prop', component: 'PropDesigner', visibility: 'tool' },
  { id: 6, key: 'bg-sheet', labelKey: 'mithril_stage5', component: 'BgSheetGenerator', visibility: 'tool' },
  { id: 7, key: 'image-gen', labelKey: 'mithril_stage6', component: 'NsfwImageGenerator' },
  { id: 8, key: 'video-gen', labelKey: 'mithril_stage7', component: 'WebnovelTrailer' },
  // See TEXT_TO_VIDEO_STAGES above — same reasoning, same shared video-gen component.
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

// Stage configurations for Webnovel Trailer pipeline
// The main stepper is intentionally reduced (settings → character sheet →
// image gen → video) even though every stage below still runs for real —
// story-splitter, story-adaptation, storyboard and prop/bg design just execute
// in the background between steps 2 and 3, reachable via the character hub
// sidebar (see CHARACTER_HUB_STAGES in Mithril.tsx) instead of their own
// numbered step. image-gen (7) is the exception: it's a visible step in its
// own right, between character-sheet and video-gen.
const WEBNOVEL_TRAILER_STAGES: StageDefinition[] = [
  { id: 1, key: 'id-converter',    labelKey: 'mithril_stage_id_converter',      component: 'IdConverter' },
  { id: 2, key: 'story-splitter',  labelKey: 'mithril_stage2',                  component: 'StorySplitter',           visibility: 'tool' },
  { id: 3, key: 'character-sheet', labelKey: 'mithril_stage3',                  component: 'CharacterSheetGenerator' },
  { id: 37, key: 'character-labeling', labelKey: 'mithril_stage_character_labeling', component: 'CharacterLabeling', visibility: 'tool' },
  { id: 35, key: 'story-adaptation', labelKey: 'mithril_stage_story_adaptation', component: 'StoryAdaptation', visibility: 'tool' },
  { id: 38, key: 'video-script', labelKey: 'mithril_stage_video_script', component: 'VideoScript', visibility: 'tool' },
  { id: 4, key: 'storyboard',      labelKey: 'mithril_stage4',                  component: 'WebnovelStoryboardGenerator', visibility: 'tool' },
  { id: 36, key: 'direction-analysis', labelKey: 'mithril_stage_direction_analysis', component: 'DirectionAnalysis', visibility: 'tool' },
  { id: 5, key: 'prop-designer',   labelKey: 'mithril_stage5_prop',        component: 'PropDesigner', visibility: 'tool' },
  { id: 6, key: 'bg-sheet',        labelKey: 'mithril_stage5',             component: 'WebnovelTrailerBgSheetGenerator', visibility: 'tool' },
  { id: 7, key: 'image-gen',       labelKey: 'mithril_stage6',             component: 'WebnovelTrailerImageGenerator' },
  { id: 8, key: 'video-gen',       labelKey: 'mithril_stage7',             component: 'WebnovelTrailer' },
  // Tool-only: folded into the "video generation" step (3) of the reduced trailer
  // flow rather than getting its own numbered step — reachable via the video-gen
  // stage's Next button (see the trailer-specific chaining in MithrilContext's
  // pipelineStageIds and Mithril.tsx's lastStageId).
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
  mithril_stage4: 'mithril_stage4_desc',
  mithril_stage_direction_analysis: 'mithril_stage_direction_analysis_desc',
  mithril_stage5_prop: 'mithril_stage5_prop_desc',
  mithril_stage5: 'mithril_stage5_desc',
  mithril_stage5_3d_bg: 'mithril_stage5_3d_bg_desc',
  mithril_stage6: 'mithril_stage6_desc',
  mithril_stage7: 'mithril_stage7_desc',
  mithril_stage_timeline_review: 'mithril_stage_timeline_review_desc',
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
  mithril_v2v_stage1: 'mithril_v2v_stage1_desc',
  mithril_v2v_stage2: 'mithril_v2v_stage2_desc',
};

/** i18n key for a stage's one-line description, or undefined when it has none. */
export function getStageDescriptionKey(stage: StageDefinition): string | undefined {
  return stage.descriptionKey ?? STAGE_DESCRIPTION_KEYS[stage.labelKey];
}

export function isPipelineStage(stage: StageDefinition): boolean {
  return (stage.visibility ?? 'pipeline') === 'pipeline';
}

export function getPipelineStages(type: ProjectType): StageDefinition[] {
  return PROJECT_TYPE_CONFIGS[type]?.stages.filter(isPipelineStage) ?? [];
}

/**
 * Get the total number of stages for a project type
 */
export function getTotalStages(type: ProjectType): number {
  // Total *pipeline* steps (what the user sees in the stepper)
  return getPipelineStages(type).length;
}

/**
 * Get a specific stage configuration
 */
export function getStageConfig(type: ProjectType, stageId: number): StageDefinition | undefined {
  return PROJECT_TYPE_CONFIGS[type]?.stages.find(s => s.id === stageId);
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

/**
 * Get all available (non-deprecated) project types for the creation UI
 */
export function getAvailableProjectTypes(): ProjectType[] {
  return (Object.keys(PROJECT_TYPE_CONFIGS) as ProjectType[]).filter(
    type => !PROJECT_TYPE_CONFIGS[type].deprecated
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
