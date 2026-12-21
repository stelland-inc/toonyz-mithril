/**
 * What the Script step asks before a script is paid for (19 Dec 2026): a story told in somebody's thoughts written
 * without narration, and a length the story does not fit in. Both used to be decided in silence, and parts of the story
 * were gone from the script. The answers are kept with the script settings, so each is asked once per story.
 */
import { clampTargetDuration, RC3_MAX_TARGET_DURATION_SEC, type Rc3BriefForm } from './brief';
import type { DurationAdviceView } from './durationAdvice';
import { innerVoice, speechSeconds } from './storySource';

export type StoryQuestion =
  | { kind: 'narration'; count: number; example: string }
  | {
      kind: 'length';
      targetSec: number;
      advisedSec: number;
      /** What the advice rests on: the story's spoken lines, or a script already written from it. */
      basis: { from: 'speech'; sec: number } | { from: 'script'; lowSec: number; highSec: number };
    };

/** How many answers are kept; the oldest go first. */
const MAX_ANSWERS = 40;

/** Names a story's text in the stored answers. */
export function storyKey(text: string): string {
  let hash = 5381;
  for (let i = 0; i < text.length; i += 1) hash = ((hash * 33) ^ text.charCodeAt(i)) >>> 0;
  return `${hash.toString(36)}${text.length.toString(36)}`;
}

/** Past the planner's own tolerance (`rc3_duration.tolerance`: 3 s or 10 %) a length is clearly too short. */
const clearlyShorter = (targetSec: number, needSec: number): boolean => needSec > targetSec + Math.max(3, targetSec * 0.1);

function lengthQuestion(text: string, targetSec: number, view: DurationAdviceView | null): StoryQuestion | null {
  const advice = view?.advice;
  if (advice) {
    const advisedSec = clampTargetDuration(advice.recommendedSec);
    return clearlyShorter(targetSec, advisedSec)
      ? { kind: 'length', targetSec, advisedSec, basis: { from: 'script', lowSec: advice.suggestedLowSec, highSec: advice.suggestedHighSec } }
      : null;
  }
  // A script of this story already fits in this length.
  if (view && typeof view.targetSec === 'number' && targetSec >= view.targetSec) return null;
  const sec = speechSeconds(text);
  const advisedSec = Math.min(RC3_MAX_TARGET_DURATION_SEC, Math.ceil(sec / 5) * 5);
  return clearlyShorter(targetSec, advisedSec) ? { kind: 'length', targetSec, advisedSec, basis: { from: 'speech', sec } } : null;
}

export function openQuestions({
  text,
  form,
  narrationAvailable,
  advice = null,
}: {
  text: string;
  form: Rc3BriefForm;
  narrationAvailable: boolean;
  /** The length advice of a script already written from this story, when there is one. */
  advice?: DurationAdviceView | null;
}): StoryQuestion[] {
  if (!text.trim()) return [];
  const key = storyKey(text);
  const answers = form.storyAnswers ?? [];
  const out: StoryQuestion[] = [];
  if (narrationAvailable && !form.allowVoiceover && !answers.includes(`narration:${key}`)) {
    const voice = innerVoice(text);
    if (voice.told) out.push({ kind: 'narration', count: voice.count, example: voice.example });
  }
  // A trailer is short on purpose.
  if (form.purpose !== 'trailer') {
    const kept = answers.flatMap((a) => (a.startsWith(`length:${key}:`) ? [Number(a.split(':')[2])] : []));
    if (!kept.some((sec) => sec <= form.targetDurationSec)) {
      const length = lengthQuestion(text, form.targetDurationSec, advice);
      if (length) out.push(length);
    }
  }
  return out;
}

/** The settings after an answer: the choice itself, and that this story was asked. */
export function answerQuestion(form: Rc3BriefForm, text: string, question: StoryQuestion, accept: boolean): Rc3BriefForm {
  const key = storyKey(text);
  const add = (answer: string) => [...(form.storyAnswers ?? []).filter((a) => a !== answer), answer].slice(-MAX_ANSWERS);
  if (question.kind === 'narration') {
    return { ...form, ...(accept ? { allowVoiceover: true } : {}), storyAnswers: add(`narration:${key}`) };
  }
  const sec = accept ? question.advisedSec : question.targetSec;
  return { ...form, targetDurationSec: sec, storyAnswers: add(`length:${key}:${sec}`) };
}
