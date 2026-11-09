import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { assignVoiceToCharacter } from '../voiceAssignment';

// Shared with mithril-backend/tests/test_voice_assignment.py (#1009). The backend ports this
// hash for RC3 dialogue lip-sync; changing the pool or hash here without regenerating the
// fixture turns this red, and regenerating it turns the pytest red until the port follows.
const FIXTURE = join(
  process.cwd(),
  'mithril-backend',
  'tests',
  'fixtures',
  'voice_assignment_parity.json'
);
const cases = JSON.parse(readFileSync(FIXTURE, 'utf-8')) as Array<{ id: string; voiceId: string }>;

describe('assignVoiceToCharacter parity fixture', () => {
  it.each(cases.map((c) => [c.id || '<empty>', c.id, c.voiceId]))(
    '%s',
    (_label, id, voiceId) => {
      expect(assignVoiceToCharacter(id)).toBe(voiceId);
    }
  );
});
