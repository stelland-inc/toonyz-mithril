import {
  doc,
  collection,
  query,
  where,
  onSnapshot,
  getDoc,
  getDocs,
  Unsubscribe,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { AdaptationActionLint, AdaptationCoverage, AdaptationHookCheck, AdaptationOrderLint, AdaptationPlaceContext, AdaptedClip, AdaptedScene, ClipGenerationParams, DirectionAnalysis, FrameReferenceSnapshot, RagReference, EvalScoreDoc } from './types';

/**
 * Job type (video, image, background, prop_design_sheet, panel, id_converter, story_splitter, or panel_splitter)
 */
export type JobType = 'video' | 'image' | 'background' | 'prop_design_sheet' | 'panel' | 'panel_colorizer' | 'id_converter_glossary' | 'id_converter_batch' | 'story_splitter' | 'character_labeling' | 'panel_splitter' | 'storyboard' | 'i2v_storyboard' | 'storyboard_editor' | 'style_converter' | 'video_inpaint' | 'krea_style_converter' | 'modelslab_style_converter' | 'story_adaptation' | 'direction_analysis' | 'webtoon_bubble_detect' | 'webtoon_panel' | 'video_splitter' | 'video_restyle' | 'video_assemble' | 'audio_export' | 'audio_embed' | 'rc3_script' | 'rc3_direction' | 'rc3_storyboard' | 'rc3_frame' | 'rc3_video_request' | 'rc3_clip';

/**
 * Job status from the orchestrator
 */
export type JobStatus =
  | 'pending'
  | 'submitted'
  | 'polling'
  | 'preparing'   // Image: fetching references
  | 'generating'  // Image: calling AI provider
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'cancelled';

/**
 * Job document from job_queue collection
 */
export interface JobQueueDocument {
  id: string;
  type?: JobType;  // 'video' (default), 'image', 'background', or 'prop_design_sheet'
  project_id: string;
  scene_index: number;
  clip_index: number;
  provider_id: string;
  prompt: string;
  image_url?: string;  // Video: source image for video generation; Image/Bg/Prop: generated image result
  headless_image_url?: string;  // Prop character sheets: head-cropped variant from the opt-in second pass
  duration?: number;   // Video only
  aspect_ratio: string;
  status: JobStatus;
  provider_job_id?: string;
  progress: number;
  video_url?: string;  // Video result
  result_image_url?: string;  // Image result (named differently to avoid confusion with source image_url)
  s3_file_name?: string;
  // #799: true when the video was generated already speaking its dialogue via
  // Seedance reference_audio, so the audio-embed mux must be skipped for it.
  revoice_applied?: boolean;
  // #1009: lip-sync result of a dialogue clip. Absent for clips with no spoken line.
  lipsync_status?: 'applied' | 'fallback' | 'skipped' | null;
  lipsync_attempts?: { attempt: number; reason: string }[] | null;
  lipsync_reason?: string | null;
  // Render provenance (#867): the storyboard part this video came from. The
  // trailer stage addresses jobs as (0, rowIndex), and row indices restart in
  // every part, so this is the only field that tells two parts' jobs apart.
  origin_part_index?: number | null;
  error_code?: string;
  error_message?: string;
  error_retryable?: boolean;
  retry_count: number;
  max_retries: number;
  cancellation_requested: boolean;
  cost_usd: number;
  created_at: string;
  updated_at: string;
  submitted_at?: string;
  completed_at?: string;
  user_id: string;
  video_reference_image_urls?: string[];  // Video: extra reference images, in order (direction test shows them)
  batch_id?: string;
  worker_id?: string;
  // Image-specific fields
  frame_id?: string;
  frame_label?: string;
  style_prompt?: string;
  reference_urls?: string[];
  /** #967: one per reference_urls entry; missing on jobs from before reference labels/roles. */
  reference_labels?: string[];
  reference_roles?: string[];
  /** #967: written by the worker after the fetch stage; false where a download failed. */
  reference_loaded?: boolean[];
  /** #1200: written by the sheet and place workers: the model id that drew the picture. */
  image_model?: string;
  // Background-specific fields
  bg_id?: string;
  bg_angle?: string;
  bg_name?: string;
  /** #1161: "rc3" = a Step 3 place drawing; the worker leaves the place alone and the page applies the picture. */
  source?: 'rc3';
  task?: 'location_image';
  negatives?: string;
  connected_places?: string[];
  home?: { url: string; name?: string; relation?: 'home' | 'connected' } | null;
  // Prop design sheet-specific fields
  prop_id?: string;
  prop_name?: string;
  prop_category?: string;  // "character" or "object"
  // Style consistency fields (prop_design_sheet type only)
  run_id?: string;
  style_score?: number | null; // null: not measured (audit P2.3, VIS-07)
  style_pass?: boolean;
  style_drift?: string;
  style_reason?: string;
  style_attempt?: number;
  style_anchors_used?: string[];
  style_attempts?: Array<{
    attempt_number: number;
    prompt: string;
    output_url: string;
    style_score: number;
    style_pass: boolean;
    drift_description: string;
  }>;
  // Panel editor-specific fields
  panel_id?: string;
  session_id?: string;
  file_name?: string;
  target_aspect_ratio?: string;
  refinement_mode?: string;  // "default" | "zoom" | "expand"
  // Panel splitter-specific fields (ImageSplitter / MangaSplitter)
  page_id?: string;
  page_index?: number;
  reading_direction?: 'rtl' | 'ltr';
  detected_panels?: Array<{
    id: string;
    box_2d: number[];
    label: string;
    imageUrl?: string;
  }>;
  // Storyboard generation-specific fields
  source_text?: string;
  target_time?: string;
  part_index?: number;
  /** RC3 direction jobs (#981): the run whose approved script is being directed. */
  rc3_run_id?: string;
  /** RC3 storyboard and frame jobs (#982): the approved direction, storyboard and shot. */
  rc3_direction_id?: string;
  rc3_storyboard_id?: string;
  rc3_shot_id?: string;
  /** RC3 video request and clip jobs (#983): the plan doc id (= the video request job id). */
  rc3_plan_id?: string;
  storyboard_result?: {
    scenes: Array<{
      sceneTitle: string;
      clips: Array<{
        story: string;
        attentionDevice?: string;
        attentionAction?: string;
        attentionExpression?: string;
        attentionMood?: string;
        imagePromptA?: string;
        imagePromptB?: string;
        imagePromptC?: string;
        imagePromptD?: string;
        storyDetailKo?: string;
        storyGroupLabel?: string;
        storyGroupSize?: number;
        imagePrompt: string;
        imagePromptEnd?: string;
        videoPrompt: string;
        videoPromptA?: string;
        videoPromptB?: string;
        videoPromptC?: string;
        videoPromptD?: string;
        videoApi?: string;
        soraVideoPrompt: string;
        veoVideoPrompt?: string;
        backgroundPrompt: string;
        backgroundId: string;
        backgroundIdA?: string;
        backgroundIdB?: string;
        backgroundIdC?: string;
        backgroundIdD?: string;
        dialogue: string;
        dialogueEn: string;
        narration?: string;
        narrationEn?: string;
        sfx: string;
        sfxEn: string;
        bgm: string;
        bgmEn: string;
        length: string;
        accumulatedTime: string;
        trailerScriptKo?: string;
        trailerScriptEn?: string;
        referenceImageIndex?: number;
        refFileName?: string;
        pixAiPrompt?: string;
        facePresent?: boolean;
      }>;
    }>;
    voicePrompts: Array<{
      promptKo: string;
      promptEn: string;
    }>;
    characterIdSummary?: Array<{
      characterId: string;
      description: string;
    }>;
    genre?: string;
    adaptation_log?: Array<{
      id: string;
      original: string;
      action: string;
      reason: string;
      output_cuts: string[];
    }>;
    // Which LLM produced this storyboard (#865). Stamped by the handler on the result,
    // then persisted per part by `useStoryboardSubscription`.
    llmProvider?: 'gemini' | 'openai' | 'anthropic';
    llmModel?: string;
  };
  // I2V Storyboard-specific fields
  panel_urls?: string[];
  panel_labels?: string[];
  target_duration?: string;
  // Storyboard Editor-specific fields
  frame_type?: 'start' | 'end';
  operation?: 'generate' | 'remix';
  original_image_url?: string;
  original_context?: string;
  remix_prompt?: string;
  asset_image_urls?: string[];
  // Video Inpaint-specific fields
  video_gcs_uri?: string;
  mask_gcs_uri?: string;
  negative_prompt?: string;
  // Video Splitter-specific fields
  source_video_url?: string;      // S3 URL of source clip
  audio_mode?: string;            // "original" | "seedance"
  // style_prompt (scene-level restyle guidance, set from Stage 1) is declared above
  audio_url?: string;             // S3 URL of extracted audio (set after splitter completes)
  shot_manifest?: Array<{         // Shot segments (set after splitter completes)
    shot_index: number;
    segment_index: number;
    start_sec: number;
    end_sec: number;
    duration: number;
    s3_clip_url: string;
  }>;
  // Video Restyle-specific fields
  reference_video_url?: string;
  reference_audio_url?: string;
  parent_assemble_id?: string;
  // Video Assemble-specific fields
  assembled_video_url?: string;
  restyle_job_ids?: string[];
  // Audio Export-specific fields
  audio_export_url?: string;      // Final zip of dialogue-muxed clips (set on completion)
  // Audio Embed-specific fields (single-clip auto-embed, #801)
  audio_embed_scene_index?: number;
  audio_embed_clip_index?: number;
  audio_embed_variant?: 'A' | 'B' | 'C' | 'D';
  audio_embed_video_s3_file_name?: string | null;  // the silent video the job muxes onto
  audio_embed_muxed_s3_file_name?: string;
  audio_embed_result_audio_s3_key?: string;
  audio_embed_dialogue_hash?: string;
  audio_embed_cache_hit?: boolean;
  // Story Adaptation-specific fields
  story_adaptation_result?: {
    adaptedScenes: Array<{
      sceneTitle: string;
      narrativeBeat: string;
      hookType: string;
      clips: AdaptedClip[];
      charactersFeatured: string[];
    }>;
    genre: string;
    adaptationNotes: string;
    estimatedTotalDuration: string;
    characterSummary: string[];
    totalClipCount?: number;
    ragReferences?: RagReference[];
    ragSkipped?: boolean;
    directionValidation?: Array<{ ruleId: string; severity: 'HARD' | 'WARNING' | 'INFO'; message: string; sceneIndex: number }>;
    llmProvider?: 'gemini' | 'openai' | 'anthropic';
    llmModel?: string;
  };
  // When false, this is a throwaway comparison run (without-RAG-context A/B side);
  // the canonical orchestrator must ignore it so it never persists as the result.
  persist_result?: boolean;
  // "Generate all parts": parts still queued after this job, and the job it follows.
  story_adaptation_chain?: Array<{ part_index: number; text_s3_key: string }>;
  chained_from_job_id?: string | null;
  // Direction Analysis-specific fields
  direction_analysis_clips_count?: number;
  direction_analysis_completed_count?: number;
  // Character Labeling-specific fields
  series_id?: string;
  episode_label?: string;
  extracted_characters?: CharacterLabelingExtractedCharacter[];
  proposed_upserts?: CharacterLabelingProposal[];
  // Validation error fields (written by backend worker on AI output validation failure)
  validation_stage?: string;
}

/**
 * Callback for job status updates
 */
export type JobStatusCallback = (job: JobQueueDocument) => void;

/**
 * Callback for multiple jobs updates
 */
export type JobsStatusCallback = (jobs: JobQueueDocument[]) => void;

/**
 * Subscribe to a single job's status updates
 *
 * @param jobId - The job ID to subscribe to
 * @param callback - Called whenever the job document changes
 * @returns Unsubscribe function
 */
export function subscribeToJob(
  jobId: string,
  callback: JobStatusCallback
): Unsubscribe {
  const jobRef = doc(db, 'job_queue', jobId);

  return onSnapshot(jobRef, (snapshot) => {
    if (snapshot.exists()) {
      const data = snapshot.data() as JobQueueDocument;
      callback(data);
    }
  });
}

/**
 * Subscribe to all jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,  // Ensure document ID is included
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Subscribe to active jobs for a project (non-terminal statuses)
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any active job changes
 * @returns Unsubscribe function
 */
export function subscribeToActiveProjectJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  // Note: Firestore doesn't support NOT IN queries well, so we'll filter client-side
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];
    const jobs = snapshot.docs
      .map((docSnapshot) => ({
        ...docSnapshot.data(),
        id: docSnapshot.id,  // Ensure document ID is included
      } as JobQueueDocument))
      .filter((job) => !terminalStatuses.includes(job.status));
    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active job documents
 */
