'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import { formatRc3RunTag } from '../utils/runLabel';
import { DirectionSection } from '../components/DirectionSection';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { useRc3Step } from './useRc3Step';

/** RC3 stepper step: direction for one approved script (#991 D4/D5). */
export default function Rc3DirectionStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  const up = useRc3Upstream(step.projectId, step.enabled, 1, step.rc3Selection);

  const sheetsStageId = step.stageIdOf('rc3-sheets');

  if (!step.enabled) {
    return <div className="p-6 text-sm text-gray-600 dark:text-gray-400">{t('rc3_script_disabled')}</div>;
  }
  return (
    <div className="mx-auto w-full max-w-6xl space-y-4">
      <h2 className="text-xl font-bold text-gray-900 dark:text-gray-100">{t('rc3_direction_step_title')}</h2>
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
      {up.run && step.projectId && (
        <DirectionSection
          key={up.run.id}
          projectId={step.projectId}
          run={up.run}
          approver={step.approver}
          nested={false}
          onGoToSheets={sheetsStageId === undefined ? undefined : () => step.goToStage(sheetsStageId)}
        />
      )}
    </div>
  );
}
