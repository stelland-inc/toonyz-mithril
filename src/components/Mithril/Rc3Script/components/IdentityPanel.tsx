'use client';

import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { isFaceHidden, type Rc3CropKind, type Rc3IdentityRecord } from '@/lib/rc3/rc3Identity';
import type { UseRc3Identity } from '../hooks/useRc3Identity';

const small = 'h-auto px-2 py-0.5 text-xs';
const CROP_KEYS: Record<Rc3CropKind, TranslationKey> = {
  face: 'rc3_identity_crop_face',
  body: 'rc3_identity_crop_body',
  torso: 'rc3_identity_crop_torso',
};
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
    <div className="space-y-2 rounded border border-gray-200 p-2 text-xs dark:border-gray-700" data-testid={`identity-${entityId}`}>
      <div className="font-bold text-gray-800 dark:text-gray-200">{t('rc3_identity_title')}</div>

      {drawn && (
        <div className="space-y-1">
          {crops ? (
            <>
              <div className="flex flex-wrap items-end gap-2">
                {(Object.keys(CROP_KEYS) as Rc3CropKind[]).map((kind) =>
                  crops.crops[kind] ? (
                    <figure key={kind} className="flex flex-col items-center gap-0.5">
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img src={crops.crops[kind]} alt={t(CROP_KEYS[kind])} className="h-20 rounded border border-gray-300 bg-gray-400 object-contain" />
                      <figcaption className="text-gray-600 dark:text-gray-400">{t(CROP_KEYS[kind])}</figcaption>
                    </figure>
                  ) : null
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <span data-testid={`identity-status-${entityId}`}>{t(STATUS_KEYS[crops.status] ?? 'rc3_identity_status_auto')}</span>
                {!row?.usable && <span className="text-amber-700 dark:text-amber-400">{t('rc3_identity_not_usable')}</span>}
                {crops.printedText && <span className="text-amber-700 dark:text-amber-400">{t('rc3_identity_printed_text')}</span>}
                <Button variant="outline" className={small} disabled={busy || crops.status === 'approved'} onClick={() => void identity.decide(entityId, 'approved')}>
                  {t('rc3_identity_approve')}
                </Button>
                <Button variant="outline" className={small} disabled={busy || crops.status === 'rejected'} onClick={() => void identity.decide(entityId, 'rejected')}>
                  {t('rc3_identity_reject')}
                </Button>
                <Button variant="outline" className={small} disabled={busy} onClick={() => void identity.cut(entityId, true)}>
                  {t('rc3_identity_recut')}
                </Button>
              </div>
            </>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-gray-600 dark:text-gray-400">{t('rc3_identity_no_crops')}</span>
              <Button variant="outline" className={small} disabled={busy} onClick={() => void identity.cut(entityId)}>
                {busy && <Loader2 className="mr-1 h-3 w-3 animate-spin" />}
                {t('rc3_identity_cut')}
              </Button>
            </div>
          )}
        </div>
      )}

      <label className="flex items-center gap-1">
        <input
          type="checkbox"
          data-testid={`identity-face-hidden-${entityId}`}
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
        {t('rc3_identity_face_hidden')}
      </label>
      <div className="flex flex-wrap items-center gap-1">
        <span>{t('rc3_identity_variant_of')}</span>
        <select
          data-testid={`identity-variant-${entityId}`}
          className="rounded border border-gray-300 bg-white px-1 py-0.5 dark:border-gray-600 dark:bg-gray-900"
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
        </select>
        {draft.inheritsFrom && (
          <input
            data-testid={`identity-age-${entityId}`}
            className="min-w-0 flex-1 rounded border border-gray-300 bg-white px-1 py-0.5 dark:border-gray-600 dark:bg-gray-900"
            placeholder={t('rc3_identity_age_placeholder')}
            maxLength={120}
            value={draft.ageNote}
            onChange={(e) => setDraft({ ...draft, ageNote: e.target.value })}
          />
        )}
        <Button className={small} disabled={busy || !dirty} onClick={() => void identity.saveRecord(entityId, draft)}>
          {t('rc3_identity_save')}
        </Button>
      </div>
      {draft.inheritsFrom && <p className="text-gray-600 dark:text-gray-400">{t('rc3_identity_variant_hint')}</p>}

      {findings.map((f) => (
        <p key={f.code} className="text-amber-700 dark:text-amber-400" data-testid={`identity-finding-${entityId}`}>
          {interpolate(t(f.code === 'VARIANT_HAIR_COLOUR' ? 'rc3_identity_variant_hair' : 'rc3_identity_variant_eyes'), {
            detail: f.detail,
          })}
        </p>
      ))}
      {identity.error?.entityId === entityId && <p className="text-red-600 dark:text-red-400">{identity.error.message}</p>}
    </div>
  );
}
