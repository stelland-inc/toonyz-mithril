'use client';

import { useState, type ReactNode } from 'react';
import { Check, DoorOpen, ImagePlus, Pencil, Plus, Sparkles, Trash2, X } from 'lucide-react';

import { useLanguage } from '@/contexts/LanguageContext';
import { Disclosure, StatusPill, type StatusTone } from '@/features/studio/Workspace';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { Button, IconButton, Input, NativeSelect } from '@/ui';
import type { PlaceFailure, UseRc3PlacePlan } from '../hooks/useRc3PlacePlan';
import type { PlaceCheckKind, PlaceOpening, PlacePicture, PlacePictureCheck, PlaceSource, PlaceSummary, PlaceText, PlaceThing, PlaceValues, PlaceWhere } from '../utils/placePlanApi';

/** The walls a thing can be put on, in the order the list shows them. */
const WHERE: Array<Exclude<PlaceWhere, 'wall'>> = ['far', 'left', 'right', 'door', 'middle'];
const WHERE_KEYS: Record<PlaceWhere, TranslationKey> = {
  far: 'rc3_pplan_where_far',
  left: 'rc3_pplan_where_left',
  right: 'rc3_pplan_where_right',
  door: 'rc3_pplan_where_door',
  middle: 'rc3_pplan_where_middle',
  wall: 'rc3_pplan_where_wall',
};
const FAILURE_KEYS: Record<PlaceFailure, TranslationKey> = {
  alreadyRunning: 'rc3_pplan_fail_running',
  nothingOpen: 'rc3_pplan_fail_nothing',
  noStory: 'rc3_pplan_fail_story',
  noPlaces: 'rc3_pplan_fail_places',
  doesNotFit: 'rc3_pplan_fail_fit',
  noName: 'rc3_pplan_fail_name',
  notDrawn: 'rc3_pplan_fail_not_drawn',
  countChanged: 'rc3_pplan_fail_count',
  notAllowed: 'rc3_pplan_fail_allowed',
  busy: 'rc3_pplan_fail_busy',
  failed: 'rc3_pplan_fail',
};
const CHECK_PILLS: Record<PlacePictureCheck['status'], { tone: StatusTone; key: TranslationKey }> = {
  ok: { tone: 'ready', key: 'rc3_pplan_check_ok' },
  differs: { tone: 'blocked', key: 'rc3_pplan_check_differs' },
  unchecked: { tone: 'neutral', key: 'rc3_pplan_check_none' },
  missed: { tone: 'blocked', key: 'rc3_pplan_check_missed' },
};
const FOUND_KEYS: Record<PlaceCheckKind, TranslationKey> = {
  there: 'rc3_pplan_found_there',
  handle: 'rc3_pplan_found_handle',
  front: 'rc3_pplan_found_front',
  straight: 'rc3_pplan_found_straight',
  look: 'rc3_pplan_found_look',
  more_doors: 'rc3_pplan_found_more_doors',
  more_things: 'rc3_pplan_found_more_things',
  living: 'rc3_pplan_found_living',
  marks: 'rc3_pplan_found_marks',
};
/** What a person is asked to look at where the picture did not show enough to tell, for what is about no single thing. */
const WHOLE_KEYS: Partial<Record<PlaceCheckKind, TranslationKey>> = {
  more_doors: 'rc3_pplan_whole_doors',
  more_things: 'rc3_pplan_whole_things',
  living: 'rc3_pplan_whole_living',
  marks: 'rc3_pplan_whole_marks',
};

/** The picture's check, of one drawn from the list as it is now; null where pictures are not looked at. */
function checkOf(picture: PlacePicture, looked: boolean): PlacePictureCheck | null {
  if (!picture.imageRef || picture.outOfDate) return null;
  return picture.check ?? (looked ? { status: 'unchecked', findings: [] } : null);
}

function useSaid() {
  const { language } = useLanguage();
  return (label: PlaceText) => (language === 'ko' ? label.ko || label.en : label.en || label.ko) ?? '';
}

