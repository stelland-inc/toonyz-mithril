import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';
import { finalApprovalChanges, toMs, type FinalApprovalNow, type FinalApprovalRuleRecord } from './finalApproval';

interface Case {
  name: string;
  record: FinalApprovalRuleRecord;
  now: FinalApprovalNow;
  expect: Array<{ kind: string; id?: string }>;
}

// Shared with the backend rule (tests/test_rc3_final_approval_core.py): #1105 R8/R9.
const fixture = JSON.parse(
  fs.readFileSync(
    path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_final_approval_cases.json'),
    'utf8',
  ),
) as { cases: Case[] };

describe('finalApprovalChanges (shared fixture)', () => {
  it('reads the fixture', () => {
    expect(fixture.cases.length).toBeGreaterThan(20);
  });

  it.each(fixture.cases.map((c) => [c.name, c] as const))('%s', (_name, c) => {
    expect(finalApprovalChanges(c.record, c.now)).toEqual(c.expect);
  });
});

describe('toMs', () => {
  it('reads ISO strings in UTC, with or without an offset', () => {
    expect(toMs('2026-12-10T10:00:00.000Z')).toBe(Date.UTC(2026, 11, 10, 10));
    expect(toMs('2026-12-10T19:00:00+09:00')).toBe(Date.UTC(2026, 11, 10, 10));
    expect(toMs('2026-12-10T10:00:00')).toBe(Date.UTC(2026, 11, 10, 10));
  });

  it('reads Dates, Timestamp-likes and numbers; rejects the rest', () => {
    const ms = Date.UTC(2026, 11, 10, 10);
    expect(toMs(new Date(ms))).toBe(ms);
    expect(toMs({ toMillis: () => ms })).toBe(ms);
    expect(toMs({ seconds: ms / 1000, nanoseconds: 0 })).toBe(ms);
    expect(toMs(ms)).toBe(ms);
    expect(toMs(null)).toBeNull();
    expect(toMs('')).toBeNull();
    expect(toMs('nope')).toBeNull();
    expect(toMs(true)).toBeNull();
  });
});
