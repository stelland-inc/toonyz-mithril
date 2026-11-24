import { describe, expect, it } from 'vitest';
import {
  autoLinkedAssetIds,
  dialogueBeatIds,
  isRc3DirectionEditable,
  laterShotsInScene,
  sceneNeighbours,
  sheetChangeLabel,
  sheetDisplayNames,
} from './direction';
import type { Rc3Direction, Rc3Run, Rc3Shot, Rc3Storyboard } from '../../services/firestore/types';

const shot = (assetIds: string[]): Rc3Shot => ({
  shot_id: 'SH1',
  scene_id: 'SC1',
  primary_beat_ids: ['B1'],
  purpose: 'p',
  entry_state: 'e',
  exit_state: 'x',
  camera_movement: 'locked',
  focus: 'f',
  composition: 'c',
  acting: [],
  audio_intent: 'a',
  asset_ids: assetIds,
});

const direction = (overrides: Partial<Rc3Direction> = {}) =>
  ({
    id: 'd',
    status: 'ready',
    direction: { shots: [shot(['A1', 'A2'])] },
    directionDigest: 'dd',
    checkErrors: [],
    scriptDigest: 's0',
    ...overrides,
  }) as unknown as Rc3Direction;

const run = (scriptDigest = 's0') => ({ views: { scriptDigest } }) as unknown as Rc3Run;
const storyboard = (status: string) => ({ status }) as unknown as Rc3Storyboard;

describe('autoLinkedAssetIds', () => {
  it('reads the frozen model copy when the direction was edited', () => {
    const d = direction({
      direction: { shots: [shot(['A3'])] },
      modelDirection: { shots: [shot(['A1', 'A2'])] },
    });
    expect(autoLinkedAssetIds(d, 'SH1')).toEqual(['A1', 'A2']);
  });

  it('falls back to the live direction, and to empty for an unknown shot', () => {
    expect(autoLinkedAssetIds(direction(), 'SH1')).toEqual(['A1', 'A2']);
    expect(autoLinkedAssetIds(direction(), 'SH9')).toEqual([]);
    expect(autoLinkedAssetIds(direction({ direction: null }), 'SH1')).toEqual([]);
  });
});

const sheetPin = {
  assetSources: { 'CHAR:A': { sheetType: 'prop', docId: 'p1', name: 'A', imageRef: 'x' } },
  sheetPin: { 'CHAR:A': { description: 'tall', drawnAt: null } },
} as const;
const sheetDocs = (description: string, loaded = true) => ({
  props: [{ id: 'p1', description }],
  backgrounds: [],
  loaded,
});


// #1024: a sheet drawn after the direction ran, for something it listed as missing.
const newSheetDirection = {
  assetSources: {},
  sheetPin: {},
  missing: { characters: ['C_NEW'], locations: [], items: [] },
} as const;
const newSheetDocs = (loaded = true) => ({
  props: [{ id: 'p9', category: 'character', name: 'C_NEW', designSheetImageRef: 'https://cdn/c.png' }],
  backgrounds: [],
  loaded,
});

describe('sheetChangeLabel (#1024)', () => {
  const sources = { 'CHAR:A': { sheetType: 'prop', docId: 'p1', name: 'Narin', imageRef: 'x' } } as never;
  it('uses the sheet name when the direction used the sheet', () => {
    expect(sheetChangeLabel('CHAR:A', sources)).toBe('Narin');
  });
  it('falls back to the ref with its prefix removed', () => {
    expect(sheetChangeLabel('CHAR:C_NEW', sources)).toBe('C_NEW');
    expect(sheetChangeLabel('ITEM:I_ORB', undefined)).toBe('I_ORB');
    expect(sheetChangeLabel('BG:L_HALL', sources)).toBe('L_HALL');
    expect(sheetChangeLabel('plain', sources)).toBe('plain');
  });
});

