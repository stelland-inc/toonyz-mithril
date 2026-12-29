import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';

const callTextMock = vi.fn();
vi.mock('@/lib/ai/textRouter', () => ({
  callText: (...args: unknown[]) => callTextMock(...args),
  textApiKey: () => 'key',
  textKeyMissingMessage: () => '',
}));
vi.mock('@/lib/ai/recordCredit', () => ({ recordTextCredit: vi.fn() }));

import { POST } from './route';

const request = () => new NextRequest('http://x/api/manga/name-speakers', {
  method: 'POST',
  body: JSON.stringify({
    image: 'i', language: 'Korean', characters: [{ id: 'C1', name: 'n', description: 'd' }],
    panels: [{ crop: 'c', reading: 'r1' }, { crop: 'c', reading: 'r2' }],
  }),
});
const reply = (value: object) => ({ response: { text: JSON.stringify(value) }, route: { model: 'm', provider: 'openai' } });

beforeEach(() => {
  callTextMock.mockReset();
});

describe('name-speakers', () => {
  it('returns every panel, drops an unknown speaker and keeps known names only', async () => {
    callTextMock.mockResolvedValue(reply({
      panels: [{ number: 1, action: 'a', lines: [{ kind: 'speech', speakerId: 'C9', text: 'hi' }] }],
      characterNames: [{ id: 'C1', name: '민준' }, { id: 'C9', name: 'x' }],
    }));
    const body = await (await POST(request())).json();
    expect(body.panels).toEqual([{ action: 'a', lines: [{ kind: 'speech', text: 'hi' }] }, { action: '', lines: [] }]);
    expect(body.characterNames).toEqual({ C1: '민준' });
  });

  it('answers 500 when the call fails', async () => {
    callTextMock.mockRejectedValue(new Error('boom'));
    expect((await POST(request())).status).toBe(500);
  });
});
