'use client';

import { useEffect, useState } from 'react';
import { Check, Scissors, ScanFace, X } from 'lucide-react';

import { Button, Checkbox, Input, NativeSelect, cn } from '@/ui';
import { StatusPill, UnsavedNote, type StatusTone } from '@/features/studio/Workspace';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { isFaceHidden, type Rc3CropKind, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';
import type { UseRc3Identity } from '../hooks/useRc3Identity';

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
}: {
  entityId: string;
  drawn: boolean;
  /** Every other character: id and label, for the variant link. */
  others: Array<{ id: string; label: string }>;
  identity: UseRc3Identity;
}) {
  const { t } = useLanguage();
  const row = identity.list?.rows.find((r) => r.entityId === entityId) ?? null;
  const saved = identity.list?.records?.[entityId] ?? null;
  const findings = (identity.list?.findings ?? []).filter((f) => f.entityId === entityId);
  const busy = identity.busy === entityId;
  const [draft, setDraft] = useState<Rc3IdentityRecord>({ inheritsFrom: null, ageNote: '', constraints: [] });

  useEffect(() => {
    setDraft({
      inheritsFrom: saved?.inheritsFrom ?? null,
      ageNote: saved?.ageNote ?? '',
      constraints: saved?.constraints ?? [],
    });
  }, [saved?.inheritsFrom, saved?.ageNote, saved?.constraints, saved?.version]);

  if (!identity.list) return null;
  const crops = row?.crops ?? null;
  const dirty =
    (draft.inheritsFrom ?? null) !== (saved?.inheritsFrom ?? null) ||
    draft.ageNote !== (saved?.ageNote ?? '') ||
    isFaceHidden(draft) !== isFaceHidden(saved);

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

      {drawn && (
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
              {others.map((o) => (
                // Sandbox QA 2026-11-15: a child and an adult share a display name (나린, 나린); the id tells them apart.
                <option key={o.id} value={o.id}>
                  {o.label === o.id ? o.id : `${o.label} · ${o.id}`}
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
        {draft.inheritsFrom && <p className="text-[12px] leading-snug text-ink-subtle">{t('rc3_identity_variant_hint')}</p>}

        <div className="flex flex-wrap items-center justify-end gap-3 rounded-xl bg-white/[0.03] px-3 py-2">
          {dirty && (
            <span className="mr-auto flex items-center gap-2 text-xs text-ink-muted">
              <UnsavedNote>{t('studio_form_unsaved')}</UnsavedNote>
            </span>
          )}
          <Button size="sm" disabled={busy || !dirty} onClick={() => void identity.saveRecord(entityId, draft)}>
            {t('rc3_identity_save')}
          </Button>
        </div>
      </div>

      {findings.map((f) => (
        <p key={f.code} className="text-xs text-status-draft" data-testid={`identity-finding-${entityId}`}>
          {interpolate(t(f.code === 'VARIANT_HAIR_COLOUR' ? 'rc3_identity_variant_hair' : 'rc3_identity_variant_eyes'), {
            detail: f.detail,
          })}
        </p>
      ))}
      {identity.error?.entityId === entityId && <p className="text-xs text-status-failed">{identity.error.message}</p>}
    </section>
  );
}
