// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3StoryboardFrame } from '../../services/firestore/types';
import { ApprovedPictureHeld, ApprovedPictureLine, approvedPictureError } from './ApprovedPictureLine';
import { StoryboardEditErrors, StoryboardFrameEditor, type Rc3StoryboardEditApi } from './StoryboardFrameEditor';

afterEach(cleanup);
const show = (ui: ReactNode) => render(<LanguageProvider>{ui}</LanguageProvider>);
const ko = (key: TranslationKey) => translate(key, 'ko');

describe('a picture against the positions approved in Step 4', () => {
  it('names who and which door would be wrong, once each, and opens the Direction step', () => {
    const go = vi.fn();
    show(
      <ApprovedPictureHeld
        shotId="S1"
        onGoToDirection={go}
        picture={{
          status: 'held',
          found: [
            { code: 'person_missing', hold: true, whoName: 'Mina' },
            { code: 'person_missing', hold: true, whoName: 'Mina' },
            { code: 'door_state', hold: true, doorName: 'Kitchen door', approved: 'closed', planned: 'open' },
            { code: 'one_step_aside', hold: false, whoName: 'Joon', approved: 'left', planned: 'center' },
          ],
        }}
      />
    );
    const list = screen.getByTestId('frame-approved-found-S1');
    expect(list.querySelectorAll('li')).toHaveLength(2);
    expect(list.textContent).toContain('Mina');
    expect(list.textContent).toContain(
      interpolate(ko('rc4_picture_found_door'), { door: 'Kitchen door', approved: ko('rc4_positions_door_closed'), planned: ko('rc4_positions_door_open') })
    );
    expect(list.textContent).not.toContain('Joon');
    fireEvent.click(screen.getByRole('button', { name: ko('rc3_step_go_direction') }));
    expect(go).toHaveBeenCalledOnce();
  });

  it('sends nobody to correct positions that are right', () => {
    show(<ApprovedPictureHeld shotId="S1" picture={{ status: 'held', found: [{ code: 'not_shown', hold: true, whoName: '' }] }} />);
    const held = screen.getByTestId('frame-approved-held-S1').textContent;
    expect(held).toContain(ko('rc4_picture_held_camera'));
    expect(held).toContain(interpolate(ko('rc4_picture_found_not_shown'), { who: ko('rc4_picture_somebody') }));
    expect(held).not.toContain(ko('rc4_picture_held_next'));
    expect(approvedPictureError('APPROVED_POSITIONS_FAULT: a fault')).toBe('rc4_picture_fault');
    expect(approvedPictureError('APPROVED_POSITIONS: Mina would')).toBe('rc4_picture_held');
    expect(approvedPictureError('FACT_GATE_HOLD')).toBeNull();
  });

  it('says of a drawn picture that it was not compared, and why', () => {
    show(<ApprovedPictureLine shotId="S1" imageKey="a" picture={{ status: 'not_used', why: 'no_position_data', imageKey: 'a' }} />);
    const line = screen.getByTestId('frame-approved-S1');
    expect(line.textContent).toContain(ko('rc4_picture_not_used'));
    expect(line.textContent).toContain(ko('rc4_picture_not_used_no_data'));
  });

  it('says of a picture of a place without a plan that it was asked for as approved, only not checked beforehand', () => {
    show(<ApprovedPictureLine shotId="S1" imageKey="a" picture={{ status: 'not_used', why: 'no_place_plan', imageKey: 'a' }} />);
    expect(screen.getByTestId('frame-approved-S1').textContent?.trim()).toBe(ko('rc4_picture_not_used_no_plan'));
  });

  it('shows the small differences of a picture asked for as approved', () => {
    show(<ApprovedPictureLine shotId="S1" imageKey="a" picture={{ status: 'as_approved', imageKey: 'a', found: [{ code: 'one_step_aside', hold: false, whoName: 'Joon', approved: 'left', planned: 'center' }] }} />);
    expect(screen.getByTestId('frame-approved-S1').textContent).toContain(
      interpolate(ko('rc4_picture_found_aside'), { who: 'Joon', approved: ko('rc3_stage_screen_left'), planned: ko('rc4_picture_center') })
    );
  });

  it.each(['thing_left_out', 'thing_alone'] as const)('names the thing and who belongs to it: %s', (code) => {
    show(<ApprovedPictureLine shotId="S1" imageKey="a" picture={{ status: 'as_approved', imageKey: 'a', found: [{ code, hold: false, whoName: 'Joon', thingName: 'Fallen shelf' }] }} />);
    expect(screen.getByTestId('frame-approved-S1').textContent).toContain(interpolate(ko(`rc4_picture_found_${code}`), { who: 'Joon', thing: 'Fallen shelf' }));
  });

  it('says nothing of an earlier picture or of one never compared', () => {
    const { container } = show(
      <>
        <ApprovedPictureLine shotId="S1" imageKey="b" picture={{ status: 'as_approved', imageKey: 'a' }} />
        <ApprovedPictureLine shotId="S1" imageKey="b" picture={undefined} />
      </>
    );
    expect(container.textContent).toBe('');
  });
});

describe('changing a sentence of a picture whose positions are approved', () => {
  const frame = { shot_id: 'S1', start_state: 'Mina waits.', visual_instruction: 'Soft light.', asset_ids: [] } as unknown as Rc3StoryboardFrame;
  const api = (more: Partial<Rc3StoryboardEditApi>) =>
    ({ save: vi.fn().mockResolvedValue({ success: true }), clearError: vi.fn(), pending: false, errorCodes: [], errorShotId: null, conflict: false, ...more }) as unknown as Rc3StoryboardEditApi;

  it('saves without a question until the server asks one', () => {
    const edit = api({});
    show(<StoryboardFrameEditor frame={frame} edit={edit} onClose={() => {}} />);
    expect(screen.queryByTestId('edit-moves-S1')).toBeNull();
    fireEvent.change(screen.getByLabelText(ko('rc3_storyboard_frame_start_state')), { target: { value: 'Mina smiles.' } });
    fireEvent.click(screen.getByRole('button', { name: ko('rc3_storyboard_edit_save') }));
    expect(edit.save).toHaveBeenCalledWith('S1', { start_state: 'Mina smiles.' }, undefined);
  });

  it('asks whether somebody or a door moves: no saves, yes goes to the Direction step', () => {
    const edit = api({ errorCodes: ['positions_asked'], errorShotId: 'S1' });
    const go = vi.fn();
    show(
      <>
        <StoryboardFrameEditor frame={frame} edit={edit} onClose={() => {}} onGoToDirection={go} />
        <StoryboardEditErrors edit={edit} shotId="S1" />
      </>
    );
    expect(document.activeElement).toBe(screen.getByTestId('edit-moves-S1')); // brought to the person, not left below the form
    expect(screen.queryByRole('alert')).toBeNull();
    fireEvent.change(screen.getByLabelText(ko('rc3_storyboard_frame_start_state')), { target: { value: 'Mina smiles.' } });
    fireEvent.click(screen.getByRole('button', { name: ko('rc4_edit_moves_yes') }));
    expect(go).toHaveBeenCalledOnce();
    expect(edit.save).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: ko('rc4_edit_moves_no') }));
    expect(edit.save).toHaveBeenCalledWith('S1', { start_state: 'Mina smiles.' }, undefined, true);
  });
});
