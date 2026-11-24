// Firestore service exports

// Types
export * from './types';

// Mithril User Management
export {
  getUserByEmail,
  getUserById,
  createUser,
  listUsers,
  updateUser as updateMithrilUser,
  deleteUser as deleteMithrilUser,
  toPublicUser,
  toAdminUser,
} from './mithrilUsers';

// Project CRUD
export * from './projects';

// Project Metadata (excluding updateCurrentStage which is in projects)
export {
  getMetadata,
  updateMetadata,
} from './metadata';

// Stage 1: Chapter
export * from './chapter';
export * from './storySource';

// Stage 1: ID Converter (replaces Chapter/Upload)
export * from './idConverter';

// Pipeline-wide settings set at Stage 1, read by later stages
export * from './pipelineSettings';
export * from './storyDraft';

// Stage 2: Story Splitter
export * from './storySplitter';
export * from './downstream';

// Stage 5: Story Adaptation — director correction pairs (#736)
export * from './adaptationPairs';
// Prompt provenance ledger (#712)
export * from './promptProvenance';

// Stage 3: Character Sheet
export * from './characterSheet';

// Series-scoped Character Master
export * from './characterMasters';
export * from './characterPromptAssembly';

// Stage 4: Storyboard
export * from './storyboard';

// Stage 5: Prop Designer
export * from './propDesigner';

// Stage 6: Background Sheet
export * from './bgSheet';

// Series-scoped location number registry (#769/#770)
export * from './locationRegistry';

// Stage 7: ImageGen
export * from './imageGen';

// Stage 7: Video
export * from './video';

// Cross-Episode Continuity (#556)
export * from './episodeContinuity';

// Job Queue (orchestrator real-time updates)
export * from './jobQueue';

// Image-to-Video: Stage 1 - Image Splitter
export * from './imageSplitter';

// Image-to-Video: Stage 2 - Script Writer
export * from './imageToScript';

// Image-to-Video: Stage 4 - Storyboard Editor
export * from './i2vStoryboard';

// Image-to-Video: Stage 5 - Video Generator
export * from './i2vVideo';

// Image-to-Video: Stage 5 - CSV Video Generator (manga/webtoon non-NSFW)
export * from './csvVideo';

// Image-to-Video: Stage 5 - NSFW Video Generator (manga/webtoon NSFW)
export * from './nsfwVideo';

// Webnovel Trailer
export * from './webnovelTrailer';

// Production Templates (PD-facing per-genre editor)
export * from './productionTemplates';
