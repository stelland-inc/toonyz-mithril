import { afterEach, describe, expect, it, vi } from 'vitest';
import { matchPaidRequest, paidEndpointPatterns } from './paidActions';
import {
  PAID_CANCELLED_CODE,
  PAID_DUPLICATE_CODE,
  PAID_NO_CONFIRMER_CODE,
  __resetPaidGuardForTests,
  askPaidAhead,
  askPaidTogether,
  revokePaidTogether,
  createGuardedFetch,
  setPaidConfirmer,
} from './paidGuard';

const post = (body: unknown) => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
const ok = () => new Response(JSON.stringify({ jobId: 'j1' }), { status: 200 });

afterEach(() => __resetPaidGuardForTests());

describe('matchPaidRequest', () => {
  it('recognises every paid RC3 submit and leaves free actions alone', () => {
    expect(matchPaidRequest('/api/rc3-script/orchestrator/submit', 'POST', '{}')?.kind).toBe('script');
    expect(matchPaidRequest('/api/rc3-direction/orchestrator/submit', 'POST', '{}')?.estimateUsd).toBe(0.55);
    expect(matchPaidRequest('/api/rc3-clip/orchestrator/submit', 'POST', '{}')?.estimateUsd).toBeNull();
    expect(matchPaidRequest('/api/rc3-frame/orchestrator/cancel', 'POST', '{}')).toBeNull();
    expect(matchPaidRequest('/api/rc3-frame/orchestrator/readiness', 'POST', '{}')).toBeNull();
    expect(matchPaidRequest('/api/rc3-script/orchestrator/submit', 'GET', undefined)).toBeNull();
    // The export can lay paid sound (rc3_sound.lay_sound), so it waits for a yes too; its price is not known before.
    expect(matchPaidRequest('/api/rc3-cut/orchestrator/submit', 'POST', '{}')).toMatchObject({ kind: 'final_export', estimateUsd: null });
  });

  it('prices keyframes by the number of shots and reads a plan cap', () => {
    const frames = matchPaidRequest('/api/rc3-frame/orchestrator/start', 'POST', JSON.stringify({ shotIds: ['a', 'b', 'c'] }));
    expect(frames?.quantity).toBe(3);
    expect(frames?.estimateUsd).toBe(0.51);
    const plan = matchPaidRequest('/api/rc3-video-request/orchestrator/submit', 'POST', JSON.stringify({ budgetUsd: 12 }));
    expect(plan?.capUsd).toBe(12);
  });

  it('matches body-routed actions only when they draw or design', () => {
    expect(matchPaidRequest('/api/rc3-voice-bible/orchestrator', 'POST', JSON.stringify({ action: 'design' }))?.kind).toBe('voice_design');
    expect(matchPaidRequest('/api/rc3-voice-bible/orchestrator', 'POST', JSON.stringify({ action: 'pick' }))).toBeNull();
    expect(
      matchPaidRequest('/api/rc3-world/orchestrator', 'POST', JSON.stringify({ action: 'backgroundViews', decision: 'draw' }))?.kind
    ).toBe('image_draw');
    expect(matchPaidRequest('/api/rc3-world/orchestrator', 'POST', JSON.stringify({ action: 'backgroundViews', decision: 'save' }))).toBeNull();
    expect(matchPaidRequest('/api/rc3-world/orchestrator', 'POST', JSON.stringify({ action: 'timeline' }))).toBeNull();
  });

  it('keys the same work the same way, whatever the field order', () => {
    const a = matchPaidRequest('/api/rc3-frame/orchestrator/submit', 'POST', JSON.stringify({ projectId: 'p', shotId: 's1', runId: 'r' }));
    const b = matchPaidRequest('/api/rc3-frame/orchestrator/submit', 'POST', JSON.stringify({ runId: 'r', shotId: 's1', projectId: 'p' }));
    const c = matchPaidRequest('/api/rc3-frame/orchestrator/submit', 'POST', JSON.stringify({ runId: 'r', shotId: 's2', projectId: 'p' }));
    expect(a?.dedupeKey).toBe(b?.dedupeKey);
    expect(a?.dedupeKey).not.toBe(c?.dedupeKey);
  });

  it('lists every pattern (coverage list for the report)', () => {
    expect(paidEndpointPatterns().length).toBeGreaterThanOrEqual(20);
  });
});

