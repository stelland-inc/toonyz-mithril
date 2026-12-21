// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { ReviewContinue, type ReviewContinueProps } from './ReviewContinue';

vi.mock('@/lib/rc3/useRc3Config', () => ({ useRc3Config: () => null }));

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const base: ReviewContinueProps = {
  kind: 'video',
  status: 'review',
  checkErrorCount: 0,
  hasResult: true,
  override: null,
  projectId: 'p',
  runId: 'r',
  directionId: 'd',
  storyboardId: 'sb',
  planId: 'pl',
  testId: 'plan-review',
};

function show(props: Partial<ReviewContinueProps> = {}) {
  return render(
    <LanguageProvider>
      <ReviewContinue {...base} {...props} />
    </LanguageProvider>
  );
}

const fetchMock = vi.fn();

beforeEach(() => {
  process.env.NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED = 'true';
  fetchMock.mockReset();
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  delete process.env.NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED;
});

describe('ReviewContinue (batch 1: review is advisory)', () => {
  it('says why there is no way on with the gate off or with check errors (audit P0.3, UX-12)', () => {
    delete process.env.NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED;
    show();
    expect(screen.queryByTestId('plan-review')).toBeNull();
    expect(screen.getByTestId('plan-review-unavailable').textContent).toBe(t('rc3_review_override_off'));
    cleanup();
    process.env.NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED = 'true';
    show({ checkErrorCount: 2 });
    expect(screen.queryByTestId('plan-review')).toBeNull();
    expect(screen.getByTestId('plan-review-unavailable').textContent).toBe(
      interpolate(t('rc3_review_fix_errors_first'), { n: '2' })
    );
    cleanup();
  });

  it('shows nothing for a ready doc or one without a result', () => {
    process.env.NEXT_PUBLIC_RC3_REVIEW_OVERRIDE_ENABLED = 'true';
    for (const props of [{ status: 'ready' }, { hasResult: false }]) {
      show(props);
      expect(screen.queryByTestId('plan-review')).toBeNull();
      expect(screen.queryByTestId('plan-review-unavailable')).toBeNull();
      cleanup();
    }
  });

  it('says that continuing a storyboard draws no pictures', () => {
    show({ kind: 'storyboard' });
    expect(screen.getByTestId('plan-review-no-pictures').textContent).toBe(t('rc3_review_storyboard_no_pictures'));
    cleanup();
    show();
    expect(screen.queryByTestId('plan-review-no-pictures')).toBeNull();
  });

  it('asks for a reason, then sends it with the document ids', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ status: 'ready' }) });
    show();
    fireEvent.click(screen.getByTestId('plan-review-open'));
    fireEvent.change(screen.getByTestId('plan-review-reason'), { target: { value: 'ok' } });
    fireEvent.click(screen.getByTestId('plan-review-submit'));
    expect(screen.getByTestId('plan-review-error').textContent).toBe(
      interpolate(t('rc3_review_reason_short'), { n: '5' })
    );
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.change(screen.getByTestId('plan-review-reason'), {
      target: { value: '  Checked: the listener issue is fixed by frame refs  ' },
    });
    fireEvent.click(screen.getByTestId('plan-review-submit'));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-review/orchestrator/continue');
    expect(JSON.parse(init.body)).toEqual({
      kind: 'video',
      projectId: 'p',
      runId: 'r',
      directionId: 'd',
      storyboardId: 'sb',
      planId: 'pl',
      reason: 'Checked: the listener issue is fixed by frame refs',
    });
  });

  it('shows the backend refusal', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 409, json: async () => ({ error: 'not in review', code: 'not_in_review' }) });
    show();
    fireEvent.click(screen.getByTestId('plan-review-open'));
    fireEvent.change(screen.getByTestId('plan-review-reason'), { target: { value: 'Checked the issues' } });
    fireEvent.click(screen.getByTestId('plan-review-submit'));
    await waitFor(() =>
      expect(screen.getByTestId('plan-review-error').textContent).toBe(
        interpolate(t('rc3_review_error'), { message: 'not in review' })
      )
    );
  });

  it('shows the recorded decision instead of the button once continued', () => {
    show({
      status: 'ready',
      override: { by: { id: 'u1', name: 'Mizan' }, at: 'T', reason: 'Checked it', issues: [] },
    });
    expect(screen.queryByTestId('plan-review-open')).toBeNull();
    expect(screen.getByTestId('plan-review-recorded').textContent).toBe(
      interpolate(t('rc3_review_continued'), { name: 'Mizan', reason: 'Checked it' })
    );
  });
});
