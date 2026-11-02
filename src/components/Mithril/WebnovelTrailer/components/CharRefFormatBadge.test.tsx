// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import { CharRefFormatBadge } from './CharRefFormatBadge';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const renderBadge = (props: Parameters<typeof CharRefFormatBadge>[0]) =>
  render(<LanguageProvider><CharRefFormatBadge {...props} /></LanguageProvider>);

afterEach(cleanup);

describe('CharRefFormatBadge', () => {
  it('renders nothing for a non-admin', () => {
    const { container } = renderBadge({ isAdmin: false, format: 'id_only' });
    expect(container.textContent).toBe('');
  });

  it('shows the clip format', () => {
    renderBadge({ isAdmin: true, format: 'id_appearance' });
    expect(screen.getByText(`${t('video_gen_char_ref_made_with')}: ${t('story_adaptation_char_ref_format_id_appearance')}`)).toBeTruthy();
  });

  it('shows Default when the clip has no stamp', () => {
    renderBadge({ isAdmin: true, format: undefined });
    expect(screen.getByText(`${t('video_gen_char_ref_made_with')}: ${t('story_adaptation_char_ref_format_default')}`)).toBeTruthy();
  });
});
