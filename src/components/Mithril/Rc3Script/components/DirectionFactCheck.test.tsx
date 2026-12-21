// @vitest-environment jsdom
/**
 * Slice 3: the direction's fact check on the Step 4 page. Each `FACT:<code>:<shot>` check error says in plain words what
 * contradicts an approved fact and what to do; none can be approved over with a reason; a shot whose camera side
 * nobody chose offers each side of the door (and each person's point of view) to choose from. Invented data.
 */
import fs from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import { canOverride, checkItems, readiness } from '../utils/directionReview';
import { DirectionReview } from './DirectionReviewRail';

// The length suggestion makes its own read; it is tested on its own (DurationAdviceNote.test.tsx).
vi.mock('./DurationAdviceNote', () => ({ DurationAdviceNote: () => null }));

vi.mock('@/lib/rc3/useRc3Config', async () => {
  const actual = await vi.importActual<typeof import('@/lib/rc3/useRc3Config')>('@/lib/rc3/useRc3Config');
  return { ...actual, useRc3Config: () => null };
});

const fetchMock = vi.fn();

// Review M2: a name sorted apart from its ID ("Zoe" is C_ADAM) still goes with its own ID.
const CANDIDATES = [
  { zone: 'zone_entry', label: 'Tiled entryway inside the flat', people: ['Mina', 'Zoe'], entities: ['C_ADAM', 'C_MINA'],
    members: [{ entityId: 'C_ADAM', name: 'Zoe' }, { entityId: 'C_MINA', name: 'Mina' }] },
  { zone: 'zone_hallway', label: 'Building corridor outside the door', people: ['Jun'], entities: ['C_JUN'],
    members: [{ entityId: 'C_JUN', name: 'Jun' }] },
];

const direction = (extra: Partial<Rc3Direction> = {}) =>
  ({
    id: 'd1',
    runId: 'r1',
    status: 'ready',
    direction: { shots: [{ shot_id: 'S03_SH07', scene_id: 'SC003' }, { shot_id: 'S03_SH02', scene_id: 'SC003' }] },
    checkErrors: ['FACT:FACT_VIEWPOINT_MISSING:S03_SH07', 'FACT:FACT_DOOR_CONFLICT:S03_SH02'],
    directionDigest: 'dd',
    sceneGraphDigest: 'dd',
    issues: [],
    unused: [],
    unlinked: [],
    factCheck: {
      schema: 'rc4.direction_facts.v1',
      directionDigest: 'dd',
      status: 'hold',
      blocking: [
        { shotId: 'S03_SH07', code: 'FACT_VIEWPOINT_MISSING', step: 'step4', subject: 'S03_SH07:viewpoint',
          message: 'In S03_SH07 people stand on both sides of a door.', candidates: CANDIDATES },
        { shotId: 'S03_SH02', code: 'FACT_DOOR_CONFLICT', step: 'step4', subject: 'S03_SH02:door_material',
          message: 'The Direction makes the front door of S03_SH02 metal, but the approved place makes it wood.' },
      ],
    },
    ...extra,
  }) as unknown as Rc3Direction;

