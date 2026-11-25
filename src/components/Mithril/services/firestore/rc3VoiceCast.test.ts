import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/firestore', () => ({ db: {} }));

import { rc3CastKey } from './rc3VoiceCast';

describe('rc3CastKey', () => {
  it('is the SHA-1 hex of the identity in UTF-8, as the backend computes it', async () => {
    expect(await rc3CastKey('abc')).toBe('a9993e364706816aba3e25717850c26c9cd0d89d');
    // python3 -c "import hashlib; print(hashlib.sha1('은호'.encode('utf-8')).hexdigest())"
    expect(await rc3CastKey('은호')).toBe('5eaa697a5ac40ee1829889da49f26305f821e71c');
  });
});
