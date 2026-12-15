import { interpolate, type TranslationKey } from '@/lib/i18n';

import { variantWord } from '../components/variantWord';
import type { Rc3Upstream } from '../hooks/useRc3Upstream';
import { sheetDisplayNames } from '../utils/direction';
import { storyLabels } from '../utils/entityLabels';
import type { Rc3PickerNotice, Rc3PickerOption } from './Rc3UpstreamPicker';

/**
 * S3-007 R-M3 (owner decision of 2026-11-24): what the Storyboard, Video and Final Cut direction pickers say about the
 * approved directions they leave out, whatever the switches.
 *
 * - Each left-out direction, by the number the Direction step gives it, and why: made on an earlier script (said
 *   first, as the Direction step marks it), else the sheets that changed since, by the story's names (never an id).
 * - The direction the PD picked, when it is left out: which one the step shows instead (`options`' own label).
 * - Nothing left to pick: that the approved ones cannot be used now (in place of "Approve a direction first").
 * - How to go on: making the direction again, said to be a new paid call; the button goes to the Direction step.
 *
 * Text only: the options, the selection, approval and generation are as before. Nothing is left out, so nothing is
 * said, while the sheet docs load.
 *
 * Said only when there is something to act on (owner decision of 2026-12-15): nothing is left to pick, or the PD's pick
 * was left out and another is shown. With a current direction in use as picked, left-out ones are not mentioned.
 */
export function directionUnavailableNotice(
  up: Pick<Rc3Upstream, 'run' | 'direction' | 'directionSeq' | 'unavailableDirections' | 'droppedDirectionId'>,
  options: Rc3PickerOption[],
  t: (key: TranslationKey) => string
): Rc3PickerNotice | undefined {
  const unavailable = up.unavailableDirections ?? [];
  if (unavailable.length === 0) return undefined;
  // A current direction is in use and it is the PD's own pick (or the PD picked none): nothing to act on, so the
  // left-out ones (typically older directions a newer approval replaced) are not called out.
  if (up.direction && !up.droppedDirectionId) return undefined;
  const labels = storyLabels(up.run?.storyPack, (token) => variantWord(t, token));
  const numberOf = (id: string) => `#${up.directionSeq?.[id] ?? '?'}`;

  const lines: string[] = [];
  if (!up.direction) lines.push(t('rc3_direction_unavailable_none'));
  for (const { direction, scriptChanged, changedSheets } of unavailable) {
    const label = numberOf(direction.id);
    if (scriptChanged) {
      lines.push(interpolate(t('rc3_direction_unavailable_script'), { label }));
    } else if (changedSheets.length > 0) {
      lines.push(interpolate(t('rc3_direction_unavailable_sheets'), { label, sheets: sheetDisplayNames(changedSheets, labels) }));
    }
  }
  const shown = up.direction ? options.find((o) => o.id === up.direction?.id)?.label : undefined;
  if (up.droppedDirectionId && shown) {
    lines.push(interpolate(t('rc3_direction_unavailable_shown'), { from: numberOf(up.droppedDirectionId), to: shown }));
  }
  lines.push(t('rc3_direction_unavailable_remedy'));
  return { lines, actionKey: 'rc3_step_go_direction' };
}
