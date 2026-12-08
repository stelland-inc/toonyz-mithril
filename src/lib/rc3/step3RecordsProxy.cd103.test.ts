import { describe, expect, it } from 'vitest';

import { step3RecordsBackendBody, step3RecordsBackendQuery } from './step3RecordsProxy';

/**
 * CD-103: the character page's run reaches the list and the answers, so the server can ask about a person only the
 * script names (and take the answer against the same run). Without a run, both are exactly as before.
 */
describe('CD-103: the run of the list and of an answer', () => {
  it('the list passes the page\'s run on as run_id', () => {
    expect(step3RecordsBackendQuery('', new URLSearchParams({ projectId: 'p1', runId: 'run_1', by: 'u2' }))?.toString()).toBe(
      'project_id=p1&run_id=run_1'
    );
  });

  it('the list without a run asks for the glossary\'s questions only, as before', () => {
    expect(step3RecordsBackendQuery('', new URLSearchParams({ projectId: 'p1' }))?.toString()).toBe('project_id=p1');
  });

  it('an answer carries the page\'s run as run_id, and nothing of a run without one', () => {
    const reply = { answer: 'new', ids: ['C_NEW_DREAM_BOY'] };
    const body = { projectId: 'p1', requestId: 'page_1', questionIds: ['C_NEW_DREAM_BOY'], reply, runId: 'run_1' };
    expect(step3RecordsBackendBody('answer', body)).toEqual({
      project_id: 'p1',
      request_id: 'page_1',
      question_ids: ['C_NEW_DREAM_BOY'],
      reply: { answer: 'new', record_key: null, states: null, ids: ['C_NEW_DREAM_BOY'], name: null },
      run_id: 'run_1',
    });
    expect(step3RecordsBackendBody('answer', { ...body, runId: undefined })).not.toHaveProperty('run_id');
    expect(step3RecordsBackendBody('answer', { ...body, runId: '' })).not.toHaveProperty('run_id');
  });

  it('no other write takes a run', () => {
    expect(step3RecordsBackendBody('start', { projectId: 'p1', runId: 'run_1' })).toEqual({ project_id: 'p1' });
    expect(step3RecordsBackendBody('change', { projectId: 'p1', runId: 'run_1' })).not.toHaveProperty('run_id');
    expect(step3RecordsBackendBody('approve', { projectId: 'p1', runId: 'run_1' })).not.toHaveProperty('run_id');
  });
});
