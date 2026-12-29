'use client';

import { Film } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import { WorkspaceTitle, WorkspaceToolbar } from '@/features/studio/Workspace';
import { interpolate } from '@/lib/i18n';
import { useRc3Config } from '@/lib/rc3/useRc3Config';
import { formatRc3RunTag } from '../utils/runLabel';
import { VideoSection } from '../components/VideoSection';
import { useRc3SpeakerVoices } from '../hooks/useRc3SpeakerVoices';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { directionUnavailableNotice } from './directionUnavailable';
import { useRc3Step } from './useRc3Step';

/** RC3 stepper step: video clips for one approved storyboard (#991 D4/D5). */
export default function Rc3VideoStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  // Stage 6 (the server's switch): a clip waits for its own picture, so a storyboard with some pictures open can be used.
  const ownPictures = Boolean(useRc3Config()?.clipFromApproved);
  const up = useRc3Upstream(step.projectId, step.enabled, 3, step.rc3Selection, step.sourceState, ownPictures);
  const speakerVoices = useRc3SpeakerVoices(step.enabled ? step.projectId : null, up.run);
  // S3-007 R-M3: the direction picker's options, also used to name the direction shown instead of one left out.
  const directionOptions = up.directions.map((d, i) => ({ id: d.id, label: `#${up.directionSeq?.[d.id] ?? i + 1}` }));

  if (!step.enabled) {
    return <div className="p-6 text-sm text-ink-muted">{t('rc3_script_disabled')}</div>;
  }
  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar slot>
      <WorkspaceTitle icon={Film} title={t('rc3_video_step_title')} />
      <Rc3UpstreamPicker
        labelKey="rc3_step_pick_run"
        missingKey="rc3_step_approve_script_first"
        options={up.runs.map((r) => ({
          id: r.id,
          label: formatRc3RunTag(up.runTags[r.id], (n) => interpolate(t('rc3_script_source_part'), { n })),
        }))}
        state={up.runsState}
        selectedId={up.run?.id ?? null}
        onChange={(id) => step.setRc3Selection({ runId: id, directionId: null, storyboardId: null })}
        approveStageId={step.stageIdOf('rc3-script')}
        onGoApprove={step.goToStage}
      />
      {up.run && (
        <Rc3UpstreamPicker
          labelKey="rc3_step_pick_direction"
          missingKey="rc3_step_approve_direction_first"
          options={directionOptions}
          notice={directionUnavailableNotice(up, directionOptions, t)}
          state={up.directionsState}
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
          state={up.storyboardsState}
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
          approver={step.approver}
          speakerVoices={speakerVoices}
          onGoStoryboard={() => {
            const storyboardStage = step.stageIdOf('rc3-storyboard');
            if (storyboardStage !== undefined) step.goToStage(storyboardStage);
          }}
          onChangeVoice={(variantId) => {
            // #1033 D12: the Sheets step scrolls to this character's voice picker, then clears the focus.
            step.setRc3Selection({ focusVoice: { variantId } });
            const sheetsStage = step.stageIdOf('rc3-sheets');
            if (sheetsStage !== undefined) step.goToStage(sheetsStage);
          }}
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
