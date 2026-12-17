// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3FinalApproval } from '../../services/firestore/types';
import { finalDownloadFileName, Rc3FinalApprovalPanel, type Rc3FinalApprovalPanelProps } from './Rc3FinalApprovalPanel';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const approval = {
  kind: 'approve',
  partIndex: 0,
  cut: {
    runId: 'r1',
    directionId: 'd1',
    storyboardId: 's1',
    planId: 'p1',
    cutId: 'c1',
    videoKey: 'k/c1.mp4',
    videoUrl: 'https://cdn/c1.mp4',
    durationSec: 33.4,
  },
  cutMadeAt: { toDate: () => new Date('2026-12-11T01:00:00Z') },
  pins: [],
  pinsHash: 'h',
  approvedBy: { id: 'u1', name: 'Mina' },
  approvedAt: { toDate: () => new Date('2026-12-11T02:00:00Z') },
  codes: [],
  reason: null,
  reasonFrom: null,
  supersedes: null,
} as unknown as Rc3FinalApproval;

function panel(props: Partial<Rc3FinalApprovalPanelProps> = {}) {
  const onWithdraw = vi.fn().mockResolvedValue({ success: true });
  render(
    <LanguageProvider>
      <Rc3FinalApprovalPanel
        approval={approval}
        changes={[]}
        madeFrom={null}
        shotNumberOf={(id) => id.replace('shot_', '')}
        parts={[{ n: 1, state: 'approved' }]}
        legacy={null}
        onWithdraw={onWithdraw}
        {...props}
      />
    </LanguageProvider>
  );
  return { onWithdraw };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('Rc3FinalApprovalPanel (#1105 R10, R12)', () => {
  it('downloads the approved video with the extension of the file the export made', () => {
    expect(finalDownloadFileName('projects/p/rc3/r/cuts/c1.mov')).toBe('rc3-final.mov');
    expect(finalDownloadFileName('projects/p/rc3/r/cuts/c1.MOV')).toBe('rc3-final.mov');
    expect(finalDownloadFileName('projects/p/rc3/r/cuts/c1.mp4')).toBe('rc3-final.mp4');
    expect(finalDownloadFileName('projects/p/rc3/r/cuts/c1')).toBe('rc3-final.mp4');
    panel({ approval: { ...approval, cut: { ...approval.cut, videoKey: 'k/c1.mov' } } as Rc3FinalApproval });
    const link = screen.getByText(t('rc3_cut_download')).closest('a');
    expect(link?.getAttribute('download')).toBe('rc3-final.mov');
    expect(link?.getAttribute('href')).toContain('downloadFileName=rc3-final.mov');
  });

  it('approved: badge, who and when, length, player', () => {
    panel();
    expect(screen.getByTestId('final-approval-state').getAttribute('data-state')).toBe('approved');
    expect(screen.getByText(/Mina/)).toBeTruthy();
    expect(screen.getByText(interpolate(t('rc3_cut_length'), { sec: '33.4' }))).toBeTruthy();
    expect(screen.getByTestId('final-approval-video').getAttribute('src')).toBe('https://cdn/c1.mp4');
    expect(screen.queryByTestId('final-approval-changes')).toBeNull();
  });

  it('out of date: amber badge and one line per change kind', () => {
    panel({
      changes: [
        { kind: 'cut' },
        { kind: 'source' },
        { kind: 'script' },
        { kind: 'direction' },
        { kind: 'storyboard' },
        { kind: 'frame', id: 'shot_3' },
        { kind: 'shot', id: 'shot_5' },
      ],
    });
    expect(screen.getByTestId('final-approval-state').getAttribute('data-state')).toBe('out_of_date');
    const lines = Array.from(screen.getByTestId('final-approval-changes').querySelectorAll('li')).map((l) => l.textContent);
    expect(lines).toEqual([
      t('rc3_final_change_cut'),
      t('rc3_final_change_source'),
      t('rc3_final_change_script'),
      t('rc3_final_change_direction'),
      t('rc3_final_change_storyboard'),
      interpolate(t('rc3_final_change_frame'), { n: '3' }),
      interpolate(t('rc3_final_change_shot'), { n: '5' }),
    ]);
  });

  it('chain still loading: neither out of date nor lines', () => {
    panel({ changes: null });
    expect(screen.getByTestId('final-approval-state').getAttribute('data-state')).toBe('approved');
    expect(screen.queryByTestId('final-approval-changes')).toBeNull();
  });

  it('not approved: says so, no player', () => {
    panel({ approval: null, changes: [] });
    expect(screen.getByTestId('final-approval-none').textContent).toBe(t('rc3_final_not_approved'));
    expect(screen.queryByTestId('final-approval-video')).toBeNull();
  });

  it('legacy: line with the old video, shown only without an approval', () => {
    const onApprove = vi.fn();
    panel({ approval: null, legacy: { videoUrl: 'https://cdn/old.mp4', onApprove } });
    expect(screen.getByTestId('final-approval-legacy').textContent).toContain(t('rc3_final_legacy'));
    fireEvent.click(screen.getByText(t('rc3_final_approve')));
    expect(onApprove).toHaveBeenCalled();
    cleanup();
    panel({ legacy: { videoUrl: 'https://cdn/old.mp4' } });
    expect(screen.queryByTestId('final-approval-legacy')).toBeNull();
  });

  it('made from: names what the data backs, leaves the rest out', () => {
    panel({
      madeFrom: {
        scriptTag: 'Part 1 · #2',
        scriptVersion: 3,
        directionTag: '#1',
        directionVersion: null,
        frames: [{ shot: '2', image: 4 }],
      },
    });
    const text = screen.getByTestId('final-approval-made-from').textContent ?? '';
    expect(text).toContain('Part 1 · #2 v3');
    expect(text).toContain('#1 ·');
    expect(text).not.toContain('#1 v');
    expect(text).toContain(`#2 ${interpolate(t('rc3_image_tag'), { n: 4 })}`);
  });

  it('made from: nothing when no label can be worked out', () => {
    panel({ madeFrom: { scriptTag: null, scriptVersion: null, directionTag: null, directionVersion: null, frames: [] } });
    expect(screen.queryByTestId('final-approval-made-from')).toBeNull();
  });

  it('parts line: one chip per part with its state, only for several parts', () => {
    panel({
      parts: [
        { n: 1, state: 'approved' },
        { n: 2, state: 'out_of_date' },
        { n: 3, state: 'not_approved' },
      ],
    });
    const chips = Array.from(screen.getByTestId('final-approval-parts').children).map((c) => c.getAttribute('data-state'));
    expect(chips).toEqual(['approved', 'out_of_date', 'not_approved']);
    cleanup();
    panel();
    expect(screen.queryByTestId('final-approval-parts')).toBeNull();
  });

  it('withdraw: asks first, then calls; a refusal is shown', async () => {
    vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
    const onWithdraw = vi.fn().mockResolvedValue({ success: false, error: 'nope' });
    panel({ onWithdraw });
    fireEvent.click(screen.getByTestId('final-approval-withdraw'));
    expect(onWithdraw).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('final-approval-withdraw'));
    await waitFor(() => expect(screen.getByText('nope')).toBeTruthy());
    expect(onWithdraw).toHaveBeenCalledTimes(1);
  });
});
