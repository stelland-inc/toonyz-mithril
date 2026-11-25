// @vitest-environment jsdom
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, renderHook } from '@testing-library/react';

const saveIdConverter = vi.fn().mockResolvedValue(undefined);
const saveChapter = vi.fn().mockResolvedValue(undefined);

vi.mock('../../MithrilContext', () => ({
  useMithril: () => ({
    customApiKey: null,
    storySplitter: { isLoading: false, result: null, error: null },
    startStorySplit: vi.fn().mockResolvedValue(undefined),
    pipelineSettings: null,
  }),
}));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({ currentProjectId: 'p1' }) }));
vi.mock('../../services/firestore', () => ({
  getIdConverter: vi.fn().mockResolvedValue(null),
  saveIdConverter: (...args: unknown[]) => saveIdConverter(...args),
  updateIdConverter: vi.fn().mockResolvedValue(undefined),
}));
vi.mock('../../services/firestore/chapter', () => ({ saveChapter: (...args: unknown[]) => saveChapter(...args) }));
vi.mock('../../services/firestore/storySplitter', () => ({ deleteStorySplits: vi.fn().mockResolvedValue(undefined) }));
vi.mock('../../IdConverter/hooks/useIdConverterOrchestrator', () => ({
  useIdConverterOrchestrator: () => ({
    submitGlossaryJob: vi.fn(),
    submitBatchJob: vi.fn(),
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));
vi.mock('../mockPipeline', () => ({ isMockPipelineEnabled: () => true, mockDelay: () => Promise.resolve() }));

import { useGuidedIngest } from './useGuidedIngest';

beforeEach(() => {
  saveIdConverter.mockClear();
  saveChapter.mockClear();
});

describe('useGuidedIngest upload type (the Stage 1 type flipped back to Full Novel)', () => {
  it('saves the chosen upload type with the converter doc and the chapter', async () => {
    const { result } = renderHook(() => useGuidedIngest());
    await act(() => result.current.run('Story text.', { fileName: 'ep1', uploadType: 'chapter' }));
    expect(saveIdConverter.mock.calls[0][1].uploadType).toBe('chapter');
    expect(saveChapter.mock.calls[0][1].uploadType).toBe('chapter');
  });

  it('saves novel when no type is given, as before', async () => {
    const { result } = renderHook(() => useGuidedIngest());
    await act(() => result.current.run('Story text.', { fileName: 'ep1' }));
    expect(saveChapter.mock.calls[0][1].uploadType).toBe('novel');
  });
});
