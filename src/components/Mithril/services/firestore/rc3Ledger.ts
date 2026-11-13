import { collection, doc, onSnapshot, serverTimestamp, updateDoc, type Unsubscribe } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * Batch 14 (intent rc3-lasting-facts-have-no-ledger): `projects/{p}/rc3Ledger/{entryId}`.
 * The backend proposes entries when a final cut completes; only the PD approves or retires them.
 */
export type Rc3LedgerStatus = 'proposed' | 'approved' | 'retired';

export interface Rc3LedgerEntry {
  entryId: string;
  entityId: string;
  name: string;
  attribute: 'outfit' | 'possession' | 'condition';
  value: string;
  scope: 'scene' | 'arc' | 'series';
  validFrom: { sceneId: string; shotId: string };
  status: Rc3LedgerStatus;
  decidedBy?: string | null;
}

const ledgerCollection = (projectId: string) => collection(db, 'projects', projectId, 'rc3Ledger');

export function subscribeToRc3Ledger(projectId: string, callback: (entries: Rc3LedgerEntry[]) => void): Unsubscribe {
  return onSnapshot(ledgerCollection(projectId), (snapshot) => {
    const order = (e: Rc3LedgerEntry) => `${e.validFrom?.sceneId ?? ''}|${e.validFrom?.shotId ?? ''}|${e.attribute}`;
    callback(
      snapshot.docs
        .map((d) => ({ ...(d.data() as Omit<Rc3LedgerEntry, 'entryId'>), entryId: d.id }))
        .sort((a, b) => order(a).localeCompare(order(b)))
    );
  });
}

export async function setRc3LedgerStatus(
  projectId: string,
  entryId: string,
  status: Rc3LedgerStatus,
  by: string
): Promise<void> {
  await updateDoc(doc(ledgerCollection(projectId), entryId), { status, decidedBy: by, decidedAt: serverTimestamp() });
}
