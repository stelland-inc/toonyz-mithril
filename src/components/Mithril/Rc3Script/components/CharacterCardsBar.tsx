'use client';

import { BookOpenText, CheckCheck, Loader2, Sparkles, Wand2 } from 'lucide-react';

import { Button, ProgressBar } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { CARRY, FILL, START, type UseRc3Step3Records } from '../hooks/useRc3Step3Records';
import { personName } from '../utils/step3Records';
import { FAILURE_KEYS } from './Step3CharacterRecords';
import { Step3Questions } from './Step3Questions';

/**
 * Above the character cards: the one thing that comes next for the whole cast (owner, 2026-12-19). In order: the cards
 * are made, an earlier episode's cards are brought in, the story is read into them, what is left is decided, every card
 * is approved, and everyone is drawn.
 */
export interface CardsProgress {
  /** The characters of this script that have a card, and how many of those cards are done. */
  total: number;
  done: number;
  /** Cards with something still open, and how many of their gaps a kept guess can fill. */
  open: number;
  guessable: number;
  /** Cards that can be approved as they stand. */
  approvable: number;
  /** Characters with a finished card and no drawing yet. */
  undrawn: number;
  /** Characters whose picture was drawn before the card they have now. */
  older: number;
}

export function CharacterCardsBar({
  records,
  progress,
  approving,
  drawing,
  onApproveAll,
  onDrawAll,
}: {
  records: UseRc3Step3Records;
  progress: CardsProgress;
  approving: boolean;
  /** How many drawings of "draw everyone" are still to come. */
  drawing: number;
  onApproveAll: () => void;
  onDrawAll: () => void;
}) {
  const { t, language } = useLanguage();
  const { list } = records;
  const fill = list?.fill ?? null;
  const reading = fill?.status === 'running';
  const busy = records.busy !== null || approving || reading;
  const general = [START, CARRY, FILL];
  const failed =
    records.failure && (general.includes(records.failure.target) || !list?.records.some((r) => r.recordKey === records.failure?.target))
      ? records.failure
      : null;

  if (!list) {
    return records.readFailure ? (
      <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl border border-status-failed/30 bg-status-failed/[0.06] px-4 py-3 text-small text-status-failed">
        {t('rc3_s3rec_read_failed')}
        <Button size="sm" variant="secondary" onClick={() => void records.reload()}>
          {t('rc3_s3rec_read_again')}
        </Button>
      </div>
    ) : (
      <p className="px-1 text-small text-ink-muted">{t('rc3_s3rec_loading')}</p>
    );
  }

  const offered = (records.offers ?? []).filter((offer) => list.records.some((r) => r.recordKey === offer.recordKey));
  const offeredNames = offered
    .map((offer) => list.records.find((r) => r.recordKey === offer.recordKey))
    .map((record) => (record ? personName(record, language) : ''))
    .filter(Boolean);
  const gaps = progress.open > 0 && list.available.change;

  const next = (() => {
    if (records.busy === START) return { text: t('rc3_cards_making'), spin: true };
    if (list.records.length === 0)
      return {
        text: t(records.started?.outcome === 'nothing_new' ? 'rc3_s3rec_start_nothing' : 'rc3_cards_start'),
        action: list.available.start && (
          <Button size="sm" variant="primary" disabled={busy} onClick={() => void records.start()}>
            <Sparkles aria-hidden />
            {t('rc3_cards_start_button')}
          </Button>
        ),
      };
    if (records.busy === CARRY) return { text: t('rc3_cards_carrying'), spin: true };
    if (offered.length > 0)
      return {
        text: interpolate(t('rc3_cards_carry'), { names: offeredNames.join(', ') }),
        action: (
          <Button size="sm" variant="primary" disabled={busy} onClick={() => void records.carry(offered.map((o) => o.recordKey))}>
            <CheckCheck aria-hidden />
            {t('rc3_cards_carry_button')}
          </Button>
        ),
      };
    if (reading) return { text: t('rc3_cards_reading'), spin: true };
    if (gaps && (!fill || fill.status === 'failed'))
      return {
        text: t(fill ? 'rc3_cards_read_failed' : 'rc3_cards_read'),
        action: (
          <Button size="sm" variant="primary" disabled={busy} onClick={() => void records.fill({ guess: false })} data-testid="character-cards-read">
            <BookOpenText aria-hidden />
            {t(fill ? 'rc3_cards_read_again' : 'rc3_cards_read_button')}
          </Button>
        ),
      };
    if (gaps)
      return {
        text: interpolate(t('rc3_cards_gaps'), { n: progress.open }),
        action: (
          <Button
            size="sm"
            variant="primary"
            disabled={busy}
            onClick={() => void (progress.guessable > 0 ? records.guess() : records.fill({ guess: true }))}
            data-testid="character-cards-guess"
          >
            <Sparkles aria-hidden />
            {t('rc3_cards_gaps_button')}
          </Button>
        ),
      };
    if (progress.done < progress.total)
      return {
        text: t('rc3_cards_approve'),
        action: progress.approvable > 1 && list.available.approve && (
          <Button size="sm" variant="primary" disabled={busy} onClick={onApproveAll} data-testid="character-cards-approve-all">
            {approving ? <Loader2 aria-hidden className="animate-spin" /> : <CheckCheck aria-hidden />}
            {interpolate(t('rc3_cards_approve_button'), { n: progress.approvable })}
          </Button>
        ),
      };
    if (drawing > 0) return { text: interpolate(t('rc3_cards_drawing'), { n: drawing }), spin: true };
    if (progress.undrawn > 0)
      return {
        text: t('rc3_cards_draw'),
        action: (
          <Button size="sm" variant="primary" disabled={busy} onClick={onDrawAll} data-testid="character-cards-draw">
            <Wand2 aria-hidden />
            {interpolate(t('rc3_cards_draw_button'), { n: progress.undrawn })}
          </Button>
        ),
      };
    if (progress.older > 0)
      return {
        text: interpolate(t('rc3_cards_older'), { n: progress.older }),
        action: (
          <Button size="sm" variant="secondary" disabled={busy} onClick={onDrawAll} data-testid="character-cards-redraw">
            <Wand2 aria-hidden />
            {t('rc3_cards_older_button')}
          </Button>
        ),
      };
    return null;
  })();

  return (
    <div className="space-y-3" data-testid="character-cards-bar">
      {next && (
        <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-3 rounded-2xl border border-brand-strong/25 bg-brand/[0.07] px-4 py-3">
          <div className="min-w-0 flex-1 space-y-1.5">
            <p role="status" className="flex items-center gap-2 text-small text-ink">
              {next.spin && <Loader2 aria-hidden className="size-4 shrink-0 animate-spin text-brand-strong" />}
              {next.text}
            </p>
            {progress.total > 0 && (
              <div className="flex items-center gap-2.5 text-xs tabular-nums text-ink-muted">
                <ProgressBar value={progress.done / progress.total} label={t('rc3_cards_progress_label')} className="w-20" />
                {interpolate(t('rc3_cards_progress'), { done: progress.done, total: progress.total })}
              </div>
            )}
          </div>
          {next.action}
        </div>
      )}
      {failed && (
        <p role="alert" className="px-1 text-small text-status-failed">
          {t(FAILURE_KEYS[failed.why])}
        </p>
      )}
      <Step3Questions
        questions={list.questions}
        records={list.records}
        busy={records.busy}
        disabled={false}
        onAnswer={(id, reply, ids) => void records.answer(id, reply, ids)}
      />
    </div>
  );
}