/** Where a line comes from. "From the story" opens its sentence. */
function Source({ source }: { source: PlaceSource }) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  if (source.basis === 'stated' && source.quote) {
    return (
      <>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="shrink-0 rounded-full border border-brand-strong/30 px-2 py-0.5 text-[11px] font-medium text-brand-strong hover:bg-brand/10"
        >
          {t('rc3_pplan_story')}
        </button>
        {open && <q className="basis-full text-xs italic leading-relaxed text-ink-muted">{source.quote}</q>}
      </>
    );
  }
  return (
    <span className="shrink-0 rounded-full border border-line px-2 py-0.5 text-[11px] text-ink-subtle">
      {t(source.basis === 'user' ? 'rc3_pplan_yours' : 'rc3_pplan_worked_out')}
    </span>
  );
}

/** One thing's own fields: its name, how it looks and the wall it is on. */
function ThingForm({ thing, busy, onSave, onClose }: {
  thing?: PlaceThing;
  busy: boolean;
  onSave: (values: PlaceValues) => Promise<boolean>;
  onClose: () => void;
}) {
  const { t, language } = useLanguage();
  const said = useSaid();
  const was = thing ? said(thing.label) : '';
  const [name, setName] = useState(was);
  const [look, setLook] = useState(thing?.look ?? '');
  const [where, setWhere] = useState<PlaceWhere>(thing?.where ?? 'far');
  const save = async () => {
    const values: PlaceValues = {};
    // The other language's name stays as it was: only what was typed changes.
    if (name.trim() !== was) values.label = { ...(thing?.label ?? {}), [language === 'ko' ? 'ko' : 'en']: name.trim() };
    if (look.trim() !== (thing?.look ?? '')) values.look = look.trim();
    if (where !== 'wall' && where !== thing?.where) values.where = where;
    if (Object.keys(values).length === 0 || (await onSave(values))) onClose();
  };
  return (
    <div className="grid gap-2 rounded-xl border border-line bg-white/[0.02] p-3 md:grid-cols-[minmax(0,10rem)_minmax(0,1fr)_minmax(0,12rem)_auto] md:items-center">
      <Input aria-label={t('rc3_pplan_name')} placeholder={t('rc3_pplan_name')} value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
      <Input aria-label={t('rc3_pplan_look')} placeholder={t('rc3_pplan_look')} value={look} maxLength={200} onChange={(e) => setLook(e.target.value)} />
      <NativeSelect aria-label={t('rc3_pplan_where')} value={where} onChange={(e) => setWhere(e.target.value as PlaceWhere)}>
        {(where === 'wall' ? (['wall', ...WHERE] as PlaceWhere[]) : WHERE).map((w) => (
          <option key={w} value={w}>{t(WHERE_KEYS[w])}</option>
        ))}
      </NativeSelect>
      <div className="flex justify-end gap-1">
        <IconButton label={t('rc3_pplan_save')} size="icon-sm" disabled={busy || !name.trim()} onClick={() => void save()}><Check aria-hidden /></IconButton>
        <IconButton label={t('rc3_pplan_cancel')} size="icon-sm" onClick={onClose}><X aria-hidden /></IconButton>
      </div>
    </div>
  );
}