function show(d: Rc3Direction) {
  return render(
    <LanguageProvider>
      <DirectionReview
        projectId="p1"
        run={{ id: 'r1' } as Rc3Run}
        direction={d}
        editable={false}
        scriptCurrent
        changedSheets={[]}
        beatTexts={{}}
        nameOf={(id) => id}
        onOpenShot={() => undefined}
        onOpenStaging={() => undefined}
        findings={[]}
      />
    </LanguageProvider>,
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('the fact check codes', () => {
  it('has plain words in Korean and English for every code that blocks at Step 4, and none can be approved over', () => {
    const backend = fs.readFileSync(path.join(process.cwd(), 'mithril-backend/app/core/rc4_direction_facts.py'), 'utf8');
    const gate = fs.readFileSync(path.join(process.cwd(), 'mithril-backend/app/core/rc4_fact_gate.py'), 'utf8');
    const block = backend.slice(backend.indexOf('BLOCKING = frozenset({'), backend.indexOf('})', backend.indexOf('BLOCKING')));
    const names = [...block.matchAll(/gate\.([A-Z_]+)/g)].map((m) => m[1]);
    const codes = names.map((name) => gate.match(new RegExp(`^${name} = "([A-Z_]+)"`, 'm'))?.[1]);
    expect(codes.length).toBeGreaterThan(5);
    for (const code of [...codes, 'FACT_SOURCE_UNAVAILABLE']) {
      const [item] = checkItems(direction({ checkErrors: [`FACT:${code}:S03_SH07`] }));
      expect([code, item.severity, item.shotId, canOverride(`FACT:${code}:S03_SH07`)]).toEqual([code, 'blocker', 'S03_SH07', false]);
      expect(item.words.title).not.toBe('rc3_review_other_title');
      for (const key of [item.words.title, item.words.why, item.words.action] as TranslationKey[])
        for (const language of ['ko', 'en'] as const) expect(translate(key, language)).not.toMatch(/^rc[34]_|^$/);
    }
  });

  it('a direction with a fact finding needs a fix, not a reason', () => {
    expect(readiness({ direction: direction(), approved: false, current: true, warnings: 0, strict: true })).toBe('needs_fix');
  });
});

describe('approval and the camera sides', () => {
  it('an approval made with other camera sides no longer counts, and a fact refusal says so plainly', async () => {
    const { isRc3DirectionApproved } = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>('../../services/firestore/rc3Runs');
    const { approvalRefusalText } = await import('../utils/directionReading');
    const approved = direction({ approval: { directionDigest: 'dd', viewpointsDigest: 'v1' } as Rc3Direction['approval'], viewpointsDigest: 'v1' });
    expect(isRc3DirectionApproved(approved)).toBe(true);
    expect(isRc3DirectionApproved({ ...approved, viewpointsDigest: 'v2' })).toBe(false);
    expect(isRc3DirectionApproved({ ...approved, viewpointsDigest: null, approval: { ...approved.approval!, viewpointsDigest: undefined } })).toBe(true);
    const t = (key: TranslationKey) => translate(key, 'en');
    expect(approvalRefusalText(t, 'direction_contradicts_facts', 1)).toBe(translate('rc4_fact_approve_refused', 'en'));
    expect(approvalRefusalText(t, 'facts_unreadable', 1)).toBe(translate('rc4_fact_unchecked_title', 'en'));
  });
});

describe('choosing where the camera stands', () => {
  it('offers each side with who stands there and each person\'s point of view, and sends the choice', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ viewpoints: {} }) });
    show(direction());
    expect(screen.getByTestId('viewpoint-choice')).toBeTruthy();
    for (const stand of ['zone_entry', 'zone_hallway', 'C_MINA', 'C_JUN', 'C_ADAM']) expect(screen.getByTestId(`viewpoint-${stand}`)).toBeTruthy();
    expect(screen.getByTestId('viewpoint-zone_entry').textContent).toContain('Mina');
    expect(screen.getByTestId('viewpoint-C_ADAM').textContent).toContain('Zoe');
    expect(screen.getByTestId('viewpoint-C_MINA').textContent).toContain('Mina');
    fireEvent.click(screen.getByTestId('viewpoint-C_MINA'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-direction/orchestrator/viewpoint');
    expect(JSON.parse(init.body)).toEqual({ projectId: 'p1', runId: 'r1', directionId: 'd1', baseDigest: 'dd', shotId: 'S03_SH07', stand: 'C_MINA' });
    await screen.findByRole('status');
  });

  it('says a refusal in its own words (never the server\'s IDs) and offers no choice on a row not about the camera', async () => {
    fetchMock.mockResolvedValue({ ok: false, json: async () => ({ error: "'zone_x' is no zone of S03_SH07", code: 'viewpoint_unknown' }) });
    show(direction());
    expect(screen.getAllByTestId('viewpoint-choice')).toHaveLength(1);
    fireEvent.click(screen.getByTestId('viewpoint-zone_hallway'));
    const alert = (await screen.findByRole('alert')).textContent ?? '';
    expect(alert).not.toContain('zone_x');
    expect([translate('rc4_fact_viewpoint_unknown_title', 'ko'), translate('rc4_fact_viewpoint_unknown_title', 'en')]).toContain(alert);
  });

  it('offers the choice for a point of view the staging contradicts, too', () => {
    const conflict = direction({
      checkErrors: ['FACT:FACT_VIEWPOINT_CONFLICT:S03_SH07'],
      factCheck: { schema: 'rc4.direction_facts.v1', directionDigest: 'dd', status: 'hold', blocking: [
        { shotId: 'S03_SH07', code: 'FACT_VIEWPOINT_CONFLICT', step: 'step4', subject: 'S03_SH07:viewpoint', message: 'm',
          candidates: [CANDIDATES[0]] }] },
    } as Partial<Rc3Direction>);
    show(conflict);
    expect(screen.getByTestId('viewpoint-C_MINA')).toBeTruthy();
  });

  it('offers nothing without the stored candidates', () => {
    show(direction({ factCheck: null }));
    expect(screen.queryByTestId('viewpoint-choice')).toBeNull();
  });
});

// 12-17 (real-output proof): a direction the model sent to review with only errors an approval clears with a reason
// (here the shot count, SHOT_BUDGET) offers to go on with a reason; one with any other error still says fix it first.
describe('going on past a review (12-17)', () => {
  beforeEach(() => vi.stubEnv('NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED', 'true'));
  afterEach(() => vi.unstubAllEnvs());

  it('offers to continue with a reason when every error can be approved with one', () => {
    show(direction({ status: 'review', checkErrors: ['SHOT_BUDGET'], factCheck: undefined }));
    expect(screen.getByTestId('direction-review-open')).toBeTruthy();
    expect(screen.queryByTestId('direction-review-unavailable')).toBeNull();
  });

  it('still asks to fix first when an error cannot be approved with a reason', () => {
    show(direction({ status: 'review', checkErrors: ['SHOT_BUDGET', 'ACTING_SCOPE'], factCheck: undefined }));
    expect(screen.queryByTestId('direction-review-open')).toBeNull();
    expect(screen.getByTestId('direction-review-unavailable').textContent).toContain('1');
  });
});

describe('one truth per shot', () => {
  it('names the person and the thing, and how many pictures it is in', () => {
    show(direction({
      checkErrors: ['AGREE:ITEM_NO_CARD:S03_SH02', 'AGREE:DOOR_STATE:S03_SH07'],
      factCheck: null,
      shotAgreement: { open: [
        { code: 'ITEM_NO_CARD', shotId: 'S03_SH02', who: 'Mina', what: 'brown satchel', shots: ['S03_SH02', 'S03_SH07'] },
        { code: 'DOOR_STATE', shotId: 'S03_SH07', what: 'open -> closed' },
      ] },
    } as Partial<Rc3Direction>));
    expect(document.body.textContent).toContain('Mina: brown satchel');
    expect(document.body.textContent).toContain(translate('rc4_agree_in_shots', 'ko').replace('{n}', '2'));
    expect(document.body.textContent).toContain(translate('rc4_agree_door_title', 'ko'));
  });
});
