// @vitest-environment jsdom
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Run } from '../../services/firestore/types';
import { invalidateProjectRooms } from '../hooks/useProjectRooms';
import { forgetStageRooms } from '../hooks/useStageRoom';
import { useStage } from '../hooks/useStage';
import { LAYOUT, ROOM_ENTRY, character, event, sceneEntry, stagedShot } from '../utils/stageFixture';
import { shotLabel } from '../utils/shotLabels';
import { StageBoard } from './StageBoard';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const fetchMock = vi.fn();

const direction = (graphs: Record<string, unknown>) =>
  ({ id: 'd1', runId: 'r1', directionDigest: 'dd', sceneGraphDigest: 'dd', sceneGraphs: graphs, direction: { shots: [] } }) as unknown as Rc3Direction;
const run = {
  id: 'r1',
  script: { scenes: [{ scene_id: 'S01_DOOR', location_ref: 'L_ROOM' }, { scene_id: 'S02_HALL', location_ref: 'L_HALL' }] },
} as unknown as Rc3Run;
const backgrounds = [{ id: 'bg1', matchedLocationId: 'L_ROOM' }];
const LABELS = { C_ANA: 'Ana', C_BO: 'Bo' };

function Board({ graphs, opened }: { graphs: Record<string, unknown>; opened?: (id: string) => void }) {
  const [open, setOpen] = useState<string | null>(null);
  const [doc] = useState(() => direction(graphs));
  const stage = useStage(doc, run, 'p1', backgrounds, LABELS);
  if (!stage) return <p>none</p>;
  return (
    <StageBoard
      stage={stage}
      openShotId={open}
      onOpenShot={(id) => {
        setOpen(id);
        opened?.(id);
      }}
    />
  );
}
const show = (graphs: Record<string, unknown>, opened?: (id: string) => void) =>
  render(
    <LanguageProvider>
      <Board graphs={graphs} opened={opened} />
    </LanguageProvider>
  );

const json = (body: unknown, status = 200) => ({ ok: status < 400, status, json: async () => body, text: async () => JSON.stringify(body) });