export async function getActiveProjectJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId)
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Get all jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of all job documents
 */
export async function getProjectJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId)
  );

  const snapshot = await getDocs(jobsQuery);

  return snapshot.docs.map((docSnapshot) => ({
    ...docSnapshot.data(),
    id: docSnapshot.id,
  } as JobQueueDocument));
}

/**
 * Map JobQueueDocument to a format compatible with VideoClip
 */
export function mapJobToClipUpdate(job: JobQueueDocument) {
  return {
    sceneIndex: job.scene_index,
    clipIndex: job.clip_index,
    jobId: job.id,
    status: mapJobStatusToClipStatus(job.status, job.retry_count),
    videoUrl: job.video_url || null,
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    providerId: job.provider_id,
    progress: job.progress,
    // #799: set by the worker when the clip was generated already speaking its
    // dialogue, which means the audio-embed mux must be skipped for it.
    revoiceApplied: job.revoice_applied ?? false,
    lipsyncStatus: job.lipsync_status ?? undefined,
    lipsyncAttempts: job.lipsync_attempts ?? undefined,
    lipsyncReason: job.lipsync_reason ?? undefined,
    originPartIndex: job.origin_part_index ?? undefined,
  };
}

/**
 * Map job status to clip status (for video)
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToClipStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): 'pending' | 'generating' | 'completed' | 'failed' | 'retrying' {
  switch (jobStatus) {
    case 'pending':
      // Distinguish between retrying and unstarted
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'submitted':
    case 'polling':
    case 'uploading':
      return 'generating';
    case 'completed':
      return 'completed';
    case 'failed':
    case 'cancelled':
      return 'failed';
    default:
      return 'pending';
  }
}


// ============================================================================
// Image Job Functions
// ============================================================================

/**
 * Frame status for ImageGenerator
 */
export type FrameStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'retrying';

/**
 * Frame update object for ImageGenerator
 */
export interface FrameUpdate {
  frameId: string;
  sceneIndex: number;
  clipIndex: number;
  frameLabel: string;
  jobId: string;
  status: FrameStatus;
  imageUrl: string | null;
  s3FileName: string | null;
  error?: string;
  errorCode?: string;
  validationStage?: string;
  progress: number;
  /** #967: what the backend received for this job; undefined on a job doc that has no reference list at all. */
  references?: FrameReferenceSnapshot[];
}

/**
 * Callback for frame updates
 */
export type FrameUpdateCallback = (update: FrameUpdate) => void;

/**
 * Callback for multiple frame updates
 */
export type FrameUpdatesCallback = (updates: FrameUpdate[]) => void;

/**
 * Subscribe to image jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any image job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectImageJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'image')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) image jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active image job documents
 */
