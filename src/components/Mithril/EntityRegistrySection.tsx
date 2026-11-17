"use client";

import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import {
  callRc3World,
  type Rc3EntityDecision,
  type Rc3EntityKind,
  type Rc3EntityReport,
  Rc3WorldError,
} from '@/lib/rc3/rc3World';

const KIND_KEYS: Record<Rc3EntityKind, TranslationKey> = {
  C: 'entity_registry_kind_c',
  L: 'entity_registry_kind_l',
  I: 'entity_registry_kind_i',
};

const KINDS: Rc3EntityKind[] = ['C', 'L', 'I'];

const actionClass =
  'rounded border border-white/15 px-2 py-0.5 text-xs text-gray-200 hover:border-white/30 disabled:opacity-40';

/**
 * W2 (intent rc3-entities-have-no-series-identity): the series' characters, places and items as
 * code joins them by name, and the PD's decisions: link two names, mark one as different in this
 * episode, confirm a recurring item, or undo one. No ID is changed; every write goes through the
 * backend, which computes the keys.
 */
export default function EntityRegistrySection({ projectId }: { projectId: string }) {
  const { t } = useLanguage();
  const [report, setReport] = useState<Rc3EntityReport | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<TranslationKey | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    callRc3World<Rc3EntityReport>('entities', { projectId })
      .then((result) => {
        if (!cancelled) setReport(result);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setReport(null);
        setError(err instanceof Rc3WorldError && err.code === 'no_series' ? 'entity_registry_no_series' : 'entity_registry_load_failed');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  async function decide(decision: Rc3EntityDecision, kind: Rc3EntityKind, name: string, canonical?: string) {
    setBusy(true);
    setError(null);
    try {
      setReport(await callRc3World<Rc3EntityReport>('entityDecision', { projectId, decision, kind, name, canonical }));
    } catch {
      setError('entity_registry_save_failed');
    } finally {
      setBusy(false);
    }
  }

  const recurring = (report?.entities ?? []).filter((e) => e.scope === 'series' && Object.keys(e.projects).length > 1);
  const links = KINDS.flatMap((kind) => Object.entries(report?.aliases[kind] ?? {}).map(([alias, canonical]) => ({ kind, alias, canonical })));
  const splits = KINDS.flatMap((kind) => (report?.splits[kind] ?? []).map((name) => ({ kind, name })));

  return (
    <div className="grid gap-2" data-testid="entity-registry">
      <div className="grid gap-1">
        <p className="text-sm text-gray-300">{t('entity_registry_title')}</p>
        <p className="text-xs text-gray-500">{t('entity_registry_hint')}</p>
      </div>
      {loading && <Loader2 className="h-4 w-4 animate-spin text-gray-400" />}
      {error && <p className="text-sm text-red-400" data-testid="entity-registry-error">{t(error)}</p>}
      {report && (
        <>
          <p className="text-xs text-gray-400" data-testid="entity-registry-summary">
            {interpolate(t('entity_registry_summary'), {
              recurring: report.summary.recurring,
              episodeOnly: report.summary.episodeOnly,
              projects: report.summary.projects,
            })}
          </p>
          {report.issues.length > 0 && (
            <ul className="grid gap-1 text-xs">
              {report.issues.map((issue, i) => (
                <li key={`${issue.code}-${i}`} className="flex flex-wrap items-center gap-2" data-testid={`entity-issue-${issue.code}`}>
                  {issue.code === 'MAYBE_SAME' && (
                    <>
                      <span className="text-amber-400">
                        {interpolate(t('entity_registry_maybe_same'), { a: issue.names[0], b: issue.names[1] })}
                      </span>
                      <button
                        type="button"
                        className={actionClass}
                        disabled={busy}
                        onClick={() => void decide('link', 'C', issue.names[1], issue.names[0])}
                        data-testid={`entity-link-${issue.names[1]}`}
                      >
                        {t('entity_registry_link')}
                      </button>
                    </>
                  )}
                  {issue.code === 'SAME_NAME_ITEM' && (
                    <>
                      <span className="text-amber-400">
                        {interpolate(t('entity_registry_same_item'), { name: issue.name, count: issue.projects.length })}
                      </span>
                      <button
                        type="button"
                        className={actionClass}
                        disabled={busy}
                        onClick={() => void decide('confirm_item', 'I', issue.name)}
                        data-testid={`entity-confirm-${issue.name}`}
                      >
                        {t('entity_registry_confirm_item')}
                      </button>
                    </>
                  )}
                  {issue.code === 'ID_DRIFT' && (
                    <span className="text-gray-500">
                      {interpolate(t('entity_registry_drift'), {
                        name: issue.name,
                        ids: Object.values(issue.ids).map((ids) => ids.join('/')).join(' · '),
                      })}
                    </span>
                  )}
                  {issue.code === 'ID_COLLISION' && (
                    <span className="text-gray-500">
                      {interpolate(t('entity_registry_collision'), { id: issue.id, names: issue.names.join(', ') })}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {recurring.length > 0 && (
            <details>
              <summary className="cursor-pointer text-xs text-gray-300">
                {t('entity_registry_recurring_title')} ({recurring.length})
              </summary>
              <ul className="mt-1 grid gap-1">
                {recurring.map((entity) => (
                  <li
                    key={entity.entityKey}
                    className="flex flex-wrap items-center gap-2 text-xs"
                    data-testid={`entity-row-${entity.entityKey}`}
                  >
                    <span className="text-gray-500">{t(KIND_KEYS[entity.kind])}</span>
                    <span className="text-white">{entity.names.join(' / ')}</span>
                    <span className="text-gray-500">
                      {interpolate(t('entity_registry_episodes'), { count: Object.keys(entity.projects).length })}
                    </span>
                    {entity.kind !== 'I' && entity.projects[projectId] && (
                      <button
                        type="button"
                        className={actionClass}
                        disabled={busy}
                        onClick={() => void decide('split', entity.kind, entity.projectNames[projectId] ?? entity.name)}
                        data-testid={`entity-split-${entity.entityKey}`}
                      >
                        {t('entity_registry_split')}
                      </button>
                    )}
                    {entity.kind === 'I' && (
                      <button
                        type="button"
                        className={actionClass}
                        disabled={busy}
                        onClick={() => void decide('unconfirm_item', 'I', entity.name)}
                        data-testid={`entity-unconfirm-${entity.entityKey}`}
                      >
                        {t('entity_registry_unconfirm')}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {links.length > 0 && (
            <div className="grid gap-1 text-xs">
              <p className="text-gray-400">{t('entity_registry_links_title')}</p>
              {links.map(({ kind, alias, canonical }) => (
                <div key={`${kind}-${alias}`} className="flex items-center gap-2" data-testid={`entity-alias-${alias}`}>
                  <span className="text-gray-300">
                    {t(KIND_KEYS[kind])}: {alias} → {canonical}
                  </span>
                  <button type="button" className={actionClass} disabled={busy} onClick={() => void decide('unlink', kind, alias)}>
                    {t('entity_registry_unlink')}
                  </button>
                </div>
              ))}
            </div>
          )}
          {splits.length > 0 && (
            <div className="grid gap-1 text-xs">
              <p className="text-gray-400">{t('entity_registry_split_title')}</p>
              {splits.map(({ kind, name }) => (
                <div key={`${kind}-${name}`} className="flex items-center gap-2" data-testid={`entity-splitted-${name}`}>
                  <span className="text-gray-300">
                    {t(KIND_KEYS[kind])}: {name}
                  </span>
                  <button type="button" className={actionClass} disabled={busy} onClick={() => void decide('unsplit', kind, name)}>
                    {t('entity_registry_unsplit')}
                  </button>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
}
