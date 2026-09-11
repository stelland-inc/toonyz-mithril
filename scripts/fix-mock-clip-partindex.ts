/**
 * Fixes a bug in the earlier mock-data seed: webnovelTrailer clip docs were
 * written without a `partIndex` field. WebnovelTrailer/index.tsx loads clips
 * via getWebnovelTrailerClipsByPart(), which queries `where('partIndex', '==',
 * selectedPartIndex)` (default 0) — Firestore equality queries never match a
 * document missing that field, so the seeded clips were invisible in the
 * video-gen UI despite existing in Firestore. This backfills partIndex: 0 on
 * every clip in the given project(s).
 *
 * Usage: npx tsx scripts/fix-mock-clip-partindex.ts <projectId> [projectId...]
 */
import { initializeApp } from "firebase/app";
import { getFirestore, connectFirestoreEmulator, collection, getDocs, setDoc } from "firebase/firestore";

async function main() {
  const projectIds = process.argv.slice(2);
  if (projectIds.length === 0) {
    console.error("Usage: npx tsx scripts/fix-mock-clip-partindex.ts <projectId> [projectId...]");
    process.exit(1);
  }

  const app = initializeApp({ projectId: "toonyz-mithril" }, "fix-clip-partindex");
  const db = getFirestore(app);
  connectFirestoreEmulator(db, "localhost", 8080);

  for (const projectId of projectIds) {
    const clipsCol = collection(db, "projects", projectId, "webnovelTrailer", "data", "clips");
    const snapshot = await getDocs(clipsCol);
    for (const d of snapshot.docs) {
      await setDoc(d.ref, { partIndex: 0 }, { merge: true });
    }
    console.log(`Fixed ${snapshot.size} clip(s) in project ${projectId}`);
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