beforeEach(() => {
  invalidateProjectRooms();
  forgetStageRooms();
  fetchMock.mockReset().mockImplementation(async () => json({ error: 'not found', code: 'not_found' }, 404));
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

describe('StageBoard', () => {
  const graphs = () => ({
    // Stored out of order: the page shows the script's order.
    S02_HALL: sceneEntry({ shots: [stagedShot('S02_SH01')] }),
    S01_DOOR: sceneEntry({
      shots: [
        stagedShot('S01_SH01', { events: [event('move', { to: 'z_hall' })] }),
        stagedShot('S01_SH02', { in_frame: [{ entity_id: 'C_ANA', screen: 'right', depth: 'fore' }] }),
        stagedShot('S01_SH03', { in_frame: [{ entity_id: 'C_ANA', screen: 'left', depth: 'fore' }] }),
      ],
    }),
  });

  it('shows scenes in script order and opens one with its first shot', () => {
    const opened = vi.fn();
    show(graphs(), opened);
    const buttons = screen.getAllByTestId(/^stage-scene-/);
    expect(buttons.map((b) => b.dataset.testid)).toEqual(['stage-scene-S01_DOOR', 'stage-scene-S02_HALL']);
    expect(buttons[0].getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(buttons[1]);
    expect(opened).toHaveBeenCalledWith('S02_SH01');
    expect(screen.getByTestId('stage-shot-S02_SH01')).toBeTruthy();
  });

  it('draws who is where, the move a shot makes, and after it on request', () => {
    show(graphs());
    const map = screen.getByTestId('stage-map-S01_SH01');
    expect(map.getAttribute('aria-label')).toContain('Ana: the room');
    expect(map.querySelector('[data-move="C_ANA"]')).toBeTruthy();
    expect(map.querySelector('[data-actor="C_ANA"]')).toBeTruthy();
    expect(map.querySelector('[data-facing="C_ANA"]')).toBeTruthy(); // she faces Bo, who has a place
    fireEvent.click(within(screen.getByTestId('stage-shot-S01_SH01')).getByText(t('rc3_stage_moment_end')));
    const after = screen.getByTestId('stage-map-S01_SH01');
    expect(after.getAttribute('aria-label')).toContain('Ana: the hall');
    expect(after.querySelector('[data-move]')).toBeNull();
    expect(screen.getByTestId('stage-cast-C_ANA').dataset.changed).toBe('zone');
  });

  it('keeps the side of the picture apart from the place in the room', () => {
    show(graphs());
    fireEvent.click(within(screen.getByTestId('stage-scrubber')).getByRole('button', { name: shotLabel(t, 'S01_SH02') }));
    const frame = screen.getByTestId('stage-frame-S01_SH02');
    expect(frame.querySelector('[data-frame="C_ANA"]')?.getAttribute('data-screen')).toBe('right');
    const cast = screen.getByTestId('stage-cast-C_ANA');
    expect(cast.textContent).toContain(interpolate(t('rc3_stage_on_screen'), { side: t('rc3_stage_screen_right'), depth: t('rc3_stage_depth_fore') }));
    expect(cast.textContent).toContain('the hall');
    expect(screen.getByTestId('stage-cast-C_BO').textContent).toContain(t('rc3_stage_off_screen'));
  });

  it('marks what changed since the shot before, and a side flip nothing explains', () => {
    show(graphs());
    const scrubber = within(screen.getByTestId('stage-scrubber'));
    fireEvent.click(scrubber.getByRole('button', { name: t('rc3_stage_next') }));
    const cast = screen.getByTestId('stage-cast-C_ANA');
    expect(cast.dataset.changed).toBe('zone');
    expect(cast.textContent).toContain(interpolate(t('rc3_stage_was_previous'), { value: 'the room' }));
    fireEvent.click(scrubber.getByRole('button', { name: t('rc3_stage_next') }));
    expect(screen.getByTestId('stage-findings-S01_SH03').textContent).toContain('Ana');
    expect((scrubber.getByRole('button', { name: t('rc3_stage_next') }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(screen.getByTestId('stage-previous')).getByText(shotLabel(t, 'S01_SH02'))).toBeTruthy();
  });

  it('lists every shot of the scene in one table and opens a shot from it', () => {
    const opened = vi.fn();
    show(graphs(), opened);
    const table = within(screen.getByTestId('stage-continuity')).getByRole('table');
    expect(within(table).getAllByRole('columnheader')).toHaveLength(4);
    expect(table.querySelectorAll('td[data-changed="zone"]')).toHaveLength(1);
    fireEvent.click(within(table).getByRole('button', { name: '1-3' }));
    expect(opened).toHaveBeenCalledWith('S01_SH03');
  });

  it('says what is not in the data instead of filling it in', () => {
    show({ S01_DOOR: sceneEntry({ characters: [character('C_ANA', { zone: null })], shots: [stagedShot('S01_SH01', { camera: { size: 'MS', angle: 'eye', move: 'static', toward: '' } })] }) });
    expect(screen.getByTestId('stage-unplaced').textContent).toContain('Ana');
    expect(screen.getByTestId('stage-map-S01_SH01').querySelector('[data-actor]')).toBeNull();
    const panel = screen.getByTestId('stage-shot-S01_SH01');
    expect(panel.textContent).toContain(t('rc3_stage_not_in_data')); // where the camera stands
    expect(screen.getByTestId('stage-cast-C_ANA').textContent).toContain(t('rc3_stage_unspecified'));
    for (const key of ['rc3_stage_gap_camera', 'rc3_stage_gap_zone', 'rc3_stage_gap_facing', 'rc3_stage_gap_toward', 'rc3_stage_gap_plan'] as const)
      expect(screen.getByTestId('stage-gaps-S01_SH01').textContent).toContain(t(key));
    expect(screen.getByTestId('stage-map-note').textContent).toBe(t('rc3_stage_map_note_areas'));
  });

  it('reads the approved room of a place, read only, and then draws its walls', async () => {
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).includes('/project-rooms'))
        return json({ projectId: 'p1', roots: [], rooms: [{ backgroundId: 'bg1', root: 'projects/p1', envId: 'e', roomId: 'room', state: 'approved' }] });
      return json({
        room: { approval: { state: 'approved' } },
        currentVersion: {
          version: 3,
          zones: LAYOUT.zones.map((z) => ({ zoneId: z.id, label: z.label, wall: z.wall, anchors: z.anchors })),
          objects: LAYOUT.objects.map((o) => ({ objectId: o.id, name: o.label, against: o.wall, order: o.order })),
        },
      });
    });
    show({ S01_DOOR: ROOM_ENTRY() });
    await waitFor(() => expect(screen.getByTestId('stage-map-S01_SH01').getAttribute('data-plan')).toBe('room'));
    expect(screen.getByTestId('stage-map-note').textContent).toBe(interpolate(t('rc3_stage_map_note_room'), { version: '3' }));
    const map = screen.getByTestId('stage-map-S01_SH01');
    expect(map.querySelector('[data-object="obj_bed"]')).toBeTruthy();
    expect(map.querySelector('[data-door="obj_door"]')?.getAttribute('data-state')).toBe('closed');
    expect(map.querySelector('[data-zone="ext_z_door"]')).toBeTruthy();
    expect(map.querySelector('[data-facing="C_ANA"]')).toBeNull(); // "up" is not a place
    for (const [, init] of fetchMock.mock.calls) expect((init as RequestInit | undefined)?.method ?? 'GET').toBe('GET');
  });

  it('is nothing for a direction that was never staged', () => {
    show({});
    expect(screen.getByText('none')).toBeTruthy();
  });
});
