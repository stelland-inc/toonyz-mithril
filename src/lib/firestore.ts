import { getFirestore, connectFirestoreEmulator, Firestore } from 'firebase/firestore';
import { app } from './firebase';

// Initialize Firestore
const db: Firestore = getFirestore(app);

// Local-only isolation: when enabled, every read/write in this app goes to the
// Firestore emulator instead of the real (shared) project — so testing locally
// (new projects, generated content, etc.) never shows up for real users.
// Start the emulator alongside `npm run dev` with `npx firebase emulators:start --only firestore`.
// Guarded by a module-level flag since connectFirestoreEmulator throws if called
// more than once, and this file can be re-evaluated on Fast Refresh.
declare global {
  // eslint-disable-next-line no-var
  var __mithrilFirestoreEmulatorConnected: boolean | undefined;
}

if (
  process.env.NEXT_PUBLIC_USE_FIRESTORE_EMULATOR === 'true' &&
  typeof window !== 'undefined' &&
  !globalThis.__mithrilFirestoreEmulatorConnected
) {
  connectFirestoreEmulator(db, 'localhost', Number(process.env.NEXT_PUBLIC_FIRESTORE_EMULATOR_PORT) || 8080);
  globalThis.__mithrilFirestoreEmulatorConnected = true;
  // eslint-disable-next-line no-console
  console.info('[firestore] Connected to local emulator — no writes reach the real project.');
}

export { db };