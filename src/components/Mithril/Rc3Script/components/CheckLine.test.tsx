// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { CheckLine } from './CheckLine';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

function show(props: Parameters<typeof CheckLine>[0]) {
  return render(
    <LanguageProvider>
      <ul>
        <CheckLine {...props} />
      </ul>
    </LanguageProvider>
  );
}

const main = () => screen.getByTestId('check-line-main').textContent;
const details = () => screen.queryByTestId('check-line-details');
const toggle = () => screen.getByRole('button', { name: t('rc3_state_review_details') });

afterEach(cleanup);

describe('CheckLine (CL-3 to CL-7): one check finding in plain words', () => {
  it('says the family, where and who, and never the code or a raw ID', () => {
    show({ code: 'ENTRY_DEPARTURE', level: 'error', sceneId: 'S02', shotId: 'S02_SH040', name: 'Narin',
      message: 'C_NARIN zone: staging departs from inherited z_door' });
    expect(main()).toBe(
      `${t('rc3_check_family_position')} (${interpolate(t('rc3_check_scene'), { n: '2' })} · ` +
        `${interpolate(t('rc3_state_review_shot'), { shot: '40' })} · Narin)`
    );
    expect(main()).not.toMatch(/ENTRY_DEPARTURE|S02|SH040|C_NARIN|z_door/);
    const item = screen.getByRole('listitem');
    expect([item.dataset.code, item.dataset.family, item.dataset.level]).toEqual(['ENTRY_DEPARTURE', 'position', 'error']);
  });

  it('keeps the code, the IDs and the backend sentence under closed technical details (CL-5)', () => {
    show({ code: 'ALREADY_OPEN', level: 'error', shotId: 'S03_SH020', message: 'C_NARIN opens front_door, which is already open' });
    expect(details()).toBeNull();
    expect(toggle().getAttribute('aria-expanded')).toBe('false');
    expect(screen.getByRole('listitem').textContent).not.toContain('ALREADY_OPEN');
    fireEvent.click(toggle());
    expect(toggle().getAttribute('aria-expanded')).toBe('true');
    expect(details()?.textContent).toBe('ALREADY_OPEN S03_SH020C_NARIN opens front_door, which is already open');
  });

  it('adds the severity word only where asked (CL-7)', () => {
    show({ code: 'ALREADY_OPEN', level: 'error', showSeverity: true, message: 'm' });
    expect(main()).toBe(`${t('rc3_check_severity_error')} · ${t('rc3_check_family_door')}`);
    cleanup();
    show({ code: 'NO_SHEET', level: 'warning', showSeverity: true, message: 'm' });
    expect(main()).toBe(`${t('rc3_check_severity_warning')} · ${t('rc3_check_family_acting')}`);
    cleanup();
    show({ code: 'NO_SHEET', level: 'warning', message: 'm' });
    expect(main()).toBe(t('rc3_check_family_acting'));
  });

  it('names a scene by its label, and leaves out a scene or shot ID it cannot read (CL-4)', () => {
    show({ code: 'WRONG_ADDRESS', sceneId: 'S02_MEETING', message: 'm' });
    expect(main()).toBe(`${t('rc3_check_family_address')} (${interpolate(t('rc3_scene_label'), { scene: '2', name: 'Meeting' })})`);
    cleanup();
    show({ code: 'WRONG_ADDRESS', sceneId: 'intro', shotId: 'take_two', message: 'm' });
    expect(main()).toBe(t('rc3_check_family_address'));
  });

  it('shows a code it does not know as "another continuity note", never bare', () => {
    show({ code: 'A_RULE_ADDED_LATER', level: 'warning', message: 'something new' });
    expect(main()).toBe(t('rc3_check_family_other'));
    expect(screen.getByRole('listitem').dataset.family).toBe('other');
    fireEvent.click(toggle());
    expect(details()?.textContent).toContain('A_RULE_ADDED_LATER');
  });
});
