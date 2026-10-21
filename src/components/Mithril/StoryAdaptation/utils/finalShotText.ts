import { interpolate, type Translate } from '@/lib/i18n';
import type { FinalShot } from '../../services/firestore/types';
import { cameraMovementLabel, shotTypeLabel } from './cinematicLabels';

/** A final shot (#969) as display text. Each part is null when the prompts never named it. */
export interface FinalShotText {
  shot: string | null;
  camera: string | null;
  /** Where the framing was read from, e.g. "from the start frame". Null when there is no framing. */
  source: string | null;
}

/**
 * Null when nothing was decided: the clip has no final shot (old doc, backend gate off, or the
 * prompts were edited since) or its prompts name neither a framing nor a move. Callers show the
 * "not decided" state for null, never the Pass A `medium` / `static` placeholder.
 */
export function formatFinalShot(
  finalShot: FinalShot | null | undefined,
  lang: 'ko' | 'en',
  t: Translate
): FinalShotText | null {
  if (!finalShot) return null;
  const { openingShot, closingShot, primaryMove, framingSource } = finalShot;
  if (!openingShot && !primaryMove) return null;

  const opening = openingShot ? shotTypeLabel(openingShot, lang) : null;
  const closing = closingShot ? shotTypeLabel(closingShot, lang) : null;
  const shot = opening && closing ? interpolate(t('direction_final_shot_then'), { a: opening, b: closing }) : opening;
  const source =
    framingSource === 'start_frame'
      ? t('direction_final_shot_from_start_frame')
      : framingSource === 'video_prompt'
        ? t('direction_final_shot_from_video_prompt')
        : null;
  return { shot, camera: primaryMove ? cameraMovementLabel(primaryMove, lang) : null, source: opening ? source : null };
}
