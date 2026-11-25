import { collection, doc, onSnapshot, serverTimestamp, updateDoc, type Unsubscribe } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * Batch 14 (intent rc3-lasting-facts-have-no-ledger): `projects/{p}/rc3Ledger/{entryId}`.
 * The backend proposes entries when a final cut completes; only the PD approves or retires them.
 */
export type Rc3LedgerStatus = 'proposed' | 'approved' | 'retired';

/** W3 (intent rc3-lasting-facts-cannot-change-or-end) adds the last three attributes. */
export const RC3_LEDGER_ATTRIBUTES = [
  'outfit',
  'possession',
  'condition',
  'appearance',
  'item_condition',
  'place_condition',
  'ability',
  'identity_state',
  'relationship',
] as const;
export type Rc3LedgerAttribute = (typeof RC3_LEDGER_ATTRIBUTES)[number];

export const RC3_LEDGER_PERMANENCE = ['permanent', 'lasting', 'temporary', 'scene'] as const;
export type Rc3LedgerPermanence = (typeof RC3_LEDGER_PERMANENCE)[number];

export interface Rc3LedgerEntry {
  entryId: string;
  entityId: string;
  name: string;
  attribute: Rc3LedgerAttribute;
  value: string;
  scope: 'scene' | 'arc' | 'series';
  validFrom: { sceneId: string; shotId: string | null };
  status: Rc3LedgerStatus;
  decidedBy?: string | null;
  /** W3 (ledger v2); absent on batch 14 entries, which the backend reads with defaults. */
  key?: string;
  detail?: string;
  permanence?: Rc3LedgerPermanence;
  validUntil?: { projectId: string; sceneId: string } | null;
  origin?: 'staging' | 'pd' | 'staging+pd';
  timeline?: string;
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
