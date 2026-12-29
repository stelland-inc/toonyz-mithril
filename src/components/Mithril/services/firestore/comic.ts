/**
 * The Comic step's own documents (#1209), beside the splitter's `data`: the splitter's save calls replace their
 * documents, so nothing of a comic is stored on those (spec fact 16).
 */
import { collection, doc, getDoc, getDocs, setDoc } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { ComicPanel, RosterEntry } from '../../Comic/comicText';

export interface ComicEpisode {
  id: string;
  name: string;
  pageIds: string[];
  chapterId?: string;
  textDigest?: string;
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