describe('guarded fetch', () => {
  it('passes free requests straight through, without asking', async () => {
    const base = vi.fn(async () => ok());
    const confirm = vi.fn(async () => true);
    setPaidConfirmer(confirm);
    await createGuardedFetch(base)('/api/rc3-approvals/script', post({}));
    expect(base).toHaveBeenCalledTimes(1);
    expect(confirm).not.toHaveBeenCalled();
  });

  it('sends nothing when the user says no', async () => {
    const base = vi.fn(async () => ok());
    setPaidConfirmer(async () => false);
    const res = await createGuardedFetch(base)('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }));
    expect(base).not.toHaveBeenCalled();
    expect(res.ok).toBe(false);
    expect((await res.json()).code).toBe(PAID_CANCELLED_CODE);
  });

  it('fails closed when nothing can ask the user', async () => {
    const base = vi.fn(async () => ok());
    const res = await createGuardedFetch(base)('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }));
    expect(base).not.toHaveBeenCalled();
    expect((await res.json()).code).toBe(PAID_NO_CONFIRMER_CODE);
  });

  it('sends once after a yes, with an idempotency key', async () => {
    const base = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) => ok());
    setPaidConfirmer(async () => true);
    const res = await createGuardedFetch(base)('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }));
    expect(res.ok).toBe(true);
    expect(base).toHaveBeenCalledTimes(1);
    const headers = new Headers(base.mock.calls[0][1]?.headers);
    expect(headers.get('Idempotency-Key')).toBeTruthy();
    expect(headers.get('Content-Type')).toBe('application/json');
  });

  it('refuses a second identical request while the first is waiting or running (double click)', async () => {
    let release!: (v: boolean) => void;
    setPaidConfirmer(() => new Promise<boolean>((r) => (release = r)));
    const base = vi.fn(async () => ok());
    const guarded = createGuardedFetch(base);
    const first = guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p', runId: 'r' }));
    const second = await guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p', runId: 'r' }));
    expect((await second.json()).code).toBe(PAID_DUPLICATE_CODE);
    release(true);
    await first;
    expect(base).toHaveBeenCalledTimes(1);
    // Once the first finished, the same work can be asked for again.
    setPaidConfirmer(async () => true);
    await guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p', runId: 'r' }));
    expect(base).toHaveBeenCalledTimes(2);
  });

  it('lets different targets run side by side', async () => {
    setPaidConfirmer(async () => true);
    const base = vi.fn(async () => ok());
    const guarded = createGuardedFetch(base);
    await Promise.all([
      guarded('/api/rc3-frame/orchestrator/submit', post({ projectId: 'p', shotId: 'a' })),
      guarded('/api/rc3-frame/orchestrator/submit', post({ projectId: 'p', shotId: 'b' })),
    ]);
    expect(base).toHaveBeenCalledTimes(2);
  });

  it('frees the key when the network fails, so a retry is possible', async () => {
    setPaidConfirmer(async () => true);
    const base = vi.fn().mockRejectedValueOnce(new TypeError('offline')).mockResolvedValueOnce(ok());
    const guarded = createGuardedFetch(base as unknown as typeof fetch);
    await expect(guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }))).rejects.toThrow('offline');
    const res = await guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }));
    expect(res.ok).toBe(true);
  });
});

describe('paid activity (handoff 4.2)', () => {
  it('records confirming, then started with the job id; a no is cancelled', async () => {
    const { getPaidActivity } = await import('./paidGuard');
    setPaidConfirmer(async () => true);
    const guarded = createGuardedFetch(async () => ok());
    await guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }));
    await new Promise((r) => setTimeout(r, 0));
    expect(getPaidActivity()[0]).toMatchObject({ kind: 'script', state: 'started', jobId: 'j1' });
    setPaidConfirmer(async () => false);
    await guarded('/api/rc3-music/orchestrator/submit', post({ projectId: 'p' }));
    expect(getPaidActivity()[0]).toMatchObject({ kind: 'music', state: 'cancelled' });
  });

  it('a dropped connection is "unknown", never "failed"; a second press focuses the first', async () => {
    const { getPaidActivity, onPaidActivityFocus } = await import('./paidGuard');
    const focused: string[] = [];
    const off = onPaidActivityFocus((k) => focused.push(k));
    let release!: (v: boolean) => void;
    setPaidConfirmer(() => new Promise<boolean>((r) => (release = r)));
    const guarded = createGuardedFetch(async () => {
      throw new TypeError('offline');
    });
    const first = guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }));
    await guarded('/api/rc3-script/orchestrator/submit', post({ projectId: 'p' }));
    expect(focused).toHaveLength(1);
    release(true);
    await expect(first).rejects.toThrow('offline');
    expect(getPaidActivity()[0].state).toBe('unknown');
    off();
  });
});

