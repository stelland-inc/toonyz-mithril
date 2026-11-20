'use client';

import { Clapperboard } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { WorkspaceTitle, WorkspaceToolbar } from '@/features/studio/Workspace';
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
  const up = useRc3Upstream(step.projectId, step.enabled, 1, step.rc3Selection, step.sourceDigests);

  const sheetsStageId = step.stageIdOf('rc3-sheets');

  if (!step.enabled) {
    return <div className="p-6 text-sm text-ink-muted">{t('rc3_script_disabled')}</div>;
  }
  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar>
        <WorkspaceTitle icon={Clapperboard} title={t('rc3_direction_step_title')} />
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
