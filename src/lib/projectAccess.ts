import { doc, getDoc } from "firebase/firestore";
import { db } from "@/lib/firestore";

/**
 * Who may write a project's files through the app's server routes: the page's own rule (`hasProjectAccess` in
 * `src/components/Mithril/services/firestore/projects.ts`), checked on the server: an admin, or the project's owner. A
 * project with no owner (legacy, `ownerId` empty) is open to admins only, as on the page. A project that does not exist
 * is open to no one.
 *
 * How strong this is depends on the Firestore rules, which are not in this repository: the session and `ownerId` are
 * read from Firestore with the client SDK, as everything else in the app is.
 */

/** A project ID as Firestore makes them (and as the S3 keys may hold): no slash, no dot, nothing to escape. */
export const PROJECT_ID = /^[A-Za-z0-9_-]{1,128}$/;

export interface ProjectUser {
  userId: string;
  role?: string;
}

export async function canWriteProject(user: ProjectUser, projectId: unknown): Promise<boolean> {
  if (typeof projectId !== "string" || !PROJECT_ID.test(projectId)) return false;
  const snapshot = await getDoc(doc(db, "projects", projectId));
  if (!snapshot.exists()) return false;
  if (user.role === "admin") return true;
  const owner = snapshot.data()?.ownerId;
  return typeof owner === "string" && owner !== "" && owner === user.userId;
}
