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
const FACE_EN = "(?:\\b(?:his|her|their|whose|the|a|with)\\s+|['\u2019]s?\\s+)?(?<!\\bface\\s?)\\bfaces?";
const VERY = '(?:(?:still|almost|completely|entirely|partly|half|always)[\\s-]+)?';
/** "his face is hidden", "face lost in shadow", "whose face cannot be seen", "we never see her face"; never "she hides her face". */
const ENGLISH = new RegExp(
  [
    `${FACE_EN},?\\s+(?:(?:is|are|stays?|remains?|kept|left|being)\\s+)?${VERY}(?:hidden|obscured|unseen|concealed|shadowed|silhouetted|invisible|never\\s+(?:shown|seen|visible|revealed)|not\\s+(?:\\w+\\s+)?(?:visible|shown|seen|revealed)|(?:lost|swallowed|buried|wrapped|veiled)\\s+(?:in|by)\\s+(?:the\\s+)?(?:shadows?|darkness|backlight|light|glare)|in\\s+(?:deep\\s+|full\\s+)?(?:shadows?|silhouette|darkness))\\b`,
    `${FACE_EN}\\s+(?:can(?:not|['\u2019]t|\\s+(?:not|never))\\s+be\\s+(?:seen|made\\s+out)|(?:is|are)n['\u2019]t\\s+(?:\\w+\\s+)?(?:visible|shown|seen)|does\\s*(?:not|n['\u2019]t)\\s+show)\\b`,
    '\\b(?:hidden|unseen|obscured|shadowed)\\s+faces?\\b',
    "\\b(?:never|cannot|can['\u2019]t|do\\s+not|don['\u2019]t)\\s+(?:clearly\\s+)?see\\s+(?:his|her|their|the\\s+\\w+['\u2019]s)\\s+face\\b",
  ].join('|'),
  'i'
);
/** How far after the words a name still belongs to them ("가려진 어린 백은호"). */
const NEAR = 12;

/** A name as a sentence may say it: whole, and a Korean one also without its family name. */
const spellings = (name: string): string[] => {
  if (/^[가-힣]{3}$/.test(name)) return [name, name.slice(1)];
  // "Arthur Pendragon" is "Arthur" in a sentence.
  const words = /^[A-Z]/.test(name) ? name.split(/\s+/).filter((w) => /^[A-Z][\p{L}'-]{2,}$/u.test(w) && !NOT_A_NAME.test(w)) : [];
  return name ? [name, ...(words.length > 1 ? words : [])] : [];
};
const NOT_A_NAME = /^(?:The|Old|Young|Little|Boy|Girl|Man|Woman|Lady|Lord|Sir|Miss|Mrs|King|Queen|Prince|Princess|Captain|Doctor|Past|Present|Child|Adult)$/;

/** Where a name is said; a Latin one as a whole word ("Mira" is not in "Miracle"). */
const places = (text: string, name: string): number[] =>
  /^[\p{Script=Latin}]/u.test(name)
    ? [...text.matchAll(new RegExp(`(?<![\\p{L}])${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![\\p{Script=Latin}])`, 'gu'))].map((m) => m.index)
    : [text.indexOf(name), text.lastIndexOf(name)].filter((i) => i >= 0);

const first = (text: string, names: string[]): number => {
  const at = names.flatMap((name) => places(text, name));
  return at.length > 0 ? Math.min(...at) : -1;
};

const last = (text: string, names: string[]): number => Math.max(-1, ...names.flatMap((name) => places(text, name)));

/** The script's sentence for each person it hides the face of, by their script ID. */
export function hiddenFaces(scenes: ScreenplayScene[], nameOf: (id: string) => string | undefined): Map<string, string> {
  const found = new Map<string, string>();
  for (const beat of scenes.flatMap((scene) => scene.beats)) {
    for (const sentence of beat.text.split(/(?<=[.!?。])(?<!\b(?:Mr|Mrs|Ms|Dr|St)\.)\s+/)) {
      const said = KOREAN.exec(sentence) ?? ENGLISH.exec(sentence);
      if (!said) continue;
      const people = [...new Set(beat.actor_refs)];
      const names = new Map(people.map((id) => [id, spellings(nameOf(id) ?? '')]));
      const after = sentence.slice(said.index + said[0].length);
      const before = sentence.slice(0, said.index);
      const next = people.map((id) => ({ id, at: first(after, names.get(id)!) })).filter((x) => x.at >= 0 && x.at <= NEAR).sort((a, b) => a.at - b.at);
      const prior = people.map((id) => ({ id, at: last(before, names.get(id)!) })).filter((x) => x.at >= 0).sort((a, b) => b.at - a.at);
      // "Arthur's face", "Mira, whose face": the face is of the one named before it, whoever comes after.
      const owned = /^(?:his|her|their|whose|['\u2019])/i.test(said[0]);
      const who = (owned ? prior[0]?.id : undefined) ?? next[0]?.id ?? prior[0]?.id ?? (people.length === 1 ? people[0] : undefined);
      if (who && !found.has(who)) found.set(who, sentence.trim());
    }
  }
  return found;
}
