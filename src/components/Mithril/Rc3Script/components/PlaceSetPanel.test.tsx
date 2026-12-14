// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { PlaceSetPanel } from './PlaceSetPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const fetchMock = vi.fn();
const mockConfig: { value: Record<string, unknown> | null } = { value: null };

vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => mockConfig.value }));

const VIEW = {
  backgroundId: 'b1',
  mediumImageRef: 'https://cdn/master.png',
  mediumPeopleCheck: 'pass',
  record: { elements: [{ element: 'door', identity: 'grey wood door', wall: 'far' }], zones: { hallway: 'behind' }, light: 'night' },
  plates: [{ name: 'desk', description: 'the desk corner', imageRef: 'https://cdn/desk.png', faces: null, peopleCheck: 'fail' }],
};

const ok = (body: unknown) => ({ ok: true, json: async () => body });

beforeEach(() => {
  fetchMock.mockReset();
  mockConfig.value = null;
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(cleanup);

function renderPanel() {
  return render(
    <LanguageProvider>
      <PlaceSetPanel projectId="p1" backgroundId="b1" />
    </LanguageProvider>
  );
}

describe('PlaceSetPanel (audit P1.4)', () => {
  it('shows the record, the plates and their people checks', async () => {
    fetchMock.mockResolvedValueOnce(ok(VIEW));
    renderPanel();
    await waitFor(() => expect(screen.getByTestId('place-b1')).toBeTruthy());
    expect(fetchMock.mock.calls[0][0]).toBe('/api/rc3-places?projectId=p1&backgroundId=b1');
    expect((screen.getByLabelText(t('rc3_place_element')) as HTMLInputElement).value).toBe('door');
    expect(screen.getByText(t('rc3_place_people_pass'))).toBeTruthy();
    expect(screen.getByText(t('rc3_place_people_fail'))).toBeTruthy();
  });

  it('saves an added element with the zone links kept', async () => {
    fetchMock.mockResolvedValueOnce(ok(VIEW)).mockResolvedValueOnce(ok(VIEW));
    renderPanel();
    await waitFor(() => expect(screen.getByTestId('place-b1')).toBeTruthy());
    fireEvent.click(screen.getByText(t('rc3_place_add')));
    const elements = screen.getAllByLabelText(t('rc3_place_element'));
    fireEvent.change(elements[1], { target: { value: 'desk' } });
    fireEvent.change(screen.getAllByLabelText(t('rc3_place_wall'))[1], { target: { value: 'left' } });
    fireEvent.click(screen.getByText(t('rc3_place_save')));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    const [url, init] = fetchMock.mock.calls[1];
    expect(url).toBe('/api/rc3-places/record');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1',
      backgroundId: 'b1',
      record: {
        elements: [
          { element: 'door', identity: 'grey wood door', wall: 'far' },
          { element: 'desk', identity: '', wall: 'left' },
        ],
        zones: { hallway: 'behind' },
        light: 'night',
      },
    });
  });

  it('tags a plate with the wall it faces', async () => {
    fetchMock.mockResolvedValueOnce(ok(VIEW)).mockResolvedValueOnce(ok({ ...VIEW, plates: [{ ...VIEW.plates[0], faces: 'left' }] }));
    renderPanel();
    await waitFor(() => expect(screen.getByTestId('plate-desk')).toBeTruthy());
    fireEvent.change(screen.getByLabelText(`${t('rc3_place_faces')} desk`), { target: { value: 'left' } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(fetchMock.mock.calls[1][0]).toBe('/api/rc3-places/faces');
    expect(JSON.parse(fetchMock.mock.calls[1][1].body)).toEqual({ projectId: 'p1', backgroundId: 'b1', viewName: 'desk', faces: 'left' });
  });

  it('renders nothing when place sets are off (the read is refused)', async () => {
    fetchMock.mockResolvedValueOnce({ ok: false, json: async () => ({ error: 'off' }) });
    renderPanel();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId('place-b1')).toBeNull();
  });
});

describe('PlaceSetPanel: people apart from doubled items (#1120 R16)', () => {
  const doubled = [{ element: 'window', count: 12, expected: 2 }];
  const note = interpolate(t('rc3_place_doubled_note'), { items: 'window 12 (2)' });

  it('says no people and notes the doubled items in a neutral tone', async () => {
    mockConfig.value = { keyframeWarn: true };
    fetchMock.mockResolvedValueOnce(ok({ ...VIEW, mediumDuplicates: doubled }));
    renderPanel();
    await waitFor(() => expect(screen.getByText(t('rc3_place_people_none'))).toBeTruthy());
    expect(screen.getByText(note).className).toContain('text-ink-muted');
    expect(screen.getByText(t('rc3_place_people_found'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_place_people_pass'))).toBeNull();
  });

  it('notes a plate’s doubled items from the check just run on it', async () => {
    mockConfig.value = { keyframeWarn: true };
    const checked = { ...VIEW, plates: [{ ...VIEW.plates[0], peopleCheck: 'pass' }], check: { duplicates: doubled } };
    fetchMock.mockResolvedValueOnce(ok(VIEW)).mockResolvedValueOnce(ok(checked));
    renderPanel();
    await waitFor(() => expect(screen.getByTestId('plate-desk')).toBeTruthy());
    fireEvent.click(screen.getAllByText(t('rc3_place_check_people'))[1]);
    await waitFor(() => expect(screen.getByText(note)).toBeTruthy());
  });

  it('switch off: the pill reads as before and notes nothing', async () => {
    fetchMock.mockResolvedValueOnce(ok({ ...VIEW, mediumDuplicates: doubled }));
    renderPanel();
    await waitFor(() => expect(screen.getByText(t('rc3_place_people_pass'))).toBeTruthy());
    expect(screen.queryByText(note)).toBeNull();
  });
});
