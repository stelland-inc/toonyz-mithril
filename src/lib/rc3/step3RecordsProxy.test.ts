import { describe, expect, it } from 'vitest';

import { step3RecordsBackendBody, step3RecordsBackendQuery } from './step3RecordsProxy';

/** The Step 3 records proxy's reads (K-2), with S3-207's `cast`: only the backend's own field names are passed on. */

describe('step3RecordsBackendQuery', () => {
  it('the list and one record, as before (CD-103: the list also passes the page\'s run on)', () => {
    expect(step3RecordsBackendQuery('', new URLSearchParams({ projectId: 'p1', recordKey: 'x', runId: 'r' }))?.toString()).toBe(
      'project_id=p1&run_id=r'
    );
    expect(step3RecordsBackendQuery('', new URLSearchParams({ projectId: 'p1', recordKey: 'x' }))?.toString()).toBe('project_id=p1');
    expect(step3RecordsBackendQuery('record', new URLSearchParams({ projectId: 'p1', recordKey: 'chr_a' }))?.toString()).toBe(
      'project_id=p1&record_key=chr_a'
    );
  });

  it('cast: the project and the run, and nothing else the page sent', () => {
    const query = step3RecordsBackendQuery('cast', new URLSearchParams({ projectId: 'p1', runId: 'run_1', recordKey: 'x', by: 'u2' }));
    expect(query?.toString()).toBe('project_id=p1&run_id=run_1');
    expect(step3RecordsBackendQuery('cast', new URLSearchParams())?.toString()).toBe('project_id=&run_id=');
  });

  it('an action that is no read is refused, and cast is no write', () => {
    expect(step3RecordsBackendQuery('change', new URLSearchParams({ projectId: 'p1' }))).toBeNull();
    expect(step3RecordsBackendQuery('cast/x', new URLSearchParams({ projectId: 'p1' }))).toBeNull();
    expect(step3RecordsBackendBody('cast', { projectId: 'p1' })).toBeNull();
  });
});
