'use client';

import { useState, type ReactNode } from 'react';
import { CheckCircle, Download, ExternalLink } from 'lucide-react';
import { Panel } from '@/features/studio/Workspace';
import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { actionFailureText } from '@/lib/credits/refusal';
import { cn } from '@/ui';
import type { Rc3FinalApproval } from '../../services/firestore/types';
import type { FinalApprovalChange } from '../utils/finalApproval';
import type { FinalApprovalMadeFrom } from '../utils/finalApprovalMadeFrom';
import { pageDateTime } from '../utils/pageDate';
import type { Rc3PartApprovalState } from '../hooks/useRc3FinalApproval';

const CHANGE_KEYS: Record<string, TranslationKey> = {
  cut: 'rc3_final_change_cut',
  source: 'rc3_final_change_source',
  script: 'rc3_final_change_script',
  direction: 'rc3_final_change_direction',
  storyboard: 'rc3_final_change_storyboard',
  frame: 'rc3_final_change_frame',
  shot: 'rc3_final_change_shot',
};

const PART_STATE_KEYS: Record<Rc3PartApprovalState, TranslationKey> = {
  approved: 'rc3_final_approved',
  out_of_date: 'rc3_final_out_of_date',
  not_approved: 'rc3_final_not_approved',
};

export interface Rc3FinalApprovalPanelProps {
  /** The picked part's current approval; `null` when it has none. */
  approval: Rc3FinalApproval | null;
  /** `null` while its chain is being read; empty = the approval holds. */
  changes: FinalApprovalChange[] | null;
  madeFrom: FinalApprovalMadeFrom | null;
  /** The shot's number as the page shows it (for a change line). */
  shotNumberOf: (shotId: string) => string;
  /** One chip per part. */
  parts: { n: number; state: Rc3PartApprovalState }[];
  /** `finalVideoUrl` set before final approval, with no approval of the picked part. */
  legacy: {
    videoUrl: string;
    /** The approval form of the export that made this video, when it can be approved. */
    approve?: ReactNode;
  } | null;
  /** Opens the run, direction, storyboard and plan the approval was made from. */
  onOpenChain?: () => void;
  onWithdraw: () => Promise<{ success: boolean; error?: string }>;
}

/** The approved video's file name, with the extension of the file the export made (`.mov` for a MOV export). */
export function finalDownloadFileName(videoKey: string): string {
  const ext = /\.([a-z0-9]+)$/i.exec(videoKey)?.[1]?.toLowerCase();
  return `rc3-final.${ext === 'mov' ? 'mov' : 'mp4'}`;
}

function downloadHref(videoKey: string) {
  return `/api/video/download?s3FileName=${encodeURIComponent(videoKey)}&downloadFileName=${encodeURIComponent(finalDownloadFileName(videoKey))}`;
}

function approvedAtText(approval: Rc3FinalApproval): string {
  const at = approval.approvedAt;
  return at && typeof at.toDate === 'function' ? pageDateTime(at.toDate()) : '';
}