/** What differs in a picture, one plain sentence each. */
function Found({ check }: { check: PlacePictureCheck }) {
  const { t } = useLanguage();
  const said = useSaid();
  const lines = check.findings.map(({ kind, thing, unsure }) => {
    const whole = WHOLE_KEYS[kind];
    const name = thing ? said(thing) : whole ? t(whole) : '';
    return interpolate(t(unsure ? 'rc3_pplan_found_unsure' : FOUND_KEYS[kind]), { name });
  });
  if (lines.length === 0) return null;
  return (
    <ul className="space-y-0.5 text-xs leading-relaxed text-ink-muted">
      {[...new Set(lines)].map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

function Pictures({ pictures, name, before, looked }: { pictures: PlacePicture[]; name: string; before?: string | null; looked: boolean }) {
  const { t } = useLanguage();
  if (pictures.every((picture) => !picture.imageRef)) {
    return before ? (
      <figure className="max-w-2xl space-y-1.5">
        <div className="aspect-video overflow-hidden rounded-xl border border-line bg-black/40">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={before} alt={name} loading="lazy" className="h-full w-full object-cover" />
        </div>
        <figcaption className="text-xs text-ink-muted">{t('rc3_pplan_before')}</figcaption>
      </figure>
    ) : null;
  }
  return (
    <div className="grid gap-3 sm:grid-cols-2">
      {pictures.map((picture) => {
        const title = t(picture.view === 'in' ? 'rc3_pplan_view_in' : 'rc3_pplan_view_back');
        const check = checkOf(picture, looked);
        return (
          <figure key={picture.view} className="space-y-1.5">
            <div className="aspect-video overflow-hidden rounded-xl border border-line bg-black/40">
              {picture.imageRef ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={picture.imageRef} alt={`${name}: ${title}`} loading="lazy" className="h-full w-full object-cover" />
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-ink-subtle">{t('rc3_pplan_no_picture')}</div>
              )}
            </div>
            <figcaption className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
              {title}
              {picture.outOfDate && <StatusPill tone="neutral">{t('rc3_pplan_out_of_date')}</StatusPill>}
              {check && <StatusPill tone={CHECK_PILLS[check.status].tone}>{t(CHECK_PILLS[check.status].key)}</StatusPill>}
            </figcaption>
            {check && <Found check={check} />}
          </figure>
        );
      })}
    </div>
  );
}

/** One room: its pictures, what is in it by wall, and what it opens onto. */
function Room({ room, plan, locked, before }: { room: PlaceSummary; plan: UseRc3PlacePlan; locked: boolean; before?: string | null }) {
  const { t } = useLanguage();
  const said = useSaid();
  const [editing, setEditing] = useState<string | null>(null);
  const busy = locked || plan.sending !== null;
  const edit = (target: string, values: PlaceValues) => plan.change({ place: room.place, op: 'edit', target, values });
  const remove = (target: string) => void plan.change({ place: room.place, op: 'remove', target });
  const walls = ([...WHERE, 'wall'] as PlaceWhere[]).filter((w) => room.things.some((thing) => thing.where === w));

  const line = (opening: PlaceOpening) => {
    const key: TranslationKey =
      opening.kind === 'window' ? 'rc3_pplan_opens_window' : opening.opens === 'in' ? 'rc3_pplan_opens_in' : opening.opens === 'out' ? 'rc3_pplan_opens_out' : 'rc3_pplan_opens_way';
    return interpolate(t(key), { name: said(opening.label), place: said(opening.toLabel) });
  };

  return (
    <div className="space-y-4" data-testid={`place-plan-room-${room.place}`}>
      <Pictures pictures={room.pictures} name={said(room.label)} before={before} looked={plan.view?.looksAtPictures ?? false} />
      <section className="space-y-2">
        <h6 className="text-small font-semibold text-ink">{t('rc3_pplan_here')}</h6>
        {walls.map((wall) => (
          <div key={wall} className="grid gap-x-4 gap-y-1 md:grid-cols-[8rem_minmax(0,1fr)]">
            <p className="pt-1 text-xs text-ink-subtle">{t(WHERE_KEYS[wall])}</p>
            <ul className="space-y-1">
              {room.things.filter((thing) => thing.where === wall).map((thing) => (
                <li key={thing.id}>
                  {editing === thing.id ? (
                    <ThingForm thing={thing} busy={busy} onSave={(values) => edit(thing.id, values)} onClose={() => setEditing(null)} />
                  ) : (
                    <div className="group flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="text-small text-ink">{said(thing.label)}</span>
                      {thing.look && <span className="min-w-0 text-xs text-ink-muted">{thing.look}</span>}
                      <Source source={thing} />
                      <span className="ml-auto flex">
                        <IconButton size="icon-sm" disabled={busy} label={interpolate(t('rc3_pplan_edit'), { name: said(thing.label) })} onClick={() => setEditing(thing.id)}>
                          <Pencil aria-hidden />
                        </IconButton>
                        <IconButton size="icon-sm" disabled={busy} label={interpolate(t('rc3_pplan_remove'), { name: said(thing.label) })} onClick={() => remove(thing.id)}>
                          <Trash2 aria-hidden />
                        </IconButton>
                      </span>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
        {editing === '' ? (
          <ThingForm busy={busy} onSave={(values) => plan.change({ place: room.place, op: 'add', values: { where: 'far', ...values } })} onClose={() => setEditing(null)} />
        ) : (
          <Button variant="ghost" size="sm" disabled={busy} onClick={() => setEditing('')}>
            <Plus aria-hidden />
            {t('rc3_pplan_add')}
          </Button>
        )}
      </section>
      {room.opensOnto.length > 0 && (
        <section className="space-y-2">
          <h6 className="text-small font-semibold text-ink">{t('rc3_pplan_opens_title')}</h6>
          <ul className="space-y-1.5">
            {room.opensOnto.map((opening) => (
              <li key={opening.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-white/[0.02] px-3 py-1.5 text-small text-ink">
                <DoorOpen aria-hidden className="size-4 shrink-0 text-ink-subtle" />
                <span className="min-w-0">{line(opening)}</span>
                <Source source={opening} />
                {opening.opens && (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="ml-auto"
                    disabled={busy}
                    onClick={() => void edit(opening.id, { opens: opening.opens === 'in' ? 'out' : 'in' })}
                  >
                    {t('rc3_pplan_other_way')}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** The plan's entry for one place, or null while it has none: the page then shows the place as it was before the plan. */
export function plannedPlace(plan: UseRc3PlacePlan, place: string): PlaceSummary | null {
  return plan.view?.groups.find((g) => g.group.includes(place))?.places.find((p) => p.place === place) ?? null;
}

/**
 * One place on its Step 3 card (owner decision 2026-12-19): two pictures of it, what is in it, and what its doors open
 * onto, worked out from the script; each line says whether the story states it. Corrections are free and at once; only
 * working it out and drawing cost money, and both ask first (`lib/paid`). A space behind its door that the script never
 * names is shown folded under the place it belongs to. `place` is the place's script ID.
 */
export function PlacePlanCard({ place, plan, before, switchModel }: {
  place: string;
  plan: UseRc3PlacePlan;
  before?: string | null;
  /** #1200: offered when a drawing failed. */
  switchModel?: ReactNode;
}) {
  const { t } = useLanguage();
  const said = useSaid();
  const view = plan.view;
  if (!view) return null;

  const group = view.groups.find((g) => g.group.includes(place));
  const room = group?.places.find((p) => p.place === place);
  const open = view.open.includes(place);
  if (!room && !open) return null;

  const behind = room
    ? (group?.places.filter((p) => p.workedOut && room.opensOnto.some((o) => o.to === p.place)) ?? [])
    : [];
  const rooms = room ? [room, ...behind] : [];
  const todo = group?.toDraw.filter((p) => rooms.some((r) => r.place === p.room)).length ?? 0;
  const outOfDate = rooms.some((r) => r.pictures.some((p) => p.outOfDate));
  const drawingHere = plan.drawing && rooms.some((r) => view.pictures?.places?.includes(r.place));
  // While they are drawn again nothing is left to draw: the button keeps saying how many were asked for.
  const asked = drawingHere ? (view.pictures?.count ?? todo) : todo;
  const failure = plan.failure && (plan.failure.place === '' || rooms.some((r) => r.place === plan.failure?.place)) ? plan.failure : null;
  const failed = !plan.working && view.plan?.status === 'failed' && open;
  const drawFailed = !plan.drawing && view.pictures?.status === 'failed' && rooms.some((r) => view.pictures?.places?.includes(r.place));
  // A picture that is not as the list says is said before the person says yes; it never stops them.
  const differs = rooms.some((r) => r.pictures.some((p) => ['differs', 'missed'].includes(checkOf(p, false)?.status ?? '')));
  const usd = (n: number) => n.toFixed(2);

  return (
    <section className="space-y-5 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`place-plan-${place}`}>
      {open && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="min-w-0 flex-1 text-small text-ink-muted">
            {t(plan.working ? 'rc3_pplan_working' : room ? 'rc3_pplan_changed' : 'rc3_pplan_empty')}
          </p>
          <Button size="sm" variant="secondary" loading={plan.working || plan.sending === ''} disabled={plan.working || plan.sending !== null} onClick={() => void plan.make()}>
            {!plan.working && <Sparkles aria-hidden />}
            {interpolate(t(room ? 'rc3_pplan_make_again' : 'rc3_pplan_make'), { cost: usd(view.planUsd) })}
          </Button>
        </div>
      )}
      {room && <Room room={room} plan={plan} locked={plan.working || plan.drawing} before={before} />}
      {behind.map((space) => (
        <Disclosure key={space.place} variant="inline" title={interpolate(t('rc3_pplan_behind'), { name: said(space.label) })}>
          <Room room={space} plan={plan} locked={plan.working || plan.drawing} />
        </Disclosure>
      ))}
      {room && (todo > 0 || drawingHere) && (
        <div className="flex flex-wrap items-center justify-end gap-3">
          {drawingHere && (
            <p role="status" className="text-xs text-ink-muted">
              {interpolate(t('rc3_pplan_drawing'), { done: String(view.pictures?.done ?? 0), count: String(view.pictures?.count ?? todo) })}
            </p>
          )}
          <Button
            size="sm"
            loading={drawingHere || plan.sending === place}
            disabled={plan.working || plan.drawing || plan.sending !== null || todo === 0}
            onClick={() => void plan.draw(place, rooms.map((r) => r.place), todo)}
          >
            {!drawingHere && <ImagePlus aria-hidden />}
            {interpolate(t(outOfDate ? 'rc3_pplan_redraw' : 'rc3_pplan_draw'), { count: String(asked), cost: usd(asked * view.pictureUsd) })}
          </Button>
        </div>
      )}
      {room && todo === 0 && !drawingHere && rooms.some((r) => r.pictures.some((p) => p.imageRef)) && (
        // Nothing is out of date: the person only wants other pictures of the same list.
        <div className="flex justify-end">
          <Button
            size="sm"
            variant="ghost"
            loading={plan.sending === place}
            disabled={plan.working || plan.drawing || plan.sending !== null}
            onClick={() => void plan.draw(place, rooms.map((r) => r.place), rooms.reduce((n, r) => n + r.pictures.length, 0))}
          >
            <ImagePlus aria-hidden />
            {interpolate(t('rc3_pplan_draw_again'), {
              count: String(rooms.reduce((n, r) => n + r.pictures.length, 0)),
              cost: usd(rooms.reduce((n, r) => n + r.pictures.length, 0) * view.pictureUsd),
            })}
          </Button>
        </div>
      )}
      {room?.approval && !drawingHere && (
        // Owner, 2026-12-19: the storyboard is drawn only from what a person approved; a change here asks again.
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4" data-testid={`place-approval-${place}`}>
          <p className="min-w-0 flex-1 text-small text-ink-muted">
            {t(room.approval === 'approved' ? 'rc3_pplan_approved_hint' : room.approval === 'waiting' ? (differs ? 'rc3_pplan_approve_differs' : 'rc3_pplan_approve_hint') : 'rc3_pplan_approve_after')}
          </p>
          {room.approval === 'approved' ? (
            <StatusPill tone="ready">{t('rc3_pplan_approved')}</StatusPill>
          ) : room.approval === 'waiting' ? (
            <Button size="sm" loading={plan.sending === place} disabled={plan.working || plan.drawing || plan.sending !== null} onClick={() => void plan.approve(place)}>
              <Check aria-hidden />
              {t('rc3_pplan_approve')}
            </Button>
          ) : null}
        </div>
      )}
      {(failure || failed || drawFailed) && (
        <p role="alert" className="text-xs text-status-failed">
          {t(failure ? FAILURE_KEYS[failure.why] : failed ? 'rc3_pplan_fail_plan' : 'rc3_pplan_fail_draw')}
        </p>
      )}
      {drawFailed && switchModel}
    </section>
  );
}