export async function getActiveProjectImageJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'image')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * The references of an image job as the card shows them. The three lists are parallel to
 * `reference_urls`; labels and roles are empty on jobs from before #967, and `reference_loaded` is
 * written by the backend after its fetch stage, so each is read by index and left out when absent.
 */
export function snapshotJobReferences(
  job: Pick<JobQueueDocument, 'reference_urls' | 'reference_labels' | 'reference_roles' | 'reference_loaded'>
): FrameReferenceSnapshot[] | undefined {
  if (!job.reference_urls) return undefined;
  return job.reference_urls.map((url, i) => {
    const role = job.reference_roles?.[i];
    const loaded = job.reference_loaded?.[i];
    return {
      url,
      label: job.reference_labels?.[i] ?? '',
      ...(role ? { role } : {}),
      ...(loaded !== undefined ? { loaded } : {}),
    };
  });
}

/**
 * Map JobQueueDocument to a format compatible with ImageGenerator frames
 * Note: For image jobs, the backend uses `image_url` for the generated result
 * (not `result_image_url` which was a frontend-only distinction)
 */
export function mapImageJobToFrameUpdate(job: JobQueueDocument): FrameUpdate {
  return {
    frameId: job.frame_id || job.id,
    sceneIndex: job.scene_index,
    clipIndex: job.clip_index,
    frameLabel: job.frame_label || '',
    jobId: job.id,
    status: mapJobStatusToFrameStatus(job.status, job.retry_count),
    imageUrl: job.image_url || null,  // Backend uses image_url for generated image result
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    errorCode: job.error_code,
    validationStage: job.validation_stage,
    progress: job.progress,
    references: snapshotJobReferences(job),
  };
}

/**
 * Map job status to frame status (for images)
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToFrameStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): FrameStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
    case 'cancelled':
      return 'failed';
    default:
      return 'pending';
  }
}


// ============================================================================
// Background Job Functions
// ============================================================================

/**
 * Background angle status
 */
export type AngleStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'retrying';

/**
 * Angle update object for BgSheetGenerator
 */
export interface AngleUpdate {
  bgId: string;
  angle: string;
  bgName: string;
  jobId: string;
  status: AngleStatus;
  imageUrl: string | null;
  s3FileName: string | null;
  error?: string;
  progress: number;
  /**
   * The prompt the job was submitted with — the one that actually produced the image.
   * Carried here so the consumer persists it straight from the job document instead of
   * re-deriving it from React state, which is not guaranteed to hold it yet (or at all,
   * on an initial-snapshot replay after a reload).
   */
  prompt: string;
}

/**
 * Callback for angle updates
 */
export type AngleUpdateCallback = (update: AngleUpdate) => void;

/**
 * Callback for multiple angle updates
 */
export type AngleUpdatesCallback = (updates: AngleUpdate[]) => void;

/**
 * Subscribe to background jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any background job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectBgJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'background')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) background jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active background job documents
 */
export async function getActiveProjectBgJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'background')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to a format compatible with BgSheetGenerator angles
 * Note: For background jobs, the backend uses `image_url` for the generated result
 */
export function mapBgJobToAngleUpdate(job: JobQueueDocument): AngleUpdate {
  return {
    bgId: job.bg_id || '',
    angle: job.bg_angle || '',
    bgName: job.bg_name || '',
    jobId: job.id,
    status: mapJobStatusToAngleStatus(job.status, job.retry_count),
    imageUrl: job.image_url || null,  // Backend uses image_url for generated image result
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    progress: job.progress,
    prompt: job.prompt || '',
  };
}

/**
 * Map job status to angle status (for backgrounds)
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToAngleStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): AngleStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
    case 'cancelled':
      return 'failed';
    default:
      return 'pending';
  }
}


// ============================================================================
// Prop Design Sheet Job Functions
// ============================================================================

/**
 * Prop design sheet status
 */
export type PropStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Prop update object for PropDesigner
 */
export interface StyleAttemptRecord {
  attempt_number: number;
  prompt: string;
  output_url: string;
  style_score: number;
  style_pass: boolean;
  drift_description: string;
}

export interface PropUpdate {
  propId: string;
  propName: string;
  category: string;
  jobId: string;
  status: PropStatus;
  imageUrl: string | null;
  headlessImageUrl?: string | null;
  s3FileName: string | null;
  error?: string;
  progress: number;
  // Style consistency fields
  runId?: string;
  styleScore?: number | null;
  stylePass?: boolean;
  styleDrift?: string;
  styleReason?: string;
  styleAttempt?: number;
  styleAnchorsUsed?: string[];
  styleAttempts?: StyleAttemptRecord[];
}

/**
 * Callback for prop updates
 */
export type PropUpdateCallback = (update: PropUpdate) => void;

/**
 * Callback for multiple prop updates
 */
export type PropUpdatesCallback = (updates: PropUpdate[]) => void;

/**
 * Subscribe to prop design sheet jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any prop design sheet job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectPropDesignJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'prop_design_sheet')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) prop design sheet jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active prop design sheet job documents
 */
export async function getActiveProjectPropDesignJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'prop_design_sheet')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to a format compatible with PropDesigner props
 * Note: For prop design sheet jobs, the backend uses `image_url` for the generated result
 */
export function mapPropJobToPropUpdate(job: JobQueueDocument): PropUpdate {
  return {
    propId: job.prop_id || '',
    propName: job.prop_name || '',
    category: job.prop_category || '',
    jobId: job.id,
    status: mapJobStatusToPropStatus(job.status, job.retry_count),
    imageUrl: job.image_url || null,  // Backend uses image_url for generated image result
    headlessImageUrl: job.headless_image_url || null,
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    progress: job.progress,
    runId: job.run_id,
    styleScore: job.style_score,
    stylePass: job.style_pass,
    styleDrift: job.style_drift,
    styleReason: job.style_reason,
    styleAttempt: job.style_attempt,
    styleAnchorsUsed: job.style_anchors_used,
    styleAttempts: job.style_attempts,
  };
}

/**
 * Map job status to prop status (for prop design sheets)
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToPropStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): PropStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Panel Editor Job Functions
// ============================================================================

/**
 * Panel job status
 */
export type PanelJobStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Panel update object for PanelEditor
 */
export interface PanelUpdate {
  panelId: string;
  sessionId: string;
  fileName: string;
  jobId: string;
  status: PanelJobStatus;
  imageUrl: string | null;
  s3FileName: string | null;
  error?: string;
  progress: number;
  refinementMode?: string;
}

/**
 * Callback for panel updates
 */
export type PanelUpdateCallback = (update: PanelUpdate) => void;

/**
 * Callback for multiple panel updates
 */
export type PanelUpdatesCallback = (updates: PanelUpdate[]) => void;

/**
 * Subscribe to panel jobs for a session
 *
 * @param sessionId - The session ID (unique identifier for the panel editor session)
 * @param callback - Called whenever any panel job in the session changes
 * @returns Unsubscribe function
 */
export function subscribeToSessionPanelJobs(
  sessionId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'panel')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) panel jobs for a session (one-time fetch)
 *
 * @param sessionId - The session ID
 * @returns Array of active panel job documents
 */
export async function getActiveSessionPanelJobs(
  sessionId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'panel')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to a format compatible with PanelEditor panels
 * Note: For panel jobs, the backend uses `image_url` for the generated result
 */
export function mapPanelJobToPanelUpdate(job: JobQueueDocument): PanelUpdate {
  return {
    panelId: job.panel_id || '',
    sessionId: job.session_id || '',
    fileName: job.file_name || '',
    jobId: job.id,
    status: mapJobStatusToPanelStatus(job.status, job.retry_count),
    imageUrl: job.image_url || null,
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    progress: job.progress,
    refinementMode: job.refinement_mode,
  };
}

/**
 * Map job status to panel status
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToPanelStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): PanelJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Panel Colorizer Job Functions
// ============================================================================

/**
 * Panel colorizer job status
 */