describe('isRc3DirectionEditable', () => {
  it('is false once a sheet appeared for a missing entity, and open while docs are loading (#1024)', () => {
    const d = direction(newSheetDirection as unknown as Partial<Rc3Direction>);
    expect(isRc3DirectionEditable(d, run(), [], newSheetDocs() as never)).toBe(false);
    expect(isRc3DirectionEditable(d, run(), [], newSheetDocs(false) as never)).toBe(true);
    expect(isRc3DirectionEditable(d, run(), [], { props: [], backgrounds: [], loaded: true } as never)).toBe(true);
  });

  it('is true for a ready, clean, current direction with no running storyboard', () => {
    expect(isRc3DirectionEditable(direction(), run(), [storyboard('ready')])).toBe(true);
  });

  it.each([
    ['not ready', direction({ status: 'review' })],
    ['failed', direction({ status: 'failed' })],
    ['no direction', direction({ direction: null })],
    ['failing checks', direction({ checkErrors: ['SCHEMA:x'] })],
  ])('is false when %s', (_name, d) => {
    expect(isRc3DirectionEditable(d, run(), [])).toBe(false);
  });

  it('is false once a pinned sheet changed, and open while sheet docs are absent or loading (#1000)', () => {
    const pinned = direction(sheetPin as unknown as Partial<Rc3Direction>);
    expect(isRc3DirectionEditable(pinned, run(), [], sheetDocs('short') as never)).toBe(false);
    expect(isRc3DirectionEditable(pinned, run(), [], sheetDocs('tall') as never)).toBe(true);
    expect(isRc3DirectionEditable(pinned, run(), [], sheetDocs('short', false) as never)).toBe(true);
    expect(isRc3DirectionEditable(pinned, run(), [])).toBe(true);
  });

  it('is false when stale against the script, or a storyboard is running', () => {
    expect(isRc3DirectionEditable(direction(), run('s1'), [])).toBe(false);
    expect(isRc3DirectionEditable(direction(), run(), [storyboard('running')])).toBe(false);
  });
});

describe('dialogueBeatIds (#1009)', () => {
  it('collects only beats of kind dialogue and tolerates a script of the wrong shape', () => {
    const script = {
      scenes: [
        {
          beats: [
            { beat_id: 'B1', kind: 'action', text: 'a' },
            { beat_id: 'B2', kind: 'dialogue', text: 'b' },
          ],
        },
        { beats: 'nope' },
        null,
      ],
    } as unknown as Rc3Run['script'];
    expect([...dialogueBeatIds(script)]).toEqual(['B2']);
    expect(dialogueBeatIds(null).size).toBe(0);
  });
});

describe('laterShotsInScene (rc3-redraws-run-out-of-order)', () => {
  const direction = {
    direction: {
      shots: [
        { shot_id: 'SH006', scene_id: 'S02' },
        { shot_id: 'SH007', scene_id: 'S02' },
        { shot_id: 'SH008', scene_id: 'S02' },
        { shot_id: 'SH010', scene_id: 'S03' },
      ],
    },
  } as unknown as Rc3Direction;

  it('lists the shots after this one until the scene ends', () => {
    expect(laterShotsInScene(direction, 'SH006')).toEqual(['SH007', 'SH008']);
    expect(laterShotsInScene(direction, 'SH008')).toEqual([]);
    expect(laterShotsInScene(direction, 'SH010')).toEqual([]);
    expect(laterShotsInScene(direction, 'nope')).toEqual([]);
    expect(laterShotsInScene({ direction: null } as unknown as Rc3Direction, 'SH006')).toEqual([]);
  });

  it('gives the shots right before and after this one in its scene (R-2)', () => {
    expect(sceneNeighbours(direction, 'SH007')).toEqual(['SH006', 'SH008']);
    expect(sceneNeighbours(direction, 'SH006')).toEqual(['SH007']);
    expect(sceneNeighbours(direction, 'SH008')).toEqual(['SH007']); // SH010 opens the next scene
    expect(sceneNeighbours(direction, 'SH010')).toEqual([]);
    expect(sceneNeighbours(direction, 'nope')).toEqual([]);
    expect(sceneNeighbours({ direction: null } as unknown as Rc3Direction, 'SH007')).toEqual([]);
  });
});

describe('sheetDisplayNames (S3-007 R-M1, R-M3)', () => {
  const labels = { C_MINA: 'Mina', L_CAFE: 'Corner cafe', I_ORB: 'Glass orb' };

  it('names each changed sheet by the story, never by its asset or entity id', () => {
    expect(sheetDisplayNames(['CHAR:C_MINA', 'BG:L_CAFE', 'ITEM:I_ORB'], labels)).toBe('Mina, Corner cafe, Glass orb');
  });

  it('spells out an entity the story does not name, and says each name once', () => {
    expect(sheetDisplayNames(['CHAR:C_BAEK_EUNHO', 'CHAR:C_MINA', 'CHAR:C_MINA'], labels)).toBe('Baek Eunho, Mina');
    expect(sheetDisplayNames([], labels)).toBe('');
  });
});
