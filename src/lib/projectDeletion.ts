/**
 * Project deletion is unavailable for now (owner decision D-4, 2026-11-27).
 *
 * The Sandbox Firestore rules (revision 2) refuse every client delete of a project document: with no
 * verified identity (blocker B), a delete followed by a create at the same ID would hand the project and the
 * sub-collections it left behind to a new owner. The app's delete deleted S3 media and child documents first, so
 * under those rules it would leave a half-deleted project. Every delete entry point therefore stops here, before
 * anything is removed: the project list (single and bulk), `deleteProject`, `clearAllProjectFiles` and the
 * `/api/mithril/s3/clear-project` route.
 *
 * Deleting comes back as a server-side operation with an owner check once blocker B is resolved; this constant goes
 * away then. It is a code constant on purpose, not an environment switch.
 */
export const PROJECT_DELETION_AVAILABLE = false;

export const PROJECT_DELETION_UNAVAILABLE_MESSAGE = 'Project deletion is temporarily unavailable';

export class ProjectDeletionUnavailableError extends Error {
  constructor() {
    super(PROJECT_DELETION_UNAVAILABLE_MESSAGE);
    this.name = 'ProjectDeletionUnavailableError';
  }
}

/** Throws unless project deletion is available. Call it first, before any delete of any kind. */
export function assertProjectDeletionAvailable(): void {
  if (!PROJECT_DELETION_AVAILABLE) {
    throw new ProjectDeletionUnavailableError();
  }
}