export type PanelColorizerJobStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Panel colorizer update object
 */
export interface PanelColorizerUpdate {
  panelId: string;
  sessionId: string;
  fileName: string;
  jobId: string;
  status: PanelColorizerJobStatus;
  imageUrl: string | null;
  s3FileName: string | null;
  error?: string;
  progress: number;
}

/**
 * Subscribe to panel colorizer jobs for a session
 *
 * @param sessionId - The session ID
 * @param callback - Called whenever any panel colorizer job in the session changes
 * @returns Unsubscribe function
 */
export function subscribeToSessionPanelColorizerJobs(
  sessionId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'panel_colorizer')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) panel colorizer jobs for a session (one-time fetch)
 */
export async function getActiveSessionPanelColorizerJobs(
  sessionId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'panel_colorizer')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to PanelColorizerUpdate
 */
export function mapPanelColorizerJobToUpdate(job: JobQueueDocument): PanelColorizerUpdate {
  return {
    panelId: job.panel_id || '',
    sessionId: job.session_id || '',
    fileName: job.file_name || '',
    jobId: job.id,
    status: mapJobStatusToPanelColorizerStatus(job.status, job.retry_count),
    imageUrl: job.image_url || null,
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    progress: job.progress,
  };
}

/**
 * Map job status to panel colorizer status
 */
function mapJobStatusToPanelColorizerStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): PanelColorizerJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// ID Converter Job Functions
// ============================================================================

/**
 * ID Converter job type
 */
export type IdConverterJobType = 'id_converter_glossary' | 'id_converter_batch';

/**
 * ID Converter job status
 */
export type IdConverterJobStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * ID Converter job update object
 */
export interface IdConverterJobUpdate {
  jobId: string;
  jobType: IdConverterJobType;
  status: IdConverterJobStatus;
  progress: number;
  // Glossary results
  entitiesCount?: number;
  // Batch results
  totalChunks?: number;
  completedChunks?: number;
  // #898: parallel tagging finishes out of order — when present, these are the done
  // chunks; completedChunks is only the count.
  completedChunkIndexes?: number[];
  currentChunkIndex?: number;
  chunksData?: Array<{ originalIndex: number; originalText: string; translatedText?: string }>;
  // Error info
  error?: string;
  errorCode?: string;
  validationStage?: string;
}

/**
 * Callback for ID converter job updates
 */
export type IdConverterJobUpdateCallback = (update: IdConverterJobUpdate) => void;

/**
 * Callback for multiple ID converter job updates
 */
export type IdConverterJobUpdatesCallback = (updates: IdConverterJobUpdate[]) => void;

/**
 * Subscribe to ID converter jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any ID converter job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectIdConverterJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', 'in', ['id_converter_glossary', 'id_converter_batch'])
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) ID converter jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active ID converter job documents
 */
export async function getActiveProjectIdConverterJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', 'in', ['id_converter_glossary', 'id_converter_batch'])
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to IdConverterJobUpdate
 */
export function mapIdConverterJobToUpdate(job: JobQueueDocument): IdConverterJobUpdate {
  const jobType = job.type as IdConverterJobType;

  // Extract chunks_data from job document (backend uses camelCase)
  const chunksData = (job as unknown as { chunks_data?: Array<{ originalIndex: number; originalText: string; translatedText?: string }> }).chunks_data;

  return {
    jobId: job.id,
    jobType,
    status: mapJobStatusToIdConverterStatus(job.status, job.retry_count),
    progress: job.progress,
    // Glossary results (from glossary_result field)
    entitiesCount: (job as unknown as { glossary_result?: unknown[] }).glossary_result?.length,
    // Batch results
    totalChunks: (job as unknown as { total_chunks?: number }).total_chunks,
    completedChunks: (job as unknown as { completed_chunks?: number }).completed_chunks,
    completedChunkIndexes: (job as unknown as { completed_chunk_indexes?: number[] }).completed_chunk_indexes,
    currentChunkIndex: (job as unknown as { current_chunk_index?: number }).current_chunk_index,
    chunksData: chunksData?.map(chunk => ({
      originalIndex: chunk.originalIndex,
      originalText: chunk.originalText,
      translatedText: chunk.translatedText,
    })),
    error: job.error_message,
    errorCode: job.error_code,
    validationStage: job.validation_stage,
  };
}

/**
 * Map job status to ID converter status
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToIdConverterStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): IdConverterJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'generating':
      return 'generating';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Story Splitter Job Functions
// ============================================================================

/**
 * Story splitter job status
 */
export type StorySplitterJobStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Cliffhanger in a story part
 */
export interface StorySplitterCliffhanger {
  sentence: string;
  reason: string;
}

/**
 * Story part with cliffhangers
 */
export interface StorySplitterPart {
  text: string;
  cliffhangers: StorySplitterCliffhanger[];
  // Gate 2 episode auto-count (#679); undefined on the fixed-num_parts path.
  episodeNumber?: number;
  cliffhangerSentence?: string;
  charCount?: number;
}

/**
 * Story splitter job update object
 */
export interface StorySplitterJobUpdate {
  jobId: string;
  status: StorySplitterJobStatus;
  progress: number;
  // Results
  parts?: StorySplitterPart[];
  partsCount?: number;
  // Error info
  error?: string;
  errorCode?: string;
  validationStage?: string;
}

/**
 * Callback for story splitter job updates
 */
export type StorySplitterJobUpdateCallback = (update: StorySplitterJobUpdate) => void;

/**
 * Subscribe to story splitter jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any story splitter job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectStorySplitterJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'story_splitter')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) story splitter jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active story splitter job documents
 */
export async function getActiveProjectStorySplitterJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'story_splitter')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to StorySplitterJobUpdate
 */
export function mapStorySplitterJobToUpdate(job: JobQueueDocument): StorySplitterJobUpdate {
  return {
    jobId: job.id,
    status: mapJobStatusToStorySplitterStatus(job.status, job.retry_count),
    progress: job.progress,
    error: job.error_message,
    errorCode: job.error_code,
    validationStage: job.validation_stage,
  };
}

/**
 * Map job status to story splitter status
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToStorySplitterStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): StorySplitterJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'generating':
      return 'generating';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Panel Splitter Job Functions (ImageSplitter / MangaSplitter)
// ============================================================================

/**
 * Panel splitter job status
 */
export type PanelSplitterJobStatus =
  | 'pending'
  | 'preparing'    // Compressing/optimizing image
  | 'generating'   // Calling Gemini for panel detection
  | 'cropping'     // Cropping panels from source image
  | 'uploading'    // Uploading to S3
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Detected panel in a manga/comic page
 */
export interface DetectedPanel {
  id: string;
  box_2d: number[];  // [ymin, xmin, ymax, xmax] in 0-1000 scale
  label: string;
  imageUrl?: string;  // S3 URL after cropping
}

/**
 * Panel splitter job update object
 */
export interface PanelSplitterJobUpdate {
  jobId: string;
  pageId: string;
  pageIndex: number;
  fileName: string;
  status: PanelSplitterJobStatus;
  progress: number;
  // Results
  panels?: DetectedPanel[];
  panelCount?: number;
  pageImageUrl?: string;  // S3 URL for uploaded page
  // Error info
  error?: string;
}

/**
 * Callback for panel splitter job updates
 */
export type PanelSplitterJobUpdateCallback = (update: PanelSplitterJobUpdate) => void;

/**
 * Callback for multiple panel splitter job updates
 */
export type PanelSplitterJobUpdatesCallback = (updates: PanelSplitterJobUpdate[]) => void;

/**
 * Subscribe to panel splitter jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any panel splitter job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectPanelSplitterJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'panel_splitter')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) panel splitter jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active panel splitter job documents
 */
export async function getActiveProjectPanelSplitterJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'panel_splitter')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Get all panel splitter jobs for a project (including completed)
 *
 * @param projectId - The project ID
 * @returns Array of all panel splitter job documents
 */
export async function getAllProjectPanelSplitterJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'panel_splitter')
  );

  const snapshot = await getDocs(jobsQuery);

  return snapshot.docs.map((docSnapshot) => ({
    ...docSnapshot.data(),
    id: docSnapshot.id,
  } as JobQueueDocument));
}

/**
 * Map JobQueueDocument to PanelSplitterJobUpdate
 */
export function mapPanelSplitterJobToUpdate(job: JobQueueDocument): PanelSplitterJobUpdate {
  return {
    jobId: job.id,
    pageId: job.page_id || '',
    pageIndex: job.page_index || 0,
    fileName: job.file_name || '',
    status: mapJobStatusToPanelSplitterStatus(job.status, job.retry_count),
    progress: job.progress,
    panels: job.detected_panels,
    panelCount: job.detected_panels?.length,
    pageImageUrl: job.image_url,
    error: job.error_message,
  };
}

/**
 * Map job status to panel splitter status
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToPanelSplitterStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): PanelSplitterJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Storyboard Generation Job Functions
// ============================================================================

/**
 * Storyboard generation job status
 */
export type StoryboardJobStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Scene in storyboard result
 */
export interface StoryboardScene {
  sceneTitle: string;
  /** Stage-05 provenance (#807), attached by the storyboard handler. */
  sceneUid?: string;
  /** Continuous action-line prose emitted by the Pass A action-script pass (#647, I2V only). */
  actionScript?: string;
  clips: Array<{
    clipUid?: string;
    sceneUid?: string;
    /** Generation provenance (#809), stamped on the result by the storyboard handler. */
    provider?: string;
    providerModelVersion?: string;
    generationParams?: ClipGenerationParams;
    story: string;
    attentionDevice?: string;
    attentionAction?: string;
    attentionExpression?: string;
    attentionMood?: string;
    imagePromptA?: string;
    imagePromptB?: string;
    imagePromptC?: string;
    imagePromptD?: string;
    storyDetailKo?: string;
    storyGroupLabel?: string;
    storyGroupSize?: number;
    /** Per-clip causal narrative emitted by the Pass A action-script pass (#647, I2V only). */
    clipNarrative?: string;
    imagePrompt: string;
    imagePromptEnd?: string;
    videoPrompt: string;
    videoApi?: string;
    soraVideoPrompt: string;
    veoVideoPrompt?: string;
    videoPromptA?: string;
    videoPromptB?: string;
    videoPromptC?: string;
    videoPromptD?: string;
    backgroundPrompt: string;
    backgroundId: string;
    backgroundIdA?: string;
    backgroundIdB?: string;
    backgroundIdC?: string;
    backgroundIdD?: string;
    dialogue: string;
    dialogueEn: string;
    narration?: string;
    narrationEn?: string;
    sfx: string;
    sfxEn: string;
    bgm: string;
    bgmEn: string;
    length: string;
    accumulatedTime: string;
    referenceImageIndex?: number;
    refFileName?: string;
    pixAiPrompt?: string;
    facePresent?: boolean;
    trailerScriptKo?: string;
    trailerScriptEn?: string;
    directionAnalysis?: DirectionAnalysis;
    // Direction grammar Layer 1 (#813 3/3).
    patternBeat?: string;
    patternBeatIndex?: number;
    directionRuleIds?: string[];
  }>;
}

/**
 * Voice prompt in storyboard result
 */
export interface StoryboardVoicePrompt {
  promptKo: string;
  promptEn: string;
}

/**
 * Storyboard generation job update object
 */
export interface StoryboardJobUpdate {
  jobId: string;
  status: StoryboardJobStatus;
  progress: number;
  partIndex?: number;
  // Results
  scenes?: StoryboardScene[];
  voicePrompts?: StoryboardVoicePrompt[];
  characterIdSummary?: Array<{ characterId: string; description: string }>;
  genre?: string;
  adaptation_log?: Array<{ id: string; original: string; action: string; reason: string; output_cuts: string[] }>;
  sceneCount?: number;
  clipCount?: number;
  /** Which LLM produced this storyboard (#865). */
  llmProvider?: 'gemini' | 'openai' | 'anthropic';
  llmModel?: string;
  // Error info
  error?: string;
  errorCode?: string;
  validationStage?: string;
}

/**
 * Callback for storyboard job updates
 */
export type StoryboardJobUpdateCallback = (update: StoryboardJobUpdate) => void;

/**
 * Subscribe to storyboard generation jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any storyboard job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectStoryboardJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {

  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'storyboard')
  );

  return onSnapshot(jobsQuery, (snapshot) => {

    const jobs = snapshot.docs.map((docSnapshot) => {
      const data = docSnapshot.data();
      return {
        ...data,
        id: docSnapshot.id,
      } as JobQueueDocument;
    });

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) storyboard jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of active storyboard job documents
 */
export async function getActiveProjectStoryboardJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'storyboard')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Get all storyboard jobs for a project (one-time fetch)
 *
 * @param projectId - The project ID
 * @returns Array of all storyboard job documents
 */
export async function getAllProjectStoryboardJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'storyboard')
  );

  const snapshot = await getDocs(jobsQuery);

  return snapshot.docs.map((docSnapshot) => ({
    ...docSnapshot.data(),
    id: docSnapshot.id,
  } as JobQueueDocument));
}

/**
 * Map JobQueueDocument to StoryboardJobUpdate
 */
export function mapStoryboardJobToUpdate(job: JobQueueDocument): StoryboardJobUpdate {
  const result = job.storyboard_result;
  const clipCount = result?.scenes?.reduce((acc, s) => acc + s.clips.length, 0) || 0;

  const update = {
    jobId: job.id,
    status: mapJobStatusToStoryboardStatus(job.status, job.retry_count),
    progress: job.progress,
    partIndex: job.part_index,
    scenes: result?.scenes,
    voicePrompts: result?.voicePrompts,
    characterIdSummary: result?.characterIdSummary,
    genre: result?.genre,
    adaptation_log: result?.adaptation_log,
    sceneCount: result?.scenes?.length,
    clipCount,
    llmProvider: result?.llmProvider,
    llmModel: result?.llmModel,
    error: job.error_message,
    errorCode: job.error_code,
    validationStage: job.validation_stage,
  };


  return update;
}

/**
 * Map job status to storyboard status
 * - "pending" with retry_count > 0 means it's retrying after a failure
 * - "pending" with retry_count = 0 means it's a new unstarted job
 */
function mapJobStatusToStoryboardStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): StoryboardJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'generating';
    case 'generating':
      return 'generating';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// I2V Storyboard Job Functions
// ============================================================================

/**
 * Subscribe to I2V storyboard generation jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any I2V storyboard job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectI2VStoryboardJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'i2v_storyboard')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) I2V storyboard jobs for a project (one-time fetch)
 */
