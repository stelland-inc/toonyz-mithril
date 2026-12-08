// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { RoomWarningsLine } from './RoomWarningsLine';
import type { Rc3EnvTrace } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const show = (trace: Rc3EnvTrace | null | undefined) =>
  render(
    <LanguageProvider>
      <RoomWarningsLine trace={trace} testId="room" />
    </LanguageProvider>
  );

afterEach(cleanup);

describe('RoomWarningsLine (R0)', () => {
  it('says nothing for a draw made before R0 or with nothing to say', () => {
    show(undefined);
    expect(screen.queryByTestId('room')).toBeNull();
    show({ schema: 1, warnings: [], references: { max: 10, budget: 10, applied: true, sent: [], omitted: [] } });
    expect(screen.queryByTestId('room')).toBeNull();
  });

  it('puts each warning in plain words and counts the pictures left out', () => {
    show({
      schema: 1,
      warnings: ['STAGING_NOT_SENT', 'BACKGROUND_PEOPLE_CHECK_FAILED', 'SOMETHING_NEW'],
      references: { max: 10, budget: 9, applied: true, sent: [], omitted: [{ kind: 'crop_face' }, { kind: 'effect' }] },
    });
    const text = screen.getByTestId('room').textContent ?? '';
    expect(text).toContain(t('rc3_room_warning_staging'));
    expect(text).toContain(t('rc3_room_warning_people'));
    expect(text).toContain(interpolate(t('rc3_room_warning_omitted'), { count: '2' }));
    expect(text).not.toContain('SOMETHING_NEW');
    expect(text).not.toContain('STAGING_NOT_SENT');
  });

  // CD-105 F-5a: a roomless place whose shot shows or looks through the space beyond a door; that space has no picture.
  it.fails('says when the far side of a door has no picture (CD-105, not built yet)', () => {
    show({ schema: 1, warnings: ['FAR_SIDE_HAS_NO_PICTURE'] });
    const text = screen.getByTestId('room').textContent ?? '';
    expect(text).toContain(t('rc3_room_warning_far_side'));
    expect(text).not.toContain('FAR_SIDE_HAS_NO_PICTURE');
  });
});
