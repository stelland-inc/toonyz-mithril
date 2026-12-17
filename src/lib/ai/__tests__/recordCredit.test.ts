/** 12-17 (cost ledger): recordTextCredit / recordImageCredit keep today's bodies and add the optional ledger fields.
 * No network: fetch is a stand-in; the session is mocked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { getCurrentSession } from '@/lib/mithrilAuth';
import { imageCreditBody, recordImageCredit, recordTextCredit, textCreditBody } from '@/lib/ai/recordCredit';

vi.mock('@/lib/mithrilAuth', () => ({ getCurrentSession: vi.fn() }));

describe('recordCredit', () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    fetchMock = vi.fn().mockResolvedValue({ ok: true });
    vi.stubGlobal('fetch', fetchMock);
    vi.mocked(getCurrentSession).mockResolvedValue({ userId: 'u-test' } as never);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.mocked(getCurrentSession).mockReset();
  });

  const sent = () => JSON.parse(fetchMock.mock.calls[0][1].body as string);

  it('sends the old text body for the old arguments, plus thinking_tokens on purpose when Gemini reports thoughts', async () => {
    await recordTextCredit({ model: 'gemini-3.8-flash', jobType: 'prop_detect',
      usageMetadata: { promptTokenCount: 1000, candidatesTokenCount: 200 } });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toMatch(/\/api\/v1\/credits\/record$/);
    expect(fetchMock.mock.calls[0][1].headers['X-User-Id']).toBe('u-test');
    // Without thoughts: byte for byte the body sent before 12-17.
    expect(sent()).toEqual({ model: 'gemini-3.8-flash', input_tokens: 1000, output_tokens: 200,
      job_type: 'prop_detect', provider_id: 'gemini' });
    // With thoughts: the one deliberate change. Gemini bills thoughts at the output rate, and the old body dropped them.
    await recordTextCredit({ model: 'gemini-3.8-flash', jobType: 'prop_detect',
      usageMetadata: { promptTokenCount: 1000, candidatesTokenCount: 200, thoughtsTokenCount: 350 } });
    expect(JSON.parse(fetchMock.mock.calls[1][1].body as string)).toEqual({ model: 'gemini-3.8-flash',
      input_tokens: 1000, output_tokens: 200, thinking_tokens: 350, job_type: 'prop_detect', provider_id: 'gemini' });
  });

  it('adds Gemini thoughts and the OpenAI breakdown only when the call reported them', () => {
    expect(textCreditBody({ model: 'gemini-3.8-flash', jobType: 'bg_analyze',
      usageMetadata: { promptTokenCount: 10, candidatesTokenCount: 5, thoughtsTokenCount: 7 } }).thinking_tokens).toBe(7);
    // The router's AiUsage: the model and provider that really answered win over the call site's Gemini model.
    const body = textCreditBody({
      model: 'gemini-3.8-flash', jobType: 'bg_analyze', projectId: 'p1',
      usage: { input_tokens: 1200, output_tokens: 300, total_tokens: 1500, thinking_tokens: 0, cached_input_tokens: 1000,
        reasoning_tokens: 120, input_image_tokens: 0, provider: 'openai', model: 'gpt-6.2-sol', request_id: 'req_1' },
      taskType: 'bg_analyze', operationKey: 'call-1', attempt: 2,
    });
    expect(body).toEqual({
      model: 'gpt-6.2-sol', input_tokens: 1200, output_tokens: 300, job_type: 'bg_analyze', provider_id: 'gemini',
      provider: 'openai', project_id: 'p1', cached_input_tokens: 1000, reasoning_tokens: 120, task_type: 'bg_analyze',
      request_id: 'req_1', operation_key: 'call-1', attempt: 2,
    });
  });

  it('sends every attempt in the section 6 shape, failed ones included', () => {
    const body = textCreditBody({
      model: 'gemini-3.8-flash', jobType: 'bg_analyze', providerId: 'openai',
      usage: { input_tokens: 100, output_tokens: 10, provider: 'openai', model: 'gpt-6.1-terra', request_id: 'req_2' },
      attempts: [
        { attempt: 1, provider: 'openai', model: 'gpt-6.1-terra', status: 'failed', usage: null, error: 'HTTP 429',
          http_status: 429, request_id: 'req_1', started_at: '2026-12-17T00:00:00Z', ended_at: '2026-12-17T00:00:01Z' },
        { attempt: 2, provider: 'openai', model: 'gpt-6.1-terra', status: 'completed', error: null, http_status: 200,
          usage: { input_tokens: 100, output_tokens: 10, cached_input_tokens: 0, request_id: 'req_2' }, request_id: 'req_2' },
      ],
    });
    expect(body.attempts).toEqual([
      { attempt: 1, provider: 'openai', model: 'gpt-6.1-terra', status: 'failed', error: 'HTTP 429', http_status: 429,
        request_id: 'req_1', started_at: '2026-12-17T00:00:00Z', ended_at: '2026-12-17T00:00:01Z' },
      { attempt: 2, provider: 'openai', model: 'gpt-6.1-terra', status: 'completed', http_status: 200,
        usage: { input_tokens: 100, output_tokens: 10, cached_input_tokens: 0, request_id: 'req_2' }, request_id: 'req_2' },
    ]);
    expect(body.request_id).toBe('req_2');
  });

  it('reports a failed call with its status and no usage', () => {
    const body = textCreditBody({ model: 'gpt-6.1-terra', jobType: 'bg_analyze', providerId: 'openai',
      status: 'failed', httpStatus: 400, errorKind: 'http' });
    expect(body).toMatchObject({ status: 'failed', http_status: 400, error_kind: 'http', input_tokens: 0 });
  });

  it('keeps the flat image body, and adds OpenAI image usage when given with the model', async () => {
    await recordImageCredit({ jobType: 'background', providerId: 'z_image_turbo' });
    expect(sent()).toEqual({ job_type: 'background', provider_id: 'z_image_turbo', cost_kind: 'image' });

    // OpenAI's raw image usage.
    expect(imageCreditBody({
      jobType: 'prop_design_sheet', providerId: 'openai', model: 'gpt-image-2.6-sunburst',
      usage: { input_tokens: 1500, output_tokens: 4000,
        input_tokens_details: { text_tokens: 500, image_tokens: 1000, cached_tokens: 0 } },
      requestId: 'req_img',
    })).toEqual({
      job_type: 'prop_design_sheet', provider_id: 'openai', cost_kind: 'image', model: 'gpt-image-2.6-sunburst',
      image_input_tokens_total: 1500, image_output_tokens: 4000, input_text_tokens: 500, input_image_tokens: 1000,
      request_id: 'req_img',
    });
    // The router's AiUsage (callImage): the drawing model wins over the call site's Gemini model.
    expect(imageCreditBody({
      jobType: 'character_sheet_master', model: 'gemini-3-pro-image',
      usage: { input_tokens: 300, output_tokens: 6000, input_image_tokens: 0, provider: 'openai',
        model: 'gpt-image-2.6-sunburst', request_id: 'req_x' },
      attempts: [{ attempt: 1, provider: 'openai', model: 'gpt-image-2.6-sunburst', status: 'completed',
        usage: { input_tokens: 300, output_tokens: 6000, input_image_tokens: 0 }, request_id: 'req_x' }],
    })).toEqual({
      job_type: 'character_sheet_master', provider_id: 'gemini', provider: 'openai', cost_kind: 'image',
      model: 'gpt-image-2.6-sunburst', image_input_tokens_total: 300, image_output_tokens: 6000, input_image_tokens: 0, request_id: 'req_x',
      attempts: [{ attempt: 1, provider: 'openai', model: 'gpt-image-2.6-sunburst', status: 'completed',
        usage: { input_tokens: 300, output_tokens: 6000, input_image_tokens: 0 }, request_id: 'req_x' }],
    });
  });

  it('never throws and books nothing without a session', async () => {
    vi.mocked(getCurrentSession).mockResolvedValue(null as never);
    await recordTextCredit({ model: 'm', jobType: 'prop_detect' });
    expect(fetchMock).not.toHaveBeenCalled();
    vi.mocked(getCurrentSession).mockResolvedValue({ userId: 'u' } as never);
    fetchMock.mockRejectedValue(new Error('down'));
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {});
    await expect(recordImageCredit({ jobType: 'background' })).resolves.toBeUndefined();
    warn.mockRestore();
  });
});
