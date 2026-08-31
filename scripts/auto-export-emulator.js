#!/usr/bin/env node
/**
 * Periodically snapshots the running Firestore emulator to ./firebase-data.
 *
 * The emulator's own --export-on-exit only fires on a graceful shutdown
 * (Ctrl+C). If the dev server is force-closed, killed, or crashes, that
 * export never runs and every local test project is lost. This script runs
 * alongside the emulator (see the "dev" script in package.json) and calls
 * the same export the CLI's own "Export data" button uses, on a timer, so
 * there's always a recent on-disk snapshot to --import from regardless of
 * how the previous session ended.
 */
const { exec } = require("child_process");

const INTERVAL_MS = 30_000;
const STARTUP_DELAY_MS = 20_000;
const EXPORT_PATH = "./firebase-data";

function runExport() {
  exec(`npx firebase emulators:export ${EXPORT_PATH} --force`, (err) => {
    if (err) {
      // Emulator not up yet, or mid-shutdown — quietly retry next interval.
      return;
    }
    console.log(`[auto-export] Firestore snapshot saved to ${EXPORT_PATH} (${new Date().toLocaleTimeString()})`);
  });
}

setTimeout(() => {
  runExport();
  setInterval(runExport, INTERVAL_MS);
}, STARTUP_DELAY_MS);
