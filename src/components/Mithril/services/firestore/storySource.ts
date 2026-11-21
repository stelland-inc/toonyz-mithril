import { doc, onSnapshot, type Unsubscribe } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * UX follow-up to the final E2E (21 Nov): tell an open page when Story setup changes the text it reads, the chapter
 * (`chapter/data`) or the split (`storySplits/data`). "Apply changes" removes the old chapter and the analysis rebuilds
 * it later under the same story version, so a page that re-reads only on a version change would stay empty.
 *
 * Only later, server-confirmed changes are reported: the first snapshot of each doc is the state the page already
 * read, and a pending local write is not stored yet.
 */
export function subscribeToStorySource(projectId: string, onChange: () => void): Unsubscribe {
  const stops = (['chapter', 'storySplits'] as const).map((collection) => {
    let first = true;
    return onSnapshot(doc(db, 'projects', projectId, collection, 'data'), (snap) => {
      if (snap.metadata.hasPendingWrites) return;
      if (first) {
        first = false;
        return;
      }
      onChange();
    });
  });
  return () => stops.forEach((stop) => stop());
}
