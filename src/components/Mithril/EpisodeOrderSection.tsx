"use client";

import { useEffect, useMemo, useState } from 'react';
import { ArrowDown, ArrowUp, Loader2 } from 'lucide-react';
import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import {
  callRc3World,
  type Rc3EpisodeOrder,
  type Rc3EpisodeProblemCode,
  Rc3WorldError,
} from '@/lib/rc3/rc3World';

const PROBLEM_KEYS: Record<Rc3EpisodeProblemCode, TranslationKey> = {
  SEVERAL_STARTS: 'episode_order_problem_several_starts',
  FORK: 'episode_order_problem_fork',
  DUPLICATE_ORDER: 'episode_order_problem_duplicate',
  CYCLE: 'episode_order_problem_cycle',
  NOT_ORDERED: 'episode_order_problem_not_ordered',
};

/**
 * W1 (intent rc3-episodes-have-no-order-or-timeline): the series' episode order, from the
 * predecessor links or set by the PD. Problems the links cannot settle are listed, never guessed;
 * the PD orders the episodes and saves. Reads the saved project, so it follows saved settings.
 */
export default function EpisodeOrderSection({ projectId }: { projectId: string }) {
  const { t } = useLanguage();
  const [view, setView] = useState<Rc3EpisodeOrder | null>(null);
  const [draft, setDraft] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<TranslationKey | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    callRc3World<Rc3EpisodeOrder>('episodes', { projectId })
      .then((result) => {
        if (cancelled) return;
        setView(result);
        setDraft(result.episodes.map((e) => e.projectId));
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setView(null);
        setError(err instanceof Rc3WorldError && err.code === 'no_series' ? 'episode_order_no_series' : 'episode_order_load_failed');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const byId = useMemo(() => new Map((view?.episodes ?? []).map((e) => [e.projectId, e])), [view]);
  const initial = useMemo(() => (view?.episodes ?? []).map((e) => e.projectId), [view]);
  const dirty = draft.join('|') !== initial.join('|');
  const name = (id: string) => byId.get(id)?.name || id;

  function move(index: number, by: -1 | 1) {
    const target = index + by;
    if (target < 0 || target >= draft.length) return;
    const next = [...draft];
    [next[index], next[target]] = [next[target], next[index]];
    setDraft(next);
  }

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const result = await callRc3World<Rc3EpisodeOrder>('order', { projectId, order: draft });
      setView(result);
      setDraft(result.episodes.map((e) => e.projectId));
    } catch {
      setError('episode_order_save_failed');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="grid gap-2" data-testid="episode-order">
      <div className="grid gap-1">
        <p className="text-sm text-gray-300">{t('episode_order_title')}</p>
        <p className="text-xs text-gray-500">{t('episode_order_hint')}</p>
      </div>
      {loading && <Loader2 className="h-4 w-4 animate-spin text-gray-400" />}
      {error && <p className="text-sm text-red-400" data-testid="episode-order-error">{t(error)}</p>}
      {view && (
        <>
          <ol className="grid gap-1">
            {draft.map((id, index) => {
              const entry = byId.get(id);
              const number = dirty ? index + 1 : entry?.order ?? null;
              const label = dirty
                ? t('episode_order_source_new')
                : entry?.source === 'pd'
                  ? t('episode_order_source_pd')
                  : entry?.source === 'chain'
                    ? t('episode_order_source_chain')
                    : t('episode_order_source_none');
              return (
                <li
                  key={id}
                  className={`flex items-center gap-2 rounded border px-2 py-1 text-sm ${
                    id === projectId ? 'border-[#619CD1]/60' : 'border-white/10'
                  }`}
                  data-testid={`episode-order-row-${id}`}
                >
                  <span className="w-8 font-mono text-xs text-gray-400" data-testid={`episode-order-number-${id}`}>
                    {number ? `#${number}` : '—'}
                  </span>
                  <span className="flex-1 truncate text-white">{name(id)}</span>
                  <span className="text-xs text-gray-500">{label}</span>
                  <button
                    type="button"
                    aria-label={t('episode_order_up')}
                    disabled={saving || index === 0}
                    onClick={() => move(index, -1)}
                    className="text-gray-400 hover:text-white disabled:opacity-30"
                    data-testid={`episode-order-up-${id}`}
                  >
                    <ArrowUp className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    aria-label={t('episode_order_down')}
                    disabled={saving || index === draft.length - 1}
                    onClick={() => move(index, 1)}
                    className="text-gray-400 hover:text-white disabled:opacity-30"
                    data-testid={`episode-order-down-${id}`}
                  >
                    <ArrowDown className="h-4 w-4" />
                  </button>
                </li>
              );
            })}
          </ol>
          {view.problems.length > 0 && (
            <ul className="grid gap-0.5 text-xs text-amber-400">
              {view.problems.map((problem, i) => (
                <li key={`${problem.code}-${i}`} data-testid={`episode-order-problem-${problem.code}`}>
                  {interpolate(t(PROBLEM_KEYS[problem.code] ?? 'episode_order_problem_not_ordered'), {
                    episodes: problem.projectIds.map(name).join(', '),
                  })}
                </li>
              ))}
            </ul>
          )}
          <div>
            <Button
              type="button"
              size="sm"
              onClick={() => void save()}
              disabled={saving || (!dirty && view.problems.length === 0)}
              data-testid="episode-order-save"
            >
              {saving ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
              {t('episode_order_save')}
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
