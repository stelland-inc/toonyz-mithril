'use client';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import type { RoomObject, RoomValue, RoomWall as RoomWallData } from '@/lib/rc4/roomRecords';
import { FIELD_KEY, ORIGIN_KEY, openingKind, objectName, valueWords, WALL_KEY } from './roomWords';

const small = 'h-auto px-2 py-0.5 text-xs';

const ORIGIN_TONE: Record<string, string> = {
  source: 'border-status-completed/40 text-status-completed',
  design: 'border-brand-strong/40 text-brand-strong',
  suggested: 'border-status-draft/40 text-status-draft',
  unknown: 'border-line text-ink-subtle',
};

/** One value with where it comes from. */
function ValueLine({ field, value }: { field: string; value: RoomValue | undefined }) {
  const { t, language } = useLanguage();
  const origin = value?.origin ?? 'unknown';
  return (
    <div className="flex flex-wrap items-baseline gap-1" data-field={field}>
      <dt className="text-ink-muted">{t(FIELD_KEY[field])}:</dt>
      <dd className="text-ink">{valueWords(field, value, t, language)}</dd>
      <span className={`rounded border px-1 text-[10px] ${ORIGIN_TONE[origin] ?? ORIGIN_TONE.unknown}`} data-origin={origin}>
        {t(ORIGIN_KEY[origin] ?? 'rc4_room_origin_unknown')}
      </span>
      {value?.differsFromStory && (
        <span className="rounded border px-1 text-[10px] border-status-failed/40 text-status-failed">{t('rc4_room_differs')}</span>
      )}
    </div>
  );
}

const DOOR_FIELDS = ['kind', 'glazing', 'hinge', 'opens', 'leadsTo'] as const;
const WINDOW_FIELDS = ['kind', 'opening', 'covering'] as const;

/** The fields an object shows: its words and place, and an opening's own fields. */
function fieldsOf(object: RoomObject): string[] {
  const fields = ['look', 'colour', 'wall', 'order', 'slot', 'mount'];
  if (object.category !== 'structural') return fields;
  const kind = openingKind(object);
  if (kind === 'window') return [...fields, ...WINDOW_FIELDS];
  if (kind === 'door' || kind === 'doorway') return [...fields, ...DOOR_FIELDS];
  return [...fields, 'kind'];
}

/** One object: its name and every value with its origin, decided or not. */
export function RoomObjectCard({ object }: { object: RoomObject }) {
  const { t, language } = useLanguage();
  const name = objectName(object, language);
  const values = object as unknown as Record<string, RoomValue | undefined>;
  return (
    <li className="space-y-1 rounded border p-2 border-line" data-testid={`room-object-${object.objectId}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-bold text-ink">{name}</span>
        <span className={object.decided ? 'text-status-completed' : 'text-status-draft'}>
          {t(object.decided ? 'rc4_room_decided' : 'rc4_room_undecided')}
        </span>
        {object.inQuestion && <span className="text-ink-muted">{t('rc4_room_in_question')}</span>}
      </div>
      <dl className="space-y-0.5">
        <ValueLine field="name" value={object.name} />
        {fieldsOf(object).map((field) => (
          <ValueLine key={field} field={field} value={values[field]} />
        ))}
      </dl>
    </li>
  );
}

/** One wall: what it is, its objects, and "accept this wall" (disabled when nothing on it is a suggestion). */
export function RoomWall({
  wall,
  busy,
  onAccept,
}: {
  wall: RoomWallData;
  busy: boolean;
  onAccept: () => void;
}) {
  const { t } = useLanguage();
  const nothing = wall.accept.length === 0;
  const headingId = `room-wall-${wall.wallId}-title`;
  return (
    <section className="space-y-2 rounded border p-2 border-line" aria-labelledby={headingId} data-testid={`room-wall-${wall.wallId}`}>
      <div className="flex flex-wrap items-center gap-2">
        <h4 id={headingId} className="font-bold text-ink">
          {t(WALL_KEY[wall.wallId])}
        </h4>
        <Button
          variant="outline"
          className={small}
          disabled={nothing || busy}
          onClick={onAccept}
          title={t(nothing ? 'rc4_room_accept_nothing' : 'rc4_room_accept_wall_hint')}
          data-testid={`room-wall-accept-${wall.wallId}`}
        >
          {t('rc4_room_accept_wall')}
        </Button>
      </div>
      <dl className="space-y-0.5">
        <ValueLine field="label" value={wall.label} />
        <ValueLine field="finish" value={wall.finish} />
      </dl>
      {wall.objects.length === 0 ? (
        <p className="text-ink-muted">{t('rc4_room_wall_nothing')}</p>
      ) : (
        <ul className="space-y-1">
          {wall.objects.map((object) => (
            <RoomObjectCard key={object.objectId} object={object} />
          ))}
        </ul>
      )}
    </section>
  );
}
