import { describe, expect, it } from 'vitest';

import { interpolate, TRANSLATIONS } from '@/lib/i18n';
import type { Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import {
  CHECK_REASON_KEYS,
  checkReason,
  checklistComplete,
  checklistPayload,
  checklistProblems,
  errorKey,
  openChecks,
  roomForBackground,
  roomName,
  summarize,
  visibleActions,
} from './roomReview';

const review = (patch: Partial<Rc3BibleRoomReview> = {}): Rc3BibleRoomReview =>
  ({
    root: 'series/S1', envId: 'e', roomId: 'r', ownerId: 'u1', canDecide: true, decisionVersion: 2, frozen: false,
    allowedActions: ['select_master', 'approve', 'revert'],
    room: { roomId: 'r', currentVersion: 2, approval: { state: 'draft' }, masterSelection: { state: 'selected', group: 'A' } },
    currentVersion: { version: 2 }, pendingVersion: null, views: [], decisions: [], evidence: {},
    checks: { current: [], pending: null }, reviewChecklist: null, approvedBeforeChecklist: false, impact: {},
    ...patch,
  }) as Rc3BibleRoomReview;

describe('room review view model (RC4 E2-3)', () => {
  it('picks the live binding of a background, never a deprecated one', () => {
    const rooms = [
      { backgroundId: 'bg1', root: 'series/S1', envId: 'e', roomId: 'r2', state: 'deprecated' },
      { backgroundId: 'bg1', root: 'series/S1', envId: 'e', roomId: 'r9' },
      { backgroundId: 'bg1', root: 'series/S1', envId: 'e', roomId: 'r1' },
      { backgroundId: 'bg2', root: 'series/S1', envId: 'e', roomId: 'r0' },
    ];
    expect(roomForBackground(rooms, 'bg1')?.roomId).toBe('r1');
    expect(roomForBackground(rooms, 'bg3')).toBeNull();
    expect(roomForBackground([rooms[0]], 'bg1')).toBeNull();
  });

  it('reads a Bible name in the reader language with English as the fallback', () => {
    expect(roomName({ ko: 'K', en: 'E' }, 'ko')).toBe('K');
    expect(roomName({ ko: 'K', en: 'E' }, 'ja')).toBe('E');
    expect(roomName('plain', 'ko')).toBe('plain');
    expect(roomName(null, 'ko')).toBe('');
  });

  it('summarizes the state the server gave', () => {
    const s = summarize(
      review({
        frozen: true,
        approvedBeforeChecklist: true,
        pendingVersion: { version: 3 },
        room: {
          roomId: 'r', approval: { state: 'approved' },
          masterSelection: { state: 'selected', group: 'A', recommendation: { group: 'A', status: 'accepted' } },
        },
      })
    );
    expect(s).toEqual({
      approved: true, activeVersion: 2, pendingVersion: 3, masterGroup: 'A',
      recommendation: { group: 'A', status: 'accepted' }, frozen: true, approvedBeforeChecklist: true,
    });
    expect(summarize(review({ room: { roomId: 'r', masterSelection: { state: 'pending', group: null } } })).masterGroup).toBeNull();
  });

  it('offers only the server-allowed actions, to the owner, never a frozen one or one the UI lacks', () => {
    expect(visibleActions(review())).toEqual(['select_master', 'approve', 'revert']);
    expect(visibleActions(review({ canDecide: false }))).toEqual([]);
    expect(visibleActions(review({ frozen: true, allowedActions: ['select_master', 'approve', 'approve_change', 'revert', 'reject_recommendation'] })))
      .toEqual(['reject_recommendation']);
    expect(visibleActions(review({ allowedActions: ['propose_change', 'recommend', 'approve_change'] }))).toEqual(['approve_change']);
  });

  it('checks the checklist like the server: five items, and a note for every issue', () => {
    expect(checklistProblems({})).toEqual({
      structure: 'missing', connectivity: 'missing', objects: 'missing', spatialConsistency: 'missing', views: 'missing',
    });
    const draft = {
      structure: { status: 'ok' as const, note: '' },
      connectivity: { status: 'ok' as const, note: '' },
      objects: { status: 'issue' as const, note: '  ' },
      spatialConsistency: { status: 'ok' as const, note: '' },
      views: { status: 'ok' as const, note: '' },
    };
    expect(checklistProblems(draft)).toEqual({ objects: 'note_required' });
    expect(checklistComplete(draft)).toBe(false);
    const fixed = { ...draft, objects: { status: 'issue' as const, note: ' desk on W ' } };
    expect(checklistComplete(fixed)).toBe(true);
    expect(checklistPayload(fixed)).toEqual({
      structure: 'ok', connectivity: 'ok', objects: { status: 'issue', note: 'desk on W' }, spatialConsistency: 'ok', views: 'ok',
    });
  });

  it('offers the E2-4 edit actions the server allows, never the draft edit on a frozen room', () => {
    const all = ['propose_objects', 'edit_draft_objects', 'withdraw_change'];
    expect(visibleActions(review({ allowedActions: all }))).toEqual(all);
    expect(visibleActions(review({ frozen: true, allowedActions: all }))).toEqual(['propose_objects', 'withdraw_change']);
    expect(visibleActions(review({ canDecide: false, allowedActions: all }))).toEqual([]);
    expect(errorKey('OBJECT_ANCHORS_ZONE')).toBe('rc3_bible_err_object_anchor');
    expect(errorKey('NO_CHANGE')).toBe('rc3_bible_err_no_change');
    expect(errorKey('STORY_CHANGE_NEEDS_LEDGER')).toBe('rc3_bible_err_change_kind');
  });

  it('finds open checks and maps refusal codes to messages', () => {
    expect(openChecks([{ code: 'A', status: 'open', reason: '' }, { code: 'B', status: 'not_computable', reason: 'r' }]).map((c) => c.code)).toEqual(['A']);
    expect(openChecks(null)).toEqual([]);
    expect(errorKey('CHECKLIST_INCOMPLETE')).toBe('rc3_bible_err_checklist');
    expect(errorKey('decision_conflict')).toBe('rc3_bible_conflict');
    expect(errorKey('ROOM_FROZEN')).toBe('rc3_bible_frozen_refused');
    expect(errorKey('NO_MASTER')).toBe('rc3_bible_err_state');
    expect(errorKey('something_new')).toBe('rc3_bible_err_generic');
    expect(errorKey(null)).toBe('rc3_bible_err_generic');
  });
});

// --- RC4 E2-4.2 (F4): approval-check reasons in the reader's language ---------------------------------------------

type ReasonKey = keyof typeof PARAMS;
// The backend's sentences byte for byte (mithril-backend/tests/test_rc3_bible_review.py REASONS; D2), and the six RC4
// E2-6 reasons of a computed ENV_VIEW_CONFLICT / ENV_OBJECT_UNSEEN (mithril-backend/app/core/rc3_bible_review.py).
const EN: Record<ReasonKey, string> = {
  conn_none: 'no room connections are recorded for this environment (connected rooms arrive in E5)',
  conn_unchecked: '2 room connection(s) are recorded, but their geometry is not checked before E5',
  overlap_unknown: "the room's shape and position are unknown: layouts carry no coordinates (E2-D6)",
  overlap_shape: 'the room has a rect shape, but room footprints are not compared before E5',
  view_unchecked: 'no view has been checked against the layout yet: view checks arrive in E2-6',
  object_unseen:
    'no view can be approved before E2-6, so whether an approved view shows each of the 5 essential object(s) is not known',
  view_conflict_open: '1 approved view(s) show an object of the layout fewer times than the layout has it',
  view_conflict_clear: 'every approved view (2) was checked against the layout and none disagrees with it',
  view_approved_unchecked: '1 approved view(s) have no check against the layout',
  object_unseen_open: '2 essential object(s) stand against a wall no approved view shows',
  object_unseen_clear: 'an approved view shows the wall of each of the 5 essential object(s)',
  object_unseen_no_wall:
    'every essential object against a wall is shown by an approved view, but 1 essential object(s) stand against no wall, so no view can be said to show them',
};
// D5 exactly as approved (A1 for overlap_shape; A2 and A3 not adopted), with the same values.
const KO: Record<ReasonKey, string> = {
  conn_none: '이 환경에는 기록된 방 연결이 없습니다 (연결된 방은 E5에서 다룹니다)',
  conn_unchecked: '방 연결 2개가 기록되어 있지만, 그 형태는 E5 전까지 점검하지 않습니다',
  overlap_unknown: '방의 모양과 위치를 알 수 없습니다. 레이아웃에는 좌표가 없습니다 (E2-D6)',
  overlap_shape: '방 모양(rect)은 기록되어 있지만, 방 바닥 영역은 E5 전까지 비교하지 않습니다',
  view_unchecked: '아직 레이아웃과 대조해 점검한 뷰가 없습니다. 뷰 점검은 E2-6에서 다룹니다',
  object_unseen: 'E2-6 전에는 뷰를 승인할 수 없으므로, 승인된 뷰가 필수 사물 5개를 각각 보여 주는지 알 수 없습니다',
  view_conflict_open: '승인된 뷰 1개가 레이아웃의 사물을 레이아웃보다 적게 보여 줍니다',
  view_conflict_clear: '승인된 뷰 2개를 모두 레이아웃과 대조했고, 어긋나는 뷰는 없습니다',
  view_approved_unchecked: '승인된 뷰 1개는 레이아웃과 대조한 점검이 없습니다',
  object_unseen_open: '필수 사물 2개가 승인된 뷰가 보여 주지 않는 벽에 있습니다',
  object_unseen_clear: '필수 사물 5개의 벽을 모두 승인된 뷰가 보여 줍니다',
  object_unseen_no_wall:
    '벽에 붙은 필수 사물은 모두 승인된 뷰가 보여 주지만, 필수 사물 1개는 어느 벽에도 붙어 있지 않아 뷰가 보여 준다고 말할 수 없습니다',
};
const PARAMS = {
  conn_none: {},
  conn_unchecked: { n: 2 },
  overlap_unknown: {},
  overlap_shape: { shape: 'rect' },
  view_unchecked: {},
  object_unseen: { n: 5 },
  view_conflict_open: { n: 1 },
  view_conflict_clear: { n: 2 },
  view_approved_unchecked: { n: 1 },
  object_unseen_open: { n: 2 },
  object_unseen_clear: { n: 5 },
  object_unseen_no_wall: { n: 1 },
};
const KEYS = Object.keys(PARAMS) as ReasonKey[];
const sent = (reasonKey: ReasonKey, patch: Record<string, unknown> = {}) => ({
  reason: EN[reasonKey],
  reasonKey,
  params: PARAMS[reasonKey] as Record<string, unknown>,
  ...patch,
});

describe('approval-check reasons (RC4 E2-4.2)', () => {
  it('maps exactly the backend reason ids (E2-1 and E2-6), each to its own row with Korean and English', () => {
    expect(Object.keys(CHECK_REASON_KEYS).sort()).toEqual([...KEYS].sort());
    for (const key of KEYS) {
      expect(CHECK_REASON_KEYS[key]).toBe(`rc3_bible_check_reason_${key}`);
      const row = TRANSLATIONS[CHECK_REASON_KEYS[key]] as unknown as Record<string, string>;
      expect(Object.keys(row).sort()).toEqual(['en', 'ko']);
    }
  });

  it('says each reason in Korean with its values, as approved', () => {
    for (const key of KEYS) expect(checkReason('ko', sent(key))).toBe(KO[key]);
    expect(checkReason('ko', sent('object_unseen', { params: { n: 0 }, reason: EN.object_unseen.replace('5', '0') }))).toBe(
      KO.object_unseen.replace('5개', '0개')
    );
    // the shape stays the raw value (D4)
    expect(checkReason('ko', sent('overlap_shape', { params: { shape: 'L' } }))).toBe(KO.overlap_shape.replace('(rect)', '(L)'));
  });

  it('keeps English exactly as the backend sent it, and its rows say the same words (D2)', () => {
    for (const key of KEYS) {
      expect(checkReason('en', sent(key))).toBe(EN[key]);
      const row = TRANSLATIONS[CHECK_REASON_KEYS[key]] as unknown as Record<string, string>;
      expect(interpolate(row.en, PARAMS[key])).toBe(EN[key]);
    }
    // a backend sentence is shown as sent, even if it no longer matches the row
    expect(checkReason('en', sent('conn_none', { reason: 'reworded by the backend' }))).toBe('reworded by the backend');
  });

  it('falls back to English for a language without its own row (D8)', () => {
    for (const key of KEYS) {
      expect(checkReason('ja', sent(key))).toBe(EN[key]);
      expect(checkReason('ar', sent(key))).toBe(EN[key]);
    }
  });

  it('shows the backend sentence when the key is missing, unknown or not its own', () => {
    expect(checkReason('ko', { reason: EN.conn_none })).toBe(EN.conn_none); // an older backend
    expect(checkReason('ko', sent('conn_none', { reasonKey: 'wall_uncovered' }))).toBe(EN.conn_none); // a future reason
    expect(checkReason('ko', sent('conn_none', { reasonKey: 'constructor' }))).toBe(EN.conn_none);
    expect(checkReason('ko', sent('conn_none', { reasonKey: 42 }))).toBe(EN.conn_none);
  });

  it('shows the backend sentence when a value is missing or not a string or finite number', () => {
    for (const params of [undefined, {}, { n: null }, { n: { value: 5 } }, { n: Number.NaN }, { n: [5] }, ['n', 5]]) {
      expect(checkReason('ko', sent('object_unseen', { params }))).toBe(EN.object_unseen);
    }
    expect(checkReason('ko', sent('overlap_shape', { params: { shape: '{n}' } }))).toBe(EN.overlap_shape); // left unfilled
  });

  it('when the backend sentence is empty, translates or falls back to the English row, and never shows a key', () => {
    expect(checkReason('ko', sent('view_unchecked', { reason: '' }))).toBe(KO.view_unchecked);
    expect(checkReason('en', sent('view_unchecked', { reason: '' }))).toBe(EN.view_unchecked);
    expect(checkReason('ja', sent('object_unseen', { reason: '' }))).toBe(EN.object_unseen);
    expect(checkReason('en', sent('object_unseen', { reason: '', params: {} }))).toBe(''); // nothing complete to show
    expect(checkReason('ko', { reason: '', reasonKey: 'unknown' })).toBe('');
    for (const language of ['ko', 'en', 'ja'] as const) {
      for (const key of KEYS) expect(checkReason(language, sent(key))).not.toMatch(/rc3_bible|\{[a-z]+\}/);
    }
  });
});
