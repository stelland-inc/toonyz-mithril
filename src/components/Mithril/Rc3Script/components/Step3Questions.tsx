'use client';

import { HelpCircle } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { personName, questionOffers, textIn, type QuestionOffer } from '../utils/step3Records';
import type { Step3PageRecord, Step3Question, Step3Reply } from '../utils/step3RecordsApi';

/**
 * Stream G wave 1 (M1-9): the resolver's questions on the page, "Is this the same as …?", instead of an empty card. One
 * question per ID: Yes (the same person; a new version of them where none matches), No (not this one; the question
 * stays), or a new character. Names and life stages only: never an ID or a key.
 */
export function Step3Questions({
  questions,
  records,
  busy,
  disabled,
  onAnswer,
}: {
  questions: Step3Question[];
  records: Step3PageRecord[];
  busy: string | null;
  disabled: boolean;
  onAnswer: (questionId: string, reply: Step3Reply) => void;
}) {
  const { t, language } = useLanguage();
  const offers = questionOffers(questions, records);
  if (offers.length === 0) return null;

  const asked = (offer: QuestionOffer) => ({
    name: offer.question.name || t('rc3_s3rec_unnamed'),
    age: offer.ageCategory ? t(stageKey(offer.ageCategory)) : '',
  });
  const candidateName = (c: QuestionOffer['candidates'][number]) => {
    const name = personName(c.record, language) || t('rc3_s3rec_unnamed');
    if (!c.state) return interpolate(t('rc3_s3rec_candidate_new_version'), { name });
    const version = c.state.ageCategory ? t(stageKey(c.state.ageCategory)) : textIn(c.state.label, language);
    return version ? interpolate(t('rc3_s3rec_candidate'), { name, version }) : name;
  };

  return (
    <section
      aria-labelledby="step3-questions-title"
      data-testid="step3-questions"
      className="space-y-3 rounded-3xl border border-brand-strong/30 bg-brand/[0.06] p-4"
    >
      <div className="flex items-start gap-2">
        <HelpCircle aria-hidden className="mt-0.5 size-4 shrink-0 text-brand-strong" />
        <div className="space-y-1">
          <h3 id="step3-questions-title" className="text-sm font-semibold text-ink">
            {t('rc3_s3rec_q_title')}
          </h3>
          <p className="text-xs text-ink-muted">{t('rc3_s3rec_q_intro')}</p>
        </div>
      </div>
      <ul className="space-y-3">
        {offers.map((offer) => {
          const who = asked(offer);
          const running = busy === offer.id;
          const off = disabled || busy !== null;
          return (
            <li key={offer.id} data-testid="step3-question" className="space-y-2 rounded-2xl border border-line bg-canvas/40 p-3">
              {offer.candidates.length === 0 && (
                <p className="text-sm text-ink">
                  {interpolate(t(who.age ? 'rc3_s3rec_q_none' : 'rc3_s3rec_q_none_noage'), who)}
                </p>
              )}
              {offer.candidates.map((c) => (
                <div key={`${c.record.recordKey}:${c.stateKey ?? ''}`} className="flex flex-wrap items-center gap-2">
                  <p className="min-w-0 flex-1 text-sm text-ink">
                    {interpolate(t(who.age ? 'rc3_s3rec_q_same_as' : 'rc3_s3rec_q_same_as_noage'), {
                      ...who,
                      candidate: candidateName(c),
                    })}
                  </p>
                  <Button
                    size="sm"
                    disabled={off}
                    onClick={() =>
                      onAnswer(offer.id, {
                        answer: 'same',
                        recordKey: c.record.recordKey,
                        states: { [offer.id]: c.stateKey },
                      })
                    }
                  >
                    {t('rc3_s3rec_q_yes')}
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={off}
                    onClick={() => onAnswer(offer.id, { answer: 'not_same', recordKey: c.record.recordKey })}
                  >
                    {t('rc3_s3rec_q_no')}
                  </Button>
                </div>
              ))}
              <div className="flex justify-end">
                <Button size="sm" variant="ghost" disabled={off} onClick={() => onAnswer(offer.id, { answer: 'new' })}>
                  {running ? t('rc3_s3rec_saving') : t('rc3_s3rec_q_new')}
                </Button>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
