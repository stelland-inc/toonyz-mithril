import { describe, it, expect } from 'vitest';
import {
  mapStoryboardJobToUpdate,
  mapStorySplitterJobToUpdate,
  mapIdConverterJobToUpdate,
  mapImageJobToFrameUpdate,
} from '../../../components/Mithril/services/firestore/jobQueue';
import type { JobQueueDocument } from '../../../components/Mithril/services/firestore/jobQueue';

function buildMockFailedJob(overrides: Partial<JobQueueDocument> = {}): JobQueueDocument {
  return {
    id: 'test-job-id',
    project_id: 'test-project',
    scene_index: 0,
    clip_index: 0,
    provider_id: 'gemini',
    prompt: 'test prompt',
    aspect_ratio: '16:9',
    status: 'failed',
    progress: 0,
    retry_count: 0,
    max_retries: 3,
    cancellation_requested: false,
    cost_usd: 0,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    user_id: 'test-user',
    ...overrides,
  } as JobQueueDocument;
}

// ---------------------------------------------------------------------------
// mapStoryboardJobToUpdate — validation error propagation
// ---------------------------------------------------------------------------

describe('mapStoryboardJobToUpdate — validation error propagation', () => {
  it('propagates errorCode and validationStage for validation failures', () => {
    const job = buildMockFailedJob({
      error_code: 'validation_error',
      validation_stage: 'storyboard',
      error_message: 'scenes array is empty',
    });
    const update = mapStoryboardJobToUpdate(job);
    expect(update.errorCode).toBe('validation_error');
    expect(update.validationStage).toBe('storyboard');
    expect(update.status).toBe('failed');
    expect(update.error).toBe('scenes array is empty');
  });

  it('leaves errorCode undefined when not set', () => {
    const job = buildMockFailedJob({ error_code: undefined, validation_stage: undefined });
    const update = mapStoryboardJobToUpdate(job);
    expect(update.errorCode).toBeUndefined();
    expect(update.validationStage).toBeUndefined();
  });

  it('propagates non-validation error_code without validation_stage', () => {
    const job = buildMockFailedJob({ error_code: 'provider_error', validation_stage: undefined });
    const update = mapStoryboardJobToUpdate(job);
    expect(update.errorCode).toBe('provider_error');
    expect(update.validationStage).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// mapStorySplitterJobToUpdate — validation error propagation
// ---------------------------------------------------------------------------

describe('mapStorySplitterJobToUpdate — validation error propagation', () => {
  it('propagates errorCode and validationStage', () => {
    const job = buildMockFailedJob({
      error_code: 'validation_error',
      validation_stage: 'storySplitter',
      error_message: 'partAnalysis is empty',
    });
    const update = mapStorySplitterJobToUpdate(job);
    expect(update.errorCode).toBe('validation_error');
    expect(update.validationStage).toBe('storySplitter');
    expect(update.status).toBe('failed');
  });

  it('leaves errorCode undefined when not set', () => {
    const job = buildMockFailedJob({ error_code: undefined, validation_stage: undefined });
    const update = mapStorySplitterJobToUpdate(job);
    expect(update.errorCode).toBeUndefined();
    expect(update.validationStage).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// mapIdConverterJobToUpdate — validation error propagation
// ---------------------------------------------------------------------------

describe('mapIdConverterJobToUpdate — validation error propagation', () => {
  it('propagates errorCode and validationStage for glossary jobs', () => {
    const job = buildMockFailedJob({
      type: 'id_converter_glossary',
      error_code: 'validation_error',
      validation_stage: 'idConverter.analyzeGlossary',
      error_message: 'entity variants missing',
    });
    const update = mapIdConverterJobToUpdate(job);
    expect(update.errorCode).toBe('validation_error');
    expect(update.validationStage).toBe('idConverter.analyzeGlossary');
    expect(update.status).toBe('failed');
  });

  it('propagates errorCode and validationStage for batch jobs', () => {
    const job = buildMockFailedJob({
      type: 'id_converter_batch',
      error_code: 'validation_error',
      validation_stage: 'idConverter.convertChunk',
      error_message: 'translatedText is empty',
    });
    const update = mapIdConverterJobToUpdate(job);
    expect(update.errorCode).toBe('validation_error');
    expect(update.validationStage).toBe('idConverter.convertChunk');
  });

  it('leaves errorCode undefined when not set', () => {
    const job = buildMockFailedJob({
      type: 'id_converter_batch',
      error_code: undefined,
      validation_stage: undefined,
    });
    const update = mapIdConverterJobToUpdate(job);
    expect(update.errorCode).toBeUndefined();
    expect(update.validationStage).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// mapImageJobToFrameUpdate — validation error propagation
// ---------------------------------------------------------------------------

describe('mapImageJobToFrameUpdate — validation error propagation', () => {
  it('propagates errorCode and validationStage', () => {
    const job = buildMockFailedJob({
      type: 'image',
      error_code: 'validation_error',
      validation_stage: 'image',
      error_message: 'imageBase64 is empty',
      frame_id: 'frame-1',
      frame_label: 'start',
    });
    const update = mapImageJobToFrameUpdate(job);
    expect(update.errorCode).toBe('validation_error');
    expect(update.validationStage).toBe('image');
    expect(update.status).toBe('failed');
  });

  it('leaves errorCode undefined when not set', () => {
    const job = buildMockFailedJob({
      type: 'image',
      error_code: undefined,
      validation_stage: undefined,
    });
    const update = mapImageJobToFrameUpdate(job);
    expect(update.errorCode).toBeUndefined();
    expect(update.validationStage).toBeUndefined();
  });
});