export async function getActiveProjectI2VStoryboardJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'i2v_storyboard')
  );

  const snapshot = await getDocs(jobsQuery);
  const jobs = snapshot.docs.map((docSnapshot) => ({
    ...docSnapshot.data(),
    id: docSnapshot.id,
  } as JobQueueDocument));

  // Filter to active (non-terminal) jobs
  const activeStatuses: JobStatus[] = ['pending', 'submitted', 'polling', 'preparing', 'generating', 'uploading'];
  return jobs.filter((job) => activeStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to StoryboardJobUpdate for I2V storyboard jobs.
 * Reuses the same StoryboardJobUpdate type since the output shape is identical.
 */
export function mapI2VStoryboardJobToUpdate(job: JobQueueDocument): StoryboardJobUpdate {
  return mapStoryboardJobToUpdate(job);
}


// ============================================================================
// Storyboard Editor Job Functions
// ============================================================================

/**
 * Storyboard editor job status
 */
export type StoryboardEditorJobStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Storyboard editor job update object
 */
export interface StoryboardEditorJobUpdate {
  jobId: string;
  sceneIndex: number;
  clipIndex: number;
  frameType: 'start' | 'end';
  operation: 'generate' | 'remix';
  status: StoryboardEditorJobStatus;
  progress: number;
  imageUrl: string | null;
  s3FileName: string | null;
  error?: string;
}

/**
 * Callback for storyboard editor job updates
 */
export type StoryboardEditorJobUpdateCallback = (update: StoryboardEditorJobUpdate) => void;

/**
 * Subscribe to storyboard editor jobs for a project
 *
 * @param projectId - The project ID
 * @param callback - Called whenever any storyboard editor job in the project changes
 * @returns Unsubscribe function
 */
export function subscribeToProjectStoryboardEditorJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'storyboard_editor')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) storyboard editor jobs for a project (one-time fetch)
 */
export async function getActiveProjectStoryboardEditorJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'storyboard_editor')
  );

  const snapshot = await getDocs(jobsQuery);
  const activeStatuses: JobStatus[] = ['pending', 'preparing', 'generating', 'uploading'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => activeStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to StoryboardEditorJobUpdate
 */
export function mapStoryboardEditorJobToUpdate(job: JobQueueDocument): StoryboardEditorJobUpdate {
  return {
    jobId: job.id,
    sceneIndex: job.scene_index,
    clipIndex: job.clip_index,
    frameType: job.frame_type || 'start',
    operation: job.operation || 'generate',
    status: mapJobStatusToStoryboardEditorStatus(job.status, job.retry_count),
    progress: job.progress,
    imageUrl: job.image_url || null,
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
  };
}

/**
 * Map job status to storyboard editor status
 */
function mapJobStatusToStoryboardEditorStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): StoryboardEditorJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Style Converter Job Functions
// ============================================================================

/**
 * Style converter job status
 */
export type StyleConverterJobStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Style converter update object
 */
export interface StyleConverterUpdate {
  panelId: string;
  sessionId: string;
  fileName: string;
  jobId: string;
  status: StyleConverterJobStatus;
  imageUrl: string | null;
  s3FileName: string | null;
  error?: string;
  progress: number;
}

/**
 * Callback for style converter job updates
 */
export type StyleConverterUpdateCallback = (update: StyleConverterUpdate) => void;

/**
 * Subscribe to Krea style converter jobs for a session
 *
 * @param sessionId - The session ID
 * @param callback - Called whenever any Krea style converter job in the session changes
 * @returns Unsubscribe function
 */
export function subscribeToSessionKreaStyleConverterJobs(
  sessionId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'krea_style_converter')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Subscribe to ModelsLab style converter jobs for a session
 *
 * @param sessionId - The session ID
 * @param callback - Called whenever any ModelsLab style converter job in the session changes
 * @returns Unsubscribe function
 */
export function subscribeToSessionModelsLabStyleConverterJobs(
  sessionId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'modelslab_style_converter')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Subscribe to style converter jobs for a session
 *
 * @param sessionId - The session ID
 * @param callback - Called whenever any style converter job in the session changes
 * @returns Unsubscribe function
 */
export function subscribeToSessionStyleConverterJobs(
  sessionId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'style_converter')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/**
 * Get all active (non-terminal) style converter jobs for a session (one-time fetch)
 */
export async function getActiveSessionStyleConverterJobs(
  sessionId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('session_id', '==', sessionId),
    where('type', '==', 'style_converter')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map JobQueueDocument to StyleConverterUpdate
 */
export function mapStyleConverterJobToUpdate(job: JobQueueDocument): StyleConverterUpdate {
  return {
    panelId: job.panel_id || '',
    sessionId: job.session_id || '',
    fileName: job.file_name || '',
    jobId: job.id,
    status: mapJobStatusToStyleConverterStatus(job.status, job.retry_count),
    imageUrl: job.image_url || null,
    s3FileName: job.s3_file_name || null,
    error: job.error_message,
    progress: job.progress,
  };
}

// ============================================================================
// Video Inpaint Jobs
// ============================================================================

/**
 * Subscribe to all video inpaint jobs for a project (real-time)
 */
export function subscribeToProjectVideoInpaintJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'video_inpaint')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));
    callback(jobs);
  });
}

/**
 * Get active (non-terminal) video inpaint jobs for a project (one-time fetch)
 */
export async function getActiveProjectVideoInpaintJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'video_inpaint')
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

/**
 * Map job status to style converter status
 */
function mapJobStatusToStyleConverterStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): StyleConverterJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Story Adaptation Job Functions
// ============================================================================

export type StoryAdaptationJobStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

export interface StoryAdaptationJobUpdate {
  jobId: string;
  status: StoryAdaptationJobStatus;
  progress: number;
  partIndex?: number;
  /** "Generate all parts": how many parts are still queued after this one. */
  chainRemaining?: number;
  /** "Generate all parts": the job this one was chained from, if any. */
  chainedFromJobId?: string;
  result?: {
    adaptedScenes: Array<{
      sceneTitle: string;
      narrativeBeat: string;
      hookType: string;
      clips: AdaptedClip[];
      charactersFeatured: string[];
    }>;
    genre: string;
    adaptationNotes: string;
    estimatedTotalDuration: string;
    characterSummary: string[];
    totalClipCount?: number;
    ragReferences?: RagReference[];
    ragSkipped?: boolean;
    directionValidation?: Array<{ ruleId: string; severity: 'HARD' | 'WARNING' | 'INFO'; message: string; sceneIndex: number }>;
    /** #708: target_duration is advisory — split clips are pinned and excluded from
     * rebalancing, so the sequence can land over target with no lever left to pull. */
    targetDurationSeconds?: number | null;
    totalDurationSeconds?: number | null;
    budgetOvershoot?: number | null;
    /** Source-coverage report (#909). */
    coverage?: AdaptationCoverage | null;
    /** Action lint (#927). Warn-only. */
    actionLint?: AdaptationActionLint | null;
    /** Source-order lint (#944). Warn-only. */
    orderLint?: AdaptationOrderLint | null;
    /** Opening-hook check (#943/#948/#950). Warn-only. */
    hookCheck?: AdaptationHookCheck | null;
    /** The place this part starts in (#970). */
    placeContext?: AdaptationPlaceContext | null;
    /** Which LLM produced this adaptation (#865). */
    llmProvider?: 'gemini' | 'openai' | 'anthropic';
    llmModel?: string;
  };
  error?: string;
}

export function subscribeToProjectStoryAdaptationJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'story_adaptation')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

export function mapStoryAdaptationJobToUpdate(job: JobQueueDocument): StoryAdaptationJobUpdate {
  return {
    jobId: job.id,
    status: mapJobStatusToStoryAdaptationStatus(job.status, job.retry_count),
    progress: job.progress,
    partIndex: job.part_index,
    chainRemaining: job.story_adaptation_chain?.length ?? 0,
    chainedFromJobId: job.chained_from_job_id ?? undefined,
    result: job.story_adaptation_result,
    error: job.error_message,
  };
}

function mapJobStatusToStoryAdaptationStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): StoryAdaptationJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'generating':
      return 'generating';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}

// ============================================================================
// RC3 Script Job Functions (#980)
// ============================================================================

export type Rc3ScriptJobStatus = 'pending' | 'generating' | 'completed' | 'failed' | 'cancelled';

/**
 * Progress of an RC3 01 -> 02 job. The result is not here: it is the run doc
 * (`projects/{projectId}/rc3Runs/{jobId}`, see `rc3Runs.ts`). The job only says whether the
 * worker is still going, and carries a failure the worker could not write to the run.
 */
