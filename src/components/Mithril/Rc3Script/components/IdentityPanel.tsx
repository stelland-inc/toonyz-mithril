'use client';

import { useEffect, useRef, useState } from 'react';
import { Check, Scissors, ScanFace, X } from 'lucide-react';

import { Button, Checkbox, Input, NativeSelect, cn } from '@/ui';
import { StatusPill, UnsavedNote, type StatusTone } from '@/features/studio/Workspace';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { isFaceHidden, leadsTo, type Rc3CropKind, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';
import type { UseRc3Identity } from '../hooks/useRc3Identity';
import { spellId } from '../utils/entityLabels';
import { step3ColourDetail } from '../utils/step3Names';

const CROP_KEYS: Record<Rc3CropKind, TranslationKey> = {
  face: 'rc3_identity_crop_face',
  body: 'rc3_identity_crop_body',
  torso: 'rc3_identity_crop_torso',
};
const STATUS_TONES: Record<string, StatusTone> = { auto: 'neutral', approved: 'ready', rejected: 'failed' };
const STATUS_KEYS: Record<string, TranslationKey> = {
  auto: 'rc3_identity_status_auto',
  approved: 'rc3_identity_status_approved',
  rejected: 'rc3_identity_status_rejected',
};

/**
 * Step 3 M0 (S3-005): the glossary lists this character with other versions of one person. No version is ranked or
 * suggested as the base (fix pass 3): the panel shows the versions, what is saved, and lets the PD choose a base,
 * which only fills the form; Save links. Fix pass 4: no list ever offers a base whose saved links lead back to this
 * card, and a form that would make a new loop cannot be saved. Fix pass 5: the server checks and writes in one
 * transaction; the PD's edits survive a refused or failed save; a saved base is kept as it is (no sheet now, or links
 * already looping as saved) while the other fields are saved.
 */
export interface SameEntityHint {
  /** The other versions of this person (character cards of this run), in glossary order. */
  otherVersionIds: string[];
  /** Those of them that have a sheet, so they can be chosen as the base (the list offers drawn characters only). */
  drawnIds: string[];
  /**
   * A name for every character card that tells it apart from every other one (versions of one person share their
   * glossary name, so "나린" alone is never enough): the page's display name, with the ID added if still shared.
   */
  names: Record<string, string>;
}

/**
 * Fix pass 5: the form, and the saved record (values and version) it started from. Fix pass 7: and the project whose
 * list it started on, so a form is never carried into another project's list. F9-1b: `held` says a conflict box has
 * been shown over this form (a record newer than its basis was judged against it and the form kept). It stays until the
 * PD chooses Keep my changes or Use the saved settings (the owner's decision of 2026-11-23, option A: also when a later
 * saved record has the same values as the form; the box then says so). Besides the PD's choice, only another project's
 * list or this card's own stored save replace the form and clear it. While it is set, the box stays on screen and the
 * form never follows a newer record on its own, even when it equals its basis (a change made back during a save):
 * later records only become the saved record the box shows and the choice works against.
 */
interface FormState {
  draft: Rc3IdentityRecord;
  basis: { form: Rc3IdentityRecord; version: number };
  project: string | null;
  held?: boolean;
}

/**
 * Fix pass 8 (N1): one press of Save: the form sent, the version it was based on, the project's list it was sent
 * from, and (once known) whether the server stored it. F9-1: 'stale' is a save the server refused with 409 (the record
 * was saved again since the form started); `newerJudged` says a record newer than `version` has been judged with this
 * mark in place.
 */
interface Sent {
  form: Rc3IdentityRecord;
  version: number;
  project: string | null;
  outcome?: 'stored' | 'failed' | 'stale';
  newerJudged?: boolean;
}

const toForm = (saved: Rc3IdentityRecord | null): Rc3IdentityRecord => ({
  inheritsFrom: saved?.inheritsFrom ?? null,
  ageNote: saved?.ageNote ?? '',
  constraints: saved?.constraints ?? [],
});

/** The fields the PD edits, compared as the server stores them (the age note trimmed; the face rule on or off). */
const sameForm = (a: Rc3IdentityRecord, b: Rc3IdentityRecord): boolean =>
  (a.inheritsFrom ?? null) === (b.inheritsFrom ?? null) &&
  a.ageNote.trim() === b.ageNote.trim() &&
  isFaceHidden(a) === isFaceHidden(b);

const formKey = (form: Rc3IdentityRecord, version: number): string =>
  JSON.stringify([form.inheritsFrom ?? null, form.ageNote, isFaceHidden(form), version]);

const withFace = (constraints: Rc3IdentityRecord['constraints'], hidden: boolean): Rc3IdentityRecord['constraints'] =>
  hidden
    ? [...constraints.filter((c) => c.kind !== 'face_hidden'), { kind: 'face_hidden' }]
    : constraints.filter((c) => c.kind !== 'face_hidden');

/**
 * Fix pass 8 (N1): the form once this card's own save is stored. Three forms meet here: the saved record before the
 * save (no longer used), the form sent (`sent`), and the form now (`now`, which the PD may have changed while the save
 * was on its way). Field by field, the form sent is the line between the two: a field the PD changed after pressing
 * Save keeps the PD's value (even when that is the value saved before), and every other field takes the value the
 * server stored (`stored`, cleaned by the server).
 */
function afterOwnSave(now: Rc3IdentityRecord, sent: Rc3IdentityRecord, stored: Rc3IdentityRecord): Rc3IdentityRecord {
  const baseChanged = (now.inheritsFrom ?? null) !== (sent.inheritsFrom ?? null);
  const ageChanged = now.ageNote !== sent.ageNote;
  const faceChanged = isFaceHidden(now) !== isFaceHidden(sent);
  return {
    inheritsFrom: baseChanged ? (now.inheritsFrom ?? null) : (stored.inheritsFrom ?? null),
    ageNote: ageChanged ? now.ageNote : stored.ageNote,
    constraints: faceChanged ? withFace(stored.constraints, isFaceHidden(now)) : stored.constraints,
  };
}

/**
 * Audit P1.3 (intent rc3-a-character-is-one-busy-image): one character's identity assets on the sheets
 * step. It shows the crops cut from the sheet, which keyframes and clips receive in its place, and
 * lets the PD approve or reject them. It also holds the source constraint "the face is never shown",
 * and which other character this one is a variant of (child, adult), with an age note.
 */
export function IdentityPanel({
  entityId,
  drawn,
  others,
  identity,
  sameEntity,
  nameOf: pageName,
  spellName = spellId,
  faceHiddenInStory = false,
  cropsInStep3 = false,
}: {
  entityId: string;
  drawn: boolean;
  /** Every other character: id and label, for the variant link. */
  others: Array<{ id: string; label: string }>;
  identity: UseRc3Identity;
  /** Step 3 M0 (S3-005): the glossary's same-person suggestion for this character; absent with the switch off. */
  sameEntity?: SameEntityHint | null;
  /**
   * S3-005 final pass: the name the page shows for a character card, by ID (the card's identity box uses the same), so
   * the panel names every character as the page does, never by its ID. Undefined for an ID that is not a card here.
   * Absent: each character is named by its label and ID, as before.
   */
  nameOf?: (entityId: string) => string | undefined;
  /**
   * Step 3 raw-ID follow-up (E2): how a base outside the page with no sheet name is spelled out (with `nameOf`). Absent:
   * `spellId`, as before.
   */
  spellName?: (entityId: string) => string;
  /**
   * S3-004b CP4.3 (owner decision O-12): the story says this character's face is hidden. The panel suggests ticking the
   * face-hidden box; it never ticks or saves it itself: the PD ticks it (or presses the suggestion, which only ticks the
   * box in the form) and saves, as with any change here. Absent or false (the guard off): nothing is suggested.
   */
  faceHiddenInStory?: boolean;
  /**
   * CC-2 phase review L-b: with the approved crops on, drawing uses only the crops approved on the Step 3 card of each
   * approved look, so this panel's crops (the shared cache) are not shown or decided here.
   */
  cropsInStep3?: boolean;
}) {
  const { t } = useLanguage();
  const row = identity.list?.rows.find((r) => r.entityId === entityId) ?? null;
  const saved = identity.list?.records?.[entityId] ?? null;
  const findings = (identity.list?.findings ?? []).filter((f) => f.entityId === entityId);
  const busy = identity.busy.includes(entityId);
  // Fix pass 5: the form (the draft) is kept apart from what is saved. A newer saved record (this card's own save, a
  // re-read after a refusal, another card or another person) replaces the form only while the form holds no edits of
  // its own, or already equals it. Otherwise the PD's edits stay, and the form says the record was saved again since
  // (`conflict`). `basis` is the saved record the form started from; Save sends its version, and the server writes
  // nothing if the record was saved again since (RECORD_CHANGED), so a stale form never overwrites newer settings.
  // Fix pass 6: while no list is read (`identity.list` is null), `saved` is not "nothing saved" but unknown, so the form
  // is never compared with the empty placeholder then; it waits for a read list.
  const loaded = identity.list !== null;
  const project = identity.listProject ?? null;
  const savedForm = toForm(saved);
  const savedVersion = saved?.version ?? 0;
  const savedKey = formKey(savedForm, savedVersion);
  const [form, setForm] = useState<FormState>(() => ({
    draft: savedForm,
    basis: { form: savedForm, version: savedVersion },
    project,
  }));
  // Fix pass 7: the form this card last sent to Save and the version it was based on. Fix pass 8 (N1, N6): a save
  // writes only its own outcome here, never clears the mark (an earlier save finishing late can therefore never touch a
  // later one's). Fix pass 9 (F8-2): set only for a save the hook accepted and sent (its `onSent`), never by a press
  // the hook refused; a later accepted save replaces it. While the mark is in place, the sync below judges every
  // record with it: an edit made after Save, even a change back to the value saved before, is never taken for "no
  // edits" and replaced by a newer record. The mark is retired:
  // - by the sync below: when this save's stored record reaches the card's list (its reply or any read); when a
  //   failed save is judged together with a record change; when a stored save is overtaken by a newer record; when a
  //   save refused with 409 is judged together with a record newer than its base (F9-1); on another project's list;
  // - otherwise in the first commit after the save's promise settled (fix pass 9, F8-1): the hook settles a save after
  //   the records it applied are in its state (the stored record, the read after the save, the read after a refusal),
  //   and React renders those updates no later than this one, so the sync has judged each of them with the mark first.
  //   So a save that failed (network, 500, a 422) and brought no record change no longer holds a clean form against an
  //   unrelated later record;
  // - except (F9-1) a save refused with 409 when no record newer than its base has been judged yet: the read after the
  //   409 may have failed, or been overtaken by a later read that answers after the save settled, so the record that
  //   explains the 409 is still to come. That mark stays until such a record is judged with it (a "Read again", a
  //   background read), a later accepted save replaces it, or another project's list arrives. A read that brings the
  //   unchanged base version resolves nothing.
  const submitted = useRef<Sent | null>(null);
  // Fix pass 9 (F8-1): moves on each time a save this card sent settles, so the panel renders once more after it.
  const [settled, setSettled] = useState(0);
  useEffect(() => {
    if (!loaded) return;
    const sent = submitted.current?.project === project ? submitted.current : null;
    // F9-1: a record newer than the save's base, judged now with the mark in place.
    if (sent && savedVersion > sent.version) sent.newerJudged = true;
    // This card's own save, stored: the server writes version base + 1 from the form sent, cleaned (fix pass 5). A save
    // the server refused (failed, or 409) is never taken for it.
    const ownSave =
      sent &&
      sent.outcome !== 'failed' &&
      sent.outcome !== 'stale' &&
      savedVersion === sent.version + 1 &&
      sameForm(savedForm, sent.form)
        ? sent
        : null;
    const overtaken = sent?.outcome === 'stored' && savedVersion > sent.version + 1;
    // F9-1: a 409 is resolved once a record newer than its base is judged here.
    const conflictJudged = sent?.outcome === 'stale' && savedVersion > sent.version;
    if (submitted.current && (!sent || ownSave || sent.outcome === 'failed' || overtaken || conflictJudged)) {
      submitted.current = null;
    }
    setForm((f) => {
      const fresh: FormState = { draft: savedForm, basis: { form: savedForm, version: savedVersion }, project };
      // Fix pass 7: a form started on another project's list is never carried over.
      if (f.project !== project) return fresh;
      // Fix pass 8 (N1): checked first. The stored record is the form's new basis (no conflict), and what the PD
      // changed after pressing Save stays a draft on it, field by field, even a change back to the earlier value.
      if (ownSave) {
        return { draft: afterOwnSave(f.draft, ownSave.form, savedForm), basis: { form: savedForm, version: savedVersion }, project };
      }
      // A record equal to the form leaves nothing to choose between, so the form follows it; but not while a conflict
      // box shown over this form is still open (F9-1b, the owner's option A): only the PD's choice closes it.
      if (!f.held && sameForm(f.draft, savedForm)) return fresh;
      // A form with no edits of its own follows a newer record; but not around this card's save (fix pass 8, N1): from
      // Save until the save's outcome has been judged, the form holds what the PD wants (perhaps a change back to the
      // value saved before), which a newer record must not replace: it is a conflict, and the PD decides. Nor (F9-1b)
      // while a conflict box shown over this form is still open.
      if (!sent && !f.held && sameForm(f.draft, f.basis.form)) return fresh;
      // The form is kept against this record. If the record is not the one the form started from, the conflict box
      // shows (see `conflict` below), and F9-1b: it stays open over later records until the PD chooses.
      if (!f.held && f.basis.version !== savedVersion) return { ...f, held: true };
      return f;
    });
    // savedKey stands for savedForm and savedVersion (a re-read gives new arrays with the same values).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedKey, loaded, project]);
  // Fix pass 9 (F8-1): declared after the sync, so in a commit that has both it runs second. A mark whose save has
  // settled is retired here; a mark of a later save (still on its way, no outcome yet) is left alone; and (F9-1) a
  // save refused with 409 whose newer record has not been judged yet keeps its mark (see `submitted`).
  useEffect(() => {
    const sent = submitted.current;
    if (!sent?.outcome) return;
    if (sent.outcome === 'stale' && !sent.newerJudged) return;
    submitted.current = null;
  }, [settled]);
  const draft = form.draft;
  const setDraft = (next: Rc3IdentityRecord) => setForm((f) => ({ ...f, draft: next }));

  if (!identity.list) return null;
  const crops = row?.crops ?? null;
  const dirty = !sameForm(draft, savedForm);
  // F9-1b (option A): an open conflict stays on screen until the PD chooses, also when the saved record now has the
  // same values as the form (the box then says so, and either choice leaves nothing unsaved).
  const conflict = (dirty || form.held === true) && form.basis.version !== savedVersion;
  // S3-005: the versions of this person, read from SAVED records only (a choice in this form is shown as unsaved
  // below the select; drafts on other cards never count). No list offers a base whose saved links already lead back
  // to this card, directly or through others (that would make a loop).
  const records = identity.list?.records ?? {};
  const nameOf = (id: string) => {
    const shown = sameEntity?.names[id] ?? pageName?.(id);
    if (shown) return shown;
    if (pageName) {
      // A base that is not a card on this page (renamed, or outside this run's cast): the name its sheet has, else its
      // ID spelled out as words; never the raw ID.
      const listed = identity.list?.rows.find((r) => r.entityId === id)?.name?.trim();
      // Step 3 raw-ID follow-up (E2, review L2): a sheet name that is only the ID spelled out is spelled the page's way,
      // as the card's identity box does, so the two always agree.
      return listed && listed !== id && listed !== spellId(id) ? listed : spellName(id);
    }
    const label = others.find((o) => o.id === id)?.label ?? identity.list?.rows.find((r) => r.entityId === id)?.name;
    return label && label !== id ? `${label} · ${id}` : id;
  };
  const leadsHere = (id: string) => leadsTo(id, entityId, records);
  const offered = others.filter((o) => !leadsHere(o.id));
  const isOffered = (id: string) => offered.some((o) => o.id === id);
  const savedBase = saved?.inheritsFrom ?? null;
  // What is wrong with the base in the form now, if anything, judged as the server judges it (fix pass 5): a base
  // equal to the saved one is unchanged, so it is kept and the other fields can be saved, even when it has no sheet
  // here now ('unavailable') or the saved links already go round in a circle ('storedLoop'); a NEW or CHANGED base
  // that would make a loop ('loop') or has no sheet here ('unavailable') cannot be saved.
  const problem: 'loop' | 'storedLoop' | 'unavailable' | null = !draft.inheritsFrom
    ? null
    : leadsHere(draft.inheritsFrom)
      ? draft.inheritsFrom === savedBase
        ? 'storedLoop'
        : 'loop'
      : others.some((o) => o.id === draft.inheritsFrom)
        ? null
        : 'unavailable';
  const blocked = conflict || problem === 'loop' || (problem === 'unavailable' && draft.inheritsFrom !== savedBase);
  const group = (() => {
    if (!sameEntity || sameEntity.otherVersionIds.length === 0) return null;
    return {
      savedBase,
      baseOfBase: savedBase ? (records[savedBase]?.inheritsFrom ?? null) : null,
      linkedHere: sameEntity.otherVersionIds.filter((id) => records[id]?.inheritsFrom === entityId),
      choices:
        savedBase || draft.inheritsFrom
          ? []
          : sameEntity.otherVersionIds.filter((id) => sameEntity.drawnIds.includes(id) && isOffered(id)),
      undrawn: sameEntity.otherVersionIds.filter((id) => !sameEntity.drawnIds.includes(id) && id !== savedBase),
    };
  })();
  const unsavedBase = draft.inheritsFrom && draft.inheritsFrom !== savedBase ? draft.inheritsFrom : null;
  // The one line under the select: what is true of the link now. Saved and unsaved are always named apart: a new
  // choice beside a saved link says the saved link stays until Save replaces it.
  const variantLine: { key: TranslationKey; vars: Record<string, string>; warn?: boolean } | null =
    problem === 'loop' && unsavedBase
      ? { key: 'rc3_identity_variant_loop', vars: { base: unsavedBase }, warn: true }
      : problem === 'unavailable' && unsavedBase
        ? { key: 'rc3_identity_variant_unavailable_unsaved', vars: { base: unsavedBase }, warn: true }
        : unsavedBase && savedBase
          ? { key: 'rc3_identity_variant_hint_replace', vars: { base: unsavedBase, saved: savedBase } }
          : unsavedBase
            ? { key: 'rc3_identity_variant_hint_unsaved', vars: { base: unsavedBase } }
            : problem === 'storedLoop' && savedBase
              ? { key: 'rc3_identity_variant_loop_saved', vars: { base: savedBase }, warn: true }
              : problem === 'unavailable' && savedBase
                ? { key: 'rc3_identity_variant_unavailable', vars: { base: savedBase }, warn: true }
                : savedBase && draft.inheritsFrom
                  ? { key: 'rc3_identity_variant_hint', vars: { base: savedBase } }
                  : savedBase
                    ? { key: 'rc3_identity_variant_hint_unlink', vars: { base: savedBase } }
                    : null;
  const refusal = identity.error?.entityId === entityId ? identity.error.refusal : undefined;
  const savedSummary = [
    `${t('rc3_identity_variant_of')}: ${savedBase ? nameOf(savedBase) : t('rc3_identity_variant_none')}`,
    `${t('rc3_identity_age_label')}: ${savedForm.ageNote.trim() || '—'}`,
    ...(isFaceHidden(saved) ? [t('rc3_identity_face_hidden')] : []),
  ].join(' · ');

  return (
    <section className="space-y-4 rounded-2xl border border-line bg-white/[0.02] p-4" data-testid={`identity-${entityId}`}>
      <header className="flex items-start gap-3">
        <span aria-hidden className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-brand/15 text-brand-strong [&_svg]:size-4">
          <ScanFace />
        </span>
        <div className="min-w-0">
          <h5 className="text-small font-semibold text-ink">{t('rc3_identity_title')}</h5>
          <p className="text-[12px] leading-snug text-ink-subtle">{t('rc3_identity_hint')}</p>
        </div>
      </header>

      {drawn && cropsInStep3 && (
        <p className="text-xs leading-snug text-ink-muted" data-testid={`identity-crops-in-step3-${entityId}`}>
          {t('rc3_identity_crops_in_step3')}
        </p>
      )}

      {drawn && !cropsInStep3 && (
        <div className="space-y-3">
          {crops ? (
            <>
              <div className="flex flex-wrap gap-3">
                {(Object.keys(CROP_KEYS) as Rc3CropKind[]).map((kind) =>
                  crops.crops[kind] ? (
                    <figure key={kind} className="w-24 space-y-1.5">
                      <div className="flex aspect-[3/4] items-center justify-center overflow-hidden rounded-xl border border-line bg-black/30">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img src={crops.crops[kind]} alt={t(CROP_KEYS[kind])} className="h-full w-full object-contain" />
                      </div>
                      <figcaption className="text-center text-[11px] text-ink-muted">{t(CROP_KEYS[kind])}</figcaption>
                    </figure>
                  ) : null
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <StatusPill tone={STATUS_TONES[crops.status] ?? 'neutral'} testId={`identity-status-${entityId}`}>
                  {t(STATUS_KEYS[crops.status] ?? 'rc3_identity_status_auto')}
                </StatusPill>
                {!row?.usable && <span className="text-xs text-status-draft">{t('rc3_identity_not_usable')}</span>}
                {crops.printedText && <span className="text-xs text-status-draft">{t('rc3_identity_printed_text')}</span>}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button variant="secondary" size="sm" disabled={busy || crops.status === 'approved'} onClick={() => void identity.decide(entityId, 'approved')}>
                  <Check aria-hidden />
                  {t('rc3_identity_approve')}
                </Button>
                <Button variant="ghost" size="sm" disabled={busy || crops.status === 'rejected'} onClick={() => void identity.decide(entityId, 'rejected')}>
                  <X aria-hidden />
                  {t('rc3_identity_reject')}
                </Button>
                <Button variant="ghost" size="sm" disabled={busy} onClick={() => void identity.cut(entityId, true)}>
                  <Scissors aria-hidden />
                  {t('rc3_identity_recut')}
                </Button>
              </div>
            </>
          ) : (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-line-strong px-3.5 py-3">
              <span className="text-xs leading-snug text-ink-muted">{t('rc3_identity_no_crops')}</span>
              <Button variant="secondary" size="sm" loading={busy} onClick={() => void identity.cut(entityId)}>
                {!busy && <Scissors aria-hidden />}
                {t('rc3_identity_cut')}
              </Button>
            </div>
          )}
        </div>
      )}

      {/* How this character is drawn: its own small form, saved with the button below it. */}
      <div className="space-y-3.5 border-t border-line pt-4">
        <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-ink-subtle">{t('rc3_identity_settings')}</div>

        {sameEntity && group && (
          // Step 3 M0 (S3-005): the glossary's versions of this person. Nothing is ranked; a choice fills the form only.
          <div className="space-y-2 rounded-xl border border-brand/30 bg-brand/[0.06] px-3.5 py-3" data-testid={`identity-same-person-${entityId}`}>
            <p className="text-[12px] leading-snug text-ink">
              {interpolate(t('rc3_identity_same_person_versions'), { others: sameEntity.otherVersionIds.map(nameOf).join(', ') })}
            </p>
            {(group.savedBase || group.linkedHere.length > 0) && (
              <ul className="space-y-0.5 text-[12px] leading-snug text-ink" data-testid={`identity-same-person-links-${entityId}`}>
                {group.savedBase && (
                  <li>{interpolate(t('rc3_identity_same_person_saved_base'), { base: nameOf(group.savedBase) })}</li>
                )}
                {group.savedBase && group.baseOfBase && (
                  <li>
                    {interpolate(t('rc3_identity_same_person_base_linked'), {
                      base: nameOf(group.savedBase),
                      next: nameOf(group.baseOfBase),
                    })}
                  </li>
                )}
                {group.linkedHere.length > 0 && (
                  <li>{interpolate(t('rc3_identity_same_person_saved_here'), { names: group.linkedHere.map(nameOf).join(', ') })}</li>
                )}
              </ul>
            )}
            {group.choices.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {group.choices.map((id) => (
                  <Button
                    key={id}
                    variant="secondary"
                    size="sm"
                    data-testid={`identity-same-person-use-${entityId}-${id}`}
                    disabled={busy}
                    onClick={() => setDraft({ ...draft, inheritsFrom: id })}
                  >
                    {interpolate(t('rc3_identity_same_person_use'), { reference: nameOf(id) })}
                  </Button>
                ))}
              </div>
            )}
            {group.undrawn.length > 0 && (
              <p className="text-[12px] leading-snug text-ink-muted">
                {interpolate(t('rc3_identity_same_person_not_drawn'), { names: group.undrawn.map(nameOf).join(', ') })}
              </p>
            )}
            {!group.savedBase && <p className="text-[11px] leading-snug text-ink-subtle">{t('rc3_identity_same_person_note')}</p>}
          </div>
        )}

        <label className="flex cursor-pointer items-start gap-3">
          <Checkbox
            data-testid={`identity-face-hidden-${entityId}`}
            wrapperClassName="mt-0.5"
            checked={isFaceHidden(draft)}
            onChange={(e) =>
              setDraft({
                ...draft,
                constraints: e.target.checked
                  ? [...draft.constraints.filter((c) => c.kind !== 'face_hidden'), { kind: 'face_hidden' }]
                  : draft.constraints.filter((c) => c.kind !== 'face_hidden'),
              })
            }
          />
          <span className="min-w-0">
            <span className="block text-small text-ink">{t('rc3_identity_face_hidden')}</span>
            <span className="block text-[12px] leading-snug text-ink-subtle">{t('rc3_identity_face_hidden_hint')}</span>
          </span>
        </label>
        {faceHiddenInStory && !isFaceHidden(draft) && !isFaceHidden(saved) && (
          // S3-004b CP4.3 (O-12): a suggestion only. Pressing it ticks the box in the form; nothing is saved until the PD
          // saves, so the constraint is never set without the PD.
          <div
            role="note"
            className="ml-7 space-y-2 rounded-xl border border-line bg-white/[0.03] px-3 py-2.5"
            data-testid={`identity-face-hidden-suggest-${entityId}`}
          >
            <p className="text-[12px] leading-relaxed text-ink-muted">{t('rc3_identity_face_hidden_suggest')}</p>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              disabled={busy}
              data-testid={`identity-face-hidden-suggest-tick-${entityId}`}
              onClick={() =>
                setDraft({
                  ...draft,
                  constraints: [...draft.constraints.filter((c) => c.kind !== 'face_hidden'), { kind: 'face_hidden' }],
                })
              }
            >
              {t('rc3_identity_face_hidden_suggest_tick')}
            </Button>
          </div>
        )}

        <div className={cn('grid gap-3', draft.inheritsFrom && 'sm:grid-cols-2')}>
          <label className="flex min-w-0 flex-col gap-1.5">
            <span className="text-small font-medium text-ink-muted">{t('rc3_identity_variant_of')}</span>
            <NativeSelect
              size="sm"
              data-testid={`identity-variant-${entityId}`}
              value={draft.inheritsFrom ?? ''}
              onChange={(e) => setDraft({ ...draft, inheritsFrom: e.target.value || null })}
            >
              <option value="">{t('rc3_identity_variant_none')}</option>
              {draft.inheritsFrom && !isOffered(draft.inheritsFrom) && (
                // The base in the form when the list cannot offer it is shown as it is, never as "None".
                <option value={draft.inheritsFrom} disabled data-testid={`identity-variant-held-${entityId}`}>
                  {interpolate(
                    t(
                      problem === 'loop'
                        ? 'rc3_identity_variant_option_loop'
                        : problem === 'storedLoop'
                          ? 'rc3_identity_variant_option_loop_saved'
                          : 'rc3_identity_variant_option_unavailable'
                    ),
                    { base: nameOf(draft.inheritsFrom) }
                  )}
                </option>
              )}
              {offered.map((o) => (
                // Sandbox QA 2026-11-15: a child and an adult share a display name (나린, 나린); the id tells them apart.
                <option key={o.id} value={o.id}>
                  {pageName ? nameOf(o.id) : o.label === o.id ? o.id : `${o.label} · ${o.id}`}
                </option>
              ))}
            </NativeSelect>
          </label>
          {draft.inheritsFrom && (
            <label className="flex min-w-0 flex-col gap-1.5">
              <span className="text-small font-medium text-ink-muted">{t('rc3_identity_age_label')}</span>
              <Input
                data-testid={`identity-age-${entityId}`}
                className="h-9 rounded-lg px-3 text-small"
                placeholder={t('rc3_identity_age_placeholder')}
                maxLength={120}
                value={draft.ageNote}
                onChange={(e) => setDraft({ ...draft, ageNote: e.target.value })}
              />
            </label>
          )}
        </div>
        {variantLine && (
          // What is true now. A saved link is a stored reference, never a promise about the next draw; a choice not
          // yet saved is said to be unsaved, and a saved link beside it to stay until Save; a base that cannot be used
          // here, or would make a loop, or already loops as saved, says so.
          <p
            className={cn('text-[12px] leading-snug', variantLine.warn ? 'text-status-draft' : 'text-ink-subtle')}
            data-testid={`identity-variant-hint-${entityId}`}
          >
            {interpolate(
              t(variantLine.key),
              Object.fromEntries(Object.entries(variantLine.vars).map(([k, id]) => [k, nameOf(id)]))
            )}
          </p>
        )}
        {conflict && (
          // Fix pass 5: saved again since this form started; the PD's edits stay until the PD decides.
          <div
            className="space-y-2 rounded-xl border border-status-draft/40 bg-status-draft/10 px-3.5 py-3"
            data-testid={`identity-conflict-${entityId}`}
          >
            <p className="text-[12px] leading-snug text-ink">
              {interpolate(t(dirty ? 'rc3_identity_conflict' : 'rc3_identity_conflict_same'), { saved: savedSummary })}
            </p>
            <div className="flex flex-wrap gap-2">
              <Button
                variant="secondary"
                size="sm"
                data-testid={`identity-conflict-keep-${entityId}`}
                onClick={() => setForm((f) => ({ ...f, basis: { form: savedForm, version: savedVersion }, held: false }))}
              >
                {t('rc3_identity_conflict_keep')}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                data-testid={`identity-conflict-discard-${entityId}`}
                onClick={() => setForm({ draft: savedForm, basis: { form: savedForm, version: savedVersion }, project })}
              >
                {t('rc3_identity_conflict_discard')}
              </Button>
            </div>
          </div>
        )}

        {identity.listState === 'stale' && (
          // Fix pass 7: the list could not be read again, so what is shown may be out of date; a save the server
          // confirmed for this card is said to be saved. The PD can read it again (no automatic retry).
          <div
            className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-status-draft/40 bg-status-draft/10 px-3.5 py-2.5"
            data-testid={`identity-stale-${entityId}`}
          >
            <p className="min-w-0 text-[12px] leading-snug text-ink">
              {t(
                identity.lastSaved?.entityId === entityId && identity.lastSaved.version === savedVersion
                  ? 'rc3_identity_saved_list_stale'
                  : 'rc3_identity_list_stale'
              )}
            </p>
            <Button
              variant="secondary"
              size="sm"
              disabled={busy}
              data-testid={`identity-reload-${entityId}`}
              onClick={() => void identity.reload()}
            >
              {t('rc3_identity_list_reload')}
            </Button>
          </div>
        )}
        <div className="flex flex-wrap items-center justify-end gap-3 rounded-xl bg-white/[0.03] px-3 py-2">
          {dirty && (
            <span className="mr-auto flex items-center gap-2 text-xs text-ink-muted">
              <UnsavedNote>{t('studio_form_unsaved')}</UnsavedNote>
            </span>
          )}
          <Button
            size="sm"
            disabled={busy || !dirty || blocked}
            onClick={() => {
              // Fix pass 9 (F8-2): the hook alone decides whether this press is sent (one action per card, fix pass
              // 8); the button is disabled while the card is busy. The form sent is recorded only through `onSent`,
              // in the same synchronous step in which the hook claims the card, so a press the hook refuses (a second
              // press in the same turn, before the button is re-rendered disabled) records nothing and replaces nothing.
              const sent: Sent = { form: draft, version: form.basis.version, project };
              let accepted = false;
              let staleForm = false;
              void identity
                .saveRecord(
                  entityId,
                  draft,
                  form.basis.version,
                  () => {
                    accepted = true;
                    submitted.current = sent;
                  },
                  // F9-1: refused with 409 (saved again since): resolved only once a newer record is judged.
                  (refusal) => {
                    if (refusal === 'changed') staleForm = true;
                  }
                )
                .then((stored) => {
                  if (!accepted) return;
                  // This save's own outcome, on its own mark only (see `submitted`); then one more render (F8-1).
                  sent.outcome = stored ? 'stored' : staleForm ? 'stale' : 'failed';
                  setSettled((n) => n + 1);
                });
            }}
          >
            {t('rc3_identity_save')}
          </Button>
        </div>
      </div>

      {findings.map((f) => (
        <p key={f.code} className="text-xs text-status-draft" data-testid={`identity-finding-${entityId}`}>
          {interpolate(t(f.code === 'VARIANT_HAIR_COLOUR' ? 'rc3_identity_variant_hair' : 'rc3_identity_variant_eyes'), {
            // Step 3 raw-ID follow-up (E3): the backend's colour words in the page's language; anything else as sent.
            detail: step3ColourDetail(t, f.detail),
          })}
        </p>
      ))}
      {identity.error?.entityId === entityId && (
        <p className="text-xs text-status-failed" data-testid={`identity-error-${entityId}`}>
          {refusal === 'loop'
            ? t('rc3_identity_error_loop')
            : refusal === 'unknown_base'
              ? t('rc3_identity_error_unknown_base')
              : refusal === 'changed'
                ? t('rc3_identity_error_changed')
                : refusal === 'busy'
                  ? t('rc3_identity_error_busy')
                  : identity.error.message}
        </p>
      )}
    </section>
  );
}
