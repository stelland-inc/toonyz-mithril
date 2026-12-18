// @vitest-environment jsdom
import { execSync } from 'node:child_process';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { actionFailureText, submitFailureText } from '@/lib/credits/refusal';
import { translate } from '@/lib/i18n';
import { unreadableBackend } from '../backendReply';
import { withPlainServerErrors } from '../plainServerErrors';

const RAW = 'Internal Server Error';
const answer = (body: unknown, status: number) => vi.fn(async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;

describe('a server answer that is not JSON', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it('keeps the raw text in the log, not in the answer', () => {
    const log = vi.spyOn(console, 'error').mockImplementation(() => {});
    expect(JSON.stringify(unreadableBackend(RAW))).not.toMatch(/JSON|Internal/);
    expect(log.mock.calls[0]).toContain(RAW);
  });

  it.each(['ko', 'en'] as const)('is worded in the page language (%s), with the same status and code', async (language) => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    localStorage.setItem('language_override', language);
    const response = await withPlainServerErrors(answer(unreadableBackend(RAW), 502))('/api/x');
    expect(response.status).toBe(502);
    expect(await response.json()).toEqual({ code: 'backend_unreadable', error: translate('error_server_problem', language) });
  });

  it('leaves every other answer alone', async () => {
    for (const [body, status] of [[{ error: 'The script changed.' }, 502], [{ code: 'backend_unreadable' }, 200]] as const) {
      expect(await (await withPlainServerErrors(answer(body, status))('/api/x')).json()).toEqual(body);
    }
  });

  it('is plain in the action and submit texts too', () => {
    const old = `Backend returned invalid JSON: ${RAW}`;
    expect(actionFailureText(old, 'en')).toBe(translate('error_action_failed_generic', 'en'));
    expect(submitFailureText({ error: old }, 'Failed to submit', 'en')).toBe(translate('error_not_started_generic', 'en'));
    expect(submitFailureText({ code: 'backend_unreadable', error: 'x' }, '', 'ko')).toBe(translate('error_server_problem', 'ko'));
  });

  it('no route puts the raw text in its answer', () => {
    expect(execSync("grep -rl 'invalid JSON' src/app/api || true").toString().trim()).toBe('');
  });
});