export interface Rc3ScriptJobUpdate {
  jobId: string;
  status: Rc3ScriptJobStatus;
  progress: number;
  partIndex?: number;
  error?: string;
}

export function subscribeToProjectRc3ScriptJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'rc3_script')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

export function mapRc3ScriptJobToUpdate(job: JobQueueDocument): Rc3ScriptJobUpdate {
  const status: Rc3ScriptJobStatus =
    job.status === 'generating' || job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled'
      ? job.status
      : 'pending';
  return {
    jobId: job.id,
    status,
    progress: job.progress,
    partIndex: job.part_index,
    error: job.error_message,
  };
}

/**
 * Progress of an RC3 03 job (#981). Like `Rc3ScriptJobUpdate`, the result is the direction
 * doc (`rc3Runs/{runId}/directions/{jobId}`), not the job.
 */
export interface Rc3DirectionJobUpdate {
  jobId: string;
  runId?: string;
  status: Rc3ScriptJobStatus;
  progress: number;
  error?: string;
}

export function subscribeToRc3DirectionJobs(
  projectId: string,
  runId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'rc3_direction'),
    where('rc3_run_id', '==', runId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

/** #1186: the jobs that find the cuts of one direction's uploaded video. The result is on the direction. */
export function subscribeToRc3FinishedVideoJobs(
  projectId: string,
  directionId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'rc3_finished_video'),
    where('rc3_direction_id', '==', directionId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    callback(snapshot.docs.map((d) => ({ ...d.data(), id: d.id }) as JobQueueDocument));
  });
}

export function mapRc3DirectionJobToUpdate(job: JobQueueDocument): Rc3DirectionJobUpdate {
  const status: Rc3ScriptJobStatus =
    job.status === 'generating' || job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled'
      ? job.status
      : 'pending';
  return {
    jobId: job.id,
    runId: job.rc3_run_id,
    status,
    progress: job.progress,
    error: job.error_message,
  };
}

/**
 * Progress of an RC3 05 job (#982). The result is the storyboard doc, read through
 * `subscribeToRc3Storyboards`; the job only reports progress.
 */
export interface Rc3StoryboardJobUpdate {
  jobId: string;
  runId?: string;
  directionId?: string;
  status: Rc3ScriptJobStatus;
  progress: number;
  error?: string;
}

/** Progress of one RC3 frame job (#982); the result is the frame doc. */
export interface Rc3FrameJobUpdate {
  jobId: string;
  storyboardId?: string;
  shotId?: string;
  status: Rc3ScriptJobStatus;
  progress: number;
  error?: string;
}

function toRc3JobStatus(status: JobQueueDocument['status']): Rc3ScriptJobStatus {
  return status === 'generating' || status === 'completed' || status === 'failed' || status === 'cancelled'
    ? status
    : 'pending';
}

export function subscribeToRc3StoryboardJobs(
  projectId: string,
  runId: string,
  directionId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'rc3_storyboard'),
    where('rc3_run_id', '==', runId),
    where('rc3_direction_id', '==', directionId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    callback(
      snapshot.docs.map((docSnapshot) => ({
        ...docSnapshot.data(),
        id: docSnapshot.id,
      } as JobQueueDocument))
    );
  });
}

export function mapRc3StoryboardJobToUpdate(job: JobQueueDocument): Rc3StoryboardJobUpdate {
  return {
    jobId: job.id,
    runId: job.rc3_run_id,
    directionId: job.rc3_direction_id,
    status: toRc3JobStatus(job.status),
    progress: job.progress,
    error: job.error_message,
  };
}

export function subscribeToRc3FrameJobs(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'rc3_frame'),
    where('rc3_run_id', '==', runId),
    where('rc3_direction_id', '==', directionId),
    where('rc3_storyboard_id', '==', storyboardId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    callback(
      snapshot.docs.map((docSnapshot) => ({
        ...docSnapshot.data(),
        id: docSnapshot.id,
      } as JobQueueDocument))
    );
  });
}

export function mapRc3FrameJobToUpdate(job: JobQueueDocument): Rc3FrameJobUpdate {
  return {
    jobId: job.id,
    storyboardId: job.rc3_storyboard_id,
    shotId: job.rc3_shot_id,
    status: toRc3JobStatus(job.status),
    progress: job.progress,
    error: job.error_message,
  };
}

/** Progress of one RC3 video request (06) job (#983); the result is the plan doc. */
export interface Rc3VideoRequestJobUpdate {
  jobId: string;
  storyboardId?: string;
  status: Rc3ScriptJobStatus;
  progress: number;
  error?: string;
}

/** Progress of one RC3 clip job (#983); the result is the clip doc. */
export interface Rc3ClipJobUpdate {
  jobId: string;
  planId?: string;
  shotId?: string;
  status: Rc3ScriptJobStatus;
  progress: number;
  error?: string;
}

export function subscribeToRc3VideoRequestJobs(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'rc3_video_request'),
    where('rc3_run_id', '==', runId),
    where('rc3_direction_id', '==', directionId),
    where('rc3_storyboard_id', '==', storyboardId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    callback(
      snapshot.docs.map((docSnapshot) => ({
        ...docSnapshot.data(),
        id: docSnapshot.id,
      } as JobQueueDocument))
    );
  });
}

export function mapRc3VideoRequestJobToUpdate(job: JobQueueDocument): Rc3VideoRequestJobUpdate {
  return {
    jobId: job.id,
    storyboardId: job.rc3_storyboard_id,
    status: toRc3JobStatus(job.status),
    progress: job.progress,
    error: job.error_message,
  };
}

export function subscribeToRc3ClipJobs(
  projectId: string,
  runId: string,
  directionId: string,
  storyboardId: string,
  planId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'rc3_clip'),
    where('rc3_run_id', '==', runId),
    where('rc3_direction_id', '==', directionId),
    where('rc3_storyboard_id', '==', storyboardId),
    where('rc3_plan_id', '==', planId)
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    callback(
      snapshot.docs.map((docSnapshot) => ({
        ...docSnapshot.data(),
        id: docSnapshot.id,
      } as JobQueueDocument))
    );
  });
}

export function mapRc3ClipJobToUpdate(job: JobQueueDocument): Rc3ClipJobUpdate {
  return {
    jobId: job.id,
    planId: job.rc3_plan_id,
    shotId: job.rc3_shot_id,
    status: toRc3JobStatus(job.status),
    progress: job.progress,
    error: job.error_message,
  };
}

// ============================================================================
// Direction Analysis Job Functions
// ============================================================================

export type DirectionAnalysisJobStatus =
  | 'pending'
  | 'generating'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

export interface DirectionAnalysisJobUpdate {
  jobId: string;
  status: DirectionAnalysisJobStatus;
  progress: number;
  clipsCount?: number;
  completedCount?: number;
  error?: string;
}

export function subscribeToProjectDirectionAnalysisJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'direction_analysis')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

export function mapDirectionAnalysisJobToUpdate(job: JobQueueDocument): DirectionAnalysisJobUpdate {
  return {
    jobId: job.id,
    status: _mapJobStatusToDirectionAnalysisStatus(job.status, job.retry_count),
    progress: job.progress,
    clipsCount: job.direction_analysis_clips_count,
    completedCount: job.direction_analysis_completed_count,
    error: job.error_message,
  };
}

function _mapJobStatusToDirectionAnalysisStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): DirectionAnalysisJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'generating':
      return 'generating';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Webtoon Bubble Detect + Webtoon Panel (Reframe) Job Functions
// ============================================================================

/**
 * Webtoon job status (shared by both webtoon_bubble_detect and webtoon_panel)
 */
export type WebtoonJobStatus =
  | 'pending'
  | 'preparing'
  | 'generating'
  | 'uploading'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'retrying';

