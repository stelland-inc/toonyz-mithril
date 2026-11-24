"use client";

import { useCallback, useEffect, useState } from 'react';
import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey } from '@/lib/i18n';
import {
  callRc3World,
  RC3_IDENTITY_KINDS,
  RC3_RELATIONSHIP_TYPES,
  type Rc3IdentityState,
  type Rc3IdentityStateInput,
  type Rc3Relationship,
  type Rc3RelationshipCandidate,
  type Rc3RelationshipInput,
} from '@/lib/rc3/rc3World';

const inputClass = 'rounded border border-white/15 bg-black px-1.5 py-0.5 text-xs text-white placeholder:text-white/40';
const actionClass =
  'rounded border border-white/15 px-2 py-0.5 text-xs text-gray-200 hover:border-white/30 disabled:opacity-40';

const STATUS_KEYS: Record<string, TranslationKey> = {
  draft: 'abilities_status_draft',
  approved: 'abilities_status_approved',
  retired: 'abilities_status_retired',
};

function refsOf(text: string): string[] {
  return text.split(',').map((s) => s.trim()).filter(Boolean);
}

/** One profile list with save, approve and retire through the backend (W8). */
function useProfiles<T>(projectId: string, action: 'relationships' | 'identityStates', field: string) {
  const [items, setItems] = useState<T[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<TranslationKey | null>(null);
  const load = useCallback(async () => {
    try {
      const result = await callRc3World<Record<string, T[]>>(action, { projectId, decision: 'list' });
      setItems(result[field] ?? []);
    } catch {
      setError('relations_load_failed');
    }
  }, [projectId, action, field]);
  useEffect(() => {
    void load();
  }, [load]);
  const run = async (body: Parameters<typeof callRc3World>[1]) => {
    setBusy(true);
    setError(null);
    try {
      await callRc3World(action, body);
      await load();
      return true;
    } catch {
      setError('relations_save_failed');
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { items, busy, error, run, setError };
}

const EMPTY_RELATION: Rc3RelationshipInput = { fromName: '', toName: '', type: 'parent', label: '', dynamics: '', sourceRefs: [] };

/**
 * W8 (intent rc3-relationships-and-personas-are-not-data): the series' typed, directional
 * relationships ("from" is the "type" of "to"), written and approved by the PD. The Character
 * Bible's relationships are offered as suggestions.
 */
export function RelationshipsSection({ projectId }: { projectId: string }) {
  const { t } = useLanguage();
  const { items, busy, error, run, setError } = useProfiles<Rc3Relationship>(projectId, 'relationships', 'relationships');
  const [form, setForm] = useState<Rc3RelationshipInput>(EMPTY_RELATION);
  const [sources, setSources] = useState('');
  const [candidates, setCandidates] = useState<Rc3RelationshipCandidate[] | null>(null);
  const set = (patch: Partial<Rc3RelationshipInput>) => setForm({ ...form, ...patch });

  async function save() {
    if (await run({ projectId, decision: 'save', profile: { ...form, sourceRefs: refsOf(sources) } })) {
      setForm(EMPTY_RELATION);
      setSources('');
    }
  }

  async function suggest() {
    try {
      const result = await callRc3World<{ candidates: Rc3RelationshipCandidate[] }>('relationships', { projectId, decision: 'candidates' });
      setCandidates(result.candidates);
    } catch {
      setError('relations_load_failed');
    }
  }

  return (
    <div className="grid gap-2" data-testid="relationships">
      <div className="grid gap-1">
        <p className="text-sm text-gray-300">{t('relationships_title')}</p>
        <p className="text-xs text-gray-500">{t('relationships_hint')}</p>
      </div>
      {error && <p className="text-sm text-red-400" data-testid="relationships-error">{t(error)}</p>}
      <ul className="grid gap-1 text-xs">
        {items.map((r) => (
          <li key={r.relationshipId} className="flex flex-wrap items-center gap-2" data-testid={`relationship-${r.relationshipId}`}>
            <span className="text-white">{r.fromName} → {r.toName}</span>
            <span className="text-gray-400">{r.type}{r.label ? ` (${r.label})` : ''}</span>
            <span className="text-gray-500" data-status={r.status}>{t(STATUS_KEYS[r.status] ?? 'abilities_status_draft')}</span>
            {r.status !== 'approved' && (
              <button type="button" className={actionClass} disabled={busy} onClick={() => void run({ projectId, decision: 'approve', relationshipId: r.relationshipId })} data-testid={`relationship-approve-${r.relationshipId}`}>
                {t('abilities_approve')}
              </button>
            )}
            {r.status !== 'retired' && (
              <button type="button" className={actionClass} disabled={busy} onClick={() => void run({ projectId, decision: 'retire', relationshipId: r.relationshipId })} data-testid={`relationship-retire-${r.relationshipId}`}>
                {t('abilities_retire')}
              </button>
            )}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-1 rounded border border-white/10 p-2 text-xs">
        <input className={inputClass} placeholder={t('relationships_from')} value={form.fromName} onChange={(e) => set({ fromName: e.target.value })} data-testid="relationship-from" />
        <select className={inputClass} value={form.type} onChange={(e) => set({ type: e.target.value as Rc3RelationshipInput['type'] })} aria-label={t('relationships_type')} data-testid="relationship-type">
          {RC3_RELATIONSHIP_TYPES.map((type) => (
            <option key={type} value={type}>{type}</option>
          ))}
        </select>
        <input className={inputClass} placeholder={t('relationships_to')} value={form.toName} onChange={(e) => set({ toName: e.target.value })} data-testid="relationship-to" />
        <input className={inputClass} placeholder={t('relationships_label')} value={form.label} onChange={(e) => set({ label: e.target.value })} data-testid="relationship-label" />
        <input className={inputClass} placeholder={t('relationships_dynamics')} value={form.dynamics} onChange={(e) => set({ dynamics: e.target.value })} data-testid="relationship-dynamics" />
        <input className={inputClass} placeholder={t('abilities_sources')} value={sources} onChange={(e) => setSources(e.target.value)} data-testid="relationship-sources" />
        <button type="button" className={actionClass} disabled={busy || !form.fromName.trim() || !form.toName.trim()} onClick={() => void save()} data-testid="relationship-save">
          {t('relationships_add')}
        </button>
        <button type="button" className={actionClass} disabled={busy} onClick={() => void suggest()} data-testid="relationship-suggest">
          {t('abilities_suggest')}
        </button>
      </div>
      {candidates && (
        <ul className="grid gap-1 text-xs" data-testid="relationship-candidates">
          {candidates.length === 0 && <li className="text-gray-500">{t('relationships_no_candidates')}</li>}
          {candidates.map((c, i) => (
            <li key={`${c.fromName}-${c.toName}-${i}`} className="flex flex-wrap items-center gap-2">
              <span className="text-gray-300">{c.fromName} → {c.toName}: {c.type} ({c.label})</span>
              {/* Audit P2.5 (STY-10): where the candidate comes from, so a guess is not taken as fact. */}
              {c.quote ? (
                <q className="text-gray-400" data-testid={`relationship-candidate-quote-${i}`}>{c.quote}</q>
              ) : (
                <span className="text-amber-400" data-testid={`relationship-candidate-inferred-${i}`}>
                  {t('relationships_candidate_no_source')}
                </span>
              )}
              <button
                type="button"
                className={actionClass}
                onClick={() => setForm({ fromName: c.fromName, toName: c.toName, type: c.type, label: c.label, dynamics: c.dynamics, sourceRefs: [] })}
                data-testid={`relationship-use-candidate-${i}`}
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

const EMPTY_STATE: Rc3IdentityStateInput = { ownerName: '', kind: 'possession', label: '', look: '', voiceId: '', sourceRefs: [] };

/**
 * W8: the series' identity states (persona, possession, disguise, form) of one body. While one
 * is active the body keeps its identity sheet with the state's look, and speaks with its voice.
 */
export function IdentityStatesSection({ projectId }: { projectId: string }) {
  const { t } = useLanguage();
  const { items, busy, error, run } = useProfiles<Rc3IdentityState>(projectId, 'identityStates', 'identityStates');
  const [form, setForm] = useState<Rc3IdentityStateInput>(EMPTY_STATE);
  const [sources, setSources] = useState('');
  const set = (patch: Partial<Rc3IdentityStateInput>) => setForm({ ...form, ...patch });

  async function save() {
    if (await run({ projectId, decision: 'save', profile: { ...form, sourceRefs: refsOf(sources) } })) {
      setForm(EMPTY_STATE);
      setSources('');
    }
  }

  return (
    <div className="grid gap-2" data-testid="identity-states">
      <div className="grid gap-1">
        <p className="text-sm text-gray-300">{t('identity_states_title')}</p>
        <p className="text-xs text-gray-500">{t('identity_states_hint')}</p>
      </div>
      {error && <p className="text-sm text-red-400" data-testid="identity-states-error">{t(error)}</p>}
      <ul className="grid gap-1 text-xs">
        {items.map((s) => (
          <li key={s.stateId} className="flex flex-wrap items-center gap-2" data-testid={`identity-state-${s.stateId}`}>
            <span className="text-white">{s.ownerName}: {s.label}</span>
            <span className="text-gray-400">{s.kind} · {s.look}</span>
            {s.voiceId && <span className="font-mono text-gray-500">{s.voiceId}</span>}
            <span className="text-gray-500" data-status={s.status}>{t(STATUS_KEYS[s.status] ?? 'abilities_status_draft')}</span>
            {s.status !== 'approved' && (
              <button type="button" className={actionClass} disabled={busy || !s.look} onClick={() => void run({ projectId, decision: 'approve', stateId: s.stateId })} data-testid={`identity-state-approve-${s.stateId}`}>
                {t('abilities_approve')}
              </button>
            )}
            {s.status !== 'retired' && (
              <button type="button" className={actionClass} disabled={busy} onClick={() => void run({ projectId, decision: 'retire', stateId: s.stateId })} data-testid={`identity-state-retire-${s.stateId}`}>
                {t('abilities_retire')}
              </button>
            )}
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-1 rounded border border-white/10 p-2 text-xs">
        <input className={inputClass} placeholder={t('abilities_owner')} value={form.ownerName} onChange={(e) => set({ ownerName: e.target.value })} data-testid="identity-state-owner" />
        <select className={inputClass} value={form.kind} onChange={(e) => set({ kind: e.target.value as Rc3IdentityStateInput['kind'] })} aria-label={t('identity_states_kind')} data-testid="identity-state-kind">
          {RC3_IDENTITY_KINDS.map((kind) => (
            <option key={kind} value={kind}>{kind}</option>
          ))}
        </select>
        <input className={inputClass} placeholder={t('identity_states_label')} value={form.label} onChange={(e) => set({ label: e.target.value })} data-testid="identity-state-label" />
        <input className={inputClass} placeholder={t('identity_states_look')} value={form.look} onChange={(e) => set({ look: e.target.value })} data-testid="identity-state-look" />
        <input className={inputClass} placeholder={t('identity_states_voice')} value={form.voiceId} onChange={(e) => set({ voiceId: e.target.value })} data-testid="identity-state-voice" />
        <input className={inputClass} placeholder={t('abilities_sources')} value={sources} onChange={(e) => setSources(e.target.value)} data-testid="identity-state-sources" />
        <button type="button" className={actionClass} disabled={busy || !form.ownerName.trim() || !form.label.trim()} onClick={() => void save()} data-testid="identity-state-save">
          {t('identity_states_add')}
        </button>
      </div>
    </div>
  );
}
