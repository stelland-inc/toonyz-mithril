/**
 * The Comic step's own documents (#1209), beside the splitter's `data`: the splitter's save calls replace their
 * documents, so nothing of a comic is stored on those (spec fact 16).
 */
import { arrayUnion, collection, doc, getDoc, getDocs, onSnapshot, setDoc, updateDoc } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { sha256Hex } from '@/lib/digest';
import type { ComicPanel, ComicSource, RosterEntry } from '../../Comic/comicText';

export interface ComicEpisode {
  id: string;
  name: string;
  pageIds: string[];
  chapterId?: string;
  textDigest?: string;
  stale?: boolean; // the panels changed after Use as story (R13)
}

export interface ComicDocument {
  episodes: ComicEpisode[];
  roster: RosterEntry[];
}

const comicRef = (projectId: string) => doc(db, 'projects', projectId, 'imageSplitter', 'comic');

export async function getComic(projectId: string): Promise<ComicDocument> {
  const data = (await getDoc(comicRef(projectId))).data() as Partial<ComicDocument> | undefined;
  return { episodes: data?.episodes ?? [], roster: data?.roster ?? [] };
}

/** Writes only the fields given, so saving the roster never overwrites the episodes and the reverse. */
export async function saveComic(projectId: string, fields: Partial<ComicDocument>): Promise<void> {
  await setDoc(comicRef(projectId), fields, { merge: true });
}

/** Checked panels by page ID (the page's `originalPageId`, never its number). */
export async function getComicPages(projectId: string): Promise<Record<string, ComicPanel[]>> {
  const snapshot = await getDocs(collection(comicRef(projectId), 'pages'));
  return Object.fromEntries(snapshot.docs.map((d) => [d.id, (d.data().panels ?? []) as ComicPanel[]]));
}

export async function saveComicPage(projectId: string, pageId: string, panels: ComicPanel[]): Promise<void> {
  // Firestore rejects undefined; a JSON round trip drops those fields.
  await setDoc(doc(collection(comicRef(projectId), 'pages'), pageId), { panels: JSON.parse(JSON.stringify(panels)) });
}

/** For the step bar: the episodes as they change. A failed read reports nothing. */
export function subscribeToComicEpisodes(projectId: string, onRead: (episodes: ComicEpisode[]) => void) {
  return onSnapshot(
    comicRef(projectId),
    (snapshot) => onRead((snapshot.data()?.episodes ?? []) as ComicEpisode[]),
    (error) => console.error('[comic] could not read the episodes:', error),
  );
}

const sourceRef = (projectId: string, chapterId: string) =>
  doc(db, 'projects', projectId, 'imageSplitter', `source_${chapterId}`);

export async function saveComicSource(projectId: string, chapterId: string, source: ComicSource): Promise<void> {
  await setDoc(sourceRef(projectId, chapterId), JSON.parse(JSON.stringify(source)));
}

/**
 * Every panel list, those of the current episodes first. Use as story leaves the earlier list behind, and with the same
 * text both carry the run's digest, so the first match must be the current one.
 */
export async function getComicSources(projectId: string): Promise<ComicSource[]> {
  const { docs } = await getDocs(collection(db, 'projects', projectId, 'imageSplitter'));
  const comic = docs.find((d) => d.id === 'comic')?.data() as Partial<ComicDocument> | undefined;
  const current = new Set((comic?.episodes ?? []).map((e) => `source_${e.chapterId}`));
  return docs
    .filter((d) => d.id.startsWith('source_'))
    .sort((a, b) => Number(current.has(b.id)) - Number(current.has(a.id)))
    .map((d) => d.data() as ComicSource);
}

/** D18: each story part's digest on the panel list of its file. */
export async function addComicPartDigests(projectId: string, files: Array<{ id: string; text: string }>): Promise<void> {
  await Promise.all(
    files.map(async ({ id, text }) => updateDoc(sourceRef(projectId, id), { partDigests: arrayUnion(await sha256Hex(text)) })),
  );
}
