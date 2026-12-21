import {
  onSnapshot,
  type CollectionReference,
  type DocumentData,
  type Query,
  type QuerySnapshot,
  type Unsubscribe,
} from 'firebase/firestore';

/**
 * What a page knows about a live list: no answer from the server yet, read, or not readable. Only `ready` lets an
 * empty list mean "there is none".
 */
export type ReadState = 'loading' | 'ready' | 'error';

/**
 * Receives a list. `answered` is false while the list may still be incomplete: the server has not answered yet, and
 * these are only the documents at hand, often none. A caller that ignores it gets what it always got.
 */
export type ListCallback<T> = (items: T[], answered?: boolean) => void;

/**
 * Listen to a list and say when the server has answered. Firestore gives up waiting after 10 seconds and reports an
 * EMPTY list from its cache, so the first callback alone does not mean "there is none". The server's later word that
 * the list really is empty changes no document, so it only arrives with `includeMetadataChanges`; the other
 * metadata-only events are dropped here, so a caller hears as often as before plus that one time.
 */
export function listenToList(
  ref: Query<DocumentData> | CollectionReference<DocumentData>,
  onRead: (snapshot: QuerySnapshot<DocumentData>, answered: boolean) => void,
  onError?: (error: Error) => void
): Unsubscribe {
  let heard = false;
  let answered = false;
  return onSnapshot(
    ref,
    { includeMetadataChanges: true },
    (snapshot) => {
      const firstAnswer = !answered && !snapshot.metadata.fromCache;
      if (firstAnswer) answered = true;
      if (heard && !firstAnswer && snapshot.docChanges().length === 0) return;
      heard = true;
      onRead(snapshot, answered);
    },
    (error) => {
      console.error('[firestore] a list could not be read', error);
      onError?.(error);
    }
  );
}