/**
 * Subscribe to webtoon bubble-detect jobs for a project
 */
export function subscribeToProjectWebtoonBubbleDetectJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'webtoon_bubble_detect')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));
    callback(jobs);
  });
}

/**
 * Subscribe to webtoon panel (reframe) jobs for a project
 */
export function subscribeToProjectWebtoonPanelJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', 'in', ['webtoon_bubble_detect', 'webtoon_panel'])
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));
    callback(jobs);
  });
}

/**
 * Get active (non-terminal) webtoon jobs (both types) for a project
 */
export async function getActiveProjectWebtoonJobs(
  projectId: string
): Promise<JobQueueDocument[]> {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', 'in', ['webtoon_bubble_detect', 'webtoon_panel'])
  );

  const snapshot = await getDocs(jobsQuery);
  const terminalStatuses: JobStatus[] = ['completed', 'failed', 'cancelled'];

  return snapshot.docs
    .map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument))
    .filter((job) => !terminalStatuses.includes(job.status));
}

export function subscribeToEvalScores(
  jobId: string,
  onUpdate: (scores: EvalScoreDoc[]) => void,
): Unsubscribe {
  const colRef = collection(db, 'job_queue', jobId, 'eval_scores');
  return onSnapshot(colRef, (snap) => {
    const scores = snap.docs.map((d) => d.data() as EvalScoreDoc);
    onUpdate(scores);
  });
}

/**
 * Map job status to WebtoonJobStatus
 */
export function mapJobStatusToWebtoonStatus(
  jobStatus: JobStatus,
  retryCount: number = 0
): WebtoonJobStatus {
  switch (jobStatus) {
    case 'pending':
      return retryCount > 0 ? 'retrying' : 'pending';
    case 'preparing':
      return 'preparing';
    case 'generating':
      return 'generating';
    case 'uploading':
      return 'uploading';
    case 'completed':
      return 'completed';
    case 'failed':
      return 'failed';
    case 'cancelled':
      return 'cancelled';
    default:
      return 'pending';
  }
}


// ============================================================================
// Character Labeling Job Functions
// ============================================================================

export type CharacterLabelingMatchStatus = 'new' | 'changed' | 'unchanged' | 'ambiguous';

export interface CharacterLabelingExtractedCharacter {
  name: string;
  role: string;
  is_protagonist?: boolean;
  isProtagonist?: boolean;
  age?: string;
  gender?: string;
  traits?: string;
  appearance?: string;
  clothing?: string;
  personality?: string;
  background_story?: string;
  backgroundStory?: string;
}

export interface CharacterLabelingSimilarityBreakdown {
  [feature: string]: { weight: number; score: number };
}

export interface CharacterLabelingCandidate {
  character_id: string;
  characterId?: string;
  name: string;
  matched_on?: string;
  matchedOn?: string;
  score: number;
  reason: string;
  breakdown?: CharacterLabelingSimilarityBreakdown;
}

export interface CharacterLabelingProposal {
  character_name: string;
  characterName?: string;
  proposed_character_id: string;
  proposedCharacterId?: string;
  match_status: CharacterLabelingMatchStatus;
  matchStatus?: CharacterLabelingMatchStatus;
  confidence_score?: number;
  confidenceScore?: number;
  needs_confirmation?: boolean;
  needsConfirmation?: boolean;
  matched_character_id?: string | null;
  matchedCharacterId?: string | null;
  match_reason?: string;
  matchReason?: string;
  candidates?: CharacterLabelingCandidate[];
  master_patch?: Record<string, unknown>;
  masterPatch?: Record<string, unknown>;
  episode_override_patch?: Record<string, unknown>;
  episodeOverridePatch?: Record<string, unknown>;
  evidence?: string;
}

export interface CharacterLabelingJobUpdate {
  jobId: string;
  status: JobStatus;
  progress: number;
  seriesId?: string;
  episodeLabel?: string;
  extractedCharacters: CharacterLabelingExtractedCharacter[];
  proposals: CharacterLabelingProposal[];
  error?: string;
}

export function subscribeToProjectCharacterLabelingJobs(
  projectId: string,
  callback: JobsStatusCallback
): Unsubscribe {
  const jobsQuery = query(
    collection(db, 'job_queue'),
    where('project_id', '==', projectId),
    where('type', '==', 'character_labeling')
  );

  return onSnapshot(jobsQuery, (snapshot) => {
    const jobs = snapshot.docs.map((docSnapshot) => ({
      ...docSnapshot.data(),
      id: docSnapshot.id,
    } as JobQueueDocument));

    callback(jobs);
  });
}

export function mapCharacterLabelingJobToUpdate(job: JobQueueDocument): CharacterLabelingJobUpdate {
  return {
    jobId: job.id,
    status: job.status,
    progress: job.progress,
    seriesId: job.series_id,
    episodeLabel: job.episode_label,
    extractedCharacters: job.extracted_characters ?? [],
    proposals: job.proposed_upserts ?? [],
    error: job.error_message,
  };
}

/** What a story adaptation job document still holds of its generated draft. */
export interface StoryAdaptationJobResultSummary {
  /** True once `story_adaptation_result.adaptedScenes` is an array. */
  hasResult: boolean;
  sceneCount: number;
  /** `false` marks a throwaway without-RAG comparison run (see `persist_result` above). */
  persistResult?: boolean;
}

/**
 * Read-only probe for the `originalScenes` backfill audit (epic #733).
 *
 * An adaptation document written before #734 has no frozen AI draft, but the draft that
 * produced it is still on its job document under `story_adaptation_result`. Returns `null`
 * when the job is gone — purged by `/admin` job cleanup — which the audit reports as
 * unrecoverable rather than as "no corrections".
 *
 * Deliberately a summary, not the scenes: the audit only counts, and pulling full scene
 * arrays for every historical job would be a large read for numbers nobody uses.
 */
export async function getStoryAdaptationResultSummary(
  jobId: string
): Promise<StoryAdaptationJobResultSummary | null> {
  const snapshot = await getDoc(doc(db, 'job_queue', jobId));
  if (!snapshot.exists()) return null;

  const data = snapshot.data() as JobQueueDocument;
  const scenes = data.story_adaptation_result?.adaptedScenes;

  return {
    hasResult: Array.isArray(scenes),
    sceneCount: Array.isArray(scenes) ? scenes.length : 0,
    persistResult: typeof data.persist_result === 'boolean' ? data.persist_result : undefined,
  };
}

/** A story adaptation job's generated draft, for the `originalScenes` backfill (epic #733). */
export interface StoryAdaptationJobDraft {
  scenes: AdaptedScene[];
  /** `completed_at` if the job recorded one, else `created_at` — the draft's real age.
   *  ISO string as stored; the caller converts. Absent if the job carried neither. */
  capturedAtIso?: string;
  /** `false` marks a throwaway without-RAG comparison run, never a draft to freeze. */
  persistResult?: boolean;
}

/**
 * The full draft a story adaptation job produced, or `null` when the job is gone.
 *
 * The heavier sibling of `getStoryAdaptationResultSummary` above: the audit only counts, so
 * it takes the summary, while the backfill has to write the scenes and needs them whole.
 */
export async function getStoryAdaptationJobDraft(
  jobId: string
): Promise<StoryAdaptationJobDraft | null> {
  const snapshot = await getDoc(doc(db, 'job_queue', jobId));
  if (!snapshot.exists()) return null;

  const data = snapshot.data() as JobQueueDocument;
  const scenes = data.story_adaptation_result?.adaptedScenes;
  if (!Array.isArray(scenes)) return null;

  return {
    scenes: scenes as unknown as AdaptedScene[],
    capturedAtIso: data.completed_at || data.created_at || undefined,
    persistResult: typeof data.persist_result === 'boolean' ? data.persist_result : undefined,
  };
}
