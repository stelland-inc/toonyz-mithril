import { describe, expect, it } from 'vitest';

import type { Rc3BibleRoomReview } from '@/lib/rc3/rc3Bible';
import {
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
