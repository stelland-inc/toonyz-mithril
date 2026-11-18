'use client';

import { useEffect, useMemo, useState } from 'react';
import { ImageIcon, Loader2, Users } from 'lucide-react';
import { Button as UiButton, ProgressBar, cn } from '@/ui';
import { SegmentTabs, StatusDot, StatusPill, WorkspaceTitle, WorkspaceToolbar, type StatusTone } from '@/features/studio/Workspace';
import { entityLabels } from '../utils/entityLabels';
import { variantWord } from '../components/variantWord';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { subscribeToRc3Clips, subscribeToRc3VideoPlans } from '../../services/firestore/rc3Runs';
import type { Rc3Clip, Rc3VideoPlan } from '../../services/firestore/types';
import { usePromptReadingTranslation } from '../../hooks/usePromptReadingTranslation';
import { formatRc3RunTag } from '../utils/runLabel';
import { interpolate } from '@/lib/i18n';
import { rc3GlossaryGenders, rc3ResolveVoice } from '@/lib/rc3/voices';
import { useRc3Glossary } from '../hooks/useRc3Glossary';
import { rowKey, useRc3Sheets } from '../hooks/useRc3Sheets';
import { useRc3StyleProfile } from '../hooks/useRc3StyleProfile';
import { useRc3Voices } from '../hooks/useRc3Voices';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import StyleProfilePanel from '../../PropDesigner/StyleProfilePanel';
import { Rc3LanguageFlag, Rc3ShowOriginalToggle } from '../components/Rc3Reading';
import { sheetPromptCheck } from '../utils/language';
import { Rc3VoicePicker } from '../components/Rc3VoicePicker';
import { SheetEditArea } from '../components/SheetEditArea';
import { drawnFromOlderText, SheetHistory } from '../components/SheetHistory';
import { rc3RedrawImpact } from '../utils/redrawImpact';
import { rc3VoiceImpact } from '../utils/voiceImpact';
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
  // #1027 S16: depth 3 so the frames a redraw would touch are known; plans and clips follow.
  const up = useRc3Upstream(step.projectId, step.enabled, 3, step.rc3Selection);
  const sheets = useRc3Sheets(step.enabled ? step.projectId : null, up.run);
  const style = useRc3StyleProfile(step.enabled ? step.projectId : null);
  const reading = usePromptReadingTranslation(step.enabled ? step.projectId : null);
  const [showOriginal, setShowOriginal] = useState(false);
  // The open tab (characters, places, props) and the entry open in each; the first until the PD picks.
  const [kindTab, setKindTab] = useState<Rc3SheetRow['kind']>('character');
  const [selectedByKind, setSelectedByKind] = useState<Partial<Record<Rc3SheetRow['kind'], string>>>({});
  const [plans, setPlans] = useState<Rc3VideoPlan[]>([]);
  const [clips, setClips] = useState<Rc3Clip[]>([]);
  const voices = useRc3Voices(step.enabled ? step.projectId : null);
  const glossary = useRc3Glossary(step.enabled ? step.projectId : null);
  const genders = useMemo(() => rc3GlossaryGenders(glossary), [glossary]);

  const runId = up.run?.id ?? null;
  const directionId = up.direction?.id ?? null;
  const storyboardId = up.storyboard?.id ?? null;
  const projectId = step.enabled ? step.projectId : null;
  useEffect(() => {
    setPlans([]);
    if (!projectId || !runId || !directionId || !storyboardId) return;
    return subscribeToRc3VideoPlans(projectId, runId, directionId, storyboardId, setPlans);
  }, [projectId, runId, directionId, storyboardId]);

  // The newest plan (plans arrive newest first): the one a redraw would leave behind.
  const planId = plans[0]?.id ?? null;
  useEffect(() => {
    setClips([]);
    if (!projectId || !runId || !directionId || !storyboardId || !planId) return;
    return subscribeToRc3Clips(projectId, runId, directionId, storyboardId, planId, setClips);
  }, [projectId, runId, directionId, storyboardId, planId]);

  // #1033 D12: "Change voice" on the video step names a character. The studio shows one entry
  // at a time, so open the Characters tab on that character, then scroll to its picker.
  const focusVoice = step.rc3Selection.focusVoice ?? null;
  const setSelection = step.setRc3Selection;
  useEffect(() => {
    if (!focusVoice || sheets.loading) return;
    const target = sheets.rows.find((row) => row.kind === 'character' && row.id === focusVoice.variantId);
    if (target) {
      setKindTab('character');
      setSelectedByKind((prev) => ({ ...prev, character: rowKey(target) }));
    }
    requestAnimationFrame(() => {
      const nodes = Array.from(document.querySelectorAll<HTMLElement>('[data-voice-row]')).filter(
        (el) => el.dataset.voiceRow === focusVoice.variantId
      );
      const node = nodes.find((el) => el.offsetParent !== null) ?? nodes[0];
      node?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    });
    // Rows that have not arrived yet: keep the focus until they do. An unknown ID is dropped.
    if (target || sheets.rows.length > 0) setSelection({ focusVoice: null });
  }, [focusVoice, sheets.loading, sheets.rows, setSelection]);

  if (!step.enabled) {
    return <div className="p-6 text-sm text-ink-muted">{t('rc3_script_disabled')}</div>;
  }

  const missingEntries = sheets.rows.some((row) => !row.docId);
  const drawn = sheets.rows.filter((row) => row.imageRef).length;
  // Library order: characters, backgrounds, items — the same order the rows are drawn in below.
  const ordered = GROUPS.flatMap(({ kind }) => sheets.rows.filter((row) => row.kind === kind));
  const kindsWithRows = GROUPS.filter(({ kind }) => ordered.some((row) => row.kind === kind));
  const activeKind = kindsWithRows.some(({ kind }) => kind === kindTab) ? kindTab : (kindsWithRows[0]?.kind ?? kindTab);
  const tabRows = ordered.filter((row) => row.kind === activeKind);
  const picked = selectedByKind[activeKind];
  const activeKey = (picked && tabRows.some((row) => rowKey(row) === picked) ? picked : null) ?? (tabRows[0] ? rowKey(tabRows[0]) : null);
  // What the PD reads for each entry: never a raw id, and variants of one name (a child and an
  // adult) told apart within their own kind.
  const names: Record<string, string> = {};
  for (const { kind } of GROUPS) {
    Object.assign(
      names,
      Object.fromEntries(
        Object.entries(
          entityLabels(
            sheets.rows
              .filter((row) => row.kind === kind)
              .map((row) => ({ entity_id: row.id, display_name: row.label === row.id ? undefined : row.label })),
            (token) => variantWord(t, token)
          )
        ).map(([id, name]) => [`${kind}:${id}`, name])
      )
    );
  }
  const nameOf = (row: Rc3SheetRow) => names[`${row.kind}:${row.id}`] ?? row.label;
  const statusText = (row: Rc3SheetRow) => {
    const status = sheets.states[rowKey(row)]?.status;
    if (status === 'generating') return t('rc3_sheets_drawing');
    if (status === 'failed') return t('rc3_sheets_failed');
    if (!row.docId) return t('rc3_sheets_no_entry');
    return row.imageRef ? t('rc3_sheets_drawn') : t('rc3_sheets_not_drawn');
  };
  const toneOf = (row: Rc3SheetRow): StatusTone => {
    const status = sheets.states[rowKey(row)]?.status;
    if (status === 'generating') return 'running';
    if (status === 'failed') return 'failed';
    if (!row.docId) return 'neutral';
    return row.imageRef ? 'ready' : 'blocked';
  };

  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar
        actions={
          up.run && (
            <>
              <span className="inline-flex items-center gap-2.5 rounded-full border border-line bg-white/[0.04] py-1.5 pl-3 pr-3.5 text-xs font-medium tabular-nums text-ink-muted">
                <ProgressBar
                  value={sheets.rows.length > 0 ? drawn / sheets.rows.length : 0}
                  label={interpolate(t('rc3_sheets_drawn_count'), { drawn, total: sheets.rows.length })}
                  tone={sheets.rows.length > 0 && drawn === sheets.rows.length ? 'completed' : 'brand'}
                  className="w-14"
                />
                {interpolate(t('rc3_sheets_drawn_count'), { drawn, total: sheets.rows.length })}
              </span>
              {sheets.error && <span className="text-sm text-status-failed">{sheets.error}</span>}
              {/* Only offered while some entries still need a sheet slot; otherwise there is nothing to prepare. */}
              {(missingEntries || sheets.creating) && (
                <UiButton
                  size="sm"
                  onClick={() => void sheets.createEntries()}
                  disabled={sheets.creating || sheets.loading || !missingEntries}
                >
                  {sheets.creating && <Loader2 className="h-4 w-4 animate-spin" />}
                  {sheets.creating ? t('rc3_sheets_creating') : t('rc3_sheets_create')}
                </UiButton>
              )}
            </>
          )
        }
      >
        <WorkspaceTitle icon={Users} title={t('rc3_sheets_title')} />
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
      </WorkspaceToolbar>

      {up.run && (
        <>
          <p className="max-w-4xl px-1 text-sm leading-relaxed text-ink-muted">{t('rc3_sheets_intro')}</p>
          {step.projectId && (
            <StyleProfilePanel
              projectId={step.projectId}
              profile={style.profile}
              onSave={(anchors, rules) => style.save(anchors, rules, sheets.styleText)}
            />
          )}

          {sheets.rows.length === 0 && !sheets.loading && (
            <p className="rounded-3xl border border-dashed border-line-strong bg-white/[0.015] px-6 py-10 text-center text-sm text-ink-muted">
              {t('rc3_sheets_empty')}
            </p>
          )}

          {sheets.rows.length > 0 && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <SegmentTabs
                  label={t('rc3_sheets_title')}
                  items={kindsWithRows.map(({ kind, titleKey }) => ({
                    id: kind,
                    label: t(titleKey),
                    count: ordered.filter((row) => row.kind === kind).length,
                  }))}
                  value={activeKind}
                  onChange={setKindTab}
                />
                <Rc3ShowOriginalToggle reading={reading} value={showOriginal} onChange={setShowOriginal} />
              </div>
            <div className="grid items-start gap-5 lg:grid-cols-[17rem_minmax(0,1fr)]">
              {/* Library: the entries of the open tab, with their sheet and state */}
              <nav
                aria-label={t('rc3_sheets_title')}
                className="max-h-[22rem] overflow-y-auto rounded-3xl border border-line bg-surface-raised/30 p-2 shadow-card lg:sticky lg:top-[var(--ws-sticky-top,0px)] lg:max-h-[calc(100vh-17rem)]"
              >
                <ul className="space-y-1">
                  {tabRows.map((row) => {
                    const key = rowKey(row);
                    const active = key === activeKey;
                    const tone = toneOf(row);
                    return (
                      <li key={key}>
                        <button
                          type="button"
                          aria-pressed={active}
                          aria-label={`${nameOf(row)}, ${statusText(row)}`}
                          title={row.id}
                          onClick={() => setSelectedByKind((prev) => ({ ...prev, [row.kind]: key }))}
                          className={cn(
                            'group flex w-full items-center gap-3 rounded-2xl p-2 pr-3 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60',
                            active ? 'bg-brand/15 ring-1 ring-inset ring-brand-strong/40' : 'hover:bg-white/[0.05]'
                          )}
                        >
                          <span className="relative flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-xl border border-line bg-black/50">
                            {row.imageRef ? (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img src={row.imageRef} alt="" className="h-full w-full object-cover" />
                            ) : (
                              <ImageIcon aria-hidden className="size-5 text-ink-subtle" strokeWidth={1.5} />
                            )}
                            {tone === 'running' && (
                              <span className="absolute inset-0 flex items-center justify-center bg-canvas/60">
                                <Loader2 aria-hidden className="size-4 animate-spin text-brand-strong" />
                              </span>
                            )}
                          </span>
                          {/* Drawn from attributes so each name stays a single text in the page. */}
                          <span aria-hidden className="min-w-0 flex-1">
                            <span
                              data-text={nameOf(row)}
                              className={cn('block truncate text-small font-medium before:content-[attr(data-text)]', active ? 'text-ink' : 'text-ink-muted group-hover:text-ink')}
                            />
                            <span data-text={statusText(row)} className="block truncate text-[12px] text-ink-subtle before:content-[attr(data-text)]" />
                          </span>
                          <StatusDot tone={tone} />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </nav>

              {/* The open entry. Every entry stays mounted (as before); only the open one is shown. */}
              <div className="min-w-0">
                {ordered.map((row) => {
                  const key = rowKey(row);
                  const state = sheets.states[key];
                  const generating = state?.status === 'generating';
                  return (
                    <article
                      key={key}
                      className={cn(
                        'min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card',
                        key !== activeKey && 'hidden'
                      )}
                    >
                      <header className="flex flex-wrap items-start justify-between gap-4 border-b border-line px-6 py-5">
                        <div className="min-w-0 space-y-2">
                          <div className="flex flex-wrap items-center gap-2 text-title-md font-semibold text-ink">
                            <span title={row.id}>{nameOf(row)}</span>
                            <Rc3LanguageFlag
                              check={sheetPromptCheck(row, sheets.defaultPrompt)}
                              testId={`row-lang-flag-${row.id}`}
                              hintKey="rc3_language_flag_sheet_hint"
                            />
                            {row.inGlossary === false && (
                              <span
                                className="rounded-full px-2 py-0.5 text-xs font-bold bg-status-draft/15 text-status-draft"
                                title={t('rc3_sheets_not_in_glossary_hint')}
                                data-testid={`row-glossary-flag-${row.id}`}
                              >
                                {t('rc3_sheets_not_in_glossary')}
                              </span>
                            )}
                          </div>
                          <StatusPill tone={toneOf(row)}>
                            {!row.docId
                              ? t('rc3_sheets_no_entry')
                              : row.imageRef
                                ? t('rc3_sheets_drawn')
                                : t('rc3_sheets_not_drawn')}
                          </StatusPill>
                          {row.imageRef && up.direction && (() => {
                            const impact = rc3RedrawImpact(row.docId, up.direction.assetSources, up.frames, clips);
                            if (impact.frames === 0 && impact.clips === 0) return null;
                            return (
                              <p className="text-xs text-status-draft" data-testid={`redraw-impact-${row.id}`}>
                                {interpolate(t('rc3_sheets_redraw_impact'), { frames: impact.frames, clips: impact.clips })}
                              </p>
                            );
                          })()}
                        </div>
                        <Button className="gap-2" disabled={!row.docId || generating} onClick={() => void sheets.draw(row)}>
                          {generating && <Loader2 className="h-4 w-4 animate-spin" />}
                          {generating
                            ? t('rc3_sheets_drawing')
                            : row.imageRef
                              ? t('rc3_sheets_redraw')
                              : t('rc3_sheets_draw')}
                        </Button>
                      </header>

                      <div className="grid gap-6 p-6 xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)]">
                        {/* The sheet and its earlier versions */}
                        <div className="min-w-0">
                          <div className="relative flex aspect-[16/9] w-full items-center justify-center overflow-hidden rounded-2xl border border-line bg-black/60">
                            {generating ? (
                              <div className="flex flex-col items-center gap-2 text-ink-subtle">
                                <Loader2 className="h-10 w-10 animate-spin text-brand-strong" />
                                <span className="text-sm">{t('rc3_sheets_drawing')}</span>
                              </div>
                            ) : row.imageRef ? (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img src={row.imageRef} alt={nameOf(row)} className="block h-full w-full object-contain" />
                            ) : (
                              <ImageIcon className="h-10 w-10 text-ink-subtle" strokeWidth={1} />
                            )}
                          </div>
                          {!generating && drawnFromOlderText(row.currentDraw, row.description) && (
                            <p className="mt-2 text-xs text-status-draft" data-testid={`sheet-current-older-${row.id}`}>
                              {t('rc3_sheets_history_current_older_text')}
                            </p>
                          )}
                        </div>

                        {/* What the next draw uses */}
                        <div className="flex min-w-0 flex-col gap-3">
                          {row.kind === 'character' && (() => {
                            // The backend reads the sheet text or the glossary text, never a story fact.
                            const text = row.docId || row.inGlossary ? row.description : '';
                            return (
                              <div data-voice-row={row.id}>
                                <Rc3VoicePicker
                                  variantId={row.id}
                                  current={voices.voiceFor(row.id, genders[row.id], text)}
                                  impactOf={(voiceId) =>
                                    rc3VoiceImpact(clips, row.id, voiceId ?? rc3ResolveVoice(row.id, null, genders[row.id], text))
                                  }
                                  onPick={(voiceId) => voices.pick(row.id, voiceId)}
                                />
                              </div>
                            );
                          })()}
                          {state?.status === 'failed' && (
                            <div className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2 text-xs text-status-failed">
                              {t('rc3_sheets_failed')}: {state.styleDrift ? t('rc3_sheets_style_drift') : state.error}
                            </div>
                          )}
                          {state?.status === 'failed' && state.personSentences && state.personSentences.length > 0 && (
                            <div className="space-y-2 rounded-xl border border-line bg-white/[0.02] p-3 text-xs text-ink-muted">
                              <div>{t('rc3_sheets_person_found')}</div>
                              <ul className="list-disc pl-5">
                                {state.personSentences.map((sentence) => (
                                  <li key={sentence}>{sentence}</li>
                                ))}
                              </ul>
                              <Button variant="outline" size="sm" disabled={generating} onClick={() => void sheets.removeAndDraw(row)}>
                                {t('rc3_sheets_person_remove_draw')}
                              </Button>
                            </div>
                          )}
                          <SheetEditArea row={row} actions={sheets} busy={generating} reading={reading} showOriginal={showOriginal} />
                          <SheetHistory
                            row={row}
                            disabled={generating || sheets.restoring != null}
                            saving={sheets.restoring === key}
                            errorCode={sheets.restoreError?.rowKey === key ? sheets.restoreError.code : null}
                            onRestore={(r, entry) => void sheets.restore(r, entry)}
                          />
                        </div>
                      </div>

                    </article>
                  );
                })}
              </div>
            </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
