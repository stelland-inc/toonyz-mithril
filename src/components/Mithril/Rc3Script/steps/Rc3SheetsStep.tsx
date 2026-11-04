'use client';

import { Loader2 } from 'lucide-react';

import { Button } from '@/components/shadcnUI/Button';
import { useLanguage } from '@/contexts/LanguageContext';
import { formatRc3RunTag } from '../utils/runLabel';
import { interpolate } from '@/lib/i18n';
import { rowKey, useRc3Sheets } from '../hooks/useRc3Sheets';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import { SheetEditArea } from '../components/SheetEditArea';
import type { Rc3SheetRow } from '../utils/sheets';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { useRc3Step } from './useRc3Step';

const GROUPS: Array<{ kind: Rc3SheetRow['kind']; titleKey: 'rc3_sheets_characters' | 'rc3_sheets_backgrounds' | 'rc3_sheets_items' }> = [
  { kind: 'character', titleKey: 'rc3_sheets_characters' },
  { kind: 'background', titleKey: 'rc3_sheets_backgrounds' },
  { kind: 'item', titleKey: 'rc3_sheets_items' },
];

/** RC3 stepper step: character and background sheets for one approved script (#991 D7). */
export default function Rc3SheetsStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  const up = useRc3Upstream(step.projectId, step.enabled, 1, step.rc3Selection);
  const sheets = useRc3Sheets(step.enabled ? step.projectId : null, up.run);

  if (!step.enabled) {
    return <div className="p-6 text-sm text-gray-600 dark:text-gray-400">{t('rc3_script_disabled')}</div>;
  }

  const missingEntries = sheets.rows.some((row) => !row.docId);
  const drawn = sheets.rows.filter((row) => row.imageRef).length;

  return (
    <div className="mx-auto max-w-4xl space-y-4 p-4">
      <h2 className="text-xl font-bold text-gray-900 dark:text-gray-100">{t('rc3_sheets_title')}</h2>
      <Rc3UpstreamPicker
        labelKey="rc3_step_pick_run"
        missingKey="rc3_step_approve_script_first"
        options={up.runs.map((r) => ({
          id: r.id,
          label: formatRc3RunTag(up.runTags[r.id], (n) => interpolate(t('rc3_script_source_part'), { n })),
        }))}
        selectedId={up.run?.id ?? null}
        onChange={(id) => step.setRc3Selection({ runId: id, directionId: null, storyboardId: null })}
        approveStageId={step.stageIdOf('rc3-script')}
        onGoApprove={step.goToStage}
      />

      {up.run && (
        <>
          <p className="text-sm text-gray-600 dark:text-gray-400">{t('rc3_sheets_intro')}</p>
          <div className="flex flex-wrap items-center gap-3">
            <Button
              className="h-auto gap-2 px-4 py-2 text-sm"
              onClick={() => void sheets.createEntries()}
              disabled={sheets.creating || sheets.loading || !missingEntries}
            >
              {sheets.creating && <Loader2 className="h-4 w-4 animate-spin" />}
              {sheets.creating ? t('rc3_sheets_creating') : t('rc3_sheets_create')}
            </Button>
            <span className="text-sm text-gray-700 dark:text-gray-300">
              {interpolate(t('rc3_sheets_drawn_count'), { drawn, total: sheets.rows.length })}
            </span>
            {sheets.error && <span className="text-sm text-red-600 dark:text-red-400">{sheets.error}</span>}
          </div>

          {sheets.rows.length === 0 && !sheets.loading && (
            <p className="text-sm text-gray-500 dark:text-gray-400">{t('rc3_sheets_empty')}</p>
          )}

          {GROUPS.map(({ kind, titleKey }) => {
            const rows = sheets.rows.filter((row) => row.kind === kind);
            if (rows.length === 0) return null;
            return (
              <section key={kind} className="space-y-2">
                <h3 className="text-lg font-bold text-gray-900 dark:text-gray-100">{t(titleKey)}</h3>
                <ul className="space-y-2">
                  {rows.map((row) => {
                    const state = sheets.states[rowKey(row)];
                    const generating = state?.status === 'generating';
                    return (
                      <li
                        key={rowKey(row)}
                        className="flex flex-wrap items-center gap-3 rounded-md border border-gray-200 p-3 dark:border-gray-700"
                      >
                        {row.imageRef && (
                          // eslint-disable-next-line @next/next/no-img-element
                          <img src={row.imageRef} alt={row.label} className="h-16 w-28 rounded object-cover" />
                        )}
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-bold text-gray-900 dark:text-gray-100">
                            {row.label} <span className="font-mono text-xs font-normal text-gray-500">{row.id}</span>
                          </div>
                          <div className="text-xs text-gray-600 dark:text-gray-400">
                            {!row.docId
                              ? t('rc3_sheets_no_entry')
                              : row.imageRef
                                ? t('rc3_sheets_drawn')
                                : t('rc3_sheets_not_drawn')}
                          </div>
                          {state?.status === 'failed' && (
                            <div className="text-xs text-red-600 dark:text-red-400">
                              {t('rc3_sheets_failed')}: {state.error}
                            </div>
                          )}
                          {state?.status === 'failed' && state.personSentences && state.personSentences.length > 0 && (
                            <div className="mt-1 space-y-1 text-xs text-gray-700 dark:text-gray-300">
                              <div>{t('rc3_sheets_person_found')}</div>
                              <ul className="list-disc pl-5">
                                {state.personSentences.map((sentence) => (
                                  <li key={sentence}>{sentence}</li>
                                ))}
                              </ul>
                              <Button
                                variant="outline"
                                className="h-auto px-3 py-1 text-xs"
                                disabled={generating}
                                onClick={() => void sheets.removeAndDraw(row)}
                              >
                                {t('rc3_sheets_person_remove_draw')}
                              </Button>
                            </div>
                          )}
                        </div>
                        <Button
                          variant="outline"
                          className="h-auto gap-2 px-3 py-1.5 text-xs"
                          disabled={!row.docId || generating}
                          onClick={() => void sheets.draw(row)}
                        >
                          {generating && <Loader2 className="h-3 w-3 animate-spin" />}
                          {generating
                            ? t('rc3_sheets_drawing')
                            : row.imageRef
                              ? t('rc3_sheets_redraw')
                              : t('rc3_sheets_draw')}
                        </Button>
                        <SheetEditArea row={row} actions={sheets} busy={generating} />
                      </li>
                    );
                  })}
                </ul>
              </section>
            );
          })}
        </>
      )}
    </div>
  );
}