/** The final approval of the picked story part, the parts line, and the legacy line (#1105 D15). */
export function Rc3FinalApprovalPanel({
  approval,
  changes,
  madeFrom,
  shotNumberOf,
  parts,
  legacy,
  onOpenChain,
  onWithdraw,
}: Rc3FinalApprovalPanelProps) {
  const { t } = useLanguage();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const outOfDate = approval !== null && changes !== null && changes.length > 0;

  const madeFromItems: string[] = [];
  if (madeFrom) {
    const version = (n: number | null) => (n === null ? '' : ` ${interpolate(t('rc3_version_tag'), { n })}`);
    if (madeFrom.scriptTag) madeFromItems.push(`${madeFrom.scriptTag}${version(madeFrom.scriptVersion)}`);
    if (madeFrom.directionTag) madeFromItems.push(`${madeFrom.directionTag}${version(madeFrom.directionVersion)}`);
    for (const f of madeFrom.frames) {
      madeFromItems.push(`#${f.shot} ${interpolate(t('rc3_image_tag'), { n: f.image })}`);
    }
  }

  const withdraw = async () => {
    if (!window.confirm(t('rc3_final_withdraw_confirm'))) return;
    setBusy(true);
    setError(null);
    const result = await onWithdraw();
    setBusy(false);
    if (!result.success) setError(actionFailureText(result.error));
  };

  const changeLine = (c: FinalApprovalChange) =>
    interpolate(t(CHANGE_KEYS[c.kind] ?? 'rc3_final_change_cut'), { n: c.id ? shotNumberOf(c.id) : '' });

  return (
    <Panel>
      <div className="space-y-3" data-testid="final-approval-panel">
        {approval ? (
          <>
            <div className="flex flex-wrap items-center gap-2.5 text-sm">
              <span
                className={cn(
                  'inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold',
                  outOfDate
                    ? 'border-status-draft/30 bg-status-draft/10 text-status-draft'
                    : 'border-status-completed/30 bg-status-completed/10 text-status-completed'
                )}
                data-testid="final-approval-state"
                data-state={outOfDate ? 'out_of_date' : 'approved'}
              >
                <CheckCircle className="size-3.5" aria-hidden />
                {t(outOfDate ? 'rc3_final_out_of_date' : 'rc3_final_approved')}
              </span>
              <span className="text-ink-muted">
                {interpolate(t('rc3_final_approved_by'), { name: approval.approvedBy.name, time: approvedAtText(approval) })}
              </span>
              {approval.cut.durationSec !== null && (
                <span className="text-ink-muted">{interpolate(t('rc3_cut_length'), { sec: approval.cut.durationSec.toFixed(1) })}</span>
              )}
              <a
                className="ml-auto inline-flex items-center gap-1.5 text-xs text-ink-muted hover:text-ink"
                href={downloadHref(approval.cut.videoKey)}
                download={finalDownloadFileName(approval.cut.videoKey)}
              >
                <Download size={14} aria-hidden />
                {t('rc3_cut_download')}
              </a>
              {onOpenChain && (
                <button type="button" className="inline-flex items-center gap-1.5 text-xs text-ink-muted hover:text-ink" onClick={onOpenChain}>
                  <ExternalLink size={14} aria-hidden />
                  {t('rc3_final_open_chain')}
                </button>
              )}
              <Button variant="outline" size="sm" disabled={busy} onClick={() => void withdraw()} data-testid="final-approval-withdraw">
                {t('rc3_final_withdraw')}
              </Button>
            </div>
            {error && <div className="text-xs text-status-failed">{error}</div>}
            {outOfDate && (
              <ul className="space-y-0.5 text-xs text-status-draft" data-testid="final-approval-changes">
                {changes.map((c, i) => (
                  <li key={`${c.kind}:${c.id ?? ''}:${i}`}>{changeLine(c)}</li>
                ))}
              </ul>
            )}
            {madeFromItems.length > 0 && (
              <div className="text-xs text-ink-subtle" data-testid="final-approval-made-from">
                {interpolate(t('rc3_final_made_from'), { items: madeFromItems.join(' · ') })}
              </div>
            )}
            <video className="max-h-72 rounded-2xl bg-black" controls src={approval.cut.videoUrl} data-testid="final-approval-video" />
          </>
        ) : (
          <div className="text-sm text-ink-muted" data-testid="final-approval-none">
            {t('rc3_final_not_approved')}
          </div>
        )}

        {legacy && !approval && (
          <div className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-line bg-white/[0.02] px-4 py-3 text-xs text-ink-muted" data-testid="final-approval-legacy">
            <span>{t('rc3_final_legacy')}</span>
            <a className="underline" href={legacy.videoUrl} target="_blank" rel="noreferrer">
              {t('rc3_cut_download')}
            </a>
            {legacy.approve}
          </div>
        )}

        {parts.length > 1 && (
          <div className="flex flex-wrap gap-1.5" data-testid="final-approval-parts">
            {parts.map((p) => (
              <span
                key={p.n}
                data-state={p.state}
                className={cn(
                  'rounded-full border px-2.5 py-1 text-xs',
                  p.state === 'approved' && 'border-status-completed/30 text-status-completed',
                  p.state === 'out_of_date' && 'border-status-draft/30 text-status-draft',
                  p.state === 'not_approved' && 'border-line text-ink-subtle'
                )}
              >
                {interpolate(t('rc3_final_part_chip'), { n: p.n })} · {t(PART_STATE_KEYS[p.state])}
              </span>
            ))}
          </div>
        )}
      </div>
    </Panel>
  );
}
