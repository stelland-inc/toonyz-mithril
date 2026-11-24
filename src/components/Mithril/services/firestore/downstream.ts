import { collection, getDocs, limit, query } from 'firebase/firestore';
import { db } from '@/lib/firestore';

/**
 * Has any stage after IdConverter produced output for this project? (#1035, D8)
 *
 * Story Adaptation part docs and RC3 runs are keyed by story part index, so reordering,
 * adding or removing Single Chapter files moves episodes under results already built. The
 * caller asks the PD before doing that.
 *
 * Counts any Story Adaptation part doc or any RC3 run (one document is enough). When a read
 * fails it answers true: a needless confirm costs a click, a missed one costs real work.
 */
export async function hasDownstreamOutput(projectId: string): Promise<boolean> {
  const hasDoc = async (path: string[]): Promise<boolean> => {
    const [first, ...rest] = path;
    const snap = await getDocs(query(collection(db, first, ...rest), limit(1)));
    return !snap.empty;
  };

  try {
    const [adaptation, rc3] = await Promise.all([
      hasDoc(['projects', projectId, 'storyAdaptation', 'data', 'parts']),
      hasDoc(['projects', projectId, 'rc3Runs']),
    ]);
    return adaptation || rc3;
  } catch (err) {
    console.error('Failed to check downstream output:', err);
    return true;
  }
}
