// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

vi.mock('./shrinkImage', () => ({
  shrinkImage: async (f: File) => `data:image/jpeg;base64,${f.name}`,
}));

import DirectionTestForm from './DirectionTestForm';

const fetchMock = vi.fn();
const KO = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const file = (name: string) => new File(['x'], name, { type: 'image/jpeg' });
const pick = (testId: string, files: File[]) =>
  fireEvent.change(screen.getByTestId(testId), { target: { files } });

function renderForm() {
  return render(
    <LanguageProvider>
      <DirectionTestForm />
    </LanguageProvider>
  );
}

beforeEach(() => {
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => cleanup());

describe('DirectionTestForm', () => {
  it('keeps submit disabled and names what is missing', async () => {
    renderForm();
    const submit = screen.getByRole('button', { name: KO('direction_test_submit') });
    expect((submit as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId('missing-hint').textContent).toBe(KO('direction_test_need_start'));

    pick('start-input', [file('s.jpg')]);
    await screen.findByAltText('Image 1');
    expect(screen.getByTestId('missing-hint').textContent).toBe(KO('direction_test_need_prompt'));

    fireEvent.change(screen.getByLabelText(KO('direction_test_prompt_label')), { target: { value: 'go' } });
    expect((submit as HTMLButtonElement).disabled).toBe(false);
  });

  it('refuses a ninth reference and lets images be reordered and removed', async () => {
    renderForm();
    pick('reference-input', Array.from({ length: 10 }, (_, i) => file(`r${i}.jpg`)));
    await waitFor(() => expect(screen.getAllByTestId('reference-item')).toHaveLength(8));
    expect(screen.getAllByRole('button', { name: KO('direction_test_add_image') })).toHaveLength(1); // only the start frame's

    const firstSrc = () => screen.getAllByTestId('reference-item')[0].querySelector('img')?.getAttribute('src');
    expect(firstSrc()).toContain('r0.jpg');
    fireEvent.click(screen.getAllByLabelText(KO('direction_test_move_later'))[0]);
    expect(firstSrc()).toContain('r1.jpg');
    fireEvent.click(screen.getAllByLabelText(KO('direction_test_remove'))[0]);
    expect(screen.getAllByTestId('reference-item')).toHaveLength(7);
  });

  it('shows the balance message on a 402 and keeps its inputs', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 402, json: async () => ({ error: 'Balance too low' }) });
    renderForm();
    pick('start-input', [file('s.jpg')]);
    await screen.findByAltText('Image 1');
    fireEvent.change(screen.getByLabelText(KO('direction_test_prompt_label')), { target: { value: 'go' } });
    fireEvent.click(screen.getByRole('button', { name: KO('direction_test_submit') }));
    expect((await screen.findByRole('alert')).textContent).toBe('Balance too low');
    expect(screen.getByAltText('Image 1')).toBeTruthy();
    expect((screen.getByLabelText(KO('direction_test_prompt_label')) as HTMLTextAreaElement).value).toBe('go');
  });

  it('keeps images and prompt after a successful submit', async () => {
    fetchMock.mockResolvedValue({ ok: true, status: 200, json: async () => ({ jobId: 'j1' }) });
    const onSubmitted = vi.fn();
    render(
      <LanguageProvider>
        <DirectionTestForm onSubmitted={onSubmitted} />
      </LanguageProvider>
    );
    pick('start-input', [file('s.jpg')]);
    await screen.findByAltText('Image 1');
    fireEvent.change(screen.getByLabelText(KO('direction_test_prompt_label')), { target: { value: 'go' } });
    fireEvent.click(screen.getByRole('button', { name: KO('direction_test_submit') }));
    await waitFor(() => expect(onSubmitted).toHaveBeenCalled());
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body).toMatchObject({ prompt: 'go', duration: 5, aspectRatio: '16:9' });
    expect(screen.getByAltText('Image 1')).toBeTruthy();
    expect((screen.getByLabelText(KO('direction_test_prompt_label')) as HTMLTextAreaElement).value).toBe('go');
  });
});
