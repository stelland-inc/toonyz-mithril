"use client";

import { useCallback, useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { isPaidGuardRefusal } from '@/lib/paid/paidGuard';
import {
  callRc3World,
  Rc3WorldError,
  type Rc3AbilityCandidate,
  type Rc3AbilityProfile,
  type Rc3AbilityProfileInput,
} from '@/lib/rc3/rc3World';

const inputClass = 'rounded border border-white/15 bg-black px-1.5 py-0.5 text-xs text-white placeholder:text-white/40';
const actionClass =
  'rounded border border-white/15 px-2 py-0.5 text-xs text-gray-200 hover:border-white/30 disabled:opacity-40';

const EMPTY: Rc3AbilityProfileInput = {
  ownerName: '',
  name: '',
  look: '',
  description: '',
  limits: '',
  powerLevel: null,
  initiallyAvailable: true,
  sourceRefs: [],
};

const STATUS_KEYS: Record<string, TranslationKey> = {
  draft: 'abilities_status_draft',
  approved: 'abilities_status_approved',
  retired: 'abilities_status_retired',
};

/**
 * W7 (intent rc3-abilities-have-no-shape): the series' ability profiles. The PD writes each one
 * (owner, name, look, limits), approves it, and may draw an effect reference (one paid image).
 * The Character Bible's ability attributes are offered as suggestions, never imported.
 */
export default function AbilitiesSection({ projectId }: { projectId: string }) {
  const { t } = useLanguage();
  const [profiles, setProfiles] = useState<Rc3AbilityProfile[]>([]);
  const [cost, setCost] = useState(0);
  const [candidates, setCandidates] = useState<Rc3AbilityCandidate[] | null>(null);
  const [form, setForm] = useState<Rc3AbilityProfileInput>(EMPTY);
  const [editing, setEditing] = useState<string | null>(null);
  const [sources, setSources] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<TranslationKey | null>(null);

  const load = useCallback(async () => {
    try {
      const result = await callRc3World<{ profiles: Rc3AbilityProfile[]; costUsd: number }>('abilities', {
        projectId,
        decision: 'list',
      });
      setProfiles(result.profiles);
      setCost(result.costUsd);
    } catch {
      setError('abilities_load_failed');
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(fields: Parameters<typeof callRc3World>[1], fail: TranslationKey) {
    setBusy(true);
    setError(null);
    try {
      await callRc3World('abilities', fields);
      await load();
      return true;
    } catch (err) {
      // "Not now" in the paid dialog, or the same draw already sent: nothing failed (the Activity panel says which).
      if (!(err instanceof Rc3WorldError && isPaidGuardRefusal(err.code))) setError(fail);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    const profile = { ...form, sourceRefs: sources.split(',').map((s) => s.trim()).filter(Boolean) };
    const done = await run(
      { projectId, decision: 'save', abilityId: editing ?? undefined, profile },
      'abilities_save_failed'
    );
    if (done) {
      setForm(EMPTY);
      setSources('');
      setEditing(null);
    }
  }

  function edit(profile: Rc3AbilityProfile) {
    setEditing(profile.abilityId);
    setForm({
      ownerName: profile.ownerName,
      name: profile.name,
      look: profile.look ?? '',
      description: profile.description ?? '',
      limits: profile.limits ?? '',
      powerLevel: profile.powerLevel ?? null,
      initiallyAvailable: profile.initiallyAvailable !== false,
      sourceRefs: profile.sourceRefs ?? [],
    });
    setSources((profile.sourceRefs ?? []).join(', '));
  }

  async function suggest() {
    setError(null);
    try {
      const result = await callRc3World<{ candidates: Rc3AbilityCandidate[] }>('abilities', { projectId, decision: 'candidates' });
      setCandidates(result.candidates);
    } catch {
      setError('abilities_load_failed');
    }
  }

  const set = (patch: Partial<Rc3AbilityProfileInput>) => setForm({ ...form, ...patch });

  return (
    <div className="grid gap-2" data-testid="abilities">
      <div className="grid gap-1">
        <p className="text-sm text-gray-300">{t('abilities_title')}</p>
        <p className="text-xs text-gray-500">{t('abilities_hint')}</p>
      </div>
      {loading && <Loader2 className="h-4 w-4 animate-spin text-gray-400" />}
      {error && <p className="text-sm text-red-400" data-testid="abilities-error">{t(error)}</p>}
      <ul className="grid gap-1">
        {profiles.map((p) => {
          const stale = Boolean(p.effectImageRef) && p.effectLook !== p.look;
          return (
            <li key={p.abilityId} className="flex flex-wrap items-center gap-2 text-xs" data-testid={`ability-${p.abilityId}`}>
              {p.effectImageRef && (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={p.effectImageRef} alt={p.name} loading="lazy" className="h-10 w-auto rounded border border-white/10" />
              )}
              <span className="text-white">{p.ownerName}: {p.name}</span>
              <span className="text-gray-400">{p.look}</span>
              <span className="text-gray-500" data-status={p.status}>{t(STATUS_KEYS[p.status] ?? 'abilities_status_draft')}</span>
              {stale && <span className="text-amber-400">{t('abilities_effect_stale')}</span>}
              <button type="button" className={actionClass} disabled={busy} onClick={() => edit(p)} data-testid={`ability-edit-${p.abilityId}`}>
                {t('abilities_edit')}
              </button>
              {p.status !== 'approved' && (
                <button
                  type="button"
                  className={actionClass}
                  disabled={busy || !p.look}
                  onClick={() => void run({ projectId, decision: 'approve', abilityId: p.abilityId }, 'abilities_save_failed')}
                  data-testid={`ability-approve-${p.abilityId}`}
                >
                  {t('abilities_approve')}
                </button>
              )}
              {p.status !== 'retired' && (
                <button
                  type="button"
                  className={actionClass}
                  disabled={busy}
                  onClick={() => void run({ projectId, decision: 'retire', abilityId: p.abilityId }, 'abilities_save_failed')}
                  data-testid={`ability-retire-${p.abilityId}`}
                >
                  {t('abilities_retire')}
                </button>
              )}
              <button
                type="button"
                className={actionClass}
                disabled={busy || !p.look}
                onClick={() => void run({ projectId, decision: 'draw_effect', abilityId: p.abilityId }, 'abilities_draw_failed')}
                data-testid={`ability-draw-${p.abilityId}`}
              >
                {interpolate(t('abilities_draw'), { cost: cost.toFixed(2) })}
              </button>
            </li>
          );
        })}
      </ul>
      <div className="grid gap-1 rounded border border-white/10 p-2 text-xs" data-testid="ability-form">
        <div className="flex flex-wrap gap-1">
          <input className={inputClass} placeholder={t('abilities_owner')} value={form.ownerName} onChange={(e) => set({ ownerName: e.target.value })} data-testid="ability-owner" />
          <input className={inputClass} placeholder={t('abilities_name')} value={form.name} onChange={(e) => set({ name: e.target.value })} data-testid="ability-name" />
          <input className={inputClass} placeholder={t('abilities_level')} type="number" value={form.powerLevel ?? ''} onChange={(e) => set({ powerLevel: e.target.value ? Number(e.target.value) : null })} data-testid="ability-level" />
          <label className="flex items-center gap-1 text-gray-300">
            <input type="checkbox" checked={form.initiallyAvailable} onChange={(e) => set({ initiallyAvailable: e.target.checked })} data-testid="ability-available" />
            {t('abilities_available')}
          </label>
        </div>
        <input className={inputClass} placeholder={t('abilities_look')} value={form.look} onChange={(e) => set({ look: e.target.value })} data-testid="ability-look" />
        <input className={inputClass} placeholder={t('abilities_description')} value={form.description} onChange={(e) => set({ description: e.target.value })} data-testid="ability-description" />
        <input className={inputClass} placeholder={t('abilities_limits')} value={form.limits} onChange={(e) => set({ limits: e.target.value })} data-testid="ability-limits" />
        <input className={inputClass} placeholder={t('abilities_sources')} value={sources} onChange={(e) => setSources(e.target.value)} data-testid="ability-sources" />
        <div className="flex gap-1">
          <button type="button" className={actionClass} disabled={busy || !form.ownerName.trim() || !form.name.trim()} onClick={() => void save()} data-testid="ability-save">
            {t(editing ? 'abilities_update' : 'abilities_add')}
          </button>
          {editing && (
            <button type="button" className={actionClass} onClick={() => { setEditing(null); setForm(EMPTY); setSources(''); }}>
              {t('cancel')}
            </button>
          )}
          <button type="button" className={actionClass} disabled={busy} onClick={() => void suggest()} data-testid="ability-suggest">
            {t('abilities_suggest')}
          </button>
        </div>
      </div>
      {candidates && (
        <ul className="grid gap-1 text-xs" data-testid="ability-candidates">
          {candidates.length === 0 && <li className="text-gray-500">{t('abilities_no_candidates')}</li>}
          {candidates.map((c, i) => (
            <li key={`${c.ownerName}-${c.name}-${i}`} className="flex flex-wrap items-center gap-2">
              <span className="text-gray-300">{c.ownerName}: {c.name}</span>
              <span className="text-gray-500">{c.description}</span>
              <button
                type="button"
                className={actionClass}
                onClick={() => {
                  setEditing(null);
                  setForm({ ...EMPTY, ownerName: c.ownerName, name: c.name, description: c.description });
                }}
                data-testid={`ability-use-candidate-${i}`}
              >
                {t('abilities_use_candidate')}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
