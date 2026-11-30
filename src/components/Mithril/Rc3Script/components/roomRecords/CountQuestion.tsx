'use client';

import { useState } from 'react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { RoomPage, RoomQuestion, RoomWallId } from '@/lib/rc4/roomRecords';
import { codeOf, kindName, objectName, objectsById, textOf, shownOf, WALL_KEY } from './roomWords';

const small = 'h-auto px-2 py-0.5 text-xs';

/**
 * S3-302: a count question ("the stored room lists 2 air conditioners: how many does this room have?"). The owner
 * ticks the units to keep (none ticked at first); "Keep these" answers it, and every unit left unticked is taken out.
 */
export function CountQuestion({
  page,
  question,
  busy,
  onKeep,
}: {
  page: RoomPage;
  question: RoomQuestion;
  busy: boolean;
  onKeep: (keep: string[]) => void;
}) {
  const { t, language } = useLanguage();
  const [keep, setKeep] = useState<string[]>([]);
  const all = objectsById(page);
  const name = kindName(page, question.kindKey, language);
  const headingId = `room-question-${question.questionId}-title`;
  const toggle = (objectId: string, on: boolean) =>
    setKeep((current) => (on ? [...current.filter((id) => id !== objectId), objectId] : current.filter((id) => id !== objectId)));

  return (
    <section
      className="space-y-2 rounded border p-2 border-status-draft/40"
      aria-labelledby={headingId}
      data-testid={`room-question-${question.questionId}`}
    >
      <h4 id={headingId} className="font-bold text-ink">
        {t('rc4_room_question_title')}
      </h4>
      <p className="text-ink">{interpolate(t('rc4_room_question_text'), { n: question.objects.length, name })}</p>
      <ul className="space-y-1">
        {question.objects.map((objectId) => {
          const object = all.get(objectId);
          const wall = codeOf(object?.wall) as RoomWallId | null;
          const look = textOf(shownOf(object?.look), language);
          const label = interpolate(t('rc4_room_question_unit'), {
            name: objectName(object, language) || name,
            wall: wall && WALL_KEY[wall] ? t(WALL_KEY[wall]) : t('rc4_room_not_stated'),
          });
          return (
            <li key={objectId}>
              <label className="flex items-center gap-2 text-ink">
                <input
                  type="checkbox"
                  checked={keep.includes(objectId)}
                  disabled={busy}
                  onChange={(event) => toggle(objectId, event.target.checked)}
                  data-testid={`room-question-unit-${objectId}`}
                />
                <span>{label}</span>
                {look && <span className="text-ink-muted">({look})</span>}
              </label>
            </li>
          );
        })}
      </ul>
      <p className="text-ink-muted">{t('rc4_room_question_hint')}</p>
      <Button
        variant="outline"
        className={small}
        disabled={busy || keep.length === 0}
        onClick={() => onKeep(question.objects.filter((id) => keep.includes(id)))}
        data-testid={`room-question-keep-${question.questionId}`}
      >
        {t('rc4_room_question_keep')}
      </Button>
    </section>
  );
}
