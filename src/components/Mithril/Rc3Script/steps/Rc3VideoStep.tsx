'use client';

import { Film } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { WorkspaceTitle, WorkspaceToolbar } from '@/features/studio/Workspace';
import { interpolate } from '@/lib/i18n';
import { formatRc3RunTag } from '../utils/runLabel';
import { VideoSection } from '../components/VideoSection';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { useRc3Step } from './useRc3Step';

/** RC3 stepper step: video clips for one approved storyboard (#991 D4/D5). */
export default function Rc3VideoStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  const up = useRc3Upstream(step.projectId, step.enabled, 3, step.rc3Selection, step.sourceState);

  if (!step.enabled) {
    return <div className="p-6 text-sm text-ink-muted">{t('rc3_script_disabled')}</div>;
  }
  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar>
      <WorkspaceTitle icon={Film} title={t('rc3_video_step_title')} />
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
        <Rc3UpstreamPicker
          labelKey="rc3_step_pick_direction"
          missingKey="rc3_step_approve_direction_first"
          options={up.directions.map((d, i) => ({ id: d.id, label: `#${up.directionSeq?.[d.id] ?? i + 1}` }))}
          selectedId={up.direction?.id ?? null}
          onChange={(id) => step.setRc3Selection({ directionId: id, storyboardId: null })}
          approveStageId={step.stageIdOf('rc3-direction')}
          onGoApprove={step.goToStage}
        />
      )}
      {up.run && up.direction && (
        <Rc3UpstreamPicker
          labelKey="rc3_step_pick_storyboard"
          missingKey="rc3_step_approve_storyboard_first"
          options={up.storyboards.map((s, i) => ({ id: s.id, label: `#${up.storyboardSeq?.[s.id] ?? i + 1}` }))}
          selectedId={up.storyboard?.id ?? null}
          onChange={(id) => step.setRc3Selection({ storyboardId: id })}
          approveStageId={step.stageIdOf('rc3-storyboard')}
          onGoApprove={step.goToStage}
        />
      )}
      </WorkspaceToolbar>
      {up.run && up.direction && up.storyboard && step.projectId && (
        <VideoSection
          key={up.storyboard.id}
          projectId={step.projectId}
          run={up.run}
          direction={up.direction}
          storyboard={up.storyboard}
          frames={up.frames}
          selectedPlanId={step.rc3Selection.planId}
          onSelectPlan={(planId) => step.setRc3Selection({ planId })}
          seriesId={step.seriesId ?? null}
          onShortenLine={(beatId) => {
            // #1030 R8: the script step opens this beat in its editor, then clears the focus.
            step.setRc3Selection({ focusBeat: { runId: up.run!.id, beatId } });
            const scriptStage = step.stageIdOf('rc3-script');
            if (scriptStage !== undefined) step.goToStage(scriptStage);
          }}
        />
      )}
      {step.projectId && (
        // VS-7: the voices moved to the Character step; this step keeps the voice gate (VideoSection).
        <p className="px-1 text-small text-ink-muted" data-testid="rc3-voice-pointer">
          {t("rc3_voice_settings_moved")}
        </p>
      )}
    </div>
  );
}
