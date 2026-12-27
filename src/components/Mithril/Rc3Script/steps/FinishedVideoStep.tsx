'use client';

import { Film, LayoutGrid, Scissors } from 'lucide-react';
import { Button } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { WorkspaceTitle, WorkspaceToolbar } from '@/features/studio/Workspace';
import { interpolate } from '@/lib/i18n';
import { useMithril } from '../../MithrilContext';
import { RC3_STEP_STAGE_IDS, rc3StepKeyOf } from '../../storySetup/stepStatus';
import { useRc3Upstream } from '../hooks/useRc3Upstream';
import FinishedVideoClips from '../components/FinishedVideoClips';
import FinishedVideoStoryboard from '../components/FinishedVideoStoryboard';
import FinishedVideoUpload from '../components/FinishedVideoUpload';
import { formatRc3RunTag } from '../utils/runLabel';
import { Rc3UpstreamPicker } from './Rc3UpstreamPicker';
import { directionUnavailableNotice } from './directionUnavailable';
import { useRc3Step } from './useRc3Step';

const TITLES = {
  storyboard: { icon: LayoutGrid, title: 'rc3_storyboard_step_title' },
  video: { icon: Film, title: 'rc3_video_step_title' },
  finalCut: { icon: Scissors, title: 'rc3_cut_step_title' },
} as const;

/** #1186 D2: the storyboard, video and final cut steps of a project that uses one finished video. */
export default function FinishedVideoStep() {
  const { t } = useLanguage();
  const step = useRc3Step();
  const { currentStage } = useMithril();
  const up = useRc3Upstream(step.projectId, step.enabled, 2, step.rc3Selection, step.sourceState);
  const directionOptions = up.directions.map((d, i) => ({ id: d.id, label: `#${up.directionSeq?.[d.id] ?? i + 1}` }));
  const key = rc3StepKeyOf(currentStage);
  const { icon, title } = TITLES[key === 'video' || key === 'finalCut' ? key : 'storyboard'];

  if (!step.enabled) {
    return <div className="p-6 text-sm text-ink-muted">{t('rc3_script_disabled')}</div>;
  }
  return (
    <div className="mx-auto w-full max-w-[88rem] space-y-5">
      <WorkspaceToolbar slot>
        <WorkspaceTitle icon={icon} title={t(title)} />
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
      </WorkspaceToolbar>
      {key === 'finalCut' && step.projectId && up.run && up.direction && (
        <FinishedVideoUpload
          key={up.direction.id}
          projectId={step.projectId}
          runId={up.run.id}
          directionId={up.direction.id}
          video={up.direction.finishedVideo ?? null}
        />
      )}
      {key !== 'finalCut' && up.direction && !up.direction.finishedVideo && (
        <div className="space-y-2">
          <p className="text-sm text-ink-muted">{t('rc3_demo_add_in_final_cut')}</p>
          <Button variant="secondary" onClick={() => step.goToStage(RC3_STEP_STAGE_IDS.finalCut)}>
            {t('rc3_demo_go_final_cut')}
          </Button>
        </div>
      )}
      {key === 'video' && step.projectId && up.run && up.direction?.finishedVideo && (
        <FinishedVideoClips
          key={up.direction.finishedVideo.jobId}
          projectId={step.projectId}
          runId={up.run.id}
          direction={up.direction}
          video={up.direction.finishedVideo}
        />
      )}
      {key === 'storyboard' && up.run && up.direction?.finishedVideo && (
        <FinishedVideoStoryboard run={up.run} direction={up.direction} video={up.direction.finishedVideo} />
      )}
    </div>
  );
}