describe('asking before AI work that leads up to a paid request', () => {
  const url = '/api/prop-design/orchestrator/submit';
  const item = { projectId: 'p', propId: 'x' };
  afterEach(() => vi.unstubAllGlobals());

  it('asks once: the request that follows goes without a second dialog, the next press asks again', async () => {
    vi.stubGlobal('window', { __mithrilPaidGuardInstalled__: true });
    const confirm = vi.fn(async () => true);
    setPaidConfirmer(confirm);
    const guarded = createGuardedFetch(vi.fn(async () => ok()));
    const release = await askPaidAhead(url, item);
    expect(release).toBeTypeOf('function');
    await guarded(url, post({ ...item, prompt: 'written after the yes' }));
    expect(confirm).toHaveBeenCalledTimes(1);
    await guarded(url, post(item));
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it('covers only the item asked for, and nothing once released', async () => {
    vi.stubGlobal('window', { __mithrilPaidGuardInstalled__: true });
    const confirm = vi.fn(async () => true);
    setPaidConfirmer(confirm);
    const guarded = createGuardedFetch(vi.fn(async () => ok()));
    const release = await askPaidAhead(url, item);
    await guarded(url, post({ ...item, propId: 'y' }));
    expect(confirm).toHaveBeenCalledTimes(2);
    release?.();
    await guarded(url, post(item));
    expect(confirm).toHaveBeenCalledTimes(3);
  });

  it('is a no when the person says no or nothing can ask', async () => {
    vi.stubGlobal('window', { __mithrilPaidGuardInstalled__: true });
    expect(await askPaidAhead(url, item)).toBeNull();
    setPaidConfirmer(async () => false);
    expect(await askPaidAhead(url, item)).toBeNull();
  });
});

describe('askPaidTogether (every character drawn after the last card is approved)', () => {
  const submit = '/api/prop-design/orchestrator/submit';
  const asks = ['a', 'b', 'c'].map((propId) => ({ url: submit, body: { projectId: 'p', propId, category: 'character' } }));

  it('asks once, with the number and the total; each request then goes without asking again, once', async () => {
    vi.stubGlobal('window', { __mithrilPaidGuardInstalled__: true });
    const confirmer = vi.fn(async () => true);
    setPaidConfirmer(confirmer);
    expect(await askPaidTogether(asks)).toBe(true);
    expect(confirmer).toHaveBeenCalledTimes(1);
    expect(confirmer.mock.calls[0]).toMatchObject([{ kind: 'sheet_draw', quantity: 3, estimateUsd: 0.48, estimateMaxUsd: 1.2 }]);
    for (const { url, body } of asks) (await askPaidAhead(url, body))?.();
    expect(confirmer).toHaveBeenCalledTimes(1);
    await askPaidAhead(submit, { projectId: 'p', propId: 'a' }); // its yes is used up
    expect(confirmer).toHaveBeenCalledTimes(2);
    vi.unstubAllGlobals();
  });

  it('revokePaidTogether withdraws a yes never used, so the next press asks again (#1182)', async () => {
    vi.stubGlobal('window', { __mithrilPaidGuardInstalled__: true });
    const confirmer = vi.fn(async () => true);
    setPaidConfirmer(confirmer);
    expect(await askPaidTogether(asks)).toBe(true);
    (await askPaidAhead(asks[0].url, asks[0].body))?.(); // used
    revokePaidTogether(asks);
    expect(confirmer).toHaveBeenCalledTimes(1);
    await askPaidAhead(asks[1].url, asks[1].body);
    expect(confirmer).toHaveBeenCalledTimes(2);
    vi.unstubAllGlobals();
  });

  it('a no lets nothing through', async () => {
    vi.stubGlobal('window', { __mithrilPaidGuardInstalled__: true });
    setPaidConfirmer(async () => false);
    expect(await askPaidTogether(asks)).toBe(false);
    expect(await askPaidAhead(submit, asks[0].body)).toBeNull();
    vi.unstubAllGlobals();
  });
});

it('filling the character cards from the story is a paid action; taking kept guesses is not', () => {
  expect(matchPaidRequest('/api/rc3-step3-records/fill', 'POST', JSON.stringify({ projectId: 'p' }))).toMatchObject({ kind: 'character_cards', estimateUsd: 0.15 });
  expect(matchPaidRequest('/api/rc3-step3-records/guesses', 'POST', '{}')).toBeNull();
  expect(matchPaidRequest('/api/rc3-step3-records/approve', 'POST', '{}')).toBeNull();
});
