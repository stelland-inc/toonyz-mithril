/**
 * Whose face the script itself keeps from the viewer ("역광에 얼굴이 가려진 어린 백은호"): found for free, shown on that
 * person's card with the script's own sentence, and kept once the card is approved. The keyframes of the 2026-12-19 paid
 * test showed the boy's whole face in the dream whose point is that Narin never saw it. Pure.
 *
 * Only a face that **is** hidden counts (얼굴이 가려진, 얼굴이 보이지 않는): someone who covers their own face (얼굴을 가리고)
 * does it for a moment. With several people in one beat, the face is of the person named right after the words, else of
 * the one named before them; when neither is clear, nobody's.
 */

import type { ScreenplayScene } from './screenplay';

const KOREAN = /얼굴(?:이|은|도|만)?\s*(?:완전히\s*|반쯤\s*|잘\s*|전혀\s*|제대로\s*)?(?:보이지\s*않|안\s*보이|드러나지\s*않|가려진|가려져|가려\s*있)[가-힣]*/;
const ENGLISH = /\bfaces?\s+(?:is\s+|stays\s+|remains\s+)?(?:completely\s+)?(?:hidden|obscured|unseen|never\s+shown|not\s+(?:visible|shown|seen))\b|\b(?:hidden|unseen|obscured)\s+face\b/i;
/** How far after the words a name still belongs to them ("가려진 어린 백은호"). */
const NEAR = 12;

/** A name as a sentence may say it: whole, and a Korean one also without its family name. */
const spellings = (name: string): string[] => (/^[가-힣]{3}$/.test(name) ? [name, name.slice(1)] : name ? [name] : []);

const first = (text: string, names: string[]): number => {
  const at = names.map((name) => text.indexOf(name)).filter((i) => i >= 0);
  return at.length > 0 ? Math.min(...at) : -1;
};

const last = (text: string, names: string[]): number => Math.max(-1, ...names.map((name) => text.lastIndexOf(name)));

/** The script's sentence for each person it hides the face of, by their script ID. */
export function hiddenFaces(scenes: ScreenplayScene[], nameOf: (id: string) => string | undefined): Map<string, string> {
  const found = new Map<string, string>();
  for (const beat of scenes.flatMap((scene) => scene.beats)) {
    for (const sentence of beat.text.split(/(?<=[.!?。])\s+/)) {
      const said = KOREAN.exec(sentence) ?? ENGLISH.exec(sentence);
      if (!said) continue;
      const people = [...new Set(beat.actor_refs)];
      const names = new Map(people.map((id) => [id, spellings(nameOf(id) ?? '')]));
      const after = sentence.slice(said.index + said[0].length);
      const before = sentence.slice(0, said.index);
      const next = people.map((id) => ({ id, at: first(after, names.get(id)!) })).filter((x) => x.at >= 0 && x.at <= NEAR).sort((a, b) => a.at - b.at);
      const prior = people.map((id) => ({ id, at: last(before, names.get(id)!) })).filter((x) => x.at >= 0).sort((a, b) => b.at - a.at);
      const who = next[0]?.id ?? prior[0]?.id ?? (people.length === 1 ? people[0] : undefined);
      if (who && !found.has(who)) found.set(who, sentence.trim());
    }
  }
  return found;
}
